"""Deterministic sample estimator. Pure logic: no I/O, no LLM. The model never does this arithmetic."""
import math
from dataclasses import dataclass
from typing import Any, Sequence

from app.services.pricing_config import PricingConfig

_WEEK_STEP = 0.5
_COST_STEP = 5000


class EstimationError(Exception):
    """Invalid inputs. `details` carries the valid options so the model can retry correctly."""

    def __init__(self, message: str, **details: Any) -> None:
        super().__init__(message)
        self.details = details


def format_inr(amount: int) -> str:
    """Indian digit grouping: 1234567 -> '12,34,567'."""
    digits = str(abs(int(amount)))
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        head = ",".join(reversed([head[max(i - 2, 0):i] for i in range(len(head), 0, -2)]))
        digits = f"{head},{tail}"
    return ("-" if amount < 0 else "") + digits


def _round_to(value: float, step: float) -> float:
    return math.floor(value / step + 0.5) * step   # round half up (Python's round() is banker's)


def _clean(number: float) -> int | float:
    return int(number) if float(number).is_integer() else number


@dataclass(frozen=True)
class Estimate:
    estimable: bool
    is_sample: bool
    disclaimer: str
    service_id: str
    service_name: str
    reason: str | None = None
    complexity: str | None = None
    complexity_description: str | None = None
    features: tuple[tuple[str, str], ...] = ()      # (key, label)
    weeks_low: float = 0
    weeks_high: float = 0
    cost_low: int = 0
    cost_high: int = 0
    currency: str = "INR"
    assumptions: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        base: dict[str, Any] = {
            "estimable": self.estimable,
            "is_sample": self.is_sample,
            "disclaimer": self.disclaimer,
            "service": {"id": self.service_id, "name": self.service_name},
        }
        if not self.estimable:
            return {**base, "reason": self.reason}
        return {
            **base,
            "complexity": self.complexity,
            "complexity_description": self.complexity_description,
            "features": [{"key": k, "label": l} for k, l in self.features],
            "effort_weeks": {"min": _clean(self.weeks_low), "max": _clean(self.weeks_high)},
            "cost": {
                "currency": self.currency,
                "min": self.cost_low,
                "max": self.cost_high,
                "display": f"{self.currency} {format_inr(self.cost_low)} to {self.currency} {format_inr(self.cost_high)}",
            },
            "assumptions": list(self.assumptions),
        }


class Estimator:
    def __init__(self, config: PricingConfig) -> None:
        self._cfg = config

    @property
    def config(self) -> PricingConfig:
        return self._cfg

    def estimate(self, service_id: str, complexity: str | None = None, features: Sequence[str] = ()) -> Estimate:
        cfg = self._cfg
        if service_id in cfg.not_estimable:
            item = cfg.not_estimable[service_id]
            return Estimate(False, cfg.is_sample, cfg.disclaimer, service_id, item.name, reason=item.reason)

        service = cfg.services.get(service_id)
        if service is None:
            raise EstimationError(
                f"Unknown service_id '{service_id}'.",
                valid_service_ids=sorted([*cfg.services, *cfg.not_estimable]),
            )

        assumptions: list[str] = []
        if not complexity:
            complexity = "standard"
            assumptions.append("Complexity was not specified, so 'standard' was assumed.")
        level = cfg.complexity.get(complexity)
        if level is None:
            raise EstimationError(f"Unknown complexity '{complexity}'.", valid_complexity=list(cfg.complexity))

        keys = list(dict.fromkeys(features))                      # de-duplicate, keep order
        unknown = [k for k in keys if k not in cfg.features]
        if unknown:
            raise EstimationError(f"Unknown feature(s): {unknown}.", valid_features=list(cfg.features))
        chosen = [cfg.features[k] for k in keys]

        weeks_low = _round_to(service.base_weeks.low * level.multiplier + sum(f.weeks.low for f in chosen), _WEEK_STEP)
        weeks_high = _round_to(service.base_weeks.high * level.multiplier + sum(f.weeks.high for f in chosen), _WEEK_STEP)
        rate = cfg.weekly_rate
        cost_low = int(_round_to(weeks_low * rate.low, _COST_STEP))
        cost_high = int(_round_to(weeks_high * rate.high, _COST_STEP))

        assumptions += [
            f"Uses a blended sample team rate of {cfg.currency} {format_inr(int(rate.low))} to "
            f"{cfg.currency} {format_inr(int(rate.high))} per week of effort.",
            "Excludes maintenance, hosting, third-party licence fees and taxes.",
            "Figures are placeholders for demonstration, not Shellsort's actual pricing.",
        ]
        return Estimate(
            True, cfg.is_sample, cfg.disclaimer, service_id, service.name,
            complexity=complexity, complexity_description=level.description,
            features=tuple((k, cfg.features[k].label) for k in keys),
            weeks_low=weeks_low, weeks_high=weeks_high, cost_low=cost_low, cost_high=cost_high,
            currency=cfg.currency, assumptions=tuple(assumptions),
        )
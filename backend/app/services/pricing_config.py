"""Loads and validates data/pricing.yaml (sample rate card). Fails fast with clear messages."""
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


class PricingConfigError(Exception):
    """Raised at startup when the pricing file is missing or invalid."""


@dataclass(frozen=True)
class Range:
    low: float
    high: float


@dataclass(frozen=True)
class ComplexityLevel:
    multiplier: float
    description: str


@dataclass(frozen=True)
class ServicePricing:
    name: str
    base_weeks: Range


@dataclass(frozen=True)
class Feature:
    label: str
    weeks: Range


@dataclass(frozen=True)
class NotEstimable:
    name: str
    reason: str


@dataclass(frozen=True)
class PricingConfig:
    is_sample: bool
    currency: str
    disclaimer: str
    weekly_rate: Range
    complexity: dict[str, ComplexityLevel]
    services: dict[str, ServicePricing]
    features: dict[str, Feature]
    not_estimable: dict[str, NotEstimable]


def _mapping(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict) or not value:
        raise PricingConfigError(f"{where}: expected a non-empty mapping")
    return value


def _text(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PricingConfigError(f"{where}: expected non-empty text")
    return value.strip()


def _number(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PricingConfigError(f"{where}: expected a number, got {value!r}")
    if value < 0:
        raise PricingConfigError(f"{where}: must not be negative")
    return float(value)


def _range(value: Any, where: str) -> Range:
    raw = _mapping(value, where)
    low, high = _number(raw.get("min"), f"{where}.min"), _number(raw.get("max"), f"{where}.max")
    if low > high:
        raise PricingConfigError(f"{where}: min ({low}) is greater than max ({high})")
    return Range(low, high)


def parse_pricing_config(raw: Any) -> PricingConfig:
    root = _mapping(raw, "pricing file")
    if not isinstance(root.get("sample"), bool):
        raise PricingConfigError("sample: must be true or false")
    currency = _text(root.get("currency"), "currency")
    if currency != "INR":
        raise PricingConfigError("currency: only INR is supported")

    complexity: dict[str, ComplexityLevel] = {}
    for key, item in _mapping(root.get("complexity"), "complexity").items():
        item = _mapping(item, f"complexity.{key}")
        multiplier = _number(item.get("multiplier"), f"complexity.{key}.multiplier")
        if multiplier <= 0:
            raise PricingConfigError(f"complexity.{key}.multiplier: must be greater than 0")
        complexity[str(key)] = ComplexityLevel(multiplier, _text(item.get("description"), f"complexity.{key}.description"))
    if "standard" not in complexity:
        raise PricingConfigError("complexity: a 'standard' level is required (used as the default)")

    services = {
        str(k): ServicePricing(_text(v.get("name"), f"services.{k}.name"), _range(v.get("base_weeks"), f"services.{k}.base_weeks"))
        for k, v in ((k, _mapping(v, f"services.{k}")) for k, v in _mapping(root.get("services"), "services").items())
    }
    features = {
        str(k): Feature(_text(v.get("label"), f"features.{k}.label"), _range(v.get("weeks"), f"features.{k}.weeks"))
        for k, v in ((k, _mapping(v, f"features.{k}")) for k, v in _mapping(root.get("features"), "features").items())
    }
    not_estimable = {
        str(k): NotEstimable(_text(v.get("name"), f"not_estimable.{k}.name"), _text(v.get("reason"), f"not_estimable.{k}.reason"))
        for k, v in ((k, _mapping(v, f"not_estimable.{k}")) for k, v in (root.get("not_estimable") or {}).items())
    }
    overlap = set(services) & set(not_estimable)
    if overlap:
        raise PricingConfigError(f"service(s) listed as both estimable and not_estimable: {sorted(overlap)}")

    return PricingConfig(
        is_sample=root["sample"],
        currency=currency,
        disclaimer=_text(root.get("disclaimer"), "disclaimer"),
        weekly_rate=_range(root.get("weekly_rate"), "weekly_rate"),
        complexity=complexity,
        services=services,
        features=features,
        not_estimable=not_estimable,
    )


def load_pricing_config(path: Path) -> PricingConfig:
    if not path.is_file():
        raise PricingConfigError(f"Pricing file not found: {path}")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except yaml.YAMLError as exc:
        raise PricingConfigError(f"{path.name}: invalid YAML ({exc})") from exc
    return parse_pricing_config(raw)
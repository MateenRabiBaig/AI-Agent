from typing import Any

from app.services.estimator import EstimationError, Estimator
from app.tools.base import Tool


class EstimateScopeTool(Tool):
    name = "estimate_scope"
    description = (
        "Produce a SAMPLE (illustrative) effort and cost range for a project. It is NOT a Shellsort "
        "quotation. Call it only after you know the service and, ideally, the complexity and features. "
        "Never calculate or adjust figures yourself: relay them exactly as returned, together with the "
        "disclaimer. Some services cannot be estimated; the result then explains why."
    )

    def __init__(self, estimator: Estimator) -> None:
        self._estimator = estimator
        cfg = estimator.config
        self.input_schema = {
            "type": "object",
            "properties": {
                "service_id": {
                    "type": "string",
                    "enum": sorted([*cfg.services, *cfg.not_estimable]),
                    "description": "Service id, as returned by list_services.",
                },
                "complexity": {
                    "type": "string",
                    "enum": list(cfg.complexity),
                    "description": "; ".join(f"{k}: {v.description}" for k, v in cfg.complexity.items()),
                },
                "features": {
                    "type": "array",
                    "items": {"type": "string", "enum": list(cfg.features)},
                    "description": "Optional add-ons the visitor needs. "
                                   + "; ".join(f"{k}: {v.label}" for k, v in cfg.features.items()),
                },
            },
            "required": ["service_id"],
        }

    async def run(self, service_id: str = "", complexity: str | None = None,
                  features: Any = None, **kwargs: Any) -> dict[str, Any]:
        if isinstance(features, str):                      # small models sometimes send "a, b"
            features = [f.strip() for f in features.split(",") if f.strip()]
        try:
            return self._estimator.estimate(str(service_id), complexity, features or []).to_dict()
        except EstimationError as exc:
            return {"error": str(exc), **exc.details}
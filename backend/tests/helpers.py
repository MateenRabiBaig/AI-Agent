from app.services.pricing_config import (
    ComplexityLevel, Feature, NotEstimable, PricingConfig, Range, ServicePricing,
)


def make_config(**overrides) -> PricingConfig:
    """Small hand-built config so expected numbers can be verified by hand."""
    base = dict(
        is_sample=True, currency="INR", disclaimer="SAMPLE ESTIMATE: test.",
        weekly_rate=Range(40000, 60000),
        complexity={
            "simple": ComplexityLevel(0.7, "small"),
            "standard": ComplexityLevel(1.0, "typical"),
            "complex": ComplexityLevel(2.0, "large"),
        },
        services={"web": ServicePricing("Web", Range(4, 8))},
        features={
            "payments": Feature("Payments", Range(1, 2)),
            "admin": Feature("Admin", Range(1.5, 3)),
        },
        not_estimable={"chips": NotEstimable("Chips", "Needs review.")},
    )
    base.update(overrides)
    return PricingConfig(**base)


# ---- shared by the lead / chat tests ----
from datetime import datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
IDS = {"web-software-development", "mobile-application-development"}
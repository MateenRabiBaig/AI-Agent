from pathlib import Path

import pytest

from app.knowledge.loader import load_knowledge
from app.services.estimator import EstimationError, Estimator, format_inr
from app.services.pricing_config import PricingConfigError, load_pricing_config, parse_pricing_config
from tests.helpers import make_config

DATA = Path(__file__).resolve().parents[1] / "data"


def est() -> Estimator:
    return Estimator(make_config())


# ---------- arithmetic, verified by hand ----------
def test_standard_no_features():
    r = est().estimate("web", "standard").to_dict()
    assert r["effort_weeks"] == {"min": 4, "max": 8}
    assert (r["cost"]["min"], r["cost"]["max"]) == (160000, 480000)   # 4*40k, 8*60k
    assert r["cost"]["display"] == "INR 1,60,000 to INR 4,80,000"


def test_complexity_multiplier_and_features_add_on_top():
    r = est().estimate("web", "complex", ["payments"]).to_dict()
    assert r["effort_weeks"] == {"min": 9, "max": 18}                 # 4*2+1, 8*2+2
    assert (r["cost"]["min"], r["cost"]["max"]) == (360000, 1080000)  # 9*40k, 18*60k


def test_weeks_round_half_up_to_nearest_half_week():
    r = est().estimate("web", "simple").to_dict()                     # 2.8 -> 3.0, 5.6 -> 5.5
    assert r["effort_weeks"] == {"min": 3, "max": 5.5}


def test_duplicate_features_counted_once_and_order_kept():
    r = est().estimate("web", "standard", ["admin", "payments", "admin"]).to_dict()
    assert [f["key"] for f in r["features"]] == ["admin", "payments"]
    assert r["effort_weeks"] == {"min": 6.5, "max": 13}               # 4+1.5+1, 8+3+2


def test_missing_complexity_defaults_to_standard_and_says_so():
    r = est().estimate("web").to_dict()
    assert r["complexity"] == "standard"
    assert any("assumed" in a for a in r["assumptions"])


def test_more_scope_never_costs_less():
    e = est()
    lo = lambda *a: e.estimate("web", *a).cost_low
    hi = lambda *a: e.estimate("web", *a).cost_high
    assert lo("simple") <= lo("standard") <= lo("complex")
    assert hi("simple") <= hi("standard") <= hi("complex")
    assert hi("standard") < hi("standard", ["payments"]) < hi("standard", ["payments", "admin"])
    for c in ("simple", "standard", "complex"):
        assert lo(c) <= hi(c)


# ---------- honesty guarantees ----------
def test_every_result_carries_sample_flag_and_disclaimer():
    for r in (est().estimate("web").to_dict(), est().estimate("chips").to_dict()):
        assert r["is_sample"] is True
        assert r["disclaimer"].startswith("SAMPLE ESTIMATE")


def test_not_estimable_service_returns_reason_and_no_numbers():
    r = est().estimate("chips").to_dict()
    assert r["estimable"] is False
    assert r["reason"] == "Needs review."
    assert "cost" not in r and "effort_weeks" not in r


# ---------- bad input gives the model the valid options ----------
def test_unknown_service_lists_valid_ids():
    with pytest.raises(EstimationError) as exc:
        est().estimate("nope")
    assert exc.value.details["valid_service_ids"] == ["chips", "web"]


def test_unknown_complexity_and_feature_list_valid_options():
    with pytest.raises(EstimationError) as exc:
        est().estimate("web", "huge")
    assert "simple" in exc.value.details["valid_complexity"]
    with pytest.raises(EstimationError) as exc:
        est().estimate("web", "standard", ["teleport"])
    assert "payments" in exc.value.details["valid_features"]


@pytest.mark.parametrize("amount, expected", [
    (0, "0"), (999, "999"), (1000, "1,000"), (100000, "1,00,000"), (240000, "2,40,000"),
    (1234567, "12,34,567"), (12345678, "1,23,45,678"),
])
def test_format_inr_uses_indian_grouping(amount, expected):
    assert format_inr(amount) == expected


# ---------- config validation ----------
VALID_RAW = {
    "sample": True, "currency": "INR", "disclaimer": "d", "weekly_rate": {"min": 1, "max": 2},
    "complexity": {"standard": {"multiplier": 1, "description": "x"}},
    "services": {"s": {"name": "S", "base_weeks": {"min": 1, "max": 2}}},
    "features": {"f": {"label": "F", "weeks": {"min": 1, "max": 2}}},
}


def _with(**changes):
    raw = {**VALID_RAW, **changes}
    return {k: v for k, v in raw.items() if v is not None}


def test_valid_minimal_config_parses():
    assert parse_pricing_config(_with()).services["s"].name == "S"


@pytest.mark.parametrize("changes, fragment", [
    ({"disclaimer": None}, "disclaimer"),
    ({"sample": "yes"}, "sample"),
    ({"currency": "USD"}, "INR"),
    ({"weekly_rate": {"min": 5, "max": 1}}, "greater than max"),
    ({"weekly_rate": {"min": -1, "max": 1}}, "negative"),
    ({"complexity": {"simple": {"multiplier": 1, "description": "x"}}}, "'standard'"),
    ({"complexity": {"standard": {"multiplier": 0, "description": "x"}}}, "greater than 0"),
    ({"services": {"s": {"name": "S", "base_weeks": {"min": "a", "max": 2}}}}, "expected a number"),
    ({"not_estimable": {"s": {"name": "S", "reason": "r"}}}, "both estimable and not_estimable"),
])
def test_invalid_config_is_rejected_with_clear_message(changes, fragment):
    with pytest.raises(PricingConfigError) as exc:
        parse_pricing_config(_with(**changes))
    assert fragment in str(exc.value)


def test_missing_pricing_file_raises(tmp_path):
    with pytest.raises(PricingConfigError):
        load_pricing_config(tmp_path / "nope.yaml")


# ---------- the real sample file ----------
def test_real_pricing_file_is_sample_and_matches_knowledge_base_services():
    cfg = load_pricing_config(DATA / "pricing.yaml")
    assert cfg.is_sample is True
    assert cfg.disclaimer.startswith("SAMPLE ESTIMATE")
    kb_services = {d.id: d.title for d in load_knowledge(DATA / "knowledge") if d.category == "service"}
    covered = {**{k: v.name for k, v in cfg.services.items()}, **{k: v.name for k, v in cfg.not_estimable.items()}}
    assert covered == kb_services    # same ids AND same names: no drift between the two files


def test_real_file_produces_sane_numbers():
    r = Estimator(load_pricing_config(DATA / "pricing.yaml")).estimate(
        "mobile-application-development", "standard", ["user_accounts", "payments"]).to_dict()
    assert r["effort_weeks"] == {"min": 8, "max": 14}                 # 6+1+1, 10+2+2
    assert r["cost"]["min"] == 320000 and r["cost"]["max"] == 840000  # 8*40k, 14*60k
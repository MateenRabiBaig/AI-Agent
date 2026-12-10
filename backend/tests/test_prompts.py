from app.agent.prompts import build_system_prompt


def test_prompt_requires_consent_before_saving_and_forbids_false_claims():
    p = build_system_prompt(estimator_enabled=False).lower()
    assert "must ask for consent first" in p
    assert "consent=true only after a clear yes" in p
    assert "never say the team has been notified" in p
    assert "never say a meeting is booked or confirmed" in p


def test_prompt_no_longer_says_nothing_can_be_recorded():
    assert "cannot send messages, book meetings" not in build_system_prompt(estimator_enabled=True)


def test_estimator_section_is_still_optional():
    assert "estimate_scope" in build_system_prompt(estimator_enabled=True)
    assert "estimate_scope" not in build_system_prompt(estimator_enabled=False)
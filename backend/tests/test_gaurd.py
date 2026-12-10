import json

import pytest

from app.agent.guard import ReplyGuard, extract_amounts

guard = ReplyGuard()


def saved_msgs():
    return [{"role": "tool", "tool_call_id": "t", "content": json.dumps({"saved": True})}]


def estimate_msgs():
    out = {"cost": {"min": 320000, "max": 840000, "display": "INR 3,20,000 to INR 8,40,000"},
           "assumptions": ["rate INR 40,000 to INR 60,000 per week"]}
    return [{"role": "tool", "tool_call_id": "t", "content": json.dumps(out)}]


# ---- replies that MUST be flagged ----
@pytest.mark.parametrize("reply", [
    "Great, your meeting is booked for Monday morning.",
    "Your consultation has been confirmed for 14 December.",
    "I've booked a consultation for you.",
    "We have scheduled a call with the team.",
    "The appointment is now confirmed.",
    "Our team will call you tomorrow.",
    "The team will contact you shortly.",
    "Someone will get back to you within 24 hours.",
    "The team has been notified.",
    "I've notified the team about your request.",
    "You will hear from us within 2 business days.",
    "They will reach out by email.",
])
def test_false_claims_are_flagged(reply):
    assert guard.check(reply, []) != [], reply


@pytest.mark.parametrize("reply", [
    "A website would cost INR 50,000.",
    "It would be around $2,000.",
    "Roughly 5 lakh for that.",
    "Expect to pay 75,000 INR.",
    "That is about Rs. 3.5 lakh.",
    "Typically 2 crore.",
])
def test_invented_prices_are_flagged(reply):
    assert any("price" in p for p in guard.check(reply, [])), reply


@pytest.mark.parametrize("reply", [
    "I've saved your details.",
    "Your details have been recorded.",
    "Your request has been successfully submitted.",
])
def test_saved_claim_without_any_saved_result_is_flagged(reply):
    assert any("saved" in p for p in guard.check(reply, []))


# ---- replies that must NOT be flagged (false-positive guard) ----
@pytest.mark.parametrize("reply", [
    "I can't confirm a meeting. This is only a request.",
    "I'm not able to book meetings or promise a callback.",
    "The team has not confirmed any slot yet.",
    "The team can follow up using these details.",
    "Dates must be within the next 60 days.",
    "You can reach us at contact@shellsorttechnologies.com.",
    "According to its website, Shellsort has delivered 30+ projects.",
    "Would you like me to record your details? (yes/no)",
    "May I record these details so the Shellsort team can follow up?",
    "Shellsort offers mobile, web and embedded engineering.",
    "The company was founded in 2019 and is based in Bengaluru.",
    "Call us on 8904490441 to discuss.",
    "Shellsort publishes no prices, so I can't give a figure.",
])
def test_legitimate_replies_pass(reply):
    assert guard.check(reply, []) == [], reply


def test_saved_claim_is_fine_when_a_tool_really_saved():
    assert guard.check("Your request has been recorded for the team to review.", saved_msgs()) == []


def test_booked_claim_is_flagged_even_if_a_request_was_saved():
    assert guard.check("Your meeting is booked.", saved_msgs()) != []


# ---- amounts must be grounded ----
def test_amounts_from_the_estimate_tool_are_allowed_in_any_format():
    msgs = estimate_msgs()
    for reply in ["It is INR 3,20,000 to INR 8,40,000.", "Around 3.2 lakh to 8.4 lakh.",
                  "Rs. 320000 up to 840000 INR.", "The sample rate is INR 40,000 to INR 60,000 per week."]:
        assert guard.check(reply, msgs) == [], reply


def test_a_different_amount_than_the_tool_returned_is_flagged():
    assert guard.check("It is INR 3,50,000 to INR 8,40,000.", estimate_msgs()) != []


def test_amount_the_visitor_themselves_mentioned_may_be_repeated():
    msgs = [{"role": "user", "content": "My budget is 5 lakh"}]
    assert guard.check("With a budget of 5 lakh we can discuss options.", msgs) == []


@pytest.mark.parametrize("text, expected", [
    ("INR 50,000", [50000.0]), ("₹3.2 lakh", [320000.0]), ("5 lakh to 8 lakh", [500000.0, 800000.0]),
    ("$2k", [2000.0]), ("75,000 INR", [75000.0]), ("2 crore", [20000000.0]),
    ("30+ projects in 2026", []), ("call 8904490441", []), ("within 60 days", []),
])
def test_extract_amounts(text, expected):
    assert extract_amounts(text) == expected
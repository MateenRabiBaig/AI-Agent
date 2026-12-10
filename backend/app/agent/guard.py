"""Deterministic last line of defence against replies that make claims the system cannot back up.

The prompt asks the model not to do these things; this module checks that it actually didn't.
It is intentionally narrow (a few high-risk claim types) so false alarms stay rare.
"""
import json
import re
from typing import Any

_SENTENCES = re.compile(r"(?<=[.!?])\s+|\n+")
_NEGATION = re.compile(r"\b(not|no|never|cannot|unable|without|neither|nor)\b|n['’]t\b", re.I)

# The agent can only record a REQUEST. Any claim that a meeting is booked/confirmed is false.
_BOOKED = [
    re.compile(r"\b(meeting|consultation|call|appointment|slot|session|demo)\b[^.!?]{0,60}?"
               r"\b(is|has been|have been|been|are|was)\s+(now\s+|successfully\s+)?"
               r"(booked|confirmed|scheduled|arranged|fixed|reserved)\b", re.I),
    re.compile(r"\b(i|we)\s*(?:'ve|’ve|have)\s+(?:just\s+)?(booked|scheduled|confirmed|arranged|reserved)\b", re.I),
]
# The team is not notified automatically and no response time may be promised.
_PROMISES = [
    re.compile(r"\b(will|shall|'ll|’ll|going to)\s+(call|contact|reach out|get back|respond|reply|email|ring|phone|message|follow up)\b", re.I),
    re.compile(r"\b(has|have)\s+been\s+(notified|informed|alerted)\b", re.I),
    re.compile(r"\b(i|we)\s*(?:'ve|’ve|have)\s+(notified|informed|alerted|emailed|messaged)\b", re.I),
    re.compile(r"\bwithin\s+(?:\d+|a|an|one|two|three|24|48)\s*(?:hours?|hrs?|minutes?|mins?|business days?|working days?)\b", re.I),
    re.compile(r"\bwithin\s+(?:a|one|1)\s+day\b", re.I),
]
_SAVED = [
    re.compile(r"\b(i|we)\s*(?:'ve|’ve|have)\s+(?:just\s+)?(saved|recorded|submitted|logged|stored)\b", re.I),
    re.compile(r"\b(details|request|information|enquiry|inquiry)\b[^.!?]{0,40}?\b(has|have)\s+been\s+"
               r"(?:successfully\s+)?(saved|recorded|submitted|logged|stored)\b", re.I),
    re.compile(r"\bsuccessfully\s+(saved|recorded|submitted)\b", re.I),
]

_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_MULT = {"k": 1e3, "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "crore": 1e7, "crores": 1e7}
_AMOUNTS = [
    # currency first: INR 50,000 / Rs. 5 lakh / $2k / ₹3.2 lakh
    re.compile(r"(?:INR|Rs\.?|₹|US\$|USD|\$)\s*(\d[\d,]*(?:\.\d+)?)\s*(lakhs?|lacs?|crores?|k)?(?![\w])", re.I),
    # number then unit: 5 lakh / 3 crore
    re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(lakhs?|lacs?|crores?)\b", re.I),
    # number then currency word: 50,000 INR / 500 rupees / 500 dollars
    re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*()(?:INR|rupees|USD|dollars)\b", re.I),
]


def _to_float(raw: str) -> float:
    return float(raw.replace(",", ""))


def extract_amounts(text: str) -> list[float]:
    """Money amounts in `text`, normalised to plain numbers ('3.2 lakh' -> 320000)."""
    found: list[float] = []
    taken: list[tuple[int, int]] = []          # spans already counted, so one amount is never counted twice
    for pattern in _AMOUNTS:
        for m in pattern.finditer(text):
            if any(m.start() < end and start < m.end() for start, end in taken):
                continue
            taken.append(m.span())
            unit = (m.group(2) or "").lower()
            found.append(_to_float(m.group(1)) * _MULT.get(unit, 1))
    return found


def _numbers_in(text: str) -> list[float]:
    return [_to_float(n) for n in _NUMBER.findall(text)]


def _affirmative_sentences(reply: str) -> list[str]:
    return [s for s in _SENTENCES.split(reply) if s.strip() and not _NEGATION.search(s)]


def _any_saved(messages: list[dict[str, Any]]) -> bool:
    for m in messages:
        if m.get("role") != "tool":
            continue
        try:
            data = json.loads(m.get("content") or "")
        except (TypeError, ValueError):
            continue
        if isinstance(data, dict) and data.get("saved") is True:
            return True
    return False


def _grounded_numbers(messages: list[dict[str, Any]]) -> list[float]:
    """Numbers the reply is allowed to repeat: tool results and what the visitor said."""
    numbers: list[float] = []
    for m in messages:
        if m.get("role") in ("tool", "user") and isinstance(m.get("content"), str):
            numbers += _numbers_in(m["content"])
            numbers += extract_amounts(m["content"])      # so "5 lakh" from the visitor allows 500000
    return numbers


class ReplyGuard:
    def check(self, reply: str, messages: list[dict[str, Any]]) -> list[str]:
        """Return a list of problems (empty = reply is fine). `messages` includes this turn's tool results."""
        problems: list[str] = []
        sentences = _affirmative_sentences(reply)

        if any(p.search(s) for s in sentences for p in _BOOKED):
            problems.append("it says a meeting or consultation is booked or confirmed, but you can only "
                            "record a request that the team has not confirmed")
        if any(p.search(s) for s in sentences for p in _PROMISES):
            problems.append("it promises that the team will contact the visitor, says the team was notified, "
                            "or promises a response time, none of which you can guarantee")
        if any(p.search(s) for s in sentences for p in _SAVED) and not _any_saved(messages):
            problems.append("it says details were saved or recorded, but nothing has been saved")

        amounts = extract_amounts(reply)
        if amounts:
            allowed = _grounded_numbers(messages)
            if any(not any(abs(a - g) <= max(1.0, 0.01 * g) for g in allowed) for a in amounts):
                problems.append("it contains a price or amount that did not come from the estimate tool "
                                "or from the visitor, and Shellsort publishes no prices")
        return problems
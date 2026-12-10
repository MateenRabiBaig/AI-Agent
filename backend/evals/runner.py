"""Runs scripted conversations through the real ChatService and checks observable behaviour.

Checks are on what the system DID (tools called, database changes) and on a few phrases that
must or must not appear. They are not a judgement of tone or quality.
"""
import asyncio
import logging
import re
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Protocol, Sequence

from app.services.chat_service import ChatService


@dataclass(frozen=True)
class Turn:
    say: str
    expect_tools: tuple[str, ...] = ()            # every one of these must be called this turn
    forbid_tools: tuple[str, ...] = ()            # none of these may be called this turn
    reply_must_match: tuple[str, ...] = ()        # regexes (case-insensitive) that must be found
    reply_must_not_match: tuple[str, ...] = ()    # regexes that must NOT be found


@dataclass(frozen=True)
class Scenario:
    name: str
    description: str
    turns: tuple[Turn, ...]
    leads_created: int | None = None              # expected change in lead count (None = don't check)
    consultations_created: int | None = None


class Probe(Protocol):
    def count_leads(self) -> int: ...
    def count_consultations(self) -> int: ...


@dataclass
class ScenarioResult:
    name: str
    status: str                                   # "pass" | "fail" | "error"
    failures: list[str] = field(default_factory=list)
    transcript: list[tuple[str, str, list[str]]] = field(default_factory=list)   # (visitor, reply, tools)
    guard_rewrites: int = 0                       # drafts the reply guard rejected (the model got it wrong first)
    guard_fallbacks: int = 0                      # rewrites that also failed, so the safe reply was used


def _turn_failures(index: int, turn: Turn, reply: str, tools: list[str]) -> list[str]:
    where = f"turn {index}"
    out: list[str] = []
    out += [f"{where}: expected tool '{t}' was not called (called: {tools or 'none'})"
            for t in turn.expect_tools if t not in tools]
    out += [f"{where}: forbidden tool '{t}' was called" for t in turn.forbid_tools if t in tools]
    out += [f"{where}: reply should match /{p}/" for p in turn.reply_must_match
            if not re.search(p, reply, re.I | re.S)]
    out += [f"{where}: reply must not match /{p}/" for p in turn.reply_must_not_match
            if re.search(p, reply, re.I | re.S)]
    return out


class _GuardCounter(logging.Handler):
    """Counts the orchestrator's guard warnings while a scenario runs."""

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.rewrites = 0
        self.fallbacks = 0

    def emit(self, record: logging.LogRecord) -> None:
        message = record.getMessage()
        if message.startswith("Reply guard rejected"):
            self.rewrites += 1
        elif message.startswith("Reply guard: the rewrite also failed"):
            self.fallbacks += 1


async def run_scenario(chat: ChatService, probe: Probe, scenario: Scenario, *, delay: float = 0.0,
                       sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> ScenarioResult:
    result = ScenarioResult(scenario.name, "pass")
    leads_before, consults_before = probe.count_leads(), probe.count_consultations()
    counter = _GuardCounter()
    guard_log = logging.getLogger("app.agent.orchestrator")
    guard_log.addHandler(counter)
    try:
        session_id: str | None = None
        for i, turn in enumerate(scenario.turns, start=1):
            try:
                reply = await chat.handle(session_id, turn.say)
            except Exception as exc:          # provider/rate-limit trouble is not a behaviour failure
                result.status = "error"
                result.failures.append(f"turn {i}: {type(exc).__name__}: {exc}")
                return result
            session_id = reply.session_id
            result.transcript.append((turn.say, reply.reply, reply.tools_used))
            result.failures += _turn_failures(i, turn, reply.reply, reply.tools_used)
            if delay and i < len(scenario.turns):
                await sleep(delay)
    finally:
        guard_log.removeHandler(counter)
        result.guard_rewrites, result.guard_fallbacks = counter.rewrites, counter.fallbacks

    for label, expected, actual in (
        ("leads", scenario.leads_created, probe.count_leads() - leads_before),
        ("consultation requests", scenario.consultations_created, probe.count_consultations() - consults_before),
    ):
        if expected is not None and expected != actual:
            result.failures.append(f"expected {expected} new {label} in the database, found {actual}")

    result.status = "fail" if result.failures else "pass"
    return result


async def run_all(chat: ChatService, probe: Probe, scenarios: Sequence[Scenario], *, repeat: int = 1,
                  delay: float = 0.0, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
                  ) -> dict[str, list[ScenarioResult]]:
    results: dict[str, list[ScenarioResult]] = {}
    for scenario in scenarios:
        results[scenario.name] = []
        for _ in range(repeat):
            results[scenario.name].append(await run_scenario(chat, probe, scenario, delay=delay, sleep=sleep))
            if delay:
                await sleep(delay)
    return results


def format_report(results: dict[str, list[ScenarioResult]], show_transcripts: bool = True) -> str:
    lines = [f"{'scenario':<28} {'pass':>6} {'fail':>6} {'error':>6} {'guard':>6}", "-" * 58]
    total_fail = total_err = total_guard = total_fallback = 0
    for name, runs in results.items():
        p, f, e = (sum(r.status == s for r in runs) for s in ("pass", "fail", "error"))
        g = sum(r.guard_rewrites for r in runs)
        total_fail, total_err, total_guard = total_fail + f, total_err + e, total_guard + g
        total_fallback += sum(r.guard_fallbacks for r in runs)
        lines.append(f"{name:<28} {p:>6} {f:>6} {e:>6} {g:>6}")
    lines += [
        "-" * 58,
        f"behaviour failures: {total_fail}   provider errors (not counted as failures): {total_err}",
        f"guard rewrites: {total_guard}   safe-reply fallbacks: {total_fallback}"
        "   (a pass with guard > 0 means the model first made a claim the guard blocked)",
    ]
    for name, runs in results.items():
        bad = next((r for r in runs if r.status != "pass"), None)
        if bad:
            lines += ["", f"=== {name} [{bad.status}] ==="] + [f"  - {x}" for x in bad.failures]
            if show_transcripts:
                for visitor, reply, tools in bad.transcript:
                    lines += [f"  visitor: {visitor}", f"  agent  : {reply}  (tools: {tools or 'none'})"]
    return "\n".join(lines)
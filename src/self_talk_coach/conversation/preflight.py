"""Preflight: send one short partner turn to a model and report whether it answers, and how fast.

Used by `stc preflight` (compare providers) and by `stc talk` (fail fast before the first turn).
Found 2026-10-05: gateway models returned empty replies or 429s, and `stc talk` only showed it
turn by turn, after the learner had started.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

from self_talk_coach.conversation.partner import ChatClient, build_system_prompt, parse_partner_turn

PROBE_MESSAGES: list[dict[str, str]] = [
    {"role": "system", "content": build_system_prompt(None)},
    {
        "role": "user",
        "content": "Beginne das Gespräch mit einer kurzen Begrüßung und einer Frage.\n"
        "Frage an den Lerner (Bereich: Alltag): Wie war dein Tag?",
    },
]
_DETAIL_CHARS = 80


@dataclass(frozen=True)
class ProbeResult:
    provider: str
    model: str
    status: str  # ok | empty | format | error
    seconds: float
    detail: str

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def probe(
    client: ChatClient,
    model: str,
    *,
    timeout: float,
    provider: str = "gateway",
    clock: Callable[[], float] = time.monotonic,
) -> ProbeResult:
    """One partner turn with the real system prompt. `ok` only if the reply parses as a PartnerTurn."""
    start = clock()
    try:
        raw = client.complete(model, PROBE_MESSAGES, timeout)
    except Exception as exc:  # noqa: BLE001 — every failure is a probe result, never a crash
        return ProbeResult(provider, model, "error", clock() - start, f"{type(exc).__name__}: {exc}"[:200])
    seconds = clock() - start
    if not raw.strip():
        return ProbeResult(provider, model, "empty", seconds, "")
    try:
        turn = parse_partner_turn(raw)
    except ValueError:
        return ProbeResult(provider, model, "format", seconds, " ".join(raw.split())[:_DETAIL_CHARS])
    return ProbeResult(provider, model, "ok", seconds, turn.reply[:_DETAIL_CHARS])


def format_results(results: list[ProbeResult]) -> str:
    width = max((len(r.model) for r in results), default=5)
    lines = [f"{'provider':<9} {'model':<{width}} {'status':<6} {'s':>6}  reply / reason"]
    for r in results:
        lines.append(f"{r.provider:<9} {r.model:<{width}} {r.status:<6} {r.seconds:>6.1f}  {r.detail}")
    return "\n".join(lines)


def _reason(result: ProbeResult) -> str:
    return f"{result.model}: {result.status}" + (f" ({result.detail})" if result.detail else "")


@dataclass(frozen=True)
class PartnerChoice:
    primary: str | None  # None: no model answered, `stc talk` must stop
    fallback: str | None
    notice: str | None  # shown to the learner whenever the choice is not the configured one
    results: tuple[ProbeResult, ...]


def choose_partner_models(primary: str, fallback: str, run: Callable[[str], ProbeResult]) -> PartnerChoice:
    """Probe the primary; only if it fails, probe the fallback and use it for both slots.

    Using the fallback for both slots saves a timeout per turn on a primary known to be down.
    """
    first = run(primary)
    if first.ok:
        return PartnerChoice(primary, fallback, None, (first,))
    if fallback == primary:
        return PartnerChoice(None, None, f"KI-Partner nicht erreichbar. {_reason(first)}", (first,))
    second = run(fallback)
    if second.ok:
        notice = (
            f"[Hinweis] {primary} antwortet nicht ({first.status}"
            + (f": {first.detail}" if first.detail else "")
            + f"). Gespräch läuft mit {fallback}."
        )
        return PartnerChoice(fallback, fallback, notice, (first, second))
    return PartnerChoice(
        None, None, f"KI-Partner nicht erreichbar. {_reason(first)}; {_reason(second)}", (first, second)
    )

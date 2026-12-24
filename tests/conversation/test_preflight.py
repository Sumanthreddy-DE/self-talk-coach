import json
from types import SimpleNamespace

import pytest

from self_talk_coach.conversation.claude_client import ClaudeChatClient
from self_talk_coach.conversation.partner import PartnerFormatError
from self_talk_coach.conversation.preflight import (
    PROBE_MESSAGES,
    ProbeResult,
    choose_partner_models,
    format_results,
    probe,
)

GOOD = json.dumps({
    "reply": "Hallo! Wie war dein Tag?",
    "recast": None,
    "starter_phrase": "Mein Tag war …",
    "simpler_rephrase": "Wie geht es dir?",
    "topic_jump": False,
})


class FakeClock:
    def __init__(self, step: float) -> None:
        self.now = 0.0
        self.step = step

    def __call__(self) -> float:
        self.now += self.step
        return self.now


class FakeClient:
    def __init__(self, outcomes: dict[str, object]) -> None:
        self.outcomes = outcomes
        self.calls: list[tuple[str, float]] = []

    def complete(self, model, messages, timeout):
        self.calls.append((model, timeout))
        outcome = self.outcomes[model]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def test_probe_ok_reports_reply_and_time() -> None:
    result = probe(FakeClient({"m": GOOD}), "m", timeout=7.0, clock=FakeClock(0.5))
    assert result.status == "ok"
    assert result.ok
    assert result.seconds == pytest.approx(0.5)
    assert "Wie war dein Tag?" in result.detail


def test_probe_sends_partner_prompt_with_timeout() -> None:
    client = FakeClient({"m": GOOD})
    probe(client, "m", timeout=7.0, clock=FakeClock(0.1))
    assert client.calls == [("m", 7.0)]
    assert PROBE_MESSAGES[0]["role"] == "system"
    assert "JSON" in PROBE_MESSAGES[0]["content"]  # the real partner prompt, not a toy one


@pytest.mark.parametrize("raw", ["", "   \n"])
def test_probe_empty_reply_is_not_ok(raw: str) -> None:
    result = probe(FakeClient({"m": raw}), "m", timeout=5.0, clock=FakeClock(0.2))
    assert result.status == "empty"
    assert not result.ok


def test_probe_unparsable_reply_is_format() -> None:
    result = probe(FakeClient({"m": "Gerne, hier ist meine Antwort."}), "m", timeout=5.0, clock=FakeClock(0.2))
    assert result.status == "format"
    assert not result.ok
    assert "Gerne" in result.detail


def test_probe_exception_is_error_with_reason() -> None:
    result = probe(FakeClient({"m": RuntimeError("429 plan expired")}), "m", timeout=5.0, clock=FakeClock(0.2))
    assert result.status == "error"
    assert "RuntimeError" in result.detail
    assert "429 plan expired" in result.detail


def test_format_results_lists_every_probe() -> None:
    text = format_results([
        ProbeResult("dlab", "a", "ok", 1.234, "Hallo"),
        ProbeResult("dlab", "b", "empty", 0.5, ""),
    ])
    lines = text.splitlines()
    assert any("a" in line and "ok" in line and "1.2" in line for line in lines)
    assert any("b" in line and "empty" in line for line in lines)


def _ok(model: str) -> ProbeResult:
    return ProbeResult("dlab", model, "ok", 1.0, "Hallo")


def _bad(model: str) -> ProbeResult:
    return ProbeResult("dlab", model, "empty", 1.0, "")


def test_choose_keeps_primary_when_it_answers() -> None:
    choice = choose_partner_models("p", "f", lambda m: _ok(m))
    assert (choice.primary, choice.fallback) == ("p", "f")
    assert choice.notice is None
    assert [r.model for r in choice.results] == ["p"]  # fallback not probed: one call only


def test_choose_switches_to_fallback_with_visible_notice() -> None:
    choice = choose_partner_models("p", "f", lambda m: _bad(m) if m == "p" else _ok(m))
    assert (choice.primary, choice.fallback) == ("f", "f")
    assert choice.notice is not None
    assert "p" in choice.notice and "f" in choice.notice and "empty" in choice.notice


def test_choose_fails_when_both_fail() -> None:
    choice = choose_partner_models("p", "f", lambda m: _bad(m))
    assert choice.primary is None
    assert choice.notice is not None and "p" in choice.notice and "f" in choice.notice


def test_choose_same_model_probed_once() -> None:
    calls: list[str] = []

    def run(m: str) -> ProbeResult:
        calls.append(m)
        return _bad(m)

    choice = choose_partner_models("p", "p", run)
    assert calls == ["p"]
    assert choice.primary is None


class FakeMessages:
    def __init__(self, response) -> None:
        self.response = response
        self.kwargs: dict = {}

    def create(self, **kwargs):
        self.kwargs = kwargs
        return self.response


def _sdk(response):
    messages = FakeMessages(response)
    return SimpleNamespace(messages=messages), messages


def test_claude_client_moves_system_prompt_and_joins_text() -> None:
    response = SimpleNamespace(
        stop_reason="end_turn",
        content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=GOOD)],
    )
    sdk, messages = _sdk(response)
    client = ClaudeChatClient(sdk=sdk)
    raw = client.complete("claude-sonnet-5-5", PROBE_MESSAGES, 9.0)
    assert raw == GOOD
    assert messages.kwargs["system"] == PROBE_MESSAGES[0]["content"]
    assert all(m["role"] != "system" for m in messages.kwargs["messages"])
    assert messages.kwargs["timeout"] == 9.0
    assert messages.kwargs["model"] == "claude-sonnet-5-5"
    assert "temperature" not in messages.kwargs  # Sonnet 5.5 rejects non-default sampling


def test_claude_client_refusal_raises() -> None:
    sdk, _ = _sdk(SimpleNamespace(stop_reason="refusal", content=[]))
    with pytest.raises(PartnerFormatError):
        ClaudeChatClient(sdk=sdk).complete("claude-sonnet-5-5", PROBE_MESSAGES, 9.0)


def test_claude_client_max_tokens_override() -> None:
    response = SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text="x")])
    sdk, messages = _sdk(response)
    ClaudeChatClient(max_tokens=3000, sdk=sdk).complete("claude-sonnet-5-5", PROBE_MESSAGES, 9.0)
    assert messages.kwargs["max_tokens"] == 3000

import json

import pytest
import typer
from typer.testing import CliRunner

from self_talk_coach import cli
from self_talk_coach.cli import app, talk_partner_models

GOOD = json.dumps({"reply": "Hallo! Wie war dein Tag?", "recast": None, "starter_phrase": "Mein Tag …",
                   "simpler_rephrase": "Wie geht's?", "topic_jump": False})


class FakeClient:
    def __init__(self, outcomes: dict[str, object]) -> None:
        self.outcomes = outcomes
        self.calls: list[str] = []

    def complete(self, model, messages, timeout):
        self.calls.append(model)
        outcome = self.outcomes.get(model, "")
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def test_talk_partner_models_keeps_working_primary_quietly() -> None:
    shown: list[str] = []
    assert talk_partner_models(FakeClient({"p": GOOD}), "p", "f", shown.append) == ("p", "f")
    assert not any("Hinweis" in line for line in shown)


def test_talk_partner_models_switches_with_notice() -> None:
    shown: list[str] = []
    client = FakeClient({"p": "", "f": GOOD})
    assert talk_partner_models(client, "p", "f", shown.append) == ("f", "f")
    assert any("[Hinweis]" in line and "p" in line and "f" in line for line in shown)


def test_talk_partner_models_exits_when_nothing_answers() -> None:
    shown: list[str] = []
    with pytest.raises(typer.Exit) as info:
        talk_partner_models(FakeClient({"p": RuntimeError("429"), "f": ""}), "p", "f", shown.append)
    assert info.value.exit_code == 1
    assert any("429" in line and "stc preflight" in line for line in shown)


@pytest.fixture
def gateway_env(monkeypatch):
    monkeypatch.setenv("GATEWAY_BASE_URL", "https://gw.example/v1")
    monkeypatch.setenv("GATEWAY_API_KEY", "g")
    monkeypatch.setenv("STC_PARTNER_MODEL", "p")
    monkeypatch.setenv("STC_FALLBACK_MODEL", "f")
    monkeypatch.setenv("STC_REPORT_MODEL", "f")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")


def test_preflight_command_probes_configured_and_candidate_models(gateway_env, monkeypatch) -> None:
    client = FakeClient({"p": GOOD, "f": GOOD})
    monkeypatch.setattr(cli, "gateway_chat_client", lambda url, key: client)
    result = CliRunner().invoke(app, ["preflight"])
    assert result.exit_code == 0, result.output
    assert client.calls[:2] == ["p", "f"]
    assert "space-bunny" in client.calls and "glm-5-3" in client.calls
    assert "empty" in result.output  # the candidates answered "" in this fake
    assert "ANTHROPIC_API_KEY" in result.output  # Claude API skipped visibly, never silently


def test_preflight_command_runs_claude_api_with_key(gateway_env, monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    claude = FakeClient({"claude-sonnet-5-5": GOOD})
    monkeypatch.setattr(cli, "gateway_chat_client", lambda url, key: FakeClient({}))
    monkeypatch.setattr(cli, "claude_chat_client", lambda key: claude)
    result = CliRunner().invoke(app, ["preflight", "-m", "p", "--claude-model", "claude-sonnet-5-5", "--runs", "2"])
    assert claude.calls == ["claude-sonnet-5-5", "claude-sonnet-5-5"]
    assert "claude-api" in result.output
    assert result.exit_code == 1  # the configured partner model p did not answer


def test_preflight_command_needs_gateway(monkeypatch) -> None:
    monkeypatch.setenv("GATEWAY_BASE_URL", "")
    monkeypatch.setenv("GATEWAY_API_KEY", "")
    result = CliRunner().invoke(app, ["preflight"])
    assert result.exit_code == 1
    assert "GATEWAY_BASE_URL" in result.output


def test_talk_chat_client_follows_provider(monkeypatch) -> None:
    from self_talk_coach.conversation.config import TalkConfig

    made: list[tuple] = []
    monkeypatch.setattr(cli, "gateway_chat_client", lambda url, key, **kw: made.append(("gateway", url, kw)) or "g")
    monkeypatch.setattr(cli, "claude_chat_client", lambda key, **kw: made.append(("claude", key, kw)) or "c")
    base = {"DEEPGRAM_API_KEY": "d", "STC_QUESTION_BANKS": "x.md"}
    gw = TalkConfig.from_env({**base, "GATEWAY_BASE_URL": "u", "GATEWAY_API_KEY": "g"})
    cl = TalkConfig.from_env({**base, "STC_LLM_PROVIDER": "claude", "ANTHROPIC_API_KEY": "k"})
    assert cli.talk_chat_client(gw) == "g"
    assert cli.talk_chat_client(cl) == "c"
    assert cli.talk_chat_client(cl, max_tokens=3000) == "c"
    assert made[-1] == ("claude", "k", {"max_tokens": 3000})


def test_preflight_command_claude_provider_judges_talk_by_claude_api(gateway_env, monkeypatch) -> None:
    monkeypatch.setenv("STC_LLM_PROVIDER", "claude")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("STC_PARTNER_MODEL", "claude-sonnet-5-5")
    monkeypatch.setenv("STC_FALLBACK_MODEL", "claude-haiku-5-5")
    monkeypatch.setenv("STC_REPORT_MODEL", "claude-sonnet-5-5")
    monkeypatch.setattr(cli, "gateway_chat_client", lambda url, key: FakeClient({}))
    claude = FakeClient({"claude-sonnet-5-5": GOOD, "claude-haiku-5-5": GOOD})
    monkeypatch.setattr(cli, "claude_chat_client", lambda key: claude)
    result = CliRunner().invoke(app, ["preflight", "-m", "x"])
    assert result.exit_code == 0, result.output
    assert claude.calls == ["claude-sonnet-5-5", "claude-haiku-5-5"]

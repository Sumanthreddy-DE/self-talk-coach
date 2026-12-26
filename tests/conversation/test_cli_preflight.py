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


def test_preflight_command_probes_configured_and_candidate_models(gateway_env, monkeypatch) -> None:
    client = FakeClient({"p": GOOD, "f": GOOD})
    monkeypatch.setattr(cli, "gateway_chat_client", lambda url, key: client)
    result = CliRunner().invoke(app, ["preflight"])
    assert result.exit_code == 0, result.output
    assert client.calls[:2] == ["p", "f"]
    assert {"deepseek-v4-pro", "gpt-6-3-astra", "glm-5-3"} <= set(client.calls)
    assert "empty" in result.output  # the candidates answered "" in this fake


def test_preflight_command_fails_when_talk_models_do_not_answer(gateway_env, monkeypatch) -> None:
    client = FakeClient({"p": RuntimeError("429"), "f": ""})
    monkeypatch.setattr(cli, "gateway_chat_client", lambda url, key: client)
    result = CliRunner().invoke(app, ["preflight", "-m", "p", "-m", "f", "--runs", "2"])
    assert client.calls == ["p", "p", "f", "f"]
    assert result.exit_code == 1
    assert "stc talk würde nicht starten" in result.output


def test_preflight_command_other_models_give_no_false_alarm(gateway_env, monkeypatch) -> None:
    """Review 2026-12-26: `-m X` alone ended with "würde nicht starten" and exit 1."""
    client = FakeClient({"glm-5-3": GOOD})
    monkeypatch.setattr(cli, "gateway_chat_client", lambda url, key: client)
    result = CliRunner().invoke(app, ["preflight", "-m", "glm-5-3"])
    assert result.exit_code == 0, result.output
    assert "nicht geprüft" in result.output
    assert "würde nicht starten" not in result.output


def test_preflight_command_needs_gateway(monkeypatch) -> None:
    monkeypatch.setenv("GATEWAY_BASE_URL", "")
    monkeypatch.setenv("GATEWAY_API_KEY", "")
    result = CliRunner().invoke(app, ["preflight"])
    assert result.exit_code == 1
    assert "GATEWAY_BASE_URL" in result.output


def test_preflight_command_one_failed_talk_model_gives_no_verdict(gateway_env, monkeypatch) -> None:
    client = FakeClient({"p": RuntimeError("429")})
    monkeypatch.setattr(cli, "gateway_chat_client", lambda url, key: client)
    result = CliRunner().invoke(app, ["preflight", "-m", "p"])
    assert result.exit_code == 0, result.output
    assert "nicht beide dabei" in result.output

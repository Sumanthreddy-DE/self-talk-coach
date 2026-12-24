from pathlib import Path

import pytest

from self_talk_coach.conversation.config import ConfigError, TalkConfig
from self_talk_coach.conversation.help_ladder import LadderTimings

BASE = {
    "DEEPGRAM_API_KEY": "dg",
    "GATEWAY_BASE_URL": "https://gw.example/v1",
    "GATEWAY_API_KEY": "gw",
    "STC_QUESTION_BANKS": "C:/a/bank1.md;C:/b/bank2.md",
}


def test_defaults_and_parsing() -> None:
    cfg = TalkConfig.from_env(BASE)
    assert cfg.partner_model == "deepseek-v4-pro"
    assert cfg.fallback_model == "claude-sonnet-5"
    assert cfg.tts_voice == "de-DE-SeraphinaMultilingualNeural"
    assert cfg.question_banks == (Path("C:/a/bank1.md"), Path("C:/b/bank2.md"))
    assert cfg.ladder == LadderTimings()


def test_overrides() -> None:
    cfg = TalkConfig.from_env({**BASE, "STC_PARTNER_MODEL": "m", "STC_LADDER_SECONDS": "3,6,9"})
    assert cfg.partner_model == "m"
    assert cfg.ladder == LadderTimings(3, 6, 9)


@pytest.mark.parametrize("missing", ["DEEPGRAM_API_KEY", "GATEWAY_BASE_URL", "GATEWAY_API_KEY", "STC_QUESTION_BANKS"])
def test_missing_required_names_the_variable(missing: str) -> None:
    env = {k: v for k, v in BASE.items() if k != missing}
    with pytest.raises(ConfigError, match=missing):
        TalkConfig.from_env(env)


def test_phrase_sections_default_and_override() -> None:
    assert TalkConfig.from_env(BASE).phrase_sections == ("Daily Life In Germany", "Office German", "Szenario")
    cfg = TalkConfig.from_env({**BASE, "STC_PHRASE_SECTIONS": " Beim Arzt ; ;Office "})
    assert cfg.phrase_sections == ("Beim Arzt", "Office")
    assert TalkConfig.from_env({**BASE, "STC_PHRASE_SECTIONS": ""}).phrase_sections == ()


def test_report_model_and_mein_tag_ladder_defaults() -> None:
    cfg = TalkConfig.from_env(BASE)
    assert cfg.report_model == "claude-sonnet-5"
    assert cfg.mein_tag_ladder == LadderTimings(15.0, 25.0, 35.0)


def test_mein_tag_ladder_from_env_and_invalid() -> None:
    cfg = TalkConfig.from_env({**BASE, "STC_MEIN_TAG_LADDER_SECONDS": "10,20,30", "STC_REPORT_MODEL": "m"})
    assert cfg.mein_tag_ladder == LadderTimings(10.0, 20.0, 30.0)
    assert cfg.report_model == "m"
    with pytest.raises(ConfigError, match="STC_MEIN_TAG_LADDER_SECONDS"):
        TalkConfig.from_env({**BASE, "STC_MEIN_TAG_LADDER_SECONDS": "30,20,10"})


def test_analyze_config_needs_only_the_gateway() -> None:
    from self_talk_coach.conversation.config import AnalyzeConfig

    cfg = AnalyzeConfig.from_env({"GATEWAY_BASE_URL": " https://gw.example/v1 ", "GATEWAY_API_KEY": "gw"})
    assert cfg.gateway_base_url == "https://gw.example/v1"
    assert cfg.report_model == "claude-sonnet-5"
    assert AnalyzeConfig.from_env({**BASE, "STC_REPORT_MODEL": "m"}).report_model == "m"


def test_analyze_config_names_missing_keys() -> None:
    from self_talk_coach.conversation.config import AnalyzeConfig

    with pytest.raises(ConfigError, match="GATEWAY_API_KEY"):
        AnalyzeConfig.from_env({"GATEWAY_BASE_URL": "u", "DEEPGRAM_API_KEY": "dg"})


def test_preflight_config_models_and_optional_claude_key() -> None:
    from self_talk_coach.conversation.config import PreflightConfig

    cfg = PreflightConfig.from_env({"GATEWAY_BASE_URL": "u", "GATEWAY_API_KEY": "g"})
    assert cfg.gateway_models == ("deepseek-v4-pro", "claude-sonnet-5")  # partner, fallback, report deduplicated
    assert cfg.anthropic_api_key == ""
    cfg = PreflightConfig.from_env({"GATEWAY_BASE_URL": "u", "GATEWAY_API_KEY": "g", "STC_PARTNER_MODEL": "p",
                                    "STC_FALLBACK_MODEL": "f", "STC_REPORT_MODEL": "r", "ANTHROPIC_API_KEY": " k "})
    assert cfg.gateway_models == ("p", "f", "r")
    assert cfg.anthropic_api_key == "k"


def test_preflight_config_names_missing_gateway() -> None:
    from self_talk_coach.conversation.config import PreflightConfig

    with pytest.raises(ConfigError, match="GATEWAY_BASE_URL"):
        PreflightConfig.from_env({"GATEWAY_API_KEY": "g"})


def test_claude_provider_needs_anthropic_key_not_gateway() -> None:
    env = {k: v for k, v in BASE.items() if not k.startswith("GATEWAY")}
    cfg = TalkConfig.from_env({**env, "STC_LLM_PROVIDER": " Claude ", "ANTHROPIC_API_KEY": "k"})
    assert cfg.llm_provider == "claude"
    assert cfg.anthropic_api_key == "k"
    assert (cfg.partner_model, cfg.fallback_model, cfg.report_model) == (
        "claude-sonnet-5-5", "claude-haiku-5-5", "claude-sonnet-5-5")
    with pytest.raises(ConfigError, match="ANTHROPIC_API_KEY"):
        TalkConfig.from_env({**env, "STC_LLM_PROVIDER": "claude"})


def test_gateway_is_the_default_provider() -> None:
    assert TalkConfig.from_env(BASE).llm_provider == "gateway"


def test_unknown_provider_is_an_error() -> None:
    with pytest.raises(ConfigError, match="STC_LLM_PROVIDER"):
        TalkConfig.from_env({**BASE, "STC_LLM_PROVIDER": "deepseek"})


def test_preflight_config_claude_provider_moves_configured_models() -> None:
    from self_talk_coach.conversation.config import PreflightConfig

    cfg = PreflightConfig.from_env({"GATEWAY_BASE_URL": "u", "GATEWAY_API_KEY": "g", "STC_LLM_PROVIDER": "claude",
                                    "ANTHROPIC_API_KEY": "k"})
    assert cfg.llm_provider == "claude"
    assert cfg.claude_models == ("claude-sonnet-5-5", "claude-haiku-5-5")
    assert cfg.gateway_models == ("deepseek-v4-pro", "claude-sonnet-5")  # gateway defaults, for comparison
    gw = PreflightConfig.from_env({"GATEWAY_BASE_URL": "u", "GATEWAY_API_KEY": "g"})
    assert gw.claude_models == ("claude-sonnet-5-5", "claude-haiku-5-5")

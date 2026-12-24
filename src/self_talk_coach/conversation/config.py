"""Conversation settings from environment (.env)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from self_talk_coach.conversation.help_ladder import LadderTimings

# Bank sections holding phrases the learner should say; the partner role-plays a situation for them.
_DEFAULT_PHRASE_SECTIONS = "Daily Life In Germany;Office German;Szenario"
DEFAULT_PARTNER_MODEL = "deepseek-v4-pro"
DEFAULT_FALLBACK_MODEL = "claude-sonnet-5"
DEFAULT_REPORT_MODEL = "claude-sonnet-5"
# STC_LLM_PROVIDER=claude: the partner and the session report call the Claude API directly.
CLAUDE_PARTNER_MODEL = "claude-sonnet-5-5"
CLAUDE_FALLBACK_MODEL = "claude-haiku-5-5"
CLAUDE_REPORT_MODEL = "claude-sonnet-5-5"
_PROVIDERS = ("gateway", "claude")
_REQUIRED_BASE = ("DEEPGRAM_API_KEY", "STC_QUESTION_BANKS")
_REQUIRED_BY_PROVIDER = {
    "gateway": ("GATEWAY_BASE_URL", "GATEWAY_API_KEY"),
    "claude": ("ANTHROPIC_API_KEY",),
}


class ConfigError(Exception):
    """A required setting is missing or invalid."""


@dataclass(frozen=True)
class TalkConfig:
    deepgram_api_key: str
    gateway_base_url: str
    gateway_api_key: str
    partner_model: str
    fallback_model: str
    tts_voice: str
    question_banks: tuple[Path, ...]
    ladder: LadderTimings
    phrase_sections: tuple[str, ...]
    report_model: str
    mein_tag_ladder: LadderTimings
    llm_provider: str = "gateway"
    anthropic_api_key: str = ""

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> TalkConfig:
        provider = env.get("STC_LLM_PROVIDER", "gateway").strip().lower() or "gateway"
        if provider not in _PROVIDERS:
            raise ConfigError(f"STC_LLM_PROVIDER: {provider!r} is not one of {', '.join(_PROVIDERS)}")
        required = (*_REQUIRED_BASE, *_REQUIRED_BY_PROVIDER[provider])
        missing = [name for name in required if not env.get(name, "").strip()]
        if missing:
            raise ConfigError(f"Missing in .env: {', '.join(missing)}")
        try:
            ladder = LadderTimings.from_csv(env.get("STC_LADDER_SECONDS", "4,8,12"))
        except ValueError as exc:
            raise ConfigError(f"STC_LADDER_SECONDS: {exc}") from exc
        try:
            mein_tag_ladder = LadderTimings.from_csv(env.get("STC_MEIN_TAG_LADDER_SECONDS", "15,25,35"))
        except ValueError as exc:
            raise ConfigError(f"STC_MEIN_TAG_LADDER_SECONDS: {exc}") from exc
        claude = provider == "claude"
        return cls(
            deepgram_api_key=env["DEEPGRAM_API_KEY"].strip(),
            gateway_base_url=env.get("GATEWAY_BASE_URL", "").strip(),
            gateway_api_key=env.get("GATEWAY_API_KEY", "").strip(),
            partner_model=env.get("STC_PARTNER_MODEL", CLAUDE_PARTNER_MODEL if claude else DEFAULT_PARTNER_MODEL),
            fallback_model=env.get(
                "STC_FALLBACK_MODEL", CLAUDE_FALLBACK_MODEL if claude else DEFAULT_FALLBACK_MODEL
            ),
            tts_voice=env.get("STC_TTS_VOICE", "de-DE-SeraphinaMultilingualNeural"),
            question_banks=tuple(Path(p.strip()) for p in env["STC_QUESTION_BANKS"].split(";") if p.strip()),
            ladder=ladder,
            phrase_sections=tuple(
                name.strip()
                for name in env.get("STC_PHRASE_SECTIONS", _DEFAULT_PHRASE_SECTIONS).split(";")
                if name.strip()
            ),
            report_model=env.get("STC_REPORT_MODEL", CLAUDE_REPORT_MODEL if claude else DEFAULT_REPORT_MODEL),
            mein_tag_ladder=mein_tag_ladder,
            llm_provider=provider,
            anthropic_api_key=env.get("ANTHROPIC_API_KEY", "").strip(),
        )


_ANALYZE_REQUIRED = ("GATEWAY_BASE_URL", "GATEWAY_API_KEY")


@dataclass(frozen=True)
class AnalyzeConfig:
    """Settings for `stc analyze`: the gateway and the report model only (no Deepgram, no question banks)."""

    gateway_base_url: str
    gateway_api_key: str
    report_model: str

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> AnalyzeConfig:
        missing = [name for name in _ANALYZE_REQUIRED if not env.get(name, "").strip()]
        if missing:
            raise ConfigError(f"Missing in .env: {', '.join(missing)}")
        return cls(
            gateway_base_url=env["GATEWAY_BASE_URL"].strip(),
            gateway_api_key=env["GATEWAY_API_KEY"].strip(),
            report_model=env.get("STC_REPORT_MODEL", DEFAULT_REPORT_MODEL),
        )


@dataclass(frozen=True)
class PreflightConfig:
    """Settings for `stc preflight`: the gateway, the configured models, and an optional Claude API key."""

    gateway_base_url: str
    gateway_api_key: str
    llm_provider: str
    partner_model: str
    fallback_model: str
    report_model: str
    anthropic_api_key: str  # "" → the Claude API probe is skipped with a visible line

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> PreflightConfig:
        missing = [name for name in _ANALYZE_REQUIRED if not env.get(name, "").strip()]
        if missing:
            raise ConfigError(f"Missing in .env: {', '.join(missing)}")
        provider = env.get("STC_LLM_PROVIDER", "gateway").strip().lower() or "gateway"
        if provider not in _PROVIDERS:
            raise ConfigError(f"STC_LLM_PROVIDER: {provider!r} is not one of {', '.join(_PROVIDERS)}")
        claude = provider == "claude"
        return cls(
            gateway_base_url=env["GATEWAY_BASE_URL"].strip(),
            gateway_api_key=env["GATEWAY_API_KEY"].strip(),
            llm_provider=provider,
            partner_model=env.get("STC_PARTNER_MODEL", CLAUDE_PARTNER_MODEL if claude else DEFAULT_PARTNER_MODEL),
            fallback_model=env.get(
                "STC_FALLBACK_MODEL", CLAUDE_FALLBACK_MODEL if claude else DEFAULT_FALLBACK_MODEL
            ),
            report_model=env.get("STC_REPORT_MODEL", CLAUDE_REPORT_MODEL if claude else DEFAULT_REPORT_MODEL),
            anthropic_api_key=env.get("ANTHROPIC_API_KEY", "").strip(),
        )

    @property
    def _configured(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((self.partner_model, self.fallback_model, self.report_model)))

    @property
    def gateway_models(self) -> tuple[str, ...]:
        """Configured models when stc talk uses the gateway, else the gateway defaults for comparison."""
        if self.llm_provider == "gateway":
            return self._configured
        return tuple(dict.fromkeys((DEFAULT_PARTNER_MODEL, DEFAULT_FALLBACK_MODEL, DEFAULT_REPORT_MODEL)))

    @property
    def claude_models(self) -> tuple[str, ...]:
        if self.llm_provider == "claude":
            return self._configured
        return tuple(dict.fromkeys((CLAUDE_PARTNER_MODEL, CLAUDE_FALLBACK_MODEL, CLAUDE_REPORT_MODEL)))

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
_REQUIRED = ("DEEPGRAM_API_KEY", "GATEWAY_BASE_URL", "GATEWAY_API_KEY", "STC_QUESTION_BANKS")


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

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> TalkConfig:
        missing = [name for name in _REQUIRED if not env.get(name, "").strip()]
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
        return cls(
            deepgram_api_key=env["DEEPGRAM_API_KEY"].strip(),
            gateway_base_url=env["GATEWAY_BASE_URL"].strip(),
            gateway_api_key=env["GATEWAY_API_KEY"].strip(),
            partner_model=env.get("STC_PARTNER_MODEL", DEFAULT_PARTNER_MODEL),
            fallback_model=env.get("STC_FALLBACK_MODEL", DEFAULT_FALLBACK_MODEL),
            tts_voice=env.get("STC_TTS_VOICE", "de-DE-SeraphinaMultilingualNeural"),
            question_banks=tuple(Path(p.strip()) for p in env["STC_QUESTION_BANKS"].split(";") if p.strip()),
            ladder=ladder,
            phrase_sections=tuple(
                name.strip()
                for name in env.get("STC_PHRASE_SECTIONS", _DEFAULT_PHRASE_SECTIONS).split(";")
                if name.strip()
            ),
            report_model=env.get("STC_REPORT_MODEL", DEFAULT_REPORT_MODEL),
            mein_tag_ladder=mein_tag_ladder,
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
    """Settings for `stc preflight`: the gateway, its configured models, and an optional Claude API key."""

    gateway_base_url: str
    gateway_api_key: str
    partner_model: str
    fallback_model: str
    report_model: str
    anthropic_api_key: str  # "" → the Claude API probe is skipped with a visible line

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> PreflightConfig:
        missing = [name for name in _ANALYZE_REQUIRED if not env.get(name, "").strip()]
        if missing:
            raise ConfigError(f"Missing in .env: {', '.join(missing)}")
        return cls(
            gateway_base_url=env["GATEWAY_BASE_URL"].strip(),
            gateway_api_key=env["GATEWAY_API_KEY"].strip(),
            partner_model=env.get("STC_PARTNER_MODEL", DEFAULT_PARTNER_MODEL),
            fallback_model=env.get("STC_FALLBACK_MODEL", DEFAULT_FALLBACK_MODEL),
            report_model=env.get("STC_REPORT_MODEL", DEFAULT_REPORT_MODEL),
            anthropic_api_key=env.get("ANTHROPIC_API_KEY", "").strip(),
        )

    @property
    def gateway_models(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((self.partner_model, self.fallback_model, self.report_model)))

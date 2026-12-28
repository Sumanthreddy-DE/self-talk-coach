from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Self

from self_talk_coach.conversation.config import (
    DEFAULT_FALLBACK_MODEL,
    DEFAULT_PARTNER_MODEL,
    DEFAULT_REPORT_MODEL,
    ConfigError,
)

DEFAULT_SKIP = (
    "STATE*.md", "README.md", "START-HERE*.md", "DESIGN.md", "**/diary/**",
    "*morning-practice*.md", "*intake*.md", "daily-homework-template.md", "daily-workflow.md",
    "progress-tracker.md", "wortschatz.md", "**/tools/**", "_*", "**/node_modules/**",
)


def _split(value: str) -> tuple[str, ...]:
    return tuple(s.strip() for s in value.split(";") if s.strip())


@dataclass(frozen=True)
class PracticeConfig:
    roots: tuple[Path, ...]
    skip: tuple[str, ...] = DEFAULT_SKIP
    data_dir: Path = Path("data/practice")
    port: int = 8791
    tts_voice_de: str = "de-DE-SeraphinaMultilingualNeural"
    tts_voice_en: str = "en-US-AvaMultilingualNeural"
    partner_model: str = DEFAULT_PARTNER_MODEL
    fallback_model: str = DEFAULT_FALLBACK_MODEL
    report_model: str = DEFAULT_REPORT_MODEL
    gateway_base_url: str = ""
    gateway_api_key: str = field(default="", repr=False)
    deepgram_api_key: str = field(default="", repr=False)

    @property
    def topic_map(self) -> Path:
        return self.data_dir / "topic-map.toml"

    @property
    def questions(self) -> Path:
        return self.data_dir / "questions.toml"

    @property
    def answers(self) -> Path:
        return self.data_dir / "answers.toml"

    @property
    def translations(self) -> Path:
        return self.data_dir / "translations.json"

    @property
    def login(self) -> Path:
        return self.data_dir / "login.json"

    @property
    def speech(self) -> Path:
        return self.data_dir / "speech"

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Self:
        roots = tuple(Path(p).expanduser().absolute() for p in _split(env.get("STC_PRACTICE_ROOTS", "")))
        if not roots or not all(root.is_dir() for root in roots):
            raise ConfigError("STC_PRACTICE_ROOTS must name existing folders")
        if len({root.name for root in roots}) != len(roots):
            raise ConfigError("STC_PRACTICE_ROOTS needs distinct folder names for topic ids")
        port = env.get("STC_WEB_PORT", str(cls.port)).strip()
        if not port.isdecimal() or len(port) > 5 or not 1 <= int(port) <= 65535:
            raise ConfigError("STC_WEB_PORT must be between 1 and 65535")
        return cls(
            roots=roots, port=int(port),
            skip=_split(env["STC_PRACTICE_SKIP"]) if "STC_PRACTICE_SKIP" in env else DEFAULT_SKIP,
            tts_voice_de=env.get("STC_TTS_VOICE", cls.tts_voice_de),
            tts_voice_en=env.get("STC_TTS_VOICE_EN", cls.tts_voice_en),
            partner_model=env.get("STC_PARTNER_MODEL", cls.partner_model),
            fallback_model=env.get("STC_FALLBACK_MODEL", cls.fallback_model),
            report_model=env.get("STC_REPORT_MODEL", cls.report_model),
            gateway_base_url=env.get("GATEWAY_BASE_URL", "").strip(),
            gateway_api_key=env.get("GATEWAY_API_KEY", "").strip(),
            deepgram_api_key=env.get("DEEPGRAM_API_KEY", "").strip(),
        )

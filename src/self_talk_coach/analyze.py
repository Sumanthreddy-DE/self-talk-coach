"""Self-talk analysis: one LLM call per recording, every quote checked against its segment (ADR 0006).

Turns the Whisper segments of a transcribed recording into pending learning candidates
(corrections, phrase upgrades, English -> German), each linked to the segment it quotes.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field, ValidationError, field_validator

from self_talk_coach.conversation.partner import ChatClient
from self_talk_coach.conversation.report_llm import (
    CATEGORIES,
    ReportFormatError,
    contains_quote,
    same_words,
)
from self_talk_coach.db import (
    get_media_file_by_id,
    get_transcript_by_media_file_id,
    list_media_files_for_analysis,
    list_transcript_segments,
    replace_transcript_candidates,
    update_media_file_status,
)
from self_talk_coach.domain import (
    AnalysisOutcome,
    CandidateType,
    MediaStatus,
    NewSegmentCandidate,
    TranscriptStatus,
)

Segment = Mapping[str, Any]
ANALYSIS_TIMEOUT_SECONDS = 180.0

_SYSTEM = f"""You analyse a spoken German monologue of a B1 learner talking to himself (self-talk video).
The text is speech-to-text output, split into numbered segments: lines look like "[S4] text" (segment 4).
Return ONLY a JSON object with these keys:
- "errors": real grammar or word errors: {{"segment": int, "original": str, "corrected": str,
  "category": one of {list(CATEGORIES)}, "explanation": str}}
  "explanation": English, max 12 words. Skip filler (äh, also, okay), errors the learner corrected himself, and
  unclear words that may be speech-to-text noise. Capitalisation and punctuation come from speech-to-text,
  not from the learner: never report them.
- "phrasings": correct but unnatural sentences: {{"segment": int, "original": str, "better": str}}
- "english": English words or phrases the learner used: {{"segment": int, "english": str, "german": str}}
"original" and "english" must be copied character for character from ONE segment, the one you name.
Use empty lists when there is nothing to report."""

_FENCE = re.compile(r"`{3}(?:json)?")
_OBJECT = re.compile(r"\{.*\}", re.DOTALL)


class SegmentError(BaseModel):
    segment: int
    original: str
    corrected: str
    category: str
    explanation: str = ""

    @field_validator("category")
    @classmethod
    def _known_category(cls, value: str) -> str:
        return value if value in CATEGORIES else "Sonstiges"


class SegmentPhrasing(BaseModel):
    segment: int
    original: str
    better: str


class SegmentEnglish(BaseModel):
    segment: int
    english: str
    german: str


class SegmentFindings(BaseModel):
    errors: list[SegmentError] = Field(default_factory=list)
    phrasings: list[SegmentPhrasing] = Field(default_factory=list)
    english: list[SegmentEnglish] = Field(default_factory=list)

    def count(self) -> int:
        return len(self.errors) + len(self.phrasings) + len(self.english)


@dataclass
class AnalyzeDeps:
    conn: sqlite3.Connection
    client: ChatClient
    model: str
    status: Callable[[str], None] = print


@dataclass(frozen=True)
class AnalysisRunResult:
    media_file_id: int
    outcome: AnalysisOutcome
    candidates: int = 0  # newly stored; a finding already decided in review is not stored again
    dropped: int = 0
    error_message: str | None = None


def build_messages(segments: Sequence[Segment]) -> list[dict[str, str]]:
    lines = "\n".join(f"[S{n}] {s['text'].strip()}" for n, s in enumerate(segments, start=1))
    return [{"role": "system", "content": _SYSTEM}, {"role": "user", "content": lines}]


def parse_segment_findings(raw: str) -> SegmentFindings:
    if not raw.strip():
        raise ReportFormatError("empty answer from the model (gateway timeout? long recording?)")
    match = _OBJECT.search(_FENCE.sub("", raw))
    if not match:
        raise ReportFormatError(f"No JSON object in: {raw[:80]!r}")
    try:
        return SegmentFindings.model_validate_json(match.group(0))
    except ValidationError as exc:
        raise ReportFormatError(str(exc)) from exc


def verify_segment_findings(
    findings: SegmentFindings, segments: Sequence[Segment]
) -> tuple[SegmentFindings, int]:
    """Keep only findings whose quote is in the segment they name: no candidate quotes words never said."""
    texts = {n: s["text"] for n, s in enumerate(segments, start=1)}

    def said(segment: int, quote: str) -> bool:
        return segment in texts and contains_quote(texts[segment], quote)

    kept = SegmentFindings(
        errors=[e for e in findings.errors if said(e.segment, e.original) and not same_words(e.original, e.corrected)],
        phrasings=[p for p in findings.phrasings if said(p.segment, p.original)],
        english=[x for x in findings.english if said(x.segment, x.english)],
    )
    return kept, findings.count() - kept.count()


def segment_candidates(findings: SegmentFindings, segments: Sequence[Segment]) -> list[NewSegmentCandidate]:
    """Verified findings as candidates; segment numbers must already be checked by verify_segment_findings."""
    ids = {n: s["id"] for n, s in enumerate(segments, start=1)}
    out = [
        NewSegmentCandidate(ids[e.segment], CandidateType.GRAMMAR_CORRECTION, e.original, e.corrected,
                            f"{e.category}: {e.explanation}")
        for e in findings.errors
    ]
    out += [NewSegmentCandidate(ids[p.segment], CandidateType.PHRASE_UPGRADE, p.original, p.better, "natürlicher")
            for p in findings.phrasings]
    out += [NewSegmentCandidate(ids[x.segment], CandidateType.VOCABULARY, x.english, x.german, "Englisch → Deutsch")
            for x in findings.english]
    return out


def analyze_pending(deps: AnalyzeDeps, media_file_id: int | None = None) -> list[AnalysisRunResult]:
    """Analyze every transcribed recording, or exactly one (rerun allowed) when `media_file_id` is given."""
    if media_file_id is None:
        return [_analyze(deps, m["id"], m["transcript_id"], m["status"])
                for m in list_media_files_for_analysis(deps.conn)]
    media = get_media_file_by_id(deps.conn, media_file_id)
    if media is None:
        raise ValueError(f"Keine Aufnahme {media_file_id}")
    transcript = get_transcript_by_media_file_id(deps.conn, media_file_id)
    if transcript is None or transcript["status"] != TranscriptStatus.COMPLETED:
        deps.status(f"[Hinweis] Aufnahme {media_file_id} übersprungen: keine fertige Transkription "
                    "(zuerst stc transcribe).")
        return [AnalysisRunResult(media_file_id, AnalysisOutcome.SKIPPED)]
    return [_analyze(deps, media_file_id, transcript["id"], media["status"])]


def _analyze(deps: AnalyzeDeps, media_file_id: int, transcript_id: int, media_status: str) -> AnalysisRunResult:
    segments = list_transcript_segments(deps.conn, transcript_id)
    if not segments:
        _mark_analyzed(deps, media_file_id)
        return AnalysisRunResult(media_file_id, AnalysisOutcome.ANALYZED)
    try:
        raw = deps.client.complete(deps.model, build_messages(segments), ANALYSIS_TIMEOUT_SECONDS)
        findings = parse_segment_findings(raw)
    except Exception as exc:  # noqa: BLE001 — any failure: nothing stored, reason shown, retried next run
        reason = f"{type(exc).__name__}: {str(exc)[:160]}"
        deps.status(f"[Hinweis] Analyse von Aufnahme {media_file_id} fehlgeschlagen, nichts gespeichert. "
                    f"Grund: {reason}")
        update_media_file_status(deps.conn, media_file_id=media_file_id,
                                 status=MediaStatus(media_status), error_message=f"analysis: {reason}")
        deps.conn.commit()
        return AnalysisRunResult(media_file_id, AnalysisOutcome.FAILED, error_message=reason)
    kept, dropped = verify_segment_findings(findings, segments)
    if dropped:
        deps.status(f"[Hinweis] Aufnahme {media_file_id}: {dropped} KI-Fund(e) verworfen: "
                    "Zitat steht nicht im genannten Segment.")
    stored = replace_transcript_candidates(deps.conn, transcript_id, segment_candidates(kept, segments))
    _mark_analyzed(deps, media_file_id)
    return AnalysisRunResult(media_file_id, AnalysisOutcome.ANALYZED, candidates=stored, dropped=dropped)


def _mark_analyzed(deps: AnalyzeDeps, media_file_id: int) -> None:
    update_media_file_status(deps.conn, media_file_id=media_file_id, status=MediaStatus.ANALYZED, error_message=None)
    deps.conn.commit()

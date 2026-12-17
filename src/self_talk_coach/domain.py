"""Domain enums shared by the local-first learning core."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class DateConfidence(StrEnum):
    """Confidence level for inferred session timestamps."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class MediaStatus(StrEnum):
    """Lifecycle state for an imported media file."""

    IMPORTED = "imported"
    TRANSCRIBED = "transcribed"
    ANALYZED = "analyzed"
    FAILED = "failed"
    ARCHIVED = "archived"


class ImportOutcome(StrEnum):
    """Outcome category for one inbox file import attempt."""

    IMPORTED = "imported"
    DUPLICATE = "duplicate"
    FAILED = "failed"


class TranscriptStatus(StrEnum):
    """Storage status for one media transcription attempt."""

    COMPLETED = "completed"
    FAILED = "failed"


class TranscriptionOutcome(StrEnum):
    """Outcome category for one transcription run item."""

    TRANSCRIBED = "transcribed"
    SKIPPED = "skipped"
    FAILED = "failed"


class ConversationStatus(StrEnum):
    """Lifecycle state of one live conversation."""

    ACTIVE = "active"
    COMPLETED = "completed"
    ABORTED = "aborted"


class TurnSpeaker(StrEnum):
    """Who produced a conversation turn."""

    LEARNER = "learner"
    PARTNER = "partner"


CONVERSATION_PRODUCER = "conversation"


class CandidateStatus(StrEnum):
    """Review state; only approval creates practice material."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    DEFERRED = "deferred"


class CandidateType(StrEnum):
    """Kind of learning candidate, from conversation reports and self-talk analysis."""

    GRAMMAR_CORRECTION = "grammar_correction"
    PHRASE_UPGRADE = "phrase_upgrade"
    VOCABULARY = "vocabulary"


class ExportStatus(StrEnum):
    """Anki export state of one practice item."""

    NOT_EXPORTED = "not_exported"
    EXPORTED = "exported"


class ReportStatus(StrEnum):
    """Session-report state of one conversation."""

    PENDING = "pending"
    DONE = "done"
    FAILED = "failed"


@dataclass(frozen=True)
class NewCandidate:
    """A learning candidate found in one conversation turn."""

    turn_id: int
    candidate_type: CandidateType
    original_text: str
    suggested_text: str
    explanation: str


ANALYSIS_PRODUCER = "self_talk_analysis"


class AnalysisOutcome(StrEnum):
    """Outcome category for one recording in an `stc analyze` run."""

    ANALYZED = "analyzed"
    SKIPPED = "skipped"
    FAILED = "failed"


@dataclass(frozen=True)
class NewSegmentCandidate:
    """A learning candidate found in one self-talk transcript segment."""

    transcript_segment_id: int
    candidate_type: CandidateType
    original_text: str
    suggested_text: str | None
    explanation: str

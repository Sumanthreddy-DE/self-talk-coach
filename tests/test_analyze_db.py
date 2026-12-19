"""Storage for self-talk analysis: media query, segment list, idempotent segment candidates."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from self_talk_coach.db import (
    connect,
    init_db,
    insert_learning_candidate,
    list_media_files_for_analysis,
    list_transcript_segments,
    replace_transcript,
    replace_transcript_candidates,
    review_candidate,
)
from self_talk_coach.domain import (
    ANALYSIS_PRODUCER,
    CandidateStatus,
    CandidateType,
    MediaStatus,
    NewSegmentCandidate,
    TranscriptStatus,
)
from tests.test_db import insert_test_media


@pytest.fixture
def conn(tmp_path: Path):
    with connect(tmp_path / "self_talk_coach.sqlite") as c:
        init_db(c)
        yield c


def add_transcript(
    conn: sqlite3.Connection,
    content_hash: str,
    texts: list[str],
    *,
    media_status: MediaStatus = MediaStatus.TRANSCRIBED,
    transcript_status: TranscriptStatus = TranscriptStatus.COMPLETED,
) -> tuple[int, int]:
    media_id = insert_test_media(conn, content_hash=content_hash, status=media_status)
    transcript_id = replace_transcript(
        conn, media_file_id=media_id, language="de", model="fake", duration_seconds=1.0,
        status=transcript_status, error_message=None,
        segments=[{"start_seconds": float(i), "end_seconds": i + 1.0, "text": t}
                  for i, t in reversed(list(enumerate(texts)))],
    )
    return media_id, transcript_id


def candidate(segment_id: int, original: str = "ich habe gegangen",
              suggested: str | None = "ich bin gegangen") -> NewSegmentCandidate:
    return NewSegmentCandidate(segment_id, CandidateType.GRAMMAR_CORRECTION, original, suggested,
                               "Verbform: sein with movement verbs")


def test_init_db_creates_segment_identity_index(conn) -> None:
    names = {r[1] for r in conn.execute("PRAGMA index_list(learning_candidates)")}
    assert "idx_learning_candidates_segment_identity" in names


def test_list_media_files_for_analysis_only_transcribed_with_completed_transcript(conn) -> None:
    wanted, _ = add_transcript(conn, "a", ["Hallo."])
    add_transcript(conn, "b", ["Hallo."], media_status=MediaStatus.ANALYZED)
    add_transcript(conn, "c", ["Hallo."], transcript_status=TranscriptStatus.FAILED)
    insert_test_media(conn, content_hash="d", status=MediaStatus.TRANSCRIBED)  # no transcript row

    rows = list_media_files_for_analysis(conn)

    assert [r["id"] for r in rows] == [wanted]
    assert rows[0]["transcript_id"] is not None


def test_list_transcript_segments_in_start_order(conn) -> None:
    _, transcript_id = add_transcript(conn, "a", ["eins", "zwei", "drei"])

    rows = list_transcript_segments(conn, transcript_id)

    assert [r["text"] for r in rows] == ["eins", "zwei", "drei"]


def test_insert_learning_candidate_is_idempotent(conn) -> None:
    _, transcript_id = add_transcript(conn, "a", ["Ich habe gegangen."])
    segment_id = list_transcript_segments(conn, transcript_id)[0]["id"]

    first = insert_learning_candidate(conn, candidate(segment_id))
    second = insert_learning_candidate(conn, candidate(segment_id))
    rows = conn.execute("SELECT * FROM learning_candidates").fetchall()

    assert first is not None and second is None
    assert len(rows) == 1
    row = rows[0]
    assert row["transcript_segment_id"] == segment_id
    assert row["turn_id"] is None
    assert row["status"] == CandidateStatus.PENDING
    assert row["producer"] == ANALYSIS_PRODUCER


def test_identity_treats_null_suggestion_as_one_value(conn) -> None:
    _, transcript_id = add_transcript(conn, "a", ["Ich habe gegangen."])
    segment_id = list_transcript_segments(conn, transcript_id)[0]["id"]

    insert_learning_candidate(conn, candidate(segment_id, suggested=None))
    insert_learning_candidate(conn, candidate(segment_id, suggested=None))

    assert conn.execute("SELECT COUNT(*) FROM learning_candidates").fetchone()[0] == 1


def test_replace_transcript_candidates_keeps_decisions_and_never_duplicates(conn) -> None:
    _, transcript_id = add_transcript(conn, "a", ["Ich habe gegangen.", "Das ist sehr gut."])
    s1, s2 = (r["id"] for r in list_transcript_segments(conn, transcript_id))
    replace_transcript_candidates(conn, transcript_id, [
        candidate(s1), candidate(s2, "sehr gut", "richtig gut"), candidate(s2, "das ist", "das wäre"),
    ])
    approved = conn.execute(
        "SELECT id FROM learning_candidates WHERE original_text = 'ich habe gegangen'"
    ).fetchone()["id"]
    review_candidate(conn, approved, CandidateStatus.APPROVED)

    replace_transcript_candidates(conn, transcript_id, [candidate(s1), candidate(s2, "sehr gut", "richtig gut")])

    rows = conn.execute("SELECT original_text, status FROM learning_candidates ORDER BY id").fetchall()
    assert [(r["original_text"], r["status"]) for r in rows] == [
        ("ich habe gegangen", "approved"), ("sehr gut", "pending"),
    ]


def test_replace_transcript_candidates_leaves_other_transcripts(conn) -> None:
    _, t1 = add_transcript(conn, "a", ["Ich habe gegangen."])
    _, t2 = add_transcript(conn, "b", ["Ich habe gelaufen."])
    s1 = list_transcript_segments(conn, t1)[0]["id"]
    s2 = list_transcript_segments(conn, t2)[0]["id"]
    replace_transcript_candidates(conn, t2, [candidate(s2, "ich habe gelaufen", "ich bin gelaufen")])

    replace_transcript_candidates(conn, t1, [candidate(s1)])
    replace_transcript_candidates(conn, t1, [])

    rows = conn.execute("SELECT transcript_segment_id FROM learning_candidates").fetchall()
    assert [r[0] for r in rows] == [s2]

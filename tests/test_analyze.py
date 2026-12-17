"""Self-talk analysis: one LLM call per recording, quotes checked against the named segment (ADR 0006)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from self_talk_coach.analyze import (
    AnalyzeDeps,
    SegmentError,
    SegmentFindings,
    analyze_pending,
    build_messages,
    parse_segment_findings,
    segment_candidates,
    verify_segment_findings,
)
from self_talk_coach.conversation.report_llm import ReportFormatError
from self_talk_coach.db import (
    connect,
    get_media_file_by_id,
    init_db,
    list_transcript_segments,
    review_candidate,
)
from self_talk_coach.domain import (
    ANALYSIS_PRODUCER,
    AnalysisOutcome,
    CandidateStatus,
    CandidateType,
    MediaStatus,
    TranscriptStatus,
)
from tests.test_analyze_db import add_transcript

SEGMENTS = [
    {"id": 11, "text": "Heute ich habe gegangen zum Supermarkt."},
    {"id": 12, "text": "Das war sehr gut, aber really stressful."},
]

FINDINGS = {
    "errors": [
        {"segment": 1, "original": "ich habe gegangen", "corrected": "bin ich gegangen",
         "category": "Verbform", "explanation": "gehen takes sein"},
        {"segment": 2, "original": "ich habe gegangen", "corrected": "x", "category": "Verbform",
         "explanation": "wrong segment"},
        {"segment": 3, "original": "Das war", "corrected": "x", "category": "Wortwahl", "explanation": "no segment"},
        {"segment": 1, "original": "Heute", "corrected": "heute", "category": "Tippfehler", "explanation": "case only"},
        {"segment": 1, "original": "gegangen zum Supermarkt", "corrected": "in den Supermarkt gegangen",
         "category": "Präpositionen", "explanation": "unknown category"},
    ],
    "phrasings": [{"segment": 2, "original": "sehr gut", "better": "richtig gut"}],
    "english": [{"segment": 2, "english": "really stressful", "german": "echt stressig"},
                {"segment": 2, "english": "very nice", "german": "sehr schön"}],
}


class FakeClient:
    def __init__(self, outcome) -> None:
        self.outcome = outcome
        self.calls: list = []

    def complete(self, model, messages, timeout):
        self.calls.append((model, messages, timeout))
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def test_build_messages_numbers_segments_from_one() -> None:
    messages = build_messages(SEGMENTS)
    assert messages[0]["role"] == "system" and "monologue" in messages[0]["content"]
    assert messages[1]["content"].splitlines() == [
        "[S1] Heute ich habe gegangen zum Supermarkt.",
        "[S2] Das war sehr gut, aber really stressful.",
    ]


def test_parse_accepts_fenced_json_and_maps_unknown_category() -> None:
    findings = parse_segment_findings("```json\n" + json.dumps(FINDINGS) + "\n```")
    assert len(findings.errors) == 5
    assert findings.errors[4].category == "Sonstiges"


def test_parse_rejects_output_without_json() -> None:
    with pytest.raises(ReportFormatError):
        parse_segment_findings("Sorry, I cannot help.")


def test_parse_names_an_empty_answer() -> None:
    with pytest.raises(ReportFormatError, match="empty answer"):
        parse_segment_findings("  ")


def test_verify_keeps_only_quotes_in_the_named_segment() -> None:
    kept, dropped = verify_segment_findings(parse_segment_findings(json.dumps(FINDINGS)), SEGMENTS)
    assert [e.original for e in kept.errors] == ["ich habe gegangen", "gegangen zum Supermarkt"]
    assert [p.better for p in kept.phrasings] == ["richtig gut"]
    assert [x.german for x in kept.english] == ["echt stressig"]
    assert dropped == 4  # wrong segment, missing segment, case-only, invented English


def test_verify_matches_whole_words_only() -> None:
    partial = SegmentFindings(errors=[SegmentError(segment=1, original="abe gegan", corrected="x", category="Verbform")])
    kept, dropped = verify_segment_findings(partial, SEGMENTS)
    assert kept.errors == [] and dropped == 1


def test_segment_candidates_link_each_finding_to_its_segment_id() -> None:
    kept, _ = verify_segment_findings(parse_segment_findings(json.dumps(FINDINGS)), SEGMENTS)
    out = segment_candidates(kept, SEGMENTS)
    assert [(c.transcript_segment_id, c.candidate_type, c.original_text, c.suggested_text) for c in out] == [
        (11, CandidateType.GRAMMAR_CORRECTION, "ich habe gegangen", "bin ich gegangen"),
        (11, CandidateType.GRAMMAR_CORRECTION, "gegangen zum Supermarkt", "in den Supermarkt gegangen"),
        (12, CandidateType.PHRASE_UPGRADE, "sehr gut", "richtig gut"),
        (12, CandidateType.VOCABULARY, "really stressful", "echt stressig"),
    ]
    assert out[0].explanation == "Verbform: gehen takes sein"


@pytest.fixture
def conn(tmp_path: Path):
    with connect(tmp_path / "self_talk_coach.sqlite") as c:
        init_db(c)
        yield c


def deps(conn, outcome, lines: list[str]) -> AnalyzeDeps:
    return AnalyzeDeps(conn=conn, client=FakeClient(outcome), model="claude-sonnet-5", status=lines.append)


def candidates(conn) -> list:
    return conn.execute("SELECT * FROM learning_candidates ORDER BY id").fetchall()


def test_analyze_pending_stores_candidates_and_marks_media_analyzed(conn) -> None:
    media_id, transcript_id = add_transcript(conn, "a", [s["text"] for s in SEGMENTS])
    lines: list[str] = []
    d = deps(conn, json.dumps(FINDINGS), lines)

    results = analyze_pending(d)

    assert [(r.media_file_id, r.outcome, r.candidates, r.dropped) for r in results] == [
        (media_id, AnalysisOutcome.ANALYZED, 4, 4)
    ]
    assert len(d.client.calls) == 1
    model, messages, _ = d.client.calls[0]
    assert model == "claude-sonnet-5" and "[S2] Das war sehr gut" in messages[1]["content"]
    rows = candidates(conn)
    segment_ids = {r["id"] for r in list_transcript_segments(conn, transcript_id)}
    assert len(rows) == 4
    assert all(r["transcript_segment_id"] in segment_ids and r["producer"] == ANALYSIS_PRODUCER
               and r["status"] == CandidateStatus.PENDING for r in rows)
    assert get_media_file_by_id(conn, media_id)["status"] == MediaStatus.ANALYZED
    assert any("4 KI-Fund(e) verworfen" in line for line in lines)


def test_analyze_pending_skips_already_analyzed_media(conn) -> None:
    add_transcript(conn, "a", ["Hallo."], media_status=MediaStatus.ANALYZED)
    d = deps(conn, json.dumps(FINDINGS), [])

    assert analyze_pending(d) == []
    assert d.client.calls == []


def test_failed_call_stores_nothing_keeps_status_and_says_why(conn) -> None:
    media_id, _ = add_transcript(conn, "a", [s["text"] for s in SEGMENTS])
    lines: list[str] = []

    results = analyze_pending(deps(conn, RuntimeError("429 plan expired"), lines))

    assert results[0].outcome == AnalysisOutcome.FAILED
    assert "429 plan expired" in results[0].error_message
    assert candidates(conn) == []
    media = get_media_file_by_id(conn, media_id)
    assert media["status"] == MediaStatus.TRANSCRIBED
    assert "429 plan expired" in media["error_message"]
    assert any("[Hinweis]" in line and "429 plan expired" in line for line in lines)


def test_unparsable_output_is_a_visible_failure(conn) -> None:
    add_transcript(conn, "a", ["Hallo."])
    lines: list[str] = []

    results = analyze_pending(deps(conn, "kein JSON", lines))

    assert results[0].outcome == AnalysisOutcome.FAILED
    assert any("ReportFormatError" in line for line in lines)


def test_one_failure_does_not_stop_the_next_recording(conn) -> None:
    add_transcript(conn, "a", ["Hallo."])
    second, _ = add_transcript(conn, "b", ["Hallo."])

    class FlakyClient(FakeClient):
        def complete(self, model, messages, timeout):
            self.calls.append(messages)
            if len(self.calls) == 1:
                raise TimeoutError("slow")
            return json.dumps({"errors": []})

    d = AnalyzeDeps(conn=conn, client=FlakyClient(None), model="m", status=lambda _: None)
    results = analyze_pending(d)

    assert [r.outcome for r in results] == [AnalysisOutcome.FAILED, AnalysisOutcome.ANALYZED]
    assert get_media_file_by_id(conn, second)["status"] == MediaStatus.ANALYZED


def test_empty_transcript_is_analyzed_without_a_call(conn) -> None:
    media_id, _ = add_transcript(conn, "a", [])
    d = deps(conn, json.dumps(FINDINGS), [])

    results = analyze_pending(d)

    assert results[0].outcome == AnalysisOutcome.ANALYZED and results[0].candidates == 0
    assert d.client.calls == []
    assert get_media_file_by_id(conn, media_id)["status"] == MediaStatus.ANALYZED


def test_rerun_by_media_id_keeps_decisions_and_never_duplicates(conn) -> None:
    media_id, _ = add_transcript(conn, "a", [s["text"] for s in SEGMENTS])
    analyze_pending(deps(conn, json.dumps(FINDINGS), []))
    first = candidates(conn)
    review_candidate(conn, first[0]["id"], CandidateStatus.APPROVED)
    review_candidate(conn, first[1]["id"], CandidateStatus.REJECTED)

    results = analyze_pending(deps(conn, json.dumps(FINDINGS), []), media_file_id=media_id)

    rows = candidates(conn)
    assert results[0].outcome == AnalysisOutcome.ANALYZED
    assert len(rows) == 4
    assert sorted(r["status"] for r in rows) == ["approved", "pending", "pending", "rejected"]


def test_media_id_without_completed_transcript_is_skipped_with_reason(conn) -> None:
    media_id, _ = add_transcript(conn, "a", ["Hallo."], transcript_status=TranscriptStatus.FAILED)
    lines: list[str] = []
    d = deps(conn, json.dumps(FINDINGS), lines)

    results = analyze_pending(d, media_file_id=media_id)

    assert results[0].outcome == AnalysisOutcome.SKIPPED
    assert d.client.calls == []
    assert any(str(media_id) in line for line in lines)


def test_unknown_media_id_raises(conn) -> None:
    with pytest.raises(ValueError, match="999"):
        analyze_pending(deps(conn, "{}", []), media_file_id=999)

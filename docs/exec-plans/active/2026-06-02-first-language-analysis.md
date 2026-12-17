# First Language Analysis Implementation Plan

**Status:** active
**Last verified:** 2026-12-17
**Status evidence:** rewritten 2026-12-17 (factory run) after the 2026-12-13 decision below; tasks 1–5 built and tested on branch `factory/first-language-analysis` (not merged); task 6 (live run on real recordings) open.

**Goal:** Milestone 3: `stc analyze` turns stored self-talk transcripts (Whisper segments of the
recording library) into pending learning candidates — corrections, phrase upgrades and
English→German vocabulary — each linked to the transcript segment it quotes. Review
(`stc review`) and Anki export already exist and take it from there.

## Decision (Sumanth, 2026-12-13): Option B — LLM + quote check (ADR 0006)

The first version of this plan (2026-06-02) used a checked-in regex rule catalog
(`ich habe gegangen` → `ich bin gegangen`, `sehr gut` → `richtig gut`, …). It went stale before
execution: the conversation report (Phase 2, ADR 0006) has since shipped one report-LLM call
per conversation with every quote verified in code, and the code now has 3 `CandidateType`
values (`grammar_correction`, `phrase_upgrade`, `vocabulary`) where the old Task 1 defined 8.

Segments get the same treatment as conversations:

- **One LLM call per recording** (one transcript, all its segments), not per segment: the model
  sees the whole monologue, so recurring errors and context are visible; cost is ~1 call per
  video instead of ~N.
- **Quotes verified in code:** a finding is kept only if its quoted fragment appears, as whole
  words, in the stored text of the segment it names (same `_norm` matching as
  `report_llm.verify_findings`). Every drop is shown as a status line (Working Rule 13).
- **Rejected:** the regex catalog. Four rules catch almost nothing in free monologue speech,
  each new rule needs code, and the LLM path is already proven on real learner speech.
  The cost of B is a gateway call per recording and a dependency on the network; a failed
  call leaves the recording `transcribed` so the next `stc analyze` retries it.

## Design

- `src/self_talk_coach/analyze.py` (new, top-level, beside `transcribe.py`):
  - prompt: monologue of one learner, lines `[S<n>] text`, n = 1-based segment position in the
    transcript (start time order). Asks for `errors`, `phrasings`, `english` only (no partner,
    no checks, no rescue phrases). Quotes must be copied from one segment.
  - `SegmentFindings` (pydantic): lists of `SegmentError{segment, original, corrected, category,
    explanation}`, `SegmentPhrasing{segment, original, better}`, `SegmentEnglish{segment, english,
    german}`. Categories reuse `report_llm.CATEGORIES` (unknown → "Sonstiges").
  - `verify_segment_findings(findings, segments) -> (kept, dropped)`.
  - `analyze_transcripts(deps, media_file_id=None) -> list[AnalysisRunResult]`:
    for each media file in status `transcribed` with a completed transcript (or the one id given,
    whatever its status), one call, verify, replace that transcript's pending candidates, set
    media status `analyzed`. Empty transcript → `analyzed` without a call. Failure → outcome
    `failed`, status line with reason, nothing stored, media status unchanged.
- `domain.py`: `AnalysisOutcome` (`analyzed`, `skipped`, `failed`), `ANALYSIS_PRODUCER =
  "self_talk_analysis"`, `NewSegmentCandidate`.
- `db.py` (schema 3 → 4):
  - unique identity index `idx_learning_candidates_segment_identity` on
    `(transcript_segment_id, candidate_type, original_text, COALESCE(suggested_text, ''))`
    `WHERE transcript_segment_id IS NOT NULL`.
  - `list_media_files_for_analysis(conn)`, `list_transcript_segments(conn, transcript_id)`.
  - `insert_learning_candidate(conn, candidate) -> int | None` — `INSERT OR IGNORE`, idempotent.
  - `replace_transcript_candidates(conn, transcript_id, candidates)` — deletes the transcript's
    *pending* analysis candidates, inserts the new set; approved/rejected/deferred ones stay and
    are never duplicated (the index).
  - Names differ from the old plan (`list_completed_transcript_segments_for_analysis`): the
    unit of work is a recording, not a flat segment list.
- `conversation/config.py`: `AnalyzeConfig.from_env` — needs only `GATEWAY_BASE_URL`,
  `GATEWAY_API_KEY`; model `STC_REPORT_MODEL` (default `claude-sonnet-5`). `TalkConfig` would
  demand Deepgram and question banks, which `stc analyze` does not use.
- `cli.py`: `stc analyze [--media-id N] [--data-root data]` prints status lines and
  `Analyzed: / Skipped: / Failed: / Candidates:` counts. `--media-id` reruns one recording.

## Tasks

- [x] 1. Rewrite this plan (Option B).
- [x] 2. Domain + DB: enum, producer, index, queries, idempotent insert, replace; tests in
      `tests/test_analyze_db.py`; schema literal in `tests/test_db.py` 3 → 4.
- [x] 3. `analyze.py`: prompt, parse, verify, orchestration; tests in `tests/test_analyze.py`
      with a fake `ChatClient` (drops, status lines, failure path, rerun keeps decisions,
      empty transcript).
- [x] 4. `stc analyze` CLI + config; CLI test with a fake client.
- [x] 5. README workflow line; full test run; ruff.
- [ ] 6. Live check on the laptop DB (Sumanth): back up `data/db/self_talk_coach.sqlite` first,
      in the same `&&` chain, then `stc analyze --media-id <one recording>`; read the candidates
      with `stc review list` and judge whether the findings are real errors. The prompt has not
      met a real Whisper transcript yet.

## Live check on the VPS (2026-12-17, factory run)

Real gateway, `claude-sonnet-5`, scratch DB (no real data): first 4 segments of
`samples/synthetic-transcript.json` (clean German) plus 3 segments with planted learner errors.
Result: 5 candidates, 0 dropped. All 4 planted errors found (verb second after `Gestern`/`Danach`,
`weil … habe` verb-final, `bin … gegangen`, reflexive `mich … fokussieren`), `late` → `spät` as
vocabulary, each on the right segment; no finding on the 4 clean segments.

Gateway latency was the problem that day: a 1-segment call took 25–60 s, and a 15-segment call
returned no answer at all after 100–150 s (twice). `stc analyze` reports that as a failure with the
reason ("empty answer from the model …") and retries on the next run, but a real 10-minute
recording (~100 segments) may not get through the gateway in one call. If task 6 shows this,
split a recording into fixed chunks of segments (one call per chunk, same quote check) — a
change to the "one call per recording" decision, so Sumanth decides.

## Risks

- A quote that spans two Whisper segments is dropped (it is in neither alone). The drop count
  shows it; if many real findings drop, allow a quote to match segment n + n+1.
- Whisper output is cleaned-up text (it tends to "fix" grammar), unlike Deepgram's verbatim
  learner transcripts — fewer errors will survive than in conversations. Not fixable here.
- Very long recordings: one call per transcript; above ~1 h the prompt may need chunking.

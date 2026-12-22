# practice-web report
Branch: gpt/practice-web   Base: 547e7a7   Head: 7b780fb
## Result
DONE -- PASS on all automated checks for the local English/German practice app, with live acceptance pending.
## Commits
- eae8677 Local Markdown index, settings and invented fixtures -- verified by `pytest tests/practice` -> 6 passed
- b63f70e Atomic daily records, discussion files and history -- verified by `pytest tests/practice/test_store.py` -> 3 passed
- 3d9fd7c Coach prompts, quote checks and fallback notices -- verified by `pytest tests/practice/test_coach.py` -> 5 passed
- bfd7f6e Per-request STT language and media type -- verified by `pytest -k stt` -> 2 passed
- d441df5 Loopback API, CLI and background notes -- verified by `pytest tests/practice/test_server.py` -> 6 passed
- 7b780fb Packaged browser page, voice controls and setup docs -- verified by `pytest tests/practice` -> 22 passed
## Checks
- c1: PASS -- OK (corpus)
- c2: PASS -- OK (store)
- c3: PASS -- OK (coach); removing the learner-only filter failed the quote test (1 dropped vs 2); restored, 5 passed.
- c4: PASS -- OK (server); also tested simultaneous notes and a new session, notes write failure and audio eviction.
- c5: PASS -- OK (stt)
- c6: PASS -- OK 3450 note lines checked against the implementation diff
- c7: PASS -- 264 passed in 20.29s
- c8: PASS -- All checks passed!
- c9: PASS -- lint-arch: PASS — all checks clean
- Offline UI: PASS -- `node /tmp/opencode-practice-web/ui.cjs` -> OK DOM: topics, daily text/voice, permission & playback notices, chat, stop, polling, history
## Baseline
before: 242 passed in 22.60s; lint-arch PASS   after: 264 passed in 20.29s; lint-arch PASS
## Deviations
- Followed Produces for question marks and discussion URLs; retained raw titles for distinct variants, joining exact repeat headings under their shared ID. Require unique root names to avoid ID collisions.
- Same-second IDs gain a suffix to avoid overwrites. Audio cache is RAM-only to avoid crash leftovers; restarts lose playback.
- Added optional report client for the 2000-token budget, daily translation and stale-day guard, and dated history detail for reopening attempts.
## Questions
- none
## Not verified
- c10 MANUAL: live VPS text/voice, four-turn discussions in both languages and screenshot review belong to the coordinator. Only simulated media and providers were used; review was inline.

## Fix round 1
- 368642b partner 2000 tokens; 8c6e7b0 reports 6000 with distinct fallback and notices; be9a707 EmptyReply / InvalidReply. Fake gateway verified request budgets and retry counts.
- 61a25d0 collapsed file groups with searchable counts; 8e4416f explicit named-topic instructions in both languages; 1dba736 restored transcript and Stop via Discussion or topic selection.
- Restart API test: disabling restoration returned 200 instead of 409; restored, Stop and new session passed. `node /tmp/opencode-practice-web/ui.cjs` -> OK DOM for groups, search and restart.
- c1–c5 OK; c6 OK 3450 note lines checked; c7 264 before → 273 passed in 24.91s; c8 All checks passed!; c9 lint-arch PASS. Live provider and browser recheck pending.

## Fix round 2
- a734823 repeats the system task above the JSON. 862f50c / a140e27 reject Markdown, CJK and over-300-character speech with InvalidReply and fallback. Per coordinator, only follow-ups require `?`; openings may be requests.
- 7dc70b9 / 2cec7d2 bound web synthesis to 20 seconds. A slow fake showed the worker timeout left collection running, so the final version cancels the EdgeVoice stream. 0f4f65c verifies the opening and notice persist without audio.
- c1–c5 OK; c6 OK 3450 note lines checked; c7 294 passed in 30.49s; c8 All checks passed!; c9 lint-arch PASS. Live gateway and voice recheck remains with the coordinator.

## Fix round 3
- German improvement, opening, reply and notes prompts now explicitly address the learner with du and never Sie. Opening and reply prompts in both languages define the partner/learner roles and require the partner to ask while the learner answers.
- Added prompt-content tests for German du rules and role rules in English and German; c1–c6 OK, c7 297 passed in 35.85s, c8 All checks passed!, c9 lint-arch PASS.

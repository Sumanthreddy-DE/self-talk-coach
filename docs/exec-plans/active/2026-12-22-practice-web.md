# Plan: practice-web (browser practice app)

**Status:** active
**Last verified:** 2026-12-22
**Replaces:** BACKLOG `web-ui` and `two-questions-daily`
**Builder:** GPT-6.3 Astra (`dlab/gpt-6-3-astra`) through `citadel delegation`, one worker, branch `gpt/practice-web`. Claude writes this plan, the brief and the checks, then reviews. Nothing merges without Sumanth's yes.

## Goal

`stc web` starts a local web app on the VPS. Sumanth opens it in the laptop browser over the tailnet and gets:

1. **Topics**: a browsable list of every topic and question in his corpus, plus a "random question" button.
2. **Daily question**: one question per day. He answers by voice or text. The app saves the answer with the date, plus an improved version and the key changes. A history page lists every day.
3. **Discussion**: he picks a topic, and the partner asks him to explain it. The partner then asks follow-up and counter questions until he presses Stop. The session is saved.
4. **Language**: English or German, chosen per session (daily answer or discussion).
5. **Live view**: while talking, the chat updates turn by turn. At the end the app shows the transcript and the notes.

`stc talk`, `report`, `review`, `analyze` and `export anki` keep working unchanged.

## Decisions

- **D1 Transport: push-to-talk over HTTPS, no WebRTC or Pipecat.** The browser records one answer with MediaRecorder (button or SPACE) and uploads it. The server runs Deepgram batch STT, the LLM, then edge-tts, and returns the text and the audio. Rejected: the german-voice-agent Pipecat/WebRTC pipeline. Its voice detection ends a turn after about 1.1 s of silence, but a learner explaining a topic pauses for several seconds mid-thought (Mein Tag waits 15 s). It would also add Pipecat, aiortc and tailnet UDP with ICE host pinning. ADR 0004 (own turn loop) still holds.
- **D2 What is reused from german-voice-agent** (read-only; the patterns are copied into the brief, so the worker never opens that repo):
  - FastAPI app with one active session slot (409 if busy).
  - HTTP bound to `127.0.0.1` only. A tailnet HTTPS proxy (`tailscale serve`) makes it reachable from the laptop. The microphone needs a secure context, and the proxy provides it.
  - One plain HTML/JS page served by FastAPI with `Cache-Control: no-store`. No build step.
  - Chat bubbles in a `role="log"` list; error text shown in a `role="alert"` line.
  - Session files are rewritten atomically after every turn. Notes run after the session ends, with a time limit. If the notes fail, the transcript stays, and the page shows why.
  - The page polls `GET /api/sessions/{id}` after Stop until the notes are done or 60 s have passed.
  - Microphone-permission and playback-blocked errors get their own messages.
  - Provider exception text never reaches the page; the page gets a typed reason (e.g. `STT failed (HTTPError 401)`).
- **D3 Corpus: two folders, read in place.** New setting `STC_PRACTICE_ROOTS` (`;`-separated folders), on the VPS:
  the Interview-Prep and German-Learning folders of Sumanth's private notes.
  The app reads every `*.md` under them recursively, except a skip list (`STC_PRACTICE_SKIP`, glob patterns; default below). Other note collections are out (Sumanth, 2026-12-22). `STC_QUESTION_BANKS` stays as it is for `stc talk`; the two bank files are inside German-Learning anyway.
  - **Topic** = one `##` section (heading + body). The body is the reference the partner uses to ask good follow-ups; it is never stored by the app.
  - **Question** = a numbered item in a `##` section (bank format, the existing `parse_bank`) or a `##` heading that ends in `?` or has the questionnaire numbering (the existing `parse_questionnaire`). Questions feed the daily question and the random button.
  - The language of each source file is guessed (German vs English stop words), so a German answer to an English question still works: the partner states the question in the session language.
  - Default skip list: `STATE*.md`, `README.md`, `START-HERE*.md`, `DESIGN.md`, `**/diary/**`, `*morning-practice*.md`, `*intake*.md`, `daily-homework-template.md`, `daily-workflow.md`, `progress-tracker.md`, `wortschatz.md`, `**/tools/**`, `_*`, `**/node_modules/**`.
  - The Topics page lists the included and skipped files with counts, so Sumanth can trim the skip list.
- **D4 Storage: files under `data/practice/`, not SQLite.** `data/` is gitignored. This needs no schema migration on the laptop DB (lesson: the v3 migration ran without a backup).
  - `data/practice/daily/YYYY-MM-DD.json`: the question (picked once, frozen for the day), every attempt (time, language, input `voice|text`, answer text, improved version, key changes, model).
  - `data/practice/discussions/<YYYYMMDD-HHMMSS>/session.json` (topic id, language, turns, status, error) and `notes.md`.
  - No audio is stored (as in german-voice-agent).
  - Feeding notes into `stc review` / Anki is out of scope; it can follow later.
- **D5 Daily pick**: deterministic from the date over the sorted question ids, frozen in the day file on first open. A changed corpus does not change today's question. Re-answering on the same day adds an attempt.
- **D6 Models**: all LLM calls go through the existing gateway (`OpenAIChatClient`). The partner uses `STC_PARTNER_MODEL`, with `STC_FALLBACK_MODEL` as fallback. Improve and notes use `STC_REPORT_MODEL`. Every fallback or failure shows a visible status line in the chat with the reason (Working Rule 13), and a test asserts that line.
- **D7 Improved version keeps his content.** The prompt says: fix grammar, wording and natural phrasing; add no facts. A code check drops any key change whose "you said" quote is not in the answer (the `contains_quote` check from ADR 0006). The page shows how many were dropped.
- **D8 Voice per language**: German `STC_TTS_VOICE` (Seraphina). English `STC_TTS_VOICE_EN`, default `en-US-AvaMultilingualNeural` (checked in `edge-tts --list-voices`, 2026-12-22). STT: `DeepgramTranscriber` gains `language` (`de`/`en`) and `content_type` arguments; the defaults keep `stc talk` byte-identical.
- **D9 Discussion partner**: a new prompt per language, not the German `stc talk` partner (that one has recasts, a help ladder and bank seeds). Opening: "explain <topic> to me". Then one follow-up or counter-question per turn, short, challenging gaps between what he said and the topic notes. It never lectures and never answers for him. No recasts during the talk; corrections go into the notes.
- **D10 Notes** (one call after Stop): what he covered, what he missed or got wrong compared with the topic notes, language errors with corrections, and better phrasings. Every quote is checked against his turns; failed quotes are dropped and counted.

## Privacy (public repo)

- Never copy corpus text, Sumanth's answers or transcripts into the repo, tests, fixtures, commit messages or the report. Tests use invented fixture files in `tests/practice/fixtures/`.
- The worker never reads the real notes folders (the brief forbids it). A check script compares every corpus `##` heading and numbered item against the branch diff, and expects no match.
- The server binds to `127.0.0.1` only.

## Tasks (one commit each, on `gpt/practice-web`)

1. **Corpus reader** `src/self_talk_coach/practice/corpus.py`: roots + skip list → files → topics and questions with stable ids (`<relative path>#<heading>`), language guess, and the topic body on demand. Settings in `practice/config.py` (`STC_PRACTICE_ROOTS`, `STC_PRACTICE_SKIP`, `STC_TTS_VOICE_EN`, `STC_WEB_PORT` default 8791). Tests on fixtures.
2. **Storage** `practice/store.py`: daily files, discussion sessions, atomic writes (temp file + `os.replace`), history listing, daily pick (D5). Tests.
3. **LLM steps** `practice/coach.py`: `improve_answer` (D7) and `discussion_turn` / `discussion_notes` (D9, D10), with fallback and visible status (D6). Fake chat client in tests, including the fallback-line test and the dropped-quote count.
4. **STT language** `conversation/stt.py`: `language` + `content_type` arguments with old defaults. The existing tests stay green; a new test covers `en` + `audio/webm`.
5. **Server** `practice/server.py` + `stc web` command in `cli.py`: routes `GET /`, `GET /api/topics`, `GET /api/random`, `GET /api/daily`, `POST /api/daily/answer` (text or audio), `GET /api/history`, `POST /api/discussions`, `POST /api/discussions/{id}/turn` (audio or text → learner entry), `POST /api/discussions/{id}/reply` (→ partner entry + audio URL), `POST /api/discussions/{id}/stop`, `GET /api/discussions/{id}`, `GET /api/audio/{id}/{n}`. One-session slot, loopback bind. Tests with FastAPI `TestClient` and fakes. New deps: `fastapi`, `uvicorn`; audio travels as the raw request body, so no `python-multipart`.
6. **Page** `practice/static/index.html`: tabs Topics / Today / Discussion / History; language toggle; record button + SPACE; text box as an alternative; live chat; transcript + notes after Stop. README section and `.env.example` names.

## Produces (binding: the acceptance checks import these names)

Package `src/self_talk_coach/practice/` (`__init__.py`, `config.py`, `corpus.py`, `store.py`, `coach.py`, `server.py`, `static/index.html`). Static files must ship with the package (`[tool.setuptools.package-data]`).

**`practice.config`**
- `DEFAULT_SKIP: tuple[str, ...]`: the D3 skip globs.
- `PracticeConfig` (frozen dataclass) with `roots: tuple[Path, ...]`, `skip: tuple[str, ...]`, `data_dir: Path` (default `Path("data/practice")`), `port: int` (8791), `tts_voice_de: str`, `tts_voice_en: str`, `partner_model`, `fallback_model`, `report_model`, `gateway_base_url`, `gateway_api_key`, `deepgram_api_key`.
- `PracticeConfig.from_env(env: Mapping[str, str]) -> PracticeConfig`. It raises `conversation.config.ConfigError` when `STC_PRACTICE_ROOTS` is missing or a root is not a folder. `STC_PRACTICE_SKIP` (`;`-separated) replaces `DEFAULT_SKIP` when set. Model defaults are the same as `TalkConfig`.

**`practice.corpus`**
- `guess_language(text: str) -> Literal["de", "en"]`.
- `Topic` (frozen): `id: str`, `file: str`, `title: str`, `language: str`. `file` is `<root folder name>/<path relative to root>` in POSIX form. `id` is `f"{file}#{title}"`.
- `Question` (frozen): `id: str` (`f"{topic_id}#{n}"`, where n counts from 1 within the topic), `topic_id: str`, `text: str`, `language: str`.
- `Corpus` (frozen): `files: tuple[str, ...]`, `skipped: tuple[str, ...]`, `topics: tuple[Topic, ...]`, `questions: tuple[Question, ...]`, plus `topic_body(topic_id: str) -> str`, which reads the section from disk on every call.
- `load_corpus(roots: Sequence[Path], skip: Sequence[str]) -> Corpus`.
- A skip glob matches the path relative to its root (`fnmatch`, POSIX). A pattern without `/` matches the file name only. `**/x/**` matches any path containing the folder `x`.
- A topic is a `## ` heading plus everything up to the next `#`/`## ` heading. `### ` lines stay inside the section.
- A question is a numbered item (`1. …`) in a section whose text ends in `?`, or the topic title itself when it ends in `?`. The title is cleaned first: a leading number (`1.2 `, `1.6a `, `3. `, `S1. `), `★ ` and a trailing ` — …` variant are removed. Questions with identical text (case-insensitive) after cleaning are kept once, the first by sorted file order.
- Files, topics and questions are in sorted file order, then document order.
- Reading uses `encoding="utf-8"`. An unreadable file goes into `skipped` with its reason, and loading never stops on one bad file.

**`practice.store`**
- `pick_daily(day: date, question_ids: Sequence[str]) -> str`: `sorted(ids)[int(sha256(day.isoformat().encode()).hexdigest(), 16) % len(ids)]`. It raises `ValueError` on an empty list.
- `atomic_write_text(path: Path, text: str) -> None`: a temp file in the same folder, then `os.replace`.
- `PracticeStore(data_dir: Path)`:
  - `daily(day, corpus) -> dict` returns `{"date", "question": {id, topic_id, text, language}, "attempts": [...]}`. The day file is created on first call, and a stored question wins over a new pick.
  - `add_attempt(day, attempt: dict) -> dict`.
  - `history() -> dict` returns `{"days": [{"date", "question", "attempts": n}], "discussions": [{"id", "title", "language", "started", "status"}]}`, newest first.
  - `new_discussion(topic: Topic, language, now: datetime) -> str`, `load_discussion(id) -> dict`, `save_discussion(id, data: dict) -> None`, and `audio_path(id, n) -> Path`. Audio is cached for playback only and deleted when notes finish.

**`practice.coach`** (the `ChatClient` protocol from `conversation.partner`; `OpenAIChatClient(max_tokens=2000)` for improve and notes)
- `Change` (frozen): `you_said`, `better`, `why`.
- `Improvement` (frozen): `improved: str`, `changes: tuple[Change, ...]`, `dropped: int`, `model: str`, `notice: str | None`.
- `improve_answer(client, *, models: Sequence[str], question: str, answer: str, language: str) -> Improvement`. The model returns JSON `{"improved": str, "changes": [{"you_said", "better", "why"}]}`. A change whose `you_said` fails `report_llm.contains_quote(answer, you_said)` is dropped and counted. `models` are tried in order. When a model other than the first answers, `notice` names the failed model and the exception type. When all fail, it raises `CoachUnavailable` with that reason.
- `Reply` (frozen): `text: str`, `model: str`, `notice: str | None`.
- `discussion_opening(client, *, models, title: str, body: str, language: str) -> Reply`.
- `discussion_reply(client, *, models, title, body, language, entries: Sequence[dict]) -> Reply`.
- `Notes` (frozen): `markdown: str`, `dropped: int`, `model: str`.
- `discussion_notes(client, *, models, title, body, language, entries) -> Notes`. The model returns JSON `{"covered": [str], "missed": [str], "errors": [{"you_said", "better", "why"}], "phrasing": [{"you_said", "better"}]}`. A `you_said` not found in any learner entry is dropped and counted. The code renders Markdown with the headings `## Covered`, `## Missed`, `## Errors`, `## Better phrasing` (`## Abgedeckt`, `## Gefehlt`, `## Fehler`, `## Besser formulieren` in German).
- Timeouts: 60 s for opening, reply and improve; 120 s for notes.

**`practice.server`**
- `WebDeps` (dataclass):
  - `chat: ChatClient`
  - `transcribe: Callable[[bytes, str, str], str]` (audio, content_type, language → text)
  - `synthesize: Callable[[str, str], bytes]` (text, language → mp3)
  - `today: Callable[[], date]`
  - `now: Callable[[], datetime]`
- `create_app(config: PracticeConfig, deps: WebDeps) -> FastAPI` builds the corpus (from `config.roots` and `config.skip`, on startup and on `GET /api/topics?reload=1`) and the store (`config.data_dir`).
- `serve(config) -> None` builds the real deps and runs uvicorn on `127.0.0.1:config.port`, with no other host.
- `stc web [--port N]` in `cli.py` calls `load_dotenv()`, `PracticeConfig.from_env(os.environ)`, then `serve`.
- Entries are dicts `{"role": "partner" | "learner" | "notice", "text": str, "audio": str | None}`. `notice` carries every fallback, TTS failure and STT failure reason (Working Rule 13).
- Routes (JSON unless stated):
  - `GET /`: the page, header `Cache-Control: no-store`.
  - `GET /api/topics`: `{"files": [{"file", "topics", "questions"}], "skipped": [str], "topics": [...], "questions": [...]}`.
  - `GET /api/random`: `{"question": {...}}`.
  - `GET /api/daily`: the `daily()` dict.
  - `POST /api/daily/answer?language=en|de`: body JSON `{"text": str}` or raw audio (`Content-Type: audio/*`), which is transcribed first. Returns the attempt `{"time", "language", "input": "text" | "voice", "answer", "improved", "changes": [{"you_said", "better", "why"}], "dropped", "model", "notice"}`. When the coach fails, it still saves the answer, with `improved: null` and the reason in `notice`.
  - `GET /api/history`: the `history()` dict.
  - `POST /api/discussions`: body `{"topic_id", "language"}`. Returns `{"id", "entries": [...]}` with the partner opening. It returns 409 while another discussion is `active`, and 404 for an unknown topic.
  - `POST /api/discussions/{id}/turn`: JSON `{"text"}` or raw audio. Returns `{"entries": [learner entry]}`. An empty transcript returns 422 with a reason.
  - `POST /api/discussions/{id}/reply`: returns `{"entries": [notice entries…, partner entry]}`.
  - `POST /api/discussions/{id}/stop`: sets `writing_notes` and runs the notes as a FastAPI `BackgroundTasks` task. Returns `{"status"}`.
  - `GET /api/discussions/{id}`: `{"id", "topic_id", "title", "language", "status": "active" | "writing_notes" | "done" | "notes_failed", "entries", "notes": str | None, "error": str | None}`.
  - `GET /api/audio/{id}/{n}`: `audio/mpeg`.
- `session.json` is rewritten after every entry. `notes.md` is written when the notes succeed.

## Checks (the brief carries the exact commands)

- Baseline: the full existing test suite passes (positive control on unchanged `main`).
- New: `tests/practice/` exists and passes; the test count grows.
- `bash scripts/lint-arch.sh` and `ruff check` are clean.
- The diff stays inside `allowed` (`src/self_talk_coach/practice/**`, `src/self_talk_coach/conversation/stt.py`, `src/self_talk_coach/cli.py`, `tests/**`, `pyproject.toml`, `README.md`, `.env.example`).
- The privacy check script (in the repo, reads the corpus at check time, prints only counts and line numbers) finds no corpus text in the diff.
- The unchanged `stc talk` path: the `DeepgramTranscriber` default request is identical (test).
- MANUAL (Claude after merge, then Sumanth): run `stc web` on the VPS, one daily answer by text and one by voice, one 4-turn discussion in English and one in German. Claude reviews screenshots itself (Working Rule 18).

## Sumanth's steps (outside the repo)

- One-time tailnet HTTPS for the port (a global config change, so Sumanth runs it): `tailscale serve --bg --https=8791 http://127.0.0.1:8791`.
- `.env` on the VPS: `STC_PRACTICE_ROOTS` (D3). Claude adds it before the live check.

## Out of scope

Help ladder and freeze timers in the browser, other note collections, feeding notes into `stc review` / Anki, saving audio, a daily reminder (Hermes / morning brief), and running on the laptop instead of the VPS.

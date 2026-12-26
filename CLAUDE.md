# self-talk-coach

Spoken German practice for one learner (B1): a voice conversation partner (`stc talk`), browser
practice (`stc web`), and a local library that transcribes and analyses their self-talk videos.
Public repo (MIT): no personal data, recordings or question banks in commits; `data/` stays local.

## Navigation

| Resource | Purpose |
|---|---|
| `README.md` | Commands, environment variables, question-bank format |
| `ARCHITECTURE.md` | Package map, where prompts and models live, dependency rules |
| `CONTEXT.md` | Domain words (recast, help ladder, comprehension check) |
| `docs/adr/` | Design decisions |
| `docs/design-docs/core-beliefs.md` | Operating principles, definition of done |
| `docs/practice-web-runbook.md` | Start, check and stop `stc web` on the VPS |
| `docs/exec-plans/active/`, `completed/` | Plans |

## Stack

Python 3.12, setuptools, Typer CLI, FastAPI (`stc web`), SQLite, pydantic. Speech: Deepgram and
faster-whisper in, edge-tts out. LLM calls go through one OpenAI-compatible gateway.

## Dev commands (VPS)

```bash
.venv/bin/python -m pytest -q
.venv/bin/ruff check .
bash scripts/lint-arch.sh      # before committing
```

## Rules

- A prompt rule that a model kept breaking gets a guard in code, with the count in its docstring
  (see `conversation/partner.py`). Keep both when you edit a prompt.
- Every quoted learner sentence is checked against the transcript before it is shown (ADR 0006).
- Plans go to `docs/exec-plans/active/YYYY-MM-DD-<slug>.md`, then to `completed/`.

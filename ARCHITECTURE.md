# Architecture: self-talk-coach

## Domain

A learner speaks German with an AI partner and gets a report on their own mistakes. A second path
turns self-talk videos into transcripts, findings and Anki cards. Everything is stored locally.

## Package map (`src/self_talk_coach/`)

| Package | Owns |
|---|---|
| `cli.py` | Typer entry point; the only place that wires the parts together |
| `conversation/` | `stc talk`: session loop, partner, speech in and out, help ladder, question banks, report |
| `practice/` | `stc web`: FastAPI server, static page, sign-in (`gate.py`, `login.py`), topic map, German sentences, coaching prompts |
| `ingest.py`, `transcribe.py`, `analyze.py`, `transcript_export.py` | Self-talk library |
| `mine.py`, `anki.py`, `enrich.py` | New words and Anki export (`enrich.py` is a stub) |
| `domain.py`, `db.py`, `paths.py` | Enums, SQLite schema and queries, the `data/` layout |

`practice/` may import from `conversation/`, never the other way round. `domain.py` and `paths.py`
import nothing above them.

## Prompts and models

| Prompt | File | Model setting |
|---|---|---|
| Partner, Mein Tag, interview role | `conversation/partner.py` | `STC_PARTNER_MODEL`, then `STC_FALLBACK_MODEL` |
| Session report | `conversation/report_llm.py` | `STC_REPORT_MODEL` |
| Self-talk analysis | `analyze.py` | `STC_REPORT_MODEL` |
| Browser answers and discussions | `practice/coach.py` | partner or report model, then the fallback |

## Enforced invariants

- No circular imports; the import direction above (not checked by a linter)
- Max file size: 800 lines (`scripts/lint-arch.sh`)
- No magic strings for domain values (enums/const maps only)

## Decision log

<!-- YYYY-MM-DD — decision — why (one line each) -->

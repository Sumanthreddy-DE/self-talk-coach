# self-talk-coach

Spoken German practice from the command line. A voice conversation partner that
waits when you freeze, plus a local library that transcribes your own German
self-talk videos.

> **Kurzfassung (DE):** `stc talk` führt ein gesprochenes Gespräch auf Deutsch.
> Du sprichst, Deepgram transkribiert, ein LLM antwortet als Gesprächspartner,
> edge-tts spricht die Antwort. Wenn du nach einer Frage stockst, hilft der Partner
> schrittweise weiter. Fehler greift er korrigiert wieder auf, ohne Grammatikvortrag.
> Nach jedem Gespräch kommt ein Bericht: deine häufigsten Fehler mit Korrektur, Freeze-Zeiten,
> Hörverstehen und neue Wörter mit Bedeutung. Im Vorstellungsgespräch siezt dich der Partner.
> Dazu kommt eine lokale Mediathek: eigene Selbstgespräch-Videos importieren und mit
> faster-whisper offline transkribieren.

Built for one learner (me) who wants to speak more and freeze less.
It is a personal tool, shared as-is.

## What it does

### 1. Conversation partner: `stc talk`

One turn looks like this:

1. You press **SPACE**, speak German, press **SPACE** again.
2. Deepgram (`nova-3`, German) transcribes what you said.
3. An LLM partner answers in German through any OpenAI-compatible chat endpoint.
   If you made a mistake, it repeats your sentence back in corrected form, the way
   a native speaker would ask a follow-up question. No explanation, no lecture.
4. `edge-tts` reads the reply aloud (default voice `de-DE-SeraphinaMultilingualNeural`).

If you go quiet after a question, a **help ladder** steps in. The default timings
are 4, 8 and 12 seconds:

| After | The partner |
|---|---|
| 4 s | Nudges you ("Lass dir ruhig Zeit.") |
| 8 s | Offers a sentence starter |
| 12 s | Rephrases the question more simply |

Topics come from your own **question banks**: Markdown files with `## ` sections and
numbered questions. Pick a scenario at the start or switch mid-conversation. Sections
named in `STC_PHRASE_SECTIONS` hold sentences *you* should say; for those, the partner
role-plays a situation that invites the phrase instead of asking it as a question.

**Job interview.** Sections whose name starts with `Interview` (for example
`## Interview: Core`) turn the partner into an HR interviewer. It says "Sie" in every
question, correction and hint, asks the questions in the order of your bank, and lets an
answer run up to 120 s instead of 60 s.
For daily practice with one real application per day, see
[`docs/interview-tag-runbook.md`](docs/interview-tag-runbook.md).

**Comprehension check.** Every 4th partner turn asks no question. The partner tells you
something with two concrete details (team size, a city, a number) and asks you to retell
it. The report scores the retelling 0–2.

**Mein Tag.** `stc talk --mein-tag` (or `m` in the start menu) is free talk about your day.
The partner only asks short follow-up questions, never corrects you while you talk,
gives German words back for any English you use, and waits about 15 s before helping.

Keys during a conversation:

| Key | Action |
|---|---|
| `SPACE` | Start / stop speaking |
| `r` | Repeat the last reply |
| `s` | Repeat it slower |
| `t` | Show the reply as text |
| `f` | Scenario list |
| `w` | Next scenario |
| `q` | End the conversation |

Every turn is saved: text and timings in a local SQLite database, audio as Opus files
under `data/conversations/<id>/`.

### 2. Session report

When a conversation ends, one LLM call (default `claude-sonnet-5`) reads the transcript and
`stc talk` prints a report, saved as `data/conversations/<id>/report.md`:

| Section | What it shows |
|---|---|
| Top-Fehler | Your most frequent error types, each with your sentence and the corrected one |
| Besser formulieren | Correct but unnatural sentences, said more naturally |
| Englisch → Deutsch | English words you used, with the German word |
| Freeze | Seconds before each answer, median, change against your last conversations |
| Hörhilfen | How often you used replay, slower or text, and which partner sentences were hard |
| Rettungssätze | Phrases you used to buy time, and where help came but you used none |
| Verständnis-Checks | Score per comprehension check and what you left out |
| Neue Wörter | Partner words outside a ~4000-word B1 list that you have not used yourself, with an English meaning |

Every quoted sentence is checked against what you actually said; a finding whose quote is
not in your turn is dropped, and the console says how many. Capitalisation and punctuation
come from speech-to-text, so they are never reported as errors. If the report call fails,
you still get the numbers, and `stc report <id>` runs it again.

New words also collect in one file, `data/neue-woerter.md`, newest conversation first:

```markdown
## Gespräch 13 — 2026-10-24 — Interview: Core
- [ ] **Vollzeitstelle** — full-time position · „… und suchen jetzt eine Vollzeitstelle?“
- [ ] **mittelständisch** — medium-sized (company) · „Wir sind ein mittelständisches Unternehmen …“
```

Tick a word (`[x]`) once you have taken it into your own list; ticks survive a rerun.

If the main model fails, the partner retries with the fallback model and the console
says so. If both fail, the session asks the scenario question directly rather than
stopping.

### 3. Review and Anki cards

The report stores its corrections as suggestions. Review them, then turn the approved
ones into Anki cards (`.apkg`, imports into Anki desktop and AnkiDroid):

```bash
stc review list                            # pending and deferred suggestions
stc review show 12                         # one suggestion with the sentence it came from
stc review approve 12                      # or: reject / defer, with --note "..."
stc export anki                            # new approved items -> data/exports/anki/stc-<time>.apkg
```

Each run exports only items not exported before; `--all` exports every approved item
again. Cards keep a fixed id, so importing a later package updates them instead of
adding duplicates.

### 4. Self-talk library

Record yourself talking German, then turn the videos into searchable transcripts.
Transcription runs locally with `faster-whisper`; nothing leaves your machine.

```bash
stc init                                   # create data/ and the SQLite database
# drop videos into data/media/inbox/
stc import                                 # move them into the library, skip duplicates
stc transcribe                             # faster-whisper, default: medium, int8, CPU
stc export transcripts --format markdown   # or --format json
stc analyze                                # corrections and better phrasings -> stc review
```

`stc analyze` sends each new transcript to the report model in one call (same gateway
settings as `stc talk`) and stores what it finds as suggestions for `stc review`. Every
suggestion quotes a segment of the transcript; a finding whose quote is not in that
segment is dropped and the console says how many. `stc analyze --media-id 3` reruns one
recording without duplicating suggestions you already decided on.

## Requirements

- Python 3.12+
- `ffmpeg` on `PATH` (audio extraction and Opus storage)
- **Windows** for `stc talk`: key handling uses `msvcrt`, so it needs a real Windows
  console. The library commands are not tied to Windows.
- A microphone and speakers
- For `stc talk`: a Deepgram API key and an OpenAI-compatible chat endpoint that
  serves the partner and fallback models

## Setup

```powershell
git clone https://github.com/Sumanthreddy-DE/self-talk-coach.git
cd self-talk-coach
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
copy .env.example .env
```

Fill in `.env`:

| Variable | Needed for | Default |
|---|---|---|
| `DEEPGRAM_API_KEY` | `stc talk`, `stc web` (required) | none |
| `GATEWAY_BASE_URL`, `GATEWAY_API_KEY` | `stc talk`, `stc web` (required) | none |
| `STC_PRACTICE_ROOTS` | `stc web` (required): `;`-separated Markdown folders with distinct names | none |
| `STC_PRACTICE_SKIP` | `stc web`: `;`-separated globs replacing the defaults; leave unset to keep them | `DEFAULT_SKIP` in `practice/config.py` |
| `STC_TTS_VOICE_EN` | English discussion voice | `en-US-AvaMultilingualNeural` |
| `STC_WEB_PORT` | Loopback port for `stc web` | `8791` |
| `STC_QUESTION_BANKS` | `stc talk` (required): `;`-separated absolute paths to your Markdown banks, read in place | none |
| `STC_PARTNER_MODEL` | Main partner model | `claude-sonnet-5` |
| `STC_FALLBACK_MODEL` | Used when the main model fails | `glm-5-3` |
| `STC_TTS_VOICE` | edge-tts voice | `de-DE-SeraphinaMultilingualNeural` |
| `STC_LADDER_SECONDS` | Help-ladder timings | `4,8,12` |
| `STC_MEIN_TAG_LADDER_SECONDS` | Help-ladder timings in Mein Tag | `15,25,35` |
| `STC_REPORT_MODEL` | Model for the session report | `claude-sonnet-5` |
| `STC_PHRASE_SECTIONS` | Bank sections that hold phrases to say | `Daily Life In Germany;Office German;Szenario` |

A question bank looks like this:

```markdown
## Daily
1. Was hast du heute schon gemacht?
2. Wie sieht dein typischer Morgen aus?

## Office German
1. Könnten Sie mir das bitte noch einmal erklären?
```

Optional: put a short description of yourself in `data/learner-profile.md` (level,
job, interests). The partner reads it and adapts.

Run from the repo root, since `data/` is relative:

```powershell
stc talk                                # choose a scenario from the menu
stc talk --scenario "Interview: Core"   # or start in one directly
stc talk --mein-tag                     # free talk about your day
stc report 13                           # rebuild the report of conversation 13
```

Or double-click `scripts\talk.bat`: it opens in the repo root and starts `stc talk` with
the scenario menu (type a number or `m`, then Enter). `scripts\mein-tag.bat` starts Mein Tag
directly. For a desktop icon, right-click it → *Send to* → *Desktop (create shortcut)*.

**Start check.** Before the first turn, `stc talk` sends one short partner turn to the
partner model. If that model fails, a `[Hinweis]` line says so and the fallback model takes
over for the whole session; if both fail, `stc talk` stops with the reasons before you start
talking. `--no-preflight` skips the check (and says so). To see which gateway models answer
right now, and how fast, run `stc preflight` (`--runs 3` for three probes per model,
`-m <model>` for one model).

The new-word list needs the spaCy German model once:
`.venv\Scripts\python -m spacy download de_core_news_lg`. Without it the report skips
that section and says why.

## Browser practice (`stc web`)

Set the required variables above and run `stc web` from the repo root on the VPS.
It listens only on `127.0.0.1:8791` (`--port` overrides the configured port).
Open the private HTTPS proxy URL in your browser. The microphone requires a
secure context and a browser that records Opus in WebM.

**Sign-in.** Without a password the page answers only on this machine and on its Tailscale
name (`*.ts.net`). `stc web-password` sets one; from then on every address needs it, and
visitors see a sign-in page. A device stays signed in for 180 days. A new password signs out
every device. After 5 wrong tries an address waits 15 minutes. Set the password before you put
the page on a public domain ([runbook](docs/practice-web-runbook.md)).

The page shows one language at a time; the DE/EN switch changes it everywhere.

- **Topics** is for reading: areas, groups, sections, and each question with its stored
  answer. All closed at first. Reload after editing the folders or the private files below.
- **Today** is for practice. Pick a topic and get a random question from it. Type an answer
  or press Record (Space) to start and again to send. The answer is saved at once and shown
  next to the stored one; you compare them and mark it "Not yet", "Almost" or "Got it".
  Questions marked "Not yet" come back most often. No AI is involved, except when you
  press "Improve my text with AI".
- **German** trains everyday sentences. "Say it" shows the English and you say it in German.
  "Hear it" plays the German and you write what you heard. The page then marks the words that
  differ. "Check my German with AI" is a button, because other words can be right too.
- **Discussion** is a talk with the AI partner. The language locks when you start. Stop to
  request notes.
- **History** reopens past answers and discussions.

**Topic map.** `data/practice/topic-map.toml` is optional and private. It sorts topics
into areas and groups, and hides what you don't want to practise. A topic is written as
`Folder/file.md#Heading`:

```toml
hide = [
  "Garden/plan.md",                       # a whole file
  "Garden/beds.md#Old notes",             # a `#` or `##` section
  "Garden/beds.md#Soil#What is compost?", # one numbered question in a section
]

[[area]]
name = "Garden"

[[area.group]]                  # chosen topics
name = "Beds"
topics = ["Garden/beds.md#Soil", "Garden/beds.md#Water"]

[[area.group]]                  # one group per `#` heading; add a name for a single group
file = "Garden/tools.md"

[[area.group]]                  # one entry with a DE/EN switch, paired by the number
de = "Garden/fragen.md"         # that starts each heading (`## 1.2 ...`)
en = "Garden/questions.md"

[[area.group]]                  # sentences to use, not questions: open for discussion,
name = "Useful sentences"       # never drawn by Today
phrases = true
topics = ["Garden/phrases.md#At the shop"]

[[area.group]]                  # hard questions: Today asks them only when you pick this
name = "Deep questions"         # group, not in "All topics"
extra = true
topics = ["Garden/beds.md#Soil chemistry"]
```

The German tab takes its sentences from the same file. A table needs the columns `German` and
`English` (or `Deutsch` and `Englisch`); `Typ` and `Notiz` are optional:

```toml
[[german]]
name = "At the shop"            # numbered sentences from topics
topics = ["Garden/phrases.md#At the shop"]

[[german]]
name = "Garden words"           # rows of a table
file = "Garden/words.md"
types = ["Satz"]                # only these values of "Typ"
extra = true                    # only when you pick it, not in "All sentences"

[[german]]
name = "My days"                # the sentences in the "Example" (or "Beispiel") column,
file = "Garden/diary/2026-*.md" # here from many files; the word is shown after the answer
examples = true
```

A sentence without English is translated once by the AI, then saved.

Topics missing from the map appear under "Not sorted yet". The page also says when the
map is missing or broken, and when an entry matches nothing or is listed twice. Old
discussions about hidden topics still open in **History**.

**Prepared questions.** `data/practice/questions.toml` is optional and private too. It turns
a section that is a short label or a script into a real question, and replaces the
questions found in that section. Repeat a topic to give it several questions:

```toml
[[ask]]
topic = "Garden/beds.md#Soil"
de = "Wie bereiten Sie den Boden vor?"
en = "How do you prepare the soil?"
```

**Answers.** The page reads an answer from the Markdown where it can: the text of a
section with a single question, a quote under `**DE**` or `**EN**`, or `> Answer:` below a numbered
question. `data/practice/answers.toml` (optional, private) fills the gaps and wins over the files; its answers
are marked on the page as written by Claude. `question` is the exact text in either language:

```toml
[[answer]]
question = "How do you prepare the soil?"
de = "Ich lockere die Erde und gebe Kompost dazu."
en = "I loosen the earth and add compost."
```

A discussion opens with the question you chose; the AI writes the opening only for a
topic without one. A question that exists in one language is translated once and saved in
`data/practice/translations.json`, where you can correct it (then reload).

Deepgram receives voice answers, the gateway receives the question or the selected
topic reference and conversation, and edge-tts receives partner speech. Only the
selected text is sent for coaching. Answers, transcripts and feedback are saved
under `data/practice/`, separate from the CLI database. Recordings and reference
bodies aren't saved. Partner audio is available in memory until notes finish.

## Privacy

- `data/` (your audio, transcripts and database) is gitignored and never committed.
  The only sample in the repo, `samples/synthetic-transcript.json`, is hand-written,
  not a recording.
- `stc talk` sends your audio to Deepgram and the text to your chat endpoint.
  `stc transcribe` runs fully offline; `stc analyze` sends the transcript text (no audio)
  to your chat endpoint.

## Project layout

```
src/self_talk_coach/
├── cli.py                  # Typer entry point (`stc`)
├── conversation/           # stc talk: session loop, partner, STT, TTS, help ladder, banks, report
├── db.py, paths.py         # SQLite schema and the data/ layout
├── ingest.py, transcribe.py, transcript_export.py   # self-talk library
├── analyze.py              # stc analyze: self-talk transcript -> review suggestions
├── mine.py                 # new-word miner used by the report
├── anki.py                 # stc export anki: approved practice items -> .apkg
└── enrich.py               # card enrichment (stub, not built yet)
resources/baseline-de-b1.txt      # ~4000 B1 lemmas from wordfreq (MIT), see resources/README.md
docs/adr/                         # design decisions, e.g. own turn loop over a voice-agent framework
```

Tests: `.venv\Scripts\python -m pytest`

## Status and next steps

Active personal project. Working today: the conversation partner with job-interview
mode, comprehension checks, the session report with the new-word list, and the
self-talk library. Tested live on two job-interview conversations (2026-10-24);
Mein Tag is built and unit-tested but has not had a live run yet.

If the text-to-speech service fails, the console says why and shows the partner's
text instead, and the conversation goes on.
The review queue and Anki export work; cards hold the sentence, the correction and its
explanation. Next: enrich cards (definition, translation, gender, example) in `enrich.py`.

## License

MIT, see [LICENSE](LICENSE).

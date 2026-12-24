# Interview-Tag: daily German interview practice

One application per day: answer its questions aloud in the morning, then do the same questions
as a spoken interview with `stc talk` in the evening. Designed 2026-10-29; bank location decided
2026-12-13 (Sumanth): the question bank lives in `Myself/Interview-Prep/`, not in the career-ops
application folders and not in this repo, so the job ad text stays private.

## The bank file

`Myself/Interview-Prep/interview-tag.md` (proposed name, next to `interview-questionnaire-de.md`
and `script-bank.md`). Write it in the questionnaire format that `stc talk` already reads: one
`# N.` group per application and day, one `## N.M` heading per question, and the frame below
each question. The frame is read as the model answer, so the session report shows it under
`## Musterantworten` next to what you said.

```markdown
# 1. <Firma> (Tag 1)
## 1.1 Warum möchten Sie bei <Firma> arbeiten?
Rahmen: Situation → Aufgabe → Vorgehen → Ergebnis
**Redemittel:** Mich reizt besonders … / In meiner Masterarbeit habe ich …

## 1.2 Erklären Sie Ihr Projekt.
Rahmen: Ziel → Methode → Ergebnis

---
# 2. <Firma> (Tag 2)
## 2.1 …
```

Rules the parser needs (tested in `tests/conversation/test_question_bank.py`,
`test_interview_tag_bank_one_group_per_application`):

- `# N. ` with a number and a dot, `## N.M ` with two numbers. Without both kinds of
  heading the file is read as a plain numbered list and the frames are lost. A `# ` heading
  without a number starts a part that `stc talk` skips (room for notes).
- Each group becomes a section `Interview: <Firma> (Tag N)`: the partner speaks as an
  interviewer with "Sie" and asks the questions in file order.
- `---` or the next heading ends a frame. Lines that start with `>` are left out of the
  model answer (use them for notes to yourself).

Add the file to `STC_QUESTION_BANKS` in the laptop `.env`, separated by `;` and written with
forward slashes, for example
`STC_QUESTION_BANKS=C:/…/Myself/German-Learning/scenario-bank.md;C:/…/Myself/Interview-Prep/interview-tag.md`.

## Each day (about 25 minutes)

1. **Morning, 10 min.** Choose one application, with live ones first (a call or interview
   date), then Applied rows with a German packet. Write 5 questions from the packet (`ad.md`,
   `lebenslauf.json`, the career-ops story bank): 2 motivation, 2 experience or projects,
   1 technical from the ad. Answer each one aloud before you read its frame. Then write the
   frame and 5–8 Redemittel, not a full answer, because a full answer gets recited.
2. **Evening, 15 min.** Run `stc talk --scenario "<Firma>"` from the repo root (or choose the
   section in the menu). Answer without the sheet. The report lists mistakes, new words and
   the frames.
3. **3 days later.** Ask the 2 weakest questions of that application again. Copy them into
   the day's group.

`stc talk` checks at start that the AI partner answers (ADR 0007). On 2026-12-24 the gateway
key had no credits left until 2026-12-26 11:21 UTC: run `stc preflight` before the first
evening.

## 5-day trial

The trial is Sumanth's. After 5 days, decide whether the habit holds; only then build a skill
that writes the morning sheet (rejected on 2026-10-29 as premature).

| Tag | Datum | Firma | Morgens laut beantwortet | Abends `stc talk` (Gespräch-Nr.) | Schwächste 2 Fragen |
|---|---|---|---|---|---|
| 1 | | | | | |
| 2 | | | | | |
| 3 | | | | | |
| 4 | | | | | |
| 5 | | | | | |

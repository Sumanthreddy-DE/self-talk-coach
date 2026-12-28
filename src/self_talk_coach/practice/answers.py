"""The stored answer to each question: from the Markdown first, then from a private answer file."""

import re
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import replace
from itertools import groupby
from pathlib import Path

from pydantic import BaseModel, ConfigDict, model_validator

from .corpus import Corpus
from .questions import Prompt
from .topic_map import read_toml

_LABEL = re.compile(r"^\*\*(DE|EN)\b[^*]*\*\*\s*")
_ITEM = re.compile(r"^\d+\.\s+(.+?)\s*$")
_ANSWER = re.compile(r"^(?:Answer|Antwort):\s*")
_MARKS = re.compile(r"\*\*|`|(?<!\w)\*(?=\S)|(?<=\S)\*(?!\w)")
_OWN_LINE = re.compile(r"^(?:[-•]|\d+\.)\s")


class Answer(BaseModel):
    """An answer written for one question. `question` is its exact German or English text."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: str
    de: str | None = None
    en: str | None = None

    @model_validator(mode="after")
    def _some_text(self) -> "Answer":
        if not (self.de or self.en):
            raise ValueError("needs 'de' or 'en'")
        return self


class _AnswerFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: list[Answer] = []


def load_answers(path: Path) -> tuple[list[Answer], str | None]:
    """The file is optional. A broken one is reported on the page."""
    found, reason = read_toml(path, _AnswerFile)
    if found:
        return found.answer, None
    return [], None if reason == "not found" else f"Answer file {path} not used ({reason})."


def _tidy(lines: Sequence[str]) -> str:
    """Plain text: hard-wrapped lines joined, paragraphs and list items kept."""
    paragraphs = []
    for filled, block in groupby(lines, key=lambda line: bool(line.strip())):
        if filled:
            text = ""
            for line in map(str.strip, block):
                text += ("\n" if _OWN_LINE.match(line) else " ") + line
            paragraphs.append(_MARKS.sub("", text).strip())
    return "\n\n".join(paragraphs)


def _blocks(body: str) -> Iterator[tuple[bool, list[str]]]:
    """Runs of quoted and unquoted lines, without the quote marks."""
    for quoted, lines in groupby(body.splitlines(), key=lambda line: line.lstrip().startswith(">")):
        yield quoted, [line.strip().removeprefix(">").strip() if quoted else line for line in lines]


def _labelled(body: str) -> dict[str, str]:
    """`**EN**` or `**DE (60 seconds)**` above a quote, or at the start of the quote."""
    found: dict[str, str] = {}
    label = None
    for quoted, lines in _blocks(body):
        text = [line for line in lines if line.strip()]
        if match := _LABEL.match(text[0 if quoted else -1].strip()) if text else None:
            label = match[1].lower()
        if quoted and label:
            found.setdefault(label, _tidy([_LABEL.sub("", lines[0]), *lines[1:]]))
            label = None
    return found


def _numbered(body: str) -> dict[str, str]:
    """`> Answer:` below a numbered question."""
    found: dict[str, str] = {}
    question = None
    for quoted, lines in _blocks(body):
        if not quoted:
            items = [match[1] for line in lines if (match := _ITEM.match(line))]
            question = items[-1] if items else question
        elif question and _ANSWER.match(lines[0]):
            found[question] = _tidy([_ANSWER.sub("", lines[0]), *lines[1:]])
    return found


def _whole(body: str, paired: bool) -> str:
    """The section is the answer. In a questionnaire that is the plain text, and a quote is a note about it.
    In other files the answer is the quote on top, and plain text is a note."""
    blocks = list(_blocks(body.partition("\n---")[0].strip()))
    plain = [line for quoted, lines in blocks if not quoted for line in [*lines, ""]]
    if paired and any(line.strip() for line in plain):
        return _tidy(plain)
    return _tidy(blocks[0][1]) if blocks and blocks[0][0] else ""


def _from_files(corpus: Corpus, prompt: Prompt, alone: bool) -> dict[str, str]:
    languages = {topic.id: topic.language for topic in corpus.topics}
    paired = prompt.topics["de"] != prompt.topics["en"]
    found: dict[str, str] = {}
    for side, topic_id in prompt.topics.items():
        try:
            body = corpus.topic_body(topic_id)
        except (OSError, UnicodeError, KeyError):
            continue
        language = side if paired else languages[topic_id]
        numbered = _numbered(body)
        for text in prompt.texts.values():
            if text in numbered:
                found.setdefault(language, numbered[text])
        if alone and not numbered:  # with several questions in a section, nothing says which one it answers
            whole = _labelled(body) or {language: _whole(body, paired)}
            found.update({key: text for key, text in whole.items() if text and key not in found})
    return found


def add_answers(corpus: Corpus, prompts: Sequence[Prompt],
                written: Sequence[Answer]) -> tuple[tuple[Prompt, ...], tuple[str, ...]]:
    """`drafts` names the languages that come from the private file, so the page can say so."""
    by_question = {answer.question: answer for answer in written}
    used: set[str] = set()
    per_topic = Counter(prompt.topics["en"] for prompt in prompts if not prompt.phrase)
    result = []
    for prompt in prompts:
        if prompt.phrase:
            result.append(prompt)
            continue
        answers = _from_files(corpus, prompt, per_topic[prompt.topics["en"]] == 1)
        drafts = []
        for text in prompt.texts.values():
            if not (answer := by_question.get(text)):
                continue
            used.add(text)
            for language in ("de", "en"):
                if draft := getattr(answer, language):
                    answers[language] = draft
                    drafts.append(language)
        result.append(replace(prompt, answers=answers, drafts=tuple(dict.fromkeys(drafts))))
    problems = [f"Answer for a question not found: {question}"
                for question in by_question if question not in used]
    return tuple(result), tuple(problems)

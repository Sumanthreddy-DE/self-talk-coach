"""Index headings and questions only; re-read references for each coaching call."""

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Literal

from self_talk_coach.conversation.question_bank import parse_bank

_DE = set("der die das den dem des ein eine er sie ich wir du ist sind habe hat und oder mit für zu wie was wer warum wann wo nicht kann es im auf bei auch von als bin hast welche man sich wird wenn".split())
_EN = set("the a an i we it he she is are am have has did do and or to you your with for what why who how when where which in on of at not can that this as be if".split())
_NUMBER = re.compile(r"^S?\d+[a-z]?\.(?:\d+[a-z]?)?\s+")
_HEADINGS = re.compile(r"^#{1,2} .*$", re.MULTILINE)


def guess_language(text: str) -> Literal["de", "en"]:
    words = re.findall(r"\w+", text.casefold())
    return "de" if sum(w in _DE for w in words) > sum(w in _EN for w in words) else "en"


@dataclass(frozen=True)
class Topic:
    id: str
    file: str
    title: str
    language: str


@dataclass(frozen=True)
class Question:
    id: str
    topic_id: str
    text: str
    language: str


def _sections(text: str) -> Iterator[tuple[str, str]]:
    headings = list(_HEADINGS.finditer(text))
    for i, match in enumerate(headings):
        if match[0].startswith("## "):
            end = headings[i + 1].start() if i + 1 < len(headings) else len(text)
            yield match[0][3:].strip(), text[match.end():end].strip()


@dataclass(frozen=True)
class Corpus:
    files: tuple[str, ...]
    skipped: tuple[str, ...]
    topics: tuple[Topic, ...]
    questions: tuple[Question, ...]
    _paths: dict[str, tuple[Path, str]] = field(default_factory=dict, repr=False)

    def topic_body(self, topic_id: str) -> str:
        path, heading = self._paths[topic_id]
        if not path.is_symlink():
            bodies = [body for title, body in _sections(path.read_text(encoding="utf-8"))
                      if title == heading]
            if bodies:
                return "\n\n".join(bodies)
        raise KeyError(topic_id)


def _matches(relative: Path, pattern: str) -> bool:
    if "/" not in pattern:
        return fnmatchcase(relative.name, pattern)
    path = relative.as_posix()
    return fnmatchcase(path, pattern) or (pattern.startswith("**/") and fnmatchcase(path, pattern[3:]))


def _candidates(title: str, body: str) -> Iterator[str]:
    yield _NUMBER.sub("", title.lstrip("★ ")).lstrip("★ ").partition(" — ")[0].strip()
    yield from (seed.text for seed in parse_bank(f"## {title}\n{body}"))


def load_corpus(roots: Sequence[Path], skip: Sequence[str]) -> Corpus:
    files, skipped, topics, questions = [], [], [], []
    paths = {}
    seen = set()
    sources = sorted((f"{root.name}/{p.relative_to(root).as_posix()}", p, p.relative_to(root))
                     for root in roots for p in root.rglob("*.md"))
    for file, path, relative in sources:
        if path.is_symlink() or any(_matches(relative, glob) for glob in skip):
            skipped.append(file)
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            skipped.append(f"{file} ({type(exc).__name__})")
            continue
        files.append(file)
        language = guess_language(text)
        counts = {}
        for title, body in _sections(text):
            topic = Topic(f"{file}#{title}", file, title, language)
            if topic.id not in paths:
                topics.append(topic)
                paths[topic.id] = path, title
            n = counts.get(title, 0)
            for question in _candidates(title, body):
                if question.endswith("?") and question.casefold() not in seen:
                    seen.add(question.casefold())
                    n += 1
                    questions.append(Question(f"{topic.id}#{n}", topic.id, question, language))
            counts[title] = n
    return Corpus(tuple(files), tuple(skipped), tuple(topics), tuple(questions), paths)

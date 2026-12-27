"""What the page asks: a private question file first, then the questions in the Markdown."""

import json
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

from pydantic import BaseModel, ConfigDict, Field, RootModel, ValidationError

from .corpus import Corpus, Question
from .store import atomic_write_text
from .topic_map import Layout, read_toml


class Ask(BaseModel):
    """A question written for one topic. It replaces the questions found in that section."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    topic: str
    de: str = Field(min_length=1)
    en: str = Field(min_length=1)


class _QuestionFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ask: list[Ask] = []


def load_asks(path: Path) -> tuple[list[Ask], str | None]:
    """The file is optional. A broken one is reported on the page."""
    found, reason = read_toml(path, _QuestionFile)
    if found:
        return found.ask, None
    return [], None if reason == "not found" else f"Question file {path} not used ({reason})."


@dataclass(frozen=True)
class Prompt:
    """One question to answer, or a phrase: a sentence the learner says, never asked."""

    id: str
    topics: dict[str, str]  # the topic id shown in each language
    texts: dict[str, str]  # one or both languages
    phrase: bool = False

    def record(self) -> dict:
        language, text = next(iter(self.texts.items()))
        return {"id": self.id, "topic_id": self.topics[language], "text": text,
                "language": language, "texts": self.texts}


def _own(topics: dict[str, str], found: dict[str, list[Question]], phrase: bool) -> Iterator[Prompt]:
    """Questions from the files. A German and an English file ask the same ones, so ask them once."""
    if topics["de"] == topics["en"]:
        for q in found[topics["de"]]:
            yield Prompt(q.id, topics, {q.language: q.text}, phrase)
        return
    german, english = found[topics["de"]], found[topics["en"]]
    if len(german) == len(english):
        for de, en in zip(german, english, strict=True):
            yield Prompt(en.id, topics, {"de": de.text, "en": en.text}, phrase)
    else:  # no safe match, so take the fuller side
        language, longer = max(("de", german), ("en", english), key=lambda side: len(side[1]))
        for q in longer:
            yield Prompt(q.id, topics, {language: q.text}, phrase)


def build_prompts(corpus: Corpus, layout: Layout, asks: Sequence[Ask]) -> tuple[tuple[Prompt, ...], tuple[str, ...]]:
    prepared: dict[str, list[Ask]] = defaultdict(list)
    for ask in asks:
        prepared[ask.topic].append(ask)
    found: dict[str, list[Question]] = defaultdict(list)
    for question in corpus.questions:
        found[question.topic_id].append(question)
    prompts: list[Prompt] = []
    for group in (g for area in layout.areas for g in area["groups"]):
        for topics in group["topics"]:
            mine = [ask for id in dict.fromkeys(topics.values()) for ask in prepared.pop(id, [])]
            prompts += [Prompt(f"{topics['en']}#ask{n}", topics, {"de": ask.de, "en": ask.en})
                        for n, ask in enumerate(mine, 1)]
            if group["phrases"] or not mine:
                prompts += _own(topics, found, group["phrases"])
    problems = [f"Question for a topic not found: {id}" for id in prepared if not corpus.is_hidden(id)]
    return tuple(prompts), tuple(problems)


class _Known(RootModel[dict[str, dict[str, str]]]):
    pass


class Translations:
    """Translated questions in one JSON file, {"de": {original: translation}}, so each is made once."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = Lock()
        self._known: dict[str, dict[str, str]] = {}
        self.problem: str | None = None
        try:
            self._known = _Known.model_validate_json(path.read_text(encoding="utf-8")).root
        except FileNotFoundError:
            pass
        except (OSError, UnicodeError, ValidationError) as exc:
            self.problem = f"Translations {path} not used ({type(exc).__name__}). New ones are not saved."

    def complete(self, texts: dict[str, str]) -> dict[str, str]:
        """Add the other language where it is known."""
        original = next(iter(texts.values()))
        saved = {language: known[original] for language, known in self._known.items() if original in known}
        return {**saved, **texts}

    def add(self, language: str, original: str, text: str) -> None:
        with self._lock:
            self._known.setdefault(language, {})[original] = text
            if not self.problem:  # never overwrite a file that could not be read
                atomic_write_text(self._path, json.dumps(self._known, ensure_ascii=False, indent=1))

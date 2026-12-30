"""Sort topics into areas and groups from a private TOML file, without touching the Markdown."""

import re
import tomllib
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .corpus import Corpus, Topic

_PAIR_NUMBER = re.compile(r"^\d+[a-z]?\.\d+[a-z]?(?=\s)")
UNSORTED = "Not sorted yet"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Group(_Strict):
    """One of: listed topic ids, a whole file, or a German and an English file paired by number."""

    name: str | None = None
    topics: list[str] | None = None
    file: str | None = None
    de: str | None = None
    en: str | None = None
    phrases: bool = False  # sentences the learner says, so they are never asked as questions
    extra: bool = False  # asked only when the learner picks this group

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if (self.de is None) != (self.en is None):
            raise ValueError("'de' and 'en' belong together")
        if sum(source is not None for source in (self.topics, self.file, self.de)) != 1:
            raise ValueError("a group needs either 'topics', 'file', or 'de' and 'en'")
        if self.topics is not None and not self.name:
            raise ValueError("a group with 'topics' needs a 'name'")
        return self


class Area(_Strict):
    name: str
    group: list[Group] = Field(min_length=1)


class Source(_Strict):
    """German sentences to practise: numbered lines in topics, or a table with German and English."""

    name: str
    topics: list[str] | None = None
    file: str | None = None
    types: list[str] | None = None  # keep only these values of the table's "Typ" column
    examples: bool = False  # practise the table's example sentences, not its words
    extra: bool = False  # practised only when the learner picks this group

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if (self.topics is None) == (self.file is None):
            raise ValueError("German sentences need either 'topics' or 'file'")
        if self.examples and self.file is None:
            raise ValueError("'examples' needs a 'file' with a table")
        return self


class TopicMap(_Strict):
    hide: list[str] = []
    area: list[Area] = []
    german: list[Source] = []


def read_toml[M: BaseModel](path: Path, model: type[M]) -> tuple[M | None, str | None]:
    """The checked file, or the reason why it can't be used."""
    try:
        return model.model_validate(tomllib.loads(path.read_text(encoding="utf-8"))), None
    except FileNotFoundError:
        return None, "not found"
    except ValidationError as exc:
        first = exc.errors()[0]
        return None, f"{'.'.join(map(str, first['loc']))}: {first['msg']}"
    except (OSError, ValueError) as exc:
        return None, str(exc) or type(exc).__name__


def load_topic_map(path: Path) -> tuple[TopicMap, str | None]:
    """The map, or an empty one plus the reason to show on the page."""
    found, reason = read_toml(path, TopicMap)
    if found:
        return found, None
    return TopicMap(), f"Topic map {path} not used ({reason}). Nothing is sorted or hidden."


def _same(value: str) -> dict[str, str]:
    return {"de": value, "en": value}


@dataclass(frozen=True)
class Layout:
    """What the page shows. Every name and topic has a German and an English side."""

    areas: tuple[dict, ...]
    problems: tuple[str, ...]


class _Sorter:
    def __init__(self, corpus: Corpus) -> None:
        self.corpus = corpus
        self.known = {topic.id: topic for topic in corpus.topics}
        self.files: dict[str, list[Topic]] = defaultdict(list)
        for topic in corpus.topics:
            self.files[topic.file].append(topic)
        self.placed: set[str] = set()
        self.problems: list[str] = []

    def _new(self, topics: Sequence[Topic]) -> list[Topic]:
        """Keep one copy per page: a topic stays where the map puts it first."""
        for topic in topics:
            if topic.id in self.placed:
                self.problems.append(f"Listed twice, shown once: {topic.id}")
        fresh = [topic for topic in topics if topic.id not in self.placed]
        self.placed.update(topic.id for topic in fresh)
        return fresh

    def _check_file(self, file: str) -> None:
        if file not in self.files and file not in self.corpus.hidden:
            self.problems.append(f"File in the map has no topics: {file}")

    def _file(self, file: str) -> list[Topic]:
        self._check_file(file)
        return self._new(self.files.get(file, []))

    def _listed(self, ids: Sequence[str]) -> list[Topic]:
        for missing in ids:
            if missing not in self.known and not self.corpus.is_hidden(missing):
                self.problems.append(f"Topic in the map not found: {missing}")
        return self._new([self.known[i] for i in ids if i in self.known])

    def _numbered(self, file: str) -> dict[str, Topic]:
        numbered: dict[str, Topic] = {}
        self._check_file(file)
        for topic in self.files.get(file, []):
            match = _PAIR_NUMBER.match(topic.title)
            if match and match[0] not in numbered:
                numbered[match[0]] = topic
            else:  # stays unplaced, so it shows under "Not sorted yet"
                self.problems.append(f"Cannot pair by number: {topic.id}")
        return numbered

    def _pairs(self, de_file: str, en_file: str) -> Iterator[dict]:
        sides = {"de": self._numbered(de_file), "en": self._numbered(en_file)}
        groups: dict[str, dict] = {}
        for number in dict.fromkeys([*sides["de"], *sides["en"]]):
            found = {language: side[number] for language, side in sides.items() if number in side}
            fresh = self._new(list(found.values()))
            found = {language: topic for language, topic in found.items() if topic in fresh}
            if not found:
                continue
            only = next(iter(found.values()))
            if len(found) == 1 and all(sides.values()):
                self.problems.append(f"Only in one language: {only.id}")
            pair = {language: found.get(language, only) for language in sides}
            key = number.partition(".")[0]
            group = groups.setdefault(
                key, {"name": {language: topic.part for language, topic in pair.items()}, "topics": []})
            group["topics"].append({language: topic.id for language, topic in pair.items()})
        yield from groups.values()

    def groups(self, group: Group) -> Iterator[dict]:
        for found in self._sources(group):
            yield {**found, "phrases": group.phrases, "extra": group.extra}

    def _sources(self, group: Group) -> Iterator[dict]:
        if group.de is not None and group.en is not None:
            yield from self._pairs(group.de, group.en)
            return
        topics = self._listed(group.topics) if group.file is None else self._file(group.file)
        parts: dict[str, list[dict]] = {}
        for topic in topics:
            parts.setdefault(group.name or topic.part or topic.file, []).append(_same(topic.id))
        for name, members in parts.items():
            yield {"name": _same(name), "topics": members}

    def unsorted(self) -> Iterator[dict]:
        for file, topics in self.files.items():
            rest = [_same(topic.id) for topic in topics if topic.id not in self.placed]
            if rest:
                yield {"name": _same(file), "topics": rest, "phrases": False, "extra": False}


def arrange(corpus: Corpus, topic_map: TopicMap, problem: str | None = None) -> Layout:
    sorter = _Sorter(corpus)
    areas = [{"name": area.name, "groups": [g for group in area.group for g in sorter.groups(group)]}
             for area in topic_map.area]
    rest = list(sorter.unsorted())
    if rest:
        areas.append({"name": UNSORTED, "groups": rest})
    stale = [f"Hidden entry matches nothing: {ref}" for ref in topic_map.hide if ref not in corpus.hidden]
    problems = [*([problem] if problem else []), *stale, *sorter.problems]
    return Layout(tuple(area for area in areas if area["groups"]), tuple(problems))

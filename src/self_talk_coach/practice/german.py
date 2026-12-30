"""German sentences to say or to understand, read from numbered lists and word tables."""

import hashlib
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from .corpus import Corpus
from .topic_map import Source

_ITEM = re.compile(r"^\s*\d+\.\s+(.+)$", re.MULTILINE)
_BRACKETS = re.compile(r"\s*\([^)]*\)")
_GERMAN = ("deutsch", "german")
_ENGLISH = ("englisch", "english")
_EXAMPLE = ("beispiel", "example")


@dataclass(frozen=True)
class Sentence:
    id: str  # made from the German text, so it survives edits elsewhere in the file
    group: str
    de: str
    en: str = ""  # empty until it is translated once
    note: str = ""
    topic: str = ""
    extra: bool = False


def spoken(de: str) -> str:
    """What to read aloud: no plural endings or gaps, and a pause between two versions."""
    return re.sub(r"\s*(?:…|\.\.\.)\s*", " ", _BRACKETS.sub("", de)).replace(" / ", ", ").strip()


def _column(header: Sequence[str], names: Sequence[str]) -> int | None:
    return next((i for i, cell in enumerate(header) if cell.casefold() in names), None)


def _rows(text: str) -> Iterator[dict[str, str]]:
    """Rows of every Markdown table that has a German and an English column."""
    columns: dict[str, int] | None = None
    in_table = False
    for line in text.splitlines():
        if not line.lstrip().startswith("|"):
            in_table = False
            continue
        cells = [cell.strip().replace("**", "") for cell in line.strip().strip("|").split("|")]
        if not in_table:
            in_table = True
            found = {"de": _column(cells, _GERMAN), "en": _column(cells, _ENGLISH),
                     "type": _column(cells, ("typ", "type")), "note": _column(cells, ("notiz", "note")),
                     "example": _column(cells, _EXAMPLE)}
            usable = found["de"] is not None and found["en"] is not None
            columns = {k: i for k, i in found.items() if i is not None} if usable else None
        elif columns and not set("".join(cells)) <= set("-: "):
            yield {key: cells[i] if i < len(cells) else "" for key, i in columns.items()}


def _read(file: str, roots: Sequence[Path]) -> Iterator[tuple[str, str]]:
    """Name and text of a file, or of every file that fits a pattern such as "Notes/diary/2026-*.md"."""
    folder, _, rest = file.partition("/")
    root = next((root for root in roots if root.name == folder), None)
    if root is None or not rest or ".." in Path(rest).parts or Path(rest).is_absolute():
        raise FileNotFoundError(file)
    paths = sorted(path for path in root.glob(rest)
                   if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root.resolve()))
    if not paths:
        raise FileNotFoundError(file)
    for path in paths:
        yield path.stem, path.read_text(encoding="utf-8")


def _example(row: dict[str, str], file: str) -> dict[str, str]:
    """The example sentence, with its word and its file (a diary day) as the note."""
    return {"de": row.get("example", "").strip("*_ "), "note": f"{row['de']} = {row['en']} · {file}"}


def _found(source: Source, corpus: Corpus, roots: Sequence[Path], problems: list[str]) -> Iterator[dict[str, str]]:
    for topic in source.topics or []:
        try:
            yield from ({"de": text.strip(), "topic": topic} for text in _ITEM.findall(corpus.topic_body(topic)))
        except (KeyError, OSError, UnicodeError):
            problems.append(f"German sentences not found: {topic}")
    if source.file:
        try:
            rows = [(row, name) for name, text in _read(source.file, roots) for row in _rows(text)]
        except (OSError, UnicodeError):
            problems.append(f"German sentences not found: {source.file}")
            return
        yield from (_example(row, name) if source.examples else row for row, name in rows
                    if not source.types or row.get("type") in source.types)


def load_sentences(sources: Sequence[Source], corpus: Corpus,
                   roots: Sequence[Path]) -> tuple[tuple[Sentence, ...], tuple[str, ...]]:
    problems: list[str] = []
    sentences: dict[str, Sentence] = {}  # one copy of each, where it is listed first
    for source in sources:
        before = len(problems)
        rows = [row for row in _found(source, corpus, roots, problems) if row["de"]]
        if not rows and len(problems) == before:
            problems.append(f"No German sentences found for: {source.name}")
        for row in rows:
            id = hashlib.sha256(row["de"].casefold().encode()).hexdigest()[:16]
            sentences.setdefault(id, Sentence(id, source.name, row["de"], row.get("en", ""), row.get("note", ""),
                                              row.get("topic", ""), source.extra))
    return tuple(sentences.values()), tuple(problems)

"""Atomic practice records for a single local web process."""

import json
import os
import re
from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from .corpus import Topic


def atomic_write_text(path: Path, text: str) -> None:
    atomic_write_bytes(path, text.encode("utf-8"))


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False)
    try:
        with temp:
            temp.write(data)
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _save(path: Path, data: dict) -> None:
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2))


def _attempt(record: dict, id: str) -> dict:
    """Answers from before 2026-12-28 have no id, so they can't be found here."""
    for attempt in record["attempts"]:
        if attempt.get("id") == id:
            return attempt
    raise KeyError(id)


class PracticeStore:
    def __init__(self, data_dir: Path) -> None:
        self._days = data_dir / "daily"
        self._sessions = data_dir / "discussions"
        self._daily_lock = Lock()

    def load_day(self, day: date) -> dict:
        return _read(self._days / f"{day.isoformat()}.json")

    def add_attempt(self, day: date, attempt: dict) -> None:
        with self._daily_lock:
            path = self._days / f"{day.isoformat()}.json"
            record = _read(path) if path.exists() else {"date": day.isoformat(), "attempts": []}
            record["attempts"].append(attempt)
            _save(path, record)

    def find_attempt(self, day: date, id: str) -> dict:
        return _attempt(self.load_day(day), id)

    def update_attempt(self, day: date, id: str, changes: dict) -> dict:
        with self._daily_lock:
            record = self.load_day(day)
            attempt = _attempt(record, id)
            attempt.update(changes)
            _save(self._days / f"{day.isoformat()}.json", record)
            return attempt

    def attempts(self) -> Iterator[dict]:
        """All saved answers, oldest first."""
        for path in sorted(self._days.glob("*.json")):
            yield from _read(path)["attempts"]

    def history(self) -> dict:
        days = []
        for path in sorted(self._days.glob("*.json"), reverse=True):
            if count := len(_read(path)["attempts"]):
                days.append({"date": path.stem, "attempts": count})
        sessions = []
        for path in sorted(self._sessions.glob("*/session.json"), reverse=True):
            record = _read(path)
            sessions.append({k: record[k] for k in ("id", "title", "language", "started", "status")})
        return {"days": days, "discussions": sessions}

    def _folder(self, id: str) -> Path:
        if not re.fullmatch(r"[0-9]{8}-[0-9]{6}(?:-[0-9]+)?", id):
            raise ValueError("Invalid discussion id")
        return self._sessions / id

    def new_discussion(self, topic: Topic, language: str, now: datetime) -> str:
        stamp = now.strftime("%Y%m%d-%H%M%S")
        sid, suffix = stamp, 0
        while True:
            try:
                self._folder(sid).mkdir(parents=True)
                break
            except FileExistsError:
                suffix += 1
                sid = f"{stamp}-{suffix:04d}"
        self.save_discussion(sid, {
            "id": sid, "title": topic.title, "topic_id": topic.id, "language": language,
            "started": now.isoformat(), "entries": [], "status": "active", "error": None,
        })
        return sid

    def load_discussion(self, id: str) -> dict:
        return _read(self._folder(id) / "session.json")

    def save_discussion(self, id: str, data: dict) -> None:
        _save(self._folder(id) / "session.json", data)

    def notes_path(self, id: str) -> Path:
        return self._folder(id) / "notes.md"

    def audio_path(self, id: str, n: int) -> Path:
        return self._folder(id) / f"{n}.mp3"

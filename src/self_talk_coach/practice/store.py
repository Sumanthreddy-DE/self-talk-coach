"""Atomic practice records for a single local web process."""

import hashlib
import json
import os
import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from .corpus import Topic


def pick_daily(day: date, question_ids: Sequence[str]) -> str:
    if not question_ids:
        raise ValueError("No practice questions available")
    digest = hashlib.sha256(day.isoformat().encode()).hexdigest()
    return sorted(question_ids)[int(digest, 16) % len(question_ids)]


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", suffix=".tmp", delete=False)
    try:
        with temp:
            temp.write(text)
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _save(path: Path, data: dict) -> None:
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2))


class PracticeStore:
    def __init__(self, data_dir: Path) -> None:
        self._days = data_dir / "daily"
        self._sessions = data_dir / "discussions"
        self._daily_lock = Lock()

    def load_day(self, day: date) -> dict:
        return _read(self._days / f"{day.isoformat()}.json")

    def daily(self, day: date, questions: Mapping[str, dict]) -> dict:
        """The day's record. The first call picks the question; later changes to the files don't matter."""
        with self._daily_lock:
            path = self._days / f"{day.isoformat()}.json"
            if path.exists():
                return _read(path)
            question = questions[pick_daily(day, list(questions))]
            record = {"date": day.isoformat(), "question": question, "attempts": []}
            _save(path, record)
            return record

    def add_attempt(self, day: date, attempt: dict) -> dict:
        with self._daily_lock:
            record = self.load_day(day)
            record["attempts"].append(attempt)
            _save(self._days / f"{day.isoformat()}.json", record)
            return record

    def history(self) -> dict:
        days = []
        for path in sorted(self._days.glob("*.json"), reverse=True):
            record = _read(path)
            days.append({**record, "attempts": len(record["attempts"])})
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

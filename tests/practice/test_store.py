import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from self_talk_coach.practice.config import DEFAULT_SKIP
from self_talk_coach.practice.corpus import load_corpus
from self_talk_coach.practice.store import PracticeStore, atomic_write_text

DAY = date(2026, 1, 5)
CORPUS = load_corpus([Path(__file__).parent / 'fixtures/Garden'], DEFAULT_SKIP)


def test_concurrent_attempts_survive_restart_and_can_be_changed(tmp_path):
    store = PracticeStore(tmp_path)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda i: store.add_attempt(DAY, {'id': str(i), 'answer': str(i)}), range(12)))
    store.add_attempt(DAY - timedelta(days=1), {'answer': 'old, without an id'})
    reopened = PracticeStore(tmp_path)
    assert {a['answer'] for a in reopened.load_day(DAY)['attempts']} == {str(i) for i in range(12)}
    assert [d['attempts'] for d in reopened.history()['days']] == [12, 1]
    assert next(reopened.attempts())['answer'] == 'old, without an id', 'oldest first'
    assert reopened.update_attempt(DAY, '7', {'rating': 'good'}) == {'id': '7', 'answer': '7', 'rating': 'good'}
    assert store.find_attempt(DAY, '7')['rating'] == 'good'
    with pytest.raises(KeyError):
        reopened.update_attempt(DAY, 'gone', {})


def test_replace_failure_preserves_original(tmp_path, monkeypatch):
    path = tmp_path / 'a.txt'
    atomic_write_text(path, 'original')

    def fail(src, dst):
        assert Path(src).parent == dst.parent
        raise PermissionError

    monkeypatch.setattr(os, 'replace', fail)
    with pytest.raises(PermissionError):
        atomic_write_text(path, 'overwritten')
    assert path.read_text() == 'original'
    assert list(tmp_path.iterdir()) == [path]


def test_same_second_sessions_keep_separate_history(tmp_path):
    store = PracticeStore(tmp_path)
    now = datetime(2026, 1, 5, 9)
    first, second = [store.new_discussion(CORPUS.topics[0], lang, now) for lang in ('en', 'de')]
    assert first == '20260105-090000' and second != first
    store.save_discussion(first, dict(store.load_discussion(first), status='done'))
    assert [s['status'] for s in store.history()['discussions']] == ['active', 'done']
    assert 'carrots' not in (tmp_path / 'discussions' / first / 'session.json').read_text()
    with pytest.raises(ValueError):
        store.audio_path('..', 0)

from pathlib import Path

import pytest

from self_talk_coach.conversation.config import ConfigError
from self_talk_coach.practice.config import DEFAULT_SKIP, PracticeConfig
from self_talk_coach.practice.corpus import load_corpus

ROOT = Path(__file__).parent / 'fixtures/Garden'


def test_questions_clean_deduplicate_and_stop_at_h1():
    corpus = load_corpus([ROOT], DEFAULT_SKIP)
    assert corpus.files == ('Garden/beds.md', 'Garden/sub/obst.md')
    assert corpus.skipped == ('Garden/diary/log.md',)
    assert [q.text for q in corpus.questions] == [
        'Why rotate crops?', 'How deep is the soil?', 'Wann blüht der Apfelbaum?',
        'Wie viele Äpfel sind es?',
    ]
    assert [q.language for q in corpus.questions] == ['en', 'en', 'de', 'de']
    assert len({t.id for t in corpus.topics}) == 4
    assert corpus.questions[1].id == corpus.topics[0].id + '#2'
    body = corpus.topic_body(corpus.topics[0].id)
    assert '### More' in body and 'Storage' not in body


def test_live_body_skip_bad_utf8_and_symlinks(tmp_path):
    path = tmp_path / 'a.md'
    path.write_text('## 3. Soil?\nwet', encoding='utf-8')
    (tmp_path / 'bad.md').write_bytes(b'\xff')
    (tmp_path / 'link.md').symlink_to(path)
    corpus = load_corpus([tmp_path], [])
    assert len(corpus.files) == 1
    assert any('bad.md' in s and 'UnicodeDecodeError' in s for s in corpus.skipped)
    path.write_text('## 3. Soil?\ndry', encoding='utf-8')
    assert corpus.topic_body(corpus.questions[0].topic_id) == 'dry'
    with pytest.raises(KeyError):
        corpus.topic_body('../other.md#Unknown')


def test_settings_replace_skip():
    env = {'STC_PRACTICE_ROOTS': str(ROOT), 'STC_PRACTICE_SKIP': 'sub/*; README.md'}
    cfg = PracticeConfig.from_env(env)
    assert cfg.port == 8791
    assert load_corpus(cfg.roots, cfg.skip).files == ('Garden/beds.md', 'Garden/diary/log.md')


@pytest.mark.parametrize('root', ['', '; ', str(ROOT / 'beds.md')])
def test_invalid_root(root):
    with pytest.raises(ConfigError):
        PracticeConfig.from_env({'STC_PRACTICE_ROOTS': root})

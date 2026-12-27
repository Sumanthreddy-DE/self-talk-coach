import json

import pytest

from self_talk_coach.practice.corpus import load_corpus
from self_talk_coach.practice.questions import Translations, build_prompts, load_asks
from self_talk_coach.practice.topic_map import TopicMap, arrange

ASK = '[[ask]]\ntopic = "{}"\nde = "Neu?"\nen = "New?"\n'


@pytest.fixture
def build(tmp_path):
    root = tmp_path / 'G'
    root.mkdir()
    (root / 'de.md').write_text('# 1. A\n## 1.1 Beete\n1. Eins?\n2. Zwei?\n', encoding='utf-8')
    (root / 'en.md').write_text('# 1. A\n## 1.1 Beds\n1. One?\n', encoding='utf-8')
    (root / 'say.md').write_text('## Office\n1. Darf ich?\n', encoding='utf-8')
    groups = [{'de': 'G/de.md', 'en': 'G/en.md'},
              {'name': 'Say', 'topics': ['G/say.md#Office'], 'phrases': True}]

    def run(asks='', hide=()):
        path = tmp_path / 'questions.toml'
        path.write_text(asks, encoding='utf-8')
        found, problem = load_asks(path)
        topic_map = TopicMap.model_validate({'hide': list(hide), 'area': [{'name': 'A', 'group': groups}]})
        corpus = load_corpus([root], [], topic_map.hide)
        prompts, problems = build_prompts(corpus, arrange(corpus, topic_map), found)
        return [(p.texts, p.phrase) for p in prompts], problems, problem

    return run


def test_unequal_pair_uses_the_fuller_side_and_equal_pair_joins(build, tmp_path):
    assert build()[0] == [({'de': 'Eins?'}, False), ({'de': 'Zwei?'}, False), ({'de': 'Darf ich?'}, True)]
    (tmp_path / 'G/en.md').write_text('# 1. A\n## 1.1 Beds\n1. One?\n2. Two?\n', encoding='utf-8')
    assert build()[0][:2] == [({'de': 'Eins?', 'en': 'One?'}, False), ({'de': 'Zwei?', 'en': 'Two?'}, False)]


@pytest.mark.parametrize('topic', ['G/de.md#1.1 Beete', 'G/en.md#1.1 Beds'])
def test_prepared_questions_replace_the_section_from_either_language(build, topic):
    prompts, problems, _ = build(ASK.format(topic) * 2)
    assert prompts == [({'de': 'Neu?', 'en': 'New?'}, False)] * 2 + [({'de': 'Darf ich?'}, True)]
    assert problems == ()


def test_phrases_stay_listed_next_to_a_prepared_question(build):
    # Current rule: a prepared question in a phrases group is a phrase topic's extra question.
    prompts, _, _ = build(ASK.format('G/say.md#Office'))
    assert prompts[2:] == [({'de': 'Neu?', 'en': 'New?'}, False), ({'de': 'Darf ich?'}, True)]


def test_stale_question_is_reported_but_a_hidden_topic_is_not(build):
    assert build(ASK.format('G/gone.md#X'))[1] == ('Question for a topic not found: G/gone.md#X',)
    assert build(ASK.format('G/say.md#Office'), hide=['G/say.md'])[1] == ()


def test_missing_question_file_is_fine_and_a_broken_one_is_reported(build, tmp_path):
    assert load_asks(tmp_path / 'none.toml') == ([], None)
    for text, reason in [('[[ask]', 'not used'), ('[[ask]]\ntopic = "a"\nde = " "\nen = "b"', 'ask.0.de')]:
        prompts, _, problem = build(text)
        assert reason in problem and len(prompts) == 3


def test_translations_survive_a_restart_and_a_broken_file_is_kept(tmp_path):
    path = tmp_path / 'translations.json'
    first = Translations(path)
    first.add('de', 'One?', 'Eins?')
    assert Translations(path).complete({'en': 'One?'}) == {'de': 'Eins?', 'en': 'One?'}
    assert first.complete({'en': 'Two?'}) == {'en': 'Two?'}
    path.write_text(json.dumps({'de': 'broken'}), encoding='utf-8')
    broken = Translations(path)
    broken.add('de', 'One?', 'Eins?')
    assert broken.complete({'en': 'One?'})['de'] == 'Eins?'
    assert 'New ones are not saved' in broken.problem and path.read_text() == '{"de": "broken"}'

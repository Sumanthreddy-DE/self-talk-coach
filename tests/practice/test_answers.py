from pathlib import Path

import pytest

from self_talk_coach.practice.answers import add_answers, load_answers
from self_talk_coach.practice.config import DEFAULT_SKIP
from self_talk_coach.practice.corpus import load_corpus
from self_talk_coach.practice.questions import build_prompts
from self_talk_coach.practice.topic_map import TopicMap, arrange


@pytest.fixture
def found(tmp_path):
    """The answers read from Markdown files, by question."""
    def read(files: dict[str, str], groups: list[dict] | None = None) -> dict[str, dict[str, str]]:
        root = tmp_path / 'G'
        root.mkdir()
        for name, text in files.items():
            (root / name).write_text(text, encoding='utf-8')
        corpus = load_corpus([root], DEFAULT_SKIP, [])
        topic_map = TopicMap.model_validate({'area': [{'name': 'A', 'group': groups}]} if groups else {})
        prompts, _ = build_prompts(corpus, arrange(corpus, topic_map), [])
        answered, problems = add_answers(corpus, prompts, [])
        assert not problems and not any(p.drafts for p in answered)
        return {text: p.answers for p in answered for text in p.texts.values()}
    return read


def test_paired_files_give_the_text_and_not_the_note(found):
    pair = [{'de': 'G/de.md', 'en': 'G/en.md'}]
    answers = found({
        'de.md': '# 1. A\n## 1.1 Warum?\nWeil es **wächst**.\n\n> Vorlage: Name einsetzen.\n',
        'en.md': '# 1. A\n## 1.1 Why?\nBecause it grows.\n\n> Template: fill in the name.\n'}, pair)
    assert answers['Why?'] == {'de': 'Weil es wächst.', 'en': 'Because it grows.'}


def test_labelled_quotes_and_numbered_answers_are_read(found):
    answers = found({
        'story.md': '## Tell me about the shed?\n**EN**\n> I built it.\n\n**DE (60 seconds)**\n> Ich habe es gebaut.\n',
        'list.md': '## Tools\n1. Which spade?\n> Answer: The small one.\n2. Which rake?\n> Answer: The old one.\n'})
    assert answers['Tell me about the shed?'] == {'en': 'I built it.', 'de': 'Ich habe es gebaut.'}
    assert answers['Which spade?'] == {'en': 'The small one.'}
    assert answers['Which rake?'] == {'en': 'The old one.'}


def test_a_question_without_an_answer_stays_empty(found):
    assert found({'a.md': '## Tools\n1. Which tools?\n2. Which soil?\n'}) == {'Which tools?': {}, 'Which soil?': {}}


@pytest.mark.parametrize('text', [
    '[[answer]]\nquestion = "Why?"\n', '[[answer]]\nquestion = "Why?"\nfr = "x"\n', 'not toml'])
def test_a_broken_answer_file_is_reported(tmp_path: Path, text: str):
    path = tmp_path / 'answers.toml'
    assert load_answers(path) == ([], None), 'the file is optional'
    path.write_text(text, encoding='utf-8')
    answers, problem = load_answers(path)
    assert answers == [] and 'not used' in problem

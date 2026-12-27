import pytest

from self_talk_coach.practice.corpus import load_corpus
from self_talk_coach.practice.topic_map import UNSORTED, TopicMap, arrange, load_topic_map

DE = '# Heft\n\n## Wie geht das?\n\n# 1. Kern\n\n## 1.1 ★ Was wächst hier?\nMoos\n\n## 1.2a Wann?\n\n# 2a. Ende\n\n## 2a.1 Warum?\n'
EN = '# Key\n\n# 1. Core\n\n## 1.1 ★ What grows here?\nmoss\n\n## 1.2a When?\n\n# 2a. Close\n\n## 2a.1 Why?\n'
BANK = '# Bank\n\n## Old\n1. Was wächst hier?\n2. Wer gießt?\n\n## Plants\ntext\n\n# Part 2\n\n## Notes\nprivate\n'


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / 'G'
    folder.mkdir()
    for name, text in (('de', DE), ('en', EN), ('bank', BANK)):
        (folder / f'{name}.md').write_text(text, encoding='utf-8')
    return folder


def layout(root, **data):
    topic_map = TopicMap.model_validate(data)
    corpus = load_corpus([root], [], topic_map.hide)
    return corpus, arrange(corpus, topic_map)


def names(result):
    return {a['name']: [(g['name']['de'], g['name']['en'], len(g['topics'])) for g in a['groups']]
            for a in result.areas}


PAIR = {'name': 'Interview', 'group': [{'de': 'G/de.md', 'en': 'G/en.md'}]}


def test_pairs_by_number_under_headings_and_unlisted_topics_stay_visible(root):
    corpus, result = layout(root, area=[PAIR])
    assert names(result) == {
        'Interview': [('1. Kern', '1. Core', 2), ('2a. Ende', '2a. Close', 1)],
        UNSORTED: [('G/bank.md', 'G/bank.md', 3), ('G/de.md', 'G/de.md', 1)],
    }
    assert result.areas[0]['groups'][0]['topics'][0] == {
        'de': 'G/de.md#1.1 ★ Was wächst hier?', 'en': 'G/en.md#1.1 ★ What grows here?'}
    assert result.problems == ('Cannot pair by number: G/de.md#Wie geht das?',)
    shown = [i for a in result.areas for g in a['groups'] for t in g['topics'] for i in set(t.values())]
    assert sorted(shown) == sorted(t.id for t in corpus.topics)
    assert result.other_language('en') == {t.id for t in corpus.topics
                                           if t.file == 'G/de.md' and t.title != 'Wie geht das?'}


def test_number_in_one_language_is_shown_and_reported(root):
    (root / 'en.md').write_text(EN.replace('## 2a.1 Why?', ''), encoding='utf-8')
    _, result = layout(root, area=[PAIR], hide=['G/de.md#Wie geht das?', 'G/bank.md'])
    only = 'G/de.md#2a.1 Warum?'
    assert result.areas[0]['groups'][1]['topics'] == [{'de': only, 'en': only}]
    assert result.problems == (f'Only in one language: {only}',)


def test_hide_file_part_section_and_question(root):
    hide = ['G/en.md', 'G/bank.md#Part 2', 'G/de.md#Wie geht das?', 'G/bank.md#Old#Was wächst hier?']
    corpus, result = layout(root, hide=hide)
    ids = {t.id for t in corpus.topics}
    assert ids == {'G/bank.md#Old', 'G/bank.md#Plants', 'G/de.md#1.1 ★ Was wächst hier?',
                   'G/de.md#1.2a Wann?', 'G/de.md#2a.1 Warum?'}
    assert 'G/en.md' not in corpus.files and set(corpus.hidden) == set(hide)
    assert result.problems == ()
    # The hidden copy must not stop the kept question from being asked.
    assert [q.topic_id for q in corpus.questions if q.text == 'Was wächst hier?'] == [
        'G/de.md#1.1 ★ Was wächst hier?']
    assert corpus.topic_body('G/bank.md#Old') == '2. Wer gießt?'
    # An old discussion about a hidden topic still has its reference text.
    assert corpus.topic_body('G/bank.md#Notes') == 'private'


def test_hidden_section_does_not_swallow_a_visible_one_with_the_same_title(root):
    (root / 'bank.md').write_text('# A\n## Same\none?\n# B\n## Same\n1. Two?\n', encoding='utf-8')
    corpus, _ = layout(root, hide=['G/bank.md#A', 'G/de.md', 'G/en.md'])
    assert [t.id for t in corpus.topics] == ['G/bank.md#Same']
    assert [q.text for q in corpus.questions] == ['Two?']


def test_stale_and_double_entries_are_reported_and_shown_once(root):
    plants = 'G/bank.md#Plants'
    _, result = layout(root, hide=['G/gone.md', 'G/en.md', 'G/de.md', 'G/bank.md#Notes'], area=[
        {'name': 'A', 'group': [{'name': 'One', 'topics': [plants, 'G/bank.md#Renamed', 'G/bank.md#Notes']}]},
        {'name': 'B', 'group': [{'file': 'G/bank.md'}, {'name': 'X', 'file': 'G/typo.md'}]}])
    assert names(result) == {'A': [('One', 'One', 1)], 'B': [('Bank', 'Bank', 1)]}
    assert result.problems == (
        'Hidden entry matches nothing: G/gone.md', 'Topic in the map not found: G/bank.md#Renamed',
        f'Listed twice, shown once: {plants}', 'File in the map has no topics: G/typo.md')


@pytest.mark.parametrize('text, reason', [
    (None, 'not found'),
    ('hide = [', 'end of document'),
    ('hidden = []', 'hidden'),
    ('[[area]]\nname = "A"\n[[area.group]]\nde = "x.md"', "'de' and 'en' belong together"),
    ('[[area]]\nname = "A"\n[[area.group]]\ntopics = []', "needs a 'name'"),
    ('[[area]]\nname = "A"\n[[area.group]]\nname = "x"', "needs either 'topics'"),
])
def test_unusable_map_says_why_and_shows_everything(root, tmp_path, text, reason):
    path = tmp_path / 'topic-map.toml'
    if text is not None:
        path.write_text(text, encoding='utf-8')
    topic_map, problem = load_topic_map(path)
    assert reason in problem and 'Nothing is sorted or hidden' in problem
    corpus = load_corpus([root], [], topic_map.hide)
    result = arrange(corpus, topic_map, problem)
    assert result.problems == (problem,)
    assert list(names(result)) == [UNSORTED]
    assert sum(n for _, _, n in names(result)[UNSORTED]) == len(corpus.topics)

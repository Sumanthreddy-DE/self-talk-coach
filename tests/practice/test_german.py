import json
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from self_talk_coach.practice import server
from self_talk_coach.practice.config import PracticeConfig
from self_talk_coach.practice.german import spoken

LISTS = '# Phrases\n\n## At the shop\n\n1. Haben Sie Erde?\n2. Ich suche ... für den Garten.\n\nNo item.\n'
WORDS = '''# Words

| Typ | Deutsch | Englisch | Notiz |
|---|---|---|---|
| Satz | **Haben Sie Erde?** | Do you have soil? | |
| Satz | Die Rose blüht. / Die Rose ist offen. | The rose is in bloom. | blühen |
| Wort | die Rose (-n) | rose | |

| Other | Table |
|---|---|
| no | sentences |

| German | English |
|---|---|
| das Beet | bed |
'''
DAY = '| German | English | Example |\n|---|---|---|\n| {} | {} | {} |\n'
MAP = '''
[[german]]
name = "Shop"
topics = ["Garden/lists.md#At the shop", "Garden/lists.md#Gone"]
[[german]]
name = "Table"
file = "Garden/words.md"
types = ["Satz"]
[[german]]
name = "Words"
file = "Garden/words.md"
extra = true
[[german]]
name = "Outside"
file = "Garden/../secret.md"
[[german]]
name = "Diary"
file = "Garden/day-*.md"
examples = true
'''


class Fake:
    def __init__(self):
        self.replies, self.prompts, self.read = [], [], []

    def complete(self, model, messages, timeout):
        self.prompts.append(messages[1]['content'])
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def transcribe(self, audio, content_type, language):
        return f'heard in {language}'

    def synthesize(self, text, language):
        self.read.append((text, language))
        return b'' if text == 'das Beet' else b'mp3'


@pytest.fixture
def web(tmp_path):
    root, fake = tmp_path / 'Garden', Fake()
    root.mkdir()
    (root / 'lists.md').write_text(LISTS, encoding='utf-8')
    (root / 'words.md').write_text(WORDS, encoding='utf-8')
    (root / 'day-1.md').write_text(DAY.format('das Beet', 'bed', '*Das Beet ist neu.*'), encoding='utf-8')
    (root / 'day-2.md').write_text(DAY.format('gießen', 'to water', '') + '| neu | new | *Alles ist neu.* |\n',
                                   encoding='utf-8')
    (root / 'day-3.md').symlink_to(tmp_path / 'secret.md')
    (tmp_path / 'secret.md').write_text(WORDS, encoding='utf-8')
    data = tmp_path / 'data'
    data.mkdir()
    (data / 'topic-map.toml').write_text(MAP, encoding='utf-8')
    deps = server.WebDeps(fake, fake.transcribe, fake.synthesize, lambda: date(2026, 1, 1),
                          lambda: datetime(2026, 1, 1, 10))
    config = PracticeConfig((root,), skip=('words.md',), data_dir=data)
    with TestClient(server.create_app(config, deps), base_url='https://localhost') as client:
        yield client, fake


def sentences(client):
    return {s['de']: s for s in client.get('/api/topics').json()['sentences']}


def test_lists_and_tables_become_sentences_once(web):
    client, _ = web
    index = client.get('/api/topics').json()
    assert [(s['group'], s['de'], s['en'], s['extra']) for s in index['sentences']] == [
        ('Shop', 'Haben Sie Erde?', '', False), ('Shop', 'Ich suche ... für den Garten.', '', False),
        ('Table', 'Die Rose blüht. / Die Rose ist offen.', 'The rose is in bloom.', False),
        ('Words', 'die Rose (-n)', 'rose', True), ('Words', 'das Beet', 'bed', True),
        ('Diary', 'Das Beet ist neu.', '', False), ('Diary', 'Alles ist neu.', '', False)]
    assert [s['note'] for s in index['sentences'][-2:]] == ['das Beet = bed · day-1', 'neu = new · day-2']
    lost = [p for p in index['problems'] if p.startswith('German')]
    assert lost == ['German sentences not found: Garden/lists.md#Gone', 'German sentences not found: Garden/../secret.md']


def test_missing_english_is_translated_once(web):
    client, fake = web
    asked = {'id': sentences(client)['Haben Sie Erde?']['id']}
    fake.replies = [OSError(), OSError()]
    failed = client.post('/api/german/english', params=asked)
    assert failed.status_code == 503 and 'Translation failed' in failed.json()['detail']
    fake.replies = ['Do you have soil?']
    for _ in range(2):
        assert client.post('/api/german/english', params=asked).json() == {'en': 'Do you have soil?', 'notice': None}
    assert sentences(client)['Haben Sie Erde?']['en'] == 'Do you have soil?'


def test_answers_are_saved_and_rated_for_each_kind_of_practice(web):
    client, fake = web
    rose = sentences(client)['Die Rose blüht. / Die Rose ist offen.']
    said = client.post('/api/german/answers', params={'id': rose['id'], 'mode': 'say'}, json={'text': 'Rose blüht'}).json()
    heard = client.post('/api/german/answers', params={'id': rose['id'], 'mode': 'listen'}, content=b'webm',
                        headers={'content-type': 'audio/webm'}).json()
    assert (said['expected'], said['mode'], said['question']['note']) == (rose['de'], 'say', 'blühen')
    assert heard['answer'] == 'heard in de'
    client.post(f"/api/answers/{said['day']}/{said['id']}/rating", json={'rating': 'again'})
    assert sentences(client)[rose['de']]['ratings'] == {'say': 'again', 'listen': None}
    fake.replies = [json.dumps({'improved': 'Die Rose blüht.', 'changes': []})]
    better = client.post(f"/api/answers/{said['day']}/{said['id']}/improve").json()
    assert better['improved'] == 'Die Rose blüht.' and 'The rose is in bloom.' in fake.prompts[-1]
    assert client.post('/api/german/answers', params={'id': rose['id'], 'mode': 'sing'}, json={'text': 'x'}).status_code == 422
    assert client.post('/api/german/answers', params={'id': 'x', 'mode': 'say'}, json={'text': 'x'}).status_code == 404


def test_a_sentence_is_read_aloud_once_and_kept(web):
    client, fake = web
    known = sentences(client)
    for _ in range(2):
        audio = client.get('/api/german/speech', params={'id': known['die Rose (-n)']['id']})
        assert (audio.content, audio.headers['content-type']) == (b'mp3', 'audio/mpeg')
    assert fake.read == [('die Rose', 'de')]
    assert client.get('/api/german/speech', params={'id': known['das Beet']['id']}).status_code == 503
    assert client.get('/api/german/speech', params={'id': '../topic-map'}).status_code == 404


def test_spoken_text_has_no_brackets_or_gaps():
    assert spoken('mir ist kalt / warm') == 'mir ist kalt, warm'
    assert spoken('Ich schlage vor, dass wir ...') == 'Ich schlage vor, dass wir'
    assert spoken('die Scheibe (-n)') == 'die Scheibe'

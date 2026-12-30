import asyncio
import json
import tomllib
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from self_talk_coach.cli import app
from self_talk_coach.practice import server
from self_talk_coach.practice.config import PracticeConfig

ROOT = Path(__file__).parent / 'fixtures/Garden'
NOTES = json.dumps({'covered': ['sprouts'], 'missed': [], 'errors': [], 'phrasing': []})
AUDIO = {'content': b'webm', 'headers': {'content-type': 'audio/webm;codecs=opus'}}


class Fake:
    def __init__(self):
        self.responses = []
        self.heard = []
        self.transcript = 'green'
        self.fail_synthesize = False
        self.started = Event()
        self.release = Event()

    def complete(self, model, messages, timeout):
        response = self.responses.pop(0)
        if response == 'block':
            self.started.set()
            assert self.release.wait(5)
            return NOTES
        if isinstance(response, Exception):
            raise response
        return response

    def transcribe(self, audio, content_type, language):
        self.heard.append((audio, content_type, language))
        if isinstance(self.transcript, Exception):
            raise self.transcript
        return self.transcript

    def synthesize(self, text, language):
        if self.fail_synthesize:
            raise OSError('private')
        return language.encode()


@pytest.fixture
def web(tmp_path):
    fake = Fake()
    deps = server.WebDeps(fake, fake.transcribe, fake.synthesize, lambda: date(2026, 1, 1),
                          lambda: datetime(2026, 1, 1, 10))
    config = PracticeConfig((ROOT,), data_dir=tmp_path)
    with TestClient(server.create_app(config, deps), base_url='https://localhost') as client:
        yield client, fake


def answer(client, text='Grün.', language='de'):
    """Save an answer to the first question and return its address."""
    question = next(p for p in client.get('/api/topics').json()['prompts'] if not p['phrase'])
    saved = client.post('/api/answers', params={'question_id': question['id'], 'language': language},
                        json={'text': text}).json()
    return f"/api/answers/{saved['day']}/{saved['id']}"


NO_QUESTION = 'Garden/beds.md#1.6b ★ WHY ROTATE CROPS? — autumn'  # so the AI opens the discussion


def start(client, fake, language='de'):
    fake.responses.append('Explain the garden?')
    return client.post('/api/discussions', json={'topic_id': NO_QUESTION, 'language': language})


@pytest.fixture
def gateway(tmp_path, monkeypatch):
    """Exercise the real web client wiring, replacing only network and audio boundaries."""
    fake = Fake()
    requests = []
    apps = []

    def complete(**kwargs):
        requests.append(kwargs)
        message = SimpleNamespace(content=fake.responses.pop(0))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    chat = SimpleNamespace(completions=SimpleNamespace(create=complete))
    monkeypatch.setattr('openai.OpenAI', lambda **kwargs: SimpleNamespace(chat=chat))

    def communicate(text, voice, rate):
        async def stream():
            if text == 'Why so slow?':
                try:
                    await asyncio.sleep(1)
                except asyncio.CancelledError:
                    fake.release.set()
                    raise
            yield {'type': 'audio', 'data': b'mp3'}

        return SimpleNamespace(stream=stream)

    voice_class = server.EdgeVoice
    monkeypatch.setattr(server, 'EdgeVoice', lambda name: voice_class(name, communicate=communicate))
    monkeypatch.setattr(server.uvicorn, 'run', lambda app, **kwargs: apps.append(app))
    # report and fallback model are the same here, so a failed report is not retried
    server.serve(PracticeConfig((ROOT,), data_dir=tmp_path, gateway_base_url='https://example.invalid',
                                gateway_api_key='fake', deepgram_api_key='fake',
                                report_model='same-model', fallback_model='same-model'))
    with TestClient(apps[0], base_url='https://localhost') as client:
        yield client, fake, requests


def test_web_partner_allows_room_for_reasoning_and_answer(gateway):
    client, fake, requests = gateway
    opened = start(client, fake).json()
    assert client.get(opened['entries'][0]['audio']).content == b'mp3'
    path = '/api/discussions/' + opened['id']
    client.post(path + '/turn', json={'text': 'Green leaves.'})
    fake.responses.append('Why green?')
    assert client.post(path + '/reply').json()['entries'][-1]['text'] == 'Why green?'
    assert [r['max_tokens'] for r in requests] == [2000, 2000]


def test_slow_tts_is_bounded_and_keeps_partner_entry(gateway, monkeypatch):
    client, fake, _ = gateway
    monkeypatch.setattr(server, 'TTS_TIMEOUT_SECONDS', 0.01)
    fake.responses = ['Why so slow?']
    response = client.post('/api/discussions', json={
        'topic_id': NO_QUESTION, 'language': 'en',
    })
    assert response.status_code == 200
    entries = response.json()['entries']
    assert [entry['role'] for entry in entries] == ['notice', 'partner']
    assert 'TimeoutError' in entries[0]['text'] and entries[1]['audio'] is None
    assert fake.release.is_set(), 'the deadline should cancel the stream before returning'


def test_start_tts_failure_returns_saved_partner_entry_and_notice(web):
    client, fake = web
    fake.responses = ['What grows?']
    fake.fail_synthesize = True
    response = client.post('/api/discussions', json={'topic_id': NO_QUESTION, 'language': 'en'})
    assert response.status_code == 200
    entries = response.json()['entries']
    assert [entry['role'] for entry in entries] == ['notice', 'partner']
    assert 'OSError' in entries[0]['text'] and entries[1]['text'] == 'What grows?'
    assert entries[1]['audio'] is None


def test_start_tts_failure_persists_notice_and_partner_entry(tmp_path):
    fake = Fake()
    fake.fail_synthesize = True
    deps = server.WebDeps(fake, fake.transcribe, fake.synthesize, date.today, datetime.now)
    config = PracticeConfig((ROOT,), data_dir=tmp_path)
    with TestClient(server.create_app(config, deps), base_url='https://localhost') as client:
        fake.responses = ['What grows?']
        response = client.post('/api/discussions', json={'topic_id': NO_QUESTION, 'language': 'en'})
        assert response.status_code == 200
        session_files = list(tmp_path.rglob('session.json'))
        assert len(session_files) == 1
        saved = json.loads(session_files[0].read_text())
        assert [entry['role'] for entry in saved['entries']] == ['notice', 'partner']


def test_reports_have_room_for_german_notes_and_do_not_retry_identical_model(gateway):
    client, fake, requests = gateway
    opened = start(client, fake).json()
    path = '/api/discussions/' + opened['id']
    client.post(path + '/turn', json={'text': 'Die Blätter sind grün.'})
    fake.responses = ['{"improved":', '{"covered":[']
    improved = client.post(answer(client) + '/improve')
    assert improved.status_code == 503 and improved.json()['detail'].startswith('Improvement failed')
    client.post(path + '/stop')
    assert client.get(path).json()['status'] == 'notes_failed'
    assert [r['max_tokens'] for r in requests[1:]] == [6000, 6000]


def test_distinct_report_fallback_saves_daily_and_notes_with_notices(tmp_path):
    fake = Fake()
    deps = server.WebDeps(fake, fake.transcribe, fake.synthesize, date.today, datetime.now)
    config = PracticeConfig((ROOT,), data_dir=tmp_path, report_model='report', fallback_model='backup')
    with TestClient(server.create_app(config, deps), base_url='https://localhost') as client:
        opened = start(client, fake).json()
        path = '/api/discussions/' + opened['id']
        client.post(path + '/turn', json={'text': 'Grün.'})
        fake.responses = [TimeoutError(), '{"improved":"Grün.","changes":[]}', OSError(), NOTES]
        saved = client.post(answer(client) + '/improve').json()
        assert saved['model'] == 'backup' and 'main AI took too long' in saved['notice']
        client.post(path + '/stop')
        session = client.get(path).json()
        assert session['status'] == 'done' and session['model'] == 'backup'
        assert session['entries'][-1]['role'] == 'notice'
        assert 'main AI could not be reached' in session['entries'][-1]['text']


def test_answer_is_saved_without_ai_then_rated_and_improved(web):
    client, fake = web
    topics = client.get('/api/topics?reload=1').json()
    assert topics['files'][0]['questions'] == 2 and 'carrots' not in str(topics)
    question = topics['prompts'][0]
    assert question['rating'] is None
    asked = {'question_id': question['id'], 'language': 'en'}
    saved = client.post('/api/answers', params=asked, **AUDIO).json()
    assert saved['answer'] == 'green' and saved['input'] == 'voice' and saved['day'] == '2026-01-01'
    assert saved['question']['texts'] == question['texts'] and saved['expected'] == question['answers'].get('en')
    assert fake.heard == [(b'webm', 'audio/webm;codecs=opus', 'en')]

    path = f"/api/answers/{saved['day']}/{saved['id']}"
    assert client.post(path + '/rating', json={'rating': 'again'}).json()['rating'] == 'again'
    assert client.get('/api/topics').json()['prompts'][0]['rating'] == 'again'
    fake.responses = [OSError('private')]
    failed = client.post(path + '/improve')
    assert failed.status_code == 503
    assert 'could not be reached' in failed.json()['detail'] and 'private' not in failed.json()['detail']
    fake.responses = ['{"improved":"Lush.","changes":[]}']
    assert client.post(path + '/improve').json()['improved'] == 'Lush.'
    kept = client.get('/api/history/2026-01-01').json()['attempts']
    assert [(a['answer'], a['rating'], a['improved']) for a in kept] == [('green', 'again', 'Lush.')]


def test_wrong_answer_requests_are_refused(web):
    client, _ = web
    assert client.post('/api/answers?question_id=gone&language=en', json={'text': 'x'}).status_code == 404
    path = answer(client)
    assert client.post(path + '/rating', json={'rating': 'perfect'}).status_code == 422
    for unknown in (path + 'x', path.replace('2026-01-01', '2025-01-01')):
        assert client.post(unknown + '/rating', json={'rating': 'good'}).status_code == 404
        assert client.post(unknown + '/improve').status_code == 404


def test_session_errors_are_notices_and_notes_failure_clears_audio(web, tmp_path):
    client, fake = web
    opened = start(client, fake).json()
    path = '/api/discussions/' + opened['id']
    clip = opened['entries'][0]['audio']
    assert client.get(clip).content == b'de'
    assert start(client, fake).status_code == 409
    fake.transcript = TimeoutError('private')
    assert client.post(path + '/turn', **AUDIO).status_code == 422
    fake.transcript = ' '
    assert client.post(path + '/turn', **AUDIO).status_code == 422
    assert client.post(path + '/turn', json={'text': 'Sprouts.'}).status_code == 200
    fake.responses = [ValueError('private'), 'Why tired?', OSError('private')]
    fake.fail_synthesize = True
    replies = client.post(path + '/reply').json()['entries']
    assert [r['role'] for r in replies] == ['notice', 'notice', 'partner']
    assert 'failed (ValueError)' in replies[0]['text'] and 'OSError' in replies[1]['text']
    assert client.post(path + '/stop').json()['status'] == 'writing_notes'
    session = client.get(path).json()
    assert session['status'] == 'notes_failed' and 'could not be reached' in session['error']
    assert 'private' not in str(session) and 'Sprouts.' in str(session['entries'])
    assert 'TimeoutError' in session['entries'][1]['text'] and session['entries'][1]['role'] == 'notice'
    assert client.get(clip).status_code == 404
    assert not list(tmp_path.rglob('*.mp3')) and not list(tmp_path.rglob('*.webm'))
    assert client.post(path + '/stop').status_code == 409
    assert client.post(path + '/turn', **AUDIO).status_code == 409


def test_stop_publishes_state_before_notes_and_cleans_only_its_own_audio(web, tmp_path):
    client, fake = web
    first = start(client, fake).json()
    path = '/api/discussions/' + first['id']
    assert client.post(path + '/turn', **AUDIO).json()['entries'][0]['text'] == 'green'
    assert fake.heard[-1][2] == 'de'
    fake.responses = ['block']
    with ThreadPoolExecutor(1) as pool:
        stopped = pool.submit(client.post, path + '/stop')
        try:
            assert fake.started.wait(3)
            assert client.get(path).json()['status'] == 'writing_notes'
            assert client.post(path + '/reply').status_code == 409
            second = start(client, fake, 'en').json()
        finally:
            fake.release.set()
        assert stopped.result().status_code == 200
    result = client.get(path).json()
    assert result['status'] == 'done' and 'sprouts' in result['notes']
    assert next(tmp_path.rglob('notes.md')).read_text() == result['notes']
    assert client.get(first['entries'][0]['audio']).status_code == 404
    assert client.get(second['entries'][0]['audio']).content == b'en'
    assert len(client.get('/api/history').json()['discussions']) == 2


def test_notes_write_error_preserves_transcript(web, monkeypatch):
    client, fake = web
    first = start(client, fake).json()
    path = '/api/discussions/' + first['id']
    fake.responses = [NOTES]

    def fail(path, text):
        raise PermissionError('private')

    monkeypatch.setattr(server, 'atomic_write_text', fail)
    client.post(path + '/stop')
    session = client.get(path).json()
    assert session['status'] == 'notes_failed' and 'PermissionError' in session['error']
    assert session['entries'][0]['text'] == 'Explain the garden?' and 'private' not in str(session)
    assert client.get(first['entries'][0]['audio']).status_code == 404


def test_restart_preserves_active_discussion_for_stop_and_releases_slot(tmp_path):
    fake = Fake()
    deps = server.WebDeps(fake, fake.transcribe, fake.synthesize, date.today, datetime.now)
    config = PracticeConfig((ROOT,), data_dir=tmp_path)
    with TestClient(server.create_app(config, deps), base_url='https://localhost') as client:
        first = start(client, fake).json()
        path = '/api/discussions/' + first['id']
        client.post(path + '/turn', json={'text': 'Green leaves.'})

    with TestClient(server.create_app(config, deps), base_url='https://localhost') as restarted:
        rows = restarted.get('/api/history').json()['discussions']
        assert [row['id'] for row in rows if row['status'] == 'active'] == [first['id']]
        resumed = restarted.get(path).json()
        assert resumed['entries'][-1]['text'] == 'Green leaves.'
        assert resumed['entries'][0]['audio'] is None
        assert start(restarted, fake).status_code == 409
        fake.responses = [NOTES]
        assert restarted.post(path + '/stop').json()['status'] == 'writing_notes'
        assert restarted.get(path).json()['status'] == 'done'
        second = start(restarted, fake, 'en')
        assert second.status_code == 200 and second.json()['id'] != first['id']


def test_invalid_input_and_cross_site_requests(web):
    client, fake = web
    assert client.get('/api/discussions/invalid').status_code == 404
    assert client.post('/api/discussions', json={'topic_id': 'invalid', 'language': 'de'}).status_code == 404
    question = client.get('/api/topics').json()['prompts'][0]['id']
    asked = {'question_id': question, 'language': 'en'}
    assert client.post('/api/answers', params=asked, json={'text': ' '}).status_code == 422
    assert client.post('/api/answers', params=asked, content=b'bad').status_code == 415
    assert client.get('/api/topics', headers={'Sec-Fetch-Site': 'cross-site'}).status_code == 403
    assert not fake.heard


def test_cli_overrides_env_port_without_starting_server(monkeypatch):
    captured = []
    monkeypatch.setattr('dotenv.load_dotenv', lambda: False)
    monkeypatch.setenv('STC_PRACTICE_ROOTS', str(ROOT))
    monkeypatch.setattr(server, 'serve', captured.append)
    result = CliRunner().invoke(app, ['web', '--port', '8792'])
    assert result.exit_code == 0 and captured[0].port == 8792


def test_practice_page_is_packaged_and_private(web):
    client, _ = web
    response = client.get('/')
    assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
    assert 'role="log"' in response.text and 'role="alert"' in response.text
    assert 'text/html' in response.headers['content-type']
    config = tomllib.loads((ROOT.parents[3] / 'pyproject.toml').read_text())
    assets = config['tool']['setuptools']['package-data']['self_talk_coach.practice']
    assert any(Path('static/index.html').match(pattern) for pattern in assets)


def test_topic_map_sorts_hides_and_keeps_old_discussions(web, tmp_path):
    client, fake = web
    index = client.get('/api/topics').json()
    assert [a['name'] for a in index['areas']] == ['Not sorted yet']
    assert 'not found' in index['problems'][0]

    sid = start(client, fake).json()['id']
    topic = client.get(f'/api/discussions/{sid}').json()['topic_id']
    beds = [t['id'] for t in index['topics'] if t['file'] == 'Garden/beds.md' and t['id'] != topic]
    (tmp_path / 'topic-map.toml').write_text(
        f'hide = {json.dumps([topic])}\n[[area]]\nname = "Beds"\n[[area.group]]\nname = "All"\n'
        f'topics = {json.dumps(beds)}\n', encoding='utf-8')
    index = client.get('/api/topics', params={'reload': True}).json()
    assert [a['name'] for a in index['areas']] == ['Beds', 'Not sorted yet']
    assert index['hidden'] == [topic] and index['problems'] == []
    assert topic not in {t['id'] for t in index['topics']} | {p['topics']['de'] for p in index['prompts']}

    # The discussion started before its topic was hidden: open it, go on, and get notes.
    assert client.get(f'/api/discussions/{sid}').json()['entries'][0]['text'] == 'Explain the garden?'
    assert client.post(f'/api/discussions/{sid}/turn', json={'text': 'green'}).status_code == 200
    fake.responses += ['And then?', NOTES]
    assert client.post(f'/api/discussions/{sid}/reply').json()['entries'][0]['text'] == 'And then?'
    client.post(f'/api/discussions/{sid}/stop')
    assert client.get(f'/api/discussions/{sid}').json()['status'] == 'done'
    assert client.post('/api/discussions', json={'topic_id': topic, 'language': 'de'}).status_code == 404


MAP = """[[area]]
name = "Q"
[[area.group]]
de = "G/de.md"
en = "G/en.md"
[[area.group]]
name = "Say it"
phrases = true
extra = true
topics = ["G/say.md#Office"]
"""
ASK = """[[ask]]
topic = "G/en.md#1.2 Tools"
de = "Welche Werkzeuge nutzen Sie?"
en = "Which tools do you use?"
"""
ANSWERS = """[[answer]]
question = "Which tools do you use?"
de = "Einen Spaten."
en = "A spade."
[[answer]]
question = "Gone?"
en = "Nothing."
"""


@pytest.fixture
def paired(tmp_path):
    """A DE/EN pair with one plain question, one short label, and a section of phrases."""
    root = tmp_path / 'G'
    root.mkdir()
    (root / 'de.md').write_text('# 1. A\n## 1.1 Warum?\nDarum.\n## 1.2 Werkzeuge\n1. Alt?\n', encoding='utf-8')
    (root / 'en.md').write_text('# 1. A\n## 1.1 Why?\nBecause.\n## 1.2 Tools\n1. Old?\n', encoding='utf-8')
    (root / 'say.md').write_text('## Office\n1. Darf ich kurz stören?\n', encoding='utf-8')
    (tmp_path / 'topic-map.toml').write_text(MAP, encoding='utf-8')
    (tmp_path / 'questions.toml').write_text(ASK, encoding='utf-8')
    (tmp_path / 'answers.toml').write_text(ANSWERS, encoding='utf-8')
    fake = Fake()
    deps = server.WebDeps(fake, fake.transcribe, fake.synthesize, lambda: date(2026, 1, 1),
                          lambda: datetime(2026, 1, 1, 10))
    with TestClient(server.create_app(PracticeConfig((root,), data_dir=tmp_path), deps), base_url='https://localhost') as client:
        yield client, fake


def test_each_pair_is_one_question_with_both_answers(paired):
    client, _ = paired
    index = client.get('/api/topics').json()
    assert [(p['texts'], p['answers'], p['drafts']) for p in index['prompts'] if not p['phrase']] == [
        ({'de': 'Warum?', 'en': 'Why?'}, {'de': 'Darum.', 'en': 'Because.'}, []),
        ({'de': 'Welche Werkzeuge nutzen Sie?', 'en': 'Which tools do you use?'},
         {'de': 'Einen Spaten.', 'en': 'A spade.'}, ['de', 'en'])]
    assert index['problems'] == ['Answer for a question not found: Gone?']
    assert [g['extra'] for g in index['areas'][0]['groups']] == [False, True]


def test_the_shown_text_is_coached_and_the_answer_of_that_language_is_saved(paired, monkeypatch):
    client, _ = paired
    sent = []
    monkeypatch.setattr(server.coach, 'improve_answer',
                        lambda *a, question, **k: sent.append(question) or server.coach.Improvement('x', (), 0, 'm', None))
    for language in ('de', 'en'):
        saved = client.post('/api/answers', json={'text': 'So.'}, params={
            'question_id': 'G/en.md#1.2 Tools#ask1', 'language': language}).json()
        assert saved['expected'] == {'de': 'Einen Spaten.', 'en': 'A spade.'}[language] and saved['draft']
        client.post(f"/api/answers/{saved['day']}/{saved['id']}/improve")
    assert sent == ['Welche Werkzeuge nutzen Sie?', 'Which tools do you use?']


def test_discussion_opens_with_the_prepared_question_without_ai(paired):
    client, fake = paired
    body = {'topic_id': 'G/de.md#1.2 Werkzeuge', 'language': 'de'}
    assert client.post('/api/discussions', json={**body, 'question_id': 'gone'}).status_code == 404
    opened = client.post('/api/discussions', json=body).json()
    assert opened['title'] == 'Welche Werkzeuge nutzen Sie?'
    assert [(e['role'], e['text']) for e in opened['entries']] == [('partner', 'Welche Werkzeuge nutzen Sie?')]
    client.post(f"/api/discussions/{opened['id']}/stop")
    fake.responses = ['Was sagst du im Büro?']
    phrases = client.post('/api/discussions', json={'topic_id': 'G/say.md#Office', 'language': 'de'}).json()
    assert phrases['entries'][0]['text'] == 'Was sagst du im Büro?'


def test_failed_translation_opens_with_the_original_and_is_tried_again(web, tmp_path):
    client, fake = web
    question = client.get('/api/topics').json()['prompts'][0]
    (known, text), = question['texts'].items()
    other = 'de' if known == 'en' else 'en'
    body = {'topic_id': question['topics'][other], 'question_id': question['id'], 'language': other}

    def opening():
        session = client.post('/api/discussions', json=body).json()
        fake.responses.append(NOTES)
        client.post(f"/api/discussions/{session['id']}/stop")
        return [e['text'] for e in session['entries']]

    fake.responses = [OSError('private')] * 2
    notice, shown = opening()
    assert shown == text and notice.startswith('Translation failed. ') and 'private' not in notice
    assert not (tmp_path / 'translations.json').exists()
    fake.responses = ['"Translated?"']
    assert opening() == ['Translated?']
    assert opening() == ['Translated?'], 'made once, then saved'
    assert json.loads((tmp_path / 'translations.json').read_text()) == {other: {text: 'Translated?'}}


def test_days_from_before_the_random_questions_still_open(web, tmp_path):
    client, _ = web
    question = {'id': 'x', 'topic_id': 'x', 'text': 'Alt?', 'language': 'de'}
    (tmp_path / 'daily').mkdir(exist_ok=True)
    for day, attempts in (('2025-12-30', []), ('2025-12-31', [{'time': '2025-12-31T10:00:00', 'answer': 'Ja.'}])):
        (tmp_path / f'daily/{day}.json').write_text(
            json.dumps({'date': day, 'question': question, 'attempts': attempts}), encoding='utf-8')
    assert client.get('/api/topics').json()['prompts'][0]['rating'] is None
    assert client.get('/api/history').json()['days'] == [{'date': '2025-12-31', 'attempts': 1}], 'no empty days'
    assert client.get('/api/history/2025-12-31').json()['question'] == question

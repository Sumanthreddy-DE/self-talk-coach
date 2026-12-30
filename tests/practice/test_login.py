import json
from datetime import date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from self_talk_coach.cli import app
from self_talk_coach.practice import login, server
from self_talk_coach.practice.config import PracticeConfig

ROOT = Path(__file__).parent / 'fixtures/Garden'
SITE = 'https://practice.example'
PASSWORD = 'three green garden chairs'


def fail(*_):
    raise AssertionError('no provider call expected')


@pytest.fixture
def site(tmp_path):
    deps = server.WebDeps(None, fail, fail, lambda: date(2026, 1, 1), lambda: datetime(2026, 1, 1, 10))
    application = server.create_app(PracticeConfig((ROOT,), data_dir=tmp_path), deps)
    return lambda host=SITE: TestClient(application, base_url=host, follow_redirects=False)


def sign_in(client, password=PASSWORD):
    return client.post('/sign-in', data={'password': password})


def test_without_a_password_only_private_addresses_are_served(site):
    for host in (SITE, 'https://practice.example.ts.net.evil.example', 'http://127.0.0.1.evil.example'):
        assert [site(host).get(path).status_code for path in ('/', '/api/topics')] == [403, 403]
        assert sign_in(site(host)).status_code == 403
    for host in ('http://localhost:8791', 'http://127.0.0.1:8791', 'https://box.tail1.ts.net:8791'):
        assert site(host).get('/api/topics').json()['login'] is False


@pytest.mark.parametrize('host', [SITE, 'http://127.0.0.1:8791', 'https://box.tail1.ts.net'])
def test_with_a_password_everything_needs_the_sign_in(site, tmp_path, host):
    login.set_password(tmp_path / 'login.json', PASSWORD)
    client = site(host)
    page = client.get('/')
    assert page.status_code == 200 and 'type="password"' in page.text and 'id="stage"' not in page.text
    routes = {(method, route.path) for route in client.app.routes for method in route.methods}
    assert len(routes) > 15
    for method, path in routes - {('GET', '/'), ('HEAD', '/'), ('POST', '/sign-in')}:
        assert client.request(method, path.format(day='2026-01-01', id='x', sid='x', n=0)).status_code == 401, path
    assert client.get('/api/unknown').status_code == 401


def test_sign_in_stays_until_sign_out_or_a_new_password(site, tmp_path):
    login.set_password(tmp_path / 'login.json', PASSWORD)
    client = site()
    wrong = sign_in(client, '<b>wrong</b>')
    assert wrong.status_code == 401 and 'Wrong password' in wrong.text and '<b>wrong' not in wrong.text
    done = sign_in(client)
    assert (done.status_code, done.headers['location']) == (303, '/')
    cookie = done.headers['set-cookie'].lower()
    assert all(part in cookie for part in ('__host-stc=', 'httponly', 'secure', 'samesite=lax', 'path=/', 'max-age=15552000'))
    assert 'id="stage"' in client.get('/').text and client.get('/api/topics').json()['login'] is True

    value = client.cookies['__Host-stc']
    expires, signature = value.split('.')
    for forged in (f'{int(expires) + 1}.{signature}', f'{expires}.{"0" * 64}', expires, '.', 'x.y', f'²{value}'):
        assert not login.Login(tmp_path / 'login.json').allows(forged)
    assert not login.Login(tmp_path / 'login.json', clock=lambda: int(expires) + 1).allows(value)

    client.post('/sign-out')
    assert client.get('/api/topics').status_code == 401
    sign_in(client)
    login.set_password(tmp_path / 'login.json', PASSWORD + '!')
    assert client.get('/api/topics').status_code == 401


def test_wrong_tries_block_one_address_for_a_while(tmp_path):
    path, now = tmp_path / 'login.json', [1000.0]
    login.set_password(path, PASSWORD)
    guard = login.Login(path, clock=lambda: now[0])
    for _ in range(login.MAX_WRONG):
        with pytest.raises(login.WrongPassword):
            guard.sign_in('guess', '1.1.1.1')
    with pytest.raises(login.TooManyTries):
        guard.sign_in(PASSWORD, '1.1.1.1')
    assert guard.sign_in(PASSWORD, '2.2.2.2')
    now[0] += login.WAIT_SECONDS + 1
    assert guard.sign_in(PASSWORD, '1.1.1.1')


def test_blocked_and_oversized_tries_get_a_plain_answer(site, tmp_path):
    login.set_password(tmp_path / 'login.json', PASSWORD)
    client = site()
    assert sign_in(client, 'x' * 9000).status_code == 413
    assert [sign_in(client, 'guess').status_code for _ in range(6)] == [401] * 5 + [429]
    assert 'Wait 15 minutes' in sign_in(client).text


@pytest.mark.parametrize('content', ['', '{}', 'null', '{"salt": "", "hash": "", "key": ""}'])
def test_a_broken_login_file_lets_nobody_in(site, tmp_path, content):
    (tmp_path / 'login.json').write_text(content)
    for host in (SITE, 'http://127.0.0.1:8791'):
        assert site(host).get('/').status_code == 503
        assert sign_in(site(host)).status_code == 503


def test_other_sites_may_link_to_the_page_but_not_use_it(site, tmp_path):
    login.set_password(tmp_path / 'login.json', PASSWORD)
    client = site()
    sign_in(client)
    for origin in ('cross-site', 'same-site'):
        link = {'Sec-Fetch-Site': origin, 'Sec-Fetch-Mode': 'navigate'}
        assert client.get('/', headers=link).status_code == 200
        assert client.get('/api/topics', headers=link).status_code == 403
        assert client.post('/sign-out', headers=link).status_code == 403
        assert client.get('/', headers={'Sec-Fetch-Site': origin, 'Sec-Fetch-Mode': 'no-cors'}).status_code == 403


def test_password_command_saves_a_hash_only(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    twice = f'{PASSWORD}\n{PASSWORD}\n'
    assert CliRunner().invoke(app, ['web-password'], input=twice).exit_code == 1  # not the project folder
    (tmp_path / 'data/practice').mkdir(parents=True)
    path = tmp_path / 'data/practice/login.json'
    assert CliRunner().invoke(app, ['web-password'], input='short\nshort\n').exit_code == 1 and not path.exists()
    done = CliRunner().invoke(app, ['web-password'], input=twice)
    assert done.exit_code == 0 and PASSWORD not in done.output
    assert PASSWORD not in path.read_text() and set(json.loads(path.read_text())) == {'salt', 'hash', 'key'}
    assert path.stat().st_mode & 0o777 == 0o600
    assert login.Login(path).sign_in(PASSWORD, 'here')

"""작업실 비밀번호: 외부망에서만 로그인, 이 PC·내부망은 그대로 (격리된 데이터)."""
import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from webstudio import auth, store
from webstudio.server import app

HEADERS = {'X-Studio-Request': '1'}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    monkeypatch.setattr(store, 'DB', tmp_path/'workspace.json')
    monkeypatch.setattr(store, 'STATE', {'tracks': {}, 'jobs': {}})
    monkeypatch.setattr(auth, '_fails', {})
    where = {'local': True}
    monkeypatch.setattr(auth, 'local_client', lambda request: where['local'])
    with TestClient(app, headers=HEADERS, follow_redirects=False) as c:
        c.where = where
        yield c


def external(c):
    c.where['local'] = False


def test_local_network_needs_no_password(client):
    assert client.get('/studio').status_code == 200
    assert client.get('/api/workspace').status_code == 200
    assert client.get('/api/auth/status').json() == {'enabled': False, 'local': True, 'required': False,
                                                      'authed': True, 'can_setup': True}


def test_external_without_password_only_sees_public_pages(client):
    external(client)
    for path in ('/', '/api/catalog', '/api/health', '/login', '/app.js', '/home.css'):
        assert client.get(path).status_code == 200, path
    studio = client.get('/studio')
    assert studio.status_code == 303 and studio.headers['location'] == '/login?next=/studio'
    assert client.get('/studio.html').status_code == 303
    blocked = client.get('/api/workspace')
    assert blocked.status_code == 401 and '먼저' in blocked.json()['detail']
    assert client.post('/api/auth/setup', json={'password': 'abcdefgh1'}).status_code == 403  # 밖에서 먼저 설정 불가


def test_setup_locally_then_external_login(client):
    assert client.post('/api/auth/setup', json={'password': 'short'}).status_code == 400
    assert client.post('/api/auth/setup', json={'password': 'music-1234'}).status_code == 200
    assert 'music-1234' not in (store.DATA/'auth.json').read_text()           # 해시만 저장
    assert client.post('/api/auth/setup', json={'password': 'other-1234'}).status_code == 409
    external(client)
    client.cookies.clear()
    assert client.get('/api/workspace').status_code == 401
    assert client.post('/api/auth/login', json={'password': 'nope'}).status_code == 401
    ok = client.post('/api/auth/login', json={'password': 'music-1234', 'remember': True})
    assert ok.status_code == 200 and 'httponly' in ok.headers['set-cookie'].lower() and 'samesite=strict' in ok.headers['set-cookie'].lower()
    assert client.get('/api/workspace').status_code == 200 and client.get('/studio').status_code == 200
    client.post('/api/auth/logout')
    client.cookies.clear()
    assert client.get('/api/workspace').status_code == 401


def test_lockout_after_five_wrong_passwords(client):
    client.post('/api/auth/setup', json={'password': 'music-1234'})
    external(client)
    client.cookies.clear()
    for _ in range(5):
        assert client.post('/api/auth/login', json={'password': 'wrong'}).status_code == 401
    locked = client.post('/api/auth/login', json={'password': 'music-1234'})
    assert locked.status_code == 429 and '분 뒤' in locked.json()['detail']


def test_changing_password_logs_out_other_devices(client):
    client.post('/api/auth/setup', json={'password': 'music-1234'})
    external(client)
    client.cookies.clear()
    client.post('/api/auth/login', json={'password': 'music-1234'})
    old = dict(client.cookies)
    client.where['local'] = True
    client.cookies.clear()                                                     # 내부망은 쿠키 없이 변경 가능
    assert client.post('/api/auth/password', json={'current': 'bad', 'password': 'new-pass-99'}).status_code == 401
    assert client.post('/api/auth/password', json={'current': 'music-1234', 'password': 'new-pass-99'}).status_code == 200
    external(client)
    client.cookies.clear()
    client.cookies.update(old)
    assert client.get('/api/workspace').status_code == 401                     # 예전 기기 로그인은 풀림


def test_requests_through_router_count_as_external(tmp_path, monkeypatch):
    """공유기가 포트포워드 요청의 출발지를 192.168.50.1로 바꿔 넘기는 환경."""
    monkeypatch.setattr(store, 'DATA', tmp_path)
    monkeypatch.setattr(store, 'STATE', {'tracks': {}, 'jobs': {}})
    monkeypatch.setattr(auth, '_forwarders', {'192.168.50.1'})
    def request(host, server_host):
        return Request({'type': 'http', 'client': (host, 1), 'headers': [(b'host', server_host.encode())],
                        'method': 'GET', 'path': '/'})
    assert not auth.local_client(request('192.168.50.1', 'studio.example.com:9092'))
    assert not auth.local_client(request('192.168.50.1', '192.168.50.51:9092'))   # Host를 내부 주소로 속여도 외부
    assert not auth.local_client(request('192.168.50.23', '192.168.50.51:9092'))  # 내부망 기기도 로그인해야 한다
    auth.set_password('music-1234')
    with TestClient(app, client=('192.168.50.1', 5000), base_url='http://studio.example.com:9092',
                    follow_redirects=False) as c:
        assert c.get('/').status_code == 200 and c.get('/api/health').status_code == 200
        assert c.get('/studio').headers['location'] == '/login?next=/studio'
        assert c.get('/api/workspace').status_code == 401


def test_public_paths_and_ip_detection(monkeypatch):
    monkeypatch.setattr(auth, '_forwarders', set())
    assert auth.is_public('/') and auth.is_public('/app.js') and auth.is_public('/api/catalog/x/audio')
    assert not auth.is_public('/studio') and not auth.is_public('/studio.html') and not auth.is_public('/api/tracks')
    def request(host):
        return Request({'type': 'http', 'client': (host, 1), 'headers': [], 'method': 'GET', 'path': '/'})
    assert auth.local_client(request('127.0.0.1')) and auth.local_client(request('::1'))
    assert auth.local_client(request('::ffff:127.0.0.1'))
    # 비밀번호 없이 쓰는 곳은 이 PC뿐: 내부망 기기, NAS·터널(192.168.50.10)도 외부로 본다
    for outside in ('192.168.50.10', '::ffff:192.168.50.10', '10.1.2.3', '203.0.113.7', '8.8.8.8', '100.101.102.103', '2001:db8::1', '172.32.0.1', 'garbage'):
        assert not auth.local_client(request(outside)), outside


def test_static_paths_need_known_file_type():
    assert auth.is_public('/app.js') and auth.is_public('/fonts/pretendard-500.woff') and auth.is_public('/home.css')
    # Windows는 끝의 점·대체 스트림 이름도 studio.html로 연다
    for path in ('/studio.html.', '/studio.html ', '/studio.html::$DATA', '/STUDIO.HTML', '/studio', '/app.js.'):
        assert not auth.is_public(path), path


@pytest.fixture
def tunnel(tmp_path, monkeypatch):
    """NAS(192.168.50.10)의 터널이 넘겨주는 요청. 공유기는 192.168.50.1."""
    monkeypatch.setattr(store, 'DATA', tmp_path)
    monkeypatch.setattr(store, 'DB', tmp_path/'workspace.json')
    monkeypatch.setattr(store, 'STATE', {'tracks': {}, 'jobs': {}})
    monkeypatch.setattr(auth, '_fails', {})
    monkeypatch.setattr(auth, '_forwarders', {'192.168.50.1'})
    monkeypatch.setattr(auth, '_proxies', {'192.168.50.10'})
    auth.set_password('music-1234')
    def make(host='192.168.50.10'):
        return TestClient(app, client=(host, 5000), base_url='http://music.example.com', headers=HEADERS,
                          follow_redirects=False)
    return make


def test_tunnel_http_redirects_to_https_and_https_gets_hsts(tunnel):
    with tunnel() as c:
        r = c.get('/studio?x=1', headers={'X-Forwarded-Proto': 'http'})
        assert r.status_code == 308 and r.headers['location'] == 'https://music.example.com/studio?x=1'
        r = c.get('/', headers={'X-Forwarded-Proto': 'https'})
        assert r.status_code == 200 and 'max-age' in r.headers['strict-transport-security']
        login = c.post('/api/auth/login', json={'password': 'music-1234'}, headers={'X-Forwarded-Proto': 'https'})
        assert login.status_code == 200 and 'secure' in login.headers['set-cookie'].lower()
    # 공유기 포트포워드가 보낸 전달 헤더는 믿지 않는다
    with tunnel('192.168.50.1') as c:
        r = c.get('/', headers={'X-Forwarded-Proto': 'http'})
        assert r.status_code == 200 and 'strict-transport-security' not in r.headers
        login = c.post('/api/auth/login', json={'password': 'music-1234'}, headers={'X-Forwarded-Proto': 'https'})
        assert 'secure' not in login.headers['set-cookie'].lower()


def test_tunnel_lockout_is_per_visitor_ip(tunnel):
    with tunnel() as c:
        for _ in range(5):
            assert c.post('/api/auth/login', json={'password': 'wrong'},
                          headers={'CF-Connecting-IP': '203.0.113.7'}).status_code == 401
        assert c.post('/api/auth/login', json={'password': 'music-1234'},
                      headers={'CF-Connecting-IP': '203.0.113.7'}).status_code == 429
        # 다른 방문자(주인)는 잠기지 않는다
        assert c.post('/api/auth/login', json={'password': 'music-1234'},
                      headers={'CF-Connecting-IP': '198.51.100.9'}).status_code == 200
    # 터널이 아닌 곳(공유기 포트포워드, 다른 내부망 기기)에서 헤더를 바꿔도 잠금을 피할 수 없다
    for peer in ('192.168.50.1', '192.168.50.23'):
        with tunnel(peer) as c:
            for i in range(5):
                c.post('/api/auth/login', json={'password': 'wrong'}, headers={'CF-Connecting-IP': f'198.18.0.{i}'})
            assert c.post('/api/auth/login', json={'password': 'music-1234'},
                          headers={'CF-Connecting-IP': '198.18.0.99'}).status_code == 429, peer


def test_trusted_proxies_read_from_data_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    monkeypatch.delenv('SUNO_TRUSTED_PROXIES', raising=False)
    monkeypatch.setattr(auth, '_proxies', None)
    assert auth.trusted_proxies() == set()
    (tmp_path/'trusted_proxies.txt').write_text('# NAS 터널\n192.168.50.10, 10.0.0.2\n', encoding='utf-8')
    monkeypatch.setattr(auth, '_proxies', None)
    assert auth.trusted_proxies() == {'192.168.50.10', '10.0.0.2'}


def test_security_headers(client):
    h = client.get('/').headers
    assert "object-src 'none'" in h['content-security-policy'] and "frame-ancestors 'none'" in h['content-security-policy']
    assert 'microphone=()' in h['permissions-policy']
    assert h['cross-origin-opener-policy'] == 'same-origin' and h['cross-origin-resource-policy'] == 'same-origin'


def test_failure_records_do_not_grow_forever(monkeypatch):
    import time
    now = time.time()
    stale = now-auth.LOCK_SECONDS-1
    monkeypatch.setattr(auth, '_fails', {f'10.9.{i//250}.{i%250}': [1, 0, stale] for i in range(1001)})
    auth._fails['locked'] = [0, now+60, now]
    auth._fails['recent'] = [4, 0, now]          # 아직 잠기기 전인 최근 실패 횟수는 지우지 않는다
    auth._check_lock('new')
    assert set(auth._fails) == {'locked', 'recent', 'new'}
    assert auth._fails['recent'][0] == 4

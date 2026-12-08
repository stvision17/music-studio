"""작업실 비밀번호 로그인 — 서버가 도는 이 PC가 아니면 묻는다.

- 이 PC(요청 출발지 IP가 루프백)에서만 비밀번호 없이 작업실을 쓴다.
- 내부망 기기, 터널·리버스 프록시를 거친 접속을 포함한 나머지는 모두 작업실과 작업실 API에
  로그인이 필요하다. 홈페이지 감상은 열려 있다.
  공유기가 포트포워드 요청의 출발지를 공유기 주소로 바꿔 넘기는 환경에 대비해,
  공유기(기본 게이트웨이)에서 온 요청은 Host와 관계없이 외부로 본다. → forwarders()
  주의: 같은 PC에 리버스 프록시를 두면 모든 요청이 루프백으로 보이므로 이 판단을 다시 설계해야 한다.
- 비밀번호는 scrypt 해시로 data/auth.json에 저장한다(원문은 저장하지 않음).
- 로그인하면 서명된 쿠키(HttpOnly, SameSite=Strict)를 준다. 비밀번호를 바꾸면 서명 키도 바뀌어 모든 로그인이 풀린다.
- 비밀번호가 아직 없으면 이 PC에서만 처음 설정할 수 있다(다른 기기에서 먼저 정하는 것을 막음).
- 같은 IP에서 5번 틀리면 5분간 잠근다.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import threading
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import store

router = APIRouter()
COOKIE = 'suno_session'
MIN_LENGTH = 8
MAX_FAILS, LOCK_SECONDS = 5, 300
REMEMBER_DAYS = 30
# 비밀번호 없이 쓰는 곳은 이 PC(루프백)뿐이다. 내부망 기기와 NAS·터널을 거친 접속은 모두 로그인해야 한다.
LOCAL_NETWORKS = [ipaddress.ip_network(n) for n in ('127.0.0.0/8', '::1/128')]
_fails: dict[str, list] = {}
_lock = threading.Lock()


def _file() -> Path:
    return store.DATA/'auth.json'


def _load():
    try:
        return json.loads(_file().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def enabled() -> bool:
    return _load() is not None


def _hash(password: str, salt: bytes) -> str:
    return hashlib.scrypt(password.encode('utf-8'), salt=salt, n=2**14, r=8, p=1, dklen=32).hex()


def set_password(password: str):
    if len(password) < MIN_LENGTH:
        raise ValueError(f'비밀번호는 {MIN_LENGTH}자 이상으로 정해 주세요.')
    salt = secrets.token_bytes(16)
    data = {'salt': salt.hex(), 'hash': _hash(password, salt), 'secret': secrets.token_hex(32),
            'updated': store.now()}
    temp = _file().with_suffix('.next')
    temp.write_text(json.dumps(data), encoding='utf-8')
    os.replace(temp, _file())


def check_password(password: str) -> bool:
    data = _load()
    if not data:
        return False
    return hmac.compare_digest(_hash(password, bytes.fromhex(data['salt'])), data['hash'])


def make_token(days: float) -> str:
    data = _load()
    expires = str(int(time.time()+days*86400))
    signature = hmac.new(bytes.fromhex(data['secret']), expires.encode(), hashlib.sha256).hexdigest()
    return f'{expires}.{signature}'


def valid(request: Request) -> bool:
    data = _load()
    token = request.cookies.get(COOKIE, '')
    if not data or '.' not in token:
        return False
    expires, signature = token.split('.', 1)
    expected = hmac.new(bytes.fromhex(data['secret']), expires.encode(), hashlib.sha256).hexdigest()
    return expires.isdigit() and int(expires) > time.time() and hmac.compare_digest(signature, expected)


_forwarders = None


def forwarders() -> set:
    """포트포워드를 넘겨주는 공유기 주소. 이 공유기는 외부 요청의 출발지를 자기 주소(기본 게이트웨이)로 바꿔 넘긴다.
    환경 변수 SUNO_FORWARDER_IPS(쉼표 구분)가 있으면 그것을, 없으면 Windows 기본 게이트웨이를 쓴다."""
    global _forwarders
    if _forwarders is None:
        configured = os.environ.get('SUNO_FORWARDER_IPS')
        if configured is not None:
            found = {x.strip() for x in configured.split(',') if x.strip()}
        else:
            found = set()
            try:
                import subprocess
                out = subprocess.run(['powershell.exe', '-NoProfile', '-Command',
                                      "(Get-NetRoute -DestinationPrefix '0.0.0.0/0','::/0' -ErrorAction SilentlyContinue).NextHop"],
                                     capture_output=True, text=True, timeout=15,
                                     creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stdout
                found = {line.strip() for line in out.splitlines()
                         if line.strip() and line.strip() not in ('0.0.0.0', '::')}
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
        _forwarders = found
    return _forwarders


def local_client(request: Request) -> bool:
    """요청을 보낸 쪽이 이 PC인지. 내부망 기기, 공유기 포트포워드, NAS·터널을 거친 요청은 모두 외부로 본다."""
    host = request.client.host if request.client else ''
    if host == 'testclient':
        return True
    if host in forwarders():
        return False
    try:
        address = ipaddress.ip_address(host)
        if getattr(address, 'ipv4_mapped', None):
            address = address.ipv4_mapped
        if str(address) in forwarders():
            return False
        # is_private는 문서용 대역(203.0.113.0/24 등)까지 포함하므로 내부망 대역을 직접 나열한다.
        return any(address in network for network in LOCAL_NETWORKS if network.version == address.version)
    except ValueError:
        return False


_proxies = None


def trusted_proxies() -> set:
    """전달 헤더를 믿을 터널 주소(NAS의 cloudflared 등). 환경 변수 SUNO_TRUSTED_PROXIES(쉼표 구분) 또는
    데이터 폴더의 trusted_proxies.txt(쉼표·줄 구분)에 적는다. 주소가 공개 저장소에 들어가지 않게 데이터 폴더에 둔다.
    서버를 켤 때 한 번 읽는다."""
    global _proxies
    if _proxies is None:
        text = os.environ.get('SUNO_TRUSTED_PROXIES')
        if text is None:
            try:
                text = (store.DATA/'trusted_proxies.txt').read_text(encoding='utf-8')
            except OSError:
                text = ''
        _proxies = {x.strip() for x in text.replace('\n', ',').split(',') if x.strip() and not x.strip().startswith('#')}
    return _proxies


def _proxy(request: Request) -> bool:
    """지정한 터널이 넘겨준 요청인지. 이때만 전달 헤더(방문자 IP·https 여부)를 믿는다.
    다른 내부망 기기나 공유기 포트포워드가 보낸 전달 헤더는 꾸밀 수 있으므로 무시한다."""
    host = request.client.host if request.client else ''
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    address = getattr(address, 'ipv4_mapped', None) or address
    return str(address) in trusted_proxies()


def forwarded_proto(request: Request) -> str | None:
    """터널이 알려 준 방문자 쪽 프로토콜('http'·'https'). 믿을 수 없거나 없으면 None."""
    if not _proxy(request):
        return None
    proto = request.headers.get('x-forwarded-proto', '').split(',')[0].strip().lower()
    if not proto and '"scheme":"https"' in request.headers.get('cf-visitor', '').replace(' ', ''):
        proto = 'https'
    return proto if proto in ('http', 'https') else None


def is_https(request: Request) -> bool:
    return (forwarded_proto(request) or request.url.scheme) == 'https'


STATIC_TYPES = ('.js', '.css', '.jpg', '.jpeg', '.png', '.webp', '.svg', '.ico', '.json', '.woff', '.woff2')


def is_public(path: str) -> bool:
    """로그인 없이 열리는 곳: 홈페이지·감상 API·서버 상태·로그인 화면과 정적 파일(코드·스타일·그림·글꼴)."""
    if path in ('/', '/index.html', '/login', '/login.html', '/api/health') or path.startswith('/api/auth/'):
        return True
    if path.startswith('/api/catalog'):
        return True
    if path.startswith('/api/'):
        return False
    # 허용한 확장자로 끝나는 파일만 연다. Windows는 'studio.html.'·'studio.html::$DATA'도 studio.html로 열기 때문.
    return path.endswith(STATIC_TYPES)


def _client_key(request: Request) -> str:
    """잠금 기준 IP. 터널을 거치면 모두 NAS 주소로 보이므로 터널이 알려 준 방문자 IP를 쓴다."""
    if _proxy(request):
        # Cloudflare는 방문자가 보낸 같은 이름의 헤더를 실제 IP로 덮어쓴다. IP 모양이 아니면 쓰지 않는다.
        real = request.headers.get('cf-connecting-ip', '').strip()
        try:
            return str(ipaddress.ip_address(real))
        except ValueError:
            pass
    return request.client.host if request.client else '?'


def _check_lock(key):
    """비밀번호를 확인하기 전에 시도 횟수를 먼저 센다. 느린 확인(scrypt) 사이에 요청을 한꺼번에 보내도
    허용 횟수(MAX_FAILS)를 넘길 수 없다. 맞으면 _record에서 기록을 지운다."""
    with _lock:
        now = time.time()
        if len(_fails) > 1000:
            # 기록이 끝없이 쌓이지 않게: 잠금도 끝났고 마지막 시도 뒤 LOCK_SECONDS가 지난 기록만 버린다
            for old in [k for k, (_, until, last) in _fails.items() if until <= now and last <= now-LOCK_SECONDS]:
                del _fails[old]
        count, until, _ = _fails.get(key, [0, 0, 0])
        if until > now:
            raise HTTPException(429, f'비밀번호를 여러 번 틀렸습니다. {int(until-now)//60+1}분 뒤 다시 시도해 주세요.')
        count += 1
        _fails[key] = [0, now+LOCK_SECONDS, now] if count >= MAX_FAILS else [count, 0, now]


def _record(key, ok):
    with _lock:
        if ok:
            _fails.pop(key, None)


def _with_cookie(request: Request, remember: bool):
    days = REMEMBER_DAYS if remember else 1
    response = JSONResponse({'ok': True})
    response.set_cookie(COOKIE, make_token(days), max_age=int(days*86400) if remember else None, httponly=True,
                        samesite='strict', secure=is_https(request), path='/')
    return response


class PasswordRequest(BaseModel):
    password: str = Field(min_length=1, max_length=200)
    remember: bool = True


class ChangeRequest(BaseModel):
    current: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=200)


@router.get('/api/auth/status')
def status(request: Request):
    on, local = enabled(), local_client(request)
    return {'enabled': on, 'local': local, 'required': not local, 'authed': local or (on and valid(request)),
            'can_setup': not on and local}


@router.post('/api/auth/setup')
def setup(request: Request, body: PasswordRequest):
    with _lock:
        if enabled():
            raise HTTPException(409, '이미 비밀번호가 설정되어 있습니다. 로그인해 주세요.')
        if not local_client(request):
            raise HTTPException(403, '처음 비밀번호는 이 PC에서만 설정할 수 있습니다.')
        set_password(body.password)
    return _with_cookie(request, body.remember)


@router.post('/api/auth/login')
def login(request: Request, body: PasswordRequest):
    if not enabled():
        raise HTTPException(409, '아직 비밀번호가 없습니다. 이 PC에서 먼저 설정해 주세요.')
    key = _client_key(request)
    _check_lock(key)
    ok = check_password(body.password)
    _record(key, ok)
    if not ok:
        raise HTTPException(401, '비밀번호가 맞지 않습니다.')
    return _with_cookie(request, body.remember)


@router.post('/api/auth/logout')
def logout():
    response = JSONResponse({'ok': True})
    response.delete_cookie(COOKIE, path='/')
    return response


@router.post('/api/auth/password')
def change(request: Request, body: ChangeRequest):
    if not enabled() or not (local_client(request) or valid(request)):
        raise HTTPException(401, '로그인이 필요합니다.')
    key = _client_key(request)
    _check_lock(key)
    ok = check_password(body.current)
    _record(key, ok)
    if not ok:
        raise HTTPException(401, '현재 비밀번호가 맞지 않습니다.')
    set_password(body.password)               # 서명 키도 바뀌어 다른 기기의 로그인은 모두 풀린다
    return _with_cookie(request, True)

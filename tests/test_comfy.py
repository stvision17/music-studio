"""함께 쓰는 ComfyUI 서버: 우리 작업만 기다리고 거두며, 연결이 잠깐 끊겨도 이어 받는다."""
import threading
import urllib.error
from pathlib import Path

import pytest

from studio import media
from webstudio import comfy

DONE = {'p': {'status': {'status_str': 'success', 'completed': True},
              'outputs': {'in': {'videos': [{'filename': 'in.mp4', 'type': 'input'}]},
                          'out': {'images': [{'filename': 'a_00001_.mp4', 'subfolder': 'suno-aimv', 'type': 'output'}]}}}}


@pytest.fixture
def server(monkeypatch):
    """steps: /history를 물을 때마다 하나씩 — 'pending' · 'running' · 'lost' · 'gone' · 'done'. 마지막 것이 이어진다."""
    calls, at, clock = [], {'n': -1}, {'now': 0.0}
    steps = ['done']
    def request(path, data=None, timeout=10, **_):
        calls.append((path, data))
        if path == '/prompt':
            return {'prompt_id': 'p'}
        if path.startswith('/view'):
            return b'video'
        if path.startswith('/history'):
            at['n'] += 1
        step = steps[min(at['n'], len(steps)-1)]
        if step == 'lost' and path.startswith('/history'):
            raise urllib.error.URLError('refused')
        if path.startswith('/history'):
            return DONE if step == 'done' else {}
        if path == '/queue' and data is None:
            return {'queue_running': [[0, 'p' if step == 'running' else 'other']], 'queue_pending': [[1, 'p']] if step == 'pending' else []}
        return {}
    monkeypatch.setattr(comfy, '_request', request)
    monkeypatch.setattr(comfy.time, 'monotonic', lambda: clock['now'])
    monkeypatch.setattr(comfy.time, 'sleep', lambda s: clock.__setitem__('now', clock['now']+s))
    monkeypatch.setattr(comfy, 'remote', lambda command, timeout=0: calls.append(('ssh', command)))
    monkeypatch.setattr(comfy, '_reopen', lambda: calls.append(('reopen', None)))
    monkeypatch.setattr(comfy, 'running', lambda: True)
    monkeypatch.setitem(comfy._swept, 'done', True)
    return calls, steps


def test_waiting_behind_others_is_not_counted_and_the_copy_is_removed(server):
    calls, steps = server
    steps[:] = ['pending']*50+['running', 'running', 'lost', 'lost', 'running', 'done']
    path = Path(comfy.run_graph({}, timeout=20))        # 앞 작업을 100초 기다려도 제한 시간 20초에 걸리지 않는다
    assert path.read_bytes() == b'video' and ('reopen', None) in calls
    path.unlink()
    assert ('ssh', 'rm -f ~/ComfyUI/output/suno-aimv/a_00001_.mp4') in calls
    assert not [c for c in calls if c[0] in ('/free', '/interrupt')]


def test_cancel_and_timeout_withdraw_only_our_prompt(server):
    calls, steps = server
    cancel = threading.Event(); cancel.set()
    with pytest.raises(media.Cancelled):
        comfy.run_graph({}, cancel)
    assert comfy.AHEAD['count'] == 0
    ours = [('/queue', {'delete': ['p']}), ('/interrupt', {'prompt_id': 'p'})]
    assert calls[-2:] == ours
    steps[:] = ['running']
    with pytest.raises(comfy.ComfyError, match='오래'):
        comfy.run_graph({}, timeout=20)
    assert calls[-2:] == ours


def test_lost_server_and_vanished_prompt_are_reported(server):
    calls, steps = server
    steps[:] = ['lost']
    with pytest.raises(comfy.ComfyError, match='연결이 끊겼'):
        comfy.run_graph({}, timeout=9999)
    steps[:] = ['gone']
    with pytest.raises(comfy.ComfyError, match='사라졌'):
        comfy.run_graph({}, timeout=9999)


def test_only_our_own_files_can_be_removed(server):
    calls, _ = server
    for name in ('../models/x.png', 'suno-aimv/../x.png', 'suno-aimv-a.png; rm -rf x', 'other.png', 'suno-aimv-a b.png', '한글.png'):
        comfy.drop('input', name)
    assert not calls
    comfy.drop('input', 'suno-aimv-warmup-0f.png', '../x.png')
    assert calls == [('ssh', 'rm -f ~/ComfyUI/input/suno-aimv-warmup-0f.png')]


def test_connect_disconnect_and_resume(monkeypatch, tmp_path):
    """연결은 터널을 열고 기억해 두며, 끊기는 우리 터널만 닫는다. 작업 중에 끊긴 터널만 다시 연다."""
    class Tunnel:
        made = []
        def __init__(self, command, **_): self.command, self.code = command, None; Tunnel.made.append(self)
        def poll(self): return self.code
        def kill(self): self.code = 1
        def wait(self, timeout=None): return self.code
    commands = []
    monkeypatch.setattr(comfy, 'HOST', '')
    with pytest.raises(comfy.ComfyError, match='comfy_host.txt'):
        comfy.remote('true')
    monkeypatch.setattr(comfy, 'HOST', 'user@server')
    monkeypatch.setattr(comfy, 'WANTED', tmp_path/'wanted')
    monkeypatch.setattr(comfy, 'TUNNEL_LOG', tmp_path/'log')
    monkeypatch.setattr(comfy.subprocess, 'Popen', Tunnel)
    monkeypatch.setattr(comfy, 'remote', lambda command, timeout=0: commands.append(command))
    monkeypatch.setitem(comfy._tunnel, 'process', None)
    comfy.start()
    first = Tunnel.made[0]
    assert commands == [comfy.BOOT] and first.command[-1] == comfy.HOST and comfy.WANTED.exists() and comfy.state()['state'] == 'starting'
    comfy._reopen()
    assert len(Tunnel.made) == 1            # 살아 있으면 그대로
    first.code = 255
    assert '다시 연결해 보는 중' in (monkeypatch.setitem(comfy._phase, 'name', None), comfy.state())[1]['error']
    comfy._reopen()
    assert len(Tunnel.made) == 2
    comfy.stop()
    assert Tunnel.made[1].code == 1 and not comfy.WANTED.exists() and len(commands) == 1     # 서버에는 아무 명령도 보내지 않는다
    comfy._reopen()
    comfy.close()
    assert len(Tunnel.made) == 2            # 사용자가 끊은 것은 되살리지 않는다
    def refuse(command, timeout=0): raise comfy.ComfyError('접속하지 못했습니다')
    monkeypatch.setattr(comfy, 'remote', refuse)
    with pytest.raises(comfy.ComfyError):
        comfy.start()
    assert comfy.state()['state'] == 'stopped' and '접속하지 못' in comfy.state()['error'] and not comfy.WANTED.exists()


def test_pictures_do_not_hold_the_line_for_hours(server, tmp_path):
    """그림은 마스터링·가사와 한 줄에서 돌므로 서버가 바쁘면 제한 시간 뒤에 알리고, 올린 그림은 지운다."""
    calls, steps = server
    steps[:] = ['pending']
    (tmp_path/'a.png').write_bytes(b'x')
    comfy_request = comfy._request
    comfy._request = lambda path, *a, **k: {'name': k['body'].split(b'filename="')[1].split(b'"')[0].decode()} if path == '/upload/image' else comfy_request(path, *a, **k)
    monkey = comfy.model_installed
    comfy.model_installed = lambda: True
    try:
        with pytest.raises(comfy.ComfyError, match='바쁩니다'):
            comfy.generate('x', 64, 64, 1, timeout=30, reference=tmp_path/'a.png')
    finally:
        comfy._request, comfy.model_installed = comfy_request, monkey
    assert calls[-1][0] == 'ssh' and 'input/suno-ref-' in calls[-1][1] and ('/interrupt', {'prompt_id': 'p'}) in calls


def test_short_drop_between_items_waits_and_leftovers_are_swept_once(server, monkeypatch):
    calls, _ = server
    up = iter([False, False, True])
    monkeypatch.setattr(comfy, 'running', lambda: next(up, True))
    monkeypatch.setattr(comfy, 'WANTED', Path(__file__))
    monkeypatch.setitem(comfy._swept, 'done', False)
    asked = comfy._request
    monkeypatch.setattr(comfy, '_request', lambda path, data=None, **k: {'queue_running': [[0, 'old', {}, {'client_id': comfy.CLIENT}]], 'queue_pending': [[1, 'theirs', {}, {'client_id': 'x'}]]}
                        if path == '/queue' and data is None else asked(path, data, **k))
    comfy._send('/prompt', {}); comfy._send('/prompt', {})
    assert calls.count(('reopen', None)) == 2 and [c for c in calls if c[0] == '/interrupt'] == [('/interrupt', {'prompt_id': 'old'})]
    monkeypatch.setattr(comfy, 'running', lambda: False)
    with pytest.raises(comfy.ComfyError, match='연결되어 있지 않'):      # 계속 끊겨 있으면 기다리다 알린다
        comfy.require_running()

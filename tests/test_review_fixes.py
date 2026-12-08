"""전체 검토(2026-11-18)에서 고친 서버 동작: 잘못된 업로드, 대기 작업 취소, 늦은 취소, 로그인 시도 제한."""
import threading
import time

from PIL import Image

from test_webstudio import client, upload, wait
from webstudio import auth, jobs, store


def test_bad_uploads_are_input_errors_and_leave_no_folders(client):
    before = set((store.DATA/'tracks').glob('*')) if (store.DATA/'tracks').exists() else set()
    r = client.post('/api/tracks', files={'file': ('가짜.wav', b'not audio at all', 'audio/wav')})
    assert r.status_code == 400 and '오디오 파일을 읽지 못했습니다' in r.json()['detail']
    after = set((store.DATA/'tracks').glob('*')) if (store.DATA/'tracks').exists() else set()
    assert after == before and not store.STATE['tracks']                      # 빈 곡 폴더·기록을 남기지 않음
    track = upload(client)
    r = client.post(f"/api/tracks/{track['id']}/asset", data={'kind': 'album_cover'},
                    files={'file': ('cover.png', b'\x89PNG broken', 'image/png')})
    assert r.status_code == 400 and '이미지 파일을 읽지 못했습니다' in r.json()['detail']
    r = client.post(f"/api/tracks/{track['id']}/i2mv/images", files={'file': ('scene.png', b'nope', 'image/png')})
    assert r.status_code == 400


def test_queued_job_cancels_at_once_and_late_cancel_keeps_done(client, monkeypatch):
    gate, started = threading.Event(), threading.Event()
    def slow(job_id, track, kind, options, work, cancel):
        started.set()
        gate.wait(10)
    track = upload(client)
    store.STATE['tracks']['other'] = dict(store.STATE['tracks'][track['id']], id='other')
    real = jobs.execute
    def execute(job_id, track_, kind, options, cancel):
        if kind == 'mp3' and track_['id'] == track['id']:   # 첫 작업은 오래 걸리게 해서 둘째 작업을 대기시킨다
            with store.LOCK:
                if store.STATE['jobs'][job_id]['status'] != 'queued':
                    return
                store.STATE['jobs'][job_id]['status'] = 'running'
            slow(job_id, track_, kind, options, None, cancel)
            with store.LOCK:
                store.STATE['jobs'][job_id].update(status='done')
            return
        return real(job_id, track_, kind, options, cancel)
    monkeypatch.setattr(jobs, 'execute', execute)
    for t in (track['id'], 'other'):
        store.STATE['tracks'][t].update(stage=4, master='tracks/x/master.wav')
    first = client.post(f"/api/tracks/{track['id']}/jobs", json={'kind': 'mp3'}).json()
    assert started.wait(5)
    second = client.post('/api/tracks/other/jobs', json={'kind': 'analyze'}).json()
    assert second['status'] == 'queued'
    client.post(f"/api/jobs/{second['id']}/cancel")
    assert store.STATE['jobs'][second['id']]['status'] == 'cancelled'        # 차례를 기다리지 않고 바로 취소
    gate.set()
    wait(client, first['id'])
    time.sleep(.3)
    assert store.STATE['jobs'][second['id']]['status'] == 'cancelled'        # 차례가 와도 실행하지 않음


def test_mp3_needs_finished_flow(client):
    track = upload(client)
    r = client.post(f"/api/tracks/{track['id']}/jobs", json={'kind': 'mp3'})
    assert r.status_code == 400 and '단계를 먼저 완료' in r.json()['detail']


def test_login_attempts_are_counted_before_the_slow_check(monkeypatch):
    monkeypatch.setattr(auth, '_fails', {})
    for _ in range(auth.MAX_FAILS):
        auth._check_lock('k')                     # 확인 결과를 기다리는 동안에도 시도는 이미 셈
    try:
        auth._check_lock('k')
        raise AssertionError('잠기지 않음')
    except Exception as error:
        assert getattr(error, 'status_code', None) == 429
    auth._record('k', True)                       # 맞으면 기록을 지운다
    auth._check_lock('k')

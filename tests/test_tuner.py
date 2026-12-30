"""작업실 안의 사운드 튜너: 곡 열기·미리듣기·완성본 만들기."""
import io
import json
import struct
import threading
import time

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

from studio import media
from webstudio import auth, store, tuner
from webstudio.server import app

HEAD = {'x-studio-request': '1'}
RATE = 48000


def song(freq, seconds=6):
    t = np.arange(seconds * RATE) / RATE
    x = .2 * np.sin(2 * np.pi * freq * t) * (1 + .5 * np.sin(2 * np.pi * t)) + .01 * np.random.default_rng(int(freq)).standard_normal(len(t))
    x *= np.minimum(1, np.minimum(t, t[::-1]) * 50)
    out = io.BytesIO()
    sf.write(out, np.column_stack([x, x * .9]), RATE, format='WAV', subtype='PCM_24')
    return out.getvalue()


@pytest.fixture(scope='module')
def client():
    with TestClient(app, headers=HEAD) as c:
        yield c
    tuner.WORKER.stop()
    tuner.ANALYST.stop()


def finish(client, job):
    for _ in range(600):
        found = client.get('/api/workspace').json()['jobs'][job['id']]
        if found['status'] not in ('queued', 'running'):
            return found
        time.sleep(.1)


def add(client, freq, mastered=False):
    t = client.post('/api/tracks', files={'file': (f'{freq}.wav', song(freq), 'audio/wav')}, data={'mastered': '1'} if mastered else {}).json()
    finish(client, next(j for j in client.get('/api/workspace').json()['jobs'].values() if j['track_id'] == t['id']))
    return t['id']


@pytest.fixture(scope='module')
def tracks(client):
    return add(client, 300), add(client, 2000)


def heard(answer):
    size = struct.unpack('<I', answer.content[:4])[0]
    info = json.loads(answer.content[4:4 + size])
    return info, np.frombuffer(answer.content[4 + size:], '<i2').reshape(info['sounds'], info['frames'], 2) / 32767


def loudest(x):
    return np.argmax(np.abs(np.fft.rfft(x[:, 0]))) * RATE / len(x)


def test_two_songs_opened_together_do_not_mix(client, tracks):
    body = {'genre': 'pop', 'off': ['soft'], 'start': 1, 'length': 4}
    for _ in range(2):
        for track, freq in zip(tracks, (300, 2000)):
            info, sound = heard(client.post(f'/api/tuner/tracks/{track}/preview', json=body))
            assert info['start'] == 1 and info['sounds'] == 2 and abs(loudest(sound[0]) - freq) < 2 and abs(loudest(sound[1]) - freq) < 2
    info, sound = heard(client.post(f'/api/tuner/tracks/{tracks[0]}/preview', json={**body, 'off': [], 'values': {'p.soften': 100}}))
    assert info['sounds'] == len(sound) == 3 or info['sounds'] == 2
    assert len(info['curve']) == 120 and {x['name'] for x in info['limits']} >= {'1차', '저음', '치찰음'} and all(isinstance(x['over'], int) for x in info['limits'])


def test_open_reports_measure_and_match_uses_the_given_reference(client, tracks):
    a = client.get(f'/api/tuner/tracks/{tracks[0]}').json()
    assert a['genre'] == 'pop' and a['saved'] is None and len(a['tone']) == 120 and a['checks'] and a['playback'] and a['duration'] == pytest.approx(6)
    assert client.get(f'/api/tuner/tracks/{tracks[0]}/master').status_code == 400
    other = client.get('/api/tuner/reference', params={'kind': 'track', 'id': tracks[1]}).json()
    assert other['name'] == '2000' and len(other['spectrum']) == 120
    got = client.post(f'/api/tuner/tracks/{tracks[0]}/match', json={'genre': 'pop', 'spectrum': other['spectrum'], 'amount': 1}).json()
    assert got['values'] and all(np.isfinite(v) for v in got['values'].values())
    up = client.post('/api/tuner/reference', files={'file': ('참고.wav', song(500), 'audio/wav')}).json()
    assert up['name'] == '참고' and up['measure']['lufs']
    for text in ('#EXTM3U\n#EXTINF:14,\nC:/secret.wav\n#EXT-X-ENDLIST\n', "ffconcat version 1.0\nfile 'C:/secret.wav'\n", 'x'):
        bad = client.post('/api/tuner/reference', files={'file': ('a.mp3', text.encode(), 'audio/mpeg')})
        assert bad.status_code == 400 and '읽을 수 없는' in bad.json()['detail']


def test_render_becomes_the_master_and_stays_current(client, tracks):
    track, chosen = tracks[0], {'genre': 'rock', 'values': {'m.target_lufs': -16, 'p.mud_cut_db': -4}, 'off': ['soft']}
    store.update(track, mp3='tracks/old.mp3')
    done = finish(client, client.post(f'/api/tracks/{track}/jobs', json={'kind': 'tuner', 'tuner': chosen}).json())
    assert done['status'] == 'done', done
    now = client.get('/api/workspace').json()['tracks'][track]
    data, rate = sf.read(store.path(now['master']))
    assert rate == RATE and len(data) == 6 * RATE and sf.info(store.path(now['master'])).subtype == 'PCM_24'
    assert now['master_engine'] == 'tuner' and now['mp3'] is None and now['master_report']['after']['lufs'] == pytest.approx(-16, abs=1)
    assert now['settings_signature'] == now['master_signature'] and now['outputs'][-1]['file'] == now['master']
    # 튜닝 슬라이더를 만져도 튜너 완성본은 '튜닝 바뀜'이 아니고, 다시 열면 만들 때 값이 나온다
    client.patch(f'/api/tracks/{track}', json={'settings': {**now['settings'], 'bass': 3}})
    again = client.get('/api/workspace').json()['tracks'][track]
    assert again['settings_signature'] == again['master_signature']
    assert client.get(f'/api/tuner/tracks/{track}').json()['saved'] == chosen and client.get(f'/api/tuner/tracks/{track}').json()['genre'] == 'rock'
    assert client.get(f'/api/tuner/tracks/{track}/master').json()['measure']['lufs'] == pytest.approx(-16, abs=1)
    # 이 화면의 설정으로 다시 마스터링하면 일반 완성본으로 돌아간다
    job = client.post(f'/api/tracks/{track}/jobs', json={'kind': 'master'}).json()
    assert finish(client, job)['status'] == 'done' and store.track(track)['master_engine'] is None


def test_outside_master_can_be_tuned_and_keeps_its_original(client):
    track = add(client, 700, mastered=True)
    source = store.track(track)['source']
    done = finish(client, client.post(f'/api/tracks/{track}/jobs', json={'kind': 'tuner', 'tuner': {'genre': 'pop'}}).json())
    now = store.track(track)
    assert done['status'] == 'done' and now['source'] == source != now['master'] and now['master_engine'] == 'tuner' and store.path(source).is_file()


def test_m4a_master_is_measured_and_each_ceiling_gets_its_own_check(client, tracks, tmp_path):
    track = add(client, 900)
    wav, m4a = tmp_path/'a.wav', store.folder(track)/'done.m4a'
    wav.write_bytes(song(900))
    media.ffmpeg(['-i', str(wav), '-c:a', 'aac', str(m4a)])
    store.update(track, master=store.relative(m4a), master_engine='external')
    assert client.get(f'/api/tuner/tracks/{track}/master').json()['measure']['lufs']
    assert client.get('/api/tuner/reference', params={'kind': 'track', 'id': track}).json()['measure']['lufs']
    loud = store.folder(track)/'loud.wav'
    sf.write(loud, np.full((RATE*2, 2), .95) * np.sin(np.arange(RATE*2) / 9)[:, None], RATE, subtype='PCM_24')
    peak = lambda ceiling: next(c['ok'] for c in tuner.known('finished', loud, ceiling=ceiling)['checks'] if c['name'] == '피크 여유')
    assert not peak(-1.0) and peak(-.3)


def test_render_keeps_what_goes_over_full_scale(client):
    t = np.arange(6 * RATE) / RATE
    raw = io.BytesIO()
    sf.write(raw, np.column_stack([1.4 * np.sin(2 * np.pi * 500 * t)] * 2), RATE, format='WAV', subtype='FLOAT')
    made = client.post('/api/tracks', files={'file': ('over.wav', raw.getvalue(), 'audio/wav')}).json()['id']
    finish(client, next(j for j in client.get('/api/workspace').json()['jobs'].values() if j['track_id'] == made))
    done = finish(client, client.post(f'/api/tracks/{made}/jobs', json={'kind': 'tuner', 'tuner': {'genre': 'pop', 'values': {'m.target_lufs': -20}, 'off': ['comp', 'soft', 'band', 'deess']}}).json())
    assert done['status'] == 'done', done
    x = np.abs(np.fft.rfft(sf.read(store.path(store.track(made)['master']))[0][RATE*2:RATE*4, 0] * np.hanning(RATE*2)))
    assert 20 * np.log10(x[3000] / x[1000]) < -50   # 잘렸으면 1500Hz 배음이 -20dB쯤 생긴다


def test_cancel_keeps_the_master_and_leaves_nothing_behind(client, tracks, monkeypatch):
    track, started, real = tracks[1], threading.Event(), media.run

    def run(command, **options):
        if '-m' in command:
            started.set()
        return real(command, **options)
    monkeypatch.setattr(media, 'run', run)
    before = store.track(track).get('master')
    job = client.post(f'/api/tracks/{track}/jobs', json={'kind': 'tuner', 'tuner': {'genre': 'pop'}}).json()
    assert started.wait(30)
    time.sleep(1)   # 하위 프로세스가 일하는 중에
    assert client.post(f"/api/jobs/{job['id']}/cancel").status_code == 200
    assert finish(client, job)['status'] == 'cancelled' and store.track(track).get('master') == before
    assert not (store.folder(track)/'renders'/job['id']).exists()


def test_flac_and_mp3_songs_open_preview_and_render(client, tmp_path):
    (tmp_path/'a.wav').write_bytes(song(600))
    for kind in ('flac', 'mp3'):
        media.ffmpeg(['-i', str(tmp_path/'a.wav'), str(tmp_path/f'a.{kind}')])
        made = client.post('/api/tracks', files={'file': (f'a.{kind}', (tmp_path/f'a.{kind}').read_bytes(), 'audio/'+kind)}).json()['id']
        finish(client, next(j for j in client.get('/api/workspace').json()['jobs'].values() if j['track_id'] == made))
        store.update(made, audition_source=None)   # 예전에 가져온 곡처럼 청취용 사본이 없어도
        assert client.get(f'/api/tuner/tracks/{made}').json()['measure']['lufs']
        assert client.post(f'/api/tuner/tracks/{made}/preview', json={'genre': 'pop', 'length': 4}).status_code == 200
        assert finish(client, client.post(f'/api/tracks/{made}/jobs', json={'kind': 'tuner', 'tuner': {'genre': 'pop'}}).json())['status'] == 'done'


def test_failed_or_refused_work_leaves_the_song_alone(client, tracks):
    track = tracks[1]
    before = store.track(track)
    done = finish(client, client.post(f'/api/tracks/{track}/jobs', json={'kind': 'tuner', 'tuner': {'genre': '없는장르'}}).json())
    assert done['status'] == 'failed' and '모르는 장르' in done['message'] and store.track(track).get('master') == before.get('master')
    assert not (store.folder(track) / 'renders' / done['id']).exists()   # 임시 파일을 남기지 않는다
    assert client.post(f'/api/tracks/{track}/jobs', json={'kind': 'tuner'}).status_code == 400
    url = f'/api/tuner/tracks/{track}/preview'
    assert client.post(url, json={'genre': '없는장르'}).json()['detail'] == '모르는 장르입니다.'
    assert client.post(url, content='{"genre":"pop","values":{"p.mud_cut_db":NaN}}', headers={'content-type': 'application/json'}).status_code in (400, 422)
    store.update(track, archived='2026')
    assert '보관된' in client.get(f'/api/tuner/tracks/{track}').json()['detail']
    store.update(track, archived=None)
    # 하위 프로세스가 죽어도 다음 요청에서 다시 켜진다
    tuner.WORKER.process.kill()
    tuner.WORKER.process.wait()
    assert client.post(url, json={'genre': 'pop', 'length': 4}).status_code == 200


def test_tuner_needs_login_from_outside(client, tracks, monkeypatch):
    monkeypatch.setattr(auth, 'local_client', lambda request: False)
    for path in ('/api/tuner/spec', f'/api/tuner/tracks/{tracks[0]}'):
        assert client.get(path).status_code == 401

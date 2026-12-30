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


def upload(client, track, name, data):
    return client.post(f'/api/tuner/tracks/{track}/stems', files={'file': (name, data, 'audio/wav')})


def test_stems_are_stored_heard_and_rendered(client, monkeypatch):
    track = add(client, 440)
    first = upload(client, track, '곡 (Vocals).wav', song(440)).json()
    both = upload(client, track, 'Bass.wav', song(80)).json()
    assert [(s['name'], s['kind'], s['fits']) for s in both] == [('곡 (Vocals)', 'vocals', True), ('Bass', 'bass', True)] and first[0]['id'] == both[0]['id']
    assert '길이' in upload(client, track, 'Drums.wav', song(100, seconds=9)).json()['detail'] and '읽을 수 없는' in upload(client, track, 'x.wav', b'x').json()['detail']
    assert len(list((store.folder(track)/'stems').iterdir())) == 2   # 거절한 파일은 남지 않는다
    stems = {s['id']: s['kind'] for s in both}
    base = client.get('/api/tuner/preset', params={'genre': 'pop', 'stems': True}).json()
    assert base['values']['s.vocals'] == .5 and base['values']['p.mud_cut_db'] == 0
    body = {'genre': 'pop', 'off': ['soft'], 'stems': stems, 'start': 1, 'length': 4}
    info, sound = heard(client.post(f'/api/tuner/tracks/{track}/preview', json=body))
    assert abs(loudest(sound[0]) - 440) < 2 and info['fit'] is not None
    info, sound = heard(client.post(f'/api/tuner/tracks/{track}/preview', json={**body, 'values': {'s.vocals': -12, 's.bass': 6}}))
    assert abs(loudest(sound[1]) - 80) < 2
    # 볼륨만 바꾸면 스템을 다시 다듬지 않는다(같은 값이면 결과도 같다)
    chosen = {'genre': 'pop', 'values': {'s.vocals': -12, 's.bass': 6}, 'off': ['soft'], 'stems': stems}
    done = finish(client, client.post(f'/api/tracks/{track}/jobs', json={'kind': 'tuner', 'tuner': chosen}).json())
    assert done['status'] == 'done', done
    now = client.get('/api/workspace').json()['tracks'][track]
    data, _ = sf.read(store.path(now['master']))
    assert len(data) == 6 * RATE and abs(loudest(data) - 80) < 2 and now['tuner_settings'] == chosen and now['settings_signature'] == now['master_signature']
    middle = data[RATE:RATE*5]
    assert abs(20 * np.log10(np.std(sound[1]) / np.std(middle))) < 1   # 미리듣기와 완성본의 같은 자리
    # 용량 정리가 스템을 지우지 않는다
    from webstudio import storage_rules
    kept = storage_rules.keep_set(store.track(track))
    assert all(s['file'] in kept for s in store.track(track)['tuner_stems'])
    # 이름이 같으면 바꾸고, 지우면 파일도 지운다. 없는 스템을 고르면 알려 준다
    again = upload(client, track, 'Bass.wav', song(90)).json()
    assert len(again) == 2 and len(list((store.folder(track)/'stems').iterdir())) == 2
    assert '스템 파일을 찾지' in client.post(f'/api/tuner/tracks/{track}/preview', json=body).json()['detail']
    left = client.delete(f"/api/tuner/tracks/{track}/stems/{again[0]['id']}").json()
    assert len(left) == 1 and len(list((store.folder(track)/'stems').iterdir())) == 1
    store.update(track, source=store.track(track)['source']+'x')   # 다른 음원으로 바꾼 뒤
    assert client.get(f'/api/tuner/tracks/{track}').json()['stems'][0]['fits'] is False


def test_follow_makes_a_master_like_the_reference(client, tmp_path):
    track, other = add(client, 350), add(client, 1200)
    for who, sound in (('track:'+other, None), ('file', song(1500, 7))):
        if sound:
            made = client.post(f'/api/tracks/{track}/asset', files={'file': ('참고.wav', sound, 'audio/wav')}, data={'kind': 'tuner_reference'}).json()
            who = 'file:' + made['file']
        done = finish(client, client.post(f'/api/tracks/{track}/jobs', json={'kind': 'tuner', 'tuner': {'genre': 'pop', 'follow': who}}).json())
        assert done['status'] == 'done', done
        now = client.get('/api/workspace').json()['tracks'][track]
        assert now['master_engine'] == 'tuner' and now['tuner_settings']['follow'] == who and now['settings_signature'] == now['master_signature']
        info = sf.info(store.path(now['master']))
        assert info.frames == 6 * RATE and info.subtype == 'PCM_24' and not (store.path(now['master']).parent/'reference').exists()
    want = store.track(other)['analysis']['lufs']
    assert now['outputs'][-2]['report']['after']['lufs'] == pytest.approx(want, abs=.1)
    for bad in ('track:없음', 'library:없음', 'file:tracks/../workspace.json', 'file:'):
        done = finish(client, client.post(f'/api/tracks/{track}/jobs', json={'kind': 'tuner', 'tuner': {'genre': 'pop', 'follow': bad}}).json())
        assert done['status'] == 'failed' and '찾' in done['message'] and store.track(track)['master'] == now['master']


def test_album_compares_finished_songs_without_changing_them(client):
    ids = [add(client, f, mastered=True) for f in (410, 420)]
    quiet = add(client, 430)
    assert '완성본이 없습니다' in client.post('/api/tuner/album', json={'tracks': [*ids, quiet]}).json()['detail']
    done = finish(client, client.post(f'/api/tracks/{quiet}/jobs', json={'kind': 'tuner', 'tuner': {'genre': 'pop', 'values': {'m.target_lufs': -22}}}).json())
    assert done['status'] == 'done', done
    before = store.snapshot()['tracks']
    assert client.get(f'/api/tuner/tracks/{quiet}/signature').json() == {'ok': True}
    found = client.post('/api/tuner/album', json={'tracks': [*ids, quiet], 'anchor': ids[0]}).json()
    rows = {r['id']: r for r in found['rows']}
    assert found['anchor'] == ids[0] and rows[quiet]['target'] == pytest.approx(rows[ids[0]]['lufs'], abs=.1) and rows[ids[1]]['target'] is None
    assert store.snapshot()['tracks'] == before
    assert client.post('/api/tuner/album', json={'tracks': ids[:1]}).status_code == 422
    assert client.post('/api/tuner/album', json={'tracks': ids, 'anchor': quiet}).status_code == 400


def test_bluetooth_listening_keeps_the_timing(client, tracks):
    body = {'genre': 'pop', 'off': ['soft'], 'start': 1, 'length': 4}
    plain, a = heard(client.post(f'/api/tuner/tracks/{tracks[0]}/preview', json=body))
    packed, b = heard(client.post(f'/api/tuner/tracks/{tracks[0]}/preview', json={**body, 'aac': True}))
    assert packed['frames'] == plain['frames'] and packed['sounds'] == plain['sounds'] and packed['after']['lufs'] == pytest.approx(plain['after']['lufs'], abs=.3)
    for k in (0, 1):
        x, y = a[k][RATE:RATE*2, 0], b[k][RATE:RATE*2, 0]
        lag = np.argmax(np.correlate(np.pad(y, 200), x, 'valid')) - 200
        assert lag == 0 and 0 < np.std(x - y) < .2 * np.std(x)   # 자리는 같고, 소리는 압축을 거쳤다


def test_stem_preview_follows_the_finished_song(tmp_path):
    """보컬만 나오는 앞부분에서 보컬을 줄이면 미리듣기도 완성본만큼 작아져야 한다. 짧거나 44.1kHz인 곡도 어긋나지 않는다."""
    from webstudio import tuner_engine as engine, tuner_worker as worker
    t, rng = np.arange(24 * RATE) / RATE, np.random.default_rng(2)
    vocal = .3 * np.sin(2 * np.pi * 400 * t) * (1 + .3 * np.sin(2 * np.pi * 2 * t)) + .02 * rng.standard_normal(len(t))
    drum = .8 * np.exp(-(t % .5) * 15) * rng.standard_normal(len(t)) * .4 * (t >= 12)
    write = lambda name, x, rate=RATE: (sf.write(tmp_path/name, x if x.ndim == 2 else np.column_stack([x, x]), rate, subtype='PCM_24'), str(tmp_path/name))[1]
    song_file = write('song.wav', vocal + drum)
    files = [('vocals', write('v.wav', vocal[:-int(.3 * RATE)])), ('drums', write('d.wav', drum))]
    notes = engine.stem_notes(files, 'pop')
    lufs = engine.loudness(*engine.read(song_file))
    for level in (0, -9):
        values = {'s.vocals': level}
        whole = engine.fitted(engine.stem_mix(engine.stem_parts(engine.read, files, 'pop', notes), 'pop', values, notes)[0], len(t))
        done = engine.process(whole, RATE, 'pop', values, ['soft'], stems=True)[0]
        for start in (2, 14):
            info, _ = worker.preview(song_file, lufs, 'pop', values, ['soft'], start, 8, files, notes)
            assert info['fit'] > .95 and info['after']['lufs'] == pytest.approx(engine.loudness(done[start*RATE:(start+8)*RATE], RATE), abs=2), (level, start)   # 스템 없이도 이 소리는 1.4dB 어긋난다
    info, _ = worker.preview(song_file, lufs, 'pop', {}, ['soft'], 16, 8, files, notes)   # 짧은 스템이 끝나는 구간
    assert info['fit'] > .95
    short, whole44 = write('s.wav', (vocal + drum)[:6 * RATE]), write('44.wav', media.decode(song_file, rate=44100).T, 44100)
    cut = [('vocals', write('sv.wav', vocal[:6 * RATE - 100])), ('drums', write('sd.wav', vocal[:6 * RATE] * .1))]
    assert worker.preview(short, -20, 'pop', {}, ['soft'], 0, 12, cut, engine.stem_notes(cut, 'pop'))[0]['frames'] == 6 * RATE
    assert worker.preview(whole44, lufs, 'pop', {}, ['soft'], 4, 8, files, notes)[0]['fit'] > .95
    # 톤 맞추기는 스템을 키운 만큼 덜 움직인다
    tone, wanted = engine.spectrum(*engine.read(song_file)), engine.spectrum(vocal[:, None].repeat(2, 1), RATE)
    worker.preview(song_file, lufs, 'pop', {}, ['soft'], 14, 8, files, notes)   # 드럼도 나오는 구간
    pick = lambda values: worker.match(tone, wanted, RATE, 'pop', values, [], 1, files, notes)['values']
    assert pick({}) != pick({'s.drums': 12, 's.vocals': -12})


def test_mono_stem_keeps_its_size_and_long_names_do_not_collide(client):
    track, raw = add(client, 510), io.BytesIO()
    t = np.arange(6 * RATE) / RATE
    sf.write(raw, .5 * np.sin(2 * np.pi * 510 * t), RATE, format='WAV', subtype='PCM_16')
    title = '가' * 120
    for part in ('Vocals', 'Bass'):
        listed = upload(client, track, f'{title} ({part}).wav', raw.getvalue()).json()
    assert [s['kind'] for s in listed] == ['vocals', 'bass']
    data = sf.read(store.path(store.track(track)['tuner_stems'][0]['file']))[0]
    assert np.max(np.abs(data)) == pytest.approx(.5, abs=.01)


def test_tuner_reference_leaves_the_mastering_reference_alone(client):
    track = add(client, 520)
    store.update(track, reference_file='tracks/mine.wav', master='tracks/m.wav', master_signature='same')
    send = lambda: client.post(f'/api/tracks/{track}/asset', files={'file': ('a.wav', song(300), 'audio/wav')}, data={'kind': 'tuner_reference'}).json()['file']
    first, second = send(), send()
    now = store.track(track)
    assert now['reference_file'] == 'tracks/mine.wav' and now['master_signature'] == 'same' and now['tuner_reference'] == second
    assert store.path(second).is_file() and not store.path(first).exists()

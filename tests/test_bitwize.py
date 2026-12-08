import json
import os
from pathlib import Path

from webstudio.bitwize_genre import pick_genre, genres


def test_pick_genre_lead_genre_wins():
    style = 'K-pop trap-pop, glossy modern production ... heavy 808 bass, snappy claps'
    r = pick_genre(style)
    assert r['genre'] == 'k-pop' and {'k-pop', 'trap', 'pop'} <= set(r['found']) and not r['fallback']


def test_pick_genre_longest_name_wins():
    assert pick_genre('smooth trap-soul ballad')['genre'] == 'trap-soul'


def test_pick_genre_normalizes_spelling():
    assert pick_genre('KPOP dance')['genre'] == 'k-pop' == pick_genre('k pop dance')['genre']


def test_pick_genre_broad_genre_loses():
    assert pick_genre('pop, city-pop groove')['genre'] == 'city-pop'


def test_pick_genre_ignores_negative_styles():
    style = 'K-pop girl-crush trap dance, dark synth riff, pop-rap, 140 BPM, ‑trot, ‑folk, -polka, –lo-fi, no ambient'
    r = pick_genre(style)
    assert r['genre'] == 'k-pop'
    assert not {'trot', 'folk', 'polka', 'lo-fi', 'ambient'} & set(r['found'])
    assert r['excluded'] == ['trot', 'folk', 'polka', 'lo-fi', 'ambient']
    assert pick_genre('‑trot, ‑folk')['fallback'] is True


def test_pick_genre_empty_falls_back_to_pop():
    assert pick_genre('') == {'genre': 'pop', 'found': [], 'fallback': True, 'excluded': []}
    assert pick_genre('warm strings, slow tempo')['fallback'] is True


def test_genre_list_matches_vendored_presets():
    assert len(genres()) >= 400 and 'trap' in genres()


# ---- Task 2: 실행 엔진과 하위 프로세스 ----
import numpy as np
import pytest
import soundfile as sf

from studio.audio import measure
from studio.media import decode
from webstudio import bitwize_engine


@pytest.fixture
def tone(tmp_path):
    """48 kHz 스테레오 6초: 220 Hz + 2 kHz 사인, 2초 지점 클릭 하나, 피크 -18 dBFS."""
    sr = 48000
    t = np.arange(6 * sr) / sr
    x = np.sin(2 * np.pi * 220 * t) + 0.5 * np.sin(2 * np.pi * 2000 * t)
    x *= 10 ** (-18 / 20) / np.max(np.abs(x))
    x[2 * sr] += 0.3
    path = tmp_path / 'tone.wav'
    sf.write(path, np.column_stack([x, x]), sr, subtype='PCM_24')
    return path


def test_missing_reports_path(monkeypatch, tmp_path):
    monkeypatch.setattr(bitwize_engine, 'BITWIZE_ROOT', tmp_path/'none')
    assert 'master_tracks.py' in bitwize_engine.missing()


def test_missing_is_none_for_vendored_copy():
    assert bitwize_engine.missing() is None


def test_process_masters_to_target_and_ignores_user_profile(tone, tmp_path, monkeypatch):
    assert measure(decode(tone))['lufs'] < -18          # 그대로 복사하면 통과하지 못한다
    profile = tmp_path/'fakehome'/'.bitwize-music'; profile.mkdir(parents=True)
    (profile/'config.yaml').write_text('this: [is broken yaml')     # 읽히면 실패해야 한다
    monkeypatch.setenv('USERPROFILE', str(tmp_path/'fakehome')); monkeypatch.setenv('HOME', str(tmp_path/'fakehome'))
    out = bitwize_engine.process(tone, 'trap', -14., tmp_path/'work')
    assert out.is_file() and abs(measure(decode(out))['lufs'] + 14) < 1.0


def test_process_genre_without_mix_preset(tone, tmp_path):
    # 마스터링 장르(407)가 다듬기 장르(73)보다 많다. 다듬기 프리셋이 없는 장르도 끝까지 돌아야 한다.
    out = bitwize_engine.process(tone, 'afro-house', -14., tmp_path/'work')
    assert out.is_file() and abs(measure(decode(out))['lufs'] + 14) < 1.0


def test_worker_env_isolates_home_and_pythonpath(tone, tmp_path, monkeypatch):
    seen = {}
    def fake_run(command, *, cancel=None, cwd=None, env=None, **kw):
        seen.update(command=[str(c) for c in command], env=env, cwd=cwd)
        job = json.loads(Path(command[-1]).read_text(encoding='utf-8'))
        Path(job['work'], 'result.json').write_text(json.dumps({'output': str(tone)}), encoding='utf-8')
        return b''
    monkeypatch.setattr(bitwize_engine.media, 'run', fake_run)
    work = tmp_path/'work'
    bitwize_engine.process(tone, 'trap', -14., work)
    env = seen['env']
    assert env['HOME'] == env['USERPROFILE'] == str((work/'home').resolve()) and (work/'home').is_dir()
    assert env['PYTHONPATH'].split(os.pathsep)[0] == str(bitwize_engine.BITWIZE_ROOT)
    assert seen['command'][1:3] == ['-m', 'webstudio.bitwize_worker']
    assert env['PYTHONDONTWRITEBYTECODE'] == '1'
    assert not Path(env['NUMBA_CACHE_DIR']).resolve().is_relative_to(Path(bitwize_engine.BITWIZE_ROOT).resolve())
    assert not seen['command'][0].lower().endswith('pythonw.exe')


def test_analyze_uses_genre_thresholds(tone, tmp_path):
    a = bitwize_engine.analyze(tone, 'trap', tmp_path/'w1')
    assert set(a) >= {'lufs','true_peak_db','issues','click_count','qc','details','verdict'}
    assert isinstance(a['click_count'], int) and a['qc']['format'] == 'PASS'
    assert set(a['details']) == set(a['qc']) and isinstance(a['details']['format'], str) and a['details']['format']
    assert a['verdict'] in {'PASS', 'WARN', 'FAIL'} and a['lufs'] < -18


def test_qc_same_shape_as_analyze(tone, tmp_path):
    q = bitwize_engine.qc(tone, 'trap', tmp_path/'w2')
    assert set(q) >= {'lufs','true_peak_db','issues','click_count','qc','details','verdict'}


def test_broken_wav_fails_with_readable_error(tmp_path):
    bad = tmp_path/'bad.wav'; bad.write_bytes(b'RIFF0000WAVEnot really audio')
    with pytest.raises(RuntimeError) as e:
        bitwize_engine.process(bad, 'trap', -14., tmp_path/'work')
    assert 'Traceback' not in str(e.value) and str(e.value).strip()


def test_signature_changes_with_genre_target_source():
    s = bitwize_engine.signature('trap', -14, 'a.wav')
    assert s != bitwize_engine.signature('k-pop', -14, 'a.wav') != bitwize_engine.signature('trap', -14, 'b.wav')
    assert s != bitwize_engine.signature('trap', -12, 'a.wav')
    assert s == bitwize_engine.signature('trap', -14.0, 'a.wav') and len(s) == 16


# ---- Task 3: 작업 큐 — 분석, 처리, 후보 ----
import shutil
import threading

from webstudio import store
from test_webstudio import client, upload, wait  # noqa: F401  (client는 fixture)


def _fake_result(lufs=-20.0):
    return {'lufs': lufs, 'true_peak_db': -3.0, 'issues': [], 'click_count': 0,
            'qc': {'format': 'PASS', 'clicks': 'PASS'}, 'details': {'format': 'PCM_24 48000Hz 2ch WAV', 'clicks': 'No clicks/pops'},
            'verdict': 'PASS'}


@pytest.fixture
def song(client):
    return upload(client)['id']


@pytest.fixture
def fake_engine(monkeypatch):
    calls = {'analyze': 0, 'process': 0, 'qc': 0}

    def analyze(source, genre, work, cancel=None):
        calls['analyze'] += 1
        Path(work).mkdir(parents=True, exist_ok=True)
        return _fake_result()

    def qc(path, genre, work, cancel=None):
        calls['qc'] += 1
        Path(work).mkdir(parents=True, exist_ok=True)
        return _fake_result(-14.0)

    def process(source, genre, target, work, cancel=None, progress=lambda p, msg: None):
        calls['process'] += 1
        work = Path(work)
        work.mkdir(parents=True, exist_ok=True)
        progress(.05, 'fake')
        out = work/'bitwize.wav'
        shutil.copyfile(source, out)
        progress(1.0, 'fake')
        return out

    monkeypatch.setattr(bitwize_engine, 'analyze', analyze)
    monkeypatch.setattr(bitwize_engine, 'qc', qc)
    monkeypatch.setattr(bitwize_engine, 'process', process)
    return calls


def _job(client, song, **body):
    r = client.post(f'/api/tracks/{song}/jobs', json=body)
    assert r.status_code == 200, r.text
    return wait(client, r.json()['id'])


def test_bitwize_job_writes_candidate_not_master(client, song, fake_engine):
    before = store.track(song).get('master')
    job = client.post(f'/api/tracks/{song}/jobs', json={'kind': 'bitwize', 'genre': 'trap', 'style_prompt': 'K-pop trap'}).json()
    assert wait(client, job['id'])['status'] == 'done'
    t = store.track(song)
    assert t.get('master') == before and t['style_prompt'] == 'K-pop trap'
    c = t['bitwize_candidate']
    assert c['genre'] == 'trap' and c['target'] == -14.0 and c['source'] == t['source']
    assert c['style_prompt'] == 'K-pop trap' and c['job_id'] == job['id'] and c['analysis']
    assert store.path(c['file']).is_file() and store.path(c['listen_original']).is_file()
    assert c['report']['after']['sample_rate'] == 48000 and c['qc']['verdict']
    assert fake_engine == {'analyze': 1, 'process': 1, 'qc': 1}


def test_bitwize_genre_defaults_from_style_prompt(client, song, fake_engine):
    assert _job(client, song, kind='bitwize_analyze', style_prompt='K-pop trap-pop, 808')['status'] == 'done'
    assert store.track(song)['bitwize_candidate']['genre'] == 'k-pop'
    assert _job(client, song, kind='bitwize_analyze', style_prompt='')['status'] == 'done'
    assert store.track(song)['bitwize_candidate']['genre'] == 'pop'


def test_bitwize_explicit_target_kept(client, song, fake_engine):
    assert _job(client, song, kind='bitwize', genre='trap', target=-12)['status'] == 'done'
    c = store.track(song)['bitwize_candidate']
    assert c['target'] == -12.0 and abs(c['report']['after']['lufs'] + 12) < 1


def test_bitwize_analyze_only_fills_analysis(client, song, fake_engine):
    assert _job(client, song, kind='bitwize_analyze', genre='trap')['status'] == 'done'
    c = store.track(song)['bitwize_candidate']
    assert c['analysis']['verdict'] == 'PASS' and c['file'] is None
    assert c['listen_original'] is None and c['report'] is None and c['qc'] is None
    assert fake_engine == {'analyze': 1, 'process': 0, 'qc': 0}


def test_bitwize_reuses_analysis_of_same_genre(client, song, fake_engine):
    _job(client, song, kind='bitwize_analyze', genre='trap')
    assert _job(client, song, kind='bitwize', genre='trap')['status'] == 'done'
    assert fake_engine['analyze'] == 1
    assert _job(client, song, kind='bitwize', genre='k-pop')['status'] == 'done'
    assert fake_engine['analyze'] == 2


def test_unknown_genre_rejected(client, song):
    assert client.post(f'/api/tracks/{song}/jobs', json={'kind': 'bitwize', 'genre': 'nope'}).status_code == 400


def test_target_out_of_range_rejected(client, song):
    assert client.post(f'/api/tracks/{song}/jobs', json={'kind': 'bitwize', 'genre': 'trap', 'target': -5}).status_code == 422


def test_new_candidate_deletes_previous_candidate_folder(client, song, fake_engine):
    first = _job(client, song, kind='bitwize', genre='trap')
    folder = store.folder(song)/'renders'/first['id']
    assert folder.is_dir()
    second = _job(client, song, kind='bitwize', genre='trap')
    assert not folder.exists() and (store.folder(song)/'renders'/second['id']).is_dir()


def test_candidate_folder_kept_when_it_is_current_master(client, song, fake_engine):
    first = _job(client, song, kind='bitwize', genre='trap')
    store.update(song, master=store.track(song)['bitwize_candidate']['file'])   # 통과한 것처럼
    _job(client, song, kind='bitwize', genre='trap')
    assert (store.folder(song)/'renders'/first['id']).is_dir()


def test_failed_job_keeps_previous_candidate(client, song, fake_engine, monkeypatch):
    _job(client, song, kind='bitwize', genre='trap', style_prompt='first')
    previous = store.track(song)['bitwize_candidate']

    def broken(*a, **k):
        raise RuntimeError('bitwize 마스터링 실패: 손상된 파일')
    monkeypatch.setattr(bitwize_engine, 'process', broken)
    job = _job(client, song, kind='bitwize', genre='trap', style_prompt='second')
    assert job['status'] == 'failed' and '손상된 파일' in job['message'] and 'Traceback' not in job['message']
    t = store.track(song)
    assert t['bitwize_candidate'] == previous and t['style_prompt'] == 'first'
    assert store.path(previous['file']).is_file()


def test_bitwize_obeys_one_job_per_track(client, song, fake_engine, monkeypatch):
    gate = threading.Event()
    original = bitwize_engine.analyze

    def slow(*a, **k):
        gate.wait(10)
        return original(*a, **k)
    monkeypatch.setattr(bitwize_engine, 'analyze', slow)
    r = client.post(f'/api/tracks/{song}/jobs', json={'kind': 'bitwize_analyze', 'genre': 'trap'})
    assert r.status_code == 200
    try:
        assert client.post(f'/api/tracks/{song}/jobs', json={'kind': 'bitwize', 'genre': 'trap'}).status_code == 400
    finally:
        gate.set()
    wait(client, r.json()['id'])


def test_regular_master_clears_candidate_and_engine(client, song, fake_engine):
    first = _job(client, song, kind='bitwize', genre='trap')
    store.update(song, master_engine='bitwize', bitwize_settings={'genre': 'trap'})
    assert _job(client, song, kind='master')['status'] == 'done'
    t = store.track(song)
    assert t['bitwize_candidate'] is None and t['master_engine'] is None and t['bitwize_settings'] is None
    assert t['master'] and not (store.folder(song)/'renders'/first['id']).exists()


def test_regular_master_keeps_folder_of_passed_candidate(client, song, fake_engine):
    first = _job(client, song, kind='bitwize', genre='trap')
    store.update(song, master=store.track(song)['bitwize_candidate']['file'], master_engine='bitwize')   # 통과한 것처럼
    assert _job(client, song, kind='master')['status'] == 'done'
    t = store.track(song)
    assert t['bitwize_candidate'] is None and (store.folder(song)/'renders'/first['id']).is_dir()


def test_target_lufs_public_helper():
    from webstudio.bitwize_genre import target_lufs
    assert target_lufs('trap') == -14.0 and target_lufs('no-such-genre') is None


def test_drop_candidate_folder_keeps_when_master_path_invalid(client, song, fake_engine):
    from webstudio import jobs
    first = _job(client, song, kind='bitwize', genre='trap')
    candidate = store.track(song)['bitwize_candidate']
    jobs.drop_candidate_folder(song, candidate, keep='../../outside.wav')   # DATA 밖 → ValueError → 남김
    assert (store.folder(song)/'renders'/first['id']).is_dir()


# ---- Task 4: 수락·취소 API와 ↻ 판단 ----
from webstudio import flow


@pytest.fixture
def song_with_candidate(client, song, fake_engine):
    assert _job(client, song, kind='bitwize', genre='trap', style_prompt='K-pop trap')['status'] == 'done'
    return song


def test_accept_promotes_candidate(client, song_with_candidate):
    t0 = store.track(song_with_candidate); c = t0['bitwize_candidate']
    t = client.post(f'/api/tracks/{song_with_candidate}/bitwize/accept').json()['track']
    assert t['master'] == c['file'] and t['master_engine'] == 'bitwize' and t['bitwize_candidate'] is None
    assert t['master_signature'] == bitwize_engine.signature(c['genre'], c['target'], t['source'])
    assert t['mp3'] is None and t['video'] is None and flow.stage_of(t) >= flow.STEPS.index('lyrics')
    assert any(o['file'] == c['file'] and o['kind'] == 'wav' for o in t['outputs'])
    assert t['bitwize_settings'] == {'genre': 'trap', 'target': -14.0, 'style_prompt': 'K-pop trap'}
    assert t['master_report']['engine'] == 'bitwize' and t['master_report']['genre'] == 'trap'
    assert t['master_report']['qc'] == c['qc'] and t['master_report']['after'] == c['report']['after']
    report_file = store.path(t['report_file'])
    assert report_file.parent == store.path(c['file']).parent
    assert json.loads(report_file.read_text(encoding='utf-8'))['engine'] == 'bitwize'
    assert flow.stage_of(store.track(song_with_candidate)) >= flow.STEPS.index('lyrics')


def test_bitwize_master_not_stale_after_slider_change(client, song_with_candidate):
    client.post(f'/api/tracks/{song_with_candidate}/bitwize/accept')
    settings = dict(store.track(song_with_candidate)['settings'], bass=3)
    assert client.patch(f'/api/tracks/{song_with_candidate}', json={'settings': settings}).status_code == 200
    w = client.get('/api/workspace').json()['tracks'][song_with_candidate]
    assert w['settings']['bass'] == 3
    assert w['settings_signature'] == w['master_signature']


def test_regular_master_signature_unchanged_by_bitwize_fields(client, song):
    from webstudio.dsp import signature
    t = store.track(song)
    plain = signature(t['settings'], t.get('reference_file'), t)
    # 일반 완성본(master_engine 없음)이면 bitwize_settings가 남아 있어도 기존 지문 그대로
    assert signature(t['settings'], t.get('reference_file'), dict(t, bitwize_settings={'genre': 'trap', 'target': -14})) == plain
    assert signature(t['settings'], t.get('reference_file'), dict(t, master_engine='bitwize')) == plain


def test_accept_rejects_stale_source(client, song_with_candidate):
    store.update(song_with_candidate, source='tracks/x/other.wav')
    r = client.post(f'/api/tracks/{song_with_candidate}/bitwize/accept')
    assert r.status_code == 400 and '원본이 바뀌었습니다' in r.text
    assert store.track(song_with_candidate)['bitwize_candidate'] is not None


def test_accept_blocked_while_track_job_running(client, song_with_candidate):
    with store.LOCK:
        store.STATE['jobs']['fake-mp3'] = dict(id='fake-mp3', track_id=song_with_candidate, name='x', kind='mp3',
                                               status='queued', progress=0, message='', created=store.now())
    try:
        r = client.post(f'/api/tracks/{song_with_candidate}/bitwize/accept')
        assert r.status_code == 400 and '진행 중' in r.text
        assert store.track(song_with_candidate)['bitwize_candidate'] is not None
    finally:
        with store.LOCK:
            store.STATE['jobs'].pop('fake-mp3', None)


def test_media_serves_bitwize_candidate_files(client, song_with_candidate):
    c = store.track(song_with_candidate)['bitwize_candidate']
    for kind, field in (('bitwize_candidate', 'file'), ('bitwize_original', 'listen_original')):
        r = client.get(f'/api/tracks/{song_with_candidate}/media/{kind}')
        assert r.status_code == 200 and r.content == store.path(c[field]).read_bytes()
        assert r.content[:4] == b'RIFF' and r.content[8:12] == b'WAVE'


def test_media_bitwize_kinds_404_without_candidate(client, song):
    for kind in ('bitwize_candidate', 'bitwize_original'):
        r = client.get(f'/api/tracks/{song}/media/{kind}')
        assert r.status_code == 404 and '파일이 아직 없습니다' in r.text


def test_accept_without_candidate_rejected(client, song):
    r = client.post(f'/api/tracks/{song}/bitwize/accept')
    assert r.status_code == 400 and '먼저 bitwize로' in r.text


def test_accept_analyze_only_candidate_rejected(client, song, fake_engine):
    assert _job(client, song, kind='bitwize_analyze', genre='trap')['status'] == 'done'
    assert client.post(f'/api/tracks/{song}/bitwize/accept').status_code == 400


def test_discard_removes_candidate_and_folder(client, song_with_candidate):
    c = store.track(song_with_candidate)['bitwize_candidate']
    folder = store.folder(song_with_candidate)/'renders'/c['job_id']
    assert folder.is_dir()
    t = client.post(f'/api/tracks/{song_with_candidate}/bitwize/discard').json()['track']
    assert t['bitwize_candidate'] is None and not folder.exists()


def test_discard_keeps_folder_of_current_master(client, song_with_candidate):
    c = store.track(song_with_candidate)['bitwize_candidate']
    store.update(song_with_candidate, master=c['file'])
    t = client.post(f'/api/tracks/{song_with_candidate}/bitwize/discard').json()['track']
    assert t['bitwize_candidate'] is None and store.path(c['file']).is_file()


def test_discard_blocked_while_bitwize_job_running(client, song_with_candidate):
    with store.LOCK:
        store.STATE['jobs']['fake-bw'] = dict(id='fake-bw', track_id=song_with_candidate, name='x', kind='bitwize',
                                              status='running', progress=0, message='', created=store.now())
    try:
        assert client.post(f'/api/tracks/{song_with_candidate}/bitwize/discard').status_code == 400
        assert store.track(song_with_candidate)['bitwize_candidate'] is not None
    finally:
        with store.LOCK:
            store.STATE['jobs'].pop('fake-bw', None)


def test_genres_endpoint(client):
    body = client.get('/api/bitwize/genres').json()
    assert body['genres'] == genres() and 'trap' in body['genres'] and body['missing'] is None


def test_pick_genre_endpoint(client):
    assert client.post('/api/bitwize/pick-genre', json={'style': 'K-pop trap-pop'}).json()['genre'] == 'k-pop'
    assert client.post('/api/bitwize/pick-genre', json={'style': ''}).json() == pick_genre('')


def test_regular_master_after_accept_uses_tuning_signature(client, song_with_candidate):
    client.post(f'/api/tracks/{song_with_candidate}/bitwize/accept')
    assert _job(client, song_with_candidate, kind='master')['status'] == 'done'
    w = client.get('/api/workspace').json()['tracks'][song_with_candidate]
    assert w['master_engine'] is None and w['settings_signature'] == w['master_signature']
    assert w['master_signature'] != bitwize_engine.signature('trap', -14.0, w['source'])


# ---- 최종 검토 수정 ----
from test_webstudio import audio_bytes
from studio import media


def test_genres_endpoint_lists_default_targets(client):
    from webstudio import jobs
    body = client.get('/api/bitwize/genres').json()
    assert set(body['targets']) == set(body['genres'])
    assert all(body['targets'][g] == jobs.bitwize_target(g) for g in body['genres'])


def test_reference_upload_keeps_bitwize_master_current(client, song_with_candidate):
    t = client.post(f'/api/tracks/{song_with_candidate}/bitwize/accept').json()['track']
    sig = t['master_signature']
    r = client.post(f'/api/tracks/{song_with_candidate}/asset', data={'kind': 'reference_file'},
                    files={'file': ('reference.wav', audio_bytes(), 'audio/wav')})
    assert r.status_code == 200, r.text
    w = client.get('/api/workspace').json()['tracks'][song_with_candidate]
    assert w['reference_file'] and w['master_signature'] == sig and w['settings_signature'] == sig


def test_successful_bitwize_removes_intermediate_folders(client, song, fake_engine):
    job = _job(client, song, kind='bitwize', genre='trap')
    work = store.folder(song)/'renders'/job['id']
    c = store.track(song)['bitwize_candidate']
    assert store.path(c['file']).is_file() and store.path(c['listen_original']).is_file()
    assert not any((work/name).exists() for name in ('process', 'analyze', 'qc'))


def test_failed_bitwize_removes_its_folder(client, song, fake_engine, monkeypatch):
    first = _job(client, song, kind='bitwize', genre='trap')

    def broken(source, genre, target, work, cancel=None, progress=None):
        Path(work).mkdir(parents=True, exist_ok=True)
        (Path(work)/'half.wav').write_bytes(b'x')
        raise RuntimeError('bitwize 마스터링 실패: 손상된 파일')
    monkeypatch.setattr(bitwize_engine, 'process', broken)
    job = _job(client, song, kind='bitwize', genre='trap')
    assert job['status'] == 'failed'
    renders = store.folder(song)/'renders'
    assert not (renders/job['id']).exists()
    assert (renders/first['id']).is_dir() and store.track(song)['bitwize_candidate']['job_id'] == first['id']


def test_cancelled_bitwize_removes_its_folder(client, song, fake_engine, monkeypatch):
    def cancelled(*a, **k):
        raise media.Cancelled()
    monkeypatch.setattr(bitwize_engine, 'process', cancelled)
    job = _job(client, song, kind='bitwize', genre='trap')
    assert job['status'] == 'cancelled'
    assert not (store.folder(song)/'renders'/job['id']).exists()


def test_drop_job_folder_keeps_folder_of_candidate_or_master(client, song, fake_engine):
    from webstudio import jobs
    first = _job(client, song, kind='bitwize', genre='trap')
    jobs.drop_job_folder(song, first['id'])            # 지금 후보의 폴더
    assert (store.folder(song)/'renders'/first['id']).is_dir()
    c = store.track(song)['bitwize_candidate']
    store.update(song, bitwize_candidate=None, master=c['file'])
    jobs.drop_job_folder(song, first['id'])            # 지금 완성본이 든 폴더
    assert (store.folder(song)/'renders'/first['id']).is_dir()
    jobs.drop_job_folder('no-such-track', first['id'])  # 곡이 없어도 예외를 내지 않는다


def test_interrupted_bitwize_job_after_restart(client, song_with_candidate):
    from webstudio import jobs
    before = store.track(song_with_candidate)['bitwize_candidate']
    stale = store.folder(song_with_candidate)/'renders'/'fake-bw'
    (stale/'process').mkdir(parents=True)
    (stale/'process'/'half.wav').write_bytes(b'x')
    with store.LOCK:
        store.STATE['jobs']['fake-bw'] = dict(id='fake-bw', track_id=song_with_candidate, name='x', kind='bitwize',
                                              status='running', progress=.4, message='', created=store.now())
    store.recover()
    job = client.get('/api/workspace').json()['jobs']['fake-bw']
    assert job['status'] == 'interrupted'
    assert store.track(song_with_candidate)['bitwize_candidate'] == before
    jobs.sweep_interrupted_bitwize()
    assert not stale.exists()
    assert store.path(before['file']).is_file()   # 후보 폴더는 남는다


def test_drop_job_folder_keeps_folder_listed_in_outputs(client, song, fake_engine):
    # 출력 목록(이전 완성본 등)이 가리키는 폴더는 남긴다. 기록이 이상해도 예외를 내지 않는다.
    from webstudio import jobs
    first = _job(client, song, kind='bitwize', genre='trap')
    folder = store.folder(song)/'renders'/first['id']
    store.update(song, bitwize_candidate=None, outputs=[{'id': 'o1', 'file': store.relative(folder/'candidate.wav'), 'kind': 'wav'}])
    jobs.drop_job_folder(song, first['id'])
    assert folder.is_dir()
    store.update(song, bitwize_candidate='broken', outputs=[])
    jobs.drop_job_folder(song, first['id'])     # 후보 칸이 dict가 아니어도 예외 없음


def test_server_import_does_not_sweep():
    import inspect
    from webstudio import server
    assert 'sweep_interrupted_bitwize' not in inspect.getsource(server)


# ---- 팝업 안에서 듣기 Task 1: 비교 구간과 대역 값 ----
from scipy.signal import butter, sosfilt

from webstudio.bitwize_listen import BANDS, listen_report


def _noise_tone(seconds, sr=48000, seed=1):
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * sr)) / sr
    return 0.1 * rng.standard_normal(t.size) + 0.2 * np.sin(2 * np.pi * 220 * t)


def _write(path, mono, sr=48000):
    sf.write(path, np.column_stack([mono, mono]), sr, subtype='PCM_24')
    return path


def test_listen_report_finds_boosted_region(tmp_path):
    sr = 48000
    x = _noise_tone(30)
    hi = sosfilt(butter(4, (4000, 8000), 'band', fs=sr, output='sos'), x)
    y = x.copy()
    region = slice(14 * sr, 17 * sr)
    y[region] += hi[region] * (10 ** (6 / 20) - 1)      # 14~17초만 4–8 kHz +6 dB
    peak = max(np.abs(x).max(), np.abs(y).max())
    orig_wav, result_wav = _write(tmp_path/'o.wav', x / peak * .5), _write(tmp_path/'r.wav', y / peak * .5)
    r = listen_report(orig_wav, result_wav)
    p = r['passages']
    assert 1 <= len(p) <= 3 and abs(p[0]['start'] - 14) <= 1 and p[0]['band'] == [4000, 8000] and p[0]['delta'] > 3
    assert all(abs(a['start'] - b['start']) >= 6 for a in p for b in p if a is not b)
    assert len(r['whole']['original']) == 9 == len(r['bands']) == len(r['whole']['result'])
    assert r['bands'] == [list(b) for b in BANDS]
    assert all(len(a['original']) == 9 == len(a['result']) for a in p)
    assert abs(p[0]['delta']) == max(abs(a['delta']) for a in p)   # 1번이 변화가 가장 크다(나머지 순서는 대역 다양성 때문에 정하지 않는다)
    json.dumps(r)                                        # 곡 레코드(JSON)에 그대로 들어간다


def test_listen_report_short_and_silent(tmp_path):
    short = _write(tmp_path/'short.wav', _noise_tone(2))
    r = listen_report(short, short)
    assert r['passages'] == [] and len(r['whole']['original']) == 9
    same = _write(tmp_path/'same.wav', _noise_tone(30))
    assert listen_report(same, same)['passages'] == []      # 바뀐 게 없으면 구간도 없다(0.5 dB 미만은 고르지 않음)
    sr = 48000
    x = _noise_tone(30)
    x[5 * sr:] = 0                                       # 앞 5초만 소리, 나머지 25초 무음
    y = x.copy()
    y[20 * sr:] = 1e-4 * np.random.default_rng(2).standard_normal(10 * sr)   # 무음 구간만 바뀐다
    r = listen_report(_write(tmp_path/'o.wav', x), _write(tmp_path/'r.wav', y))
    assert all(a['start'] + 3 <= 5 for a in r['passages'])   # 무음 창은 고르지 않는다
    assert all(abs(a['delta']) >= .5 for a in r['passages'])
    json.dumps(r)


def test_bitwize_job_stores_listen(client, song, fake_engine):
    assert _job(client, song, kind='bitwize', genre='trap')['status'] == 'done'
    listen = store.track(song)['bitwize_candidate']['listen']
    assert isinstance(listen['passages'], list) and len(listen['bands']) == 9
    assert _job(client, song, kind='bitwize_analyze', genre='trap')['status'] == 'done'
    assert store.track(song)['bitwize_candidate']['listen'] is None


def test_bitwize_job_survives_listen_failure(client, song, fake_engine, monkeypatch):
    from webstudio import bitwize_listen
    def boom(*a, **k):
        raise RuntimeError('boom')
    monkeypatch.setattr(bitwize_listen, 'listen_report', boom)
    assert _job(client, song, kind='bitwize', genre='trap')['status'] == 'done'
    c = store.track(song)['bitwize_candidate']
    assert c['listen'] is None and c['file']


def test_listen_report_ignores_near_empty_band(tmp_path):
    # 700 Hz 톤(큰 대역) + 4–8 kHz 노이즈(약 40 dB 작음).
    # 5~8초: 작은 대역만 +6 dB, 20~23초: 큰 대역만 +3 dB → 큰 대역 쪽이 1번이어야 한다.
    sr = 48000
    t = np.arange(30 * sr) / sr
    tone = 0.3 * np.sin(2 * np.pi * 700 * t)
    hiss = sosfilt(butter(4, (4000, 8000), 'band', fs=sr, output='sos'),
                   np.random.default_rng(3).standard_normal(t.size))
    hiss *= np.sqrt(np.mean(tone ** 2)) * 10 ** (-40 / 20) / np.sqrt(np.mean(hiss ** 2))
    x = tone + hiss
    y = x.copy()
    a, b = slice(5 * sr, 8 * sr), slice(20 * sr, 23 * sr)
    y[a] += hiss[a] * (10 ** (6 / 20) - 1)
    y[b] += tone[b] * (10 ** (3 / 20) - 1)
    r = listen_report(_write(tmp_path/'o.wav', x * .5), _write(tmp_path/'r.wav', y * .5))
    p = r['passages']
    # 톤이 옆 대역에도 조금 새므로 그 대역들이 모두 +3 dB로 같다. 가장 작은 대역(4–8 kHz)만 아니면 된다.
    assert p and abs(p[0]['start'] - 20) <= 1 and p[0]['band'] != [4000, 8000] and 2 < p[0]['delta'] < 4
    assert all(a['band'] != [4000, 8000] for a in p)


def test_listen_report_prefers_different_bands(tmp_path):
    # 4–8 kHz를 세 곳(2·12·32초)에서 +8/+7/+6 dB, 500–1000 Hz(톤 없는 노이즈 대역)를 22초에서 +3 dB.
    # 점수 순서만 보면 고음 세 곳이 뽑히지만, 대역을 나눠 고르면 중음 구간도 들어가야 한다.
    sr = 48000
    x = _noise_tone(40)
    hi = sosfilt(butter(4, (4000, 8000), 'band', fs=sr, output='sos'), x)
    mid = sosfilt(butter(4, (500, 1000), 'band', fs=sr, output='sos'), x)
    y = x.copy()
    for start, comp, gain in ((2, hi, 8), (12, hi, 7), (32, hi, 6), (22, mid, 3)):
        r = slice(start * sr, (start + 3) * sr)
        y[r] += comp[r] * (10 ** (gain / 20) - 1)
    peak = max(np.abs(x).max(), np.abs(y).max())
    rep = listen_report(_write(tmp_path/'o.wav', x / peak * .5), _write(tmp_path/'r.wav', y / peak * .5))
    p = rep['passages']
    assert len(p) == 3 and abs(p[0]['start'] - 2) <= 1 and p[0]['band'] == [4000, 8000]
    assert {tuple(a['band']) for a in p} >= {(4000, 8000), (500, 1000)}
    assert any(abs(a['start'] - 22) <= 1 and a['band'] == [500, 1000] for a in p)
    assert all(abs(a['start'] - b['start']) >= 6 for a in p for b in p if a is not b)

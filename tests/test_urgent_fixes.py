"""전체 검토(2026-12-24)에서 먼저 고친 것: 화면 갱신 지연, 자막 되돌리기, MP3 음량, 홈페이지용 사본, 일본어 한자, 가사 줄 나누기."""
import json
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path

import pytest

from studio import media, text_geometry
from studio.audio import measure
from webstudio import comfy, jobs, store, streams
from test_webstudio import client, audio_bytes, wait, open_steps

STATIC = Path(__file__).parents[1]/'webstudio'/'static'
RUNNING = comfy.running      # conftest가 시험마다 '꺼짐'으로 바꾸기 전의 진짜 함수


def premastered(c):
    track = c.post('/api/tracks', files={'file': ('봄날.wav', audio_bytes(), 'audio/wav')}, data={'mastered': '1'}).json()
    job = next(j for j in c.get('/api/workspace').json()['jobs'].values() if j['track_id'] == track['id'])
    assert wait(c, job['id'])['status'] == 'done'
    return store.track(track['id'])


def test_probe_is_quick_when_comfy_is_off_and_remembers_the_answer(monkeypatch):
    with socket.socket() as free:
        free.bind(('127.0.0.1', 0))
        port = free.getsockname()[1]
    monkeypatch.setattr(comfy, 'URL', f'http://127.0.0.1:{port}')
    monkeypatch.setattr(comfy, 'PORT', port)
    asked = []
    monkeypatch.setattr(comfy, 'running', RUNNING)
    monkeypatch.setattr(comfy, '_request', lambda *a, **k: asked.append(1))
    monkeypatch.setitem(comfy._cache, 'at', -99.0)
    begin = time.monotonic()
    assert comfy.probe() is False and not asked      # 포트가 닫혀 있으면 응답을 기다리지 않는다
    assert time.monotonic()-begin < 1
    assert comfy._cache['at'] >= begin
    with socket.create_server(('127.0.0.1', port)):
        monkeypatch.setitem(comfy._cache, 'at', -99.0)
        assert comfy.probe() is True and asked == [1]


def test_workspace_copies_songs_after_asking_comfy(client, monkeypatch):
    # ComfyUI 확인을 기다리는 동안 저장된 것도 답에 들어 있어야 한다
    store.STATE['tracks']['t'] = dict(id='t', name='곡', created='', settings={}, outputs=[], analysis=None)
    monkeypatch.setattr(comfy, 'state', lambda: store.update('t', name='새 이름') or {'state': 'stopped'})
    assert client.get('/api/workspace').json()['tracks']['t']['name'] == '새 이름'


def test_auto_alignment_keeps_the_previous_subtitles(client, monkeypatch):
    from studio.subtitles import Cue
    track = premastered(client)
    old = '1\n00:00:00,100 --> 00:00:01,000\n손으로 맞춘 가사\n'
    store.update(track['id'], srt=old, lyrics='손으로 맞춘 가사')
    monkeypatch.setattr(jobs, 'align_lyrics', lambda *a, **k: ([Cue(.5, 2, '손으로 맞춘 가사')], {}))
    job = client.post(f"/api/tracks/{track['id']}/jobs", json={'kind': 'align', 'lyrics': '손으로 맞춘 가사'}).json()
    assert wait(client, job['id'])['status'] == 'done'
    after = store.track(track['id'])
    assert after['srt'] != old and after['srt_previous'] == old
    back = client.post(f"/api/tracks/{track['id']}/srt-restore").json()
    assert back['srt'] == old and back['srt_previous'] == after['srt']
    assert client.post(f"/api/tracks/{track['id']}/srt-restore").json()['srt'] == after['srt']


def test_restore_without_previous_subtitles_is_refused(client):
    track = premastered(client)
    assert client.post(f"/api/tracks/{track['id']}/srt-restore").status_code == 400


def test_mp3_follows_the_measured_loudness_of_the_master(client):
    track = premastered(client)
    measured = track['master_report']['after']['lufs']
    store.update(track['id'], master_report={**track['master_report'], 'target_lufs': measured+4})   # 옛 보관함에서 온 곡
    open_steps(client, track['id'])
    job = client.post(f"/api/tracks/{track['id']}/jobs", json={'kind': 'mp3'}).json()
    assert wait(client, job['id'])['status'] == 'done'
    assert abs(measure(media.decode(store.path(store.track(track['id'])['mp3'])))['lufs']-measured) <= .1


def test_homepage_plays_a_light_copy_and_drops_old_ones(client):
    track = premastered(client)
    url = f"/api/catalog/{track['id']}/audio"
    open_steps(client, track['id'])
    assert client.get('/api/catalog').json()['songs'][0]['audio'] == url       # 사본이 없으면 완성본 그대로
    assert client.get(url).headers['cache-control'] == 'no-store'
    (store.DATA/'streams').mkdir()
    (store.DATA/'streams'/'old.mp3').write_bytes(b'x')
    streams._fill()
    light = client.get('/api/catalog').json()['songs'][0]['audio']
    assert light.startswith(url+'?v=')
    reply = client.get(light)
    assert reply.headers['content-type'] == 'audio/mpeg' and reply.headers['cache-control'] == 'private, max-age=604800'
    assert [f.name for f in (store.DATA/'streams').iterdir()] == [light.split('=')[1]+'.mp3']
    info = media.probe(streams.ready(track))
    assert [s['codec_type'] for s in info['streams']] == ['audio']             # 커버 없음
    assert abs(float(info['format']['duration'])-track['analysis']['duration']) < .1
    store.update(track['id'], archived=store.now())
    streams._fill()
    assert not list((store.DATA/'streams').iterdir())


def test_song_is_public_only_after_the_work_is_done(client):
    track = premastered(client)
    url = f"/api/catalog/{track['id']}/audio"
    assert client.get('/api/catalog').json()['songs'] == [] and client.get(url).status_code == 404
    open_steps(client, track['id'])
    song = client.get('/api/catalog').json()['songs'][0]
    assert song['id'] == track['id'] and song['created'] == store.track(track['id'])['published_at'] and client.get(url).status_code == 200
    client.patch(f"/api/tracks/{track['id']}", json={'visible': False})
    assert client.get('/api/catalog').json()['songs'] == [] and client.get(url).status_code == 404


@pytest.mark.skipif(not Path('C:/Windows/Fonts/YuGothM.ttc').exists(), reason='일본어 글꼴이 없는 PC')
def test_japanese_kanji_are_drawn():
    text_geometry.font_family('맑은 고딕')
    from PySide6.QtGui import QFontDatabase
    assert {'Yu Gothic', 'Yu Gothic Medium'} & set(QFontDatabase.families())
    shapes = {text_geometry.ass_drawing(ch, '맑은 고딕', True, 100) for ch in '私画増変描ー'}
    assert len(shapes) == 6 and '' not in shapes                               # 모두 같은 '없는 글자' 모양이면 1개가 된다


@pytest.mark.skipif(not shutil.which('node'), reason='node가 없는 PC')
def test_screen_and_video_split_lyrics_the_same_way(monkeypatch, tmp_path):
    monkeypatch.setattr(text_geometry, 'text_width', lambda text, *a: float(len(text)))
    texts = ['짧은 가사', 'Eyes on me, 관심은 Full charge!', '따뜻한 바람을 안고 걸어가는 우리들의 아침', '띄어쓰기없는아주긴가사한줄입니다',
             '두 줄로\n적은 가사', '세 줄로\n나눠 적은\n마지막 구절', '']
    cases = [[t, n, 12] for t in texts for n in (1, 2)]
    script = tmp_path/'run.mjs'
    script.write_text(f"import {{splitLines}} from {json.dumps((STATIC/'lyric-lines.js').as_uri())};"
                      f"console.log(JSON.stringify({json.dumps(cases)}.map(([t,n,r])=>splitLines(t,n,r,s=>s.length).join('\\n'))));", encoding='utf-8')
    screen = json.loads(subprocess.run(['node', str(script)], capture_output=True, text=True, encoding='utf-8', check=True).stdout)
    assert screen == [text_geometry.fitted_lines(t, n, r, 'x', True) for t, n, r in cases]


def test_every_studio_module_has_the_same_version():
    """한 파일이라도 번호가 빠지면 배포 뒤 옛 화면 코드가 섞인다."""
    page = re.search(r'/app\.js\?v=(\d+)', (STATIC/'studio.html').read_text(encoding='utf-8')).group(1)
    found = {(f.name, line) for f in STATIC.glob('*.js') for line in re.findall(r"from '(\./[^']+)'", f.read_text(encoding='utf-8'))}
    assert found and not [x for x in found if not x[1].endswith(f'.js?v={page}')]


def test_bitwize_check_only_warns_about_real_problems():
    raw = {'qc': {'format': 'FAIL', 'clicks': 'FAIL', 'truepeak': 'WARN', 'silence': 'PASS'}, 'true_peak_db': -1.15, 'click_count': 14,
           'details': {'format': 'Format is WAVEX, expected WAV', 'clicks': '14 transient spike(s) detected', 'truepeak': '', 'silence': ''}, 'verdict': 'FAIL'}
    assert jobs.judge_qc(raw, {'click_count': 17})['verdict'] == 'PASS'
    assert jobs.judge_qc(raw, {'click_count': 2})['qc']['clicks'] == 'WARN'
    quiet = {**raw, 'qc': {**raw['qc'], 'silence': 'FAIL'}, 'details': {**raw['details'], 'silence': 'Leading silence: 0.7s'}}
    assert jobs.judge_qc(quiet, {'click_count': 17})['verdict'] == 'FAIL'
    assert jobs.judge_qc(quiet, {'click_count': 17})['details']['silence'] == '앞 무음 0.7s'
    assert jobs.judge_qc({**raw, 'true_peak_db': -.5}, {'click_count': 17})['verdict'] == 'WARN'


def test_cut_off_video_is_not_reported_as_done(tmp_path):
    from studio.video import check_length
    media.ffmpeg(['-f', 'lavfi', '-i', 'color=black:s=64x64:d=1', '-f', 'lavfi', '-i', 'sine=d=3', '-c:a', 'aac', str(tmp_path/'cut.mp4')])
    check_length(tmp_path/'cut.mp4', 1.2, '곡')
    with pytest.raises(RuntimeError, match='화면이 1초에서 끊겼습니다'):
        check_length(tmp_path/'cut.mp4', 3, '곡')


def test_scene_save_returns_what_was_saved(client):
    from webstudio.image_routes import cue_slots
    track = premastered(client)
    store.update(track['id'], srt='1\n00:00:00,100 --> 00:00:02,000\n가사\n')
    revision, slots = cue_slots(store.track(track['id']))
    body = {'revision': revision, 'scenes': {}, 'fade_seconds': 1.0, 'base': {}}
    saved = client.put(f"/api/tracks/{track['id']}/i2mv", json=body).json()['config']
    assert saved == client.get('/api/workspace').json()['tracks'][track['id']]['i2mv'] and saved['fade_seconds'] == 1.0


def test_unchanged_workspace_is_not_sent_again(client):
    premastered(client)
    first = client.get('/api/workspace')
    tag = first.headers['etag']
    assert first.headers['content-type'] == 'application/json' and first.headers['cache-control'] == 'no-store'
    for sent in (tag, 'W/'+tag):       # 중간 서버가 압축하면 W/를 붙인다
        again = client.get('/api/workspace', headers={'If-None-Match': sent})
        assert again.status_code == 304 and not again.content
    store.update(next(iter(store.STATE['tracks'])), name='바뀐 이름')
    assert client.get('/api/workspace', headers={'If-None-Match': tag}).json() != first.json()


def test_workspace_is_compressed_only_for_outside_visitors(client, monkeypatch):
    from webstudio import auth
    plain = client.get('/api/workspace')
    assert 'content-encoding' not in plain.headers
    monkeypatch.setattr(auth, 'local_client', lambda request: False)
    monkeypatch.setattr(auth, 'enabled', lambda: True)
    monkeypatch.setattr(auth, 'valid', lambda request: True)
    packed = client.get('/api/workspace')
    assert packed.headers['content-encoding'] == 'gzip' and packed.json() == plain.json()


def test_master_can_be_replaced_with_a_file_of_the_same_length(client):
    track = premastered(client)
    url = f"/api/tracks/{track['id']}/master-file"
    store.update(track['id'], srt='1\n00:00:00,100 --> 00:00:02,000\n가사\n', mp3=track['master'], stage=4)   # 완료한 곡은 길이가 같은 파일만 받는다
    wrong = client.post(url, files={'file': ('짧은.wav', audio_bytes(length=2), 'audio/wav')})
    assert wrong.status_code == 400 and '길이가 다릅니다' in wrong.json()['detail']
    assert store.track(track['id'])['master'] == track['master'] and not list(store.folder(track['id']).glob('master-*'))
    done = client.post(url, files={'file': ('다듬은.wav', audio_bytes(rate=44100), 'audio/wav')}).json()
    assert done['master'] != track['master'] and done['mp3'] is None and done['master_engine'] == 'external'
    assert done['srt'] and done['master_report']['after']['lufs'] is not None and done['source'] == track['source']


def test_video_with_an_old_master_is_marked(client):
    from webstudio.server import audio_changed
    out = lambda file, created, **report: dict(file=file, created=created, report=report)
    t = {'master': 'm2', 'video_lyric': 'v', 'outputs': [out('m1', '1'), out('v', '2'), out('m2', '3')]}
    assert audio_changed(t, 'lyric')                                                   # 완성본이 영상보다 나중
    assert not audio_changed({**t, 'master': 'm1'}, 'lyric')
    assert audio_changed({**t, 'master': 'm1', 'outputs': [out('m1', '1'), out('v', '2', master='m0')]}, 'lyric')
    assert not audio_changed({**t, 'video_lyric': None}, 'lyric')

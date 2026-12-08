"""배포 준비: 쇼츠 하이라이트, 썸네일, 업로드 문구, 쇼츠 기본 길이·페이드 (격리된 데이터만 사용)."""
import io

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from scipy.io import wavfile

from studio.media import decode
from webstudio import distribution, store
from webstudio.server import app
from webstudio.video_profiles import defaults, profile


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    monkeypatch.setattr(store, 'DB', tmp_path/'workspace.json')
    monkeypatch.setattr(store, 'STATE', {'tracks': {}, 'jobs': {}})
    with TestClient(app, headers={'X-Studio-Request': '1'}) as c:
        yield c


def song(path, loud_from, loud_to, length=150, rate=8000):
    """조용한 곡 가운데 loud_from~loud_to 초만 크게 들리는 테스트 음원."""
    t = np.arange(length*rate)/rate
    wave = .02*np.sin(2*np.pi*220*t)
    loud = (t >= loud_from) & (t < loud_to)
    wave[loud] = .5*np.sin(2*np.pi*220*t[loud])
    path.parent.mkdir(parents=True, exist_ok=True)
    wavfile.write(path, rate, np.stack([wave, wave], axis=1).astype('float32'))


def add_track(track_id='t1', duration=150, srt='', **extra):
    store.STATE['tracks'][track_id] = dict(id=track_id, name='봄날의 노래', created=store.now(), updated=store.now(),
                                          source=f'tracks/{track_id}/original.wav', analysis={'duration': duration},
                                          settings={}, outputs=[], lyrics='첫 줄\n둘째 줄\n셋째 줄', srt=srt, **extra)
    store.save()


def test_highlight_finds_loudest_minute(client):
    song(store.DATA/'tracks/t1/original.wav', 70, 130)
    add_track()
    r = client.get('/api/tracks/t1/highlight?length=60').json()
    assert r['length'] == 60 and 66 <= r['start'] <= 74, r


def test_highlight_snaps_to_lyric_line(client):
    song(store.DATA/'tracks/t1/original.wav', 70, 130)
    add_track(srt='1\n00:01:08,500 --> 00:01:12,000\n후렴 시작\n')
    r = client.get('/api/tracks/t1/highlight?length=60').json()
    assert r['start'] == pytest.approx(68.2, abs=.05) and '가사' in r['reason']


def test_highlight_short_song_uses_everything(client):
    song(store.DATA/'tracks/t1/original.wav', 0, 40, length=45)
    add_track(duration=45)
    assert client.get('/api/tracks/t1/highlight?length=60').json() == {
        'start': 0.0, 'length': 45.0, 'reason': '곡이 짧아 처음부터 끝까지 사용합니다.'}
    assert client.get('/api/tracks/t1/highlight?length=5').status_code == 422


def test_shorts_default_is_whole_song_up_to_three_minutes():
    assert defaults('shorts')['clip_duration'] == 180
    assert defaults('lyric')['clip_duration'] == 60
    saved = {'id': 'x', 'name': 'x', 'video_profiles': {'shorts': {'clip_duration': 45}}}
    assert profile(saved, 'shorts').clip_duration == 45  # 저장한 값은 그대로


def test_thumbnail_is_1280x720_and_recorded(client):
    add_track(stage=4, master='tracks/t1/master.wav')       # 파일 제작은 '작업 완료' 뒤에만
    store.STATE['tracks']['t2'] = dict(store.STATE['tracks']['t1'], id='t2', stage=2)
    assert client.post('/api/tracks/t2/thumbnail', json={}).status_code == 400  # 작업 완료 전에는 못 만듦
    assert client.post('/api/tracks/t1/thumbnail', json={}).status_code == 400  # 커버 없음
    cover = store.DATA/'tracks/t1/cover.jpg'
    cover.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', (900, 900), (90, 140, 200)).save(cover)
    store.STATE['tracks']['t1']['album_cover'] = 'tracks/t1/cover.jpg'
    r = client.post('/api/tracks/t1/thumbnail', json={'title': '아주 긴 제목이 들어가도 세 줄 안에 자동으로 맞춰지는 썸네일 테스트'})
    assert r.status_code == 200, r.text
    track = r.json()
    with Image.open(store.path(track['thumbnail'])) as image:
        assert image.size == (1280, 720)
        assert image.getpixel((640-300, 360))[2] > 120  # 왼쪽에 커버(파란색)
    assert [o['kind'] for o in track['outputs']] == ['jpg']
    media = client.get('/api/tracks/t1/media/thumbnail')
    assert media.status_code == 200 and media.headers['content-type'] == 'image/jpeg'


def test_upload_text_saved_with_youtube_limits(client):
    add_track()
    ok = client.patch('/api/tracks/t1', json={'upload_text': {'title': '봄날 | 내맘플리', 'description': '설명', 'tags': 'a, b', 'platform': 'shorts'}})
    assert ok.status_code == 200 and ok.json()['upload_text']['platform'] == 'shorts'
    assert client.patch('/api/tracks/t1', json={'upload_text': {'title': '가'*101}}).status_code == 422
    assert client.patch('/api/tracks/t1', json={'upload_text': {'description': '가'*5001}}).status_code == 422


def test_korean_text_never_uses_a_font_without_hangul():
    segoe = distribution.load_font('Segoe UI', 40)
    if distribution.font_file('Segoe UI') and 'segoe' in distribution.font_file('Segoe UI').lower():
        assert not distribution.supports(segoe, '내맘플리')                    # Segoe UI에는 한글이 없다
    assert distribution.supports(segoe, 'A Seat by the Window')
    assert distribution.family_for('A Seat', 'Segoe UI') == 'Segoe UI'
    assert distribution.supports(distribution.load_font(distribution.family_for('내맘플리', 'Segoe UI'), 40), '내맘플리')


def test_font_lookup_falls_back_to_malgun():
    path = distribution.font_file('존재하지 않는 글꼴')
    assert path is None or path.lower().endswith(('malgunbd.ttf', 'malgun.ttf', 'arial.ttf'))


def test_file_status_tracks_thumbnail_changes_and_imported_videos(client):
    """파일 제작 화면: 만든 뒤 재료가 바뀌었는지(썸네일), PC 버전에서 가져온 영상인지 알려 준다."""
    add_track(video_shorts='tracks/t1/renders/legacy-shorts/a.mp4', video_lyric='tracks/t1/renders/lyric-1/b.mp4',
              stage=4, master='tracks/t1/master.wav')
    cover = store.DATA/'tracks/t1/cover.jpg'
    cover.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', (600, 600), (200, 90, 90)).save(cover)
    store.STATE['tracks']['t1']['album_cover'] = 'tracks/t1/cover.jpg'
    status = lambda: client.get('/api/workspace').json()['tracks']['t1']
    assert status()['thumbnail_current'] is False                      # 아직 없음
    assert client.post('/api/tracks/t1/thumbnail', json={'title': '봄날의 노래', 'subtitle': '내맘플리'}).status_code == 200
    assert status()['thumbnail_current'] is True                       # 바뀐 것 없음 → 다시 만들 필요 없음
    store.STATE['tracks']['t1']['name'] = '여름의 노래'
    assert status()['thumbnail_current'] is False                      # 제목이 바뀜 → 다시 만들기 권장
    video = status()['video_status']
    assert video['shorts']['imported'] is True and video['lyric']['imported'] is False

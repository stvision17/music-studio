"""배포 준비: 하이라이트 설정, 썸네일, 업로드 문구, 쇼츠 기본 길이·페이드 (격리된 데이터만 사용)."""
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from webstudio import distribution, store
from webstudio.server import app
from webstudio.video_profiles import profile


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    monkeypatch.setattr(store, 'DB', tmp_path/'workspace.json')
    monkeypatch.setattr(store, 'STATE', {'tracks': {}, 'jobs': {}})
    with TestClient(app, headers={'X-Studio-Request': '1'}) as c:
        yield c


def add_track(track_id='t1', duration=150, srt='', **extra):
    store.STATE['tracks'][track_id] = dict(id=track_id, name='봄날의 노래', created=store.now(), updated=store.now(),
                                          source=f'tracks/{track_id}/original.wav', analysis={'duration': duration},
                                          settings={}, outputs=[], lyrics='첫 줄\n둘째 줄\n셋째 줄', srt=srt, **extra)
    store.save()


def test_highlight_uses_portrait_settings_and_its_own_lyric_range():
    own = {'lyric': {'font_color': '#123456', 'clip_start': 5},
           'lyric_short': {'font_color': '#FFFFFF', 'clip_start': 41.7, 'clip_duration': 22.3, 'clip_fade_in': 0, 'clip_fade_out': 3}}
    p = profile({'id': 'x', 'name': 'x', 'video_profiles': own}, 'lyric_short')
    assert p.font_color == '#123456' and p.aspect == '9:16'       # 화면은 세로형 설정 그대로
    assert (p.clip_start, p.clip_duration, p.clip_fade_in, p.clip_fade_out) == (41.7, 22.3, 0, 3)   # 구간·페이드만 하이라이트 것


def test_highlight_render_needs_a_chosen_lyric_range(client):
    add_track(stage=4, master='tracks/t1/master.wav')
    r = client.post('/api/tracks/t1/render', json={'profile': 'lyric_short'})
    assert r.status_code == 400 and '가사 구간' in r.json()['detail']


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
    add_track(video_lyric_wide='tracks/t1/renders/legacy-shorts/a.mp4', video_lyric='tracks/t1/renders/lyric-1/b.mp4',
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
    assert video['lyric_wide']['imported'] is True and video['lyric']['imported'] is False

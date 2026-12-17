"""형식별 영상 기본값: 저장은 형식마다 따로, 곡 설정과 제목·부제·쇼츠 구간은 건드리지 않는다. (격리된 데이터)"""
from webstudio import store
from test_webstudio import client   # noqa: F401  (픽스처 재사용)


def test_defaults_are_per_kind_and_skip_track_values(client):
    store.STATE['tracks']['t'] = {'id': 't', 'name': 'x', 'settings': {}, 'video_profiles': {}}
    r = client.put('/api/video-defaults/i2mv', json={'font_size': 5, 'title': '곡 제목', 'subtitle': '부제',
                                                       'clip_start': 30, 'clip_duration': 60, 'aspect': '9:16'})
    assert r.status_code == 200, r.text
    d = r.json()['defaults']
    assert d['font_size'] == 5 and d['size_unit'] == 'pct' and not {'title', 'subtitle', 'clip_start', 'clip_duration'} & set(d)
    client.put('/api/video-defaults/lyric', json={'font_size': 3})
    saved = client.get('/api/workspace').json()['video_defaults']
    assert saved['i2mv']['font_size'] == 5 and saved['lyric']['font_size'] == 3 and 'lyric_wide' not in saved
    assert store.STATE['tracks']['t']['video_profiles'] == {}     # 기본값 저장은 곡 설정을 바꾸지 않는다
    assert client.put('/api/video-defaults/i2mv', json={'font_size': 50}).status_code == 422
    assert client.put('/api/video-defaults/nope', json={}).status_code == 422
    assert client.get('/api/workspace').json()['video_defaults']['i2mv']['font_size'] == 5


def test_platform_slots_are_separate_from_common_defaults(client):
    store.STATE['tracks']['t'] = {'id': 't', 'name': 'x', 'settings': {}, 'video_profiles': {}}
    client.put('/api/video-defaults/lyric', json={'font_size': 3})
    r = client.put('/api/video-defaults/lyric?platform=instagram',
                   json={'font_size': 4, 'aspect': '9:16', 'lyric_layout': 'reels', 'cover_y': 45, 'title': '곡'})
    assert r.status_code == 200, r.text
    assert r.json()['defaults']['lyric_layout'] == 'reels' and r.json()['defaults']['cover_y'] == 45
    # 리릭 전용 칸(배치·커버)은 i2MV 칸에 들어가지 않는다
    s = client.put('/api/video-defaults/i2mv?platform=instagram', json={'font_size': 5, 'lyric_layout': 'reels', 'cover_y': 45}).json()['defaults']
    assert not {'lyric_layout', 'lyric_auto_layout', 'cover_x', 'cover_y', 'cover_scale', 'cover_ratio'} & set(s)
    client.put('/api/video-defaults/i2mv?platform=youtube', json={'font_size': 6})
    ws = client.get('/api/workspace').json()
    assert ws['video_defaults']['lyric']['font_size'] == 3 and 'i2mv' not in ws['video_defaults']   # 공통 기본값은 그대로
    p = ws['video_presets']
    assert p['instagram']['lyric']['font_size'] == 4 and 'title' not in p['instagram']['lyric']
    assert p['instagram']['i2mv']['font_size'] == 5 and p['youtube']['i2mv']['font_size'] == 6
    assert client.put('/api/video-defaults/lyric?platform=facebook', json={}).status_code == 422
    assert store.STATE['tracks']['t']['video_profiles'] == {}


def test_lyric_with_subtitle_saves_its_own_default(client):
    client.put('/api/video-defaults/lyric?platform=instagram', json={'subtitle_y': 18})
    r = client.put('/api/video-defaults/lyric?platform=instagram', json={'subtitle': '부제', 'subtitle_y': 60})
    assert r.json()['kind'] == 'lyric_subtitle' and 'subtitle' not in r.json()['defaults']
    p = client.get('/api/workspace').json()['video_presets']['instagram']
    assert p['lyric']['subtitle_y'] == 18 and p['lyric_subtitle']['subtitle_y'] == 60
    assert client.put('/api/video-defaults/i2mv', json={'subtitle': '부제'}).json()['kind'] == 'i2mv'
    assert client.put('/api/video-defaults/lyric_wide', json={'subtitle': '부제'}).json()['kind'] == 'lyric_wide_subtitle'

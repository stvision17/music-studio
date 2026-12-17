"""작업 순서 강제: 튜닝 → 마스터링 → 가사·자막 → 영상 설정 → 작업 완료(이후 파일 제작 화면) (격리된 데이터만 사용)."""
import pytest
from fastapi.testclient import TestClient

from webstudio import flow, jobs, store
from webstudio.server import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    monkeypatch.setattr(store, 'DB', tmp_path/'workspace.json')
    monkeypatch.setattr(store, 'STATE', {'tracks': {}, 'jobs': {}})
    with TestClient(app, headers={'X-Studio-Request': '1'}) as c:
        yield c


def add(track_id='t', **values):
    store.STATE['tracks'][track_id] = {**dict(id=track_id, name='새 곡', created=store.now(), updated=store.now(),
                                              analysis={'duration': 120}, settings={}, outputs=[], srt=''), **values}
    store.save()


def stage(c, value, **extra):
    return c.post('/api/tracks/t/stage', json={'stage': value, **extra})


def test_existing_finished_tracks_stay_fully_open():
    assert flow.stage_of({'analysis': {}, 'master': 'm.wav'}) == 0  # 분석 결과가 비어 있으면 아직 시작 전
    assert flow.stage_of({'analysis': {'duration': 1}, 'master': 'm.wav'}) == 4
    assert flow.stage_of({'analysis': {'duration': 1}}) == 0


def test_new_track_must_go_in_order(client):
    add(stage=0)
    assert stage(c := client, 2).status_code == 400            # 건너뛰기 불가
    assert stage(c, 1).json()['stage'] == 1                    # 튜닝 → 마스터링
    r = stage(c, 2)
    assert r.status_code == 400 and '마스터링' in r.json()['detail']   # 완성본 없음
    store.STATE['tracks']['t']['master'] = 'tracks/t/master.wav'
    assert flow.stage_of(store.STATE['tracks']['t']) == 2      # 마스터링을 마치면 가사·자막이 열림
    r = stage(c, 3)
    assert r.status_code == 400 and '가사 없이' in r.json()['detail']
    assert stage(c, 3, skip_lyrics=True).json()['lyrics_skipped'] is True
    assert stage(c, 4).json()['stage'] == 4
    assert stage(c, 1).json()['stage'] == 4                    # 이미 열린 단계로 되돌리지 않음


def test_saved_subtitles_open_video_step(client):
    add(stage=2, master='tracks/t/master.wav', srt='1\n00:00:00,000 --> 00:00:01,000\n가사\n')
    assert stage(client, 3).json()['stage'] == 3


def test_server_blocks_out_of_order_jobs(client):
    add(stage=0)
    blocked = client.post('/api/tracks/t/jobs', json={'kind': 'align', 'lyrics': '가사'})
    assert blocked.status_code == 400 and '사운드 튜닝' in blocked.json()['detail']
    store.STATE['tracks']['t'].update(master='tracks/t/master.wav', stage=2)
    with pytest.raises(ValueError, match='가사·자막'):
        jobs.submit('t', 'video_export')
    with pytest.raises(ValueError, match='가사·자막'):
        jobs.submit('t', 'video_preview')
    preview = client.post('/api/tracks/t/render', json={'profile': 'lyric_short', 'preview': True})
    assert preview.status_code == 400
    playlist = client.post('/api/playlists/render', json={'tracks': ['t']})
    assert playlist.status_code == 400 and '영상 설정' in playlist.json()['detail']


def test_playlist_blocks_mixed_resolutions(client):
    add('a', stage=4, master='tracks/a/m.wav', video_profiles={'lyric_wide': {'resolution': 'fhd'}})
    add('b', stage=4, master='tracks/b/m.wav', video_profiles={'lyric_wide': {'resolution': 'hd'}})
    r = client.post('/api/playlists/render', json={'tracks': ['a', 'b']})
    assert r.status_code == 400 and '해상도' in r.json()['detail'] and '1280×720' in r.json()['detail']   # 가로형끼리
    add('c', stage=4, master='tracks/c/m.wav', video_profiles={'lyric': {'resolution': 'fhd'}})
    add('d', stage=4, master='tracks/d/m.wav', video_profiles={'lyric': {'resolution': 'hd'}})
    r = client.post('/api/playlists/render', json={'tracks': ['c', 'd'], 'kind': 'lyric'})
    assert r.status_code == 400 and '720×1280' in r.json()['detail']   # 세로형끼리


def test_new_upload_starts_at_first_step(client):
    from test_webstudio import upload
    track = upload(client)
    assert track['stage'] == 0 and flow.stage_of(track) == 0

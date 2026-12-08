"""PC 버전 쇼츠·플레이리스트 영상 가져오기 (격리된 PC 보관함·웹 데이터)."""
import json

import pytest
from fastapi.testclient import TestClient

from webstudio import legacy_videos, store
from webstudio.server import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    data, legacy = tmp_path/'data', tmp_path/'Library'
    data.mkdir()
    monkeypatch.setattr(store, 'DATA', data)
    monkeypatch.setattr(store, 'DB', data/'workspace.json')
    monkeypatch.setattr(store, 'LEGACY', legacy)
    root = legacy/'내 음원 보관함'
    for name in ('short_mov/오늘의 시작_쇼츠.mp4', 'short_mov/밥 먹고 한 바퀴_쇼츠 (2).mp4',
                 'ply_mov/내맘플리v1_1021_1228.mp4', 'ply_mov/내맘플리v1_1021_1300.mp4'):
        (root/name).parent.mkdir(parents=True, exist_ok=True)
        (root/name).write_bytes(b'mp4-' + name.encode())
    options = {'name': '내맘플리v1', 'tracks': ['d1', 'd2', 'd9'], 'loops': 3, 'fade_seconds': 1.5}
    (root/'project.json').write_text(json.dumps({
        'tracks': [{'id': 'd1', 'name': '오늘의 시작'}], 'archived_tracks': [{'id': 'd2', 'name': '밥 먹고 한 바퀴'}],
        'outputs': [
            {'kind': 'shorts', 'path': 'short_mov/밥 먹고 한 바퀴_쇼츠.mp4', 'created': '2026-10-20T22:00:00'},   # 지워진 파일
            {'kind': 'shorts', 'path': 'short_mov/밥 먹고 한 바퀴_쇼츠 (2).mp4', 'created': '2026-10-21T11:00:00'},
            {'kind': 'shorts', 'path': 'short_mov/오늘의 시작_쇼츠.mp4', 'created': '2026-10-21T12:00:00'},
            {'kind': 'master', 'path': 'wav_mastering/x.wav'}],
        'playlist_groups': [{'name': '내맘플리v1', 'options': options, 'outputs': [
            {'path': 'ply_mov/내맘플리v1_1021_1228.mp4', 'created': '2026-10-21T12:37:00', 'options': options},
            {'path': 'ply_mov/내맘플리v1_1021_1300.mp4', 'created': '2026-10-21T13:09:00', 'options': options}]}],
    }, ensure_ascii=False), encoding='utf-8')
    tracks = {wid: dict(id=wid, name=name, created=store.now(), outputs=[], legacy_origin={'track_id': did})
              for wid, name, did in (('w1', '오늘의 시작', 'd1'), ('w2', '밥 먹고 한 바퀴', 'd2'))}
    monkeypatch.setattr(store, 'STATE', {'tracks': tracks, 'jobs': {}})
    with TestClient(app, headers={'X-Studio-Request': '1'}) as c:
        yield c


def test_imports_latest_shorts_and_playlist_once(client):
    preview = client.get('/api/library/legacy-videos').json()
    assert sorted((p['kind'], p['name']) for p in preview) == [('playlist', '내맘플리v1'), ('shorts', '밥 먹고 한 바퀴'), ('shorts', '오늘의 시작')]
    result = client.post('/api/library/legacy-videos/import').json()
    assert len(result['imported']) == 3 and result['skipped'] == 0
    w1, w2 = store.STATE['tracks']['w1'], store.STATE['tracks']['w2']
    assert w2['video_shorts'].endswith('밥 먹고 한 바퀴_쇼츠 (2).mp4') and store.path(w2['video_shorts']).is_file()
    assert w1['video_shorts'].endswith('오늘의 시작_쇼츠.mp4')
    playlist = next(o for o in w1['outputs'] if o['report'].get('combined_playlist'))
    assert playlist['file'].endswith('내맘플리v1_1021_1300.mp4')                     # 최신 렌더만
    assert playlist['report']['tracks'] == ['w1', 'w2'] and playlist['report']['loops'] == 3
    assert store.path(playlist['file']).read_bytes() == b'mp4-ply_mov/\xeb\x82\xb4\xeb\xa7\x98\xed\x94\x8c\xeb\xa6\xacv1_1021_1300.mp4'
    again = client.post('/api/library/legacy-videos/import').json()                  # 두 번 실행해도 중복 없음
    assert again == {'imported': [], 'skipped': 3}
    assert len(w1['outputs']) == 2 and len(w2['outputs']) == 1

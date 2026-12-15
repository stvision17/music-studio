"""곡 보관 · 영구 삭제 · 이전 결과물 삭제 · 작업 폴더 정리 (격리된 데이터만 사용)."""
import pytest
from fastapi.testclient import TestClient

from webstudio import library_ops, store
from webstudio.server import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    monkeypatch.setattr(store, 'DB', tmp_path/'workspace.json')
    monkeypatch.setattr(store, 'STATE', {'tracks': {}, 'jobs': {}})
    monkeypatch.setattr(library_ops, 'RECENT_SECONDS', 0)
    with TestClient(app, headers={'X-Studio-Request': '1'}) as c:
        yield c


# 작업 폴더 이름은 작업 id(32자리 16진수)다.
NEW, MP3, OLD, FAILED, ACTIVE = 'a'*32, 'b'*32, 'c'*32, 'd'*32, 'e'*32


def write(rel, size=1000):
    path = store.DATA/rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'x'*size)
    return rel


def make_track(track_id='t1', **extra):
    """완성본(현재 master/mp3), 이전 WAV 결과물, 아무 데도 연결 안 된 작업 폴더를 가진 곡."""
    base = f'tracks/{track_id}'
    record = dict(id=track_id, name='봄날', created=store.now(), updated=store.now(), status='ready',
                  source=write(f'{base}/original.wav'), analysis={'duration': 3}, settings={},
                  master=write(f'{base}/renders/{NEW}/master.wav', 4000),
                  mp3=write(f'{base}/renders/{MP3}/master.mp3', 2000),
                  outputs=[], lyrics='', **{'srt': '', **extra})
    old = write(f'{base}/renders/{OLD}/master.wav', 3000)
    record['outputs'] = [
        dict(id='o-old', file=old, kind='wav', created='2026-01-01T00:00:00+00:00', report={}),
        dict(id='o-new', file=record['master'], kind='wav', created='2026-02-01T00:00:00+00:00', report={}),
        dict(id='o-mp3', file=record['mp3'], kind='mp3', created='2026-02-01T00:00:01+00:00', report={}),
    ]
    write(f'{base}/renders/{FAILED}/partial.wav', 5000)  # 실패한 작업의 잔여물
    store.STATE['tracks'][track_id] = record
    store.STATE['jobs']['j1'] = dict(id='j1', track_id=track_id, name='봄날', kind='master', status='done')
    store.save()
    return record


def test_archive_hides_track_and_blocks_new_work(client):
    make_track(visible=True)
    assert [s['id'] for s in client.get('/api/catalog').json()['songs']] == ['t1']
    r = client.post('/api/tracks/t1/archive', json={'archived': True})
    assert r.status_code == 200 and r.json()['archived']
    assert client.get('/api/catalog').json()['songs'] == []
    assert client.get('/api/catalog/t1/audio').status_code == 404
    blocked = client.post('/api/tracks/t1/jobs', json={'kind': 'mp3'})
    assert blocked.status_code == 400 and '보관' in blocked.json()['detail']
    restored = client.post('/api/tracks/t1/archive', json={'archived': False}).json()
    assert restored['archived'] is None
    assert (store.DATA/'tracks/t1/original.wav').is_file()


def test_purge_requires_archive_and_removes_everything(client):
    make_track()
    refused = client.delete('/api/tracks/t1')
    assert refused.status_code == 400 and '보관' in refused.json()['detail']
    client.post('/api/tracks/t1/archive', json={'archived': True})
    r = client.delete('/api/tracks/t1')
    assert r.status_code == 200 and r.json()['complete'] and r.json()['freed_bytes'] == 15000
    assert 't1' not in store.STATE['tracks'] and 'j1' not in store.STATE['jobs']
    assert not (store.DATA/'tracks/t1').exists() and not (store.DATA/'tracks/t1.deleting').exists()


def test_busy_track_cannot_be_archived_or_purged(client):
    make_track()
    store.STATE['jobs']['run'] = dict(id='run', track_id='t1', name='봄날', kind='mp3', status='running')
    assert client.post('/api/tracks/t1/archive', json={'archived': True}).status_code == 400
    store.STATE['tracks']['t1']['archived'] = store.now()
    assert client.delete('/api/tracks/t1').status_code == 400
    assert (store.DATA/'tracks/t1/original.wav').is_file()


def test_delete_output_keeps_current_master(client):
    make_track()
    in_use = client.delete('/api/tracks/t1/outputs/o-new')
    assert in_use.status_code == 400 and '현재 사용 중' in in_use.json()['detail']
    assert client.delete('/api/tracks/t1/outputs/o-mp3').status_code == 400
    r = client.delete('/api/tracks/t1/outputs/o-old')
    assert r.status_code == 200 and r.json()['freed_bytes'] == 3000
    assert [o['id'] for o in store.STATE['tracks']['t1']['outputs']] == ['o-new', 'o-mp3']
    assert not (store.DATA/f'tracks/t1/renders/{OLD}').exists()
    assert (store.DATA/f'tracks/t1/renders/{NEW}/master.wav').is_file()


def test_cleanup_only_removes_unreferenced_job_folders(client):
    make_track()
    store.STATE['jobs'][ACTIVE] = dict(id=ACTIVE, track_id='t2', name='x', kind='video_export', status='running')
    write(f'tracks/t1/renders/{ACTIVE}/frame.png', 700)  # 진행 중인 작업 폴더 이름과 같으면 건드리지 않는다
    write('tracks/t1/renders/ai_motion_20261119/cut.mp4', 900)  # 작업 id 모양이 아닌 폴더(손으로 만든 작업)는 지우지 않는다
    usage = client.get('/api/storage').json()
    # 1단계(쓰지 않는 작업 폴더)는 5000. 합계에는 3단계의 예전 완성본 WAV(3000)도 들어간다.
    assert usage['tracks']['t1']['phases']['1'] == 5000
    assert usage['tracks']['t1']['reclaimable_bytes'] == usage['reclaimable_bytes'] == 8000
    r = client.post('/api/storage/cleanup').json()
    assert r == {'ok': True, 'freed_bytes': 5000, 'removed': 1, 'failed': 0}
    renders = store.DATA/'tracks/t1/renders'
    assert sorted(p.name for p in renders.iterdir()) == sorted([ACTIVE, MP3, NEW, OLD, 'ai_motion_20261119'])


def test_path_traversal_is_rejected(client):
    make_track()
    assert client.delete('/api/tracks/..%2F..%2Fwindows').status_code in (400, 404, 405)
    assert client.delete('/api/tracks/..').status_code in (400, 404, 405)
    assert client.post('/api/tracks/nope/archive', json={'archived': True}).status_code == 400
    assert (store.DATA/'tracks/t1/original.wav').is_file() and 't1' in store.STATE['tracks']


def test_catalog_exposes_lyric_cues(client):
    make_track(visible=True, srt='1\n00:00:01,000 --> 00:00:02,500\n첫 줄\n\n2\n00:00:03,000 --> 00:00:04,000\n둘째 줄\n')
    make_track('t2', visible=True)
    songs = {s['id']: s for s in client.get('/api/catalog').json()['songs']}
    assert songs['t1']['cues'] == [[1.0, 2.5, '첫 줄'], [3.0, 4.0, '둘째 줄']]
    assert songs['t2']['cues'] == []


def test_catalog_sends_lyric_video_style(client):
    make_track(visible=True, video_profiles={'lyric': {'aspect': '9:16', 'lyric_layout': 'reels', 'layout_version': 2,
                                                       'subtitle': 'Japanese Ver.', 'neighbors': 'both'}})
    make_track('t2', visible=True, video_profiles={'lyric': {'aspect': '16:9', 'layout_version': 2}})
    songs = {s['id']: s for s in client.get('/api/catalog').json()['songs']}
    style = songs['t1']['style']
    assert style['subtitle'] == 'Japanese Ver.' and style['neighbors'] == 'both'
    assert style['layout']['cover'] == [0.5, 0.41, 0.57, 0.32]          # 9:16-reels 배치
    assert songs['t2']['style']['aspect'] == '9:16'                     # 가로 영상 설정은 세로 기본값으로


def test_catalog_cover_is_small_cached_webp(client):
    from PIL import Image
    cover = store.DATA/'tracks/t1/cover.png'
    cover.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', (2000, 1500), 'red').save(cover)
    make_track(visible=True, album_cover='tracks/t1/cover.png')
    url = client.get('/api/catalog').json()['songs'][0]['cover']
    assert 'size=thumb' in url and '&t=' in url
    r = client.get(url)
    assert r.headers['content-type'] == 'image/webp'
    assert r.headers['cache-control'] == 'public, max-age=31536000, immutable'
    assert max(Image.open(__import__('io').BytesIO(r.content)).size) == 640
    assert client.get('/api/catalog/t1/audio').headers['cache-control'] == 'no-store'
    assert client.get('/api/catalog/none/cover').headers['cache-control'] == 'no-store'


def test_studio_image_thumb(client):
    from PIL import Image
    cover = store.DATA/'tracks/t1/c.png'
    cover.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', (1500, 1500), 'blue').save(cover)
    make_track(album_cover='tracks/t1/c.png')
    r = client.get('/api/tracks/t1/media/album_cover?thumb=true')
    assert r.headers['content-type'] == 'image/webp'
    assert client.get('/api/tracks/t1/media/album_cover').headers['content-type'] == 'image/png'

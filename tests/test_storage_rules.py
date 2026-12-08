"""용량 정리 기준(storage_rules): 단계별 계획과 실행. 격리된 데이터만 사용한다."""
import pytest

from webstudio import library_ops, storage_rules, store
from webstudio.dsp import Tune, signature
from webstudio.video_profiles import KINDS, provenance

from test_webstudio import client  # noqa: F401  (client fixture 재사용)


@pytest.fixture(autouse=True)
def no_recent_guard(monkeypatch):
    monkeypatch.setattr(library_ops, 'RECENT_SECONDS', 0)


def J(name):
    """작업 폴더 이름(작업 id 모양: 32자리 소문자 16진수)."""
    return name.encode().hex().ljust(32, '0')[:32]


def write(rel, size=1000):
    path = store.DATA/rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'x'*size)
    return rel


def exists(rel):
    return (store.DATA/rel).exists()


def output(oid, file, kind, **report):
    return dict(id=oid, file=file, kind=kind, signature=None, created=store.now(), report=report)


def make_track(track_id='t1', **extra):
    """마스터링·쇼츠·플레이리스트가 확정되고, 리릭 영상은 확정되지 않은 곡."""
    b = f'tracks/{track_id}'
    r = dict(id=track_id, name='봄날', created=store.now(), updated=store.now(), status='ready', stage=5,
             analysis={'duration': 3}, settings=Tune().model_dump(), lyrics='', srt='',
             source=write(f'{b}/original.wav'), audition_source=write(f'{b}/original-listen.wav'),
             cleaned=write(f'{b}/cleanup-cache/x-clean.wav'), cleanup_rendered_mode='light',
             residual=write(f'{b}/cleanup-cache/x-clean-removed.wav', 700),
             preview=write(f'{b}/renders/{J("pv")}/preview.wav', 600), preview_signature='p', preview_metrics={'lufs': -14},
             master=write(f'{b}/renders/{J("m2")}/master.wav', 4000), report_file=write(f'{b}/renders/{J("m2")}/report.json', 10),
             mp3=write(f'{b}/renders/{J("mp3")}/master.mp3', 2000),
             shorts_image=write(f'{b}/renders/{J("ai")}/c2.jpg', 50),
             video_shorts=write(f'{b}/renders/{J("v2")}/shorts.mp4', 900),
             video_playlist=write(f'{b}/renders/{J("p2")}/playlist.mp4', 900),
             video_preview_shorts=write(f'{b}/renders/{J("vp")}/preview-shorts.jpg', 80), video_preview_signature_shorts='vp',
             video_preview_lyric=write(f'{b}/renders/{J("vl")}/preview-lyric.jpg', 80), video_preview_signature_lyric='vl',
             **extra)
    write(f'{b}/renders/{J("pv")}/tuned.wav', 500)
    write(f'{b}/renders/{J("m2")}/tuned.wav', 500)
    write(f'{b}/renders/{J("m2")}/vocal.wav', 500)
    write(f'{b}/renders/{J("m2")}/project/a/frame.png', 300)
    write(f'{b}/renders/{J("v2")}/project/clip.mp4', 300)
    write(f'{b}/renders/{J("p2")}/playlist.chapters.txt', 20)
    r['outputs'] = [
        output('o-oldwav', write(f'{b}/renders/{J("m1")}/master.wav', 3000), 'wav'),
        output('o-wav', r['master'], 'wav'),
        output('o-mp3', r['mp3'], 'mp3'),
        output('o-oldshorts', write(f'{b}/renders/{J("v1")}/shorts.mp4', 800), 'mp4'),
        output('o-shorts', r['video_shorts'], 'mp4'),
        output('o-oldpl', write(f'{b}/renders/{J("p1")}/playlist.mp4', 800), 'mp4'),
        output('o-oldplch', write(f'{b}/renders/{J("p1")}/playlist.chapters.txt', 20), 'chapters'),
        output('o-pl', r['video_playlist'], 'mp4'),
        output('o-plch', f'{b}/renders/{J("p2")}/playlist.chapters.txt', 'chapters'),
        output('o-combined', write(f'{b}/renders/{J("pc")}/playlist.mp4', 800), 'mp4', combined_playlist=True),
        output('o-lyric', write(f'{b}/renders/{J("l1")}/lyric.mp4', 800), 'mp4'),
    ]
    r['ai_images'] = [
        dict(id='a1', file=write(f'{b}/renders/{J("ai")}/c1.jpg', 40), target='shorts_image', style='x'),
        dict(id='a2', file=r['shorts_image'], target='shorts_image', style='x'),
        dict(id='a3', file=write(f'{b}/renders/{J("ai")}/c3.jpg', 40), target='lyric_background', style='x'),
        dict(id='a4', file=write(f'{b}/renders/{J("ai")}/c4.jpg', 40), target='album_cover', style='x'),
    ]
    store.STATE['tracks'][track_id] = r
    store.save()
    return r


def ids(track_id, key):
    return [x['id'] for x in store.STATE['tracks'][track_id][key]]


def apply(client, phases, track_ids=None):
    r = client.post('/api/storage/apply', json={'phases': phases, 'track_ids': track_ids})
    assert r.status_code == 200, r.text
    return r.json()


def test_phase2_removes_intermediates_in_referenced_folders(client):
    make_track()
    r = apply(client, [2])
    assert not r['failed'] and r['skipped_busy'] == []
    assert not exists(f'tracks/t1/renders/{J("m2")}/tuned.wav') and not exists(f'tracks/t1/renders/{J("m2")}/vocal.wav')
    assert not exists(f'tracks/t1/renders/{J("m2")}/project') and not exists(f'tracks/t1/renders/{J("v2")}/project')
    assert not exists(f'tracks/t1/renders/{J("pv")}/tuned.wav')
    assert exists(f'tracks/t1/renders/{J("m2")}/master.wav') and exists(f'tracks/t1/renders/{J("m2")}/report.json')
    assert exists(f'tracks/t1/renders/{J("pv")}/preview.wav')
    assert store.STATE['tracks']['t1']['preview'] == f'tracks/t1/renders/{J("pv")}/preview.wav'


def test_phase2_candidate_original_only_in_master_folder_when_unreferenced(client):
    make_track()
    write(f'tracks/t1/renders/{J("m2")}/candidate-original.wav', 100)
    write(f'tracks/t1/renders/{J("bw")}/candidate.wav', 100)
    store.STATE['tracks']['t2'] = {**make_track('t2'), 'bitwize_candidate': dict(
        file=None, listen_original=write(f'tracks/t2/renders/{J("m2")}/candidate-original.wav', 100), job_id='m2')}
    write(f'tracks/t1/renders/{J("pv")}/candidate-original.wav', 100)      # 마스터 폴더가 아니면 남긴다
    apply(client, [2])
    assert not exists(f'tracks/t1/renders/{J("m2")}/candidate-original.wav')
    assert exists(f'tracks/t2/renders/{J("m2")}/candidate-original.wav')
    assert exists(f'tracks/t1/renders/{J("pv")}/candidate-original.wav')


def test_phase2_keeps_folders_holding_any_referenced_file(client):
    make_track()
    store.STATE['tracks']['t1']['outputs'].append(
        output('o-inproject', write(f'tracks/t1/renders/{J("m2")}/project/x.mp4', 100), 'mp4'))
    apply(client, [2])
    assert exists(f'tracks/t1/renders/{J("m2")}/project/x.mp4') and 'o-inproject' in ids('t1', 'outputs')
    assert not exists(f'tracks/t1/renders/{J("m2")}/tuned.wav')


def test_apply_only_named_tracks(client):
    make_track()
    make_track('t2')
    r = apply(client, [2, 3], ['t1'])
    assert not r['failed'] and not exists(f'tracks/t1/renders/{J("m2")}/tuned.wav')
    assert exists(f'tracks/t2/renders/{J("m2")}/tuned.wav') and store.STATE['tracks']['t2']['preview']


def test_i2mv_scene_candidates_wait_for_i2mv(client):
    make_track()
    store.STATE['tracks']['t1']['ai_images'].append(
        dict(id='s1', file=write(f'tracks/t1/renders/{J("ai")}/s1.jpg', 40), target='i2mv_scene', style='x'))
    apply(client, [4])
    assert 's1' in ids('t1', 'ai_images') and exists(f'tracks/t1/renders/{J("ai")}/s1.jpg')
    store.STATE['tracks']['t1']['video_i2mv'] = write(f'tracks/t1/renders/{J("i2")}/i2mv.mp4', 500)
    apply(client, [4])
    assert 's1' not in ids('t1', 'ai_images') and not exists(f'tracks/t1/renders/{J("ai")}/s1.jpg')


def test_phase3_wav_rules_for_confirmed_master(client):
    make_track()
    apply(client, [3])
    t = store.STATE['tracks']['t1']
    assert t['preview'] is None and t['preview_signature'] is None and t['preview_metrics'] is None
    assert t['residual'] is None and not exists('tracks/t1/cleanup-cache/x-clean-removed.wav')
    assert not exists(f'tracks/t1/renders/{J("pv")}/preview.wav') and not exists(f'tracks/t1/renders/{J("m1")}/master.wav')
    assert 'o-oldwav' not in ids('t1', 'outputs') and 'o-wav' in ids('t1', 'outputs')
    for key in ('source', 'audition_source', 'master', 'cleaned', 'mp3'):
        assert t[key] and exists(t[key]), key


@pytest.mark.parametrize('extra', [
    {'bitwize_candidate': {'file': f'tracks/t1/renders/{J("bw")}/candidate.wav', 'job_id': 'bw'}},
    {'master': None},
])
def test_phase3_skips_unconfirmed_master(client, extra):
    make_track()
    write(f'tracks/t1/renders/{J("bw")}/candidate.wav', 100)
    store.STATE['tracks']['t1'].update(extra)
    plan = client.get('/api/storage/plan').json()
    assert plan['tracks']['t1']['3'] == {'bytes': 0, 'items': []}
    apply(client, [3])
    t = store.STATE['tracks']['t1']
    assert t['preview'] and exists(t['preview']) and t['residual'] and exists(t['residual'])
    assert 'o-oldwav' in ids('t1', 'outputs') and exists(f'tracks/t1/renders/{J("m1")}/master.wav')


def test_phase4_video_and_image_candidates(client):
    make_track()
    apply(client, [4])
    t = store.STATE['tracks']['t1']
    left = ids('t1', 'outputs')
    # 확정한 쇼츠·플레이리스트의 예전 결과는 지우고, 현재 영상과 그 chapters는 남긴다.
    assert 'o-oldshorts' not in left and not exists(f'tracks/t1/renders/{J("v1")}/shorts.mp4')
    assert 'o-oldpl' not in left and 'o-oldplch' not in left and not exists(f'tracks/t1/renders/{J("p1")}/playlist.mp4')
    assert {'o-shorts', 'o-pl', 'o-plch'} <= set(left)
    assert exists(t['video_shorts']) and exists(t['video_playlist']) and exists(f'tracks/t1/renders/{J("p2")}/playlist.chapters.txt')
    # 여러 곡을 묶은 플레이리스트 결과와 확정되지 않은 리릭 영상은 그대로다.
    assert 'o-combined' in left and exists(f'tracks/t1/renders/{J("pc")}/playlist.mp4')
    assert 'o-lyric' in left and exists(f'tracks/t1/renders/{J("l1")}/lyric.mp4')
    # 미리보기: 확정된 쇼츠만 지운다.
    assert t['video_preview_shorts'] is None and t['video_preview_signature_shorts'] is None
    assert not exists(f'tracks/t1/renders/{J("vp")}/preview-shorts.jpg')
    assert t['video_preview_lyric'] and exists(t['video_preview_lyric'])
    # 이미지 후보: 확정한 이미지와 같은 파일(a2)과 확정되지 않은 리릭 배경(a3)은 남는다.
    assert ids('t1', 'ai_images') == ['a2', 'a3']
    assert not exists(f'tracks/t1/renders/{J("ai")}/c1.jpg') and not exists(f'tracks/t1/renders/{J("ai")}/c4.jpg')
    assert exists(t['shorts_image']) and exists(f'tracks/t1/renders/{J("ai")}/c3.jpg')
    # 3단계 대상은 건드리지 않는다.
    assert t['preview'] and 'o-oldwav' in left


def test_phase4_i2mv_draft_only_when_i2mv_confirmed(client):
    make_track(i2mv_draft=write(f'tracks/t1/renders/{J("d1")}/draft-i2mv.mp4', 500), i2mv_draft_signature='d',
               i2mv_draft_created=store.now())
    apply(client, [4])
    assert store.STATE['tracks']['t1']['i2mv_draft'] and exists(f'tracks/t1/renders/{J("d1")}/draft-i2mv.mp4')
    store.STATE['tracks']['t1']['video_i2mv'] = write(f'tracks/t1/renders/{J("i2")}/i2mv.mp4', 500)
    apply(client, [4])
    t = store.STATE['tracks']['t1']
    assert t['i2mv_draft'] is None and t['i2mv_draft_signature'] is None and t['i2mv_draft_created'] is None
    assert not exists(f'tracks/t1/renders/{J("d1")}/draft-i2mv.mp4')


def test_keep_set_protects_files_shared_with_kept_fields(client):
    make_track()
    t = store.STATE['tracks']['t1']
    t['outputs'].append(output('o-shared', t['cleaned'], 'wav'))     # 예전 wav 출력이 정리본과 같은 파일
    t['video_lyric'] = f'tracks/t1/renders/{J("ai")}/c3.jpg'                  # 리릭 확정 · 후보 a3와 같은 파일
    apply(client, [1, 2, 3, 4])
    assert exists(t['cleaned']) and 'o-shared' in ids('t1', 'outputs')
    assert 'a3' in ids('t1', 'ai_images') and exists(f'tracks/t1/renders/{J("ai")}/c3.jpg')
    assert exists(t['shorts_image']) and 'a2' in ids('t1', 'ai_images')


def test_busy_track_is_skipped(client):
    make_track()
    store.STATE['jobs']['run'] = dict(id='run', track_id='t1', name='봄날', kind='mp3', status='running')
    r = apply(client, [1, 2, 3, 4])
    assert r['skipped_busy'] == ['t1'] and r['removed_files'] == 0 and r['freed_bytes'] == 0
    assert exists(f'tracks/t1/renders/{J("m2")}/tuned.wav') and exists(f'tracks/t1/renders/{J("pv")}/preview.wav')


def test_failed_delete_keeps_record(client, monkeypatch):
    make_track()
    real = storage_rules._remove

    def locked(path):
        if path.name in ('preview.wav', 'shorts.mp4'):
            raise PermissionError('사용 중')
        real(path)
    monkeypatch.setattr(storage_rules, '_remove', locked)
    r = apply(client, [3, 4])
    failed = {f['path'] for f in r['failed']}
    assert failed == {f'tracks/t1/renders/{J("pv")}/preview.wav', f'tracks/t1/renders/{J("v1")}/shorts.mp4'}
    t = store.STATE['tracks']['t1']
    assert t['preview'] == f'tracks/t1/renders/{J("pv")}/preview.wav' and t['preview_signature'] == 'p'
    assert 'o-oldshorts' in ids('t1', 'outputs') and exists(f'tracks/t1/renders/{J("v1")}/shorts.mp4')
    assert t['residual'] is None and 'o-oldwav' not in ids('t1', 'outputs')   # 성공한 것은 반영된다


def test_plan_deletes_nothing(client):
    make_track()
    write(f'tracks/t1/renders/{J("failed")}/partial.wav', 5000)
    before = sorted(p for p in store.DATA.rglob('*'))
    record = store.track('t1')
    plan = client.get('/api/storage/plan').json()
    assert sorted(p for p in store.DATA.rglob('*')) == before and store.track('t1') == record
    phases = plan['tracks']['t1']
    assert set(phases) == {'1', '2', '3', '4'} and all(set(i) == {'path', 'bytes', 'reason'}
                                                         for p in phases.values() for i in p['items'])
    assert phases['1']['bytes'] == 5000 and phases['3']['bytes'] == 600+700+3000
    assert {i['path'] for i in phases['3']['items']} == {f'tracks/t1/renders/{J("pv")}/preview.wav',
                                                       'tracks/t1/cleanup-cache/x-clean-removed.wav',
                                                       f'tracks/t1/renders/{J("m1")}/master.wav'}
    assert plan['totals'] == {str(p): phases[str(p)]['bytes'] for p in (1, 2, 3, 4)}
    usage = client.get('/api/storage').json()
    assert usage['reclaimable_bytes'] == sum(plan['totals'].values())


def test_apply_reports_totals(client):
    make_track()
    write(f'tracks/t1/renders/{J("failed")}/partial.wav', 5000)
    totals = client.get('/api/storage/plan').json()['totals']
    r = apply(client, [1, 2, 3, 4])
    assert r['freed_bytes'] == sum(totals.values()) and not r['failed']
    assert not exists(f'tracks/t1/renders/{J("failed")}')
    again = client.get('/api/storage/plan').json()['totals']
    assert again['2'] == again['3'] == again['4'] == 0


def test_cleanup_keeps_master_and_video_status_current(client):
    make_track()
    t = store.STATE['tracks']['t1']
    t['master_signature'] = signature(t['settings'], t.get('reference_file'), t)
    for kind in ('shorts', 'playlist'):
        t['video_signature_'+kind] = provenance(t, kind)
        t['video_preview_signature_'+kind] = provenance(t, kind)
    store.save()
    before = client.get('/api/workspace').json()['tracks']['t1']
    assert before['settings_signature'] == before['master_signature']
    assert before['video_status']['shorts']['current'] and before['video_status']['shorts']['preview_current']
    apply(client, [1, 2, 3, 4])
    after = client.get('/api/workspace').json()['tracks']['t1']
    assert after['settings_signature'] == after['master_signature'] == before['master_signature']
    for kind in KINDS:
        for key in ('current', 'imported'):
            assert after['video_status'][kind][key] == before['video_status'][kind][key], (kind, key)
    # 미리보기 파일과 지문은 brief대로 비우므로, 확정된 종류의 preview_current만 False가 된다.
    assert after['video_status']['shorts']['preview_current'] is False


def test_only_job_id_folders_are_work_folders(client):
    """작업 id 모양(32자리 소문자 16진수)이 아닌 renders 아래 폴더는 어느 단계에서도 지우지 않는다."""
    make_track()
    hand = 'tracks/t1/renders/ai_motion_20261119'
    write(f'{hand}/cut01.mp4', 900)                       # 참조 없는 손작업
    write(f'{hand}/project/scene.png', 300)               # 작업 폴더 안이었다면 2단계 대상인 이름
    store.STATE['tracks']['t1']['aimv'] = {'final': write(f'{hand}/final.mp4', 100)}
    write('tracks/t1/renders/' + 'A'*32 + '/x.wav', 100)  # 대문자는 작업 id가 아니다
    write('tracks/t1/renders/' + 'a'*31 + '/x.wav', 100)  # 31자리
    write('tracks/t1/renders/hand_made/x.wav', 100)       # 참조 없는 다른 이름
    plan = client.get('/api/storage/plan').json()['tracks']['t1']
    bad = (hand, 'tracks/t1/renders/hand_made', 'tracks/t1/renders/' + 'A'*32, 'tracks/t1/renders/' + 'a'*31)
    assert not [i['path'] for p in plan.values() for i in p['items']
                if any(i['path'] == x or i['path'].startswith(x + '/') for x in bad)]
    apply(client, [1, 2, 3, 4])
    for rel in (f'{hand}/cut01.mp4', f'{hand}/project/scene.png', f'{hand}/final.mp4', 'tracks/t1/renders/hand_made/x.wav',
                'tracks/t1/renders/' + 'A'*32 + '/x.wav', 'tracks/t1/renders/' + 'a'*31 + '/x.wav'):
        assert exists(rel), rel
    names = {f.name for f in library_ops.unused_renders('t1', store.track('t1'), set())}
    assert names and all(library_ops.JOB_ID.fullmatch(n) for n in names)


def test_apply_requires_phases(client):
    make_track()
    assert client.post('/api/storage/apply').status_code == 422
    assert client.post('/api/storage/apply', json={'track_ids': None}).status_code == 422
    assert exists(f'tracks/t1/renders/{J("m2")}/tuned.wav')


def test_every_reference_survives_full_cleanup(client):
    """불변식: 1~4단계를 모두 실행한 뒤에도 곡 기록이 가리키는 파일은 전부 디스크에 있다."""
    b = 'tracks/t1'
    make_track(thumbnail=write(f'{b}/thumb.jpg', 30), album_cover=write(f'{b}/cover.jpg', 30),
               image=write(f'{b}/image.jpg', 30), i2mv_assets={'u1': write(f'{b}/u1.jpg', 30)},
               asset_originals={'shorts_image': write(f'{b}/orig.jpg', 30)},
               reference_file=write(f'{b}/reference/ref.wav', 30), ai_reference=write(f'{b}/airef.jpg', 30),
               video_i2mv=write(f'{b}/renders/{J("i2")}/i2mv.mp4', 500),
               video_lyric=write(f'{b}/renders/{J("ly")}/lyric.mp4', 500),
               i2mv_draft=write(f'{b}/renders/{J("d1")}/draft-i2mv.mp4', 500))
    t = store.STATE['tracks']['t1']
    t['srt'] = '1\n00:00:00,000 --> 00:00:01,000\n봄날\n'
    t['outputs'].append(output('o-srt', write(f'{b}/renders/{J("v2")}/shorts.srt', 20), 'srt'))
    t['outputs'].append(output('o-oldsrt', write(f'{b}/renders/{J("v1")}/shorts.srt', 20), 'srt'))
    write(f'{b}/renders/{J("failed")}/partial.wav', 500)
    write(f'{b}/renders/{J("i2")}/project/frame.png', 100)
    assert all(exists(r) for r in library_ops.references(t))
    r = apply(client, [1, 2, 3, 4])
    assert r['removed_files'] > 10 and not r['failed']
    after = store.track('t1')
    missing = [ref for ref in library_ops.references(after) if not exists(ref)]
    assert missing == []
    for key in ('thumbnail', 'album_cover', 'image', 'reference_file', 'report_file', 'cleaned', 'mp3', 'master',
                'source', 'audition_source', 'video_i2mv', 'video_lyric', 'video_shorts', 'video_playlist'):
        assert after[key] and exists(after[key]), key
    assert exists(after['i2mv_assets']['u1']) and exists(after['asset_originals']['shorts_image'])
    assert after['i2mv_draft'] is None and not exists(f'{b}/renders/{J("failed")}')

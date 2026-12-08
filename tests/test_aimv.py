"""AI 영상(LTX): i2MV 컷 → 클립 계획 → 영상 생성(후보) → 확정 → SR(1080p → 4K) · 원본 정리 · 모델 전환.
(ComfyUI·Claude·RTX는 가짜, 격리된 데이터)"""
import json
import sys
from pathlib import Path

import pytest
from PIL import Image

from studio import media
from webstudio import aimv, ai_image, comfy, store
from webstudio.i2mv import cue_slots
from test_i2mv_plan import client   # noqa: F401  (픽스처 재사용: 20초 곡 · 가사 4줄)
from test_webstudio import wait

A, B = 'a'*32, 'b'*32


def mp4(path, seconds=1):
    path.parent.mkdir(parents=True, exist_ok=True)
    media.ffmpeg(['-f', 'lavfi', '-i', f'testsrc=size=96x54:rate=24:duration={seconds}', '-pix_fmt', 'yuv420p', str(path)])
    return path


@pytest.fixture
def mv(client, tmp_path, monkeypatch):
    """i2MV: 0초부터 A 이미지, 8초부터 B 이미지(곡 20초) · 가짜 ComfyUI/Claude/RTX."""
    t = store.STATE['tracks']['t']
    for asset, color in ((A, (200, 80, 40)), (B, (40, 80, 200))):
        Image.new('RGB', (1600, 896), color).save(tmp_path/f'tracks/t/{asset}.jpg')
    t['i2mv_assets'] = {A: f'tracks/t/{A}.jpg', B: f'tracks/t/{B}.jpg'}
    revision, slots = cue_slots(t)
    at = {round(s['start']): s['key'] for s in slots}
    t['i2mv'] = {'revision': revision, 'fade_seconds': .6, 'scenes': {at[0]: {'asset': A}, at[8]: {'asset': B}}}
    root = tmp_path/'comfy'
    monkeypatch.setattr(comfy, 'ROOT', root)
    monkeypatch.setattr(comfy, 'running', lambda: True)
    monkeypatch.setitem(comfy.LOADED, 'model', 'qwen')
    calls = {'graphs': [], 'free': 0, 'claude': []}
    monkeypatch.setattr(comfy, 'free', lambda: (calls.__setitem__('free', calls['free']+1), comfy.LOADED.__setitem__('model', None)))
    def run_graph(graph, cancel=None, timeout=3600, label=''):
        calls['graphs'].append(graph)
        return mp4(root/'output'/'suno-aimv'/f'{len(calls["graphs"])}.mp4')
    monkeypatch.setattr(comfy, 'run_graph', run_graph)
    monkeypatch.setattr(ai_image, 'claude_bin', lambda: 'claude')
    def ask(request, folder, cancel=None, timeout=240):
        calls['claude'].append(request)
        assert any(Path(folder).glob('clip-*.jpg'))       # Claude가 그림을 Read로 본다
        return json.dumps({'desc_ko': '커튼이 천천히 흔들린다', 'prompt': 'Curtains sway slowly in warm light.', 'people': False})
    monkeypatch.setattr(ai_image, 'ask_claude', ask)
    fake = tmp_path/'fake_rtx.py'
    fake.write_text('import shutil,sys\nassert "--size" in sys.argv\nshutil.copyfile(sys.argv[1], sys.argv[2])\n', encoding='utf-8')
    monkeypatch.setattr(aimv, 'COMFY_PYTHON', Path(sys.executable))
    monkeypatch.setattr(aimv, 'RTX_SCRIPT', fake)
    return calls


def clips(client):
    return client.get('/api/workspace').json()['tracks']['t']['aimv']['clips']


def test_plan_splits_long_cuts_and_keeps_exact_frames(client, mv):
    r = client.post('/api/tracks/t/aimv/import')
    assert r.status_code == 200, r.text
    cs = r.json()['aimv']['clips']
    # A: 0~8초(240프레임) → 7.5초 초과라 2조각, B: 8~20초(360프레임) → 2조각
    assert [(c['scene'], c['part'], c['frames_out']) for c in cs] == [(0, 0, 120), (0, 1, 120), (1, 0, 180), (1, 1, 180)]
    assert sum(c['frames_out'] for c in cs) == 600 and all((c['frames_gen']-1) % 8 == 0 for c in cs)
    assert cs[0]['image'].endswith(A+'.jpg') and cs[2]['image'].endswith(B+'.jpg')
    assert client.get('/api/tracks/t/aimv/check').json()['changed'] is False
    # i2MV 타이밍이 바뀌면 알리고, 다시 가져오면 그대로인 클립은 유지한다
    keep = cs[0]['id']
    t = store.STATE['tracks']['t']
    revision, slots = cue_slots(t)
    at = {round(s['start']): s['key'] for s in slots}
    t['i2mv']['scenes'][at[12]] = {'asset': A}
    assert client.get('/api/tracks/t/aimv/check').json()['changed'] is True
    cs = client.post('/api/tracks/t/aimv/import').json()['aimv']['clips']
    assert cs[0]['id'] == keep and len(cs) == 5


def test_generate_confirm_and_sr_delete_lower_stage_files(client, mv, tmp_path):
    cs = client.post('/api/tracks/t/aimv/import').json()['aimv']['clips']
    first, second = cs[0]['id'], cs[1]['id']
    # 이어지는 조각을 앞 조각보다 먼저 만들 수 없다
    j = client.post('/api/tracks/t/aimv/generate', json={'clips': [second]}).json()
    assert wait(client, j['id'])['status'] == 'failed'
    # 프롬프트가 없으면 Claude가 먼저 쓰고, 다른 모델(Qwen)이 올라가 있으면 내린 뒤 LTX로 생성
    j = client.post('/api/tracks/t/aimv/generate', json={'clips': [first]}).json()
    assert wait(client, j['id'])['status'] == 'done'
    assert mv['free'] == 1 and comfy.LOADED['model'] == 'ltx' and len(mv['claude']) == 1 and '가사' in mv['claude'][0]
    g = mv['graphs'][-1]
    assert g['5514:3059']['inputs']['width'] == 544 and g['5514:3059']['inputs']['height'] == 960   # 기본 화면 9:16
    assert g['5508']['inputs']['value'].startswith('Curtains sway') and 'people' in g['5509']['inputs']['value']
    assert 'portrait_output' not in g
    # 후보 하나 더 → 후보로 쌓인다(같은 프롬프트, Claude는 다시 부르지 않음)
    j = client.post('/api/tracks/t/aimv/generate', json={'clips': [first]}).json()
    assert wait(client, j['id'])['status'] == 'done'
    c = clips(client)[0]
    assert len(c['candidates']) == 2 and len(mv['claude']) == 1 and c['desc_ko'] == '커튼이 천천히 흔들린다'
    folder = tmp_path/'tracks/t/aimv'/first
    a, b = c['candidates']
    assert (folder/a['file']).is_file() and (folder/a['thumb']).is_file() and (folder/a['start']).is_file()
    assert client.get(f"/api/tracks/t/aimv/clips/{first}/file/{a['thumb']}").status_code == 200
    assert client.get(f'/api/tracks/t/aimv/clips/{first}/file/..%2Fx.mp4').status_code == 404
    # 이어지는 조각은 앞 조각의 최신 후보 마지막 프레임에서 시작
    j = client.post('/api/tracks/t/aimv/generate', json={'clips': [second]}).json()
    assert wait(client, j['id'])['status'] == 'done'
    assert clips(client)[1]['candidates'][0]['start_from'] == b['id']
    # 확정: 고른 후보만 남고 나머지 파일은 지워진다
    r = client.post(f'/api/tracks/t/aimv/clips/{first}/confirm', json={'candidate': a['id']})
    assert r.status_code == 200, r.text
    c = clips(client)[0]
    assert c['chosen'] == a['id'] and [x['id'] for x in c['candidates']] == [a['id']] and not (folder/b['file']).exists()
    # SR은 확정한 클립만
    assert client.post('/api/tracks/t/aimv/sr', json={'clips': [second]}).status_code == 400
    j = client.post('/api/tracks/t/aimv/sr', json={'clips': [first]}).json()
    assert wait(client, j['id'])['status'] == 'done'
    g = mv['graphs'][-1]
    assert g['5516:4984']['inputs']['sigmas'] == aimv.REFINE_SIGMAS and g['src_video']['inputs']['file'].endswith('.mp4')
    c = clips(client)[0]
    assert c['sr']['file'] == 'sr4k.mp4' and c['sr']['size'] == [2160, 3840] and c['candidates'] == []
    # 4K가 생겼으니 초안·시작 그림·1080p 중간 파일은 지워짐
    assert sorted(p.name for p in folder.iterdir()) == ['sr4k.mp4', 'sr4k_thumb.jpg']
    assert not any((tmp_path/'comfy'/'input').glob('suno-aimv-*'))    # ComfyUI 입력 사본도 남기지 않음
    assert client.post(f'/api/tracks/t/aimv/clips/{first}/confirm', json={'candidate': a['id']}).status_code == 400


def test_edit_marks_prompt_stale_and_edited_prompt_is_kept(client, mv):
    cs = client.post('/api/tracks/t/aimv/import').json()['aimv']['clips']
    cid = cs[2]['id']
    t = client.patch(f'/api/tracks/t/aimv/clips/{cid}', json={'prompt': 'My own motion prompt.'}).json()
    c = t['aimv']['clips'][2]
    assert c['prompt_edited'] and not c['prompt_stale']
    j = client.post('/api/tracks/t/aimv/generate', json={'clips': [cid]}).json()
    assert wait(client, j['id'])['status'] == 'done'
    assert not mv['claude'] and mv['graphs'][-1]['5508']['inputs']['value'].startswith('My own motion prompt.')
    t = client.patch(f'/api/tracks/t/aimv/clips/{cid}', json={'desc_ko': '구름이 흘러간다'}).json()
    assert t['aimv']['clips'][2]['prompt_stale'] and not t['aimv']['clips'][2]['prompt_edited']
    j = client.post('/api/tracks/t/aimv/prompt', json={'clips': [cid]}).json()
    assert wait(client, j['id'])['status'] == 'done'
    assert '구름이 흘러간다' in mv['claude'][-1] and clips(client)[2]['prompt'].startswith('Curtains')


def test_model_switch_and_gpu_is_shared_safely(monkeypatch):
    freed = []
    monkeypatch.setattr(comfy, '_request', lambda *a, **k: freed.append(a[0]) or {})
    monkeypatch.setitem(comfy.LOADED, 'model', 'qwen')
    comfy.use('qwen')
    assert not freed
    comfy.use('ltx')
    assert freed == ['/free'] and comfy.LOADED['model'] == 'ltx'
    comfy.use('ltx')
    assert freed == ['/free']
    # AI 영상이 GPU를 잡고 있으면 그림 생성은 기다리지 않고 바로 알린다
    comfy.GPU.acquire()
    try:
        with pytest.raises(comfy.ComfyError, match='AI 영상'):
            comfy.generate('x', 64, 64, 1)
    finally:
        comfy.GPU.release()

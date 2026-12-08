"""AI 이미지: Claude SVG 엔진과 ComfyUI(Qwen Image 2.1) 엔진 (Claude·ComfyUI는 가짜로 대체, 격리된 데이터)."""
import io
import json

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from webstudio import ai_image, comfy, store
from webstudio.server import app
from test_webstudio import wait


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    monkeypatch.setattr(store, 'DB', tmp_path/'workspace.json')
    monkeypatch.setattr(store, 'STATE', {'tracks': {}, 'jobs': {}})
    with TestClient(app, headers={'X-Studio-Request': '1'}) as c:
        yield c


SRT = '1\n00:00:01,000 --> 00:00:03,000\n바다 위로 노을이 진다\n\n2\n00:00:03,000 --> 00:00:05,000\n바다 위로 노을이 진다\n'
SVG = ('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 1080 1920" onload="x()">'
       '<script>alert(1)</script><defs><linearGradient id="g"><stop offset="0" stop-color="#f90"/></linearGradient></defs>'
       '<rect width="1080" height="1920" fill="url(#g)"/><text x="10" y="10">제목</text>'
       '<image href="http://evil/x.png"/><use xlink:href="#g"/><use href="http://evil/#a"/>'
       '<circle r="5" style="fill:url(http://evil/p)"/><style>@import url(http://evil/a.css);</style></svg>')


def add(stage=3, **values):
    store.STATE['tracks']['t'] = {**dict(id='t', name='노을 바다', created=store.now(), updated=store.now(),
                                         analysis={'duration': 10}, master='tracks/t/m.wav', stage=stage,
                                         settings={}, outputs=[], srt=SRT, lyrics=''), **values}
    (store.DATA/'tracks/t').mkdir(parents=True, exist_ok=True)
    store.save()


@pytest.fixture
def claude(monkeypatch):
    requests = []
    monkeypatch.setattr(ai_image, 'claude_bin', lambda: 'claude')
    def fake(request, folder, cancel=None, timeout=240):
        requests.append(request)
        return '여기 그림입니다\n```svg\n' + SVG + '\n```'
    monkeypatch.setattr(ai_image, 'ask_claude', fake)
    return requests


@pytest.fixture
def fakes(monkeypatch):
    calls = {'prompts': [], 'requests': [], 'free': 0}
    monkeypatch.setattr(ai_image, 'COMFY_ENABLED', True)
    monkeypatch.setattr(comfy, 'model_installed', lambda: True)
    monkeypatch.setattr(comfy, 'running', lambda: True)   # ComfyUI 가동 중
    monkeypatch.setattr(comfy, 'free', lambda: calls.__setitem__('free', calls['free']+1))
    def generate(prompt, width, height, seed, cancel=None, timeout=900, negative='', reference=None, edit=False, characters=()):
        calls['prompts'].append((prompt, width, height))
        calls.setdefault('details', []).append({'negative': negative, 'reference': reference})
        buffer = io.BytesIO()
        Image.new('RGB', (width, height), (30, 90, 160)).save(buffer, 'PNG')
        return buffer.getvalue()
    monkeypatch.setattr(comfy, 'generate', generate)
    def ask(request, folder, cancel=None, timeout=240):
        calls['requests'].append(request)
        return json.dumps({'mood_ko': 'm', 'scenes': [{'summary_ko': 's', 'prompt': 'sunset, no text'}]})
    monkeypatch.setattr(ai_image, 'ask_claude', ask)
    return calls


# ---------- 공통 ----------

def test_lyrics_and_requests():
    track = {'name': '노을 바다', 'srt': SRT}
    assert ai_image.lyric_text(track) == '바다 위로 노을이 진다'
    svg = ai_image.build_svg_request(track, 'papercut', '사람 뒷모습만', '9:16', (1080, 1920), None, 1, 3)
    assert 'viewBox="0 0 1080 1920"' in svg and '3개 중 2번째' in svg and '<text>' in svg and 'paper-cut' in svg
    assert '사람 뒷모습만' in svg and '노을이 진다' in svg
    qwen = ai_image.build_request(track, 'anime', '', 3, '9:16', None)
    assert '후보 3개' in qwen and 'Qwen Image' in qwen and 'hand-painted anime' in qwen


def test_spec_to_prompt_splits_avoid_into_negative():
    spec = 'Use case: illustration-story\nPrimary request: a harbor at dawn\nSubject: a girl\nAvoid: any text, logos'
    prompt, negative = ai_image.spec_to_prompt(spec)
    assert prompt.startswith('a harbor at dawn. a girl. the lower part') and negative.startswith('any text, logos, ') and 'watermark' in negative
    plain, _ = ai_image.spec_to_prompt('A quiet harbor at dawn: soft light.')
    assert plain == 'A quiet harbor at dawn: soft light.'
    # Qwen은 글자를 잘 그리므로 자막·글자 관련 구절은 긍정 프롬프트에서 뺀다
    texty, _ = ai_image.spec_to_prompt('Asset type: video image; subtitles sit at the bottom\n'
                                       'Composition/framing: wide shot; keep the bottom calm for subtitles\n'
                                       'Constraints: no text of any kind')
    assert 'subtitle' not in texty and 'text' not in texty and texty.startswith('wide shot.')
    assert ai_image.spec_to_prompt('A girl walks home. No text or watermark. Soft light.')[0] == 'A girl walks home. Soft light.'


def test_sanitize_svg_removes_scripts_text_and_external_refs():
    clean = ai_image.sanitize_svg('설명 ```svg\n' + SVG + '\n```', (1080, 1920))
    for bad in ('script', 'alert', 'onload', '<text', '제목', 'evil', '@import', '<image'):
        assert bad not in clean, bad
    assert 'url(#g)' in clean and 'href="#g"' in clean
    assert 'width="1080"' in clean and 'height="1920"' in clean and 'linearGradient' in clean
    for broken in ('no svg here', '<svg xmlns="http://www.w3.org/2000/svg"><rect></svg>',
                   '<svg xmlns="http://www.w3.org/2000/svg"><!DOCTYPE x></svg>'):
        with pytest.raises(ValueError):
            ai_image.sanitize_svg(broken, (10, 10))
    # SVG 앞의 DOCTYPE·ENTITY 선언은 잘라 낸다(엔티티 확장 공격 방지)
    outside = ai_image.sanitize_svg('<!DOCTYPE svg [<!ENTITY a "b">]><svg xmlns="http://www.w3.org/2000/svg"></svg>', (10, 10))
    assert 'ENTITY' not in outside and 'DOCTYPE' not in outside


# ---------- Codex 엔진 (기본) ----------

@pytest.fixture
def codex(monkeypatch):
    calls = []
    monkeypatch.setattr(ai_image, 'codex_bin', lambda: 'codex.cmd')
    def fake(command, request, folder, cancel=None, timeout=420, name='CLI'):
        calls.append((command, request))
        filename = next(line.split(' 이름으로')[0].split('폴더에 ')[-1] for line in request.splitlines() if '이름으로 복사' in line)
        Image.new('RGB', (900, 1600), (200, 120, 60)).save(folder/filename)
        spec_file = ai_image.prompt_spec_file(filename)
        if spec_file in request:   # 2단계: Codex가 명세 파일을 남긴다
            (folder/spec_file).write_text('Use case: illustration-story\nSubject: a lone figure at dusk', encoding='utf-8-sig')  # BOM 포함
        return 'codex-1.png'
    monkeypatch.setattr(ai_image, 'run_cli', fake)
    return calls


def test_codex_engine_is_default_and_saves_jpg_candidates(client, codex, monkeypatch):
    add(ai_reference='tracks/t/ref.jpg')
    Image.new('RGB', (50, 50), 'red').save(store.DATA/'tracks/t/ref.jpg')
    read = []
    monkeypatch.setattr(ai_image, 'ask_claude', lambda request, folder, cancel=None, timeout=240: read.append(request) or 'soft pastel watercolor washes with grainy paper texture')
    r = client.post('/api/tracks/t/ai-images', json={'target': 'shorts_image', 'style': 'anime', 'count': 2})
    assert r.status_code == 200, r.text
    assert wait(client, r.json()['id'])['status'] == 'done'
    track = client.get('/api/workspace').json()['tracks']['t']
    assert [c['engine'] for c in track['ai_images']] == ['codex', 'codex']
    first = track['ai_images'][0]
    assert first['size'] == [900, 1600] and first['file'].endswith('.jpg')
    command, request = codex[0]
    assert command[:2] == ['codex.cmd', 'exec'] and '-s' in command and 'workspace-write' in command
    assert '-i' not in command and command[-1] == '-'                 # 참고 이미지는 첨부하지 않고(인물·구도 복제 방지), 지시문은 표준 입력
    assert 'soft pastel watercolor washes' in request and len(read) == 1   # 화풍만 글로(그림마다 한 번 읽고 저장)
    assert command[command.index('-m')+1] == 'gpt-6.1-terra'          # 사용자 지정: GPT-6.1 Terra, high
    assert 'model_reasoning_effort=high' in command
    assert 'image_gen' in request and '바다 위로 노을이 진다' in request
    # 참고 이미지가 있으면 고른 화풍(anime) 대신 참고 이미지의 화풍을 따른다
    assert 'hand-painted anime' not in request
    for line in ('Use case: illustration-story', 'Asset type: vertical 9:16 YouTube Shorts', 'Style/medium: match this reference art style (style only, none of its content): soft pastel',
                 'Materials/textures:', 'Avoid: any text', 'lower 35%', 'codex-1.prompt.txt'):
        assert line in request, line
    assert 'Image 1' not in request
    assert first['prompt'].startswith('Use case: illustration-story')        # Codex가 쓴 명세 저장
    assert not list((store.DATA/'tracks/t/renders').rglob('codex-*.png'))   # 원본 PNG는 JPG로 바꾼 뒤 정리
    applied = client.post(f"/api/tracks/t/ai-images/{first['id']}/apply").json()
    assert applied['target'] == 'shorts_image' and store.path(applied['track']['shorts_image']).is_file()


def test_codex_redraws_from_edited_spec_verbatim(client, codex):
    add()
    spec = 'Use case: illustration-story\nLighting/mood: moonlit night, calm'
    r = client.post('/api/tracks/t/ai-images', json={'target': 'shorts_image', 'style': 'oil', 'count': 4, 'spec': spec})
    assert wait(client, r.json()['id'])['status'] == 'done'
    track = client.get('/api/workspace').json()['tracks']['t']
    assert len(track['ai_images']) == 1 and track['ai_images'][0]['prompt'] == spec   # 명세로 다시 그리면 1장
    request = codex[0][1]
    assert '바꾸거나 덧붙이지 말고' in request and 'moonlit night' in request and '바다 위로' not in request


def test_i2mv_scene_uses_korean_description_not_lyrics(client, codex):
    add()
    missing = client.post('/api/tracks/t/ai-images', json={'target': 'i2mv_scene', 'style': 'watercolor'})
    assert missing.status_code == 400 and '한글' in missing.json()['detail']
    desc = '비 오는 밤 카페 창가에 앉은 사람의 뒷모습'
    r = client.post('/api/tracks/t/ai-images', json={'target': 'i2mv_scene', 'style': 'cinematic', 'count': 1, 'description': desc})
    assert r.status_code == 200, r.text
    assert wait(client, r.json()['id'])['status'] == 'done'
    request = codex[0][1]
    assert desc in request and '바다 위로 노을이 진다' not in request          # 가사는 쓰지 않음
    assert 'music-video scene image' in request and 'Style/medium: cinematic film still' in request
    item = client.get('/api/workspace').json()['tracks']['t']['ai_images'][0]
    assert item['target'] == 'i2mv_scene' and item['summary'] == desc
    applied = client.post(f"/api/tracks/t/ai-images/{item['id']}/apply").json()
    assert applied['target'] == 'i2mv_scene' and applied['url'].endswith(applied['asset'])
    assert applied['asset'] in store.STATE['tracks']['t']['i2mv_assets']
    assert client.get(applied['url']).status_code == 200
    assert 'shorts_image' not in store.STATE['tracks']['t']                   # 다른 이미지는 건드리지 않음


def test_codex_failure_is_reported(client, monkeypatch):
    monkeypatch.setattr(ai_image, 'codex_bin', lambda: 'codex.cmd')
    monkeypatch.setattr(ai_image, 'run_cli', lambda *a, **k: 'no file')
    add()
    r = client.post('/api/tracks/t/ai-images', json={'target': 'playlist_image', 'count': 1})
    job = wait(client, r.json()['id'])
    assert job['status'] == 'failed' and '그림 파일' in job['message']


# ---------- Claude 엔진 (SVG, 화면에서는 숨김) ----------

def test_claude_engine_draws_svg_candidates(client, claude):
    add()
    r = client.post('/api/tracks/t/ai-images', json={'engine': 'claude', 'target': 'shorts_image', 'style': 'flat', 'count': 2})
    assert r.status_code == 200, r.text
    assert wait(client, r.json()['id'])['status'] == 'done'
    track = client.get('/api/workspace').json()['tracks']['t']
    assert len(track['ai_images']) == 2 and len(claude) == 2
    first = track['ai_images'][0]
    assert first['engine'] == 'claude' and first['size'] == [1080, 1920] and first['file'].endswith('.svg')
    served = client.get(f"/api/tracks/t/ai-images/{first['id']}")
    assert served.headers['content-type'].startswith('image/svg+xml') and b'script' not in served.content
    assert "script-src 'self'" in served.headers['content-security-policy']
    assert client.post(f"/api/tracks/t/ai-images/{first['id']}/apply").status_code == 400  # 화면에서 변환해 적용


def test_claude_engine_album_cover_square_and_style_check(client, claude):
    add()
    r = client.post('/api/tracks/t/ai-images', json={'engine': 'claude', 'target': 'album_cover', 'style': 'retro', 'count': 1})
    assert wait(client, r.json()['id'])['status'] == 'done'
    assert client.get('/api/workspace').json()['tracks']['t']['ai_images'][0]['size'] == [1080, 1080]
    bad = client.post('/api/tracks/t/ai-images', json={'engine': 'claude', 'target': 'album_cover', 'style': 'watercolor'})
    assert bad.status_code == 400 and '화풍' in bad.json()['detail']


# ---------- ComfyUI 엔진 ----------

def test_comfy_engine_can_be_switched_off_and_never_contacted(client, claude, monkeypatch):
    monkeypatch.setattr(ai_image, 'COMFY_ENABLED', False)
    def boom(*a, **k):
        raise AssertionError('ComfyUI must not be contacted while switched off')
    monkeypatch.setattr(comfy, 'running', boom)
    monkeypatch.setattr(comfy, 'status', boom)
    add()
    status = client.get('/api/ai-image/status').json()
    assert status['comfy_enabled'] is False and 'comfy' not in status and status['claude'] is True
    r = client.post('/api/tracks/t/ai-images', json={'engine': 'comfy', 'target': 'shorts_image', 'style': 'watercolor'})
    assert r.status_code == 400 and '꺼져' in r.json()['detail']
    assert not store.STATE['jobs']


def test_qwen_workflow_follows_user_workflow_file(tmp_path):
    """사용자가 ComfyUI에서 시험한 워크플로(서브그래프 포함)에서 모델·시그마·CFG를 읽어 같은 그래프를 만든다."""
    sub = {'id': 'sg', 'inputs': [{'name': n} for n in ('prompt', 'switch', 'thinking', 'max_length', 'negative_prompt', 'width',
                                                         'height', 'scheduler', 'seed', 'unet_name', 'clip_name', 'vae_name',
                                                         'clip_name_1', 'device', 'dtype_1')],
           'nodes': [{'type': 'ManualSigmas', 'widgets_values': ['1.0, 0.5, 0']}, {'type': 'CFGGuider', 'widgets_values': [1.5]},
                     {'type': 'UNETLoader', 'widgets_values': ['old.safetensors', 'default']},
                     {'type': 'CLIPLoader', 'widgets_values': ['enc.safetensors', 'qwen_image', 'default']},
                     {'type': 'TextEncodeQwenImage21', 'widgets_values': ['', '', 768]}]}
    workflow = {'nodes': [{'type': 'sg', 'widgets_values': ['p', False, False, 4096, '', 1024, 1024, 'euler', 1, 'turbo.safetensors',
                                                            'enc.safetensors', 'vae.safetensors', 'pe.safetensors', 'auto', 'default']}],
                'definitions': {'subgraphs': [sub]}}
    path = tmp_path/'wf.json'
    path.write_text(json.dumps(workflow), encoding='utf-8')
    values = comfy.settings(path)
    assert (values['unet'], values['clip'], values['vae'], values['clip_type']) == ('turbo.safetensors', 'enc.safetensors', 'vae.safetensors', 'qwen_image')
    assert values['sigmas'] == '1.0, 0.5, 0' and values['cfg'] == 1.5 and values['resolution'] == 768
    graph = comfy.qwen_workflow('a harbor', 1600, 896, 7, 'text', None, values)
    assert graph['latent']['inputs'] == {'width': 1600, 'height': 896, 'batch_size': 1}
    assert graph['encode']['inputs']['prompt'] == 'a harbor' and 'reference' not in graph
    assert graph['sample']['class_type'] == 'SamplerCustomAdvanced' and graph['noise']['inputs']['noise_seed'] == 7
    with_ref = comfy.qwen_workflow('a harbor', 1600, 896, 7, '', 'suno-ref.png', values)
    assert with_ref['encode']['inputs']['images.image_1'] == ['reference', 0] and with_ref['encode']['inputs']['vae'] == ['vae', 0]
    assert with_ref['encode']['inputs']['prompt'].startswith('Image 1 is only a style reference')


def test_comfy_engine_when_unlocked(client, fakes):
    add()
    r = client.post('/api/tracks/t/ai-images', json={'engine': 'comfy', 'target': 'shorts_image', 'style': 'watercolor', 'count': 2})
    assert r.status_code == 200, r.text
    assert wait(client, r.json()['id'])['status'] == 'done'
    track = client.get('/api/workspace').json()['tracks']['t']
    assert len(track['ai_images']) == 2 and fakes['free'] == 1
    assert {p[1:] for p in fakes['prompts']} == {(896, 1600)}                      # 9:16 쇼츠 · Qwen 크기
    assert {c['engine'] for c in track['ai_images']} == {'comfy'}
    assert 'watermark' in fakes['details'][0]['negative'] and 'Qwen Image' in fakes['requests'][0]
    first = track['ai_images'][0]
    applied = client.post(f"/api/tracks/t/ai-images/{first['id']}/apply").json()
    assert applied['target'] == 'shorts_image' and store.path(applied['track']['shorts_image']).is_file()
    left = client.delete(f"/api/tracks/t/ai-images/{first['id']}").json()
    assert len(left['ai_images']) == 1


def test_requires_video_step(client, claude):
    add(stage=2)
    r = client.post('/api/tracks/t/ai-images', json={'target': 'shorts_image'})
    assert r.status_code == 400 and '가사·자막' in r.json()['detail']
    assert client.post('/api/tracks/t/ai-images', json={'target': 'image'}).status_code == 422


def test_comfy_i2mv_scene_from_korean_description_with_reference(client, fakes):
    add(ai_reference='tracks/t/ref.jpg', ai_reference_style='photo_instant')   # 화풍 예시에서 불러온 참고 이미지
    Image.new('RGB', (50, 50), 'red').save(store.DATA/'tracks/t/ref.jpg')
    r = client.post('/api/tracks/t/ai-images', json={'engine': 'comfy', 'target': 'i2mv_scene', 'style': 'watercolor',
                                                      'description': '비 오는 밤 카페 창가', 'count': 1})
    assert r.status_code == 200, r.text
    assert wait(client, r.json()['id'])['status'] == 'done'
    assert '비 오는 밤 카페 창가' in fakes['requests'][0] and '가사' not in fakes['requests'][0].split('규칙')[0]
    assert fakes['details'][0]['reference'] is None                             # 참고 그림은 넘기지 않는다(인물이 따라 나옴) · 화풍은 글로만
    assert ai_image.STYLE_TABLE['photo_instant'][3] in fakes['requests'][0]       # 화풍 예시의 화풍 글을 쓴다
    track = client.get('/api/workspace').json()['tracks']['t']
    assert track['ai_images'][0]['engine'] == 'comfy' and track['ai_images'][0]['size'] == [896, 1600]   # i2mv 기본 화면이 9:16


def test_engine_follows_comfy_state_and_start_stop_routes(client, fakes, codex, monkeypatch):
    """ComfyUI 가동 중이면 ComfyUI만, 꺼져 있으면 Codex만. 가동·종료는 버튼(API)으로 한다."""
    add()
    r = client.post('/api/tracks/t/ai-images', json={'engine': 'codex', 'target': 'shorts_image', 'style': 'watercolor'})
    assert r.status_code == 400 and 'Codex 생성은 꺼져' in r.json()['detail']          # 가동 중 → Codex 막힘
    assert client.get('/api/workspace').json()['comfy']['state'] == 'running'
    monkeypatch.setattr(comfy, 'running', lambda: False)
    comfy._cache['at'] = 0.0
    r = client.post('/api/tracks/t/ai-images', json={'engine': 'comfy', 'target': 'shorts_image', 'style': 'watercolor'})
    assert r.status_code == 400 and 'ComfyUI 서버가 꺼져' in r.json()['detail']          # 꺼짐 → ComfyUI 막힘
    calls = []
    monkeypatch.setattr(comfy, 'start', lambda: calls.append('start'))
    monkeypatch.setattr(comfy, 'stop', lambda: calls.append('stop'))
    assert client.post('/api/comfy/start').status_code == 200
    store.STATE['jobs']['j'] = dict(id='j', track_id='t', name='x', kind='i2mv_auto', status='running', created=store.now())
    r = client.post('/api/comfy/stop')
    assert r.status_code == 400 and '진행 중' in r.json()['detail']                      # 그리는 중에는 끌 수 없음
    store.STATE['jobs']['j']['status'] = 'done'
    assert client.post('/api/comfy/stop').status_code == 200 and calls == ['start', 'stop']


def test_comfy_state_phases(monkeypatch):
    monkeypatch.setitem(comfy._phase, 'name', 'starting')
    monkeypatch.setitem(comfy._phase, 'since', __import__('time').monotonic())
    assert comfy.state()['state'] == 'starting'
    monkeypatch.setattr(comfy, 'running', lambda: True)
    comfy._cache['at'] = 0.0
    assert comfy.state()['state'] == 'running'                                        # 응답하면 가동 중
    monkeypatch.setitem(comfy._phase, 'name', 'stopping')
    monkeypatch.setitem(comfy._phase, 'since', __import__('time').monotonic())
    assert comfy.state()['state'] == 'stopping'
    monkeypatch.setattr(comfy, 'running', lambda: False)
    comfy._cache['at'] = 0.0
    assert comfy.state()['state'] == 'stopped'


def test_comfy_launch_failure_is_reported_quickly(monkeypatch, tmp_path):
    """가동 직후 실행기가 바로 꺼지면 4분을 기다리지 않고 실패를 알린다."""
    monkeypatch.setattr(comfy, 'ROOT', tmp_path)
    (tmp_path/'logs').mkdir()
    (tmp_path/'logs'/'suno-studio-launch.log').write_text('\x1b[31mRuntimeError: CUDA out of memory\x1b[0m\n', encoding='utf-8')
    monkeypatch.setitem(comfy._phase, 'name', 'starting')
    monkeypatch.setitem(comfy._phase, 'since', __import__('time').monotonic())
    monkeypatch.setitem(comfy._phase, 'pid', 4242)
    monkeypatch.setattr(comfy, 'process_alive', lambda pid: True)
    assert comfy.state()['state'] == 'starting'                                       # 실행기가 살아 있으면 계속 대기
    monkeypatch.setattr(comfy, 'process_alive', lambda pid: False)
    result = comfy.state()
    assert result['state'] == 'stopped' and '시작되자마자 종료' in result['error'] and 'CUDA out of memory' in result['error']
    assert '\x1b' not in result['error']


def test_comfy_start_blocked_while_codex_is_drawing(client, monkeypatch):
    add()
    monkeypatch.setattr(comfy, 'model_installed', lambda: True)
    monkeypatch.setattr(comfy, 'start', lambda: (_ for _ in ()).throw(AssertionError('must not start')))
    store.STATE['jobs']['j'] = dict(id='j', track_id='t', name='x', kind='ai_image', status='running', created=store.now())
    r = client.post('/api/comfy/start')
    assert r.status_code == 400 and 'Codex로 그리는 작업' in r.json()['detail']


def test_photo_styles_add_film_quality_and_focus(client, codex):
    """실사: 필름 스타일 + 품질 문구 + 인물/배경 중심. 참고 이미지가 있으면 화풍 대신 참고 이미지를 따른다."""
    add()
    r = client.post('/api/tracks/t/ai-images', json={'target': 'playlist_image', 'style': 'photo_portra', 'focus': 'person', 'count': 1})
    assert r.status_code == 200, r.text
    assert wait(client, r.json()['id'])['status'] == 'done'
    request = codex[0][1]
    for line in ('Kodak Portra 400', 'photorealistic', 'realistic hands', 'person-focused framing', '85mm portrait lens'):
        assert line in request, line
    assert ai_image.look('anime_90s', 'person')['framing'] == ''                     # 애니·일러스트는 촬영 중심 없음
    assert 'environment-focused' in ai_image.look('photo_bw', 'scene')['framing']
    assert ai_image.look('cinematic')['label'] == '시네마틱 35mm'                      # 예전 이름도 읽는다
    ref = ai_image.look('photo_portra', 'scene', reference=True)
    assert 'Reference style' in ref['medium'] and 'Portra' not in ref['medium'] and 'Image 1' not in ref['medium']
    assert 'grainy film' in ai_image.look('photo_portra', 'scene', reference='grainy film')['medium']
    assert client.post('/api/tracks/t/ai-images', json={'target': 'shorts_image', 'style': 'nope'}).status_code == 400


def test_style_catalog_and_sample_as_reference(client, monkeypatch, tmp_path):
    add()
    monkeypatch.setattr(ai_image, 'SAMPLES', tmp_path)
    Image.new('RGB', (64, 36), 'orange').save(tmp_path/'anime_tv.jpg')
    status = client.get('/api/ai-image/status').json()
    groups = {g['key']: g for g in status['style_groups']}
    assert list(groups) == ['photo', 'anime', 'illust'] and [len(g['styles']) for g in groups.values()] == [6, 6, 5]
    tv = next(x for x in groups['anime']['styles'] if x['key'] == 'anime_tv')
    assert tv['sample'] == '/style-samples/anime_tv.jpg' and status['focus'] == {'person': '인물 중심', 'scene': '배경 중심'}
    assert client.post('/api/tracks/t/ai-reference/sample', json={'style': 'photo_bw'}).status_code == 400   # 예시 없음
    t = client.post('/api/tracks/t/ai-reference/sample', json={'style': 'anime_tv'}).json()
    assert t['ai_reference_style'] == 'anime_tv' and store.path(t['ai_reference']).is_file()
    t = client.delete('/api/tracks/t/ai-reference').json()
    assert not t.get('ai_reference') and not t.get('ai_reference_style')

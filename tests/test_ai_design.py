"""쇼츠·플레이리스트·리릭 AI 이미지: 장면 설명 → 프롬프트 → 참고 이미지(베이스·사람·소품) → 그리기 → 수정 요청.
(Claude·Codex·ComfyUI는 가짜, 격리된 데이터)"""
import io
import json

from PIL import Image

from webstudio import ai_image, comfy, store
from test_i2mv_plan import ai, client, qwen, track   # noqa: F401  (픽스처 재사용)
from test_webstudio import wait

FIELDS = {'primary': 'A rainy alley at dusk with glowing street lamps', 'scene': 'narrow alley after rain, dusk',
          'subject': 'a small figure with an umbrella walking away', 'details': 'wet cobblestones, reflections',
          'composition': 'low angle, figure in the lower third', 'camera': '35mm, shallow depth of field',
          'lighting': 'warm lamps against blue dusk', 'palette': 'teal, amber, slate, cream', 'mood': 'lonely but warm'}


def png():
    buffer = io.BytesIO()
    Image.new('RGB', (64, 48), (200, 80, 40)).save(buffer, 'PNG')
    return buffer.getvalue()


def claude_answers(monkeypatch, scene_ko=''):
    asked = []
    def ask(request, folder, cancel=None, timeout=240):
        asked.append(request)
        if '수정 요청' in request and '현재 명세' in request:
            return 'Use case: illustration-story\nPrimary request: darker\nSubject: revised subject'
        return json.dumps({'scene_ko': scene_ko, **FIELDS}, ensure_ascii=False)
    monkeypatch.setattr(ai_image, 'ask_claude', ask)
    return asked


def test_write_prompt_from_lyrics_then_draw_with_comfy(client, ai, qwen, monkeypatch):
    asked = claude_answers(monkeypatch, scene_ko='비 갠 골목의 저녁')
    r = client.post('/api/tracks/t/ai-design/shorts_image/prompt', json={'style': 'watercolor'})
    assert r.status_code == 200, r.text
    assert wait(client, r.json()['id'])['status'] == 'done'
    d = track(client)['ai_designs']['shorts_image']
    assert '가사' in asked[-1] and '바다 마을에 아침이 와' in asked[-1]   # 설명이 비어 있으면 가사로 장면을 제안
    assert d['scene_ko'] == '비 갠 골목의 저녁' and 'rainy alley' in d['spec'] and not d['spec_stale']
    assert 'Frame: Vertical 9:16 frame' in d['spec'] and '\nNegative: text' in d['spec']
    r = client.post('/api/tracks/t/ai-images', json={'engine': 'comfy', 'target': 'shorts_image', 'style': 'watercolor',
                                                     'count': 2, 'design': True})
    assert r.status_code == 200, r.text
    assert wait(client, r.json()['id'])['status'] == 'done'
    images = track(client)['ai_images']
    assert len(images) == 2 and all(c['design'] and c['target'] == 'shorts_image' and c['engine'] == 'comfy' for c in images)
    assert qwen['prompts'][-1]['size'] == (896, 1600) and qwen['prompts'][-1]['edit'] is False
    assert qwen['free'] >= 1


def test_scene_edit_rewrites_prompt_and_refs_go_to_the_engine(client, ai, qwen, monkeypatch):
    asked = claude_answers(monkeypatch)
    t = client.patch('/api/tracks/t/ai-design/album_cover', json={'scene_ko': '창가의 고양이와 빨간 우산'}).json()
    assert t['ai_designs']['album_cover']['scene_ko'] == '창가의 고양이와 빨간 우산'
    # 베이스 그림과 소품을 등록
    r = client.post('/api/tracks/t/ai-design/album_cover/base', files={'file': ('base.png', png(), 'image/png')})
    assert r.status_code == 200, r.text
    base = r.json()['ai_designs']['album_cover']['base']
    assert store.path(base).is_file() and client.get('/api/tracks/t/ai-design/album_cover/base').status_code == 200
    item = client.post('/api/characters', data={'name': '빨간 우산', 'kind': 'prop'},
                       files={'file': ('u.png', png(), 'image/png')}).json()
    t = client.patch('/api/tracks/t/ai-design/album_cover', json={'characters': [item['id']]}).json()
    assert t['ai_designs']['album_cover']['characters'] == [item['id']]
    assert client.patch('/api/tracks/t/ai-design/album_cover', json={'characters': ['nope']}).status_code == 400
    # 프롬프트 없이 바로 그리기: Claude가 설명으로 먼저 쓰고, 베이스를 바탕으로 소품 그림을 함께 넘긴다
    r = client.post('/api/tracks/t/ai-images', json={'engine': 'comfy', 'target': 'album_cover', 'style': 'watercolor',
                                                     'count': 1, 'design': True})
    assert wait(client, r.json()['id'])['status'] == 'done'
    assert '창가의 고양이와 빨간 우산' in asked[-1] and '빨간 우산(소품)' in asked[-1]
    sent = qwen['prompts'][-1]
    assert sent['edit'] is True and str(sent['reference']).endswith('base.jpg') and len(sent['characters']) == 1
    assert sent['size'] == (1280, 1280) and 'Image 2 = prop "빨간 우산"' in sent['prompt']   # 베이스가 Image 1
    d = track(client)['ai_designs']['album_cover']
    assert d['scene_ko'] == '창가의 고양이와 빨간 우산' and 'Square 1:1 frame' in d['spec']
    # 설명을 고치면 다음 그리기 때 프롬프트를 새로 쓴다
    t = client.patch('/api/tracks/t/ai-design/album_cover', json={'scene_ko': '눈 오는 밤의 창가'}).json()
    assert t['ai_designs']['album_cover']['spec_stale'] is True
    n = len(asked)
    r = client.post('/api/tracks/t/ai-images', json={'engine': 'comfy', 'target': 'album_cover', 'style': 'watercolor',
                                                     'count': 1, 'design': True})
    assert wait(client, r.json()['id'])['status'] == 'done'
    assert len(asked) == n+1 and '눈 오는 밤의 창가' in asked[-1]
    assert track(client)['ai_designs']['album_cover']['spec_stale'] is False
    # 베이스 해제
    t = client.delete('/api/tracks/t/ai-design/album_cover/base').json()
    assert t['ai_designs']['album_cover']['base'] is None and not store.path(base).exists()


def test_edited_prompt_is_used_as_is_and_feedback_revises_candidate(client, ai, qwen, monkeypatch):
    asked = claude_answers(monkeypatch)
    spec = 'Use case: illustration-story\nPrimary request: my own prompt\nSubject: a lighthouse'
    t = client.patch('/api/tracks/t/ai-design/playlist_image', json={'spec': spec}).json()
    assert t['ai_designs']['playlist_image']['spec_edited'] is True
    r = client.post('/api/tracks/t/ai-images', json={'engine': 'comfy', 'target': 'playlist_image', 'style': 'watercolor',
                                                     'count': 1, 'design': True})
    assert wait(client, r.json()['id'])['status'] == 'done'
    assert not asked and 'my own prompt' in qwen['prompts'][-1]['prompt']     # Claude를 거치지 않음
    first = track(client)['ai_images'][0]
    r = client.post('/api/tracks/t/ai-images', json={'engine': 'comfy', 'target': 'playlist_image', 'style': 'watercolor',
                                                     'count': 3, 'design': True, 'feedback': '더 어둡게',
                                                     'from_candidate': first['id']})
    assert wait(client, r.json()['id'])['status'] == 'done'
    assert '더 어둡게' in asked[-1] and 'my own prompt' in asked[-1]
    images = track(client)['ai_images']
    assert len(images) == 2 and images[0]['summary'] == '수정: 더 어둡게' and 'revised subject' in images[0]['prompt']
    assert track(client)['ai_designs']['playlist_image']['spec'] == images[0]['prompt']


def test_codex_attaches_base_and_people(client, ai, monkeypatch):
    claude_answers(monkeypatch)
    client.post('/api/tracks/t/ai-design/lyric_background/base', files={'file': ('b.png', png(), 'image/png')})
    item = client.post('/api/characters', data={'name': '제나', 'kind': 'person'},
                       files={'file': ('p.png', png(), 'image/png')}).json()
    client.patch('/api/tracks/t/ai-design/lyric_background', json={'scene_ko': '바닷가 산책', 'characters': [item['id']]})
    r = client.post('/api/tracks/t/ai-images', json={'engine': 'codex', 'target': 'lyric_background', 'style': 'watercolor',
                                                     'count': 1, 'design': True})
    assert wait(client, r.json()['id'])['status'] == 'done', track(client)
    command, request = ai['codex'][-1]
    images = [command[i+1] for i, x in enumerate(command) if x == '-i']
    assert images[0].endswith('base.jpg') and len(images) == 2 and '베이스' in request and '제나' in request
    assert track(client)['ai_images'][0]['engine'] == 'codex'


def test_design_rules(client, ai):
    assert client.patch('/api/tracks/t/ai-design/i2mv_scene', json={'scene_ko': 'x'}).status_code == 404
    r = client.post('/api/tracks/t/ai-images', json={'engine': 'codex', 'target': 'i2mv_scene', 'design': True})
    assert r.status_code == 400
    store.STATE['tracks']['t']['stage'] = 2
    assert client.patch('/api/tracks/t/ai-design/shorts_image', json={'scene_ko': 'x'}).status_code == 400


def test_comfy_prompt_puts_reference_style_first_and_sends_the_picture(client, ai, qwen, monkeypatch):
    """참고 그림의 화풍: 글은 프롬프트 맨 앞, 그림은 '화풍만 참고'로 함께 넘긴다(베이스가 없을 때)."""
    style = 'Digital anime-style illustration with crisp ink-like linework and brush-grained shading.'
    spec = ('Use case: illustration-story\nPrimary request: a harbor at dusk\n'
            'Style/medium: match this reference art style (style only, none of its content): the reference style described in the Reference style line\n'
            'Camera/lens: 28mm wide, deep focus\nLighting/mood: lighting mood of that reference style; low warm sun\n'
            f'Reference style (copy only this style): {style}\nAvoid: clutter')
    prompt, negative = ai_image.comfy_prompt(spec, style)
    assert prompt.startswith('Digital anime-style') and 'Reference style line' not in prompt and 'of that reference style' not in prompt
    assert '28mm' not in prompt and negative.startswith('photograph, photorealistic')
    photo, neg = ai_image.comfy_prompt(spec, 'Warm 35mm film photograph, soft grain.')
    assert '28mm' in photo and not neg.startswith('photograph')
    assert ai_image.comfy_prompt(spec, None) == ai_image.spec_to_prompt(spec)
    # 곡의 화풍 참고 그림이 있으면 그림도 넘긴다
    claude_answers(monkeypatch)
    ref = store.folder('t')/'ref.jpg'
    Image.new('RGB', (64, 48), (10, 200, 10)).save(ref)
    store.STATE['tracks']['t']['ai_reference'] = store.relative(ref)
    monkeypatch.setattr(ai_image, 'reference_style', lambda *a, **k: style)
    client.patch('/api/tracks/t/ai-design/shorts_image', json={'scene_ko': '항구의 저녁'})
    r = client.post('/api/tracks/t/ai-images', json={'engine': 'comfy', 'target': 'shorts_image', 'style': 'watercolor',
                                                     'count': 1, 'design': True, 'use_reference': True})
    assert wait(client, r.json()['id'])['status'] == 'done'
    sent = qwen['prompts'][-1]
    assert sent['reference'] is None                     # 참고 그림은 넘기지 않는다(인물이 따라 나옴) · 화풍은 글로만
    assert 'Digital anime-style' in sent['prompt'].splitlines()[0]   # 화풍이 맨 앞 블록

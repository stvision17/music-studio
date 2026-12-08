"""이미지 프롬프트 규칙: 분류(실사·애니·일러스트) · 6블록 순서 · 첨부 그림 번호 · 반대 화풍 네거티브 · 참고 이미지 분류.
(Claude는 가짜, 격리된 데이터)"""
from PIL import Image

from webstudio import ai_image, prompt_rules as rules, store
from test_i2mv_plan import client   # noqa: F401

EN = {'primary': 'A seaside harbor village at dusk', 'scene': 'early autumn dusk, calm bay',
      'subject': 'low houses with dark tile roofs', 'details': 'pampas grass in the foreground',
      'composition': 'village in the middle band', 'camera': '28mm wide lens, high angle, deep focus',
      'lighting': 'low warm sun from the left', 'palette': 'apricot, rose, lavender', 'mood': 'quiet and uneasy'}


def test_block_order_and_group_rules():
    spec = rules.build('anime_film', 'anime', '9:16', EN, tone_en='warm dusk grade')
    labels = [line.split(':', 1)[0] for line in spec.splitlines()]
    assert labels == ['Style', 'Frame', 'Scene', 'Finish', 'Negative']
    f = rules.fields(spec)
    assert f['Style'].startswith('Anime background art, 2D hand-drawn anime illustration') and 'flat cel-shaded' in f['Style']
    assert f['Frame'].startswith('Vertical 9:16 frame, 896×1600')
    # 애니: 렌즈·심도 표현은 빠지고 각도는 남는다
    assert '28mm' not in spec and 'deep focus' not in spec and 'high angle' in f['Scene']
    assert 'zoom' not in spec.lower()                                   # i2MV 화면 움직임은 이미지 명세에 없음
    assert 'cel-shaded anime finish' in f['Finish'] and 'warm dusk grade' in f['Finish'] and f['Finish'].endswith('Anime style, 2D illustration.')
    assert 'photorealistic' in f['Negative'] and 'hyperrealistic' in f['Negative'] and 'bokeh' in f['Negative'] and 'people, person, figure' in f['Negative']
    photo = rules.fields(rules.build('photo_cinematic', 'photo', '16:9', EN))
    assert photo['Style'].startswith('Photorealistic photograph.') and '28mm' in photo['Scene']
    assert 'anime, cartoon' in photo['Negative'] and photo['Frame'].startswith('Horizontal 16:9 frame, 1600×896')
    illust = rules.fields(rules.build('watercolor', 'illust', '1:1', EN))
    assert illust['Style'].startswith('2D illustration, hand-made artwork.') and 'photograph' in illust['Negative'] and 'cel shading' not in illust['Negative']
    # 참고 이미지 화풍 글이 있으면 그 글이 화풍 블록에 들어간다
    ref = rules.fields(rules.build('watercolor', 'anime', '9:16', EN, style_text='Digital anime illustration with ink linework, shot on 35mm.'))
    assert ref['Style'].startswith('Anime background art') and 'ink linework' in ref['Style'] and '35mm' not in ref['Style']


def test_attached_images_and_comfy_order():
    spec = rules.build('anime_tv', 'anime', '16:9', EN)
    out = rules.attach(spec, base=True, names=[('제나', 'person'), ('빨간 우산', 'prop')])
    f = rules.fields(out)
    assert f['Attached images'].startswith('Image 1 = base picture') and 'Image 2 = person "제나"' in f['Attached images']
    assert 'Image 3 = prop "빨간 우산"' in f['Attached images']
    assert 'people, person, figure' not in f['Negative']                # 사람을 넘기면 '사람 없음'은 뺀다
    prompt, negative = rules.to_comfy(out)
    order = [prompt.index(x) for x in ('Anime background art', 'Horizontal 16:9', 'A seaside harbor', 'Image 2 = person', 'low warm sun')]
    assert order == sorted(order) and negative == f['Negative'] and 'Negative' not in prompt


def test_reference_class_auto_and_user(client, monkeypatch):
    ref = store.folder('t')/'ref.jpg'
    Image.new('RGB', (64, 48), (200, 120, 90)).save(ref)
    store.STATE['tracks']['t']['ai_reference'] = store.relative(ref)
    monkeypatch.setattr(ai_image, 'ask_claude', lambda *a, **k: 'CLASS: anime\nDigital anime-style illustration with crisp ink linework and soft cel shading.')
    text = ai_image.reference_style('t', ref, store.folder('t'))
    assert text.startswith('Digital anime-style') and 'CLASS' not in text
    t = client.get('/api/workspace').json()['tracks']['t']
    assert t['ai_reference_class']['auto'] == 'anime' and ai_image.group_for('t', 'photo_cinematic', True) == 'anime'
    assert ai_image.group_for('t', 'photo_cinematic', False) == 'photo'       # 참고 이미지를 안 쓰면 고른 화풍
    r = client.patch('/api/tracks/t/ai-reference/class', json={'group': 'illust'})
    assert r.status_code == 200 and ai_image.group_for('t', 'anime_tv', True) == 'illust'
    client.patch('/api/tracks/t/ai-reference/class', json={'group': 'auto'})
    assert ai_image.group_for('t', 'anime_tv', True) == 'anime'
    assert client.patch('/api/tracks/t/ai-reference/class', json={'group': 'cartoon'}).status_code == 422

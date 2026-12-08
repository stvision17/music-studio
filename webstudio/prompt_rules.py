"""이미지 프롬프트 작성 규칙(이미지_프롬프트_규칙.md). 씬 구성 컷 · 쇼츠·플레이리스트·리릭 AI 이미지가 함께 쓴다.

1) 화풍 분류: 실사(photo) · 애니(anime) · 일러스트(illust). 분류가 첫 문장, 시점 표현, 후보정, 네거티브를 정한다.
2) 6블록 순서: ① Style ② Frame(비율·해상도) ③ Scene(장면 묘사) ④ Attached images(첨부 그림 지정, 그릴 때 붙임)
   ⑤ Finish(빛·색·공통 색감·분류별 마감) ⑥ Negative(공통 + 분류의 반대 표현).
명세는 '항목: 값' 줄로 저장한다(Codex는 그대로 읽고, ComfyUI는 to_comfy로 문장 프롬프트·네거티브로 바꾼다).
화면 움직임(천천히 확대 등)은 영상에서만 쓰는 값이라 이미지 명세에 넣지 않는다.
"""
from __future__ import annotations

import re

GROUPS = ('photo', 'anime', 'illust')
GROUP_KO = {'photo': '실사', 'anime': '애니', 'illust': '일러스트'}
LEAD = {'photo': 'Photorealistic photograph.',
        'anime': 'Anime background art, 2D hand-drawn anime illustration in the style of a Japanese animated feature film.',
        'illust': '2D illustration, hand-made artwork.'}
# 분류의 그림 방식을 한 번 더 못 박는 문장(화풍 블록). Qwen은 묘사가 길면 사실적으로 기울어서 애니는 특히 강하게 쓴다.
GROUP_LOOK = {'photo': '',
              'anime': 'Crisp clean ink outlines, flat cel-shaded color areas with soft painted gradients, simplified shapes.',
              'illust': 'Visible hand-made medium and texture, not a photograph.'}
FINISH = {'photo': 'natural photographic finish',
          'anime': 'cel-shaded anime finish: clean line art, flat color blocks, painted anime backgrounds',
          'illust': 'hand-made painted finish'}
# 프롬프트 맨 끝에서 분류를 한 번 더 말한다(시험: 묘사는 그대로 두고 끝에 반복할 때 애니 느낌이 가장 잘 살았음)
RECAP = {'photo': 'Photorealistic photograph.', 'anime': 'Anime style, 2D illustration.', 'illust': '2D illustration, not a photo.'}
NEG_COMMON = ('text, letters, words, numbers, captions, subtitles, title, logo, signature, watermark, frame, border, '
              'real or famous people, distorted hands, deformed face, extra limbs, lowres, blurry, jpeg artifacts')
NEG_OPPOSITE = {'photo': 'anime, cartoon, illustration, drawing, painting, cel shading, line art, 3d render, cgi, plastic skin',
                'anime': ('photo, photograph, photorealistic, realistic, hyperrealistic, live action, 3d render, cgi, unreal engine, '
                          'octane render, film grain, lens blur, bokeh, depth of field'),
                'illust': 'photo, photograph, photorealistic, realistic, hyperrealistic, 3d render, cgi, unreal engine, glossy digital look'}
NEG_PEOPLE = 'people, person, figure'
FRAME = {'9:16': 'Vertical 9:16 frame', '16:9': 'Horizontal 16:9 frame', '1:1': 'Square 1:1 frame'}
LAYOUT = {'9:16': 'the lower 35% of the picture is simple and slightly darker',
          '16:9': 'the lower 25% of the picture is calm and simple',
          '1:1': 'a strong composition that reads well as a small thumbnail'}
PIXELS = {'9:16': (896, 1600), '16:9': (1600, 896), '1:1': (1280, 1280)}
LABELS = ('Style', 'Frame', 'Scene', 'Attached images', 'Finish', 'Negative')
# 애니·일러스트에서는 렌즈·심도·사진 표현을 쓰지 않는다(쓰면 사진처럼 그려진다)
LENS = re.compile(r'\b(\d{2,3}\s?mm|f/\d+(?:\.\d+)?|lens(?:es)?|depth of field|bokeh|shot on|focal length|dslr|telephoto|'
                  r'shallow focus|deep focus|soft focus background|film (?:still|grain|photo\w*|stock)|camera|photo\w*|cinematic still)\b', re.I)
PERSON = re.compile(r'\b(person|people|man|men|woman|women|girl|boy|child|children|figure|figures|couple|silhouette|someone)\b', re.I)


def group_of(style):
    from .ai_image import STYLE_TABLE, style_key
    return STYLE_TABLE[style_key(style)][0]


def viewpoint_field(group):
    """Claude가 채울 시점 항목 설명(JSON 키는 예전과 같은 camera)."""
    if group == 'photo':
        return 'lens and viewpoint: focal length (e.g. 24mm, 35mm, 85mm), camera height and angle, depth of field, 8-15 words'
    return ('viewpoint only: shot distance (wide view, medium shot, close-up) and angle (eye level, low angle, high angle); '
            'never use lens, mm, depth of field, bokeh, film, photo or camera words, 6-12 words')


def writing_rule(group):
    """Claude에게 주는 분류별 묘사 규칙 한 줄."""
    if group == 'photo':
        return f'이 영상의 화풍은 {GROUP_KO[group]}입니다. 실제 사진처럼 묘사하고, 렌즈(mm)·심도·카메라 높이를 써도 됩니다.'
    return (f'이 영상의 화풍은 {GROUP_KO[group]}입니다. 그림으로 묘사하고, 렌즈(mm)·심도·보케·필름·사진·카메라 같은 촬영 용어는 '
            '쓰지 않습니다. 시점은 거리(wide view, close-up)와 각도(low angle, high angle)로만 씁니다.')


def scrub(text, group):
    """애니·일러스트: 렌즈·사진 표현이 들어간 구절을 뺀다."""
    if group == 'photo' or not text:
        return (text or '').strip()
    kept = []
    for sentence in re.split(r'(?<=\.)\s+', text.strip()):
        clauses = [c.strip() for piece in sentence.rstrip('.').split(';') for c in piece.split(',')]
        clauses = [c for c in clauses if c and not LENS.search(c)]
        if clauses:
            kept.append(', '.join(clauses))
    return '. '.join(kept)


def style_line(style, group, style_text=None):
    """① 화풍: 분류 첫 문장 + 화풍 매체·질감(참고 이미지면 Claude가 읽은 화풍 설명)."""
    from .ai_image import STYLE_TABLE, PHOTO_QUALITY, style_key
    if style_text:
        body = scrub(style_text, group)
    else:
        _, _, _, medium, texture, _, _ = STYLE_TABLE[style_key(style)]
        body = f'{medium}, {texture}' + (f', {PHOTO_QUALITY}' if group == 'photo' else '')
    return ' '.join(x for x in (LEAD[group], body.strip().rstrip('.')+'.', GROUP_LOOK[group]) if x)


def build(style, group, aspect, en, tone_en='', style_text=None, focus='scene'):
    """Claude가 쓴 영어 항목(en)으로 6블록 명세를 만든다(첨부 그림 줄은 그릴 때 attach가 붙인다)."""
    from .ai_image import STYLE_TABLE, FOCUS, FOCUS_INTENT, style_key
    en = {k: scrub(str(v or ''), group) for k, v in (en or {}).items()}
    row = STYLE_TABLE[style_key(style)]
    w, h = PIXELS[aspect]
    composition = en.get('composition', '')
    if group == 'photo':   # 실사: 촬영 중심(인물/배경)의 렌즈 지시. 컷의 시점이 있으면 의도만
        intent = FOCUS_INTENT.get(focus, '') if en.get('camera') else FOCUS.get(focus, FOCUS['scene'])[1]
        composition = '; '.join(x for x in (intent, composition) if x)
    scene = '. '.join(x.strip().rstrip('.') for x in (en.get('primary'), en.get('scene'), en.get('subject'), en.get('details'),
                                                     composition, en.get('camera'), LAYOUT[aspect]) if x and x.strip())
    finish = '; '.join(x.strip().rstrip('.') for x in (
        '' if style_text else row[5], en.get('lighting'), en.get('mood'),
        '' if style_text else row[6], en.get('palette'),
        f'shared color grade across the video: {tone_en}' if tone_en else '',
        '' if style_text else row[4], FINISH[group]) if x and x.strip()) + f'. {RECAP[group]}'
    negative = f'{NEG_COMMON}, {NEG_OPPOSITE[group]}'
    if focus == 'scene' and not PERSON.search(scene):
        negative += f', {NEG_PEOPLE}'
    return '\n'.join([f'Style: {style_line(style, group, style_text)}',
                      f'Frame: {FRAME[aspect]}, {w}×{h}, high resolution, sharp detail.',
                      f'Scene: {scene}.', f'Finish: {finish}', f'Negative: {negative}'])


def is_rule_spec(spec):
    return bool(spec) and spec.lstrip().startswith('Style:') and '\nNegative:' in spec


def fields(spec):
    out = {}
    for line in (spec or '').splitlines():
        key, sep, value = line.partition(':')
        if sep and key.strip() in LABELS:
            out[key.strip()] = value.strip()
    return out


def attach(spec, base=False, names=()):
    """④ 첨부 그림 지정: 실제로 넘기는 순서대로 번호와 이름을 붙인다. 사람을 넘기면 '사람 없음' 네거티브는 뺀다."""
    if not is_rule_spec(spec):
        return spec
    items, n = [], 1
    if base:
        items.append('Image 1 = base picture: keep its composition, layout and main subject')
        n = 2
    for name, kind in names:
        if kind == 'person':
            items.append(f'Image {n} = person "{name}": match face, hairstyle, hair color and clothes only; pose and angle follow the scene')
        else:
            items.append(f'Image {n} = prop "{name}": match shape, color and material only')
        n += 1
    lines = [line for line in spec.splitlines() if not line.startswith('Attached images:')]
    if items:
        at = next(i for i, line in enumerate(lines) if line.startswith('Finish:'))
        lines.insert(at, 'Attached images: '+'; '.join(items)+'.')
    if any(kind == 'person' for _, kind in names):
        lines = [line.replace(f', {NEG_PEOPLE}', '') if line.startswith('Negative:') else line for line in lines]
    return '\n'.join(lines)


def to_comfy(spec):
    """6블록 명세 → ComfyUI(Qwen) 프롬프트(①~⑤ 순서)와 네거티브(⑥). 글자 관련 구절은 긍정 프롬프트에서 뺀다."""
    from .ai_image import _clean
    f = fields(spec)
    parts = []
    for label in LABELS[:-1]:
        value = f.get(label, '')
        if label in ('Scene', 'Finish', 'Attached images'):
            value = _clean(value)
        if value:
            parts.append(value.rstrip('.')+'.')
    return '\n'.join(parts), f.get('Negative', NEG_COMMON)

"""가사로 영상 배경 이미지 만들기. 엔진:
- codex : Codex CLI(codex exec)가 가사·화풍·참고 이미지를 읽고 내장 image_gen 도구로 그린다. (기본, GPU 미사용)
- claude: Claude CLI가 SVG(벡터) 일러스트를 직접 그린다. 화면에서 JPG로 변환해 적용. (화면에서는 숨김)
- comfy : Claude가 장면 지시문을 쓰고 로컬 ComfyUI의 FLUX가 그린다. (PC 안정성 문제로 잠금, 워크플로 시험 후 연결)
결과는 후보로 보관하고 사용자가 골라 적용한다."""
from __future__ import annotations

import glob
import hashlib
import io
import json
import os
import random
import re
import shutil
import subprocess
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import BaseModel, Field

from studio import media
from . import comfy, flow, jobs, store
from .video_profiles import profile

router = APIRouter()
CLAUDE_MODEL = os.environ.get('SUNO_CLAUDE_MODEL', 'sonnet')
# Codex 그림 생성 모델: GPT-6.1 Terra, 추론 high (사용자 지정)
CODEX_MODEL = os.environ.get('SUNO_CODEX_MODEL', 'gpt-6.1-terra')
CODEX_EFFORT = os.environ.get('SUNO_CODEX_EFFORT', 'high')
# 2026-11-16 FLUX(GGUF) 시험 중 PC가 멈춰 잠갔던 ComfyUI 엔진을, 2026-11-17 사용자가 ComfyUI에서 시험을 마친
# Qwen Image 2.1 Turbo 워크플로로 다시 연다. 끄려면 환경 변수 SUNO_COMFY_IMAGE=0.
COMFY_ENABLED = os.environ.get('SUNO_COMFY_IMAGE', '1') != '0'
ENGINE_NAMES = {'codex': 'Codex', 'comfy': 'ComfyUI', 'claude': 'Claude'}


def active_engine():
    """그림 엔진은 ComfyUI 가동 여부로 정한다: 가동 중이면 ComfyUI만, 꺼져 있으면 Codex만."""
    return 'comfy' if COMFY_ENABLED and comfy.running() else 'codex'


def check_engine(engine):
    active = active_engine()
    if engine == 'codex' and active == 'comfy':
        raise ValueError('ComfyUI가 가동 중이라 Codex 생성은 꺼져 있습니다. ComfyUI를 종료하면 Codex로 그릴 수 있습니다.')
    if engine == 'comfy' and active == 'codex':
        raise ValueError('ComfyUI 서버가 꺼져 있습니다. ‘ComfyUI 가동’ 버튼으로 먼저 켜 주세요.')
    return engine
SVG_SIZES = {'9:16': (1080, 1920), '16:9': (1920, 1080), '1:1': (1080, 1080)}
SVG_STYLES = {
    'flat': '플랫 일러스트 · flat vector illustration with layered shapes, soft gradients and simple silhouettes',
    'gradient': '그라데이션 풍경 · atmospheric landscape built from layered gradient bands, haze and light',
    'papercut': '페이퍼컷 · layered paper-cut art, stacked shapes with soft drop shadows between layers',
    'geometric': '기하학 추상 · abstract geometric composition, circles, arcs and grids in a harmonious palette',
    'line': '미니멀 라인 · minimal line art with a few accent fills and generous empty space',
    'retro': '레트로 포스터 · retro travel-poster style, bold shapes, sun rays, limited warm palette',
    'dreamy': '몽환 그라데이션 · dreamy pastel gradients, glowing orbs, blurred light, soft grain texture',
}
SVG_COMPOSITIONS = ['풍경 전체를 담은 원경 구도', '사람의 뒷모습이나 상징적인 사물 하나에 집중한 구도',
                    '빛·하늘·색의 흐름을 중심으로 한 추상적 구도', '창문·길·물가처럼 공간감 있는 중경 구도']
MAX_CANDIDATES = 24
TARGETS = {'shorts_image': 'shorts', 'playlist_image': 'playlist', 'album_cover': 'lyric', 'lyric_background': 'lyric',
           'i2mv_scene': 'i2mv'}   # i2mv_scene: 가사 대신 사용자가 한글로 쓴 설명으로 그린다
SIZES = comfy.SIZES   # ComfyUI(Qwen Image 2.1) 출력 크기
# ---------- 화풍: 실사 · 애니 · 일러스트 (참고 이미지를 쓰면 화풍 대신 참고 이미지를 따른다) ----------
STYLE_GROUPS = {'photo': '실사', 'anime': '애니', 'illust': '일러스트'}
PHOTO_QUALITY = ('photorealistic, high detail, correct anatomy and natural proportions, realistic hands, '
                 'lifelike skin, fabric and material textures')
# (그룹, 이름, 짧은 설명, medium, texture, lighting, palette)
STYLE_TABLE = {
    'photo_cinematic': ('photo', '시네마틱 35mm', '영화 스틸 같은 색보정 · 얕은 심도',
                        'cinematic film still shot on 35mm motion-picture film (Kodak Vision3 500T look)',
                        'fine organic film grain, subtle halation, natural skin texture',
                        'motivated practical light, soft contrast, atmospheric haze',
                        'teal-and-amber cinematic color grade with restrained saturation'),
    'photo_portra': ('photo', '따뜻한 인물 필름', 'Portra 계열 · 부드러운 피부톤 · 골든아워',
                     'medium-format film photograph on Kodak Portra 400',
                     'soft fine grain, true-to-life skin tones, gentle highlight roll-off',
                     'warm golden-hour or soft natural daylight, flattering soft light',
                     'warm creamy tones, gentle pastel highlights, natural greens'),
    'photo_fuji': ('photo', '청량한 후지 필름', '산뜻한 초록·하늘색 · 밝은 공기감',
                   'photograph on Fujifilm Pro 400H film',
                   'clean fine grain, crisp natural detail',
                   'bright airy daylight, slightly overexposed, soft shadows',
                   'cool fresh greens and cyans, soft pastel shadows, airy whites'),
    'photo_cinestill': ('photo', '네온 야경 필름', 'CineStill 800T · 붉은 할레이션 · 젖은 거리',
                        'night photograph on CineStill 800T tungsten film',
                        'visible grain, red halation glow around light sources, wet reflective surfaces',
                        'neon signs and street lamps, tungsten night light, deep shadows',
                        'teal blues with glowing red-orange halos and warm tungsten highlights'),
    'photo_bw': ('photo', '흑백 필름', 'Ilford HP5 · 깊은 명암 · 은염 입자',
                 'black-and-white film photograph on Ilford HP5',
                 'classic silver-gelatin grain, rich tonal range',
                 'dramatic directional light, strong contrast, deep blacks',
                 'monochrome black and white only, no color'),
    'photo_instant': ('photo', '빈티지 인스턴트', '바랜 색 · 부드러운 초점 · 향수',
                      'vintage instant film photograph (no frame or border)',
                      'soft focus edges, slight blur, chemical color shifts, gentle vignette',
                      'on-camera flash or soft window light, slightly faded highlights',
                      'faded warm tones, lifted blacks, nostalgic color cast'),
    'anime_film': ('anime', '극장판 수작업 배경화', '2000년대 극장판 · 손그림 배경 · 따뜻한 빛',
                   'hand-painted anime feature-film background art with cel-animated characters',
                   'painterly gouache-like backgrounds, detailed clouds and foliage, clean character line art',
                   'warm natural light, soft shadows, nostalgic summer atmosphere',
                   'lush greens, soft blue skies, warm earthy accents'),
    'anime_youth': ('anime', '빛이 강한 청춘 극장판', '하늘·빛 번짐 · 섬세한 배경 · 선명한 색',
                    'high-detail modern anime feature-film still',
                    'extremely detailed background art, crisp line art, lens flare and light particles',
                    'dramatic sky light, sun rays, glowing backlight, sparkling reflections',
                    'vivid saturated blues and magentas, luminous sunset gradients'),
    'anime_90s': ('anime', '90년대 셀 애니', '손그림 셀 · 필름 그레인 · 레트로 색감',
                  '1990s hand-drawn cel anime frame',
                  'hand-inked lines, flat cel colors with hard-edged shadows, visible film grain, soft analog look',
                  'simple dramatic lighting, retro atmosphere',
                  'muted retro palette, slightly faded warm tones, VHS-era color'),
    'anime_tv': ('anime', '현대 TV 애니', '선명한 셀 셰이딩 · 깔끔한 선 · 밝은 색',
                 'modern TV anime key frame with digital cel shading',
                 'clean sharp line art, two-tone cel shadows, crisp digital finish',
                 'bright even light with clear rim light',
                 'bright clean saturated colors'),
    'anime_webtoon': ('anime', '웹툰풍', '가는 선 · 부드러운 에어브러시 채색 · 로맨틱',
                      'Korean webtoon style digital illustration',
                      'clean thin line art, soft airbrushed shading, glossy highlights',
                      'soft romantic lighting, gentle glow',
                      'soft pastel colors with clear contrast'),
    'anime_chibi': ('anime', '귀여운 SD (치비)', '2~3등신 · 둥근 형태 · 사탕 같은 색',
                    'cute super-deformed chibi anime illustration, characters two to three heads tall',
                    'rounded simple shapes, thick clean outlines, soft cel shading',
                    'bright cheerful light',
                    'candy-like pastel colors'),
    'watercolor': ('illust', '수채화', '번짐 · 종이 결 · 맑은 색',
                   'traditional watercolor illustration on cold-press paper',
                   'visible paper grain, wet-on-wet blooms, soft bleeding edges, light pencil underdrawing',
                   'diffused natural light with luminous transparent washes',
                   'soft harmonious washes with gentle complementary accents'),
    'oil': ('illust', '유화', '두꺼운 붓질 · 깊은 색',
            'oil painting on canvas', 'visible impasto brush strokes, canvas weave',
            'painterly chiaroscuro with warm glowing highlights',
            'rich layered pigments, deep shadows and warm lights'),
    'lofi': ('illust', '로파이', '아늑함 · 차분한 색 · 향수',
             'cozy lo-fi digital illustration', 'soft grain, slightly flat shading, gentle outlines',
             'warm lamp or sunset glow, calm night-time ambience',
             'muted warm purples, oranges and teal accents, nostalgic'),
    'minimal': ('illust', '미니멀 그래픽', '단순한 도형 · 여백 · 3~4색',
                'minimal flat graphic illustration', 'clean vector-like shapes, no noise',
                'simple even light, a few soft gradients',
                'limited palette of 3-4 harmonious colors with generous negative space'),
    'dreamy': ('illust', '몽환적 판타지', '빛 번짐 · 파스텔 안개',
               'dreamy ethereal fantasy painting', 'soft focus, glowing particles, light haze',
               'luminous backlight, soft bloom and lens glow',
               'pastel pinks, lavenders and pale blues'),
}
# 예전 화풍 이름(저장된 설정·컷 계획)을 새 이름으로 읽는다.
STYLE_ALIASES = {'anime': 'anime_film', 'cinematic': 'photo_cinematic', 'film': 'photo_instant'}
FOCUS = {'person': ('인물 중심', 'person-focused framing: one fictional person is the clear subject, waist-up or medium '
                                 'close-up, 85mm portrait lens, shallow depth of field with soft background bokeh, natural '
                                 'pose and expression'),
         'scene': ('배경 중심', 'environment-focused wide framing: the place is the subject, 24-35mm wide lens, deep focus, '
                               'any person appears small in the frame')}
# 컷마다 카메라(렌즈·심도)를 따로 정한 경우에는 촬영 중심의 의도만 남긴다(렌즈 지시가 서로 부딪히지 않게).
FOCUS_INTENT = {'person': 'a single fictional person is the main subject',
                'scene': 'the place or object is the main subject; any person appears small'}
STYLES = {key: f'{row[1]} · {row[3]}' for key, row in STYLE_TABLE.items()}
STYLE_SPECS = {key: dict(medium=row[3], texture=row[4], lighting=row[5], palette=row[6]) for key, row in STYLE_TABLE.items()}
SAMPLES = Path(__file__).parent/'static'/'style-samples'


def style_key(style):
    key = STYLE_ALIASES.get(style, style)
    if key not in STYLE_TABLE:
        raise ValueError('지원하지 않는 화풍입니다.')
    return key


def is_photo(style):
    return STYLE_TABLE[style_key(style)][0] == 'photo'


def look(style, focus='scene', reference=False):
    """명세·지시문에 들어갈 화풍 줄. 참고 이미지를 쓰면 화풍 대신 참고 이미지를 따른다.
    실사는 품질 문구와 촬영 중심(인물/배경)을 더한다."""
    key = style_key(style)
    if reference:   # reference: 참고 그림에서 읽은 화풍 글(str) 또는 True(글은 'Reference style' 줄에 따로 붙음)
        text = reference if isinstance(reference, str) else 'the reference style described in the Reference style line'
        return dict(medium=f'match this reference art style (style only, none of its content): {text}',
                    texture='textures and rendering of that reference style',
                    lighting='lighting mood of that reference style', palette='color palette of that reference style',
                    framing=FOCUS[focus][1] if focus in FOCUS and is_photo(key) else '', label='참고 이미지의 화풍')
    group, label, _, medium, texture, lighting, palette = STYLE_TABLE[key]
    if group == 'photo':
        medium = f'{medium}, {PHOTO_QUALITY}'
    return dict(medium=medium, texture=texture, lighting=lighting, palette=palette, label=label,
                framing=FOCUS.get(focus, FOCUS['scene'])[1] if group == 'photo' else '')


def style_brief(style, focus='scene', reference=False):
    """Claude에게 줄 화풍 설명 한 줄."""
    s = look(style, focus, reference)
    text = f"{s['label']} — {s['medium']}; {s['texture']}; {s['lighting']}; {s['palette']}"
    return text+(f"; {s['framing']}" if s['framing'] else '')


def style_catalog():
    groups = []
    for group, name in STYLE_GROUPS.items():
        items = [dict(key=key, label=row[1], desc=row[2],
                      sample=f'/style-samples/{key}.jpg' if (SAMPLES/f'{key}.jpg').is_file() else None)
                 for key, row in STYLE_TABLE.items() if row[0] == group]
        groups.append(dict(key=group, label=name, styles=items))
    return groups


AVOID = ('any text, letters, numbers, captions, subtitles, title, logo, signature or watermark; '
         'real or famous people; known characters; extra people or objects not implied by the scene; '
         'busy clutter in the caption area; distorted hands or faces')
# ComfyUI(Qwen) 네거티브 프롬프트 기본값
NEGATIVE = ('text, letters, words, numbers, captions, subtitles, title, logo, signature, watermark, frame, border, '
            'real or famous people, distorted hands, deformed face, lowres, blurry, jpeg artifacts')
SPEC_KEYS = ('use case', 'asset type', 'primary request', 'input images', 'scene/backdrop', 'subject', 'style/medium',
             'composition/framing', 'lighting/mood', 'color palette', 'materials/textures', 'constraints', 'avoid', 'recurring look',
             'details', 'camera/lens', 'color grade', 'reference style')


_TEXTY = re.compile(r'\b(subtitles?|captions?|lyrics?|text|letters?|words?|typography|title|logo|watermark)\b', re.I)


def _clean(value):
    """Qwen Image는 글자를 잘 그려서, 긍정 프롬프트에 자막·글자 관련 말이 있으면 오히려 글자를 그린다. 그런 구절은 뺀다."""
    sentences = []
    for sentence in re.split(r'(?<=\.)\s+', value.strip()):
        kept = []
        for piece in sentence.rstrip('.').split(';'):
            clauses = [c.strip() for c in piece.split(',') if c.strip() and not _TEXTY.search(c)]
            if clauses:
                kept.append(', '.join(clauses))
        if kept:
            sentences.append('; '.join(kept))
    return '. '.join(sentences)


def spec_to_prompt(spec):
    """Codex용 명세('항목: 값' 줄)를 ComfyUI(Qwen)용 문장 프롬프트와 네거티브로 바꾼다. 명세가 아니면 그대로 쓴다.
    글자·자막 관련 구절과 Asset type·Constraints 줄은 긍정 프롬프트에서 빼고 네거티브로 보낸다."""
    parts, avoid, structured = [], '', False
    for line in (spec or '').splitlines():
        key, sep, value = line.partition(':')
        name = key.strip().lower()
        known = sep and any(name.startswith(k) for k in SPEC_KEYS)
        if not known:
            if _clean(line):
                parts.append(_clean(line).rstrip('.'))
            continue
        structured = True
        value = value.strip()
        if not value or name.startswith(('use case', 'input images', 'asset type', 'constraints')):
            continue
        if name.startswith('avoid'):
            avoid = value
            continue
        value = _clean(value)
        if value:
            parts.append(value.rstrip('.'))
    if structured:
        parts.append('the lower part of the picture is calm, simple and uncluttered')
    prompt = '. '.join(p for p in parts if p)
    return (prompt+'.' if prompt else ''), (avoid+', ' if avoid else '')+NEGATIVE


# ComfyUI(Qwen)는 프롬프트 앞쪽 단어를 크게 따른다. 참고 그림의 화풍 글이 맨 끝에 묻히고 '그 화풍을 따름' 같은
# 모델이 알 수 없는 문구·렌즈 표현이 앞에 오면 사진처럼 그려진다. 그래서 화풍 글을 맨 앞에 두고 그런 줄은 뺀다.
PHOTO_STYLE = re.compile(r'\b(photo\w*|film|35 ?mm|camera|lens)\b', re.I)
REFERENCE_PHRASE = re.compile(r'(?:lighting mood|color palette|textures and rendering|art style) of (?:that|the) reference style;?\s*', re.I)
STYLE_REF_NEGATIVE = 'people, characters, faces or text copied from the reference image, '


def comfy_prompt(spec, style=None, group=None):
    """명세 → ComfyUI 프롬프트·네거티브. style(참고 그림의 화풍 글)이 있으면 맨 앞에 두고,
    화풍을 가리키기만 하는 줄(Style/medium·Materials·Reference style)과 문구는 빼며, 사진이 아닌 화풍이면
    렌즈 줄을 빼고 사진풍을 네거티브로 막는다."""
    if group:   # 분류가 정해져 있으면 첫 문장과 반대 표현 네거티브를 규칙대로
        from . import prompt_rules as rules
        prompt, negative = comfy_prompt(spec, style)
        prompt = rules.scrub(prompt, group) if group != 'photo' else prompt
        return f'{rules.LEAD[group]} {prompt}', f'{negative}, {rules.NEG_OPPOSITE[group]}'
    if not isinstance(style, str) or not style.strip():
        return spec_to_prompt(spec)
    photo = bool(PHOTO_STYLE.search(style))
    keep = []
    for line in (spec or '').splitlines():
        key = line.split(':', 1)[0].strip().lower()
        if key.startswith(('reference style', 'style/medium', 'materials/textures')) or (key.startswith('camera/lens') and not photo):
            continue
        keep.append(REFERENCE_PHRASE.sub('', line))
    scene, negative = spec_to_prompt('\n'.join(keep))
    return f'{style.strip().rstrip(".")}. {scene}', ('' if photo else 'photograph, photorealistic, 3d render, ')+negative


# ---------- Claude CLI: 가사 → 장면 지시문 ----------

def claude_bin():
    found = os.environ.get('SUNO_CLAUDE_BIN') or shutil.which('claude') or shutil.which('claude.cmd')
    if not found:
        local = os.environ.get('LOCALAPPDATA', '')
        found = next(iter(sorted(glob.glob(os.path.join(local, 'Programs', '*', 'node-*', 'claude.cmd')))), None)
    return found


def codex_bin():
    found = os.environ.get('SUNO_CODEX_BIN') or shutil.which('codex.cmd') or shutil.which('codex')
    if not found:
        local = os.environ.get('LOCALAPPDATA', '')
        found = next(iter(sorted(glob.glob(os.path.join(local, 'Programs', '*', 'node-*', 'codex.cmd')))), None)
    return found


def lyric_text(track):
    """SRT에서 가사만 뽑고, 없으면 원본 가사를 쓴다."""
    srt = track.get('srt') or ''
    if srt.strip():
        lines = [l.strip() for l in srt.splitlines()
                 if l.strip() and not l.strip().isdigit() and '-->' not in l]
        text = '\n'.join(dict.fromkeys(lines))
    else:
        text = track.get('lyrics') or ''
    return text.strip()[:4000]


def build_request(track, style, notes, count, aspect, reference, focus='scene'):
    lyrics = lyric_text(track)
    return f"""당신은 음악 영상의 아트 디렉터입니다. 아래 곡의 영상 배경 이미지를 이미지 생성 모델(Qwen Image)로 그릴 장면 지시문을 만듭니다.

규칙:
- 가사의 감정, 계절, 장소, 시간대를 읽고 곡을 대표하는 한 장면을 구상합니다. 가사를 그대로 그림으로 옮기기보다 분위기를 담습니다.
- 서로 다른 구도·장면의 후보 {count}개를 만듭니다.
- 지시문은 영어 문장으로, 각각 60~120단어. 장소·시간·날씨, 주제, 구도, 빛, 색을 눈에 보이는 그대로 묘사합니다.
- 화풍: {style_brief(style, focus, reference)}.
- 화면 비율 {aspect}. {'세로 화면이므로 위아래로 여유 있는 구도' if aspect == '9:16' else '가로 화면 구도' if aspect == '16:9' else '정사각 앨범 커버 구도'}.
- 이미지 안에 글자, 제목, 로고, 워터마크, 자막을 절대 넣지 않습니다(글자 관련 단어는 지시문에 쓰지 않습니다).
- 화면 아래쪽은 자막 자리라 단순하고 차분하게 둡니다.
- 실존 인물, 유명 캐릭터, 특정 작가 이름은 쓰지 않습니다.
{'- 참고 화풍은 화풍만 따릅니다. 참고 그림 속 인물·사물·장소·구도는 쓰지 않습니다.' if reference else ''}
{f'- 사용자 요청: {notes}' if notes else ''}

곡 제목(그림에는 넣지 않음): {track['name']}
가사:
{lyrics or '(가사 없음 · 연주곡. 제목과 화풍으로 분위기를 정하세요)'}

JSON만 출력하세요. 형식:
{{"mood_ko": "곡 분위기 한 줄 요약", "scenes": [{{"summary_ko": "장면 설명 한 줄", "prompt": "english prompt ..."}}]}}"""


ASSET_TYPES = {
    '9:16': ('vertical 9:16 YouTube Shorts / Reels music-video background',
             'keep the lower 35% calm, simple and slightly darker because lyric subtitles sit there; '
             'main subject in the upper-middle area'),
    '16:9': ('horizontal 16:9 YouTube music-video background',
             'keep the lower 25% calm and simple for subtitles; balanced wide composition'),
    '1:1': ('square 1:1 album cover art', 'strong centered or rule-of-thirds composition that reads well as a small thumbnail'),
}


def prompt_spec_file(filename):
    return filename.rsplit('.', 1)[0]+'.prompt.txt'


def build_codex_request(track, style, notes, aspect, reference, index, count, filename, focus='scene'):
    """공식 imagegen 가이드의 명세 양식(배경→주제→세부→제약)으로 Codex가 명세를 쓰고 그대로 그리게 한다."""
    lyrics = lyric_text(track)
    spec = look(style, focus, reference)
    asset, layout = ASSET_TYPES[aspect]
    spec_file = prompt_spec_file(filename)
    return f"""음악 영상의 배경 그림을 한 장 만들어 주세요. 코드 작업이 아니라 그림 생성 작업입니다.

1단계 · 가사 해석: 아래 가사를 읽고 감정, 계절, 장소, 시간대, 상징적인 이미지를 파악해 곡을 대표하는 장면 하나를 정합니다.
  가사를 글자 그대로 그리기보다 분위기를 담고, 가사에 없는 인물·사물·이야기는 더하지 않습니다.

2단계 · 명세 작성: 아래 양식을 영어로 채워 현재 작업 폴더의 {spec_file} 파일에 저장합니다. 이미 정해진 줄은 그대로 둡니다.
Use case: illustration-story
Asset type: {asset}
Primary request: <1단계에서 정한 장면을 한 문장으로>
Scene/backdrop: <장소, 계절, 시간대, 날씨>
Subject: <주제 하나. 사람이면 얼굴이 보이지 않는 뒷모습이나 작은 실루엣>
Style/medium: {spec['medium']}
Composition/framing: {spec['framing']+'; ' if spec['framing'] else ''}{SVG_COMPOSITIONS[index % len(SVG_COMPOSITIONS)]} (in English); {layout}
Lighting/mood: {spec['lighting']}; <가사의 감정에 맞는 분위기>
Color palette: {spec['palette']}; <장면에 맞는 구체적인 색>
Materials/textures: {spec['texture']}
Constraints: no text of any kind; {aspect} aspect ratio; single coherent scene{f'; user request: {notes}' if notes else ''}
Avoid: {AVOID}

3단계 · 그리기: 내장 image_gen 도구에 {spec_file}의 명세를 그대로 넣어 그림을 정확히 1장 생성합니다.
  (후보 {count}개 중 {index+1}번째라 다른 후보와 구도가 겹치지 않게 합니다.)

4단계 · 저장: 생성된 그림을 현재 작업 폴더에 {filename} 이름으로 복사합니다. 이 두 파일 말고는 만들거나 바꾸지 않습니다.
마지막 답에는 파일 이름만 씁니다.

곡 제목(그림에는 넣지 않음): {track['name']}
가사:
{lyrics or '(가사 없음 · 연주곡. 제목과 화풍으로 분위기를 정하세요)'}"""


def build_comfy_desc_request(description, style, aspect, count, reference, focus='scene'):
    """i2MV 장면(한글 설명) → ComfyUI용 영어 지시문. 설명에 없는 인물·사물은 더하지 않는다."""
    return f"""음악 영상(i2MV)의 장면 그림을 이미지 생성 모델(Qwen Image)로 그릴 영어 지시문을 만듭니다. 코드 작업이 아닙니다. 파일을 만들지 말고 JSON만 답하세요.

사용자가 원하는 장면(한국어): {description.strip()}

규칙:
- 설명을 충실히 영어 문장으로 옮기고, 짧으면 구도·빛·질감처럼 그림에 도움이 되는 정도만 보탭니다. 60~120단어.
- 설명에 없는 인물·사물·이야기는 더하지 않습니다. 글자·자막·로고는 넣지 않습니다(관련 단어도 쓰지 않음).
- 화풍: {style_brief(style, focus, reference)}.
- 화면 비율 {aspect}. 영상이 천천히 확대되므로 초점 하나에 여백을 두고, 화면 아래쪽은 자막 자리라 차분하게 둡니다.
- 서로 다른 카메라 각도·구도의 변형 {count}개를 만듭니다.
{'- 참고 화풍은 화풍만 따릅니다. 참고 그림 속 인물·사물·장소·구도는 쓰지 않습니다.' if reference else ''}

JSON 형식: {{"scenes": [{{"summary_ko": "변형 설명 한 줄", "prompt": "english prompt ..."}}]}}"""


def build_codex_desc_request(description, style, aspect, reference, index, count, filename, focus='scene'):
    """i2MV 장면: 가사 없이 사용자의 한글 설명을 공식 양식 명세로 바꿔 그린다."""
    spec = look(style, focus, reference)
    shape = {'9:16': 'vertical 9:16', '16:9': 'horizontal 16:9', '1:1': 'square 1:1'}[aspect]
    spec_file = prompt_spec_file(filename)
    return f"""음악 영상(i2MV)의 장면 그림을 한 장 만들어 주세요. 코드 작업이 아니라 그림 생성 작업입니다.

사용자가 원하는 장면(한국어): {description.strip()}

1단계 · 명세 작성: 위 설명을 충실히 영어로 옮기고 아래 양식을 채워 현재 작업 폴더의 {spec_file} 파일에 저장합니다.
  설명이 구체적이면 그대로 정리만 하고, 짧으면 구도·빛·질감처럼 그림에 도움이 되는 정도만 보탭니다.
  설명에 없는 인물·사물·이야기는 더하지 않습니다. 이미 정해진 줄은 그대로 둡니다.
Use case: illustration-story
Asset type: {shape} music-video scene image; the video slowly zooms in on it and lyric subtitles sit at the bottom
Primary request: <사용자 설명을 한 문장으로>
Scene/backdrop: <설명에서 읽은 장소·시간·날씨>
Subject: <설명의 주제>
Style/medium: {spec['medium']}
Composition/framing: {spec['framing']+'; ' if spec['framing'] else ''}{'one clear focal point with breathing room around it so a slow zoom-in stays pleasing' if count == 1 else f'variation {index+1} of {count}: a different camera angle or framing from the other variations'}; keep the bottom area calm for subtitles
Lighting/mood: {spec['lighting']}; <설명에 맞는 분위기>
Color palette: {spec['palette']}; <설명에 맞는 구체적인 색>
Materials/textures: {spec['texture']}
Constraints: no text of any kind; {aspect} aspect ratio; single coherent scene
Avoid: {AVOID}

2단계 · 그리기: 내장 image_gen 도구에 {spec_file}의 명세를 그대로 넣어 그림을 정확히 1장 생성합니다.
3단계 · 저장: 생성된 그림을 현재 작업 폴더에 {filename} 이름으로 복사합니다. 이 두 파일 말고는 만들거나 바꾸지 않습니다.
마지막 답에는 파일 이름만 씁니다."""


# 참고 그림을 생성 모델에 그대로 넘기면(특히 Qwen의 그림 입력은 '편집' 모드) 인물·구도·자세까지 복제된다.
# 그래서 참고 그림은 Claude가 한 번 보고 '화풍'만 글로 적어 넘긴다(그림마다 한 번, 곡에 저장해 다시 씀).
def _remember_class(track_id, source, group):
    """지금 참고 이미지의 분류(자동)를 곡에 적는다. 사용자가 고른 분류(user)는 같은 그림인 동안 유지한다."""
    with store.LOCK:
        live = store.STATE['tracks'].get(track_id)
        if live is None or not live.get('ai_reference') or store.path(live['ai_reference']) != Path(source):
            return
        info = live.get('ai_reference_class') or {}
        if info.get('file') != live['ai_reference']:
            info = {'file': live['ai_reference'], 'user': None}
        if info.get('auto') != group:
            info['auto'] = group
            live['ai_reference_class'] = info
            store.save()


def reference_style(track_id, source, work, cancel=None, sample=None):
    """참고 그림의 화풍 설명(영어 한 문단). 분류(실사·애니·일러스트)도 함께 읽어 곡에 적는다(그림 내용은 쓰지 않음)."""
    if sample and sample in STYLE_TABLE:   # 화풍 예시에서 불러온 참고 이미지: 이미 아는 화풍 설명을 쓴다
        group, _, _, medium, texture, lighting, palette = STYLE_TABLE[sample]
        _remember_class(track_id, source, group)
        return f'{medium}; {texture}; {lighting}; {palette}'
    source = Path(source)
    key = hashlib.sha256(source.read_bytes()).hexdigest()[:24]
    with store.LOCK:
        live = store.STATE['tracks'].get(track_id, {})
        cached, group = live.get('style_notes', {}).get(key), live.get('style_classes', {}).get(key)
    if cached and group:
        _remember_class(track_id, source, group)
        return cached
    copy = Path(work)/('style-reference'+source.suffix.lower())
    shutil.copy2(source, copy)
    answer = ask_claude(f"""현재 작업 폴더의 {copy.name} 그림을 Read 도구로 열어 보고, 그림의 '화풍'을 분류하고 영어로 설명해 주세요.
코드 작업이 아닙니다. 파일을 만들거나 바꾸지 마세요.
첫 줄: CLASS: photo | anime | illust 중 하나
  photo = 실제 사진·필름 사진·실사 영상, anime = 애니메이션·웹툰·만화풍(선화와 셀 채색, 애니 배경화 포함),
  illust = 그 밖의 그림(수채화·유화·로파이·플랫 그래픽·판타지 페인팅 등)
둘째 줄부터: 화풍만 영어 한 문단(40~70단어). 매체, 렌더링·선·붓질·입자·질감, 색감과 팔레트, 빛의 성질, 대비, 채도.
적지 말 것: 사람·인물의 외형·옷·자세, 사물, 장소, 배경, 구도, 이야기. 무엇이 그려져 있는지는 쓰지 않습니다.""", work, cancel, timeout=240)
    text = re.sub(r'^```\w*|```$', '', (answer or '').strip()).strip()
    found = re.search(r'CLASS\s*[:：]\s*(photo|anime|illust)', text, re.I)
    group = found.group(1).lower() if found else None
    body = re.sub(r'^.*CLASS\s*[:：].*$', '', text, flags=re.I | re.M)
    body = re.sub(r'\s+', ' ', body).strip().strip('"')[:700]
    if cached:   # 예전에 읽은 설명은 그대로 두고 분류만 새로 읽은 경우
        body = cached
    if len(body) < 20:
        raise ValueError('참고 이미지의 화풍을 읽지 못했습니다. 다시 시도해 주세요.')
    if group is None:
        group = 'photo' if re.search(r'\b(photo|photograph|film)\b', body, re.I) else \
                'anime' if re.search(r'\b(anime|manga|webtoon|cel)\b', body, re.I) else 'illust'
    with store.LOCK:
        live = store.STATE['tracks'].get(track_id)
        if live is not None:
            live.setdefault('style_notes', {})[key] = body
            live.setdefault('style_classes', {})[key] = group
            store.save()
    _remember_class(track_id, source, group)
    return body


def reference_group(track_id, fallback_style):
    """참고 이미지를 쓸 때의 분류: 사용자가 고른 분류 → 자동 분류 → 화풍 예시 → 고른 화풍의 분류."""
    with store.LOCK:
        live = store.STATE['tracks'].get(track_id, {})
        info = live.get('ai_reference_class') or {}
        if info.get('file') == live.get('ai_reference') and (info.get('user') or info.get('auto')):
            return info.get('user') or info.get('auto')
        if live.get('ai_reference_style') in STYLE_TABLE:
            return STYLE_TABLE[live['ai_reference_style']][0]
    return STYLE_TABLE[style_key(fallback_style)][0]


def group_for(track_id, style, reference):
    """그림의 분류: 참고 이미지 화풍을 쓰면 참고 이미지의 분류, 아니면 고른 화풍의 분류."""
    return reference_group(track_id, style) if reference else STYLE_TABLE[style_key(style)][0]


def build_codex_spec_request(spec, reference, filename):
    """사용자가 고친 명세를 해석 없이 그대로 그린다(한 번에 하나씩 고쳐 반복하기)."""
    return f"""그림 생성 작업입니다. 아래 명세를 바꾸거나 덧붙이지 말고, 그대로 내장 image_gen 도구에 넣어 그림을 정확히 1장 생성하세요.
생성된 그림을 현재 작업 폴더에 {filename} 이름으로 복사하고, 다른 파일은 만들거나 바꾸지 마세요. 마지막 답에는 파일 이름만 씁니다.

--- 명세 ---
{spec.strip()}"""


def kill_tree(process):
    """Windows의 .cmd(codex.cmd·claude.cmd)는 cmd.exe가 node를 띄우므로, 취소·시간 초과 때 프로세스 트리째 끝낸다."""
    if process.poll() is not None:
        return
    if os.name == 'nt':
        subprocess.run(['taskkill', '/F', '/T', '/PID', str(process.pid)], capture_output=True,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if process.poll() is None:
        process.kill()


def run_cli(command, request, folder, cancel=None, timeout=420, name='CLI', env=None):
    """표준 입력으로 지시문을 넘기고 표준 출력을 돌려준다(취소 가능). Windows .cmd는 여러 줄 인자를 못 받는다."""
    process = subprocess.Popen(command, cwd=str(folder), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                               stdin=subprocess.PIPE, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    process.stdin.write(request.encode('utf-8'))
    process.stdin.close()
    try:
        for _ in range(timeout*2):
            if cancel is not None and cancel.is_set():
                kill_tree(process)
                raise media.Cancelled()
            try:
                out, err = process.communicate(timeout=.5)
                break
            except subprocess.TimeoutExpired:
                continue
        else:
            kill_tree(process)
            raise ValueError(f'{name} 응답이 너무 오래 걸립니다. 잠시 후 다시 시도해 주세요.')
    finally:
        kill_tree(process)
    if process.returncode != 0:
        raise ValueError(f'{name} 실행 실패: '+((err or out).decode(errors='replace')[-300:] or '응답 없음'))
    return out.decode('utf-8', errors='replace')


def ask_codex_image(request, folder, filename, reference=None, cancel=None, timeout=420, extra=()):
    """Codex가 그린 그림 파일 경로를 돌려준다."""
    binary = codex_bin()
    if not binary:
        raise ValueError('Codex CLI(codex)를 찾을 수 없습니다.')
    command = [binary, 'exec', '--skip-git-repo-check', '-s', 'workspace-write', '-C', str(folder),
               '-m', CODEX_MODEL, '-c', f'model_reasoning_effort={CODEX_EFFORT}',
               *(['-i', str(reference)] if reference else []), *[arg for path in extra for arg in ('-i', str(path))], '-']
    run_cli(command, request, folder, cancel, timeout, 'Codex')
    result = Path(folder)/filename
    if not result.is_file():
        raise ValueError('Codex가 그림 파일을 만들지 못했습니다.')
    return result


def build_svg_request(track, style, notes, aspect, size, reference, index, count):
    width, height = size
    lyrics = lyric_text(track)
    return f"""당신은 음악 영상의 일러스트레이터입니다. 아래 곡의 영상 배경으로 쓸 그림을 SVG 코드로 직접 그립니다.

규칙:
- 가사의 감정, 계절, 장소, 시간대를 읽고 곡을 대표하는 한 장면을 그립니다. 가사를 글자 그대로 옮기기보다 분위기를 담습니다.
- 이번 그림은 후보 {count}개 중 {index+1}번째입니다. 구도: {SVG_COMPOSITIONS[index % len(SVG_COMPOSITIONS)]}.
- 화풍: {SVG_STYLES[style].split(' · ')[1]}.
- 캔버스: <svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">. 화면 비율 {aspect}.
  {'세로 영상이라 아래쪽 35%에 가사 자막이 올라가므로 그 영역은 어둡고 단순하게 둡니다.' if aspect == '9:16' else '가로 영상이라 아래쪽 25%에 자막이 올라가므로 그 영역은 단순하게 둡니다.' if aspect == '16:9' else '정사각 앨범 커버입니다.'}
- 풍부하게: 레이어 30개 이상, linearGradient/radialGradient, 투명도, 필요하면 feGaussianBlur·feTurbulence 필터로 빛과 질감을 표현합니다.
- 금지: <text> 등 모든 글자·제목·로고, <image>, <script>, <foreignObject>, 외부 URL·폰트·파일 참조. 실존 인물·유명 캐릭터 금지.
- 크기는 60KB 이하. 완결된 SVG 하나만 ```svg 코드 블록으로 출력하고 다른 설명은 쓰지 않습니다.
{f'- 참고 화풍(색감·분위기만, 내용은 따르지 않음): {reference}' if reference else ''}
{f'- 사용자 요청: {notes}' if notes else ''}

곡 제목(그림에는 넣지 않음): {track['name']}
가사:
{lyrics or '(가사 없음 · 연주곡. 제목과 화풍으로 분위기를 정하세요)'}"""


_SVG_NS, _XLINK = 'http://www.w3.org/2000/svg', 'http://www.w3.org/1999/xlink'
_BLOCKED = {'script', 'foreignObject', 'image', 'iframe', 'a', 'animate', 'animateMotion', 'animateTransform', 'set',
            'audio', 'video', 'object', 'embed', 'text', 'textPath', 'tspan'}
_EXTERNAL_URL = re.compile(r'url\(\s*["\']?(?!#)', re.I)


def sanitize_svg(text, size):
    """Claude가 만든 SVG에서 스크립트·외부 참조·글자를 제거하고 캔버스 크기를 고정한다."""
    import xml.etree.ElementTree as ET
    match = re.search(r'<svg\b.*?</svg>', text, re.S | re.I)
    if not match:
        raise ValueError('Claude 응답에서 SVG를 찾지 못했습니다.')
    svg = match.group(0)
    if len(svg) > 400_000 or re.search(r'<!(DOCTYPE|ENTITY)', svg, re.I):
        raise ValueError('허용되지 않는 SVG입니다.')
    ET.register_namespace('', _SVG_NS)
    ET.register_namespace('xlink', _XLINK)
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as error:
        raise ValueError(f'SVG를 읽을 수 없습니다: {error}')
    if root.tag.split('}')[-1] != 'svg':
        raise ValueError('SVG 루트가 올바르지 않습니다.')

    def clean(node):
        for child in list(node):
            if not isinstance(child.tag, str) or child.tag.split('}')[-1] in _BLOCKED:
                node.remove(child)
                continue
            css = child.text or ''
            if child.tag.split('}')[-1] == 'style' and (_EXTERNAL_URL.search(css) or '@import' in css):
                node.remove(child)
                continue
            clean(child)
        for key in list(node.attrib):
            name, value = key.split('}')[-1].lower(), node.attrib[key]
            if name.startswith('on') or 'javascript:' in value.lower() or \
                    (name == 'href' and not value.startswith('#')) or _EXTERNAL_URL.search(value):
                del node.attrib[key]
    clean(root)
    width, height = size
    root.set('width', str(width))
    root.set('height', str(height))
    root.set('viewBox', root.get('viewBox') or f'0 0 {width} {height}')
    return ET.tostring(root, encoding='unicode')


def parse_scenes(text, count):
    match = re.search(r'\{.*\}', text, re.S)
    if not match:
        raise ValueError('Claude 응답에서 장면 지시문을 찾지 못했습니다.')
    data = json.loads(match.group(0))
    scenes = [s for s in data.get('scenes', []) if isinstance(s, dict) and str(s.get('prompt', '')).strip()]
    if not scenes:
        raise ValueError('Claude가 장면 지시문을 만들지 못했습니다.')
    while len(scenes) < count:  # 모자라면 앞 장면을 다른 시드로 다시 쓴다
        scenes.append(dict(scenes[len(scenes) % len(scenes)]))
    return data.get('mood_ko', ''), scenes[:count]


def ask_claude(request, folder, cancel=None, timeout=240):
    binary = claude_bin()
    if not binary:
        raise ValueError('Claude CLI(claude)를 찾을 수 없습니다. 이 PC에 Claude Code가 설치되어 있어야 합니다.')
    # 지시문은 표준 입력으로 넘긴다. Windows의 claude.cmd(배치 파일)는 여러 줄 인자를 온전히 전달하지 못한다.
    command = [binary, '-p', '--model', CLAUDE_MODEL, '--output-format', 'json', '--allowedTools', 'Read']
    process = subprocess.Popen(command, cwd=str(folder), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               stdin=subprocess.PIPE, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    process.stdin.write(request.encode('utf-8'))
    process.stdin.close()
    try:
        for _ in range(timeout*2):
            if cancel is not None and cancel.is_set():
                kill_tree(process)
                raise media.Cancelled()
            try:
                out, err = process.communicate(timeout=.5)
                break
            except subprocess.TimeoutExpired:
                continue
        else:
            kill_tree(process)
            raise ValueError('Claude 응답이 너무 오래 걸립니다. 잠시 후 다시 시도해 주세요.')
    finally:
        kill_tree(process)
    if process.returncode != 0 or not out.strip():
        raise ValueError('Claude CLI 실행 실패: '+((err or out).decode(errors='replace')[-300:] or '응답 없음'))
    result = json.loads(out.decode('utf-8', errors='replace'))
    if result.get('is_error'):
        raise ValueError('Claude 오류: '+str(result.get('result', ''))[:300])
    return result.get('result', '')


# ---------- 생성 작업 (jobs.execute에서 호출, 작업 대기열이 하나라 GPU를 영상 렌더와 나눠 쓰지 않음) ----------

def save_candidates(track_id, created):
    if not created:
        raise ValueError('이미지를 만들지 못했습니다.')
    with store.LOCK:
        live = store.STATE['tracks'][track_id]
        live['ai_images'] = (created + live.get('ai_images', []))[:MAX_CANDIDATES]
        store.save()


def process(job_id, track, options, work, cancel):
    if options.get('design'):
        from .ai_design import draw
        return draw(job_id, track, options, work, cancel)
    target, style, count = options['target'], options['style'], options['count']
    kind = TARGETS[target]
    aspect = '1:1' if target == 'album_cover' else profile(track, kind).aspect
    reference = None   # 참고 그림의 '화풍 글'(그림 자체는 생성 모델에 넘기지 않는다)
    if options.get('use_reference') and track.get('ai_reference'):
        source = store.path(track['ai_reference'])
        if source.is_file():
            jobs.progress(job_id, .02, '참고 이미지의 화풍을 읽는 중')
            reference = reference_style(track['id'], source, work, cancel, track.get('ai_reference_style'))
    engine = options.get('engine', 'codex')
    if engine == 'codex':
        return process_codex(job_id, track, options, work, cancel, aspect, reference)
    if engine == 'claude':
        return process_claude(job_id, track, options, work, cancel, aspect, reference)
    if not COMFY_ENABLED:
        raise ValueError('ComfyUI 생성이 꺼져 있습니다(SUNO_COMFY_IMAGE=0).')
    return process_comfy(job_id, track, options, work, cancel, aspect, reference)


def process_comfy(job_id, track, options, work, cancel, aspect, reference):
    """[ComfyUI · Qwen Image 2.1] Claude가 영어 지시문을 쓰고(고친 명세는 그대로) ComfyUI가 후보마다 한 장씩 그린다."""
    target, style = options['target'], options['style']
    spec = (options.get('spec') or '').strip()
    width, height = SIZES[aspect]
    mood = ''
    if spec:
        scenes = [{'prompt': spec, 'summary_ko': '고친 명세로 다시 그림'}]
    else:
        count = options['count']
        jobs.progress(job_id, .03, '[ComfyUI] Claude가 장면 지시문을 쓰는 중')
        if target == 'i2mv_scene':
            request = build_comfy_desc_request(options['description'], style, aspect, count, reference, options.get('focus', 'scene'))
        else:
            request = build_request(track, style, options.get('notes', ''), count, aspect, reference, options.get('focus', 'scene'))
        mood, scenes = parse_scenes(ask_claude(request, work, cancel), count)
    jobs.progress(job_id, .12, '[ComfyUI] 서버 확인 중')
    comfy.require_running()
    group = group_for(track['id'], style, bool(reference))
    created, errors = [], []
    try:
        for index, scene in enumerate(scenes):
            jobs.progress(job_id, .15+.8*index/len(scenes), f'[ComfyUI] Qwen Image로 그리는 중 ({index+1}/{len(scenes)})')
            prompt, negative = comfy_prompt(scene['prompt'], reference, group)
            seed = random.randint(1, 2**48)
            try:
                png = comfy.generate(prompt, width, height, seed, cancel, negative=negative)
            except media.Cancelled:
                raise
            except Exception as error:   # 한 장이 실패해도 나머지는 계속
                errors.append(str(error))
                continue
            with Image.open(io.BytesIO(png)) as image:
                output = work/f'comfy-{index+1}.jpg'
                image.convert('RGB').save(output, quality=94)
            created.append(dict(id=store.uid(), file=store.relative(output), target=target, style=style,
                                prompt=scene['prompt'], summary=scene.get('summary_ko', '') or options.get('description', ''),
                                mood=mood, seed=seed, size=[width, height], engine='comfy', created=store.now()))
    finally:
        comfy.free()
    if not created and errors:
        raise ValueError(errors[0][:300])
    save_candidates(track['id'], created)


def process_codex(job_id, track, options, work, cancel, aspect, reference):
    """Codex가 후보마다 한 장씩 그린다(한 장에 1분 안팎, GPU 미사용)."""
    style, spec = options['style'], (options.get('spec') or '').strip()
    count = 1 if spec else options['count']
    created, errors = [], []
    for index in range(count):
        jobs.progress(job_id, .03+.95*index/count, '[Codex] 고친 명세로 다시 그리는 중' if spec else
                      f'[Codex] 명세를 쓴 뒤 그리는 중 ({index+1}/{count})')
        filename = f'codex-{index+1}.png'
        try:
            if spec:
                request = build_codex_spec_request(spec, reference, filename)
            elif options['target'] == 'i2mv_scene':
                request = build_codex_desc_request(options['description'], style, aspect, reference, index, count, filename,
                                                   options.get('focus', 'scene'))
            else:
                request = build_codex_request(track, style, options.get('notes', ''), aspect, reference, index, count, filename,
                                              options.get('focus', 'scene'))
            picture = ask_codex_image(request, work, filename, None, cancel)
            spec_path = work/prompt_spec_file(filename)
            used = spec or (spec_path.read_text(encoding='utf-8-sig', errors='replace').strip()[:6000]  # Codex가 BOM을 붙이기도 함
                            if spec_path.is_file() else '')
            with Image.open(picture) as image:
                rgb = image.convert('RGB')
                size = list(rgb.size)
                output = work/f'codex-{index+1}.jpg'
                rgb.save(output, quality=94)
            picture.unlink(missing_ok=True)
        except media.Cancelled:
            raise
        except Exception as error:  # 한 장이 실패해도 나머지는 계속
            errors.append(str(error))
            continue
        created.append(dict(id=store.uid(), file=store.relative(output), target=options['target'], style=style,
                            summary='고친 명세로 다시 그림' if spec else options.get('description') or
                            SVG_COMPOSITIONS[index % len(SVG_COMPOSITIONS)],
                            prompt=used, mood='', size=size, engine='codex', created=store.now()))
    if not created and errors:
        raise ValueError(errors[0][:300])
    save_candidates(track['id'], created)


def process_claude(job_id, track, options, work, cancel, aspect, reference):
    """Claude가 후보마다 SVG 일러스트를 한 장씩 그린다(GPU를 쓰지 않음)."""
    style, count, size = options['style'], options['count'], SVG_SIZES[aspect]
    created, errors = [], []
    for index in range(count):
        jobs.progress(job_id, .03+.95*index/count, f'Claude가 가사를 읽고 그림을 그리는 중 ({index+1}/{count})')
        try:
            answer = ask_claude(build_svg_request(track, style, options.get('notes', ''), aspect, size,
                                                  reference, index, count), work, cancel, timeout=420)
            svg = sanitize_svg(answer, size)
        except media.Cancelled:
            raise
        except (ValueError, Exception) as error:  # 한 장이 실패해도 나머지는 계속
            errors.append(str(error))
            continue
        output = work/f'claude-{index+1}.svg'
        output.write_text(svg, encoding='utf-8')
        created.append(dict(id=store.uid(), file=store.relative(output), target=options['target'], style=style,
                            summary=SVG_COMPOSITIONS[index % len(SVG_COMPOSITIONS)], mood='', size=list(size),
                            engine='claude', created=store.now()))
    if not created and errors:
        raise ValueError(errors[0][:300])
    save_candidates(track['id'], created)


# ---------- API ----------

class GenerateRequest(BaseModel):
    engine: Literal['codex', 'claude', 'comfy'] = 'codex'
    target: Literal['shorts_image', 'playlist_image', 'album_cover', 'lyric_background', 'i2mv_scene']
    description: str = Field('', max_length=500)   # i2MV 장면: 사용자가 한글로 쓴 원하는 이미지
    style: str = Field('watercolor', max_length=40)
    focus: Literal['person', 'scene'] = 'scene'   # 실사: 인물 중심 / 배경 중심
    notes: str = Field('', max_length=500)
    count: int = Field(2, ge=1, le=4)
    use_reference: bool = True
    spec: str = Field('', max_length=6000)   # Codex: 저장된 명세를 고쳐 다시 그릴 때
    design: bool = False   # 쇼츠·플레이리스트·리릭: 장면 설명·참고 이미지(ai_design)대로 그리기
    feedback: str = Field('', max_length=800)   # design: 고른 후보를 수정 요청대로 다시 그리기
    from_candidate: str = Field('', max_length=40)


@router.get('/api/ai-image/status')
def ai_status():
    result = {'codex': bool(codex_bin()), 'codex_model': CODEX_MODEL, 'codex_effort': CODEX_EFFORT,
              'styles': {k: row[1] for k, row in STYLE_TABLE.items()}, 'style_groups': style_catalog(),
              'focus': {k: v[0] for k, v in FOCUS.items()},
              'claude': bool(claude_bin()), 'claude_model': CLAUDE_MODEL,
              'claude_styles': {k: v.split(' · ')[0] for k, v in SVG_STYLES.items()},
              'comfy_enabled': COMFY_ENABLED}
    if COMFY_ENABLED:  # 꺼 두면 ComfyUI에는 접속하지 않는다
        result['comfy'] = {**comfy.status(), **comfy.state()}
    return result


# ---------- ComfyUI 가동 · 종료 ----------

def comfy_enabled():
    if not COMFY_ENABLED:
        raise ValueError('ComfyUI 생성이 꺼져 있습니다(SUNO_COMFY_IMAGE=0).')


@router.get('/api/comfy')
def comfy_state():
    comfy_enabled()
    return comfy.state()


def drawing_jobs():
    """진행·대기 중인 AI 그림 작업. 이 동안에는 엔진이 바뀌지 않도록 ComfyUI 가동·종료를 막는다."""
    with store.LOCK:
        return [dict(j) for j in store.STATE['jobs'].values()
                if j['status'] in ('queued', 'running') and j['kind'] in ('ai_image', 'i2mv_cut', 'i2mv_auto')]


@router.post('/api/comfy/start')
def comfy_start():
    comfy_enabled()
    if drawing_jobs() and not comfy.running():
        raise ValueError('Codex로 그리는 작업이 진행 중입니다. 작업이 끝나거나 취소한 뒤 ComfyUI를 가동해 주세요.')
    if not comfy.model_installed():
        raise ValueError(f'ComfyUI 워크플로의 모델 파일을 찾을 수 없습니다({comfy.WORKFLOW.name}).')
    comfy.start()
    return comfy.state()


@router.post('/api/comfy/stop')
def comfy_stop():
    comfy_enabled()
    if drawing_jobs():
        raise ValueError('AI 그림 작업이 진행 중입니다. 작업이 끝나거나 취소한 뒤 ComfyUI를 종료해 주세요.')
    comfy.stop()
    return comfy.state()


@router.post('/api/tracks/{track_id}/ai-images')
def generate_route(track_id: str, request: GenerateRequest):
    track = store.track(track_id)
    flow.require(track, 'video')
    if request.design:
        if request.target == 'i2mv_scene' or request.engine == 'claude':
            raise ValueError('장면 설명으로 그리기는 쇼츠·플레이리스트·리릭 이미지에서 Codex 또는 ComfyUI로 합니다.')
        if not claude_bin():
            raise ValueError('프롬프트를 쓸 Claude CLI(claude)를 찾을 수 없습니다.')
    if request.target == 'i2mv_scene':
        if request.engine == 'claude':
            raise ValueError('i2MV 장면은 Codex 또는 ComfyUI로 그립니다.')
        if not request.description.strip() and not request.spec.strip():
            raise ValueError('원하는 이미지를 한글로 적어 주세요.')
    if request.engine in ('codex', 'comfy'):
        check_engine(request.engine)
        request.style = style_key(request.style)
    if request.engine == 'comfy':
        if not COMFY_ENABLED:
            raise ValueError('ComfyUI 생성이 꺼져 있습니다(SUNO_COMFY_IMAGE=0).')
        if request.style not in STYLES:
            raise ValueError('지원하지 않는 화풍입니다.')
        if not comfy.model_installed():
            raise ValueError(f'ComfyUI 워크플로의 모델 파일을 찾을 수 없습니다({comfy.WORKFLOW.name}).')
        if not request.spec.strip() and not claude_bin():
            raise ValueError('ComfyUI 지시문을 쓸 Claude CLI(claude)를 찾을 수 없습니다.')
    elif request.engine == 'codex':
        if request.style not in STYLES:
            raise ValueError('지원하지 않는 화풍입니다.')
        if not codex_bin():
            raise ValueError('Codex CLI(codex)를 찾을 수 없습니다.')
    else:
        if request.style not in SVG_STYLES:
            raise ValueError('지원하지 않는 화풍입니다.')
        if not claude_bin():
            raise ValueError('Claude CLI(claude)를 찾을 수 없습니다.')
    return jobs.submit(track_id, 'ai_image', request.model_dump())


def candidate(track, candidate_id):
    item = next((c for c in track.get('ai_images', []) if c['id'] == candidate_id), None)
    if not item:
        raise HTTPException(404, '이미지를 찾을 수 없습니다.')
    return item


@router.get('/api/tracks/{track_id}/ai-images/{candidate_id}')
def candidate_file(track_id: str, candidate_id: str):
    file = store.path(candidate(store.track(track_id), candidate_id)['file'])
    if not file.is_file():
        raise HTTPException(404, '파일을 찾을 수 없습니다.')
    if file.suffix == '.svg':  # 저장 시 정리한 SVG. 화면에서는 <img>로만 쓰고 전역 CSP가 스크립트를 막는다.
        return FileResponse(file, media_type='image/svg+xml')
    return FileResponse(file)


@router.post('/api/tracks/{track_id}/ai-images/{candidate_id}/apply')
def apply_candidate(track_id: str, candidate_id: str):
    with store.LOCK:
        track = store.track(track_id)
        item = candidate(track, candidate_id)
        if item['file'].endswith('.svg'):
            raise ValueError('SVG 후보는 화면에서 JPG로 변환해 적용합니다.')
        if item['target'] == 'i2mv_scene':
            # i2MV 장면 이미지 목록에 추가만 한다. 어느 가사 구간에 넣을지는 화면에서 정한다.
            uid = store.uid()
            dest = store.folder(track_id)/(uid+'.jpg')
            shutil.copy2(store.path(item['file']), dest)
            store.STATE['tracks'][track_id].setdefault('i2mv_assets', {})[uid] = store.relative(dest)
            store.save()
            return {'target': 'i2mv_scene', 'asset': uid, 'url': f'/api/tracks/{track_id}/i2mv/images/{uid}'}
        dest = store.folder(track_id)/(store.uid()+'.jpg')
        shutil.copy2(store.path(item['file']), dest)   # 후보를 지워도 적용한 이미지는 남도록 복사
        rel = store.relative(dest)
        live = store.STATE['tracks'][track_id]
        live.setdefault('asset_originals', {})[item['target']] = rel
        live.setdefault('asset_crops', {}).pop(item['target'], None)
        store.update(track_id, **{item['target']: rel})
        return {'track': store.track(track_id), 'target': item['target']}


@router.delete('/api/tracks/{track_id}/ai-images/{candidate_id}')
def delete_candidate(track_id: str, candidate_id: str):
    with store.LOCK:
        item = candidate(store.track(track_id), candidate_id)
        live = store.STATE['tracks'][track_id]
        live['ai_images'] = [c for c in live['ai_images'] if c['id'] != candidate_id]
        store.save()
        store.path(item['file']).unlink(missing_ok=True)
        return store.track(track_id)


class SampleReference(BaseModel):
    style: str = Field(max_length=40)


@router.post('/api/tracks/{track_id}/ai-reference/sample')
def sample_reference(track_id: str, request: SampleReference):
    """화풍 예시 이미지를 이 곡의 참고 이미지로 불러온다(이후 화풍은 참고 이미지를 따른다)."""
    key = style_key(request.style)
    source = SAMPLES/f'{key}.jpg'
    if not source.is_file():
        raise ValueError('이 화풍의 예시 이미지가 아직 없습니다.')
    with store.LOCK:
        store.track(track_id)
        dest = store.folder(track_id)/(store.uid()+'.jpg')
        shutil.copy2(source, dest)
        store.update(track_id, ai_reference=store.relative(dest), ai_reference_style=key)
        return store.track(track_id)


class ReferenceClass(BaseModel):
    group: str = Field(pattern='^(auto|photo|anime|illust)$')


@router.patch('/api/tracks/{track_id}/ai-reference/class')
def set_reference_class(track_id: str, request: ReferenceClass):
    """참고 이미지의 분류(실사·애니·일러스트)를 사용자가 정한다. auto면 Claude가 읽은 분류를 쓴다."""
    with store.LOCK:
        store.track(track_id)
        live = store.STATE['tracks'][track_id]
        if not live.get('ai_reference'):
            raise ValueError('참고 이미지를 먼저 등록해 주세요.')
        info = live.get('ai_reference_class') or {}
        if info.get('file') != live['ai_reference']:
            info = {'file': live['ai_reference'], 'auto': None}
        info['user'] = None if request.group == 'auto' else request.group
        live['ai_reference_class'] = info
        store.save()
        return store.track(track_id)


@router.delete('/api/tracks/{track_id}/ai-reference')
def clear_reference(track_id: str):
    with store.LOCK:
        store.track(track_id)
        store.STATE['tracks'][track_id].pop('ai_reference', None)
        store.STATE['tracks'][track_id].pop('ai_reference_style', None)
        store.save()
        return store.track(track_id)

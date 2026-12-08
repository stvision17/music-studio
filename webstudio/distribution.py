"""배포 준비: 쇼츠 하이라이트 구간 추천과 YouTube 썸네일 생성."""
from __future__ import annotations

import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path

import numpy as np
from fastapi import APIRouter, Query
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps
from pydantic import BaseModel, Field

from studio.media import decode
from studio.subtitles import parse
from . import flow, jobs, store

router = APIRouter()
RATE = 8000          # 에너지 분석에는 낮은 샘플레이트로 충분하다.
HOP = .25            # 초 단위 분석 간격
PRE_ROLL = .3        # 가사 시작보다 살짝 앞에서 시작
THUMB_SIZE = (1280, 720)


# ---------- 쇼츠 하이라이트 ----------

def loudness_curve(path):
    """HOP 간격의 단기 음량(dB)."""
    audio = decode(path, RATE).mean(axis=0)
    hop = int(RATE*HOP)
    frames = len(audio)//hop
    if frames < 2:
        return np.zeros(1)
    energy = (audio[:frames*hop].reshape(frames, hop)**2).mean(axis=1)
    db = 10*np.log10(energy+1e-10)
    # 1초 이동 평균으로 순간 피크보다 구간의 밀도를 본다.
    return np.convolve(db, np.ones(4)/4, mode='same')


def best_window(curve, duration, length):
    """평균 음량이 가장 높은 length초 구간의 시작(초). 곡 앞 8%는 인트로로 보고 약간 감점."""
    span = max(1, int(round(length/HOP)))
    if span >= len(curve):
        return 0.0
    sums = np.convolve(curve, np.ones(span), mode='valid')/span
    starts = np.arange(len(sums))*HOP
    sums = sums - np.where(starts < duration*.08, 1.5, 0)
    return float(starts[int(np.argmax(sums))])


def snap_to_cue(start, cues, length, duration):
    """가까운 가사 구절 시작에 맞춘다(앞 6초 ~ 뒤 3초 범위)."""
    nearby = [c.start for c in cues if start-6 <= c.start <= start+3]
    if not nearby:
        return start, False
    chosen = min(nearby, key=lambda s: abs(s-start))
    return max(0.0, min(duration-length, chosen-PRE_ROLL)), True


def highlight(track, length):
    duration = float(track.get('analysis', {}).get('duration') or 0)
    if not duration:
        raise ValueError('음원 분석이 끝난 뒤 다시 시도해 주세요.')
    if duration <= length:
        return {'start': 0.0, 'length': round(duration, 1), 'reason': '곡이 짧아 처음부터 끝까지 사용합니다.'}
    source = store.path(track.get('master') or track.get('audition_source') or track['source'])
    start = best_window(loudness_curve(source), duration, length)
    cues = parse(track['srt']) if (track.get('srt') or '').strip() else []
    start, snapped = snap_to_cue(start, cues, length, duration)
    start = round(max(0.0, min(duration-length, start)), 1)
    reason = '곡에서 평균 음량이 가장 높은 구간' + (' · 가사 구절 시작에 맞춤' if snapped else '')
    return {'start': start, 'length': float(length), 'reason': reason}


@router.get('/api/tracks/{track_id}/highlight')
def highlight_route(track_id: str, length: int = Query(60, ge=15, le=180)):
    return highlight(store.track(track_id), length)


# ---------- 썸네일 ----------

@lru_cache(maxsize=32)
def font_file(family, bold=True):
    """Windows 폰트 레지스트리에서 글꼴 파일을 찾는다. 못 찾으면 맑은 고딕."""
    fonts = Path(os.environ.get('WINDIR', 'C:/Windows'))/'Fonts'
    aliases = {'맑은 고딕': 'Malgun Gothic'}
    names = [n.casefold() for n in (family, aliases.get(family, family))]
    if os.name == 'nt':
        import winreg
        matches = []
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(hive, r'SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts') as key:
                    for index in range(winreg.QueryInfoKey(key)[1]):
                        name, filename, _ = winreg.EnumValue(key, index)
                        if any(name.casefold().startswith(n+' ') or name.casefold().startswith(n+' (') for n in names):
                            path = Path(filename) if Path(filename).is_absolute() else fonts/filename
                            if path.is_file() and path.suffix.lower() in ('.ttf', '.otf', '.ttc'):
                                matches.append((name.casefold(), path))
            except OSError:
                continue
        if matches:
            preferred = [p for n, p in matches if ('bold' in n) == bold]
            return str((preferred or [p for _, p in matches])[0])
    for fallback in (('malgunbd.ttf' if bold else 'malgun.ttf'), 'malgun.ttf', 'arial.ttf'):
        if (fonts/fallback).is_file():
            return str(fonts/fallback)
    return None


def load_font(family, size, bold=True):
    path = font_file(family, bold)
    return ImageFont.truetype(path, size) if path else ImageFont.load_default(size)


FALLBACK_FAMILY = '맑은 고딕'


def supports(font, text):
    """글꼴에 text의 글자가 모두 있는지. 없는 글자는 '빈 네모'(notdef)로 그려지므로 그 모양과 비교한다."""
    def glyph(char):
        image = Image.new('L', (font.size*2, font.size*2))
        ImageDraw.Draw(image).text((font.size//2, font.size//4), char, font=font, fill=255)
        return image.tobytes()
    missing = glyph('\U0010FFFD')
    return all(char.isspace() or ord(char) < 128 or glyph(char) != missing for char in set(text))


def family_for(text, family):
    """고른 글꼴에 한글 등이 없으면(예: Segoe UI) 맑은 고딕으로 바꾼다."""
    return family if supports(load_font(family, 40), text) else FALLBACK_FAMILY


def wrap(draw, text, font, width, max_lines):
    """단어 단위로 줄바꿈, 한 단어가 너무 길면 글자 단위로 자른다."""
    lines, line = [], ''
    for word in text.split():
        trial = (line+' '+word).strip()
        if draw.textlength(trial, font=font) <= width:
            line = trial
            continue
        if line:
            lines.append(line)
        line = ''
        for char in word:
            if draw.textlength(line+char, font=font) <= width:
                line += char
            else:
                lines.append(line)
                line = char
    if line:
        lines.append(line)
    return lines if len(lines) <= max_lines else None


def fit_text(draw, text, family, width, sizes, max_lines):
    for size in sizes:
        font = load_font(family, size)
        lines = wrap(draw, text, font, width, max_lines)
        if lines:
            return font, lines
    font = load_font(family, sizes[-1])
    return font, (wrap(draw, text, font, width, 99) or [text])[:max_lines]


def cover_image(track):
    key = next((k for k in COVER_KEYS if track.get(k)), None)
    if not key or not store.path(track[key]).is_file():
        raise ValueError('썸네일에 쓸 앨범 커버나 배경 이미지를 먼저 등록해 주세요.')
    with Image.open(store.path(track[key])) as raw:
        return ImageOps.exif_transpose(raw).convert('RGB')


def make_thumbnail(cover, title, subtitle, family, accent=(240, 179, 108)):
    width, height = THUMB_SIZE
    canvas = ImageOps.fit(cover, THUMB_SIZE, Image.LANCZOS).filter(ImageFilter.GaussianBlur(28))
    canvas = Image.blend(canvas, Image.new('RGB', THUMB_SIZE, (8, 9, 12)), .55)
    # 왼쪽 커버
    box = 560
    art = ImageOps.contain(cover, (box, box), Image.LANCZOS)
    x, y = 72 + (box-art.width)//2, (height-art.height)//2
    shadow = Image.new('L', THUMB_SIZE, 0)
    ImageDraw.Draw(shadow).rounded_rectangle((x+10, y+18, x+art.width+10, y+art.height+18), 28, fill=170)
    canvas.paste((0, 0, 0), mask=shadow.filter(ImageFilter.GaussianBlur(22)))
    mask = Image.new('L', art.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, art.width, art.height), 24, fill=255)
    canvas.paste(art, (x, y), mask)
    # 오른쪽 제목
    draw = ImageDraw.Draw(canvas)
    left, right = 72+box+64, width-72
    title_font, lines = fit_text(draw, title, family_for(title, family), right-left, (84, 76, 68, 60, 52, 46, 40), 3)
    sub_font = load_font(family_for(subtitle, family), 34, bold=False)
    line_h = int(title_font.size*1.22)
    block = line_h*len(lines) + (24+48 if subtitle else 0) + 30
    top = (height-block)//2
    draw.rounded_rectangle((left, top, left+64, top+8), 4, fill=accent)
    top += 30
    for line in lines:
        draw.text((left+3, top+4), line, font=title_font, fill=(0, 0, 0))
        draw.text((left, top), line, font=title_font, fill=(248, 246, 242))
        top += line_h
    if subtitle:
        draw.text((left, top+24), subtitle, font=sub_font, fill=accent)
    return canvas


THUMB_VERSION = 'hangul-fallback-v1'
COVER_KEYS = ('album_cover', 'playlist_image', 'shorts_image', 'image')


def thumb_family(track):
    profile = track.get('video_profiles', {}).get('lyric', {}) or track.get('video_profiles', {}).get('shorts', {})
    return profile.get('title_font') or '맑은 고딕'


def thumb_signature(track, title=None, subtitle='내맘플리'):
    """썸네일 재료(커버 파일·제목·부제·폰트)의 지문. 만든 뒤 바뀌었는지 비교한다."""
    key = next((k for k in COVER_KEYS if track.get(k)), None)
    values = [key, track.get(key) if key else None, title or track['name'], subtitle, thumb_family(track), THUMB_VERSION]
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()[:20]


class ThumbnailRequest(BaseModel):
    title: str = Field('', max_length=150)   # 곡 이름(최대 150자)을 그대로 받을 수 있게
    subtitle: str = Field('내맘플리', max_length=60)


@router.post('/api/tracks/{track_id}/thumbnail')
def thumbnail_route(track_id: str, request: ThumbnailRequest):
    track = store.track(track_id)
    if track.get('archived'):
        raise ValueError('보관된 곡입니다. 복원한 뒤 만들어 주세요.')
    flow.require(track, 'export')   # 파일 제작(썸네일 포함)은 '작업 완료' 뒤에만
    title, subtitle = request.title.strip() or track['name'], request.subtitle.strip()
    image = make_thumbnail(cover_image(track), title, subtitle, thumb_family(track))
    folder = store.folder(track_id)/'renders'/('thumbnail-'+store.uid())
    folder.mkdir(parents=True)
    output = folder/'thumbnail.jpg'
    image.save(output, quality=92)
    jobs.add_output(track_id, output, 'jpg', None, {'profile': 'thumbnail', 'size': list(THUMB_SIZE)})
    store.update(track_id, thumbnail=store.relative(output), thumbnail_signature=thumb_signature(track, title, subtitle))
    return store.track(track_id)

"""스타일 문구 -> bitwize 장르 (순수 함수)."""
from __future__ import annotations

import os
import re
from functools import cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
_TOOLS = Path(os.environ.get('SUNO_MASTERING_TOOLS', ROOT / 'tools' / 'mastering'))
BITWIZE_ROOT = _TOOLS / 'bitwize' / '0.104.1'
PRESETS = BITWIZE_ROOT / 'tools' / 'mastering' / 'genre-presets.yaml'

BROAD = {'pop', 'rock', 'electronic', 'hip-hop', 'hiphop', 'rnb', 'jazz', 'folk', 'metal', 'punk', 'country'}
DEFAULT_GENRE = 'pop'
DEFAULT_CLICK_RATIO = 6.0


def _norm(s: str) -> str:
    return re.sub(r'[-_\s]', '', s.lower())


@cache
def _presets() -> dict:
    data = yaml.safe_load(PRESETS.read_text(encoding='utf-8')) or {}
    return data.get('genres') or {}


def genres() -> list[str]:
    return list(_presets())


def click_ratio(genre: str) -> float:
    preset = _presets().get(genre) or {}
    try:
        return float(preset.get('click_peak_ratio', DEFAULT_CLICK_RATIO))
    except (TypeError, ValueError):
        return DEFAULT_CLICK_RATIO


def target_lufs(genre: str) -> float | None:
    """장르 프리셋의 target_lufs. 없거나 숫자가 아니면 None."""
    preset = _presets().get(genre) or {}
    try:
        value = preset.get('target_lufs')
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


@cache
def _pattern(name: str) -> re.Pattern:
    chars = [re.escape(c) for c in _norm(name)]
    body = r'[-_\s]*'.join(chars)
    return re.compile(r'(?<![a-z0-9])' + body + r'(?![a-z0-9])')


# Suno 스타일의 제외 표시: '-trot', '‑trot'(U+2011), '–trot', 'no trot', 'without trot'
_NEGATIVE = re.compile(r'^\s*(?:[-‐-―−]|no\s|without\s|not\s)', re.I)


def split_style(style: str) -> tuple[str, list[str]]:
    """쉼표·세미콜론으로 나눈 조각 중 제외 표시가 붙은 것을 떼어 낸다 → (남은 문구, 제외한 조각들)."""
    keep, drop = [], []
    for part in re.split(r'[,;\n]', style or ''):
        if not part.strip():
            continue
        if _NEGATIVE.match(part):
            drop.append(_NEGATIVE.sub('', part).strip())
        else:
            keep.append(part)
    return ','.join(keep), drop


def pick_genre(style: str) -> dict:
    text, excluded = split_style(style)
    text = text.lower()
    hits = []  # (position, genre)
    for name in genres():
        if not _norm(name):
            continue
        m = _pattern(name).search(text)
        if m:
            hits.append((m.start(), name))
    hits.sort(key=lambda h: h[0])  # sort is stable: ties keep file order
    found = [n for _, n in hits]
    if not found:
        return {'genre': DEFAULT_GENRE, 'found': [], 'fallback': True, 'excluded': excluded}
    # 1. 다른 걸린 이름에 포함되는 짧은 이름은 버린다
    keep = [n for n in found
            if not any(o != n and _norm(n) != _norm(o) and _norm(n) in _norm(o) for o in found)]
    # 2. 넓은 장르는 다른 장르가 남아 있으면 버린다
    narrow = [n for n in keep if n not in BROAD]
    if narrow:
        keep = narrow
    # 3. 문구에서 먼저 나온 것(Suno 스타일은 대표 장르를 맨 앞에 쓴다)
    return {'genre': keep[0], 'found': found, 'fallback': False, 'excluded': excluded}

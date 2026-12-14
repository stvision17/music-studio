from __future__ import annotations

import math
import re
from pathlib import Path

from .media import Cancelled, decode
from .project import Cue

STAMP = r'\d{1,3}:\d{2}:\d{2}[,.]\d{1,3}'
TIME_LINE = re.compile(rf'^\s*({STAMP})\s*(?:-->|,)\s*({STAMP})\s*$')


def seconds(value: str) -> float:
    value = value.strip().replace(',', '.')
    if ':' not in value:
        return float(value)
    parts = value.split(':')
    if len(parts) == 2:
        return float(parts[0])*60 + float(parts[1])
    return float(parts[0])*3600 + float(parts[1])*60 + float(parts[2])


def timestamp(value: float, ass=False) -> str:
    n = max(0, round(value * (100 if ass else 1000)))
    factor = 100 if ass else 1000
    h, n = divmod(n, 3600*factor)
    m, n = divmod(n, 60*factor)
    s, fraction = divmod(n, factor)
    return f'{h}:{m:02}:{s:02}.{fraction:02}' if ass else f'{h:02}:{m:02}:{s:02},{fraction:03}'


def read_text(path) -> str:
    raw = Path(path).read_bytes()
    if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
        return raw.decode('utf-16')
    for encoding in ('utf-8-sig', 'cp949'):
        try:
            return raw.decode(encoding)
        except UnicodeError:
            pass
    raise ValueError('자막 텍스트 인코딩을 읽을 수 없습니다. UTF-8로 저장해 주세요.')


def parse(text: str) -> list[Cue]:
    cues, current, content = [], None, []
    lines = text.replace('\r', '').lstrip('\ufeff').split('\n')
    for i, line in enumerate(lines):
        match = TIME_LINE.match(line)
        if match:
            if current is not None:
                cues.append(Cue(*current, '\n'.join(content).strip()))
            current = (seconds(match[1]), seconds(match[2]))
            content = []
        elif current is not None:
            if line.strip().isdigit() and i+1 < len(lines) and TIME_LINE.match(lines[i+1]):
                continue
            if line.strip():
                content.append(line.strip())
    if current is not None:
        cues.append(Cue(*current, '\n'.join(content).strip()))
    if not cues:
        raise ValueError('시간 정보가 없습니다. 원본 가사 칸에 넣고 자동 배치를 실행하세요.')
    return cues


def validate(cues: list[Cue], duration=0) -> list[str]:
    issues = []
    for i, cue in enumerate(cues):
        if not math.isfinite(cue.start) or not math.isfinite(cue.end) or cue.start < 0 or cue.end <= cue.start:
            issues.append(f'{i+1}번: 시작/종료 시간을 확인하세요.')
        if not cue.text.strip():
            issues.append(f'{i+1}번: 자막이 비어 있습니다.')
        if i and cues[i-1].end > cue.start + .001:
            issues.append(f'{i+1}번: 앞 자막과 시간이 겹칩니다.')
        if duration and cue.end > duration + .05:
            issues.append(f'{i+1}번: 음원 길이를 넘었습니다.')
    return issues


def clamp_ends(cues: list[Cue], duration: float) -> int:
    """Trim only trailing overhangs; keep originals intact and mark review."""
    changed = 0
    for cue in cues:
        if cue.start < duration < cue.end:
            cue.end = round(duration, 3)
            cue.review = True
            changed += 1
    return changed


def fill_short_gaps(cues: list[Cue], threshold=3.) -> int:
    """Extend only the preceding cue, strictly below the threshold (SRT ms)."""
    if not math.isfinite(threshold) or threshold <= 0:
        return 0
    limit = round(threshold*1000)
    count = 0
    for previous, following in zip(cues, cues[1:]):
        gap = round(following.start*1000)-round(previous.end*1000)
        if (0 < gap < limit and previous.start < previous.end and
                following.start < following.end and previous.text.strip() and following.text.strip()):
            previous.end = following.start
            count += 1
    return count


def layout_text(text: str, lines=2, max_chars=26) -> str:
    original = [x.strip() for x in text.strip().splitlines() if x.strip()]
    flat = ' '.join(original)
    if lines == 1:
        return flat
    if len(original) == 2:
        return '\n'.join(original)
    if len(flat) <= max_chars:
        return flat
    candidates = [m.start() for m in re.finditer(' ', flat)]
    cut = min(candidates, key=lambda x: abs(x-len(flat)/2)) if candidates else len(flat)//2
    return flat[:cut].rstrip() + '\n' + flat[cut:].lstrip()


def write_srt(cues, path, lines=2):
    issues = validate(cues)
    if issues:
        raise ValueError('\n'.join(issues[:12]))
    text = '\n\n'.join(f'{i+1}\n{timestamp(c.start)} --> {timestamp(c.end)}\n{c.text.strip() if lines is None else layout_text(c.text, lines)}'
                       for i, c in enumerate(cues)) + '\n'
    Path(path).write_text(text, encoding='utf-8-sig')


def shift(cues, indices, delta, duration=0):
    for i in indices:
        cue = cues[i]
        amount = max(-cue.start, delta)
        if duration:
            amount = min(amount, duration-cue.end)
        cue.start = round(cue.start+amount, 3)
        cue.end = round(cue.end+amount, 3)


def align_lyrics(audio: Path, lyrics: str, model_dir: Path, model_name='small', *, progress=lambda p: None, cancel=None, language='ko'):
    """Known-text forced alignment. Lyrics never leave this computer."""
    import gc
    import stable_whisper
    import torch
    lines = [line.strip() for line in lyrics.splitlines() if line.strip() and not re.fullmatch(r'\[.*\]', line.strip())]
    if not lines:
        raise ValueError('원본 가사를 입력해 주세요. 한 줄에 가사 한 구절을 넣으세요.')
    if cancel and cancel.is_set():
        raise Cancelled()
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    progress(.02)
    model = stable_whisper.load_model(model_name, device=device, download_root=str(model_dir))
    progress(.08)
    def callback(seek, total):
        if cancel and cancel.is_set():
            raise Cancelled('작업을 취소했습니다.')
        progress(.08 + .9 * min(1, seek/max(total, .1)))
    try:
        # Pass decoded mono data to avoid platform path and resampling backends.
        data = decode(audio, rate=16000, cancel=cancel).mean(axis=0)
        result = model.align(data, '\n'.join(lines), language=language, original_split=True,
                             regroup=False, verbose=False, suppress_silence=True,
                             progress_callback=callback, fast_mode=False)
        if result is None or not result.segments:
            raise ValueError('가사를 정렬하지 못했습니다. 가사가 음원과 같은 순서인지 확인하세요.')
        cues = []
        for i, segment in enumerate(result.segments):
            text = lines[i] if len(result.segments) == len(lines) else segment.text.strip()
            words = segment.words or []
            probabilities = [w.probability for w in words if w.probability is not None]
            review = segment.end-segment.start < .2 or segment.end-segment.start > 12
            if probabilities and sum(probabilities)/len(probabilities) < .35:
                review = True
            cues.append(Cue(round(float(segment.start), 3), round(float(max(segment.start+.12, segment.end)), 3), text, bool(review)))
        for i in range(len(cues)-1):
            if cues[i].end > cues[i+1].start:
                cues[i].end = max(cues[i].start+.05, cues[i+1].start)
                cues[i].review = True
        progress(1)
        return cues, {'model': model_name, 'device': device, 'review_count': int(sum(c.review for c in cues)),
                      'line_count': len(lines), 'cue_count': len(cues)}
    finally:
        del model
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()


def to_lrc(cues: list[Cue], title: str = '', artist: str = 'hoons') -> str:
    """LRC 가사: 구절 시작마다 [mm:ss.xx]. 다음 구절까지 비는 동안(간주)은 빈 줄로 가사를 지운다."""
    def stamp(seconds):
        cs = round(seconds * 100)
        return f'[{cs // 6000:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}]'
    rows = [f'[ti:{title}]', f'[ar:{artist}]'] if title else []
    for i, cue in enumerate(cues):
        rows.append(stamp(cue.start) + ' '.join(line.strip() for line in cue.text.splitlines() if line.strip()))
        following = cues[i + 1].start if i + 1 < len(cues) else None
        if following is None or following - cue.end > .5:
            rows.append(stamp(cue.end))
    return '\n'.join(rows) + '\n'

"""사운드 튜너 하위 프로세스. 큰 곡과 무거운 계산을 작업실 서버 밖에 둔다.

python -m webstudio.tuner_worker              표준입력으로 (이름, 인자)를 받아 표준출력으로 답한다(미리듣기·측정)
python -m webstudio.tuner_worker <job.json>   한 곡을 끝까지 처리해 파일로 남기고 끝난다(완성본)
곡을 기억하지 않고 요청마다 파일 경로를 받으므로 여러 화면에서 써도 섞이지 않는다.
"""
from __future__ import annotations

import json
import os
import pickle
import re
import sys
import traceback
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from webstudio import tuner_engine as engine


def spec():
    return dict(steps=engine.STEPS, genres=sorted(engine.MASTER), stems=engine.STEMS)


def analyze(path, genre):
    data, rate = engine.read(path)
    info = engine.analyze(data, rate, genre)
    return dict(info, tone=engine.spectrum(data, rate), playback=engine.playback(info['measure']))


def finished(path, ceiling=-1.0):
    """완성본·기준곡 계측."""
    data, rate = engine.read(path)
    m = engine.measure(data, rate)
    return dict(measure=m, checks=engine.health(data, rate, m, max(ceiling, -1.0)), playback=engine.playback(m),
                spectrum=engine.spectrum(data, rate))


_PARTS = {}   # 마지막으로 다듬은 스템 구간. 볼륨이나 마스터링 값만 바꿀 때 다시 다듬지 않는다


def stem_section(files, genre, notes, start, length, rate):
    key = json.dumps([files, genre, notes, start, length, rate])
    if _PARTS.get('key') != key:
        def load(path):
            data, _, own, _ = engine.section(path, start, length, exact=True)
            return (data if own == rate else resample_poly(data, rate, own, axis=0)), rate   # 옛 곡은 원본이 44.1kHz일 수 있다
        _PARTS.clear()
        parts = [(kind, raw.astype('f4'), done.astype('f4')) for kind, raw, done in engine.stem_parts(load, files, genre, notes)]
        _PARTS.update(key=key, files=json.dumps([files, genre]), parts=parts)
    return _PARTS['parts']


def preview(path, lufs, genre, values, off, start, length, stems=None, notes=None):
    """(정보, 원본·튜닝·깎인 소리를 이은 16비트 PCM). 깎인 소리는 '부드럽게'가 꺼져 있으면 보내지 않는다."""
    piece, lead, rate, start = engine.section(path, start, length)
    mix = fit = None
    if stems:
        parts = stem_section(stems, genre, notes, start, length, rate)
        mix, lufs = engine.stem_mix(parts, genre, values, notes, section=True)
        fit = engine.alike(engine._together([raw for _, raw, _ in parts]), piece)
    before, after, cut, limits = engine.preview(piece, lead, rate, lufs, genre, values, off, mix)
    look = lambda x: dict(lufs=engine.loudness(x, rate), peak=engine.peak_db(x, rate), spectrum=engine.spectrum(x, rate), **engine.stereo(x, rate))
    sounds = [before, after] + ([cut] if cut.any() else [])
    info = dict(start=start, rate=rate, frames=len(after), sounds=len(sounds), before=look(before), after=look(after), limits=limits, fit=fit,
                curve=engine.eq_curve(rate, genre, values, off, bool(stems)))
    return info, b''.join((np.clip(x, -1, 1) * 32767).round().astype('<i2').tobytes() for x in sounds)


def match(tone, wanted, rate, genre, values, off, amount, stems=None, notes=None):
    if stems and _PARTS.get('files') == json.dumps([stems, genre]):   # 스템을 다듬으며 이미 바뀐 음색도 넣는다(마지막으로 들은 구간 기준)
        parts = _PARTS['parts']
        look = lambda x: np.array(engine.spectrum(x, rate))
        tone = np.array(tone) + look(engine.stem_mix(parts, genre, values, notes, section=True)[0]) - look(engine._together([raw for _, raw, _ in parts]))
    values, off = engine.match(tone, wanted, rate, genre, values, off, amount, bool(stems))
    return dict(values=values, off=off)


COMMANDS = dict(spec=spec, preset=engine.preset, analyze=analyze, finished=finished, preview=preview, match=match,
                stem_kind=engine.stem_kind, stem_notes=engine.stem_notes, signature=engine.signature, album=engine.album)


def render(job):
    data, rate = engine.read(job['input'])
    stems, frames = job.get('stems'), len(data)
    if stems:
        parts = engine.stem_parts(engine.read, stems, job['genre'], job['notes'])
        data = engine.fitted(engine.stem_mix(parts, job['genre'], job['values'], job['notes'])[0], frames)
    out = engine.process(data, rate, job['genre'], job['values'], job['off'], stems=bool(stems))[0]
    sf.write(job['output'], out, rate, subtype='PCM_24')
    # 배경 잡음 기준은 절대 크기라 음량을 키우기만 해도 걸린다
    left = [i['name'] for i in engine.issues(out, rate, job['genre']) if i['id'] != 'elevated_noise_floor']
    Path(job['report']).write_text(json.dumps(dict(issues=left), ensure_ascii=False), encoding='utf-8')


def serve():
    out = os.fdopen(os.dup(1), 'wb')
    os.dup2(2, 1)   # Bitwize가 화면에 찍는 글이 답에 섞이지 않게
    while True:
        try:
            name, args = pickle.load(sys.stdin.buffer)
        except EOFError:
            return
        try:
            answer = 'ok', COMMANDS[name](**args)
        except Exception as error:
            text = str(error)
            if not (isinstance(error, ValueError) and re.search('[가-힣]', text)):
                traceback.print_exc()
                text = '소리를 처리하지 못했습니다. 다른 구간이나 값으로 다시 해 주세요.'
            answer = 'bad', text
        pickle.dump(answer, out)
        out.flush()


if __name__ == '__main__':
    if len(sys.argv) == 2:
        render(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8')))
    else:
        serve()

"""사운드 튜너 서버(이 PC 전용). 곡은 메모리에만 두고 원본 파일은 건드리지 않는다."""
from __future__ import annotations

import io
import json
import re
import struct
import tempfile
import threading
import time
import uuid
from pathlib import Path

import numpy as np
import soundfile as sf
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from studio import media
from . import engine

HERE = Path(__file__).parent
OUTPUTS = HERE / 'outputs'
MAX_BYTES, MAX_SECONDS = 700 * 1024 ** 2, 900
app = FastAPI()
app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost'])
lock = threading.Lock()
song: dict = {}   # shortcut: 한 번에 한 곡만 기억, 여러 창에서 다른 곡을 쓰게 되면 id별 보관으로 바꾼다


class Settings(BaseModel):
    song: str
    genre: str
    values: dict[str, float] = {}
    off: list[str] = []
    start: float = 0
    length: float = 12


@app.exception_handler(ValueError)
async def bad_value(_, error):
    return Response(json.dumps({'detail': str(error)}, ensure_ascii=False), 400, media_type='application/json')


def current(song_id):
    if song.get('id') != song_id:
        raise HTTPException(409, '곡을 다시 열어 주세요.')
    return song


def load(raw: bytes, name: str):
    try:
        data, rate = sf.read(io.BytesIO(raw), always_2d=True)
    except sf.LibsndfileError:   # m4a 등은 ffmpeg로 푼다
        with tempfile.TemporaryDirectory(prefix='soundtuner-') as folder:
            source, wav = Path(folder) / 'source', Path(folder) / 'source.wav'
            source.write_bytes(raw)
            try:
                media.ffmpeg(['-i', str(source), '-vn', '-ac', '2', '-c:a', 'pcm_f32le', str(wav)])
                data, rate = sf.read(wav, always_2d=True)
            except (RuntimeError, sf.LibsndfileError):
                raise ValueError('읽을 수 없는 음원입니다. WAV·MP3·FLAC·M4A를 써 주세요.') from None
    if not 1 <= len(data) / rate <= MAX_SECONDS:
        raise ValueError('1초 이상 15분 이하의 음원을 써 주세요.')
    if rate < 44100:   # 고음 EQ 위치가 들어갈 자리가 필요하다
        raise ValueError('44.1kHz 이상의 음원을 써 주세요.')
    return (np.repeat(data, 2, axis=1) if data.shape[1] == 1 else data[:, :2]), rate


@app.get('/api/spec')
def spec():
    return dict(steps=engine.STEPS, genres=sorted(engine.MASTER))


@app.get('/api/preset')
def preset(genre: str):
    return engine.preset(genre)


@app.post('/api/open')
async def open_song(request: Request, name: str, genre: str):
    engine.preset(genre)
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > MAX_BYTES:
            raise HTTPException(413, '파일이 너무 큽니다(700MB까지).')

    def work():
        data, rate = load(bytes(raw), name)
        info = engine.analyze(data, rate, genre)
        with lock:
            song.clear()
            song.update(id=uuid.uuid4().hex, name=Path(name).stem, data=data, rate=rate, lufs=info['lufs'])
            return dict(id=song['id'], name=song['name'], **info)
    return await run_in_threadpool(work)


@app.post('/api/preview')
def preview(s: Settings):
    """[JSON 길이 4바이트][JSON][원본 float32][튜닝 float32]. 두 소리는 좌우가 번갈아 든 PCM."""
    with lock:
        x = current(s.song)
        rate = x['rate']
        start, before, after = engine.preview(x['data'], rate, x['lufs'], s.genre, s.values, s.off,
                                              s.start, min(max(s.length, 4), 30))
    info = dict(start=start, rate=rate, frames=len(after),
                before=dict(lufs=engine.loudness(before, rate), peak=engine.peak_db(before, rate), spectrum=engine.spectrum(before, rate)),
                after=dict(lufs=engine.loudness(after, rate), peak=engine.peak_db(after, rate), spectrum=engine.spectrum(after, rate)),
                curve=engine.eq_curve(rate, s.genre, s.values, s.off))
    head = json.dumps(info).encode()
    head += b' ' * (-len(head) % 4)
    return Response(struct.pack('<I', len(head)) + head + before.astype('<f4').tobytes() + after.astype('<f4').tobytes(),
                    media_type='application/octet-stream')


@app.post('/api/render')
def render(s: Settings):
    with lock:
        x = current(s.song)
        data, rate, name = x['data'], x['rate'], x['name']
        out = engine.process(data, rate, s.genre, s.values, s.off)
        OUTPUTS.mkdir(exist_ok=True)
        safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(' .')[:80] or '곡'
        target = OUTPUTS / f'{safe} 튜닝 {time.strftime("%m%d-%H%M%S")}.wav'
        sf.write(target, out, rate, subtype='PCM_24')
        target.with_suffix('.json').write_text(s.model_dump_json(indent=1, exclude={'song', 'start', 'length'}), encoding='utf-8')
    return dict(file=target.name, path=str(target), lufs=engine.loudness(out, rate), peak=engine.peak_db(out, rate),
                # 배경 잡음 기준은 절대 크기라 음량을 키우기만 해도 걸린다
                issues=[i['name'] for i in engine.issues(out, rate, s.genre) if i['id'] != 'elevated_noise_floor'])


@app.get('/api/output/{file}')
def output(file: str):
    path = OUTPUTS / file
    if path.parent != OUTPUTS or path.suffix != '.wav' or not path.is_file():
        raise HTTPException(404, '파일이 없습니다.')
    return FileResponse(path, filename=file)


@app.middleware('http')
async def fresh(request, call_next):
    response = await call_next(request)
    response.headers['Cache-Control'] = 'no-cache'
    return response


app.mount('/', StaticFiles(directory=HERE / 'static', html=True))

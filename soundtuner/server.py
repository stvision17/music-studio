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
MAX_FRAMES = MAX_SECONDS * 96000   # 풀었을 때 약 1.4GB(스테레오). 192kHz는 7분 30초까지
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


def read(source):
    """머리글의 길이·채널을 먼저 보고 푼다(작은 압축 파일이 메모리를 다 쓰지 않게)."""
    with sf.SoundFile(source) as audio:
        rate = audio.samplerate
        if not 44100 <= rate <= 192000 or audio.channels > 2:   # 44.1kHz 미만은 고음 EQ 자리가 없다
            raise ValueError('44.1~192kHz 모노·스테레오 음원을 써 주세요.')
        if not rate <= audio.frames <= MAX_SECONDS * rate:
            raise ValueError('1초 이상 15분 이하의 음원을 써 주세요.')
        if audio.frames > MAX_FRAMES:
            raise ValueError('음원이 너무 큽니다. 96kHz 이하로 바꿔서 열어 주세요.')
        return audio.read(MAX_FRAMES, always_2d=True), rate


def load(raw: bytes):
    try:
        data, rate = read(io.BytesIO(raw))
    except sf.LibsndfileError:   # m4a 등은 ffmpeg로 푼다
        with tempfile.TemporaryDirectory(prefix='soundtuner-') as folder:
            source, wav = Path(folder) / 'source', Path(folder) / 'source.wav'
            source.write_bytes(raw)
            try:
                # 재생목록(HLS 등)으로 꾸민 파일이 다른 주소·파일을 읽지 못하게 형식과 경로를 제한한다
                media.ffmpeg(['-protocol_whitelist', 'file', '-format_whitelist', 'mov,mp3,aac,ogg,matroska,flac,wav',
                              '-i', str(source), '-vn', '-ac', '2', '-t', str(MAX_SECONDS + 1), '-c:a', 'pcm_f32le', str(wav)])
                data, rate = read(wav)
            except (RuntimeError, sf.LibsndfileError):
                raise ValueError('읽을 수 없는 음원입니다. WAV·MP3·FLAC·M4A를 써 주세요.') from None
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
        data, rate = load(bytes(raw))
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
async def guard(request, call_next):
    origin = request.headers.get('origin')
    if origin and origin != f'http://{request.headers.get("host")}':   # 다른 웹사이트가 보낸 요청
        return Response(status_code=403)
    response = await call_next(request)
    response.headers['Cache-Control'] = 'no-cache'
    return response


app.mount('/', StaticFiles(directory=HERE / 'static', html=True))

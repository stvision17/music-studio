"""사운드 튜너: 미리듣기·측정은 상주 하위 프로세스에 묻고, 완성본은 작업(jobs, kind='tuner')으로 만든다."""
from __future__ import annotations

import json
import pickle
import struct
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, File, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field

from studio import media
from studio.audio import measure
from studio.reference import reference_library
from . import bitwize_engine, bitwize_genre, store
from .dsp import signature

router = APIRouter(prefix='/api/tuner')


def worker_env(work):
    """임시 파일도 work 안에 만들게 한다. 취소로 프로세스가 죽어도 폴더째 지워진다."""
    return {**bitwize_engine._env(work), 'TEMP': str(work), 'TMP': str(work)}


LOW = getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)   # 재생·영상 제작이 끊기지 않게
MODULE = 'webstudio.tuner_worker'


class Worker:
    """한 번에 한 가지만 계산한다. 멈추면 끄고 다음 요청 때 새로 켠다."""
    IDLE, TIMEOUT = 300, 240

    def __init__(self):
        self.lock, self.process, self.timer, self.home = threading.Lock(), None, None, None

    def call(self, name, **args):
        with self.lock:
            if self.timer:
                self.timer.cancel()
            if self.process is None or self.process.poll() is not None:
                self._start()
            guard = threading.Timer(self.TIMEOUT, self.process.kill)
            guard.start()
            try:
                pickle.dump((name, args), self.process.stdin)
                self.process.stdin.flush()
                kind, answer = pickle.load(self.process.stdout)
            except (EOFError, OSError, pickle.UnpicklingError):
                self._stop()
                raise ValueError('소리 처리가 멈췄습니다. 다시 시도해 주세요.') from None
            finally:
                guard.cancel()
                self.timer = threading.Timer(self.IDLE, self.stop)
                self.timer.daemon = True
                self.timer.start()
        if kind == 'bad':
            raise ValueError(answer)
        return answer

    def _start(self):
        reason = bitwize_engine.missing()
        if reason:
            raise ValueError(reason)
        self.home = self.home or tempfile.TemporaryDirectory(prefix='suno-tuner-home-', ignore_cleanup_errors=True)
        self.process = subprocess.Popen([str(bitwize_engine._interpreter()), '-m', MODULE], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        cwd=bitwize_engine.ROOT, env=worker_env(Path(self.home.name)), creationflags=media.FLAGS | LOW)

    def _stop(self):
        if self.process:
            self.process.kill()
            self.process.wait()
            self.process.stdin.close()
            self.process.stdout.close()
            self.process = None

    def stop(self):
        with self.lock:
            self._stop()


WORKER, ANALYST = Worker(), Worker()   # 미리듣기 / 곡 전체 측정: 다른 화면이 곡을 여는 동안에도 미리듣기가 기다리지 않게
_KNOWN: dict = {}   # (무엇, 파일, 고친 시각, 피크 한계) -> 측정값. 곡 전체를 다시 재지 않는다
_MEASURING = threading.Lock()


def known(name, path, **args):
    key = name, str(path), path.stat().st_mtime_ns, args.get('ceiling')
    found = _KNOWN.get(key)
    if found is None:
        with _MEASURING:   # 같은 곡을 두 번 재지 않게 차례가 오면 다시 본다
            found = _KNOWN.get(key)
            if found is None:
                # M4A·AAC 완성본은 libsndfile이 못 읽는다. WAV가 아니면 풀어서 잰다(원본은 분석 때 만든 WAV 사본을 쓴다)
                decode = name == 'finished' and path.suffix.lower() != '.wav'
                found = measured(path, **args) if decode else ANALYST.call(name, path=str(path), **args)
                _KNOWN[key] = found
                while len(_KNOWN) > 64:
                    _KNOWN.pop(next(iter(_KNOWN)))
    return found


def open_track(track_id):
    track = store.track(track_id)
    if track.get('archived'):
        raise ValueError('보관된 곡입니다. 음원 보관함에서 복원한 뒤 열어 주세요.')
    if not track.get('analysis'):
        raise ValueError('음원 분석이 끝난 뒤 열어 주세요.')
    return track


def source_of(track):
    """튜닝할 소리: 48kHz 청취용 사본이 있으면 그것(원본이 MP3 등이어도 구간만 읽을 수 있다), 없으면 원본."""
    for name in ('audition_source', 'source'):
        path = store.path(track[name]) if track.get(name) else None
        if path and path.is_file():
            return path
    raise ValueError('원본 음원 파일을 찾지 못했습니다.')


def genre_of(track):
    saved = track.get('tuner_settings') or track.get('bitwize_settings') or {}
    return saved.get('genre') or bitwize_genre.pick_genre(track.get('style_prompt') or '')['genre']


Number = Annotated[float, Field(allow_inf_nan=False)]


class Settings(BaseModel):
    genre: str = Field(max_length=40)
    values: dict[str, Number] = Field({}, max_length=80)
    off: list[str] = Field([], max_length=20)


class Preview(Settings):
    start: Number = 0
    length: float = Field(12, ge=4, le=30)


class Match(Settings):
    spectrum: list[Number] = Field(min_length=120, max_length=120)
    amount: float = Field(.6, ge=0, le=1)


@router.get('/spec')
def spec():
    return WORKER.call('spec')


@router.get('/preset')
def preset(genre: str):
    return WORKER.call('preset', genre=genre)


@router.get('/tracks/{track_id}')
def opened(track_id: str):
    track = open_track(track_id)
    genre = genre_of(track)
    info = known('analyze', source_of(track), genre=genre)
    return dict(info, id=track['id'], source=track['source'], genre=genre, saved=track.get('tuner_settings'))


@router.get('/tracks/{track_id}/master')
def master(track_id: str):
    track = open_track(track_id)
    if not track.get('master'):
        raise ValueError('아직 완성본이 없습니다.')
    settings = track.get('tuner_settings') if track.get('master_engine') == 'tuner' else None
    return known('finished', store.path(track['master']), ceiling=(settings or {}).get('values', {}).get('m.ceiling', -1.0))


@router.post('/tracks/{track_id}/preview')
def preview(track_id: str, s: Preview):
    """[JSON 길이 4바이트][JSON][원본][튜닝][깎인 소리]. 소리는 좌우가 번갈아 든 16비트 PCM."""
    track = open_track(track_id)
    path = source_of(track)
    lufs = known('analyze', path, genre=genre_of(track))['lufs']
    info, sound = WORKER.call('preview', path=str(path), lufs=lufs, **s.model_dump())
    head = json.dumps(info).encode()
    head += b' ' * (-len(head) % 4)
    return Response(struct.pack('<I', len(head)) + head + sound, media_type='application/octet-stream')


@router.post('/tracks/{track_id}/match')
def match(track_id: str, s: Match):
    track = open_track(track_id)
    info = known('analyze', source_of(track), genre=genre_of(track))
    return WORKER.call('match', tone=info['tone'], rate=info['rate'], wanted=s.spectrum, **s.model_dump(exclude={'spectrum'}))


@router.get('/reference')
def reference(kind: Literal['track', 'library'], id: str):
    """기준곡: 작업실 곡의 완성본(없으면 원본) 또는 내장 기준곡."""
    if kind == 'track':
        track = open_track(id)
        return dict(known('finished', store.path(track['master']) if track.get('master') else source_of(track)), name=track['name'])
    path = next((r['path'] for r in reference_library() if r['name'] == id), None)
    if not path:
        raise ValueError('기준곡을 찾지 못했습니다.')
    return dict(measured(Path(path)), name=id)


def measured(path, **args):
    """어떤 형식이든 48kHz WAV로 풀어서 잰다."""
    with tempfile.TemporaryDirectory(prefix='suno-tuner-') as folder:
        wav = Path(folder)/'reference.wav'
        try:
            # 재생목록(HLS 등)으로 꾸민 파일이 다른 주소·파일을 읽지 못하게 형식과 경로를 제한한다
            media.ffmpeg(['-protocol_whitelist', 'file', '-format_whitelist', 'mov,mp3,aac,ogg,matroska,flac,wav,aiff',
                          '-i', str(path), '-vn', '-ac', '2', '-ar', '48000', '-t', '901', '-c:a', 'pcm_f32le', str(wav)])
        except RuntimeError:
            raise ValueError('읽을 수 없는 음원입니다. WAV·MP3·FLAC·M4A를 써 주세요.') from None
        return ANALYST.call('finished', path=str(wav), **args)


@router.post('/reference')
async def reference_file(file: UploadFile = File(...)):
    from .server import save_upload
    with tempfile.TemporaryDirectory(prefix='suno-tuner-') as folder:
        path = Path(folder)/('upload'+Path(file.filename or '').suffix.lower()[:8])
        await save_upload(file, path)
        return dict(await run_in_threadpool(measured, path), name=Path(file.filename or '기준곡').stem)


def render(job_id, track, options, work, cancel):
    """원본 전체를 튜닝해 완성본으로 넣는다. 실패·취소하면 곡은 그대로다."""
    from . import jobs
    settings = Settings(**options['tuner']).model_dump()
    # 청취용 사본은 정수라 0dB를 넘는 부분이 잘려 있다. 완성본은 원본을 실수로 풀어 만든다
    source = store.path(track['source'])
    if not source.is_file():
        raise ValueError('원본 음원 파일을 찾지 못했습니다.')
    before = track['analysis']
    if before['lufs'] is None:
        raise ValueError('무음은 튜닝할 수 없습니다. 다른 음원을 선택해 주세요.')
    jobs.progress(job_id, .05, '원본 읽는 중')
    ready = work/'source.wav'
    media.ffmpeg(['-i', str(source), '-vn', '-ac', '2', '-ar', '48000', '-c:a', 'pcm_f32le', str(ready)], cancel=cancel)
    result, notes, job = work/'master.wav', work/'tuner.json', work/'job.json'
    job.write_text(json.dumps(dict(settings, input=str(ready), output=str(result), report=str(notes))), encoding='utf-8')
    jobs.progress(job_id, .15, '사운드 튜너 설정으로 곡 전체를 처리하는 중')
    media.run([bitwize_engine._interpreter(), '-m', MODULE, job], cancel=cancel, cwd=bitwize_engine.ROOT, env=worker_env(work))
    ready.unlink(missing_ok=True)
    jobs.progress(job_id, .85, '완성본 음량·피크 확인 중')
    after = measure(media.decode(result, cancel=cancel))
    if cancel.is_set():
        raise media.Cancelled()
    keep = ('lufs', 'true_peak_db', 'duration')
    report = dict(engine='tuner', genre=settings['genre'], before={k: before[k] for k in keep}, after=after, target_lufs=after['lufs'],
                  issues=json.loads(notes.read_text(encoding='utf-8'))['issues'], settings=settings, note='사운드 튜너로 만든 완성본입니다.')
    values = dict(master_engine='tuner', tuner_settings=settings)
    with store.LOCK:
        now = store.track(track['id'])
        values['master_signature'] = signature(now['settings'], now.get('reference_file'), {**now, **values})
        previous, old_master = now.get('bitwize_candidate'), now.get('master')
        jobs.add_output(track['id'], result, 'wav', values['master_signature'], report)
        store.update(track['id'], master=store.relative(result), master_report=report, report_file=None, mp3=None, video=None,
                     bitwize_settings=None, bitwize_candidate=None, **values)
    jobs.drop_candidate_folder(track['id'], previous, keep=old_master)

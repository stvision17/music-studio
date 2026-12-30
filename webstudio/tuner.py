"""사운드 튜너: 미리듣기·측정은 상주 하위 프로세스에 묻고, 완성본은 작업(jobs, kind='tuner')으로 만든다."""
from __future__ import annotations

import json
import pickle
import shutil
import struct
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from fastapi import APIRouter, File, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field

from studio import media
from studio.audio import measure
from studio.reference import prepare_reference, reference_library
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
    key = name, str(path), path.stat().st_mtime_ns, args.get('ceiling'), json.dumps(args) if name == 'stem_notes' else None
    found = _KNOWN.get(key)
    if found is None:
        with _MEASURING:   # 같은 곡을 두 번 재지 않게 차례가 오면 다시 본다
            found = _KNOWN.get(key)
            if found is None:
                # M4A·AAC 완성본은 libsndfile이 못 읽는다. WAV가 아니면 풀어서 잰다(원본은 분석 때 만든 WAV 사본을 쓴다)
                if name == 'stem_notes':
                    found = ANALYST.call(name, **args)
                elif name != 'analyze' and path.suffix.lower() != '.wav':
                    found = measured(path, name, **args)
                else:
                    found = ANALYST.call(name, path=str(path), **args)
                _KNOWN[key] = found
                while len(_KNOWN) > 512:   # 여러 곡 음량을 볼 때 곡마다 하나씩 쌓인다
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
    stems: dict[str, str] = Field({}, max_length=40)   # 스템 파일 id -> 악기. 비어 있으면 원본 통째로 다듬는다

    def saved(self):
        """곡에 남길 모양. 쓰지 않는 기능은 적지 않아 예전에 만든 완성본의 설정과 모양이 같다."""
        return {k: v for k, v in self.model_dump().items() if v or k in ('genre', 'values', 'off')}


class Render(Settings):
    follow: str = Field('', max_length=300)   # 'library:이름' | 'track:곡 id' | 'file:올린 파일'. 있으면 튜너 값 대신 이 곡을 통째로 따라간다


class Preview(Settings):
    start: Number = 0
    length: float = Field(12, ge=4, le=30)
    aac: bool = False


class Match(Settings):
    spectrum: list[Number] = Field(min_length=120, max_length=120)
    amount: float = Field(.6, ge=0, le=1)


@router.get('/spec')
def spec():
    return WORKER.call('spec')


@router.get('/preset')
def preset(genre: str, stems: bool = False):
    return WORKER.call('preset', genre=genre, stems=stems)


@router.get('/tracks/{track_id}')
def opened(track_id: str):
    track = open_track(track_id)
    genre = genre_of(track)
    info = known('analyze', source_of(track), genre=genre)
    return dict(info, id=track['id'], source=track['source'], genre=genre, saved=track.get('tuner_settings'),
                stems=stem_list(track))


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
    info, sound = WORKER.call('preview', path=str(path), lufs=lufs, **{**s.model_dump(exclude={'aac'}), **stem_args(track, s)})
    if s.aac:
        info, sound = through_aac(info, sound)
    head = json.dumps(info).encode()
    head += b' ' * (-len(head) % 4)
    return Response(struct.pack('<I', len(head)) + head + sound, media_type='application/octet-stream')


@router.post('/tracks/{track_id}/match')
def match(track_id: str, s: Match):
    track = open_track(track_id)
    info = known('analyze', source_of(track), genre=genre_of(track))
    return WORKER.call('match', tone=info['tone'], rate=info['rate'], wanted=s.spectrum, **{**s.model_dump(exclude={'spectrum'}), **stem_args(track, s)})


@router.get('/reference')
def reference(kind: Literal['track', 'library'], id: str):
    """기준곡: 작업실 곡의 완성본(없으면 원본) 또는 내장 기준곡."""
    path, name = reference_path(kind, id)
    return dict(known('finished', path) if kind == 'track' else measured(path), name=name)


def reference_path(kind, id):
    if kind == 'track':
        track = open_track(id)
        return store.path(track['master']) if track.get('master') else source_of(track), track['name']
    path = next((r['path'] for r in reference_library() if r['name'] == id), None)
    if not path:
        raise ValueError('기준곡을 찾지 못했습니다.')
    return Path(path), id


def unpack(path, wav, codec='pcm_f32le', channels=('-ac', '2')):
    """올린 음원을 48kHz 스테레오로 푼다. 재생목록(HLS 등)으로 꾸민 파일이 다른 주소·파일을 읽지 못하게 형식과 경로를 제한한다."""
    try:
        media.ffmpeg(['-protocol_whitelist', 'file', '-format_whitelist', 'mov,mp3,aac,ogg,matroska,flac,wav,aiff',
                      '-i', str(path), '-vn', *channels, '-ar', '48000', '-t', '901', '-c:a', codec, str(wav)])
    except RuntimeError:
        raise ValueError('읽을 수 없는 음원입니다. WAV·MP3·FLAC·M4A를 써 주세요.') from None


def measured(path, name='finished', **args):
    """어떤 형식이든 48kHz WAV로 풀어서 잰다."""
    with tempfile.TemporaryDirectory(prefix='suno-tuner-') as folder:
        wav = Path(folder)/'reference.wav'
        unpack(path, wav)
        return ANALYST.call(name, path=str(wav), **args)


def through_aac(info, sound):
    """원본·튜닝을 블루투스처럼 128kbps AAC로 만들었다가 다시 푼 소리로 바꾼다. 피크는 푼 뒤에 다시 잰다."""
    size, parts = info['frames'] * 4, []
    with tempfile.TemporaryDirectory(prefix='suno-tuner-') as folder:
        raw, packed = Path(folder)/'in.raw', Path(folder)/'packed.m4a'
        for k, side in enumerate(('before', 'after')):
            raw.write_bytes(sound[k*size:(k+1)*size])
            media.ffmpeg(['-f', 's16le', '-ar', str(info['rate']), '-ac', '2', '-i', str(raw), '-c:a', 'aac', '-b:a', '128k', str(packed)])
            data = media.decode(packed, rate=info['rate'])[:, :info['frames']]   # 앞 여백은 m4a에 적혀 있어 풀 때 빠지고, 뒤 여백만 자른다
            data = np.pad(data, ((0, 0), (0, info['frames'] - data.shape[1])))
            now = measure(data, info['rate'])
            info[side].update(lufs=now['lufs'], peak=now['true_peak_db'])
            parts.append((np.clip(data.T, -1, 1) * 32767).round().astype('<i2').tobytes())
    return info, b''.join(parts) + sound[2*size:]


# ── 스템 ──
def fits(track, stem):
    return stem.get('source') == track['source']   # 음원을 바꾸면 옛 스템은 쓰지 않는다


def stem_list(track):
    return [dict(id=s['id'], name=s['name'], kind=s['kind'], fits=fits(track, s)) for s in track.get('tuner_stems') or []]


def stem_args(track, s):
    """고른 스템을 하위 프로세스에 넘길 모양으로: [(악기, 경로)]와 곡 전체로 잰 값."""
    if not s.stems:
        return {}
    have = {x['id']: x for x in track.get('tuner_stems') or [] if fits(track, x)}
    if not set(s.stems) <= set(have) or not all(store.path(have[i]['file']).is_file() for i in s.stems):
        raise ValueError('스템 파일을 찾지 못했습니다. 스템 목록을 확인해 주세요.')
    files = [(kind, str(store.path(have[i]['file']))) for i, kind in s.stems.items()]
    return dict(stems=files, notes=known('stem_notes', Path(files[0][1]), files=files, genre=s.genre))


def idle_track(track_id):
    track = open_track(track_id)
    with store.LOCK:
        if any(j['track_id'] == track_id and j['status'] in ('queued', 'running') for j in store.STATE['jobs'].values()):
            raise ValueError('이 곡의 작업이 끝난 뒤 다시 해 주세요.')
    return track


@router.post('/tracks/{track_id}/stems')
async def add_stem(track_id: str, file: UploadFile = File(...)):
    """스템 하나를 넣는다. 이름이 같은 스템은 새 것으로 바꾼다."""
    from .server import save_upload
    idle_track(track_id)
    name = Path(file.filename or '스템').stem[:255]
    home = store.folder(track_id)/'stems'
    home.mkdir(exist_ok=True)
    made = home/f'{store.uid()}.flac'   # 무손실로 반쯤 줄인다. 구간만 골라 읽을 수 있다
    try:
        with tempfile.TemporaryDirectory(prefix='suno-tuner-') as folder:
            path = Path(folder)/('upload'+Path(file.filename or '').suffix.lower()[:8])
            await save_upload(file, path)
            # 모노는 모노로 둔다(ffmpeg가 스테레오로 펴면 3dB 작아져 다른 스템과 균형이 틀어진다)
            await run_in_threadpool(unpack, path, made, 'flac', ('-af', 'aformat=channel_layouts=mono|stereo'))
        seconds = await run_in_threadpool(media.duration, made)
        kind = await run_in_threadpool(lambda: WORKER.call('stem_kind', text=name))
        with store.LOCK:
            track = idle_track(track_id)
            stem = dict(id=store.uid(), name=name, kind=kind, file=store.relative(made), source=track['source'])
            if abs(seconds - track['analysis']['duration']) > .5:
                raise ValueError(f"길이({seconds:.1f}초)가 곡({track['analysis']['duration']:.1f}초)과 다릅니다. 같은 곡에서 나눈 스템을 넣어 주세요.")
            old = [s for s in track.get('tuner_stems') or [] if s['name'] == name]
            stems = [s for s in track.get('tuner_stems') or [] if s['name'] != name] + [stem]
            if len(stems) > 40:
                raise ValueError('스템은 40개까지 넣을 수 있습니다.')
            store.update(track_id, tuner_stems=stems)
    except Exception:
        made.unlink(missing_ok=True)
        raise
    await run_in_threadpool(drop_files, old)
    return stem_list(store.track(track_id))


@router.delete('/tracks/{track_id}/stems/{stem_id}')
def remove_stem(track_id: str, stem_id: str):
    with store.LOCK:
        stems = idle_track(track_id).get('tuner_stems') or []
        store.update(track_id, tuner_stems=[s for s in stems if s['id'] != stem_id])
    drop_files([s for s in stems if s['id'] == stem_id])
    return stem_list(store.track(track_id))


def drop_files(stems):
    with WORKER.lock, ANALYST.lock:   # 읽는 중인 파일은 윈도우가 지우지 못하므로 끝나기를 기다린다
        for stem in stems:
            store.path(stem['file']).unlink(missing_ok=True)


# ── 여러 곡 ──
class Album(BaseModel):
    tracks: list[str] = Field(min_length=2, max_length=500)
    anchor: str | None = None


def album_signature(track_id):
    track = open_track(track_id)
    if not track.get('master'):
        raise ValueError(f"‘{track['name']}’은(는) 아직 완성본이 없습니다.")
    return known('signature', store.path(track['master']))


@router.get('/tracks/{track_id}/signature')
def signature_ready(track_id: str):
    """한 곡씩 미리 재 둔다(화면이 몇 번째인지 보여 줄 수 있게)."""
    album_signature(track_id)
    return {'ok': True}


@router.post('/album')
def album(request: Album):
    """고른 곡들의 완성본을 기준곡과 견준다. 아무것도 바꾸지 않는다."""
    ids = list(dict.fromkeys(request.tracks))
    if request.anchor and request.anchor not in ids:
        raise ValueError('기준곡이 고른 곡에 없습니다.')
    found = WORKER.call('album', songs=[album_signature(i) for i in ids], anchor=ids.index(request.anchor) if request.anchor else None)
    return dict(anchor=ids[found['anchor']], rows=[dict(row, id=i) for i, row in zip(ids, found['rows'])])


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
    chosen = Render(**options['tuner'])
    settings = chosen.saved()
    # 청취용 사본은 정수라 0dB를 넘는 부분이 잘려 있다. 완성본은 원본을 실수로 풀어 만든다
    source = store.path(track['source'])
    if not source.is_file():
        raise ValueError('원본 음원 파일을 찾지 못했습니다.')
    before = track['analysis']
    if before['lufs'] is None:
        raise ValueError('무음은 튜닝할 수 없습니다. 다른 음원을 선택해 주세요.')
    result = work/'master.wav'
    if chosen.follow:
        issues = follow(job_id, track, chosen.follow, source, result, work, cancel)
    else:
        issues = tune(job_id, track, chosen, source, result, work, cancel)
    jobs.progress(job_id, .85, '완성본 음량·피크 확인 중')
    after = measure(media.decode(result, cancel=cancel))
    if cancel.is_set():
        raise media.Cancelled()
    keep = ('lufs', 'true_peak_db', 'duration')
    report = dict(engine='tuner', genre=settings['genre'], before={k: before[k] for k in keep}, after=after, target_lufs=after['lufs'],
                  issues=issues, settings=settings, note='사운드 튜너로 만든 완성본입니다.')
    values = dict(master_engine='tuner', tuner_settings=settings)
    with store.LOCK:
        now = store.track(track['id'])
        values['master_signature'] = signature(now['settings'], now.get('reference_file'), {**now, **values})
        previous, old_master = now.get('bitwize_candidate'), now.get('master')
        jobs.add_output(track['id'], result, 'wav', values['master_signature'], report)
        store.update(track['id'], master=store.relative(result), master_report=report, report_file=None, mp3=None, video=None,
                     bitwize_settings=None, bitwize_candidate=None, **values)
    jobs.drop_candidate_folder(track['id'], previous, keep=old_master)


def follow(job_id, track, who, source, result, work, cancel):
    """기준곡의 음색·음량을 통째로 따라간다(Matchering). 튜너의 단계 값은 쓰지 않는다."""
    from . import jobs
    kind, _, name = who.partition(':')
    if kind == 'file':
        if not name or name != track.get('tuner_reference'):
            raise ValueError('올린 기준곡을 찾지 못했습니다. 다시 골라 주세요.')
        path = store.path(name)
    else:
        path = reference_path(kind, name)[0]
    jobs.progress(job_id, .05, '기준곡의 음색·음량을 따라가는 중')
    matched, _ = prepare_reference(source, path, work/'reference', cancel=cancel, progress=lambda p: jobs.progress(job_id, .05+p*.75))
    media.ffmpeg(['-i', str(matched), '-c:a', 'pcm_s24le', str(result)], cancel=cancel)
    shutil.rmtree(work/'reference', ignore_errors=True)
    return []


def tune(job_id, track, chosen, source, result, work, cancel):
    from . import jobs
    jobs.progress(job_id, .05, '원본 읽는 중')
    ready = work/'source.wav'
    media.ffmpeg(['-i', str(source), '-vn', '-ac', '2', '-ar', '48000', '-c:a', 'pcm_f32le', str(ready)], cancel=cancel)
    if chosen.stems:
        jobs.progress(job_id, .1, '스템마다 살펴보는 중')
    notes, job = work/'tuner.json', work/'job.json'
    job.write_text(json.dumps(dict({**chosen.model_dump(), **stem_args(track, chosen)}, input=str(ready), output=str(result), report=str(notes))), encoding='utf-8')
    jobs.progress(job_id, .15, '스템마다 다듬고 합쳐 곡 전체를 처리하는 중' if chosen.stems else '사운드 튜너 설정으로 곡 전체를 처리하는 중')
    media.run([bitwize_engine._interpreter(), '-m', MODULE, job], cancel=cancel, cwd=bitwize_engine.ROOT, env=worker_env(work))
    ready.unlink(missing_ok=True)
    return json.loads(notes.read_text(encoding='utf-8'))['issues']

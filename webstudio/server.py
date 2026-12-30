from __future__ import annotations

import gzip
import hashlib
import ipaddress
import json
import os
import re
import shutil
import socket
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from PIL import Image, ImageOps, UnidentifiedImageError

from studio.audio import measure
from studio.media import decode, probe as _probe
from studio.project import safe_name
from studio.reference import reference_library
from studio.subtitles import parse, to_lrc, validate
from . import auth, bitwize_engine, flow, jobs, store, streams, tuner
from .dsp import Tune, signature
from .tuner import Render as TunerSettings
from .i2mv import rekey_timeline
from .i2mv_plan import rekey_plan

app = FastAPI(title="hoon's music studio", docs_url=None, redoc_url=None)
STATIC = Path(__file__).parent/'static'
AUDIO = {'.wav', '.mp3', '.flac', '.m4a', '.ogg', '.aac', '.aiff', '.aif'}
MAX_UPLOAD = 512 * 1024 * 1024


@app.middleware('http')
async def guard(request: Request, call_next):
    host = request.url.hostname or ''
    allowed = host.lower() in ('localhost', socket.gethostname().lower(), 'testserver')
    is_ip = False
    try:
        addr = ipaddress.ip_address(host)
        allowed, is_ip = addr.is_private or addr.is_loopback, True
    except ValueError:
        pass
    path = request.url.path
    # 터널로 http 접속하면 https 주소로 보낸다(비밀번호·쿠키가 평문으로 오가지 않게). 내부 IP 주소 접속은 그대로.
    if auth.forwarded_proto(request) == 'http' and host and not is_ip:
        return RedirectResponse(str(request.url.replace(scheme='https', port=None)), status_code=308)
    if auth.local_client(request):
        # 이 PC: 비밀번호 없음. 단, 낯선 호스트 이름은 막는다(DNS 리바인딩 방지).
        if not allowed:
            return JSONResponse({'detail': '허용되지 않은 호스트입니다.'}, status_code=400)
    elif not auth.is_public(path):
        # 외부망: 홈페이지·감상 API는 열고, 작업실과 작업실 API는 로그인한 경우에만.
        if not (auth.enabled() and auth.valid(request)):
            if path.rstrip('. ').lower() in ('/studio', '/studio.html'):
                return RedirectResponse('/login?next=/studio', status_code=303)
            message = '로그인이 필요합니다.' if auth.enabled() else \
                '외부에서 작업실을 쓰려면 이 PC에서 먼저 작업실 비밀번호를 설정해 주세요.'
            return JSONResponse({'detail': message}, status_code=401)
    if request.method not in ('GET', 'HEAD', 'OPTIONS'):
        origin = request.headers.get('origin')
        if (origin and urlsplit(origin).netloc != request.url.netloc) or request.headers.get('x-studio-request') != '1':
            return JSONResponse({'detail': '앱 화면에서 다시 시도해 주세요.'}, status_code=403)
        try:
            if int(request.headers.get('content-length', 0)) > MAX_UPLOAD+1024*1024:
                return JSONResponse({'detail': '파일은 최대 512 MB까지 지원합니다.'}, status_code=413)
        except ValueError:
            return JSONResponse({'detail': '잘못된 요청입니다.'}, status_code=400)
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'same-origin'
    if auth.forwarded_proto(request) == 'https':
        response.headers['Strict-Transport-Security'] = 'max-age=31536000'
    response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https://cdn1.suno.ai https://cdn2.suno.ai; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"
    # 쓰지 않는 기기 권한(카메라·마이크·위치 등)은 끄고, 다른 사이트 창·페이지와 섞이지 않게 한다
    response.headers['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()'
    response.headers['Cross-Origin-Opener-Policy'] = 'same-origin'
    response.headers['Cross-Origin-Resource-Policy'] = 'same-origin'
    if request.url.path == '/api/video-fonts/file' and response.status_code == 200:
        response.headers['Cache-Control'] = 'private, max-age=604800'   # 글꼴 파일은 크고 잘 안 바뀐다
    elif re.fullmatch(r'/api/catalog/[^/]+/cover', request.url.path) and response.status_code == 200:
        # 공개 커버만: 주소에 ?v=<파일 경로>가 붙어 내용이 바뀌면 주소도 바뀐다
        response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
    elif re.fullmatch(r'/api/catalog/[^/]+/audio', request.url.path) and request.query_params.get('v') and response.status_code in (200, 206):
        # 가벼운 사본만 ?v=가 붙는다. 듣는 사람의 브라우저에만 저장해, 숨긴 곡이 중간 서버에 남지 않게 한다
        response.headers['Cache-Control'] = 'private, max-age=604800'
    elif request.url.path.startswith('/api/'):
        response.headers['Cache-Control'] = 'no-store'
    else:
        # 화면 파일(HTML/JS/CSS)은 매번 변경 여부를 확인해 배포 후 옛 화면이 남지 않게 한다.
        response.headers['Cache-Control'] = 'no-cache'
    return response


@app.exception_handler(ValueError)
async def value_error(request, error):
    return JSONResponse({'detail': str(error)}, status_code=400)


# 그림이 아니거나 망가진 파일·지나치게 큰 그림은 서버 오류(500)가 아니라 입력 오류로 알린다.
@app.exception_handler(UnidentifiedImageError)
async def bad_image(request, error):
    return JSONResponse({'detail': '이미지 파일을 읽지 못했습니다. PNG·JPG·WebP 파일인지 확인해 주세요.'}, status_code=400)


@app.exception_handler(Image.DecompressionBombError)
async def huge_image(request, error):
    return JSONResponse({'detail': '이미지가 너무 큽니다. 4천만 화소 이하로 줄여 주세요.'}, status_code=400)


def probe(path):
    """ffprobe로 읽지 못하는 파일(오디오가 아니거나 망가진 파일)은 입력 오류로 알린다."""
    try:
        return _probe(path)
    except ValueError:
        raise
    except Exception:
        raise ValueError('오디오 파일을 읽지 못했습니다. 다른 파일을 선택해 주세요.')


@app.get('/api/health')
def health():
    return {'ok': True, 'instance': os.environ.get('TRAY_INSTANCE', 'suno-studio'), 'version': '2.0.0'}


def audio_changed(track, kind):
    """만들어 둔 영상의 소리가 지금 완성본과 다른가."""
    made = {o['file']: o for o in track.get('outputs', [])}
    video, master = made.get(track.get('video_'+kind)), track.get('master')
    if not video or not master:
        return False
    used = (video.get('report') or {}).get('master')
    if used:
        return used != master
    return master in made and made[master]['created'] > video['created']   # 기록을 남기기 전의 영상은 만든 때로 비교한다


@app.get('/api/workspace')
def workspace(request: Request):
    body = json.dumps(workspace_state(), ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
    tag = f'"{hashlib.sha1(body).hexdigest()}"'
    if request.headers.get('if-none-match', '').removeprefix('W/') == tag:
        return Response(status_code=304, headers={'ETag': tag})   # 바뀐 것이 없으면 2MB를 다시 보내지 않는다
    headers = {'ETag': tag, 'Vary': 'Accept-Encoding'}
    if 'gzip' in request.headers.get('accept-encoding', '') and not auth.local_client(request):
        body, headers['Content-Encoding'] = gzip.compress(body, 5), 'gzip'
    return Response(body, media_type='application/json', headers=headers)


def workspace_state():
    from .video_profiles import KINDS, provenance
    from .distribution import thumb_signature
    from .ai_image import COMFY_ENABLED
    from . import comfy
    comfy_state = comfy.state() if COMFY_ENABLED else None   # 기다릴 수 있으므로 곡 상태를 복사하기 전에 확인한다
    state = store.snapshot()
    for track in state['tracks'].values():
        track['settings'] = Tune(**track['settings']).model_dump()   # 없앤 프리셋 이름을 새 방식으로 보여 준다
        track['settings_signature'] = signature(track['settings'], track.get('reference_file'), track)
        signs={kind:provenance(track,kind) for kind in KINDS}
        track['video_status']={kind:{'current':track.get('video_signature_'+kind)==signs[kind],
                                    'preview_current':track.get('video_preview_signature_'+kind)==signs[kind],
                                    'audio_changed':audio_changed(track,kind),
                                    # PC 버전에서 가져온 영상: 웹 설정과 비교할 지문이 없다
                                    'imported':'renders/legacy-' in str(track.get('video_'+kind) or '').replace(chr(92),'/')} for kind in KINDS}
        track['thumbnail_current']=bool(track.get('thumbnail')) and track.get('thumbnail_signature')==thumb_signature(track)
        track['i2mv_draft_current']=bool(track.get('i2mv_draft')) and track.get('i2mv_draft_signature')==signs['i2mv']
    return {**state, 'references': [r['name'] for r in reference_library()],
            'comfy': comfy_state,
            'capabilities': {'external_master': True, 'tuner': not bitwize_engine.missing(), 'tuner_tools': not bitwize_engine.missing(), 'alignment': (Path(os.environ.get('SUNO_MODEL_DIR', str(store.ROOT/'models')))/'small.pt').exists()}}


async def save_upload(upload, dest):
    count = 0
    try:
        with dest.open('wb') as output:
            while data := await upload.read(1024*1024):
                count += len(data)
                if count > MAX_UPLOAD:
                    raise ValueError('파일은 최대 512 MB까지 지원합니다.')
                output.write(data)
        if not count:
            raise ValueError('빈 파일입니다.')
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    finally:
        await upload.close()


def register(source, name, track_id, legacy_key=None, mastered=False):
    metadata = probe(source)
    streams = [s for s in metadata.get('streams', []) if s['codec_type'] == 'audio']
    if not streams or not .4 <= float(metadata['format'].get('duration', 0)) <= 900:
        raise ValueError('0.4초 이상 15분 이하의 오디오 파일을 사용해 주세요.')
    record = dict(id=track_id, name=name, source=store.relative(source), created=store.now(), updated=store.now(),
                  status='analyzing', settings=Tune().model_dump(), outputs=[], lyrics='', srt='', legacy_key=legacy_key,
                  stage=0)  # 새 곡은 사운드 튜닝부터 순서대로 진행한다 (webstudio.flow)
    if mastered:   # 오토튠·마스터링을 끝낸 음원: 분석이 끝나면 그대로 완성본이 된다 (jobs.adopt_premastered)
        record['premastered'] = True
    with store.LOCK:
        store.STATE['tracks'][track_id] = record
        store.save()
    try:
        jobs.submit(track_id, 'analyze')
    except Exception:   # 분석 작업을 걸지 못했으면(대기 작업이 너무 많음 등) 곡 기록도 남기지 않는다
        with store.LOCK:
            store.STATE['tracks'].pop(track_id, None)
            store.save()
        raise
    return record


@app.post('/api/tracks')
async def upload_track(file: UploadFile = File(...), mastered: bool = Form(False)):
    suffix = Path(file.filename or '').suffix.lower()
    if suffix not in AUDIO:
        raise ValueError('WAV, MP3, FLAC, M4A, OGG, AAC, AIFF 파일을 선택해 주세요.')
    track_id = store.uid()
    folder = store.DATA/'tracks'/track_id
    folder.mkdir(parents=True)
    source = folder/('original'+suffix)
    try:
        await save_upload(file, source)
        return register(source, safe_name(Path(file.filename).stem), track_id, mastered=mastered)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)   # 빈 곡 폴더를 남기지 않는다
        raise


def may_swap(track):
    """길이가 다른 파일로 통째로 바꿔도 되는 곡: 완성본이 없거나, 음원째 밖에서 만든 것이고 아직 완료·씬 구성 전."""
    return not track.get('master') or (track.get('premastered') and track.get('master_engine') == 'external' and flow.stage_of(track) < flow.STEPS.index('export')
                                       and not track.get('i2mv') and not track.get('i2mv_plan'))


def swap_source(track_id, dest, check, duration):
    """곡의 음원을 밖에서 마스터링한 파일로 바꾼다. 가사·Suno 정보는 그대로, 원래 파일도 original_source로 남긴다."""
    from .suno_link import clean_cues, srt_text
    with store.LOCK:
        track = check()
        if not may_swap(track):
            raise ValueError('이 곡은 길이가 다른 파일로 바꿀 수 없습니다.')
        candidate = track.get('bitwize_candidate')
        text = {}
        if (track.get('srt') or '').strip() and validate(parse(track['srt']), duration):   # 새 길이를 넘는 자막만 다듬는다
            text = dict(srt=srt_text(clean_cues(parse(track['srt']), duration)), srt_previous=track['srt'])
        before = {k: track.get(k) for k in ('audition_source', 'srt', 'srt_previous', 'master', 'master_engine', 'master_report', 'master_signature', 'mp3', 'video',
                                           'source', 'analysis', 'premastered', 'original_source', 'status', 'cleaned',
                                           'cleaned_analysis', 'preview', 'preview_metrics', 'residual', 'bitwize_candidate')}
        store.update(track_id, source=store.relative(dest), original_source=track.get('original_source') or track['source'],
                     premastered=True, analysis=None, status='analyzing', cleaned=None, cleaned_analysis=None,
                     preview=None, preview_metrics=None, residual=None, bitwize_candidate=None, master=None, master_engine=None,
                     master_report=None, master_signature=None, mp3=None, video=None, audition_source=None, **text)
        try:
            jobs.submit(track_id, 'analyze')
        except Exception:
            store.update(track_id, **before)
            raise
        jobs.drop_candidate_folder(track_id, candidate)
    return store.track(track_id)


@app.post('/api/tracks/{track_id}/master-file')
async def replace_master(track_id: str, file: UploadFile = File(...)):
    """밖에서 다듬은 음원을 완성본으로 넣거나 바꾼다. 길이가 다르면 may_swap인 곡만 음원째 바꾼다."""
    suffix = Path(file.filename or '').suffix.lower()
    if suffix not in AUDIO:
        raise ValueError('WAV, MP3, FLAC, M4A, OGG, AAC, AIFF 파일을 선택해 주세요.')
    def check():
        track = store.track(track_id)
        if track.get('archived'):
            raise ValueError('보관된 곡입니다. 복원한 뒤 진행해 주세요.')
        if not track.get('analysis'):
            raise ValueError('음원 분석이 끝난 뒤 진행해 주세요.')
        if _track_jobs(track_id):
            raise ValueError('이 곡의 작업이 끝난 뒤 다시 해 주세요.')
        return track
    length = check()['analysis']['duration']
    dest = store.folder(track_id)/f'master-{store.uid()}{suffix}'   # 이름이 달라야 영상의 '음원 바뀜' 표시가 나온다
    try:
        await save_upload(file, dest)
        after = await run_in_threadpool(lambda: measure(decode(dest)))
        if after['lufs'] is None:
            raise ValueError('소리가 없는 파일입니다.')
        if abs(after['duration']-length) > .1:
            if may_swap(check()):   # 길이가 달라도 '완성 음원 올리기'처럼 새로 분석한다. 파일을 잘못 골랐을 때도 다시 바꿀 수 있다
                return swap_source(track_id, dest, check, after['duration'])
            raise ValueError(f'길이가 다릅니다(지금 {length:.2f}초, 고른 파일 {after["duration"]:.2f}초). 자막이 어긋나므로 길이가 같은 파일만 쓸 수 있습니다.')
        with store.LOCK:
            track = check()
            jobs.drop_candidate_folder(track_id, track.get('bitwize_candidate'))
            values = dict(master=store.relative(dest), master_engine='external', mp3=None, video=None,
                          bitwize_settings=None, bitwize_candidate=None,
                          master_report=dict(after=after, target_lufs=after['lufs'], imported=True, engine='external',
                                             note='밖에서 다듬은 음원을 재처리 없이 완성본으로 썼습니다.'))
            values['master_signature'] = signature(track['settings'], track.get('reference_file'), {**track, **values})
            store.update(track_id, **values)
            jobs.add_output(track_id, dest, 'wav', values['master_signature'], values['master_report'])
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    streams.refresh()
    return store.track(track_id)


class UploadText(BaseModel):
    """업로드 문구 초안. 길이 제한은 YouTube 공식 한도(제목 100자, 설명 5,000자, 태그 500자)."""
    title: str = Field('', max_length=100)
    description: str = Field('', max_length=5000)
    tags: str = Field('', max_length=500)
    platform: Literal['youtube', 'shorts', 'social'] = 'youtube'


class TrackEdit(BaseModel):
    upload_text: UploadText | None = None
    settings: Tune | None = None
    name: str | None = Field(None, min_length=1, max_length=150)
    lyrics: str | None = Field(None, max_length=30000)
    srt: str | None = Field(None, max_length=100000)
    expected_srt: str | None = Field(None, max_length=100000)
    cue_origins: list[Annotated[int, Field(ge=0)] | None] | None = Field(None, max_length=5000)
    visible: bool | None = None
    description: str | None = Field(None,max_length=1000)


@app.patch('/api/tracks/{track_id}')
def edit_track(track_id: str, edit: TrackEdit):
    with store.LOCK:
        current = store.track(track_id)
        values = edit.model_dump(exclude_none=True, exclude={'expected_srt', 'cue_origins'})
        current_srt = current.get('srt') or ''
        if edit.expected_srt is not None and edit.expected_srt != current_srt:
            raise HTTPException(409, '다른 화면에서 자막이 변경되었습니다. 편집 중인 SRT를 복사한 뒤 새로고침해 주세요.')
        if edit.srt and edit.srt.strip():
            issues = validate(parse(edit.srt), current.get('analysis', {}).get('duration', 0))
            if issues:
                raise ValueError('\n'.join(issues[:4]))
        if edit.srt is not None and edit.srt != current_srt:
            values['video'] = None
            if edit.expected_srt is not None and edit.cue_origins is not None and current.get('i2mv'):
                config = rekey_timeline(current, edit.srt, edit.cue_origins)
                if config:
                    values['i2mv'] = config
            if edit.expected_srt is not None and edit.cue_origins is not None and current.get('i2mv_plan'):
                plan = rekey_plan(current, edit.srt, edit.cue_origins)   # AI 컷 계획도 같은 구절을 따라간다
                if plan:
                    values['i2mv_plan'] = plan
        store.update(track_id, **values)
        return store.track(track_id)


@app.post('/api/tracks/{track_id}/asset')
async def upload_asset(track_id: str, kind: str = Form(...), file: UploadFile = File(...)):
    store.track(track_id)
    image_kinds=('image','album_cover','shorts_image','playlist_image','lyric_background','ai_reference')
    if kind not in (*image_kinds, 'reference_file', 'tuner_reference'):
        raise ValueError('지원하지 않는 파일 종류입니다.')
    suffix = Path(file.filename or '').suffix.lower()
    if kind not in image_kinds and suffix not in AUDIO:
        raise ValueError('기준 음원은 오디오 파일이어야 합니다.')
    if kind in image_kinds and suffix not in ('.png', '.jpg', '.jpeg', '.webp'):
        raise ValueError('PNG, JPG, WebP 이미지를 선택해 주세요.')
    dest = store.folder(track_id)/(store.uid()+suffix)
    await save_upload(file, dest)
    try:
        if kind in image_kinds:
            with Image.open(dest) as image:
                image = ImageOps.exif_transpose(image).convert('RGB')
                image.thumbnail((3840, 3840))
                normalized = dest.with_suffix('.jpg')
                image.save(normalized, quality=94)
            if normalized != dest:
                dest.unlink()
            dest = normalized
        else:
            info = probe(dest)
            if not 1 <= float(info['format'].get('duration', 0)) <= 900:
                raise ValueError('기준 음원은 1초~15분이어야 합니다.')
        values = {kind: store.relative(dest)}
        if kind == 'reference_file' and not store.track(track_id).get('master_engine'):
            values['master_signature'] = None   # bitwize·튜너·밖에서 만든 완성본은 기준 음원을 쓰지 않으므로 최신 그대로 둔다
        if kind == 'image':
            values['video'] = None
        if kind == 'ai_reference':
            values['ai_reference_style'] = None   # 직접 올린 참고 이미지(화풍 예시가 아님)
        with store.LOCK:
            if kind in image_kinds:
                store.STATE['tracks'][track_id].setdefault('asset_originals',{})[kind]=store.relative(dest)
                store.STATE['tracks'][track_id].setdefault('asset_crops',{}).pop(kind,None)
            old = store.track(track_id).get(kind) if kind == 'tuner_reference' else None   # 사운드 튜너의 기준곡은 마지막 하나만 둔다
            if old and _track_jobs(track_id):
                raise ValueError('이 곡의 작업이 끝난 뒤 다시 해 주세요.')
            store.update(track_id, **values)
        if old:
            store.path(old).unlink(missing_ok=True)
        return {'ok': True, 'file': values[kind]}
    except Exception:
        dest.unlink(missing_ok=True)
        raise


class JobRequest(BaseModel):
    kind: Literal['analyze', 'preview', 'master', 'mp3', 'align', 'video', 'cleanup', 'bitwize_analyze', 'bitwize', 'tuner']
    tuner: TunerSettings | None = None                     # 사운드 튜너 화면의 값
    settings: Tune | None = None
    genre: str | None = Field(None, max_length=40)          # bitwize: 없으면 스타일 문구에서 고른다
    target: float | None = Field(None, ge=-24, le=-9)       # bitwize: 없으면 장르 프리셋의 target_lufs(없으면 -14)
    style_prompt: str = Field('', max_length=2000)
    lyrics: str = Field('', max_length=30000)
    language: Literal['auto', 'ko', 'ja', 'en'] = 'auto'
    canvas: Literal['1920x1080', '1080x1920', '1280x720'] = '1920x1080'
    visualizer: Literal['bars', 'wave', 'none'] = 'bars'
    short: bool = False


class RecommendRequest(BaseModel):
    settings: dict | None = None


@app.post('/api/tracks/{track_id}/recommend')
def recommend_tuning(track_id: str, request: RecommendRequest):
    # 고른 소리(정리본·원본)를 기준곡과 비교한 자동 튜닝 추천. 정리본·기준곡 첫 분석은 몇 초 걸린다.
    return jobs.recommend_for(track_id, request.settings)


@app.post('/api/tracks/{track_id}/jobs')
def start_job(track_id: str, request: JobRequest):
    options = request.model_dump(exclude_none=True, exclude={'kind'})
    if request.kind == 'align' and not request.lyrics.strip():
        raise ValueError('가사를 먼저 입력해 주세요.')
    if request.kind == 'video':
        options = {k: options[k] for k in ('canvas', 'visualizer', 'short')}
    if request.kind == 'tuner' and not request.tuner:
        raise ValueError('튜너 설정이 없습니다.')
    if request.kind in ('bitwize_analyze', 'bitwize'):
        # 장르·목표 음량·스타일 문구는 작업을 시작할 때 고정한다. 모르는 장르는 ValueError → 400.
        options = jobs.bitwize_options(request.genre, request.target, request.style_prompt)
    return jobs.submit(track_id, request.kind, options)


@app.post('/api/jobs/{job_id}/cancel')
def cancel_job(job_id: str):
    event = jobs.CANCEL.get(job_id)
    if event:
        event.set()
    with store.LOCK:
        job = store.STATE['jobs'].get(job_id)
        if job and job['status'] == 'queued':   # 아직 차례가 오지 않은 작업은 바로 취소로 표시한다
            job.update(status='cancelled', message='작업을 취소했습니다.', finished=store.now())
            store.save()
    return {'ok': True}


@app.delete('/api/jobs/{job_id}')
def delete_job(job_id: str):
    """끝난(실패·취소·완료) 작업 기록을 지운다. 결과 파일은 곡의 작업 이력에 따로 있으므로 남는다."""
    with store.LOCK:
        job = store.STATE['jobs'].get(job_id)
        if not job:
            raise HTTPException(404, '작업을 찾을 수 없습니다.')
        if job['status'] in ('queued', 'running'):
            raise ValueError('진행 중인 작업은 지울 수 없습니다. 먼저 취소해 주세요.')
        del store.STATE['jobs'][job_id]
        store.save()
    return {'ok': True}


class PickGenre(BaseModel):
    style: str = Field('', max_length=2000)


@app.get('/api/bitwize/genres')
def bitwize_genres():
    from . import bitwize_engine, bitwize_genre
    names = bitwize_genre.genres()
    # targets: 장르별 기본 목표 음량(팝업의 목표 음량 칸 기본값)
    return {'genres': names, 'targets': {name: jobs.bitwize_target(name) for name in names},
            'missing': bitwize_engine.missing()}


@app.post('/api/bitwize/pick-genre')
def bitwize_pick_genre(request: PickGenre):
    from . import bitwize_genre
    return bitwize_genre.pick_genre(request.style)


def _track_jobs(track_id, kinds=None):
    """이 곡의 대기·진행 중 작업(store.LOCK 안에서 부른다)."""
    return [j for j in store.STATE['jobs'].values() if j['track_id'] == track_id
            and j['status'] in ('queued', 'running') and (kinds is None or j['kind'] in kinds)]


@app.post('/api/tracks/{track_id}/srt-restore')
def restore_srt(track_id: str):
    """가사 자동 배치 직전의 자막과 지금 자막을 맞바꾼다(한 번 더 누르면 되돌아온다)."""
    with store.LOCK:
        track = store.track(track_id)
        if not track.get('srt_previous'):
            raise ValueError('되돌릴 이전 자막이 없습니다.')
        if _track_jobs(track_id, ('align',)):
            raise ValueError('가사 자동 배치가 끝난 뒤 다시 눌러 주세요.')
        store.update(track_id, srt=track['srt_previous'], srt_previous=track.get('srt') or None, video=None)
        return store.track(track_id)


@app.post('/api/tracks/{track_id}/bitwize/accept')
def bitwize_accept(track_id: str):
    """bitwize 후보를 곡의 완성본(master)으로 확정한다."""
    from . import bitwize_engine
    with store.LOCK:
        track = store.track(track_id)
        candidate = track.get('bitwize_candidate') or {}
        if not candidate.get('file'):
            raise ValueError('먼저 bitwize로 결과를 만들어 주세요.')
        if candidate.get('source') != track.get('source'):
            raise ValueError('원본이 바뀌었습니다. 다시 만들어 주세요.')
        if _track_jobs(track_id):
            raise ValueError('이 곡의 작업이 진행 중입니다. 끝난 뒤 통과해 주세요.')
        result = store.path(candidate['file'])
        if not result.is_file():
            raise ValueError('bitwize 결과 파일을 찾을 수 없습니다. 다시 만들어 주세요.')
        genre, target = candidate['genre'], float(candidate['target'])
        sig = bitwize_engine.signature(genre, target, track['source'])
        report = {**(candidate.get('report') or {}), 'engine': 'bitwize', 'genre': genre, 'qc': candidate.get('qc')}
        report_file = result.parent/'report.json'
        report_file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        jobs.add_output(track_id, result, 'wav', sig, report)
        # 완성본이 생기면 가사·자막 단계가 열린다(flow.stage_of가 master로 판단)
        store.update(track_id, master=store.relative(result), master_signature=sig, master_report=report,
                     report_file=store.relative(report_file), master_engine='bitwize',
                     bitwize_settings={'genre': genre, 'target': target,
                                       'style_prompt': candidate.get('style_prompt', '')},
                     bitwize_candidate=None, mp3=None, video=None)
        streams.refresh()
        return {'track': store.track(track_id)}


@app.post('/api/tracks/{track_id}/bitwize/discard')
def bitwize_discard(track_id: str):
    """bitwize 후보를 버린다. 후보 폴더는 지우되 지금 완성본이 든 폴더는 남긴다."""
    with store.LOCK:
        track = store.track(track_id)
        if _track_jobs(track_id, ('bitwize_analyze', 'bitwize')):
            raise ValueError('bitwize 작업이 진행 중입니다. 끝나거나 취소한 뒤 다시 시도해 주세요.')
        candidate = track.get('bitwize_candidate')
        store.update(track_id, bitwize_candidate=None)
        jobs.drop_candidate_folder(track_id, candidate)
        return {'track': store.track(track_id)}


def legacy_items():
    result = []
    if not store.LEGACY.exists():
        return result
    for manifest in store.LEGACY.glob('*/project.json'):
        try:
            data = json.loads(manifest.read_text(encoding='utf-8-sig'))
            for track in data.get('tracks', []):
                source = (manifest.parent/track.get('audio', '')).resolve()
                if source.is_file() and source.is_relative_to(store.LEGACY) and source.suffix.lower() in AUDIO:
                    key = str(source.relative_to(store.LEGACY)).replace('\\', '/')
                    result.append({'key': key, 'name': track.get('name') or source.stem, 'project': manifest.parent.name,
                                   'lyrics': track.get('lyrics', ''), 'source': source})
        except (ValueError, OSError):
            continue
    return result


@app.get('/api/legacy')
def legacy_list():
    imported = {t.get('legacy_key') for t in store.snapshot()['tracks'].values()}
    return [{k: v for k, v in t.items() if k not in ('source', 'lyrics')} | {'imported': t['key'] in imported} for t in legacy_items()]


class LegacyImport(BaseModel):
    keys: list[str] = Field(max_length=30)


@app.post('/api/legacy/import')
def import_legacy(request: LegacyImport):
    items = {t['key']: t for t in legacy_items()}
    imported = {t.get('legacy_key') for t in store.snapshot()['tracks'].values()}
    created = []
    for key in request.keys:
        if key not in items or key in imported:
            continue
        item = items[key]
        track_id = store.uid()
        folder = store.DATA/'tracks'/track_id
        folder.mkdir(parents=True)
        dest = folder/('original'+item['source'].suffix.lower())
        try:
            shutil.copy2(item['source'], dest)
            record = register(dest, item['name'], track_id, key)
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)   # 가져오지 못한 곡의 복사본을 남기지 않는다
            raise
        store.update(track_id, lyrics=item['lyrics'])
        imported.add(key)   # 같은 요청에 같은 곡이 두 번 들어 있어도 한 번만 가져온다
        created.append(record['id'])
    return {'created': created}


@app.get('/api/tracks/{track_id}/media/{kind}')
def media_file(track_id: str, kind: str, download: bool = False, output: str = '', thumb: bool = False):
    track = store.track(track_id)
    if kind == 'srt':
        srt = track.get('srt') or ''
        if not srt.strip():
            raise ValueError('저장한 자막이 없습니다.')
        name = quote(safe_name(track['name'])+'_srt.srt')
        headers = {'Content-Disposition': f"attachment; filename*=UTF-8''{name}"} if download else {}
        return Response(srt, media_type='application/x-subrip; charset=utf-8', headers=headers)
    elif kind == 'lrc':
        srt = track.get('srt') or ''
        if not srt.strip():
            raise ValueError('저장한 자막이 없습니다.')
        name = quote(safe_name(track['name'])+'.lrc')
        headers = {'Content-Disposition': f"attachment; filename*=UTF-8''{name}"} if download else {}
        return Response(to_lrc(parse(srt), track['name']), media_type='text/plain; charset=utf-8', headers=headers)
    elif kind == 'output':
        item = next((o for o in track['outputs'] if o['id'] == output), None)
        if not item:
            raise HTTPException(404, '파일을 찾을 수 없습니다.')
        file = store.path(item['file'])
    elif kind in ('bitwize_candidate', 'bitwize_original'):
        # bitwize 후보의 결과와 같은 음량 원본은 곡 레코드의 bitwize_candidate 안에 있다
        candidate = track.get('bitwize_candidate') or {}
        relative = candidate.get('file' if kind == 'bitwize_candidate' else 'listen_original')
        if not relative:
            raise HTTPException(404, '파일이 아직 없습니다.')
        file = store.path(relative)
    else:
        allowed=('source','preview','master','mp3','image','video','residual','report_file','cleaned','thumbnail','ai_reference',
                 'album_cover','shorts_image','playlist_image','lyric_background',
                 'video_shorts','video_playlist','video_lyric','video_lyric_wide','video_lyric_short','video_i2mv','video_preview_i2mv','i2mv_draft',
                 'video_preview_shorts','video_preview_playlist','video_preview_lyric','video_preview_lyric_wide','video_preview_lyric_short')
        if kind not in allowed or not track.get(kind):
            raise HTTPException(404, '파일이 아직 없습니다.')
        file = store.path((track.get('audition_source') or track[kind]) if kind == 'source' else track[kind])
    if not file.is_file():
        raise HTTPException(404, '파일을 찾을 수 없습니다.')
    # 목록·작은 칸에 쓰는 이미지는 작은 WebP로(원본은 수 MB)
    if thumb and not download and kind in ('image','album_cover','shorts_image','playlist_image','lyric_background'):
        from .image_tools import thumbnail
        return FileResponse(thumbnail(file, store.DATA/'thumbs'), media_type='image/webp')
    filename = safe_name(track['name'])+'_'+kind+file.suffix if download else None
    return FileResponse(file, filename=filename, content_disposition_type='attachment' if download else 'inline')


from .routes import router
app.include_router(router)
app.include_router(tuner.router)
from .aimv import router as aimv_router   # noqa: E402
app.include_router(aimv_router)
from .image_routes import router as image_router
app.include_router(image_router)
from .library_ops import router as library_router
app.include_router(library_router)
from .distribution import router as distribution_router
app.include_router(distribution_router)
from .flow import router as flow_router
app.include_router(flow_router)
from .ai_image import router as ai_image_router
app.include_router(ai_image_router)
app.include_router(auth.router)
from .legacy_videos import router as legacy_videos_router
app.include_router(legacy_videos_router)
from .i2mv_plan import router as i2mv_plan_router
app.include_router(i2mv_plan_router)
from .characters import router as characters_router
app.include_router(characters_router)
from .ai_design import router as ai_design_router
app.include_router(ai_design_router)
from .suno_link import router as suno_link_router
app.include_router(suno_link_router)


@app.get('/login')
def login_page():
    return FileResponse(STATIC/'login.html')


@app.get('/studio')
def studio_page():
    return FileResponse(STATIC/'studio.html')


app.mount('/', StaticFiles(directory=STATIC, html=True), name='ui')


if __name__ == '__main__':
    import uvicorn
    from . import comfy
    streams.refresh()
    comfy.keep_connected()
    try:
        uvicorn.run(app, host=os.environ.get('TRAY_HOST', '127.0.0.1'), port=int(os.environ.get('TRAY_PORT', '9092')))
    finally:
        comfy.close()

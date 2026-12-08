"""AI 영상(LTX-2.5): i2MV의 컷 타이밍과 확정 이미지만 가져와 클립마다 실제로 움직이는 영상을 만든다.

단계: ① 영상 생성(LTX 초안 960×544, 후보로 쌓임) → ② 확정(후보 하나만 남기고 나머지 삭제)
      → ③ SR(LTX 2단계로 1080p 다듬기 → RTX Video Super Resolution 4K, 30fps로 맞춤).
SR이 끝나면 그 클립의 초안·시작 그림·1080p 중간 파일을 지운다(4K만 남김). 가사·제목 합성은 파일 제작 단계에서 한다.
ComfyUI(로컬, 무료)만 쓴다. 작업은 스튜디오의 다른 작업과 별도의 줄에서 하나씩 돈다(몇 시간 걸릴 수 있음).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
import shutil
import subprocess
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import BaseModel, Field

from studio import media
from studio.subtitles import parse
from . import comfy, flow, store
from .i2mv import scene_plan
from .video_profiles import profile

router = APIRouter()

FPS_OUT, FPS_GEN, MAX_SEG = 30, 24, 7.5
DRAFT = {'16:9': (960, 544), '9:16': (544, 960)}
UHD = {'16:9': (3840, 2160), '9:16': (2160, 3840)}
GRAPH = Path(__file__).parent/'workflows'/'ltx_i2v_api.json'
RTX_SCRIPT = Path(__file__).parent/'workflows'/'aimv_rtx.py'
COMFY_PYTHON = Path(os.environ.get('SUNO_COMFY_PYTHON', str(comfy.ROOT/'.venv'/'Scripts'/'python.exe')))
SUFFIX = ' Smooth natural motion, stable framing, no cuts.'
NEG_PEOPLE = 'people, person, human figure, face, hands, '
NEG = ('text, letters, watermark, logo, subtitles, lip sync, singing, talking, distorted, morphing, warping, '
       'flicker, jitter, fast motion, camera shake, cuts, blurry, low quality')
REFINE_SIGMAS = '0.85, 0.7250, 0.4219, 0.0'
KINDS = ('aimv_prompt', 'aimv_gen', 'aimv_sr', 'aimv_prepare')


# ---------- 계획: i2MV 컷 → 클립 ----------
def source_image(track, asset):
    if asset:
        rel = track.get('i2mv_assets', {}).get(asset)
    else:
        rel = track.get('album_cover') or track.get('image') or track.get('playlist_image')
    if not rel or not store.path(rel).is_file():
        raise ValueError('i2MV 컷 이미지 파일을 찾을 수 없습니다. i2MV에서 컷 이미지를 확인해 주세요.')
    return rel


def plan(track):
    """i2MV의 타이밍과 확정 이미지만 쓴다. 같은 이미지가 이어지면 합치고, 7.5초가 넘으면 거의 같은 길이로 나눈다."""
    config = track.get('i2mv') or {}
    if not config.get('scenes'):
        raise ValueError('i2MV에서 컷을 먼저 만들어 주세요. AI 영상은 i2MV 컷의 타이밍과 이미지를 가져옵니다.')
    merged = []
    for scene in scene_plan(track, config, FPS_OUT):
        image = source_image(track, scene.get('asset'))
        if merged and merged[-1]['image'] == image:
            merged[-1]['frames'] += scene['frames']
        else:
            merged.append({'image': image, 'asset': scene.get('asset'), 'frame': scene['frame'], 'frames': scene['frames']})
    # 첫 가사 전 짧은 틈(앨범 커버로 채워지는 3초 미만)은 첫 컷에 붙인다(AI 영상에 커버만 나오는 짧은 클립을 만들지 않음)
    if len(merged) > 1 and merged[0]['asset'] is None and merged[0]['frames'] < 3*FPS_OUT:
        merged[1].update(frame=0, frames=merged[1]['frames']+merged[0]['frames'])
        merged.pop(0)
    clips = []
    for si, scene in enumerate(merged):
        n = max(1, math.ceil(scene['frames']/FPS_OUT/MAX_SEG))
        parts = [scene['frames']//n + (1 if i < scene['frames'] % n else 0) for i in range(n)]
        frame = scene['frame']
        for pi, frames in enumerate(parts):
            need = math.ceil(frames*FPS_GEN/FPS_OUT)+1
            clips.append(dict(scene=si, part=pi, parts=n, frame=frame, frames_out=frames,
                              frames_gen=1+8*math.ceil((need-1)/8), image=scene['image'], asset=scene['asset']))
            frame += frames
    return clips


def signature(track):
    clips = plan(track)
    aspect = profile(track, 'i2mv').aspect
    value = [aspect]+[(c['frame'], c['frames_out'], c['image']) for c in clips]
    return hashlib.sha256(json.dumps(value).encode()).hexdigest()[:20]


def clip_key(c):
    return (c['frame'], c['frames_out'], c['image'], c['part'])


def clip_dir(track_id, clip_id):
    return store.folder(track_id)/'aimv'/clip_id


def status_of(clip):
    if clip.get('sr'):
        return 'done'
    if clip.get('chosen'):
        return 'confirmed'
    return 'draft' if clip.get('candidates') else 'empty'


def import_plan(track_id):
    """i2MV 컷을 (다시) 가져온다. 타이밍·이미지가 그대로인 클립은 후보·확정·SR을 그대로 둔다."""
    track = store.track(track_id)
    flow.require(track, 'video')
    clips = plan(track)
    sig = signature(track)
    aspect = profile(track, 'i2mv').aspect
    with store.LOCK:
        live = store.STATE['tracks'][track_id]
        old = live.get('aimv') or {}
        if old.get('aspect') and old.get('aspect') != aspect:
            previous = {}
        else:
            previous = {clip_key(c): c for c in old.get('clips', [])}
        result = []
        for c in clips:
            kept = previous.pop(clip_key(c), None)
            if kept:
                kept.update(scene=c['scene'], parts=c['parts'], frames_gen=c['frames_gen'], asset=c['asset'])
                result.append(kept)
            else:
                result.append({**c, 'id': store.uid(), 'desc_ko': '', 'prompt': '', 'prompt_edited': False,
                               'prompt_stale': False, 'people': False, 'candidates': [], 'chosen': None, 'sr': None,
                               'busy': None, 'error': ''})
        live['aimv'] = {'signature': sig, 'aspect': aspect, 'clips': result, 'imported': store.now()}
        store.save()
    for gone in previous.values():   # 타이밍이 바뀌어 없어진 클립의 파일
        shutil.rmtree(clip_dir(track_id, gone['id']), ignore_errors=True)
    return store.track(track_id)


def _clips(track):
    data = track.get('aimv') or {}
    if not data.get('clips'):
        raise ValueError('먼저 i2MV 컷을 가져와 주세요.')
    return data['clips']


def _find(track, clip_id):
    for i, c in enumerate(_clips(track)):
        if c['id'] == clip_id:
            return i, c
    raise ValueError('클립을 찾을 수 없습니다. 화면을 새로 고쳐 주세요.')


def _edit(track_id, clip_id, **values):
    with store.LOCK:
        for c in store.STATE['tracks'][track_id].get('aimv', {}).get('clips', []):
            if c['id'] == clip_id:
                c.update(values)
                store.save()
                return dict(c)
    raise ValueError('클립을 찾을 수 없습니다. 화면을 새로 고쳐 주세요.')


# ---------- 파일 도우미 ----------
def _ffmpeg(args, cancel=None):
    media.ffmpeg(args, cancel=cancel)


def thumbnail(video, target):
    _ffmpeg(['-i', str(video), '-frames:v', '1', '-vf', 'scale=480:-2', '-q:v', '3', str(target)])


def last_frame(video, target, cancel=None):
    _ffmpeg(['-sseof', '-0.5', '-i', str(video), '-vsync', '0', '-update', '1', str(target)], cancel)


def fit(source, target, size):
    """시작 그림을 생성 크기에 맞게 가운데 기준으로 채워 자른다(Full HD 컷 → 960×544)."""
    with Image.open(source) as image:
        image = image.convert('RGB')
        w, h = size
        scale = max(w/image.width, h/image.height)
        image = image.resize((max(w, round(image.width*scale)), max(h, round(image.height*scale))), Image.LANCZOS)
        left, top = (image.width-w)//2, (image.height-h)//2
        image.crop((left, top, left+w, top+h)).save(target)


def lyrics_in(track, clip):
    start, end = clip['frame']/FPS_OUT, (clip['frame']+clip['frames_out'])/FPS_OUT
    try:
        cues = parse(track.get('srt', '')) if track.get('srt', '').strip() else []
    except Exception:
        cues = []
    return ' / '.join(c.text.replace('\n', ' ') for c in cues if c.end > start and c.start < end)


# ---------- 프롬프트 (Claude) ----------
def prompt_request(track, clip, image_name):
    seconds = clip['frames_out']/FPS_OUT
    part = (f"이 클립은 같은 장면을 {clip['parts']}개로 나눈 것 중 {clip['part']+1}번째입니다. "
            '앞 조각의 마지막 프레임에서 이어서 시작하므로 앞 조각과 같은 흐름의 움직임을 이어 가세요.\n') if clip['parts'] > 1 else ''
    lyric = lyrics_in(track, clip)
    return f"""LTX-2.5 이미지→영상(image-to-video) 모델에 넣을 움직임 프롬프트를 써 주세요.
영상은 첨부 그림에서 그대로 시작합니다. 먼저 Read 도구로 {image_name} 파일을 열어 그림을 보세요.
길이: {seconds:.1f}초. 곡: {track['name']}.
{part}이 구간의 가사(분위기 참고용, 글자나 노래 장면으로 보여 주지 않음): {lyric or '(간주 · 가사 없음)'}
사용자가 원하는 움직임(한국어, 비어 있을 수 있음): {clip.get('desc_ko') or '(없음 · 그림과 가사에 어울리게 제안)'}

규칙:
- 그림의 화풍(실사·애니·수채화 등), 구도, 색감을 그대로 유지한다고 명시하세요.
- 환경과 사물의 자연스러운 움직임(빛, 바람, 커튼, 나뭇잎, 김, 구름, 물결, 먼지 등)과 느리고 단순한 카메라 움직임 하나만 씁니다.
- 립싱크·노래·말하는 장면은 절대 넣지 않습니다. 사람이 그림에 있으면 걷기, 머리카락, 숨쉬기 같은 작은 움직임만 허용하고 얼굴 표정은 그대로 둡니다.
- 새 물체·글자·장면 전환·빠른 움직임은 넣지 않습니다.

JSON 하나만 답하세요:
{{"desc_ko": "움직임 설명 한국어 1~2문장 (사용자 설명이 있으면 그 뜻을 살려 다듬기)",
"prompt": "English prompt, one paragraph, 50-90 words",
"people": true 또는 false (그림에 사람이 보이면 true)}}"""


def write_prompt(track, clip, work, cancel):
    from . import ai_image
    image = work/f"clip-{clip['id']}.jpg"
    with Image.open(store.path(clip['image'])) as source:
        source.convert('RGB').resize((1280, max(1, round(1280*source.height/source.width)))).save(image, quality=88)
    answer = ai_image.ask_claude(prompt_request(track, clip, image.name), work, cancel, timeout=300)
    match = re.search(r'\{.*\}', answer or '', re.S)
    try:
        data = json.loads(match.group(0)) if match else {}
    except json.JSONDecodeError:
        data = {}
    prompt = str(data.get('prompt', '')).strip()
    if not prompt:
        raise ValueError('Claude가 프롬프트를 쓰지 못했습니다. 움직임 설명을 적어 다시 시도해 주세요.')
    return _edit(track['id'], clip['id'], prompt=prompt[:2000], desc_ko=str(data.get('desc_ko', '')).strip()[:500] or clip.get('desc_ko', ''),
                 people=bool(data.get('people')), prompt_edited=False, prompt_stale=False, error='')


def needs_prompt(clip):
    return not clip.get('prompt') or (clip.get('prompt_stale') and not clip.get('prompt_edited'))


# ---------- ComfyUI 그래프 ----------
def _graph():
    return json.loads(GRAPH.read_text(encoding='utf-8'))


def negative(clip):
    return NEG if clip.get('people') else NEG_PEOPLE+NEG


def draft_graph(image_name, clip, size, seed, prefix):
    g = _graph()
    g.pop('portrait_output', None)
    g['5518:4849']['inputs']['images'] = ['5518:5538', 0]
    g['2004']['inputs']['image'] = image_name
    g['5508']['inputs']['value'] = clip['prompt'].rstrip()+SUFFIX
    g['5509']['inputs']['value'] = negative(clip)
    g['5512']['inputs']['value'] = (clip['frames_gen']-1)/FPS_GEN + 0.001
    g['5514:3059']['inputs'].update(width=size[0], height=size[1])
    g['5516:4832']['inputs']['noise_seed'] = seed
    g['4852']['inputs']['filename_prefix'] = prefix
    return g


def refine_graph(video_name, image_name, clip, prompt, prefix):
    """LTX-2.5 공식 I2V 2단계: 이미 만든 초안을 VAE 인코딩 → 잠재 공간 2배 → 3단계 다듬기 → 1920×1088."""
    g = _graph()
    for key in ['portrait_output', '5514:3059', '5514:3159', '5514:4528', '5514:3336', 'empty_audio']:
        g.pop(key, None)
    g['5508']['inputs']['value'] = prompt.rstrip()+SUFFIX
    g['5509']['inputs']['value'] = negative(clip)
    g['5512']['inputs']['value'] = (clip['frames_gen']-1)/FPS_GEN + 0.001
    g['2004']['inputs']['image'] = image_name
    vae = ['5575:5571', 0]
    g.update({
        'src_video': {'class_type': 'LoadVideo', 'inputs': {'file': video_name}},
        'src_frames': {'class_type': 'GetVideoComponents', 'inputs': {'video': ['src_video', 0]}},
        'src_latent': {'class_type': 'VAEEncode', 'inputs': {'pixels': ['src_frames', 0], 'vae': vae}},
        'up_model': {'class_type': 'LatentUpscaleModelLoader',
                     'inputs': {'model_name': 'ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors'}},
        'up_latent': {'class_type': 'LTXVLatentUpsampler',
                      'inputs': {'samples': ['src_latent', 0], 'upscale_model': ['up_model', 0], 'vae': vae}},
        'first_pre': {'class_type': 'LTXVPreprocess', 'inputs': {'img_compression': 18, 'image': ['2004', 0]}},
        'guided': {'class_type': 'LTXVImgToVideoInplace',
                   'inputs': {'vae': vae, 'image': ['first_pre', 0], 'latent': ['up_latent', 0], 'strength': 1.0, 'bypass': False}},
        'empty_audio': {'class_type': 'LTXVEmptyLatentAudio',
                        'inputs': {'frames_number': ['5014:4988', 0], 'frame_rate': ['5014:5017', 0],
                                   'batch_size': 1, 'audio_vae': ['5575:5570', 0]}},
        'av': {'class_type': 'LTXVConcatAVLatent', 'inputs': {'video_latent': ['guided', 0], 'audio_latent': ['empty_audio', 0]}},
    })
    g['5516:4984']['inputs']['sigmas'] = REFINE_SIGMAS
    g['5516:4829']['inputs']['latent_image'] = ['av', 0]
    g['5516:4832']['inputs']['noise_seed'] = 42
    g['5518:4849']['inputs']['images'] = ['5518:5538', 0]
    g['4852']['inputs']['filename_prefix'] = prefix
    return g


def _take(output, target):
    """ComfyUI output 폴더의 결과를 곡 폴더로 옮긴다(ComfyUI 쪽에 사본을 남기지 않음)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(output), str(target))
    return target


def _drop_input(name):
    try:
        (comfy.ROOT/'input'/name).unlink(missing_ok=True)
    except OSError:
        pass


def _require_comfy():
    if not comfy.running():
        raise ValueError('ComfyUI가 꺼져 있습니다. 화면에서 ComfyUI를 켠 뒤 다시 시도해 주세요.')


def _hold_gpu(cancel):
    """다른 ComfyUI 그림 작업이 끝날 때까지 기다렸다가 GPU를 잡는다."""
    while not comfy.GPU.acquire(timeout=1):
        if cancel.is_set():
            raise media.Cancelled()


# ---------- ① 영상 생성 ----------
def start_source(track, index, clip):
    """이어지는 조각의 시작: 앞 조각의 4K → 확정 → 최신 후보 순으로 마지막 프레임을 쓴다."""
    prev = _clips(track)[index-1]
    folder = clip_dir(track['id'], prev['id'])
    if prev.get('sr'):
        return folder/prev['sr']['file'], 'sr:'+prev['id']
    cand = next((c for c in prev['candidates'] if c['id'] == prev.get('chosen')), None) or (prev['candidates'][-1] if prev['candidates'] else None)
    if not cand:
        raise ValueError(f"앞 조각(CLIP {index:02d})의 영상을 먼저 생성해 주세요. 이어지는 조각은 앞 조각의 마지막 프레임에서 시작합니다.")
    return folder/cand['file'], cand['id']


def _say(job_id, message):
    with store.LOCK:
        if job_id in store.STATE['jobs']:
            store.STATE['jobs'][job_id]['message'] = message


def draft_one(job_id, track_id, clip_id, work, cancel, label):
    track = store.track(track_id)
    index, clip = _find(track, clip_id)
    if clip.get('sr'):
        raise ValueError(f'CLIP {index+1:02d}은 SR까지 끝났습니다. 다시 만들려면 4K 클립을 먼저 지워 주세요.')
    chain = start_source(track, index, clip) if clip['part'] else None   # 앞 조각이 없으면 프롬프트를 쓰기 전에 알린다
    _edit(track_id, clip_id, busy='gen', error='')
    if needs_prompt(clip):
        _say(job_id, f'{label} · Claude가 움직임 프롬프트를 쓰는 중')
        clip = write_prompt(track, clip, work, cancel)
        _say(job_id, f'{label} · LTX로 영상 생성 중')
    size = DRAFT[track['aimv']['aspect']]
    cand_id = store.uid()
    folder = clip_dir(track_id, clip_id)
    folder.mkdir(parents=True, exist_ok=True)
    start = folder/f'{cand_id}_start.png'
    start_from, name = None, None
    try:
        if chain is None:
            fit(store.path(clip['image']), start, size)
        else:
            video, start_from = chain
            raw = work/f'{cand_id}_last.png'
            last_frame(video, raw, cancel)
            fit(raw, start, size)
        name = comfy.put_input(start, f'suno-aimv-{cand_id}.png')
        seed = random.randint(1, 2**31-1)
        comfy.use('ltx')
        output = comfy.run_graph(draft_graph(name, clip, size, seed, f'suno-aimv/{cand_id}'), cancel, timeout=2400, label='영상 생성')
        video = _take(output, folder/f'{cand_id}.mp4')
        thumbnail(video, folder/f'{cand_id}_thumb.jpg')
    except BaseException:
        for leftover in (start, folder/f'{cand_id}.mp4', folder/f'{cand_id}_thumb.jpg'):
            leftover.unlink(missing_ok=True)
        raise
    finally:
        if name:
            _drop_input(name)
    candidate = dict(id=cand_id, file=video.name, thumb=f'{cand_id}_thumb.jpg', start=start.name, seed=seed,
                     prompt=clip['prompt'], people=clip['people'], start_from=start_from, created=store.now())
    with store.LOCK:
        for c in store.STATE['tracks'][track_id]['aimv']['clips']:
            if c['id'] == clip_id:
                c['candidates'] = [*c.get('candidates', []), candidate]
                c['busy'] = None
        store.save()


def run_generate(job_id, track, options, work, cancel):
    from .jobs import progress
    _require_comfy()
    ids = options.get('clips') or []
    order = [c['id'] for c in _clips(track)]
    ids = sorted(set(ids), key=order.index)
    if not ids:
        raise ValueError('생성할 클립이 없습니다.')
    _hold_gpu(cancel)
    done, failed = 0, []
    try:
        for n, clip_id in enumerate(ids):
            if cancel.is_set():
                raise media.Cancelled()
            number = order.index(clip_id)+1
            label = f'CLIP {number:02d} ({n+1}/{len(ids)})'
            progress(job_id, n/len(ids), f'{label} · LTX로 영상 생성 중 · 한 클립에 2~4분(처음엔 모델 로딩으로 더 걸림)')
            try:
                draft_one(job_id, track['id'], clip_id, work, cancel, label)
                done += 1
            except media.Cancelled:
                raise
            except Exception as error:   # 한 클립이 실패해도 일괄 생성은 계속한다
                if len(ids) == 1:
                    raise
                failed.append(number)
                _edit(track['id'], clip_id, error=str(error)[:300])
            finally:
                _edit(track['id'], clip_id, busy=None)
    finally:
        comfy.GPU.release()
    with store.LOCK:
        store.STATE['jobs'][job_id]['summary'] = f'{done}개 클립 생성'+(f' · 실패 CLIP {", ".join(f"{x:02d}" for x in failed)}' if failed else '')


def run_prompt(job_id, track, options, work, cancel):
    from .jobs import progress
    ids = options.get('clips') or []
    for n, clip_id in enumerate(ids):
        if cancel.is_set():
            raise media.Cancelled()
        track = store.track(track['id'])
        index, clip = _find(track, clip_id)
        progress(job_id, n/len(ids), f'CLIP {index+1:02d} · Claude가 움직임 프롬프트를 쓰는 중')
        write_prompt(track, clip, work, cancel)


def run_prepare(job_id, track, options, work, cancel):
    """LTX를 미리 올린다: 다른 모델이 있으면 내리고, 아주 짧은 시험 생성으로 모델을 로딩한다."""
    from .jobs import progress
    _require_comfy()
    if comfy.LOADED['model'] == 'ltx':
        return
    _hold_gpu(cancel)
    try:
        progress(job_id, .1, '다른 모델을 내리고 LTX-2.5를 올리는 중 · 1~3분')
        comfy.use('ltx')
        image = work/'warmup.png'
        Image.new('RGB', (320, 192), (40, 40, 48)).save(image)
        name = comfy.put_input(image, f'suno-aimv-warmup-{job_id}.png')
        try:
            clip = {'prompt': 'A still dark room.', 'people': False, 'frames_gen': 9}
            output = comfy.run_graph(draft_graph(name, clip, (320, 192), 1, f'suno-aimv/warmup-{job_id}'), cancel, timeout=1200, label='모델 준비')
            Path(output).unlink(missing_ok=True)
        finally:
            _drop_input(name)
    except Exception:
        comfy.LOADED['model'] = None
        raise
    finally:
        comfy.GPU.release()


# ---------- ③ SR: 1080p 다듬기(LTX) → 4K(RTX) ----------
def refine_one(track_id, clip_id, cancel):
    track = store.track(track_id)
    index, clip = _find(track, clip_id)
    folder = clip_dir(track_id, clip_id)
    target = folder/'sr1080.mp4'
    if target.is_file():
        return target
    cand = next((c for c in clip['candidates'] if c['id'] == clip.get('chosen')), None)
    if not cand:
        raise ValueError(f'CLIP {index+1:02d}을 먼저 확정해 주세요.')
    video_name = comfy.put_input(folder/cand['file'], f"suno-aimv-{cand['id']}.mp4")
    image_name = comfy.put_input(folder/cand['start'], f"suno-aimv-{cand['id']}_start.png")
    try:
        comfy.use('ltx')
        output = comfy.run_graph(refine_graph(video_name, image_name, {**clip, 'people': cand.get('people', clip['people'])},
                                              cand['prompt'], f'suno-aimv/{clip_id}-1080'), cancel, timeout=3600, label='1080p 다듬기')
        return _take(output, target)
    finally:
        _drop_input(video_name)
        _drop_input(image_name)


def rtx_one(track_id, clip_id, cancel):
    track = store.track(track_id)
    index, clip = _find(track, clip_id)
    folder = clip_dir(track_id, clip_id)
    source, target = folder/'sr1080.mp4', folder/'sr4k.mp4'
    width, height = UHD[track['aimv']['aspect']]
    if not COMFY_PYTHON.is_file():
        raise ValueError(f'ComfyUI 파이썬을 찾을 수 없습니다: {COMFY_PYTHON}')
    command = [str(COMFY_PYTHON), '-I', str(RTX_SCRIPT), str(source), str(target), '--size', f'{width}x{height}',
               '--frames', str(clip['frames_out']), '--fps', str(FPS_OUT), '--ffmpeg', media.executable('ffmpeg')]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               env={**os.environ, 'PYTHONIOENCODING': 'utf-8'}, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    while True:
        try:
            out, err = process.communicate(timeout=1)
            break
        except subprocess.TimeoutExpired:
            if cancel.is_set():
                process.kill()
                process.communicate()
                raise media.Cancelled()
    if process.returncode or not target.is_file():
        raise ValueError('4K 업스케일(RTX) 실패: '+err.decode('utf-8', 'replace').strip()[-400:])
    thumbnail(target, folder/'sr4k_thumb.jpg')
    cand = next((c for c in clip['candidates'] if c['id'] == clip.get('chosen')), {})
    sr = dict(file='sr4k.mp4', thumb='sr4k_thumb.jpg', size=[width, height], seed=cand.get('seed'), prompt=cand.get('prompt', clip['prompt']),
              created=store.now())
    # 상위 단계(4K)가 생겼으니 하위 단계 원본(초안·시작 그림·1080p)은 지운다(용량)
    for item in clip['candidates']:
        for key in ('file', 'thumb', 'start'):
            (folder/item[key]).unlink(missing_ok=True)
    source.unlink(missing_ok=True)
    _edit(track_id, clip_id, sr=sr, candidates=[], busy=None, error='')


def run_sr(job_id, track, options, work, cancel):
    from .jobs import progress
    _require_comfy()
    order = [c['id'] for c in _clips(track)]
    ids = sorted(set(options.get('clips') or []), key=order.index)
    if not ids:
        raise ValueError('SR할 클립이 없습니다. 영상을 확정한 클립만 SR할 수 있습니다.')
    total, failed, done = len(ids)*2, [], []
    _hold_gpu(cancel)
    try:
        # 1080p 다듬기를 모두 끝낸 뒤 모델을 내리고 RTX 4K를 돌린다(12GB VRAM에서 함께 돌리지 않음)
        ready = []
        for n, clip_id in enumerate(ids):
            if cancel.is_set():
                raise media.Cancelled()
            number = order.index(clip_id)+1
            progress(job_id, n/total, f'CLIP {number:02d} ({n+1}/{len(ids)}) · 1080p 다듬기(LTX) · 한 클립에 약 10분')
            _edit(track['id'], clip_id, busy='sr', error='')
            try:
                refine_one(track['id'], clip_id, cancel)
                ready.append(clip_id)
            except media.Cancelled:
                raise
            except Exception as error:
                if len(ids) == 1:
                    raise
                failed.append(number)
                _edit(track['id'], clip_id, error=str(error)[:300], busy=None)
        comfy.free()
        for n, clip_id in enumerate(ready):
            if cancel.is_set():
                raise media.Cancelled()
            number = order.index(clip_id)+1
            progress(job_id, (len(ids)+n)/total, f'CLIP {number:02d} ({n+1}/{len(ready)}) · 4K 업스케일(RTX VSR)')
            try:
                rtx_one(track['id'], clip_id, cancel)
                done.append(number)
            except media.Cancelled:
                raise
            except Exception as error:
                if len(ids) == 1:
                    raise
                failed.append(number)
                _edit(track['id'], clip_id, error=str(error)[:300], busy=None)
    finally:
        with store.LOCK:
            for c in store.STATE['tracks'][track['id']].get('aimv', {}).get('clips', []):
                if c['id'] in ids:
                    c['busy'] = None
            store.save()
        comfy.GPU.release()
    with store.LOCK:
        store.STATE['jobs'][job_id]['summary'] = f'{len(done)}개 클립 4K 완료'+(f' · 실패 CLIP {", ".join(f"{x:02d}" for x in sorted(failed))}' if failed else '')


def process(job_id, track, kind, options, work, cancel):
    {'aimv_prompt': run_prompt, 'aimv_gen': run_generate, 'aimv_sr': run_sr, 'aimv_prepare': run_prepare}[kind](
        job_id, track, options, work, cancel)


# ---------- 라우트 ----------
def _guard(track_id):
    try:
        return store.track(track_id)
    except ValueError as error:
        raise HTTPException(404, str(error))


def _active(track_id):
    with store.LOCK:
        return any(j['track_id'] == track_id and j['kind'] in KINDS and j['status'] in ('queued', 'running')
                   for j in store.STATE['jobs'].values())


@router.post('/api/tracks/{track_id}/aimv/import')
def import_route(track_id: str):
    _guard(track_id)
    if _active(track_id):
        raise HTTPException(400, 'AI 영상 작업이 끝난 뒤 다시 가져와 주세요.')
    try:
        return import_plan(track_id)
    except ValueError as error:
        raise HTTPException(400, str(error))


@router.get('/api/tracks/{track_id}/aimv/check')
def check_route(track_id: str):
    """i2MV가 가져온 뒤 바뀌었는지(타이밍·확정 이미지·비율)."""
    track = _guard(track_id)
    try:
        current = signature(track)
    except ValueError as error:
        return {'changed': False, 'error': str(error)}
    return {'changed': bool(track.get('aimv')) and track['aimv'].get('signature') != current, 'error': ''}


class ClipEdit(BaseModel):
    desc_ko: str | None = Field(None, max_length=500)
    prompt: str | None = Field(None, max_length=2000)
    people: bool | None = None


@router.patch('/api/tracks/{track_id}/aimv/clips/{clip_id}')
def edit_route(track_id: str, clip_id: str, value: ClipEdit):
    track = _guard(track_id)
    try:
        _, clip = _find(track, clip_id)
        changes = {}
        if value.desc_ko is not None and value.desc_ko != clip.get('desc_ko'):
            changes.update(desc_ko=value.desc_ko.strip(), prompt_stale=True, prompt_edited=False)
        if value.prompt is not None and value.prompt.strip() != clip.get('prompt'):
            changes.update(prompt=value.prompt.strip(), prompt_edited=bool(value.prompt.strip()), prompt_stale=False)
        if value.people is not None:
            changes['people'] = value.people
        if changes:
            _edit(track_id, clip_id, **changes)
    except ValueError as error:
        raise HTTPException(400, str(error))
    return store.track(track_id)


class Confirm(BaseModel):
    candidate: str | None = Field(None, max_length=40)


@router.post('/api/tracks/{track_id}/aimv/clips/{clip_id}/confirm')
def confirm_route(track_id: str, clip_id: str, value: Confirm):
    """확정: 고른 후보만 남기고 나머지 초안은 지운다. candidate가 없으면 확정 취소(SR 전까지만)."""
    track = _guard(track_id)
    if _active(track_id):
        raise HTTPException(400, 'AI 영상 작업이 끝난 뒤 확정해 주세요.')
    try:
        _, clip = _find(track, clip_id)
    except ValueError as error:
        raise HTTPException(400, str(error))
    if clip.get('sr'):
        raise HTTPException(400, '이미 4K까지 끝난 클립입니다.')
    folder = clip_dir(track_id, clip_id)
    if not value.candidate:
        _edit(track_id, clip_id, chosen=None)
        return store.track(track_id)
    keep = next((c for c in clip['candidates'] if c['id'] == value.candidate), None)
    if not keep:
        raise HTTPException(400, '후보를 찾을 수 없습니다.')
    for item in clip['candidates']:
        if item['id'] != keep['id']:
            for key in ('file', 'thumb', 'start'):
                (folder/item[key]).unlink(missing_ok=True)
    _edit(track_id, clip_id, candidates=[keep], chosen=keep['id'], prompt=keep['prompt'], people=keep.get('people', clip['people']))
    return store.track(track_id)


@router.delete('/api/tracks/{track_id}/aimv/clips/{clip_id}/candidates/{cand_id}')
def delete_candidate(track_id: str, clip_id: str, cand_id: str):
    track = _guard(track_id)
    if _active(track_id):
        raise HTTPException(400, 'AI 영상 작업이 끝난 뒤 지워 주세요.')
    try:
        _, clip = _find(track, clip_id)
    except ValueError as error:
        raise HTTPException(400, str(error))
    folder = clip_dir(track_id, clip_id)
    if cand_id == 'sr' and clip.get('sr'):
        for key in ('file', 'thumb'):
            (folder/clip['sr'][key]).unlink(missing_ok=True)
        _edit(track_id, clip_id, sr=None, chosen=None)
        return store.track(track_id)
    item = next((c for c in clip['candidates'] if c['id'] == cand_id), None)
    if not item:
        raise HTTPException(400, '후보를 찾을 수 없습니다.')
    for key in ('file', 'thumb', 'start'):
        (folder/item[key]).unlink(missing_ok=True)
    _edit(track_id, clip_id, candidates=[c for c in clip['candidates'] if c['id'] != cand_id],
          chosen=None if clip.get('chosen') == cand_id else clip.get('chosen'))
    return store.track(track_id)


FILE_NAME = re.compile(r'^(?:[0-9a-f]{8,40}(?:_thumb\.jpg|_start\.png|\.mp4)|sr4k(?:_thumb\.jpg|\.mp4))$')


@router.get('/api/tracks/{track_id}/aimv/clips/{clip_id}/file/{name}')
def file_route(track_id: str, clip_id: str, name: str):
    track = _guard(track_id)
    if not FILE_NAME.match(name):
        raise HTTPException(404, '파일이 없습니다.')
    try:
        _find(track, clip_id)
    except ValueError:
        raise HTTPException(404, '파일이 없습니다.')
    target = clip_dir(track_id, clip_id)/name
    if not target.is_file():
        raise HTTPException(404, '파일이 없습니다.')
    return FileResponse(target)


@router.get('/api/tracks/{track_id}/aimv/clips/{clip_id}/source')
def source_route(track_id: str, clip_id: str):
    """클립의 시작 이미지(i2MV 확정 이미지 원본)."""
    track = _guard(track_id)
    try:
        _, clip = _find(track, clip_id)
    except ValueError:
        raise HTTPException(404, '파일이 없습니다.')
    target = store.path(clip['image'])
    if not target.is_file():
        raise HTTPException(404, '파일이 없습니다.')
    return FileResponse(target)


class JobRequest(BaseModel):
    clips: list[str] = Field(default_factory=list, max_length=500)


def _submit(track_id, kind, ids):
    from . import jobs
    track = _guard(track_id)
    try:
        if kind != 'aimv_prepare':
            known = {c['id'] for c in _clips(track)}
            if not ids or not set(ids) <= known:
                raise ValueError('클립을 골라 주세요.')
        if kind in ('aimv_gen', 'aimv_sr', 'aimv_prepare') and not comfy.running():
            raise ValueError('ComfyUI가 꺼져 있습니다. 화면에서 ComfyUI를 켠 뒤 다시 시도해 주세요.')
        if kind in ('aimv_gen', 'aimv_prompt'):
            from .ai_image import claude_bin
            if not claude_bin():
                raise ValueError('Claude CLI(claude)를 찾을 수 없습니다. 이 PC에 Claude Code가 설치되어 있어야 합니다.')
        return jobs.submit(track_id, kind, {'clips': ids})
    except ValueError as error:
        raise HTTPException(400, str(error))


@router.post('/api/tracks/{track_id}/aimv/prompt')
def prompt_route(track_id: str, value: JobRequest):
    return _submit(track_id, 'aimv_prompt', value.clips)


@router.post('/api/tracks/{track_id}/aimv/generate')
def generate_route(track_id: str, value: JobRequest):
    return _submit(track_id, 'aimv_gen', value.clips)


@router.post('/api/tracks/{track_id}/aimv/sr')
def sr_route(track_id: str, value: JobRequest):
    track = _guard(track_id)
    try:
        clips = {c['id']: c for c in _clips(track)}
    except ValueError as error:
        raise HTTPException(400, str(error))
    if any(not clips.get(i, {}).get('chosen') or clips[i].get('sr') for i in value.clips):
        raise HTTPException(400, '확정했고 아직 4K가 없는 클립만 SR할 수 있습니다.')
    return _submit(track_id, 'aimv_sr', value.clips)


@router.post('/api/tracks/{track_id}/aimv/prepare')
def prepare_route(track_id: str):
    return _submit(track_id, 'aimv_prepare', [])

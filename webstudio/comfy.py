"""다른 PC의 ComfyUI 서버 연결: 시험을 마친 Qwen Image 2.1 Turbo 워크플로로 그림을, LTX-2.5로 영상을 만든다.

서버는 밖에서 바로 들어갈 수 없어(127.0.0.1만 열림) 작업실이 SSH 터널을 열고 그 입구(URL)로 HTTP API를 쓴다. 파일도 모두 API로 주고받는다.
다른 작업과 함께 쓰는 서버다: 우리 작업만 취소하고, 대기열 비우기·전체 중단·모델 내리기·서버 종료는 하지 않는다.
워크플로 파일(workflows/image_qwen_image_2_1_turbo_t2i.json)에서 모델 이름·시그마·CFG·샘플러를 읽어 API 형식 그래프를 만든다.
프롬프트 확장(Prompt Enhancer)은 쓰지 않는다 — 명세는 Claude/계획 단계에서 이미 영어 문장으로 만든다.
참고 이미지가 있으면 TextEncodeQwenImage21의 이미지 입력으로 넣어 화풍·색감만 맞춘다(인물·소품·장소는 따르지 않음).
사용자가 화면의 버튼으로 연결하고 끊는다(연결되어 있으면 ComfyUI로, 끊겨 있으면 Codex로 그림).
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from studio import media
from . import store

HOST_FILE = store.DATA/'comfy_host.txt'      # 서버 주소 한 줄(계정@주소). 공개 저장소에 올라가지 않게 코드에 적지 않는다


def _read_host():
    try:
        return HOST_FILE.read_text(encoding='utf-8-sig').strip()
    except OSError:
        return ''


HOST = os.environ.get('SUNO_COMFY_HOST') or _read_host()                # SSH 키로 접속한다(비밀번호 없음)
URL = os.environ.get('SUNO_COMFY_URL', 'http://127.0.0.1:8190')         # 이 PC 쪽 터널 입구
REMOTE_PORT = 8188
WORKFLOW = Path(os.environ.get('SUNO_COMFY_WORKFLOW', str(Path(__file__).parent/'workflows'/'image_qwen_image_2_1_turbo_t2i.json')))
MODEL_LABEL = 'Qwen Image 2.1 Turbo'
START_TIMEOUT = 240
RECONNECT = 180        # 작업 중에 연결이 끊기면 이 시간(초)까지 다시 이어 본다
# 1.4~1.6 MP: 1080p 영상 배경으로 충분하다.
SIZES = {'16:9': (1600, 896), '9:16': (896, 1600), '1:1': (1280, 1280)}
DEFAULTS = dict(unet='qwen_image_2.1_turbo_int8_convrot.safetensors', weight_dtype='default',
                clip='qwen3vl_8b_int8_convrot.safetensors', clip_type='qwen_image', clip_device='default',
                vae='qwen_image_2.1_vae_bf16.safetensors', sampler='euler', cfg=1.0,
                sigmas='1.0, 0.978453, 0.95418, 0.926626, 0.89508, 0.845148, 0.704534, 0.414568, 0',
                cache_device='auto', cache_dtype='default', resolution=1024)
REFERENCE_NOTE = ('Image 1 is only a style reference. Copy only its art style, brushwork, color palette and lighting mood. '
                  'Do NOT copy its people, characters, objects, place or composition. Draw this completely new scene: ')


EDIT_NOTE = ('Image 1 is the base picture to edit. Keep its main subject, composition and layout, '
             'and change it to match this description: ')


class ComfyError(ValueError):
    pass


LOST = (OSError, http.client.HTTPException, json.JSONDecodeError)    # 연결이 끊겼거나 응답이 깨짐(urllib 오류는 OSError)


# ---- 우리 작업끼리의 순서 ----
# 작업실이 마지막으로 쓴 모델('qwen' | 'ltx' | None). 올리고 내리는 것은 ComfyUI가 알아서 한다.
LOADED = {'model': None}
AHEAD = {'count': 0}          # 함께 쓰는 서버에서 우리보다 앞선 작업 수(화면 표시용)
GPU = threading.Lock()          # AI 영상 작업이 몇 시간 동안 잡고 있을 수 있다


def use(model):
    LOADED['model'] = model


def busy_with_video():
    return GPU.locked() and LOADED['model'] == 'ltx'


def _request(path, data=None, timeout=10, body=None, content_type=None):
    if body is None and data is not None:
        body, content_type = json.dumps(data).encode(), 'application/json'
    request = urllib.request.Request(URL+path, data=body, headers={'Content-Type': content_type} if body else {})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read()
        return raw if path.startswith('/view') else (json.loads(raw) if raw else {})


def running():
    try:
        # 꺼져 있으면 0.3초 안에 안다. 켜져 있으면 바빠도 접속은 바로 되므로 응답은 2초까지 기다린다
        socket.create_connection((urllib.parse.urlparse(URL).hostname, PORT), timeout=.3).close()
        _request('/system_stats', timeout=2)
        return True
    except (urllib.error.URLError, OSError, ValueError):
        return False


def settings(path=None):
    """워크플로 파일에서 모델·샘플링 값을 읽는다. 읽지 못한 값은 시험한 기본값을 쓴다."""
    values = dict(DEFAULTS)
    try:
        data = json.loads(Path(path or WORKFLOW).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return values
    subgraphs = data.get('definitions', {}).get('subgraphs', []) or []
    nodes = list(data.get('nodes', []))+[n for sg in subgraphs for n in sg.get('nodes', [])]
    def widgets(kind):
        return next((n.get('widgets_values') or [] for n in nodes if n.get('type') == kind), [])
    def first(kind, index, key, cast=str):
        found = widgets(kind)
        if len(found) > index and found[index] not in (None, ''):
            try:
                values[key] = cast(found[index])
            except (TypeError, ValueError):
                pass
    first('UNETLoader', 0, 'unet'); first('UNETLoader', 1, 'weight_dtype')
    first('VAELoader', 0, 'vae'); first('KSamplerSelect', 0, 'sampler')
    first('ManualSigmas', 0, 'sigmas'); first('CFGGuider', 0, 'cfg', float)
    first('QwenImage21Cache', 0, 'cache_device'); first('QwenImage21Cache', 1, 'cache_dtype')
    first('TextEncodeQwenImage21', 2, 'resolution', int)
    # 서브그래프로 묶인 워크플로: 바깥 노드의 위젯 값이 서브그래프 입력 순서대로 들어 있다(안쪽 값보다 우선).
    for sg in subgraphs:
        outer = next((n for n in data.get('nodes', []) if n.get('type') == sg.get('id')), None)
        if not outer:
            continue
        named = dict(zip([i.get('name') for i in sg.get('inputs', [])], outer.get('widgets_values') or []))
        for source, key in (('unet_name', 'unet'), ('clip_name', 'clip'), ('vae_name', 'vae'), ('scheduler', 'sampler'),
                            ('device', 'cache_device'), ('dtype_1', 'cache_dtype')):
            if isinstance(named.get(source), str) and named[source]:
                values[key] = named[source]
    loader = next((n.get('widgets_values') for n in nodes if n.get('type') == 'CLIPLoader'
                   and (n.get('widgets_values') or [None])[0] == values['clip']), None)
    if loader and len(loader) > 1:
        values['clip_type'] = loader[1]
        if len(loader) > 2:
            values['clip_device'] = loader[2]
    return values


def model_installed():
    """워크플로가 쓰는 모델이 서버에 모두 있는지."""
    s = settings()
    try:
        return all(s[key] in _request('/models/'+folder)
                   for folder, key in (('diffusion_models', 'unet'), ('text_encoders', 'clip'), ('vae', 'vae')))
    except LOST:
        raise ComfyError('ComfyUI 서버가 응답하지 않습니다. 잠시 뒤 다시 시도해 주세요.')


def status():
    alive = running()
    try:
        model = not alive or model_installed()
    except ComfyError:
        model = True   # 연결되어 있지 않으면 알 수 없으므로 있다고 본다(그릴 때 다시 확인한다)
    return {'workflow': WORKFLOW.name, 'model': model, 'running': alive, 'model_name': MODEL_LABEL, 'sizes': SIZES}


# ---------- 연결 · 끊기 (사용자가 버튼으로 한다) ----------
_phase = {'name': None, 'since': 0.0, 'error': ''}
_cache = {'at': 0.0, 'running': False}
_tunnel = {'process': None}
_lock = threading.Lock()      # _phase를 잠깐 고칠 때만 잡는다(화면 갱신이 기다리지 않게)
_action = threading.Lock()    # 연결·끊기를 한 번에 하나씩
PORT = urllib.parse.urlparse(URL).port or 80
WANTED = store.DATA/'comfy-connected'     # 연결해 둔 상태. 작업실을 다시 켜면 이어서 연결한다
TUNNEL_LOG = store.DATA/'comfy-tunnel.log'
_WINDOWS_SSH = Path(os.environ.get('SystemRoot', r'C:\Windows'))/'System32'/'OpenSSH'/'ssh.exe'
SSH = [str(_WINDOWS_SSH) if _WINDOWS_SSH.is_file() else 'ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8']
# start.sh는 두 번 켜지는 것을 막지 않으므로, 응답하거나 켜지는 중이면 그대로 둔다
BOOT = (f"curl -s -m 3 -o /dev/null 127.0.0.1:{REMOTE_PORT}/system_stats || pgrep -f '[m]ain.py .*--port {REMOTE_PORT}' > /dev/null "
        "|| (cd ~/ComfyUI && ./start.sh < /dev/null)")


def remote(command, timeout=30):
    """서버에서 명령 하나를 실행한다."""
    if not HOST:
        raise ComfyError('ComfyUI 서버 주소가 없습니다. 작업실 데이터 폴더의 comfy_host.txt에 계정@주소를 한 줄로 적고 작업실을 다시 켜 주세요.')
    try:
        result = subprocess.run([*SSH, HOST, command], stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.TimeoutExpired):
        raise ComfyError(f'ComfyUI 서버({HOST})에 접속하지 못했습니다. 서버 PC가 켜져 있는지 확인해 주세요.')
    if result.returncode:
        detail = result.stderr.decode(errors='replace').strip().splitlines()
        raise ComfyError(f'ComfyUI 서버({HOST})에 접속하지 못했습니다. '+(detail[-1][:200] if detail else '서버 PC가 켜져 있는지 확인해 주세요.'))


def tunnel_dead():
    return _tunnel['process'] is not None and _tunnel['process'].poll() is not None


def _close_tunnel():
    process, _tunnel['process'] = _tunnel['process'], None
    if process and process.poll() is None:
        process.kill()
        process.wait(5)


def _open_tunnel():
    _close_tunnel()
    with TUNNEL_LOG.open('wb') as log:
        _tunnel['process'] = subprocess.Popen(
            [*SSH, '-N', '-o', 'ExitOnForwardFailure=yes', '-o', 'ServerAliveInterval=15',
             '-L', f'127.0.0.1:{PORT}:127.0.0.1:{REMOTE_PORT}', HOST],
            stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def last_log_line():
    try:
        lines = [line.strip() for line in TUNNEL_LOG.read_text(encoding='utf-8', errors='replace').splitlines() if line.strip()]
    except OSError:
        return ''
    return lines[-1][:200] if lines else ''


def probe(max_age=2.0):
    """화면 갱신용 가동 확인(짧게 캐시)."""
    if time.monotonic()-_cache['at'] > max_age:
        alive = running()
        _cache.update(at=time.monotonic(), running=alive)   # 확인이 끝난 시각부터 센다
    return _cache['running']


def state():
    """running · starting · stopping · stopped (+ 실패 안내)."""
    alive = probe()   # 네트워크 확인은 잠금 밖에서
    with _lock:
        phase, now = _phase['name'], time.monotonic()
        if phase == 'starting' and not alive and tunnel_dead():
            _phase['error'] = 'ComfyUI 서버와 연결이 바로 끊겼습니다. '+last_log_line()
            _phase['name'] = phase = None
        if phase == 'starting' and (alive or now-_phase['since'] > START_TIMEOUT):
            if not alive:
                _phase['error'] = 'ComfyUI 서버가 시간 안에 응답하지 않았습니다. 서버 PC에서 ComfyUI가 켜지는지 확인해 주세요.'
            _phase['name'] = phase = None
        if phase == 'stopping' and (not alive or now-_phase['since'] > 30):
            _phase['name'] = phase = None
        name = phase or ('running' if alive else 'stopped')
        if not alive:
            LOADED['model'] = None
        error = _phase['error']
        if name == 'stopped' and not error and WANTED.exists():
            error = '서버와 연결이 끊겨 다시 연결해 보는 중입니다. 서버 PC의 ComfyUI가 꺼져 있으면 ‘ComfyUI 연결’을 눌러 켜 주세요.'
        return {'state': name, 'running': alive, 'error': error, 'ahead': AHEAD['count'], 'model_name': MODEL_LABEL,
                'loaded': LOADED['model'] if alive else None, 'video_busy': busy_with_video()}


def require_running():
    """연결해 두었는데 끊겼으면 다시 이어질 때까지 잠시 기다린다(여러 장을 만드는 도중의 짧은 끊김)."""
    end = time.monotonic()+RECONNECT
    while not running():
        if WANTED.exists() and time.monotonic() < end:
            _reopen()
            time.sleep(2)
            continue
        raise ComfyError('ComfyUI 서버와 연결되어 있지 않습니다. 화면의 ‘ComfyUI 연결’ 버튼을 먼저 눌러 주세요.')


def start():
    """서버의 ComfyUI가 꺼져 있으면 켜고 터널을 연다(이미 연결되어 있으면 그대로)."""
    with _action:
        if running():
            WANTED.touch()
            _cache.update(at=time.monotonic(), running=True)
            return
        with _lock:
            _phase.update(name='starting', since=time.monotonic(), error='')
        _close_tunnel()
        try:
            remote(BOOT)
            _open_tunnel()
        except Exception as error:
            with _lock:
                _phase.update(name=None, error=str(error))
            raise
        WANTED.touch()
        with _lock:
            _phase.update(since=time.monotonic())


def stop():
    """터널만 닫는다. 서버의 ComfyUI는 다른 작업도 쓰므로 끄지 않는다."""
    with _action:
        WANTED.unlink(missing_ok=True)
        with _lock:
            _phase.update(name='stopping', since=time.monotonic(), error='')
        _close_tunnel()
        _cache.update(at=0.0)


def close():
    """작업실이 꺼질 때 터널을 남기지 않는다(연결해 둔 상태는 그대로 기억)."""
    with _action:
        _close_tunnel()


def keep_connected():
    """연결해 둔 동안 터널이 끊겨 있으면 다시 연다(작업실을 다시 켰을 때 포함). 서버의 ComfyUI는 저절로 켜지 않는다 —
    LoRA 학습처럼 일부러 내려 둔 때일 수 있어, 켜는 것은 사용자가 버튼을 누를 때만 한다."""
    def loop():
        while True:
            try:
                _reopen()
            except OSError:
                pass
            time.sleep(20)
    threading.Thread(target=loop, daemon=True).start()


def _reopen():
    """터널이 끊겼으면 다시 연다. 사용자가 끊은 것은 되살리지 않는다."""
    with _action:
        if HOST and WANTED.exists() and (_tunnel['process'] is None or tunnel_dead()) and not running():
            _open_tunnel()


CLIENT = 'hoons-'+hashlib.sha256(str(store.DATA).encode()).hexdigest()[:16]     # 대기열에서 우리 작업을 알아보는 이름
_swept = {'done': False}
_sweep = threading.Lock()


def _sweep_leftovers():
    """작업 도중 작업실이 꺼져 서버에 남은 우리 작업과 하루 지난 우리 파일을, 켜고 나서 처음 쓸 때 한 번 치운다."""
    with _sweep:
        if _swept['done']:
            return
        queue = _request('/queue')
        for item in queue.get('queue_running', [])+queue.get('queue_pending', []):
            if len(item) > 3 and item[3].get('client_id') == CLIENT:
                _withdraw(item[1])
        _swept['done'] = True
    try:
        remote("find ~/ComfyUI/input ~/ComfyUI/output/suno-aimv -maxdepth 1 -type f -mmin +1440 "
               "'(' -name 'suno-ref-*' -o -name 'suno-aimv-*' -o -path '*/output/suno-aimv/*' ')' -delete 2> /dev/null; true", timeout=15)
    except ComfyError:
        pass


def _send(path, data=None, **options):
    """작업을 보내거나 파일을 올린다. 연결이 잠깐 끊겼으면 이어질 때까지 기다린다."""
    require_running()
    try:
        _sweep_leftovers()
        return _request(path, data, **options)
    except urllib.error.HTTPError as error:
        raise ComfyError('ComfyUI가 작업을 거부했습니다: '+error.read().decode(errors='replace')[:400])
    except LOST:
        raise ComfyError('ComfyUI 서버와 연결이 끊겼습니다. 다시 시도해 주세요.')


def upload(path, name=None):
    """파일을 ComfyUI input 폴더로 올리고 이름을 돌려준다."""
    path = Path(path)
    data, boundary = path.read_bytes(), uuid.uuid4().hex
    # 같은 그림은 같은 이름으로 덮어써 ComfyUI input 폴더에 사본이 쌓이지 않게 한다.
    name = name or f'suno-ref-{hashlib.sha256(data).hexdigest()[:16]}{path.suffix.lower() or ".png"}'
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\n'
            f'Content-Type: application/octet-stream\r\n\r\n').encode()+data + \
           f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n--{boundary}--\r\n'.encode()
    result = _send('/upload/image', body=body, content_type=f'multipart/form-data; boundary={boundary}', timeout=300)
    return result['name'] if not result.get('subfolder') else f"{result['subfolder']}/{result['name']}"


def qwen_workflow(prompt, width, height, seed, negative='', reference=None, values=None, edit=False, characters=()):
    """사용자 워크플로(Text to Image · Qwen Image 2.1)와 같은 그래프. 프롬프트 확장은 끈 상태."""
    s = values or settings()
    encode = {'clip': ['clip', 0], 'prompt': ((EDIT_NOTE if edit else REFERENCE_NOTE)+prompt) if reference else prompt,
              'negative_prompt': negative, 'resolution': s['resolution']}
    graph = {
        'unet': {'class_type': 'UNETLoader', 'inputs': {'unet_name': s['unet'], 'weight_dtype': s['weight_dtype']}},
        'cache': {'class_type': 'QwenImage21Cache', 'inputs': {'model': ['unet', 0], 'device': s['cache_device'], 'dtype': s['cache_dtype']}},
        'clip': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': s['clip'], 'type': s['clip_type'], 'device': s['clip_device']}},
        'vae': {'class_type': 'VAELoader', 'inputs': {'vae_name': s['vae']}},
        'encode': {'class_type': 'TextEncodeQwenImage21', 'inputs': encode},
        'latent': {'class_type': 'EmptyLatentImage', 'inputs': {'width': width, 'height': height, 'batch_size': 1}},
        'noise': {'class_type': 'RandomNoise', 'inputs': {'noise_seed': seed}},
        'guider': {'class_type': 'CFGGuider', 'inputs': {'model': ['cache', 0], 'positive': ['encode', 0],
                                                          'negative': ['encode', 1], 'cfg': s['cfg']}},
        'sampler': {'class_type': 'KSamplerSelect', 'inputs': {'sampler_name': s['sampler']}},
        'sigmas': {'class_type': 'ManualSigmas', 'inputs': {'sigmas': s['sigmas']}},
        'sample': {'class_type': 'SamplerCustomAdvanced', 'inputs': {'noise': ['noise', 0], 'guider': ['guider', 0],
                                                                     'sampler': ['sampler', 0], 'sigmas': ['sigmas', 0],
                                                                     'latent_image': ['latent', 0]}},
        'decode': {'class_type': 'VAEDecode', 'inputs': {'samples': ['sample', 0], 'vae': ['vae', 0]}},
        'out': {'class_type': 'PreviewImage', 'inputs': {'images': ['decode', 0]}},  # temp 폴더 → output을 어지럽히지 않음
    }
    if reference:
        graph['reference'] = {'class_type': 'LoadImage', 'inputs': {'image': reference}}
        encode.update({'images.image_1': ['reference', 0], 'vae': ['vae', 0]})
    # 등장 인물 그림: 기준 그림 다음 번호(Image 2…), 없으면 Image 1부터
    for index, name in enumerate(characters, start=2 if reference else 1):
        graph[f'character{index}'] = {'class_type': 'LoadImage', 'inputs': {'image': name}}
        encode.update({f'images.image_{index}': [f'character{index}', 0], 'vae': ['vae', 0]})
    return graph


def generate(prompt, width, height, seed, cancel=None, timeout=900, negative='', reference=None, edit=False, characters=()):
    """이미지 한 장을 만들고 PNG 바이트를 돌려준다. reference는 그림 입력 파일 경로.
    edit=True면 그 그림을 바탕으로 고쳐 그린다(컷의 기준 그림). 화풍 참고는 그림이 아니라 글로 넘긴다."""
    if not GPU.acquire(blocking=False):
        raise ComfyError('AI 영상 작업이 ComfyUI를 쓰고 있습니다. 영상 작업이 끝난 뒤 다시 그려 주세요(Codex는 그대로 쓸 수 있습니다).')
    try:
        use('qwen')
        return _generate(prompt, width, height, seed, cancel, timeout, negative, reference, edit, characters)
    finally:
        GPU.release()


def _generate(prompt, width, height, seed, cancel, timeout, negative, reference, edit, characters):
    if not model_installed():
        raise ComfyError(f'ComfyUI 서버에 Qwen Image 2.1 모델 파일이 없습니다(워크플로: {WORKFLOW.name}).')
    sent = []
    try:
        for path in [*([reference] if reference else []), *characters]:
            sent.append(upload(path))
        name, people = (sent[0], sent[1:]) if reference else (None, sent)
        queued = _send('/prompt', {'prompt': qwen_workflow(prompt, width, height, seed, negative, name, edit=edit,
                                                           characters=people), 'client_id': CLIENT}, timeout=30)
        # 그림은 마스터링·가사 작업과 한 줄에서 돌므로 앞 작업을 기다리는 시간도 제한에 넣는다
        for output in _outputs(queued['prompt_id'], cancel, timeout, 1, '이미지 생성', patient=False):
            for image in output.get('images', []):
                return _view(image)
    finally:
        if sent:
            drop('input', *sent)
    raise ComfyError('ComfyUI가 이미지를 돌려주지 않았습니다.')


def _withdraw(prompt_id):
    """우리 작업만 거둔다. prompt_id 없는 /interrupt는 남의 작업까지 멈춘다."""
    for path, data in (('/queue', {'delete': [prompt_id]}), ('/interrupt', {'prompt_id': prompt_id})):
        try:
            _request(path, data, timeout=5)
        except LOST:
            pass


def _outputs(prompt_id, cancel, timeout, every, label, patient=True):
    try:
        return _wait(prompt_id, cancel, timeout, every, label, patient)
    finally:
        AHEAD['count'] = 0


def _wait(prompt_id, cancel, timeout, every, label, patient):
    """작업이 끝날 때까지 기다려 노드별 결과를 돌려준다. patient면 다른 사람의 앞 작업을 기다리는 동안은 제한 시간을 세지 않는다."""
    end, lost, missing = time.monotonic()+timeout, None, 0
    while True:
        if cancel is not None and cancel.is_set():
            _withdraw(prompt_id)
            raise media.Cancelled()
        try:
            history = _request(f'/history/{prompt_id}', timeout=10).get(prompt_id)
            queue = {} if history else _request('/queue', timeout=10)
            lost = None
        except LOST:
            lost = lost or time.monotonic()
            if time.monotonic()-lost > RECONNECT:
                raise ComfyError('ComfyUI 서버와 연결이 끊겼습니다. 다시 연결한 뒤 시도해 주세요.')
            _reopen()
            time.sleep(every)
            continue
        if history:
            status = history.get('status', {})
            if status.get('status_str') == 'error':
                messages = [m for m in status.get('messages', []) if m[0] == 'execution_error']
                if not messages:
                    raise ComfyError(f'{label}이 서버에서 중단되었습니다. 다시 시도해 주세요.')
                raise ComfyError(f'{label} 실패: '+messages[0][1].get('exception_message', '')[:400])
            return history.get('outputs', {}).values()
        active, pending = queue.get('queue_running', []), queue.get('queue_pending', [])
        mine = next((item[0] for item in pending if item[1] == prompt_id), None)
        AHEAD['count'] = 0 if mine is None else len(active)+sum(item[0] < mine for item in pending)
        if mine is not None:
            missing = 0
            if patient:
                end = time.monotonic()+timeout
        elif any(item[1] == prompt_id for item in active):
            missing = 0
        else:
            missing += 1    # 끝나는 순간에는 한 번쯤 어느 쪽에도 없을 수 있다
            if missing > 3:
                raise ComfyError('ComfyUI 서버가 다시 시작되어 작업이 사라졌습니다. 다시 시도해 주세요.')
        if time.monotonic() > end:     # 결과를 물어본 뒤에 따진다(PC가 잠들었다 깨어나도 끝난 결과는 받는다)
            _withdraw(prompt_id)
            raise ComfyError(f'{label}: 서버가 다른 작업으로 바쁩니다. 잠시 뒤 다시 시도해 주세요.' if mine is not None
                             else f'{label} 시간이 너무 오래 걸립니다.')
        time.sleep(every)


def _view(item):
    """결과 파일을 받는다. 오래 걸려 만든 것이라 연결이 잠깐 끊겨도 다시 받아 본다."""
    query = '/view?'+urllib.parse.urlencode({k: item.get(k, '') for k in ('filename', 'subfolder', 'type')})
    for wait in (2, 5, 10, None):
        try:
            return _request(query, timeout=300)
        except LOST:
            if wait is None:
                raise ComfyError('ComfyUI 서버에서 결과 파일을 받지 못했습니다. 다시 시도해 주세요.')
            _reopen()
            time.sleep(wait)


def run_graph(graph, cancel=None, timeout=3600, label='영상 생성'):
    """API 그래프를 보내고 끝날 때까지 기다린 뒤, 결과 mp4(type=output)를 받아 둔 임시 파일 경로를 돌려준다(서버의 사본은 지운다).
    LoadVideo 노드도 입력 영상(type=input)을 outputs에 넣으므로 그것은 결과로 보지 않는다."""
    queued = _send('/prompt', {'prompt': graph, 'client_id': CLIENT}, timeout=30)
    for output in _outputs(queued['prompt_id'], cancel, timeout, 2, label):
        for item in output.get('images', [])+output.get('videos', [])+output.get('gifs', []):
            if str(item.get('filename', '')).endswith('.mp4') and item.get('type', 'output') == 'output':
                data = _view(item)
                with tempfile.NamedTemporaryFile(suffix='.mp4', delete=False) as file:
                    file.write(data)
                drop('output', f"{item.get('subfolder', '')}/{item['filename']}".lstrip('/'))
                return Path(file.name)
    raise ComfyError(f'ComfyUI가 {label} 결과 영상을 돌려주지 않았습니다.')


def drop(folder, *names):
    """우리가 서버에 올리거나 만든 파일을 지운다(API에는 지우기가 없어 SSH로). 못 지워도 작업은 이어 간다."""
    names = [name for name in names if re.fullmatch(r'suno-(aimv/[\w-]+|aimv-[\w-]+|ref-[\w-]+)\.\w+', name, re.ASCII)]
    if not names:
        return
    try:
        remote('rm -f '+' '.join(f'~/ComfyUI/{folder}/{name}' for name in names), timeout=15)
    except ComfyError:
        pass

"""로컬 ComfyUI(127.0.0.1:8188) 연결: 사용자가 ComfyUI에서 시험을 마친 Qwen Image 2.1 Turbo 워크플로로 그린다.

워크플로 파일(C:\\ComfyUI\\workflows\\image_qwen_image_2_1_turbo_t2i.json)에서 모델 이름·시그마·CFG·샘플러를 읽어
API 형식 그래프를 만든다. 그래서 ComfyUI에서 워크플로 값을 바꾸면 여기에도 그대로 반영된다.
프롬프트 확장(Prompt Enhancer)은 쓰지 않는다 — 명세는 Claude/계획 단계에서 이미 영어 문장으로 만든다.
참고 이미지가 있으면 TextEncodeQwenImage21의 이미지 입력으로 넣어 화풍·색감만 맞춘다(인물·소품·장소는 따르지 않음).
사용자가 화면의 버튼으로 가동·종료한다(가동 중이면 ComfyUI로, 꺼져 있으면 Codex로 그림). 생성이 끝나면 /free로 GPU 메모리를 비운다.
"""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import hashlib
import uuid
from pathlib import Path

from studio import media

ROOT = Path(os.environ.get('SUNO_COMFY_ROOT', r'C:\ComfyUI'))
URL = os.environ.get('SUNO_COMFY_URL', 'http://127.0.0.1:8188')
WORKFLOW = Path(os.environ.get('SUNO_COMFY_WORKFLOW', str(ROOT/'workflows'/'image_qwen_image_2_1_turbo_t2i.json')))
MODEL_LABEL = 'Qwen Image 2.1 Turbo'
START_TIMEOUT = 240
EXTRA_ARGS = os.environ.get('SUNO_COMFY_ARGS', '').split()
# 1.4~1.6 MP: 1080p 영상 배경으로 충분하고 한 장에 30초 안팎(RTX 3060 12GB에서 시험).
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


class ComfyError(RuntimeError):
    pass


# ---- 모델 전환·GPU 순서 ----
# 스튜디오가 마지막으로 올린 모델을 서버가 켜져 있는 동안 기억한다('qwen' | 'ltx' | None).
# 12GB VRAM에 Qwen Image와 LTX-2.5가 함께 들어가지 않으므로 다른 모델이 올라가 있으면 먼저 내린다.
LOADED = {'model': None}
GPU = threading.Lock()          # AI 영상 작업이 몇 시간 동안 잡고 있을 수 있다


def use(model):
    """model을 쓰기 전에 부른다. 다른 모델이 올라가 있으면 내린다."""
    if LOADED['model'] not in (None, model):
        free()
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


def _model_file(folders, name):
    return any((ROOT/'models'/folder/name).is_file() for folder in folders)


def model_installed():
    s = settings()
    return (_model_file(('diffusion_models', 'unet'), s['unet']) and _model_file(('text_encoders', 'clip'), s['clip'])
            and _model_file(('vae',), s['vae']))


def status():
    return {'installed': (ROOT/'start.ps1').is_file(), 'workflow': WORKFLOW.name, 'workflow_found': WORKFLOW.is_file(),
            'model': model_installed(), 'running': running(), 'model_name': MODEL_LABEL, 'sizes': SIZES}


# ---------- 가동 · 종료 (사용자가 버튼으로 켜고 끈다) ----------
# 스튜디오 서버는 서버 관리자(ServerTray)의 작업 개체 안에서 돌기 때문에, 그 자식으로 띄우면 스튜디오를 재시작할 때
# ComfyUI도 같이 꺼진다. 그래서 Windows 관리 서비스(WMI)로 따로 띄워 백그라운드에서 독립적으로 돌게 한다.
_phase = {'name': None, 'since': 0.0, 'error': '', 'pid': None}
_cache = {'at': 0.0, 'running': False}
_lock = threading.Lock()      # _phase를 잠깐 고칠 때만 잡는다(화면 갱신이 기다리지 않게)
_action = threading.Lock()    # 가동·종료를 한 번에 하나씩
PORT = urllib.parse.urlparse(URL).port or 8188


def process_alive(pid):
    """가동시킨 실행기(cmd.exe)가 아직 살아 있는지. 바로 죽었으면 가동 실패로 본다."""
    if not pid:
        return True
    if os.name != 'nt':
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    import ctypes
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))   # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    try:
        code = ctypes.c_ulong()
        ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        return bool(ok) and code.value == 259                                 # STILL_ACTIVE
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


def last_log_line():
    try:
        text = (ROOT/'logs'/'suno-studio-launch.log').read_text(encoding='utf-8', errors='replace')
    except OSError:
        return ''
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return re.sub(r'\x1b\[[0-9;]*m', '', lines[-1])[:200] if lines else ''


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
        if phase == 'starting' and not alive and not process_alive(_phase['pid']):
            line = last_log_line()
            _phase['error'] = ('ComfyUI가 시작되자마자 종료되었습니다.'+(f' 마지막 기록: {line}' if line else '')
                               + f' ({ROOT/"logs"/"suno-studio-launch.log"})')
            _phase['name'] = phase = None
        if phase == 'starting' and (alive or now-_phase['since'] > START_TIMEOUT):
            if not alive:
                _phase['error'] = f'ComfyUI가 시간 안에 응답하지 않았습니다. {ROOT/"logs"/"suno-studio-launch.log"}를 확인해 주세요.'
            _phase['name'] = phase = None
        if phase == 'stopping' and (not alive or now-_phase['since'] > 30):
            _phase['name'] = phase = None
        name = phase or ('running' if alive else 'stopped')
        if not alive:
            LOADED['model'] = None
        return {'state': name, 'running': alive, 'error': _phase['error'], 'model_name': MODEL_LABEL,
                'loaded': LOADED['model'] if alive else None, 'video_busy': busy_with_video()}


def require_running():
    if not running():
        raise ComfyError('ComfyUI 서버가 꺼져 있습니다. 화면의 ‘ComfyUI 가동’ 버튼으로 먼저 켜 주세요.')


def _powershell(script, timeout=30):
    try:
        return subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', script],
                              capture_output=True, timeout=timeout, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired:
        raise ComfyError('Windows PowerShell이 제시간에 응답하지 않았습니다. 잠시 후 다시 시도해 주세요.')


def start():
    """창 없이 백그라운드로 가동한다(이미 켜져 있으면 그대로)."""
    with _action:
        if running():
            _cache.update(at=time.monotonic(), running=True)
            return
        script = ROOT/'start.ps1'
        if not script.is_file():
            raise ComfyError(f'ComfyUI를 찾을 수 없습니다: {ROOT}')
        log = (ROOT/'logs').resolve()
        log.mkdir(parents=True, exist_ok=True)
        extra = ' '.join(EXTRA_ARGS)
        # 로그는 cmd에서 받는다. PowerShell 5.1 안에서 *>로 돌리면 ComfyUI의 stderr 로그가 오류로 바뀌어
        # start.ps1($ErrorActionPreference='Stop')이 바로 멈춘다.
        command = (f'cmd.exe /c powershell.exe -NoProfile -ExecutionPolicy Bypass -File "{script}" {extra} '
                   f'> "{log/"suno-studio-launch.log"}" 2>&1')
        with _lock:
            _phase.update(name='starting', since=time.monotonic(), error='', pid=None)
        try:
            result = _powershell(
            "$si = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]0}; "
            f"$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{{CommandLine='{command.replace(chr(39), chr(39)*2)}'; "
                f"CurrentDirectory='{ROOT}'; ProcessStartupInformation=$si}}; \"$($r.ReturnValue) $($r.ProcessId)\"")
            answer = result.stdout.decode(errors='replace').split()
            if result.returncode != 0 or not answer or answer[0] != '0':
                raise ComfyError('ComfyUI를 가동하지 못했습니다: '+(result.stderr or result.stdout).decode(errors='replace')[-300:])
        except Exception:
            with _lock:
                _phase.update(name=None, pid=None)
            raise
        with _lock:
            _phase.update(since=time.monotonic(), pid=int(answer[1]) if len(answer) > 1 else None)


def stop():
    """ComfyUI 프로세스(포트 {PORT}에서 듣는 프로세스와 start.ps1 실행기)를 종료한다."""
    with _action:
        main, launcher = (str(path).replace("'", "''") for path in (ROOT/'app'/'main.py', ROOT/'start.ps1'))
        with _lock:
            _phase.update(name='stopping', since=time.monotonic(), error='')
        _powershell(
            f"$port = {PORT}; $ids = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | "
            "Select-Object -ExpandProperty OwningProcess); "
            f"$ids += @(Get-CimInstance Win32_Process | Where-Object {{ $_.ProcessId -ne $PID -and $_.CommandLine -and "
            f"($_.CommandLine -like '*{main}*' -or $_.CommandLine -like '*{launcher}*') }} | "
            "Select-Object -ExpandProperty ProcessId); "
            "$ids | Where-Object { $_ -and $_ -ne $PID } | Sort-Object -Unique | "
            "ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }")
        with _lock:
            _phase.update(since=time.monotonic())   # 종료 확인 시간(30초)은 실제 종료 명령 뒤부터 센다
        _cache.update(at=0.0)


def upload(path):
    """참고 이미지를 ComfyUI input 폴더로 올리고 이름을 돌려준다."""
    path = Path(path)
    data, boundary = path.read_bytes(), uuid.uuid4().hex
    # 같은 그림은 같은 이름으로 덮어써 ComfyUI input 폴더에 사본이 쌓이지 않게 한다.
    name = f'suno-ref-{hashlib.sha256(data).hexdigest()[:16]}{path.suffix.lower() or ".png"}'
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\n'
            f'Content-Type: application/octet-stream\r\n\r\n').encode()+data + \
           f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n--{boundary}--\r\n'.encode()
    result = _request('/upload/image', body=body, content_type=f'multipart/form-data; boundary={boundary}', timeout=60)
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
        raise ComfyError(f'Qwen Image 2.1 모델 파일이 없습니다: {ROOT/"models"} (워크플로: {WORKFLOW.name})')
    client = uuid.uuid4().hex
    try:
        name = upload(reference) if reference else None
        people = [upload(path) for path in characters]
        queued = _request('/prompt', {'prompt': qwen_workflow(prompt, width, height, seed, negative, name, edit=edit,
                                                              characters=people),
                                      'client_id': client}, timeout=30)
    except urllib.error.HTTPError as error:
        raise ComfyError('ComfyUI가 작업을 거부했습니다: '+error.read().decode(errors='replace')[:400])
    prompt_id = queued['prompt_id']
    end = time.monotonic()+timeout
    while time.monotonic() < end:
        if cancel is not None and cancel.is_set():
            try:
                _request('/interrupt', {}, timeout=5)
            finally:
                raise media.Cancelled()
        history = _request(f'/history/{prompt_id}', timeout=10).get(prompt_id)
        if history:
            status = history.get('status', {})
            if status.get('status_str') == 'error':
                messages = [m for m in status.get('messages', []) if m[0] == 'execution_error']
                detail = messages[0][1].get('exception_message', '') if messages else ''
                raise ComfyError('이미지 생성 실패: '+detail[:400])
            for output in history.get('outputs', {}).values():
                for image in output.get('images', []):
                    query = urllib.parse.urlencode({k: image.get(k, '') for k in ('filename', 'subfolder', 'type')})
                    return _request('/view?'+query, timeout=60)
            if status.get('completed'):
                raise ComfyError('ComfyUI가 이미지를 돌려주지 않았습니다.')
        time.sleep(1)
    raise ComfyError('이미지 생성 시간이 너무 오래 걸립니다.')


def free():
    """모델을 내려 GPU·RAM을 비운다(실패해도 무시)."""
    LOADED['model'] = None
    try:
        _request('/free', {'unload_models': True, 'free_memory': True}, timeout=10)
    except (urllib.error.URLError, OSError, ValueError):
        pass


def run_graph(graph, cancel=None, timeout=3600, label='영상 생성'):
    """API 그래프를 보내고 끝날 때까지 기다린 뒤, 결과 mp4(type=output)의 로컬 경로를 돌려준다.
    LoadVideo 노드도 입력 영상(type=input)을 outputs에 넣으므로 그것은 결과로 보지 않는다."""
    try:
        queued = _request('/prompt', {'prompt': graph, 'client_id': uuid.uuid4().hex}, timeout=30)
    except urllib.error.HTTPError as error:
        raise ComfyError('ComfyUI가 작업을 거부했습니다: '+error.read().decode(errors='replace')[:400])
    prompt_id = queued['prompt_id']
    end = time.monotonic()+timeout
    while time.monotonic() < end:
        if cancel is not None and cancel.is_set():
            try:
                _request('/interrupt', {}, timeout=5)
            finally:
                raise media.Cancelled()
        history = _request(f'/history/{prompt_id}', timeout=10).get(prompt_id)
        if history:
            status = history.get('status', {})
            if status.get('status_str') == 'error':
                messages = [m for m in status.get('messages', []) if m[0] == 'execution_error']
                detail = messages[0][1].get('exception_message', '') if messages else ''
                raise ComfyError(f'{label} 실패: '+detail[:400])
            for output in history.get('outputs', {}).values():
                for item in output.get('images', [])+output.get('videos', [])+output.get('gifs', []):
                    if str(item.get('filename', '')).endswith('.mp4') and item.get('type', 'output') == 'output':
                        return ROOT/'output'/item.get('subfolder', '')/item['filename']
            if status.get('completed'):
                raise ComfyError(f'ComfyUI가 {label} 결과 영상을 돌려주지 않았습니다.')
        time.sleep(2)
    raise ComfyError(f'{label} 시간이 너무 오래 걸립니다.')


def put_input(path, name):
    """ComfyUI input 폴더(최상위)에 파일을 복사하고 이름을 돌려준다. 같은 PC에서 돈다."""
    import shutil
    target = ROOT/'input'/name
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, target)
    return name

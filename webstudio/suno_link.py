"""Suno 링크로 음원 등록하기.

- 곡 정보·WAV 다운로드·남은 다운로드 가능 횟수·크레딧은 이 PC의 Claude CLI(claude -p)가 프로젝트에 연결된
  Suno 공식 MCP(suno)를 불러 가져온다. 서버가 Suno 계정 권한을 따로 보관하지 않는다.
- 용어: 곡 생성에 쓰는 것은 '크레딧', 다운로드에 쓰는 것은 '다운로드 가능 횟수'(Suno의 download credits)로 부른다.
- WAV 다운로드가 다운로드 가능 횟수를 1회 써야 하면(requires_credit) 화면에서 사용자가 승인한 뒤에만
  confirm=true로 다시 부른다. 서버는 앞선 시도에서 횟수가 필요하다고 나온 곡만 confirm을 받는다.
- 오래 걸리는 일(10~60초)이라 작업 번호를 돌려주고 화면이 1초마다 상태를 묻는다.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
from typing import Literal
from pydantic import BaseModel, Field

from . import store

router = APIRouter()
ROOT = Path(__file__).resolve().parents[1]          # suno MCP가 연결된 프로젝트 폴더(Claude CLI 작업 폴더)
MODEL = 'claude-haiku-5-5'
UUID = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', re.I)
SUNO_HOSTS = ('suno.com', 'suno.ai')
MAX_WAV = 512*1024*1024
TOOLS = {'retrieve': 'mcp__suno__audio-retrieve', 'download': 'mcp__suno__audio-download',
         'usage': 'mcp__suno__account-usage', 'align': 'mcp__suno__audio-lyrics-alignment'}
REASONS = {
    'quota_exhausted': '다운로드 가능 횟수가 남아 있지 않습니다.',
    'insufficient_credits': '다운로드 가능 횟수가 남아 있지 않습니다.',
    'daily_limit_exceeded': '오늘 받을 수 있는 다운로드 횟수를 넘었습니다. 내일 다시 시도해 주세요.',
    'rate_limited': 'Suno가 잠시 요청을 막았습니다. 1분쯤 뒤에 다시 시도해 주세요.',
    'no_permission': '이 곡을 받을 권한이 없습니다. 내 Suno 계정의 곡인지 확인해 주세요.',
    'plan_required': '지금 Suno 요금제로는 이 형식을 받을 수 없습니다.',
    'invalid_asset': 'Suno에서 이 곡을 찾지 못했습니다. 링크를 확인해 주세요.',
    'format_unsupported': '이 곡은 WAV로 받을 수 없습니다.',
}

TASKS: dict[str, dict] = {}
CLIPS: dict[str, dict] = {}            # 곡 정보(가져오기에서 다시 쓴다)
NEEDS_CREDIT: set[str] = set()         # 다운로드 가능 횟수를 써야 한다고 나온 곡(이 곡만 confirm=true 허용)
LOCK = threading.Lock()
BUSY = threading.Lock()                # Claude CLI는 한 번에 하나만


# ---------- 링크 ----------

def _suno_host(url):
    host = (urlsplit(url).hostname or '').lower()
    return any(host == h or host.endswith('.'+h) for h in SUNO_HOSTS)


class _Stop(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None                    # 따라가지 않고 Location만 읽는다


def _open(url, timeout=15):
    opener = urllib.request.build_opener(_Stop)
    request = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (StudioLinkCheck)'})
    try:
        return opener.open(request, timeout=timeout)
    except urllib.error.HTTPError as error:   # 3xx도 여기로 온다
        return error


def clip_id(link):
    """suno.com/song/<id>, 공유 짧은 링크(suno.com/s/…), 곡 ID 자체를 받는다."""
    text = (link or '').strip()
    if UUID.fullmatch(text):
        return text.lower()
    if not re.match(r'^https?://', text):
        text = 'https://'+text
    if not _suno_host(text):
        raise ValueError('suno.com 곡 링크를 넣어 주세요.')
    found = UUID.search(urlsplit(text).path)
    if found:
        return found.group(0).lower()
    url = text
    for _ in range(5):                 # 짧은 링크: suno.com 안에서만 따라간다
        response = _open(url)
        location = response.headers.get('Location')
        if location:
            url = urllib.parse.urljoin(url, location)
            if not _suno_host(url):
                break
            found = UUID.search(urlsplit(url).path)
            if found:
                return found.group(0).lower()
            continue
        body = response.read(300_000).decode('utf-8', errors='replace')
        found = re.search(r'/song/('+UUID.pattern+')', body)
        if found:
            return found.group(1).lower()
        break
    raise ValueError('링크에서 Suno 곡을 찾지 못했습니다. 곡 페이지의 주소(suno.com/song/…)를 넣어 주세요.')


# ---------- Claude CLI + Suno MCP ----------

def run_tools(instruction, tools, timeout=240):
    """Claude CLI가 Suno MCP 도구를 부르게 하고, 도구 결과를 그대로 모은다: [(이름, 입력, 결과, 오류여부)]."""
    from .ai_image import claude_bin, run_cli
    binary = claude_bin()
    if not binary:
        raise ValueError('Claude CLI(claude)를 찾을 수 없습니다. 이 PC에 Claude Code가 설치되어 있어야 합니다.')
    command = [binary, '-p', '--model', MODEL, '--output-format', 'stream-json', '--verbose',
               '--allowedTools', ','.join(tools)]
    env = dict(os.environ, MAX_MCP_OUTPUT_TOKENS='120000')   # 긴 곡의 가사 정렬(단어별 시간)이 잘리지 않게
    with BUSY:
        out = run_cli(command, instruction, ROOT, timeout=timeout, name='Claude CLI', env=env)
    return parse_stream(out)


def parse_stream(out):
    uses, results = {}, []
    for line in out.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get('type') not in ('assistant', 'user'):
            continue
        for part in event.get('message', {}).get('content', []) or []:
            if part.get('type') == 'tool_use':
                uses[part['id']] = (part.get('name', ''), part.get('input') or {})
            elif part.get('type') == 'tool_result' and part.get('tool_use_id') in uses:
                name, args = uses[part['tool_use_id']]
                if not name.startswith('mcp__suno__'):
                    continue
                content = part.get('content')
                text = ''.join(c.get('text', '') for c in content if isinstance(c, dict)) if isinstance(content, list) else str(content or '')
                value = _json(_persisted(text))
                results.append((name, args, value, bool(part.get('is_error'))))
    return results


def _json(text):
    try:
        value = json.loads(text)
    except ValueError:
        return text
    if isinstance(value, list) and value and all(isinstance(v, dict) and 'text' in v for v in value):
        return _json(''.join(v['text'] for v in value))      # 내용 블록 목록으로 저장된 경우
    return value


SAVED = re.compile(r'Full output saved to:\s*(\S[^\r\n]*?)\s*(?:\r?\n|$)')


def _persisted(text):
    """결과가 길면(5만 자 넘음) Claude CLI가 파일로 저장하고 경로만 준다. 그 파일이 Claude 프로젝트의 tool-results 안에 있을 때만 읽는다."""
    found = SAVED.search(text or '') if isinstance(text, str) and '<persisted-output>' in text else None
    if not found:
        return text
    path = Path(found.group(1).strip())
    base = (Path.home()/'.claude'/'projects').resolve()
    try:
        path = path.resolve()
        if path.is_relative_to(base) and 'tool-results' in path.parts and path.is_file():
            return path.read_text(encoding='utf-8', errors='replace')
    except OSError:
        pass
    return text


def _pick(results, tool):
    found = [r for r in results if r[0] == tool]
    return found[-1] if found else None


def _reason(value):
    text = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
    for key, message in REASONS.items():
        if key in text:
            return message
    return None


def _failure(value, fallback):
    return _reason(value) or (fallback+(f' ({str(value)[:200]})' if value else ''))


def credits(results):
    hit = _pick(results, TOOLS['usage'])
    account = (hit[2] or {}).get('suno_account', {}) if hit and isinstance(hit[2], dict) else {}
    if not account:
        return None
    return {'download': account.get('download_credits_remaining'), 'credits': account.get('credits_remaining'), 'plan': (account.get('plan') or {}).get('name'),
            'renews_on': account.get('renews_on')}


def clip_info(value):
    meta = value.get('metadata') or {}
    return {'id': value.get('id'), 'title': value.get('title') or '', 'lyrics': meta.get('lyrics') or '',
            'style': meta.get('style') or '', 'negative_style': meta.get('negative_style') or '',
            'model': meta.get('model') or '', 'controls': meta.get('controls') or {}, 'type': meta.get('type') or '',
            'duration': meta.get('duration'), 'cover': value.get('cover_image_large_url') or value.get('cover_image_url') or '',
            'song_url': value.get('song_url') or f"https://suno.com/song/{value.get('id')}",
            'created_at': value.get('created_at') or '', 'visibility': value.get('visibility') or '',
            'status': value.get('status') or ''}


def lookup(clip):
    results = run_tools(
        f"Call the tool {TOOLS['retrieve']} with id \"{clip}\". Then call {TOOLS['align']} with id \"{clip}\". "
        f"Then call {TOOLS['usage']} with no arguments. "
        "Do not call any other tool. Reply only 'done'.", [TOOLS['retrieve'], TOOLS['align'], TOOLS['usage']])
    hit = _pick(results, TOOLS['retrieve'])
    if not hit or hit[3] or not isinstance(hit[2], dict) or not hit[2].get('id'):
        raise ValueError(_failure(hit[2] if hit else None, 'Suno에서 곡 정보를 읽지 못했습니다.'))
    info = clip_info(hit[2])
    info.update(timing_info(results))
    if info['status'] and info['status'] != 'complete':
        raise ValueError('Suno에서 아직 만들어지는 중인 곡입니다. 완성된 뒤에 다시 시도해 주세요.')
    with LOCK:
        CLIPS[clip] = info
    existing = next((t for t in store.STATE['tracks'].values()
                     if (t.get('suno') or {}).get('id') == clip and not t.get('archived')), None)
    return {'clip': info, 'credits': credits(results),
            'existing': {'id': existing['id'], 'name': existing['name']} if existing else None}


def request_wav(clip, confirm):
    flag = 'with confirm set to true' if confirm else 'WITHOUT the confirm argument (never send confirm)'
    results = run_tools(
        f"Call the tool {TOOLS['download']} with id \"{clip}\" and format \"wav\", {flag}. "
        f"If it answers processing, call it again the same way (at most 3 times in total). Then call {TOOLS['usage']}. "
        "Do not call any other tool. Reply only 'done'.", [TOOLS['download'], TOOLS['usage']], timeout=420)
    calls = [r for r in results if r[0] == TOOLS['download']]
    if not confirm and any(r[1].get('confirm') for r in calls):
        raise ValueError('승인 없이 다운로드 가능 횟수를 쓰려 해서 멈췄습니다. 다시 시도해 주세요.')
    return (calls[-1] if calls else None), credits(results)


# Suno는 WAV를 자기 S3 버킷(suno-data-uploads.s3.amazonaws.com 등)의 서명된 주소로 준다.
S3_HOST = re.compile(r'^suno[a-z0-9-]*\.s3(?:[.-][a-z0-9-]+)*\.amazonaws\.com$')


def _download_host(url):
    host = (urlsplit(url).hostname or '').lower()
    return _suno_host(url) or bool(S3_HOST.fullmatch(host))


def download(url, dest):
    if urlsplit(url).scheme != 'https' or not _download_host(url):
        raise ValueError('Suno가 아닌 주소에서 받으려 해서 멈췄습니다: '+(urlsplit(url).hostname or ''))
    count = 0
    request = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (StudioImport)'})
    with urllib.request.urlopen(request, timeout=60) as response, dest.open('wb') as output:
        while data := response.read(1024*1024):
            count += len(data)
            if count > MAX_WAV:
                raise ValueError('파일이 너무 큽니다(최대 512 MB).')
            output.write(data)
    if not count:
        raise ValueError('빈 파일을 받았습니다.')


def import_clip(clip, confirm, name=None):
    info = CLIPS.get(clip) or lookup(clip)['clip']
    hit, left = request_wav(clip, confirm)
    if not hit:
        raise ValueError('Suno에서 다운로드 응답을 받지 못했습니다.')
    value = hit[2] if isinstance(hit[2], dict) else {}
    status = value.get('status') or ''
    if 'requires_credit' in json.dumps(value) and not confirm:
        with LOCK:
            NEEDS_CREDIT.add(clip)
        return {'need_confirm': True, 'credits': left, 'clip': info}
    if status == 'processing':
        return {'processing': True, 'credits': left, 'clip': info}
    if hit[3] or not value.get('url'):
        raise ValueError(_failure(hit[2], 'Suno에서 WAV를 받지 못했습니다.'))
    from .server import register
    from studio.project import safe_name
    track_id = store.uid()
    folder = store.DATA/'tracks'/track_id
    folder.mkdir(parents=True)
    source = folder/'original.wav'
    try:
        download(value['url'], source)
        record = register(source, safe_name((name or info['title'] or 'Suno 곡').strip())[:150], track_id)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    record = attach(track_id, info) or record
    with LOCK:
        NEEDS_CREDIT.discard(clip)
    return {'track': record, 'credits': left}


SAME_LENGTH = .05      # 이 안이면 Suno 원곡과 같은 음원으로 본다(같은 곡의 다른 테이크도 0.2초쯤만 다를 수 있다)


def clean_cues(cues, duration):
    """저장 전 정리: 겹침·음원 길이 초과를 다듬고, 가사 편집기 저장과 같은 검사(validate)를 통과시킨다."""
    from studio.subtitles import clamp_ends, validate
    cues = [c for c in cues if c.text.strip() and (not duration or c.start < duration-.05)]
    for a, b in zip(cues, cues[1:]):
        if a.end > b.start:
            a.end = b.start
    cues = [c for c in cues if c.end > c.start]
    for c in cues:
        c.start = max(0., c.start)
    if duration:
        clamp_ends(cues, duration)
    issues = validate(cues, duration)
    if issues:
        raise ValueError('가사 타이밍을 만들지 못했습니다: '+issues[0])
    return cues


def _scenes(track):
    """씬 구성(i2mv)이 자막 줄에 묶여 있는 곡: 타이밍을 덮으면 컷이 어긋나므로 바꾸지 않는다."""
    return bool(track.get('i2mv') or track.get('i2mv_plan'))


def _may_write(track, overwrite):
    """지금 이 곡의 가사 타이밍을 써도 되는지: 'ok', 'kept'(이미 있음), 'kept_scenes'(씬 구성 있음)."""
    if not (track.get('srt') or '').strip():
        return 'ok'
    if not overwrite:
        return 'kept'
    return 'kept_scenes' if _scenes(track) else 'ok'


def attach(track_id, info, source='suno_wav', overwrite=False):
    """곡에 Suno 정보(가사·스타일·제외 스타일·모델·가사 타이밍)를 붙인다. overwrite가 아니면 이미 쓴 것은 덮지 않는다.
    가사 타이밍은 Suno 정렬 결과를 그대로 쓴다(음성인식 없음). 올린 음원 길이가 원곡과 다르면 timing='suno_diff'로 표시해
    가사 단계에서 확인하게 한다."""
    from studio.subtitles import parse
    track = store.STATE['tracks'].get(track_id)
    if track is None:
        return None
    srt = info.get('srt') or ''
    duration, same = 0., True
    if srt:
        try:
            duration = _duration(track)
        except Exception:
            duration = 0.
        if source != 'suno_wav':
            same = bool(duration) and abs(duration-float(info.get('duration') or 0)) <= SAME_LENGTH
    ready = srt_text(clean_cues(parse(srt), duration)) if srt else ''
    suno = {k: info.get(k) for k in ('id', 'title', 'song_url', 'style', 'negative_style', 'model', 'controls',
                                     'type', 'duration', 'cover', 'created_at', 'visibility')}
    suno.update(imported=store.now(), audio=source, srt=srt, timing=info.get('timing') or 'none',
                track_duration=round(duration, 3) if duration else None)
    with store.LOCK:
        track = store.STATE['tracks'].get(track_id)
        if track is None:
            return None
        if info.get('lyrics') and (overwrite or not track.get('lyrics')):
            track['lyrics'] = info['lyrics']
        if info.get('style') and (overwrite or not track.get('style_prompt')):
            track['style_prompt'] = info['style']
        if ready:
            verdict = _may_write(track, overwrite)
            if verdict != 'ok':
                suno['timing'] = verdict
            else:
                if track.get('srt') != ready:
                    track['video'] = None
                    if (track.get('srt') or '').strip():   # 잘못된 링크였으면 '이전 자막으로' 되돌릴 수 있게
                        track['srt_previous'] = track['srt']
                track['srt'] = ready
                suno['timing'] = 'suno' if same else 'suno_diff'
        track['suno'] = suno
        store.save()
        return dict(track)


# ---------- 작업(화면이 1초마다 묻는다) ----------

def _start(kind, work):
    task_id = store.uid()
    with LOCK:
        for old in sorted(TASKS, key=lambda k: TASKS[k]['created'])[:-30]:
            TASKS.pop(old, None)
        TASKS[task_id] = {'id': task_id, 'kind': kind, 'status': 'running', 'created': time.time()}

    def run():
        try:
            result = work()
            update = {'status': 'done', 'result': result}
        except Exception as error:     # 화면에 그대로 보여 줄 한국어 문장
            update = {'status': 'failed', 'error': str(error) or type(error).__name__}
        with LOCK:
            TASKS[task_id].update(update)
    threading.Thread(target=run, daemon=True).start()
    return {'task': task_id}


class LinkRequest(BaseModel):
    link: str = Field(..., min_length=3, max_length=500)


class ImportRequest(BaseModel):
    id: str = Field(..., min_length=36, max_length=36)
    confirm: bool = False
    name: str | None = Field(None, max_length=150)


@router.post('/api/suno/lookup')
def start_lookup(request: LinkRequest):
    clip = clip_id(request.link)
    return _start('lookup', lambda: lookup(clip))


@router.post('/api/suno/import')
def start_import(request: ImportRequest):
    clip = request.id.lower()
    if not UUID.fullmatch(clip):
        raise ValueError('곡 ID가 올바르지 않습니다.')
    if request.confirm and clip not in NEEDS_CREDIT:
        raise ValueError('먼저 WAV 가져오기를 눌러 다운로드 가능 횟수가 필요한지 확인해 주세요.')
    return _start('import', lambda: import_clip(clip, request.confirm, request.name))


class AttachRequest(BaseModel):
    id: str = Field(..., min_length=36, max_length=36)
    track: str = Field(..., min_length=1, max_length=64)
    source: Literal['upload', 'linked'] = 'upload'     # 새로 올린 파일 / 이미 등록한 곡
    overwrite: bool = False                            # 이미 있는 가사·스타일도 Suno 것으로 바꾼다


@router.post('/api/suno/attach')
def attach_info(request: AttachRequest):
    """WAV는 직접 올리고, 가져온 Suno 정보만 그 곡에 붙인다(다운로드 가능 횟수를 쓰지 않는다)."""
    clip = request.id.lower()
    info = CLIPS.get(clip)
    if not info:
        raise ValueError('먼저 Suno에서 곡 정보를 가져와 주세요.')
    if request.track not in store.STATE['tracks']:
        raise HTTPException(404, '곡을 찾을 수 없습니다.')
    return {'track': attach(request.track, info, request.source, request.overwrite)}


@router.get('/api/suno/tasks/{task_id}')
def task(task_id: str):
    with LOCK:
        found = TASKS.get(task_id)
        if not found:
            raise HTTPException(404, '작업을 찾을 수 없습니다.')
        return dict(found)


# ---------- 가사 타이밍(Suno 가사 정렬 → 줄 단위 SRT) ----------

def words_to_cues(words):
    """Suno 단어 정렬(단어 글자에 줄바꿈이 들어 있다) → 줄 단위 Cue. '!\nSpot'처럼 줄바꿈 앞 글자는 앞 줄 끝에 붙인다."""
    from studio.project import Cue
    from studio.subtitles import fill_short_gaps
    lines, cur = [], None

    def flush():
        if cur and cur['text'].strip():
            lines.append(Cue(round(cur['start'], 3), round(max(cur['end'], cur['start']+.12), 3),
                             re.sub(r'\s+', ' ', cur['text']).strip()))
    for word in words or []:
        text = str(word.get('word') or '')
        start = float(word.get('start_s') or 0)
        end = float(word.get('end_s') or start)
        parts = text.split('\n')
        if cur is None:
            cur = {'text': '', 'start': start, 'end': end}
        if not cur['text'].strip():
            cur['start'] = start
        cur['text'] += parts[0]
        if len(parts) == 1:
            cur['end'] = end
            continue
        flush()
        for middle in parts[1:-1]:            # 한 단어 안에서 끝난 줄(예: 마지막 단어 '!', 'Spotlight!', '')
            cur = {'text': middle, 'start': start, 'end': end}
            flush()
        cur = {'text': parts[-1], 'start': start, 'end': end}
    flush()
    for previous, following in zip(lines, lines[1:]):
        previous.end = min(previous.end, following.start) if following.start > previous.start else previous.end
    fill_short_gaps(lines, 1.0)              # 줄 사이 1초 미만 빈틈은 앞 줄을 늘려 깜빡임을 없앤다
    return lines


def srt_text(cues):
    from studio.subtitles import timestamp
    return '\n\n'.join(f'{i+1}\n{timestamp(c.start)} --> {timestamp(c.end)}\n{c.text}' for i, c in enumerate(cues))


def timing_info(results):
    """도구 결과에서 정렬을 읽어 {'timing': 상태, 'srt': 문자열, 'timing_lines': 줄 수}."""
    hit = _pick(results, TOOLS['align'])
    value = hit[2] if hit and isinstance(hit[2], dict) else {}
    status = value.get('status') or ('error' if hit else 'none')
    cues = words_to_cues(value.get('words')) if status == 'complete' else []
    return {'timing': status, 'srt': srt_text(cues) if cues else '', 'timing_lines': len(cues)}


def _duration(track):
    value = (track.get('analysis') or {}).get('duration')
    if value:
        return float(value)
    from studio.media import probe
    return float(probe(store.path(track['source']))['format'].get('duration') or 0)

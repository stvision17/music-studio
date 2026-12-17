from __future__ import annotations

import copy
import json
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get('SUNO_DATA_DIR', str(ROOT / 'web-data'))).resolve()
LEGACY = Path(os.environ.get('SUNO_LEGACY_LIBRARY', r'E:\codex\Suno\Library')).resolve()
LOCK = threading.RLock()
DATA.mkdir(parents=True, exist_ok=True)
DB = DATA / 'workspace.json'
STATE = json.loads(DB.read_text(encoding='utf-8')) if DB.exists() else {'tracks': {}, 'jobs': {}}


def now():
    return datetime.now(timezone.utc).isoformat()


def uid():
    return uuid.uuid4().hex


def save():
    with LOCK:
        temp = DB.with_suffix('.next')
        temp.write_text(json.dumps(STATE, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
        os.replace(temp, DB)


def snapshot():
    with LOCK:
        return copy.deepcopy(STATE)


def track(track_id):
    with LOCK:
        if track_id not in STATE['tracks']:
            raise ValueError('음원을 찾을 수 없습니다.')
        return copy.deepcopy(STATE['tracks'][track_id])


def update(track_id, **values):
    with LOCK:
        STATE['tracks'][track_id].update(values, updated=now())
        save()


def path(relative):
    result = (DATA / relative).resolve()
    if not result.is_relative_to(DATA):
        raise ValueError('허용되지 않은 파일 위치입니다.')
    return result


def relative(file):
    return str(Path(file).resolve().relative_to(DATA)).replace('\\', '/')


def folder(track_id):
    track(track_id)
    result = DATA / 'tracks' / track_id
    result.mkdir(parents=True, exist_ok=True)
    return result


def recover():
    """서버가 재시작되면 끝나지 못한 작업을 '중단됨'으로 바꾸고, 그리던 i2MV 컷도 다시 그릴 수 있게 되돌린다."""
    for job in STATE['jobs'].values():
        if job['status'] in ('queued', 'running'):
            job.update(status='interrupted', message='서버가 재시작되었습니다. 다시 실행해 주세요.', finished=now())
            if job['kind'] == 'analyze' and job['track_id'] in STATE['tracks']:
                STATE['tracks'][job['track_id']]['status'] = 'error'
    for item in STATE['tracks'].values():
        # 가로·세로가 한 칸이던 시절의 가로 리릭은 가로형 칸으로 옮긴다(영상·지문 포함, 한 번만)
        profiles=item.get('video_profiles') or {}
        if (profiles.get('lyric') or {}).get('aspect')=='16:9' and 'lyric_wide' not in profiles:
            profiles['lyric_wide']=profiles.pop('lyric')
            for key in ('video_', 'video_signature_', 'video_preview_', 'video_preview_signature_'):
                if key+'lyric' in item:
                    item[key+'lyric_wide']=item.pop(key+'lyric')
        for cut in (item.get('i2mv_plan') or {}).get('cuts', []):
            if cut.get('status') == 'generating':
                cut.update(status='review' if cut.get('current') else 'planned',
                           error='' if cut.get('current') else '서버가 재시작되어 그리기가 중단되었습니다. 다시 그려 주세요.')


recover()
save()

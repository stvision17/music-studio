"""곡 보관 · 복원 · 영구 삭제와 작업 폴더 · 이전 결과물 정리.

완성 파일(WAV/MP3/MP4)은 각 작업 폴더 tracks/<id>/renders/<job_id>/ 안에 있으므로,
작업 폴더는 곡 기록 어디에서도 참조하지 않을 때만 지운다.
"""
from __future__ import annotations

import re
import shutil
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import store, streams

router = APIRouter()
ACTIVE = ('queued', 'running')
RECENT_SECONDS = 120  # 방금 끝난 작업 폴더는 건드리지 않는다.
JOB_ID = re.compile(r'[0-9a-f]{32}')  # store.uid() 모양. 다른 이름의 폴더(손으로 만든 작업 등)는 작업 폴더가 아니다.


def is_job_folder(path: Path):
    return path.is_dir() and JOB_ID.fullmatch(path.name) is not None


def _collect(value, found):
    if isinstance(value, dict):
        for item in value.values():
            _collect(item, found)
    elif isinstance(value, list):
        for item in value:
            _collect(item, found)
    elif isinstance(value, str) and value.startswith('tracks/'):
        found.add(value)


def references(track, include_outputs=True):
    """곡 기록이 가리키는 파일 경로(DATA 기준 상대 경로)."""
    found = set()
    for key, value in track.items():
        if key == 'outputs' and not include_outputs:
            continue
        _collect(value, found)
    return found


def busy(track_id):
    """이 곡의 작업, 또는 여러 곡을 함께 읽는 플레이리스트 제작이 진행 중인지."""
    return any(j['status'] in ACTIVE and (j['track_id'] == track_id or j['kind'] == 'playlist_video')
               for j in store.STATE['jobs'].values())


def size(path: Path):
    if path.is_file():
        return path.stat().st_size
    return sum(f.stat().st_size for f in path.rglob('*') if f.is_file()) if path.is_dir() else 0


def track_folder(track_id):
    folder = (store.DATA / 'tracks' / track_id).resolve()
    if not folder.is_relative_to((store.DATA / 'tracks').resolve()) or folder.name != track_id:
        raise ValueError('허용되지 않은 위치입니다.')
    return folder


relative = store.relative


def unused_renders(track_id, track, active=None):
    """참조되지 않고, 진행 중이 아니며, 최근에 바뀌지 않은 작업 폴더."""
    renders = track_folder(track_id) / 'renders'
    if not renders.is_dir():
        return []
    refs = references(track)
    if active is None:
        with store.LOCK:
            active = {j['id'] for j in store.STATE['jobs'].values() if j['status'] in ACTIVE}
    now = time.time()
    result = []
    for folder in renders.iterdir():
        if not is_job_folder(folder) or folder.name in active:
            continue
        files = [f for f in folder.rglob('*') if f.is_file()]
        if any(relative(f) in refs for f in files):
            continue
        if any(now - f.stat().st_mtime < RECENT_SECONDS for f in files):
            continue
        result.append(folder)
    return result


def remove_tree(path: Path):
    try:
        shutil.rmtree(path)
        return True
    except OSError:
        return False


def _plans():
    """곡마다 단계별 정리 계획(storage_rules.public 모양)과 단계별 합계. 아무것도 지우지 않는다."""
    from . import storage_rules
    with store.LOCK:
        tracks = store.snapshot()['tracks']
        active = {j['id'] for j in store.STATE['jobs'].values() if j['status'] in ACTIVE}
    # 폴더 크기 계산은 오래 걸리므로 잠금 밖에서 한다(그동안 화면 갱신·작업이 멈추지 않게).
    plans = {track_id: storage_rules.public(storage_rules.plan(track_id, track, active))
             for track_id, track in tracks.items()}
    totals = {phase: sum(p[phase]['bytes'] for p in plans.values()) for phase in storage_rules.PHASES}
    return plans, totals


@router.get('/api/storage')
def storage():
    plans, totals = _plans()
    summary = {track_id: {'bytes': size(track_folder(track_id)),
                          'reclaimable_bytes': sum(p['bytes'] for p in phases.values()),
                          'phases': {phase: p['bytes'] for phase, p in phases.items()}}
               for track_id, phases in plans.items()}
    return {'tracks': summary, 'reclaimable_bytes': sum(totals.values()), 'phases': totals,
            'total_bytes': sum(t['bytes'] for t in summary.values())}


@router.get('/api/storage/plan')
def storage_plan():
    plans, totals = _plans()
    return {'tracks': plans, 'totals': totals}


class ApplyRequest(BaseModel):
    phases: list[int]
    track_ids: list[str] | None = None


@router.post('/api/storage/apply')
def storage_apply(request: ApplyRequest):
    from . import storage_rules
    return storage_rules.apply(request.phases, request.track_ids)


class ArchiveRequest(BaseModel):
    archived: bool


@router.post('/api/tracks/{track_id}/archive')
def archive(track_id: str, request: ArchiveRequest):
    with store.LOCK:
        store.track(track_id)
        if request.archived and busy(track_id):
            raise ValueError('이 음원의 작업이 진행 중입니다. 끝난 뒤 보관해 주세요.')
        store.update(track_id, archived=store.now() if request.archived else None)
        streams.refresh()   # 보관하면 홈페이지용 사본을 지우고, 복원하면 다시 만든다
        return store.track(track_id)


@router.delete('/api/tracks/{track_id}')
def purge(track_id: str):
    with store.LOCK:
        track = store.track(track_id)
        if not track.get('archived'):
            raise ValueError('먼저 보관한 곡만 영구 삭제할 수 있습니다.')
        if busy(track_id):
            raise ValueError('이 음원의 작업이 진행 중입니다.')
        folder = track_folder(track_id)
        freed = size(folder)
        doomed = folder.with_name(track_id + '.deleting')
        if folder.exists():
            try:
                folder.rename(doomed)  # 파일이 사용 중이면 여기서 멈추고 기록은 그대로 둔다.
            except OSError:
                raise HTTPException(409, '파일이 사용 중입니다. 재생을 멈추고 다시 시도해 주세요.')
        del store.STATE['tracks'][track_id]
        for job_id in [k for k, j in store.STATE['jobs'].items() if j['track_id'] == track_id]:
            del store.STATE['jobs'][job_id]
        store.save()
    complete = remove_tree(doomed) if doomed.exists() else True
    streams.refresh()   # 홈페이지용 사본도 지운다
    return {'ok': True, 'freed_bytes': freed, 'complete': complete}


@router.delete('/api/tracks/{track_id}/outputs/{output_id}')
def delete_output(track_id: str, output_id: str):
    with store.LOCK:
        track = store.track(track_id)
        item = next((o for o in track.get('outputs', []) if o['id'] == output_id), None)
        if not item:
            raise HTTPException(404, '파일을 찾을 수 없습니다.')
        if busy(track_id):
            raise ValueError('이 음원의 작업이 진행 중입니다.')
        if item['file'] in references(track, include_outputs=False):
            raise ValueError('현재 사용 중인 완성본은 지울 수 없습니다. 새 결과를 만든 뒤 이전 것을 지워 주세요.')
        live = store.STATE['tracks'][track_id]
        live['outputs'] = [o for o in live['outputs'] if o['id'] != output_id]
        store.save()
        remaining = references(live)
        target = store.path(item['file'])
        freed = 0
        if item['file'] not in remaining and target.is_file():
            freed = target.stat().st_size
            try:
                target.unlink()
            except OSError:
                freed = 0
        job_dir = target.parent
        if job_dir.parent.name == 'renders' and job_dir.is_dir() and job_dir in unused_renders(track_id, live):
            extra = size(job_dir)
            if remove_tree(job_dir):
                freed += extra
    return {'ok': True, 'freed_bytes': freed}


@router.post('/api/storage/cleanup')
def cleanup():
    freed = removed = failed = 0
    with store.LOCK:
        for track_id, track in store.snapshot()['tracks'].items():
            if busy(track_id):
                continue
            for folder in unused_renders(track_id, track):
                amount = size(folder)
                if remove_tree(folder):
                    freed += amount
                    removed += 1
                else:
                    failed += 1
        # 영구 삭제 중 사용 중이라 남은 폴더도 함께 정리한다.
        for leftover in (store.DATA / 'tracks').glob('*.deleting'):
            amount = size(leftover)
            if remove_tree(leftover):
                freed += amount
                removed += 1
            else:
                failed += 1
    return {'ok': True, 'freed_bytes': freed, 'removed': removed, 'failed': failed}

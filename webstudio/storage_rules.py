"""용량 정리 기준. 곡마다 지울 것을 단계별로 계산(plan)하고, 단계를 골라 실행(apply)한다.

1단계  어디에서도 참조하지 않는 작업 폴더(기존 unused_renders와 같다)
2단계  참조된 작업 폴더 안의 중간 파일(허용 목록만). 곡 기록은 바꾸지 않는다.
3단계  마스터링이 확정된 곡의 튜닝본·제거 성분·예전 완성본 WAV
4단계  확정된 영상 종류의 예전 영상·미리보기·i2MV 돌려보기, 확정된 영상의 이미지 후보

남기는 칸(keep-set)이 가리키는 파일은 어느 단계에서도 지우지 않는다.
실행할 때는 파일을 먼저 지우고, 지운 것만 곡 기록에서 뺀다.
"""
from __future__ import annotations

import shutil
from functools import cache
from pathlib import Path, PurePosixPath

from . import library_ops, store

PHASES = (1, 2, 3, 4)
VIDEO_KINDS = ('shorts', 'playlist', 'lyric', 'lyric_wide', 'lyric_short', 'i2mv')   # 쇼츠·플레이리스트는 예전 파일용
# 단계가 명시적으로 비우는 칸. 이 칸들만 keep-set에서 뺀다(video_preview_*는 접두어로 따로 본다).
CLEARED = ('preview', 'preview_signature', 'preview_metrics', 'residual', 'outputs', 'ai_images',
           'i2mv_draft', 'i2mv_draft_signature', 'i2mv_draft_created')
INTERMEDIATE_DIRS = ('project', 'reference')
INTERMEDIATE_FILES = ('tuned.wav', 'auto.wav', 'vocal.wav')
# 이미지 후보의 target → 확정돼야 하는 영상 종류. 없는 target은 영상이 하나라도 확정되면 정리한다.
IMAGE_TARGETS = {'shorts_image': 'shorts', 'playlist_image': 'playlist', 'lyric_background': 'lyric',
                 'i2mv_scene': 'i2mv'}
REASONS = {1: '쓰지 않는 작업 폴더', 2: '작업 중간 파일', 3: '튜닝본·제거 성분·예전 완성본 WAV',
           4: '예전 영상·미리보기·이미지 후보'}


def keep_set(track):
    """남기는 칸 전부가 가리키는 경로(현재 값만)."""
    found = set()
    for key, value in track.items():
        if key in CLEARED or key.startswith('video_preview_'):
            continue
        library_ops._collect(value, found)
    return found


def master_confirmed(track):
    return bool(track.get('master')) and not (track.get('bitwize_candidate') or {}).get('file')


def confirmed_videos(track):
    return [kind for kind in VIDEO_KINDS if track.get('video_'+kind)]


def _resolve(rel):
    try:
        return store.path(rel)
    except (ValueError, OSError, TypeError):
        return None


def _resolved(paths, resolve):
    return {p for p in map(resolve, paths) if p is not None}


def _edited(track, edits):
    """지운 항목의 기록 변경을 모아 store.update에 넘길 값으로 만든다."""
    values, outputs, images = {}, set(), set()
    for kind, value in edits:
        if kind == 'clear':
            values.update({field: None for field in value})
        elif kind == 'output':
            outputs.add(value)
        elif kind == 'ai_image':
            images.add(value)
    if outputs:
        values['outputs'] = [o for o in track.get('outputs') or [] if o.get('id') not in outputs]
    if images:
        values['ai_images'] = [c for c in track.get('ai_images') or [] if c.get('id') not in images]
    return values


def plan(track_id, track, active, phases=PHASES):
    """{단계: [{'path', 'bytes', 'reason', 'edits'}]}. 아무것도 지우지 않는다.
    active는 진행 중인 작업 id, phases는 함께 실행할 단계(마지막 안전 검사에만 쓴다)."""
    folder = library_ops.track_folder(track_id)
    known = cache(_resolve)   # 경로 풀기는 디스크를 읽어 느리다. 이 계산 안에서만 한 번 푼 값을 다시 쓴다
    resolve = lambda rel: known(rel) if isinstance(rel, str) else None
    keep = _resolved(keep_set(track), resolve)
    refs = _resolved(library_ops.references(track), resolve)
    steps = {phase: [] for phase in PHASES}
    index = {}

    def add(phase, rel, reason, edit=None):
        path = resolve(rel)
        if path is None or path == folder or not path.is_relative_to(folder):
            return
        # 1·2단계는 기록을 바꾸지 않으므로 기록이 가리키는 파일은 모두 지키고, 3·4단계는 keep-set을 지킨다.
        guard = keep if phase in (3, 4) else refs
        if path in guard or (path.is_dir() and any(k.is_relative_to(path) for k in guard)):
            return
        if path in index:            # 같은 파일을 가리키는 항목이 여럿이면 기록 변경만 더한다
            if edit and index[path]['phase'] == phase:
                index[path]['item']['edits'].append(edit)
            return
        item = dict(path=library_ops.relative(path), bytes=library_ops.size(path), reason=reason,
                    edits=[edit] if edit else [])
        index[path] = {'phase': phase, 'item': item}
        steps[phase].append(item)

    # 1단계: 기존 규칙 그대로
    for unused in library_ops.unused_renders(track_id, track, active):
        add(1, library_ops.relative(unused), REASONS[1])

    # 2단계: 참조된 파일이 있는 작업 폴더 바로 아래의 허용 목록만
    renders = folder/'renders'
    master = resolve(track['master']) if track.get('master') else None
    if renders.is_dir():
        for job in sorted(renders.iterdir()):
            if not library_ops.is_job_folder(job) or job.name in active:
                continue
            home = job.resolve()
            if not any(r.is_relative_to(home) for r in refs):
                continue
            for name in INTERMEDIATE_DIRS:
                if (job/name).is_dir():
                    add(2, library_ops.relative(job/name), REASONS[2])
            for name in INTERMEDIATE_FILES:
                if (job/name).is_file():
                    add(2, library_ops.relative(job/name), REASONS[2])
            original = job/'candidate-original.wav'
            if master is not None and master.parent == home and original.is_file():
                add(2, library_ops.relative(original), REASONS[2])   # bitwize 후보가 참조하면 keep-set이 막는다

    # 3단계: 마스터링이 확정된 곡만
    if master_confirmed(track):
        if track.get('preview'):
            add(3, track['preview'], REASONS[3], ('clear', ('preview', 'preview_signature', 'preview_metrics')))
        if track.get('residual'):
            add(3, track['residual'], REASONS[3], ('clear', ('residual',)))
        for item in track.get('outputs') or []:
            if item.get('kind') == 'wav' and item.get('file') and item['file'] != track['master']:
                add(3, item['file'], REASONS[3], ('output', item['id']))

    # 4단계: 확정된 영상 종류마다
    confirmed = confirmed_videos(track)
    for kind in confirmed:
        current = track['video_'+kind]
        pair = str(PurePosixPath(current).with_suffix('.chapters.txt'))
        names = (kind+'.mp4', kind+'.chapters.txt')
        for item in track.get('outputs') or []:
            file = item.get('file')
            if (item.get('kind') not in ('mp4', 'chapters') or not file or file in (current, pair)
                    or (item.get('report') or {}).get('combined_playlist')   # 여러 곡을 묶은 플레이리스트 결과
                    or PurePosixPath(file).name not in names):
                continue
            add(4, file, REASONS[4], ('output', item['id']))
        if track.get('video_preview_'+kind):
            add(4, track['video_preview_'+kind], REASONS[4],
                ('clear', ('video_preview_'+kind, 'video_preview_signature_'+kind)))
    if 'i2mv' in confirmed and track.get('i2mv_draft'):
        add(4, track['i2mv_draft'], REASONS[4], ('clear', ('i2mv_draft', 'i2mv_draft_signature', 'i2mv_draft_created')))
    for item in track.get('ai_images') or []:
        need = IMAGE_TARGETS.get(item.get('target'))
        if item.get('file') and (need in confirmed if need else bool(confirmed)):
            add(4, item['file'], REASONS[4], ('ai_image', item['id']))

    # 함께 실행할 단계의 기록 변경을 마친 뒤에도 남는 기록이 가리키는 파일이면(예: 같은 파일을 가리키는
    # 다른 출력) 그 항목은 통째로 뺀다. 파일도 기록도 그대로 둔다.
    edits = [e for phase in phases for item in steps[phase] for e in item['edits']]
    still = _resolved(library_ops.references({**track, **_edited(track, edits)}), resolve)
    for phase in PHASES:
        steps[phase] = [i for i in steps[phase] if resolve(i['path']) not in still]
    return steps


def public(steps):
    """화면·API용: {단계: {'bytes', 'items': [{'path', 'bytes', 'reason'}]}}."""
    return {phase: {'bytes': sum(i['bytes'] for i in items),
                    'items': [{k: i[k] for k in ('path', 'bytes', 'reason')} for i in items]}
            for phase, items in steps.items()}


def _remove(path: Path):
    """파일이나 폴더를 지운다. 이미 없으면 지운 것으로 본다. 실패하면 OSError."""
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def apply(phases, track_ids=None):
    """store.LOCK 안에서 곡마다 계획을 다시 계산하고 고른 단계를 실행한다. 작업 중인 곡은 건너뛴다."""
    phases = sorted(set(phases))
    if not phases or any(p not in PHASES for p in phases):
        raise ValueError('정리 단계는 1~4 중에서 골라 주세요.')
    freed = removed = 0
    failed, skipped = [], []
    with store.LOCK:
        active = {j['id'] for j in store.STATE['jobs'].values() if j['status'] in library_ops.ACTIVE}
        targets = list(store.STATE['tracks']) if track_ids is None else \
            [t for t in dict.fromkeys(track_ids) if t in store.STATE['tracks']]
        for track_id in targets:
            if library_ops.busy(track_id):
                skipped.append(track_id)
                continue
            steps = plan(track_id, store.track(track_id), active, phases)
            done = []
            for phase in phases:
                for item in steps[phase]:
                    try:          # 파일을 먼저 지우고, 성공한 것만 기록에서 뺀다
                        _remove(store.path(item['path']))
                    except OSError as error:
                        failed.append({'path': item['path'], 'error': str(error)})
                        continue
                    freed += item['bytes']
                    removed += 1
                    done += item['edits']
            if done:
                store.update(track_id, **_edited(store.track(track_id), done))
        if 1 in phases and track_ids is None:
            # 영구 삭제 중 사용 중이라 남은 폴더도 함께 정리한다(기존 /api/storage/cleanup과 같다).
            for leftover in (store.DATA/'tracks').glob('*.deleting'):
                amount = library_ops.size(leftover)
                try:
                    _remove(leftover)
                except OSError as error:
                    failed.append({'path': library_ops.relative(leftover), 'error': str(error)})
                    continue
                freed += amount
                removed += 1
    return {'freed_bytes': freed, 'removed_files': removed, 'failed': failed, 'skipped_busy': skipped}

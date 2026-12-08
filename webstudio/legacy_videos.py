"""PC 버전(E:\\codex\\Suno\\Library)에서 만든 쇼츠·플레이리스트 영상을 웹 보관함 결과로 가져온다.

처음 완성곡을 옮길 때(catalog.migrate_completed)는 영상 파일과 결과 기록을 복제하지 않았다.
- 쇼츠: project.json outputs의 kind='shorts' 파일(short_mov/<곡 이름>_쇼츠*.mp4) → 해당 곡의 최신 1개
- 플레이리스트: playlist_groups의 최신 출력 1개 → 첫 곡에 '여러 곡 플레이리스트' 결과로 등록
원본은 읽기만 하고, 이미 가져온 파일(report.legacy_path)은 건너뛴다.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

from . import auth, store

router = APIRouter()


def _web_by_legacy(tracks):
    """PC 곡 id → 웹 곡 id (완성곡 가져오기 때 legacy_origin에 남긴 연결)."""
    return {(t.get('legacy_origin') or {}).get('track_id'): t['id'] for t in tracks.values()
            if (t.get('legacy_origin') or {}).get('track_id') and not t.get('archived')}


def _already(track, legacy_path):
    return any((o.get('report') or {}).get('legacy_path') == legacy_path for o in track.get('outputs', []))


def _copy(source: Path, track_id: str, folder: str) -> Path:
    dest = store.folder(track_id)/'renders'/folder/source.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists() or dest.stat().st_size != source.stat().st_size:
        shutil.copy2(source, dest)
    return dest


def plan():
    """가져올 항목 목록(읽기 전용)."""
    items = []
    tracks = store.snapshot()['tracks']
    web_ids = _web_by_legacy(tracks)
    for manifest in sorted(store.LEGACY.glob('*/project.json')):
        root = manifest.parent
        project = json.loads(manifest.read_text(encoding='utf-8-sig'))
        desktop = project.get('tracks', []) + project.get('archived_tracks', [])
        # 쇼츠: 곡 이름으로 파일을 맞추고, 같은 곡이 여러 번이면 가장 최근 것
        latest = {}
        for output in project.get('outputs', []):
            path = output.get('path', '')
            if output.get('kind') != 'shorts' or not (root/path).is_file():
                continue
            stem = Path(path).stem
            match = max((t for t in desktop if stem.startswith(t['name']+'_쇼츠')), key=lambda t: len(t['name']), default=None)
            if match and match['id'] in web_ids and output.get('created', '') >= latest.get(match['id'], {}).get('created', ''):
                latest[match['id']] = output
        for legacy_id, output in latest.items():
            web_id = web_ids[legacy_id]
            legacy_path = f"{root.name}/{output['path']}"
            items.append(dict(kind='shorts', track=web_id, name=tracks[web_id]['name'], source=root/output['path'],
                              legacy_path=legacy_path, created=output.get('created') or store.now(),
                              done=_already(tracks[web_id], legacy_path)))
        # 플레이리스트: 그룹마다 최신 출력 1개
        for group in project.get('playlist_groups', []):
            outputs = [o for o in group.get('outputs', []) if (root/o.get('path', '')).is_file()]
            if not outputs:
                continue
            output = max(outputs, key=lambda o: o.get('created', ''))
            members = [web_ids[x] for x in (output.get('options') or group.get('options') or {}).get('tracks', []) if x in web_ids]
            if not members:
                continue
            legacy_path = f"{root.name}/{output['path']}"
            items.append(dict(kind='playlist', track=members[0], name=group.get('name') or '플레이리스트', members=members,
                              source=root/output['path'], legacy_path=legacy_path,
                              created=output.get('created') or store.now(),
                              options=output.get('options') or group.get('options') or {},
                              done=_already(tracks[members[0]], legacy_path)))
    return items


def run():
    imported, skipped = [], 0
    for item in plan():
        if item['done']:
            skipped += 1
            continue
        dest = _copy(item['source'], item['track'], 'legacy-'+item['kind'])
        report = dict(profile=item['kind'], imported_from_desktop=True, legacy_path=item['legacy_path'])
        if item['kind'] == 'playlist':
            report.update(combined_playlist=True, name=item['name'], tracks=item['members'],
                          loops=item['options'].get('loops'), fade_seconds=item['options'].get('fade_seconds'))
        with store.LOCK:
            live = store.STATE['tracks'][item['track']]
            if _already(live, item['legacy_path']):
                skipped += 1
                continue
            live.setdefault('outputs', []).append(dict(id=store.uid(), file=store.relative(dest), kind='mp4',
                                                       signature=None, created=item['created'], report=report))
            if item['kind'] == 'shorts' and not live.get('video_shorts'):
                live['video_shorts'] = store.relative(dest)
            store.save()
        imported.append({'kind': item['kind'], 'name': item['name'], 'file': dest.name})
    return {'imported': imported, 'skipped': skipped}


@router.get('/api/library/legacy-videos')
def preview_route():
    return [{k: (str(v) if isinstance(v, Path) else v) for k, v in item.items() if k != 'options'} for item in plan()]


@router.post('/api/library/legacy-videos/import')
def import_route(request: Request):
    if not auth.local_client(request):
        raise HTTPException(403, 'PC 보관함 가져오기는 이 PC에서만 실행할 수 있습니다.')
    return run()

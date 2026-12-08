"""Read saved subtitle versions without opening or changing the source project."""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from pathlib import Path

from .project import Cue, Project
from .subtitles import parse, read_text


@dataclass
class SubtitleVersion:
    title: str
    track_id: str
    cues: list[Cue]
    lyrics: str
    source: str


def subtitle_versions(project: Project | str | Path) -> list[SubtitleVersion]:
    """Current edits, exported SRTs, then earlier snapshots; deduplicate per track."""
    live = project if isinstance(project, Project) else None
    root = live.root if live else Path(project).resolve()
    if root.is_file():
        root = root.parent
    manifest = root / 'project.json'
    value = json.loads(manifest.read_text(encoding='utf-8'))
    deleted = set(value.get('deleted_track_ids', []))
    versions, seen = [], set()

    def add(track_id, name, cues, lyrics, source, stamp=''):
        if not cues or track_id in deleted:
            return
        key = (track_id, tuple((c.start, c.end, c.text) for c in cues))
        if key in seen:
            return
        seen.add(key)
        date = stamp[:19].replace('T', ' ')
        versions.append(SubtitleVersion(
            f'{name} · {len(cues)}개 · {source}' + (f' · {date}' if date else ''),
            track_id, copy.deepcopy(cues), lyrics or '\n'.join(c.text for c in cues), source))

    def records(data, source):
        for track in data.get('tracks', []) + data.get('archived_tracks', []):
            try:
                cues = [Cue(**c) for c in track.get('cues', [])]
                add(track.get('id', ''), track.get('name', '자막'), cues,
                    track.get('lyrics', ''), source, data.get('updated', ''))
            except (TypeError, KeyError, ValueError):
                continue

    if live:
        for track in live.all_tracks:
            add(track.id, track.name, track.cues, track.lyrics, '현재 프로젝트')
    else:
        records(value, '저장된 프로젝트')
    names = {t['id']: t.get('name', '자막') for t in value.get('tracks', [])}
    for output in reversed(value.get('outputs', [])):
        if output.get('kind') != 'subtitle':
            continue
        try:
            path = (root / output['path']).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                continue
            track_id = output.get('settings', {}).get('track', '')
            add(track_id, names.get(track_id, path.stem), parse(read_text(path)), '',
                'SRT 내보내기', output.get('created', ''))
        except (OSError, ValueError, KeyError):
            continue
    for path in sorted((root / 'history').glob('*.json'),
                       key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            records(json.loads(path.read_text(encoding='utf-8')), '이전 작업 기록')
        except (OSError, ValueError, TypeError):
            continue
    return versions

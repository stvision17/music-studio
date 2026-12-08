"""Song bundles, independent of the current editing list."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from .project import Project, track_files, track_from_record, MEDIA_FOLDERS


@dataclass
class LibraryEntry:
    project: Project
    track: object

    @property
    def key(self):
        return str(self.project.root), self.track.id


def scan_library(library, current):
    roots = {p.parent.resolve() for p in Path(library).glob('*/project.json')}
    if (Path(library)/'project.json').is_file():
        roots.add(Path(library).resolve())
    roots.add(current.root)
    entries, errors = [], []
    for root in sorted(roots):
        try:
            project = current if root == current.root else Project.load(root, read_only=True)
            entries.extend(LibraryEntry(project, t) for t in project.all_tracks)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            errors.append(f'{root.name}: {exc}')
    return entries, errors


def output_owners(project, output):
    settings = output.get('settings', {})
    owners = set()
    if settings.get('track'):
        owners.add(settings['track'])
    tracks = settings.get('tracks', [])
    for track in tracks if isinstance(tracks, list) else []:
        owners.add(track['id'] if isinstance(track, dict) else track)
    # Older exports store ownership in the adjacent reproducible recipe.
    try:
        recipe = project.path(output['path']).with_suffix('.recipe.json')
        if recipe.is_file():
            data = json.loads(recipe.read_text(encoding='utf-8'))
            owners.update(t['id'] for t in data.get('tracks', []))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return owners


def related_paths(path):
    yield path
    if path.suffix.lower() in ('.wav', '.mp3', '.flac'):
        yield Path(str(path)+'.analysis.json')
        if path.parent.name == 'cache':
            yield path.with_suffix('.json')
            yield path.with_name(path.stem+'-removed.wav')
    if path.suffix.lower() == '.mp4':
        yield path.with_suffix('.srt')
        yield path.with_suffix('.recipe.json')
        yield path.with_suffix('.chapters.txt')


def bundle_files(project, ids, *, include_snapshots=True):
    """Resolve known ownership only; never infer deletion from a filename."""
    ids = set(ids)
    paths, hashes = set(), set()
    tracks = [t for t in project.all_tracks if t.id in ids]
    outputs = list(project.outputs)
    if include_snapshots:
        for snapshot in (project.root/'history').glob('*.json'):
            try:
                data = json.loads(snapshot.read_text(encoding='utf-8'))
                tracks.extend(track_from_record(t) for t in
                              data.get('tracks', []) + data.get('archived_tracks', []) if t.get('id') in ids)
                outputs.extend(data.get('outputs', []))
            except (OSError, ValueError, TypeError, KeyError):
                continue
    for track in tracks:
        for relative in track_files(track):
            try:
                paths.update(related_paths(project.path(relative)))
            except ValueError:
                continue
        digest = project.assets.get(track.audio, {}).get('sha256')
        if digest:
            hashes.add(digest)
    for output in outputs:
        if output_owners(project, output) & ids:
            try:
                paths.update(related_paths(project.path(output['path'])))
            except (ValueError, KeyError):
                continue
    metadata = []
    for path in (project.root/'cache').glob('*.json'):
        if not path.stem.startswith(('clean-', 'reference-', 'tone-')):
            continue
        try:
            metadata.append((path, json.loads(path.read_text(encoding='utf-8'))))
        except (OSError, ValueError):
            continue
    for _ in range(4):
        for path, data in metadata:
            if (data.get('source_sha256') in hashes or data.get('eq_input_sha256') in hashes
                    or data.get('cleanup', {}).get('source_sha256') in hashes):
                if data.get('output_sha256'):
                    hashes.add(data['output_sha256'])
                paths.update(related_paths(path.with_suffix('.wav')))
    return {p.resolve() for p in paths if p.resolve().is_relative_to(project.root)}


def deletion_plan(project, ids):
    ids = set(ids)
    remaining = {t.id for t in project.all_tracks} - ids
    candidates = bundle_files(project, ids)
    protected = bundle_files(project, remaining)
    removed_outputs = set()
    for output in project.outputs:
        owners = output_owners(project, output)
        path = project.path(output['path'])
        if owners and owners <= ids:
            removed_outputs.add(output['path'])
        else:
            # Unknown or shared outputs are never deleted by guessing.
            protected.update(related_paths(path))
    allowed = [(project.root/f).resolve() for f in (*MEDIA_FOLDERS, 'cache', 'originals', 'masters', 'subtitles', 'videos')]
    files = sorted(p for p in candidates - protected
                   if any(p.is_relative_to(folder) for folder in allowed) and p.is_file())
    return {'files': files, 'outputs': removed_outputs,
            'bytes': sum(p.stat().st_size for p in files)}


def delete_bundles(project, ids):
    """Forget selected songs permanently; remove only their exclusive managed files."""
    ids = set(ids)
    if not ids or not ids <= {t.id for t in project.all_tracks}:
        raise ValueError('삭제할 음원이 변경되었습니다. 목록을 새로고침하세요.')
    plan = deletion_plan(project, ids)
    removed_relatives = {project.relative(p) for p in plan['files']}
    project.deleted_track_ids.update(ids)
    project.tracks[:] = [t for t in project.tracks if t.id not in ids]
    project.archived_tracks[:] = [t for t in project.archived_tracks if t.id not in ids]
    project.playlist['tracks'] = [t for t in project.playlist['tracks'] if t not in ids]
    project.outputs[:] = [o for o in project.outputs if o['path'] not in plan['outputs']]
    project.assets = {p: meta for p, meta in project.assets.items() if p not in removed_relatives}
    # Persist tombstones first, so a crash or a stale snapshot cannot resurrect a song.
    project.save()
    failures = []
    for snapshot in (project.root/'history').glob('*.json'):
        try:
            data = json.loads(snapshot.read_text(encoding='utf-8'))
            for key in ('tracks', 'archived_tracks'):
                data[key] = [t for t in data.get(key, []) if t.get('id') not in ids]
            data['deleted_track_ids'] = sorted(set(data.get('deleted_track_ids', [])) | ids)
            data['assets'] = {p: m for p, m in data.get('assets', {}).items() if p not in removed_relatives}
            data['outputs'] = [o for o in data.get('outputs', [])
                               if not (output_owners(project, o) and output_owners(project, o) <= ids)]
            if 'playlist' in data:
                data['playlist']['tracks'] = [t for t in data['playlist'].get('tracks', []) if t not in ids]
            temp = snapshot.with_suffix('.tmp')
            temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
            os.replace(temp, snapshot)
        except (OSError, ValueError, TypeError) as exc:
            failures.append(f'{snapshot.name}: {exc}')
    count, size = 0, 0
    for path in plan['files']:
        try:
            # Recheck the absolute path immediately before each individual unlink.
            target = project.path(project.relative(path))
            if not target.is_file():
                continue
            length = target.stat().st_size
            target.unlink()
            count += 1
            size += length
        except (OSError, ValueError) as exc:
            failures.append(f'{path.name}: {exc}')
    return {'deleted': count, 'bytes': size, 'failures': failures}

"""Delete only generated audio belonging to a successfully confirmed song."""
import json
from pathlib import Path

from .project import file_hash


def discard_alternatives(project, track):
    final = project.path(track.master)
    if not track.master_confirmed or not final.is_file():
        raise ValueError('확정 WAV를 저장한 뒤에만 후보 파일을 정리할 수 있습니다.')
    protected = {project.path(t.audio) for t in project.all_tracks if t.audio}
    protected.update(project.path(p) for p in project.assets)
    protected.add(final)
    for other in project.all_tracks:
        if other.id == track.id:
            continue
        for relative in (other.master, other.source_audio, other.reference_preview):
            if relative: protected.add(project.path(relative))
        for entry in other.reference_results.values():
            for key in ('master', 'preview'):
                if entry.get(key): protected.add(project.path(entry[key]))
    original_hash = file_hash(project.path(track.audio))
    source_hashes = {original_hash}
    shared_source = any(other.id != track.id and (other.audio == track.audio or
        project.assets.get(other.audio, {}).get('sha256') == original_hash) for other in project.all_tracks)
    metadata = []
    for path in (project.root/'cache').glob('*.json'):
        if not path.stem.startswith(('clean-', 'reference-', 'tone-')):
            continue
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            metadata.append((path, data))
        except (OSError, ValueError):
            continue
    candidates = set()
    # Cleaned audio is the input to reference matching, which is the input to EQ.
    for _ in range(4):
        for path, data in metadata:
            if (data.get('source_sha256') in source_hashes
                    or data.get('eq_input_sha256') in source_hashes
                    or data.get('cleanup', {}).get('source_sha256') in source_hashes):
                if data.get('output_sha256'):
                    source_hashes.add(data['output_sha256'])
                candidates.update((path.with_suffix('.wav'), path,
                                   path.with_name(path.stem+'-removed.wav')))
    for entry in track.reference_results.values():
        for key in ('master', 'preview'):
            if entry.get(key):
                path = project.path(entry[key])
                candidates.update((path, path.with_suffix('.json'), Path(str(path)+'.analysis.json')))
    for output in project.outputs:
        report = output.get('settings', {})
        owner = report.get('track')
        if owner and owner != track.id:
            continue
        if output.get('kind') in ('master', 'audio-cleaned', 'audio-original') and (
                owner == track.id or (not shared_source and report.get('source_sha256') in source_hashes)):
            path = project.path(output['path'])
            candidates.update((path, Path(str(path)+'.analysis.json')))
    if track.source_audio:
        path = project.path(track.source_audio)
        candidates.update((path, path.with_suffix('.json'), path.with_name(path.stem+'-removed.wav')))
    # Sidecars for protected generated files must remain usable by other songs.
    for path in list(protected):
        protected.update((path.with_suffix('.json'), Path(str(path)+'.analysis.json'),
                          path.with_name(path.stem+'-removed.wav')))
    deleted, failures, size = set(), [], 0
    allowed = [(project.root/folder).resolve() for folder in ('cache', 'wav_mastering', 'masters')]
    for candidate in candidates:
        path = candidate.resolve()
        if path in protected or not any(path.is_relative_to(folder) for folder in allowed) or not path.is_file():
            continue
        try:
            count = path.stat().st_size
            path.unlink()
            size += count
            deleted.add(project.relative(path))
        except OSError as exc:
            failures.append(f'{path.name}: {exc}')
    project.outputs[:] = [o for o in project.outputs if o['path'] not in deleted]
    track.reference_results = {name: {'reference': entry['reference']}
                               for name, entry in track.reference_results.items() if entry.get('reference')}
    if track.master_selection != 'Original':
        track.reference_results.setdefault(track.master_selection, {'reference': track.reference}).update(
            preview=track.master, master=track.master)
    track.reference_preview = track.master if track.master_selection != 'Original' else ''
    # This can be recreated from the preserved original when editing again.
    if track.source_audio and not project.path(track.source_audio).is_file():
        track.source_audio = ''
    project.save()
    return {'deleted': len(deleted), 'bytes': size, 'failures': failures}

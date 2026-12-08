"""Persist the exact auditioned signal as WAV, reusing verified exports."""
from pathlib import Path
import json

from .project import file_hash, safe_name, unique_path
from .reference import export_original, export_reference
from .delivery import apply_delivery
from .audio import measure
from .media import decode, ffmpeg


def confirm_wav(project, track, source, info=None, *, progress=lambda p: None, cancel=None):
    source = Path(source)
    digest = file_hash(source)
    selected = track.master_selection
    for output in reversed(project.outputs):
        path, report = project.path(output['path']), output.get('settings', {})
        if path.suffix.lower() != '.wav' or not path.is_file():
            continue
        if report.get('delivery_mode', 'keep') != track.delivery_mode:
            continue
        matches = report.get('render_source_sha256') == digest
        # Compatibility with verified WAV exports made before this workflow.
        if not matches and info and report.get('preset') == selected:
            keys = ('engine', 'source_sha256', 'reference_sha256', 'processing_version',
                    'eq_input_sha256', 'eq_gains_db')
            matches = all(report.get(k) == info.get(k) for k in keys)
        elif not matches and info is None:
            matches = report.get('engine') in ('original', 'deshimmer-source') and report.get('source_sha256') == digest
        if matches and report.get('output_sha256') == file_hash(path):
            progress(1)
            return path, report, True
    if info is None:
        name = 'Cleaned_Deshimmer-'+track.source_cleanup_mode if track.source_choice == 'cleaned' else 'Original'
    else:
        name = selected+'_Matchering'
        if track.cleanup_mode != 'off':
            name += '_Deshimmer-'+track.cleanup_mode
        if any(info.get('eq_gains_db', [])):
            name += '_EQ'
        name += '_마스터링'
    path = unique_path(project.root/'wav_mastering'/f'{safe_name(track.name)}_{safe_name(name)}.wav')
    render_progress = lambda p: progress(p*.65 if track.delivery_mode == 'streaming' else p)
    if track.delivery_mode == 'streaming':
        # Keep floating-point headroom until the final gain has been applied.
        # Converting an over-zero floating WAV to PCM first would clip it.
        ffmpeg(['-i', str(source), '-vn', '-ac', '2', '-ar', '48000',
                '-c:a', 'pcm_f32le', str(path)], cancel=cancel)
        report = dict(info) if info else dict(engine='original', preset='Original',
            source_sha256=digest, before=measure(decode(source, cancel=cancel)))
        if info: report['preset'] = selected
        elif track.source_choice == 'cleaned':
            report.update(engine='deshimmer-source', preset='Cleaned', cleanup_mode=track.source_cleanup_mode)
        progress(.65)
    elif info is None:
        report = export_original(source, path, progress=render_progress, cancel=cancel)
        if track.source_choice == 'cleaned':
            report.update(engine='deshimmer-source', preset='Cleaned', cleanup_mode=track.source_cleanup_mode)
    else:
        report = export_reference(project.path(track.audio), project.path(track.reference), path,
                                  project.root/'cache', label=selected, prepared=(source, info),
                                  progress=render_progress, cancel=cancel)
    report = apply_delivery(path, report, track.delivery_mode, cancel=cancel)
    report['render_source_sha256'] = digest
    path.with_name(path.name+'.analysis.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    progress(1)
    return path, report, False

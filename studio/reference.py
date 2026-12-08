"""Reference mastering using the published Matchering engine, with exact A/B assets."""
from __future__ import annotations
import hashlib
import json
import sys
import tempfile
from pathlib import Path
import numpy as np
from scipy.io import wavfile
from .audio import measure
from .loudness import LOUDNESS_TOLERANCE, TRUE_PEAK_LIMIT, match_loudness
from .media import Cancelled, decode, ffmpeg, run
from .project import file_hash

ROOT = Path(__file__).resolve().parents[1]
ENGINE_VERSION = 'matchering-2.0.6-lufs-calibrated-v2'


def reference_library():
    path = ROOT/'reference_library.json'
    if not path.exists():
        return []
    manifest = json.loads(path.read_text(encoding='utf-8'))
    folder = (ROOT/manifest['project']).resolve()
    result = []
    for item in manifest['references']:
        file = (folder/item['file']).resolve()
        if file.is_relative_to(folder) and file.is_file():
            result.append({**item, 'path': file})
    return result


def cache_key(source: Path, reference: Path):
    content = f'{ENGINE_VERSION}:{file_hash(source)}:{file_hash(reference)}'
    return hashlib.sha256(content.encode()).hexdigest()[:24]


def check_cancel(cancel):
    if cancel and cancel.is_set():
        raise Cancelled('작업을 취소했습니다.')


def cached_reference(source: Path, reference: Path, cache_dir: Path):
    output = cache_dir/f'reference-{cache_key(source, reference)}.wav'
    try:
        report = json.loads(output.with_suffix('.json').read_text(encoding='utf-8'))
        if report.get('engine') == ENGINE_VERSION and report.get('output_sha256') == file_hash(output):
            return output, report
    except (OSError, ValueError):
        pass
    return None


def prepare_reference_set(source: Path, references: dict[str, Path], cache_dir: Path,
                          *, progress=lambda p: None, cancel=None):
    """Generate the entire comparison set; completed cache entries survive cancellation."""
    if not references:
        raise ValueError('등록된 기준 음원이 없습니다.')
    results = {}
    for index, (name, path) in enumerate(references.items()):
        check_cancel(cancel)
        results[name] = prepare_reference(source, path, cache_dir,
            progress=lambda value, i=index: progress((i+value)/len(references)), cancel=cancel)
    check_cancel(cancel)
    return results


def prepare_reference(source: Path, reference: Path, cache_dir: Path, *, progress=lambda p: None, cancel=None):
    """Render once per content/version; the exact cache is used for playback and export."""
    check_cancel(cancel)
    key = cache_key(source, reference)
    cache_dir.mkdir(parents=True, exist_ok=True)
    output = cache_dir/f'reference-{key}.wav'
    metadata = output.with_suffix('.json')
    cached = cached_reference(source, reference, cache_dir)
    if cached:
        progress(1)
        return cached
    with tempfile.TemporaryDirectory(prefix='master-', dir=cache_dir) as folder:
        folder = Path(folder)
        original = decode(source, cancel=cancel)
        before = measure(original)
        if before['lufs'] is None or before['peak_db'] < -70:
            raise ValueError('무음 또는 지나치게 작은 음원은 기준 음원 마스터링을 할 수 없습니다.')
        if before['duration'] > 900 or before['duration'] < 1:
            raise ValueError('기준 음원 마스터링은 1초~15분 길이의 곡을 지원합니다.')
        # Decoding also supports MP3/M4A without relying on Matchering's CLI discovery.
        ref_data = decode(reference, cancel=cancel)
        ref_stats = measure(ref_data)
        if ref_stats['lufs'] is None or ref_stats['peak_db'] < -70:
            raise ValueError('기준 음원이 무음 또는 지나치게 작습니다.')
        if not 1 <= ref_stats['duration'] <= 900:
            raise ValueError('기준 음원은 1초~15분 길이여야 합니다.')
        wavfile.write(folder/'target.wav', 48000, original.T)
        wavfile.write(folder/'reference.wav', 48000, ref_data.T)
        source_frames = original.shape[1]
        # The child holds its own decoded copy. Do not retain another full song
        # while Matchering allocates its FFT workspace.
        del ref_data, original
        progress(.12)
        job = {'source': str(folder/'target.wav'), 'reference': str(folder/'reference.wav'),
               'result': str(folder/'matched.wav'), 'temp': str(folder)}
        job_path = folder/'job.json'
        job_path.write_text(json.dumps(job), encoding='utf-8')
        # pythonw has no standard streams. A hidden python child preserves diagnostics.
        interpreter = Path(sys.executable)
        console_python = interpreter.with_name('python.exe')
        if interpreter.name.lower() == 'pythonw.exe' and console_python.is_file():
            interpreter = console_python
        logs = run([interpreter, '-m', 'studio.reference_worker', job_path], cancel=cancel, cwd=ROOT)
        progress(.75)
        mastered = decode(folder/'matched.wav', cancel=cancel)
        if abs(mastered.shape[1]-source_frames) > 4800:
            raise RuntimeError('처리 결과 길이가 원본과 다릅니다. 결과를 저장하지 않았습니다.')
        # Resampling can round the final frame; retain the source timeline for subtitles.
        if mastered.shape[1] < source_frames:
            mastered = np.pad(mastered, ((0, 0), (0, source_frames-mastered.shape[1])))
        mastered = mastered[:, :source_frames]
        if not np.isfinite(mastered).all():
            raise RuntimeError('처리 결과에 유효하지 않은 샘플이 있습니다.')
        raw_stats = measure(mastered)
        raw = folder/'raw.wav'
        wavfile.write(raw, 48000, mastered.T)
        del mastered
        final = folder/'final.wav'
        calibration = match_loudness(raw, final, ref_stats['lufs'], source_stats=raw_stats,
                                    progress=lambda p: progress(.78+p*.21), cancel=cancel)
        after = calibration['after']
        check_cancel(cancel)
        report = {'engine': ENGINE_VERSION, 'source_sha256': file_hash(source),
                  'reference_sha256': file_hash(reference), 'reference_name': reference.name,
                  'before': before, 'reference': ref_stats, 'after': after,
                  'raw_after': raw_stats, 'loudness_calibration': calibration,
                  'matchering_internal_sample_rate': 44100, 'sample_rate': 48000,
                  'note': 'Matchering 처리 후 기준의 통합 LUFS에 맞춰 피크 제한과 음량 보정을 검증했습니다. BandLab의 구간별 음량·질감 재현을 뜻하지 않습니다. 피크는 4배 오버샘플링 추정치입니다.',
                  'engine_warnings': logs.decode('utf-8', 'replace')[-3000:]}
        report['output_sha256'] = file_hash(final)
        temp_meta = folder/'final.json'
        temp_meta.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        final.replace(output)
        temp_meta.replace(metadata)
    progress(1)
    return output, report


def comparison_gains(before: dict, after: dict) -> tuple[float, float]:
    """Attenuation-only integrated-loudness matching; common peak headroom for both."""
    a, b = before.get('lufs'), after.get('lufs')
    if a is None or b is None:
        return 1., 1.
    target = min(a, b)
    da, db = target-a, target-b
    trim = min(0., -1.-max(before['true_peak_db']+da, after['true_peak_db']+db))
    return 10**((da+trim)/20), 10**((db+trim)/20)


def export_reference(source: Path, reference: Path, output: Path, cache_dir: Path,
                     *, label='Reference', progress=lambda p: None, cancel=None, prepared=None):
    cached, info = prepared or prepare_reference(source, reference, cache_dir, progress=lambda p: progress(p*.85), cancel=cancel)
    partial = output.with_name(output.stem+'.partial'+output.suffix)
    report = dict(info, preset=label, intensity=None)
    try:
        codec = ['-c:a', 'libmp3lame', '-b:a', '320k'] if output.suffix.lower()=='.mp3' else ['-c:a', 'pcm_s24le']
        ffmpeg(['-i', str(cached), *codec, '-ar', '48000', str(partial)], cancel=cancel)
        actual = measure(decode(partial, cancel=cancel))
        target = info['reference']['lufs']
        if actual['true_peak_db'] > TRUE_PEAK_LIMIT or abs(actual['lufs']-target) > LOUDNESS_TOLERANCE+.000001:
            calibration = match_loudness(cached, partial, target, source_stats=info['after'],
                                        codec=codec, cancel=cancel, progress=lambda p: progress(.86+.13*p))
            actual = calibration['after']
            report['encoding_calibration'] = calibration
        check_cancel(cancel)
        partial.replace(output)
        report['after'] = actual
        report['loudness_error_lu'] = round(actual['lufs']-target, 2)
        report['output_sha256'] = file_hash(output)
        output.with_name(output.name+'.analysis.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    finally:
        partial.unlink(missing_ok=True)
    progress(1)
    return report


def export_original(source: Path, output: Path, *, progress=lambda p: None, cancel=None):
    """Export the original choice without running the mastering chain."""
    partial = output.with_name(output.stem+'.partial'+output.suffix)
    try:
        before = measure(decode(source, cancel=cancel))
        codec = ['-c:a', 'libmp3lame', '-b:a', '320k'] if output.suffix.lower() == '.mp3' else ['-c:a', 'pcm_s24le']
        if output.suffix.lower() == '.wav' and before['peak_db'] > 0:
            codec = ['-c:a', 'pcm_f32le']  # Preserve over-zero floating input without clipping.
        ffmpeg(['-i', str(source), '-vn', *codec, '-ar', '48000', '-ac', '2', str(partial)], cancel=cancel)
        after = measure(decode(partial, cancel=cancel))
        check_cancel(cancel)
        partial.replace(output)
        report = {'engine': 'original', 'preset': 'Original', 'before': before, 'after': after,
                  'source_sha256': file_hash(source), 'output_sha256': file_hash(output)}
        output.with_name(output.name+'.analysis.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    finally:
        partial.unlink(missing_ok=True)
    progress(1)
    return report

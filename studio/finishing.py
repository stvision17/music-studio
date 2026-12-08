"""Optional source restoration and conservative post-master tone controls."""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from pathlib import Path

import numpy as np
from pedalboard import Pedalboard, LowShelfFilter, PeakFilter, HighShelfFilter
from scipy.io import wavfile

from .audio import measure
from .loudness import match_loudness
from .media import decode, run
from .project import file_hash
from .reference import check_cancel

ROOT = Path(__file__).resolve().parents[1]
DESHIMMER_COMMIT = '76d77e38d7802c31d952ad99a6c8b256042e59ca'
REPAIR_VERSION = f'deshimmer-{DESHIMMER_COMMIT}-repair-only-v1'
EQ_VERSION = 'tone-120-1800-8000-v1'
CLEANUP_MODES = {'off': '끄기', 'gentle': '약하게 · 권장', 'normal': '보통', 'strong': '강하게'}


def normalized_eq(enabled, gains):
    values = tuple(float(x) for x in gains)
    if len(values) != 3 or not all(np.isfinite(x) and -3 <= x <= 3 for x in values):
        raise ValueError('EQ는 저음·중음·고음 각각 -3~+3 dB 범위입니다.')
    return values if enabled else (0., 0., 0.)


def tone_filters(gains):
    gains = normalized_eq(True, gains)
    return [LowShelfFilter(cutoff_frequency_hz=120, gain_db=gains[0], q=.707),
            PeakFilter(cutoff_frequency_hz=1800, gain_db=gains[1], q=.7),
            HighShelfFilter(cutoff_frequency_hz=8000, gain_db=gains[2], q=.707)]


def audition_eq(desired, applied):
    """Audition changes to an existing master without applying its stored EQ twice.

    Inverse filters compensate the stored tone curve, then apply the new curve.
    The exported master's prior limiting cannot be undone; full-song loudness and
    true-peak calibration still run when the user confirms their final choice.
    """
    from .audio import MasteringChain
    desired, applied = normalized_eq(True, desired), normalized_eq(True, applied)
    if desired == applied:
        return None
    effects = list(reversed(tone_filters(tuple(-gain for gain in applied)))) if any(applied) else []
    if any(desired):
        effects.extend(tone_filters(desired))
    return MasteringChain(effects)


def _paths(source, cache, version, settings, prefix):
    signature = f'{version}:{file_hash(source)}:{json.dumps(settings, sort_keys=True)}'
    key = hashlib.sha256(signature.encode()).hexdigest()[:24]
    path = Path(cache)/f'{prefix}-{key}.wav'
    return path, path.with_suffix('.json')


def _cached(output, metadata, version, *, residual=False):
    try:
        info = json.loads(metadata.read_text(encoding='utf-8'))
        if info['processing_version'] != version or info['output_sha256'] != file_hash(output):
            return None
        if residual and info['residual_sha256'] != file_hash(output.with_name(output.stem+'-removed.wav')):
            return None
        return output, info
    except (OSError, ValueError, KeyError):
        return None


def cached_cleanup(source, mode, cache):
    if mode == 'off':
        return source, {}
    if mode not in CLEANUP_MODES:
        raise ValueError('지원하지 않는 노이즈 정리 강도입니다.')
    paths = _paths(source, cache, REPAIR_VERSION, mode, 'clean')
    return _cached(*paths, REPAIR_VERSION, residual=True)


def prepare_cleanup(source, mode, cache, *, progress=lambda p: None, cancel=None):
    check_cancel(cancel)
    cached = cached_cleanup(source, mode, cache)
    if cached:
        progress(1)
        return cached
    output, metadata = _paths(source, cache, REPAIR_VERSION, mode, 'clean')
    Path(cache).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='repair-', dir=cache) as temp:
        folder = Path(temp)
        original = decode(source, cancel=cancel)
        before = measure(original)
        wavfile.write(folder/'input.wav', 48000, original.T)
        progress(.08)
        job = {'input': str(folder/'input.wav'), 'output': str(folder/'output.wav'), 'mode': mode}
        (folder/'job.json').write_text(json.dumps(job), encoding='utf-8')
        interpreter = Path(sys.executable)
        if interpreter.name.lower() == 'pythonw.exe':
            interpreter = interpreter.with_name('python.exe')
        run([interpreter, '-m', 'studio.repair_worker', folder/'job.json'], cancel=cancel, cwd=ROOT)
        progress(.82)
        result = decode(folder/'output.wav', cancel=cancel)
        if result.shape != original.shape or not np.isfinite(result).all():
            raise RuntimeError('노이즈 정리 결과의 길이 또는 샘플이 유효하지 않습니다.')
        difference = original-result
        wavfile.write(folder/'removed.wav', 48000, difference.T)
        info = {'processing_version': REPAIR_VERSION, 'source_sha256': file_hash(source),
                'mode': mode, 'before': before, 'after': measure(result),
                'removed_rms_db': round(float(20*np.log10(max(1e-12, np.sqrt(np.mean(difference**2))))), 2),
                'output_sha256': file_hash(folder/'output.wav'),
                'residual_sha256': file_hash(folder/'removed.wav'),
                'upstream_commit': DESHIMMER_COMMIT,
                'note': '고역 잡음 후보를 줄이는 보수적인 설정. 제거 성분에는 악기·보컬도 포함될 수 있습니다. 음량 정규화·피치 보정·스테레오 재배치는 사용하지 않습니다.'}
        (folder/'info.json').write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding='utf-8')
        check_cancel(cancel)
        (folder/'output.wav').replace(output)
        (folder/'removed.wav').replace(output.with_name(output.stem+'-removed.wav'))
        (folder/'info.json').replace(metadata)
    progress(1)
    return output, info


def cached_eq(source, info, gains, cache):
    gains = normalized_eq(True, gains)
    if not any(gains):
        return source, info
    paths = _paths(source, cache, EQ_VERSION, gains, 'tone')
    return _cached(*paths, EQ_VERSION)


def prepare_eq(source, info, gains, cache, *, progress=lambda p: None, cancel=None):
    """EQ follows matching so the reference matcher cannot undo the user's EQ."""
    check_cancel(cancel)
    cached = cached_eq(source, info, gains, cache)
    if cached:
        progress(1)
        return cached
    gains = normalized_eq(True, gains)
    output, metadata = _paths(source, cache, EQ_VERSION, gains, 'tone')
    with tempfile.TemporaryDirectory(prefix='eq-', dir=cache) as temp:
        folder = Path(temp)
        data = decode(source, cancel=cancel)
        board = Pedalboard(tone_filters(gains))
        for start in range(0, data.shape[1], 48000):
            check_cancel(cancel)
            data[:, start:start+48000] = board(data[:, start:start+48000], 48000, reset=False)
        wavfile.write(folder/'eq.wav', 48000, data.T)
        progress(.25)
        calibration = match_loudness(folder/'eq.wav', folder/'final.wav', info['reference']['lufs'],
            source_stats=measure(data), cancel=cancel, progress=lambda p: progress(.25+.74*p))
        report = dict(info, processing_version=EQ_VERSION, eq_gains_db=gains,
                      eq_input_sha256=file_hash(source), eq_calibration=calibration,
                      after=calibration['after'], output_sha256=file_hash(folder/'final.wav'))
        (folder/'info.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        check_cancel(cancel)
        (folder/'final.wav').replace(output)
        (folder/'info.json').replace(metadata)
    progress(1)
    return output, report

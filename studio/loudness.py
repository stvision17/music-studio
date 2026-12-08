"""Measured loudness calibration with oversampled, linked stereo peak limiting."""
from __future__ import annotations

import math
import tempfile
from pathlib import Path

from .audio import measure
from .media import Cancelled, decode, ffmpeg

LOUDNESS_TOLERANCE = .05
TRUE_PEAK_LIMIT = -1.


def match_loudness(source: Path, output: Path, target_lufs: float, *,
                   source_stats=None, codec=None, cancel=None, progress=lambda p: None):
    """Calibrate the *decoded output*, including codec loss/overshoot when requested.

    Each trial starts from the same input, never a previously limited trial. The
    limiter delays its gain envelope, not the source timeline (latency=true).
    Publish only a measured, compliant result. No whole-song peak attenuation.
    """
    if not math.isfinite(target_lufs):
        raise ValueError('기준 음원의 음량을 측정할 수 없습니다.')
    if cancel and cancel.is_set():
        raise Cancelled('작업을 취소했습니다.')
    before = source_stats if source_stats is not None else measure(decode(source, cancel=cancel))
    if before['lufs'] is None:
        raise ValueError('무음의 음량을 보정할 수 없습니다.')
    codec = codec or ['-c:a', 'pcm_f32le']
    gain = target_lufs-before['lufs']
    ceiling = -1.15  # Margin for reconstruction after downsampling.
    history = []
    with tempfile.TemporaryDirectory(prefix='level-', dir=output.parent) as temp:
        trial = Path(temp)/('trial'+output.suffix)
        for attempt in range(8):
            if cancel and cancel.is_set():
                raise Cancelled('작업을 취소했습니다.')
            if gain > 18 or ceiling < -12:
                break
            filters = (f'aresample=192000,volume={gain:.6f}dB,'
                       f'alimiter=limit={10**(ceiling/20):.9f}:attack=5:release=100:'
                       'level=false:latency=true,aresample=48000')
            ffmpeg(['-i', str(source), '-vn', '-af', filters, *codec, '-ar', '48000',
                    str(trial)], cancel=cancel)
            actual = measure(decode(trial, cancel=cancel))
            if actual['lufs'] is None or abs(actual['duration']-before['duration']) > 1/48000:
                raise RuntimeError('음량 보정 결과의 길이 또는 음량 검증에 실패했습니다.')
            error = target_lufs-actual['lufs']
            history.append({'input_gain_db': round(gain, 3), 'limiter_ceiling_db': round(ceiling, 3),
                            'lufs': actual['lufs'], 'true_peak_db': actual['true_peak_db']})
            progress((attempt+1)/8)
            if abs(error) <= LOUDNESS_TOLERANCE+.000001 and actual['true_peak_db'] <= TRUE_PEAK_LIMIT:
                if cancel and cancel.is_set():
                    raise Cancelled('작업을 취소했습니다.')
                trial.replace(output)
                progress(1)
                return {'target_lufs': target_lufs, 'error_lu': round(-error, 2),
                        'after': actual, 'attempts': history,
                        'limiter': 'FFmpeg alimiter, 192 kHz, 5 ms lookahead, 100 ms release'}
            gain += error
            if actual['true_peak_db'] > TRUE_PEAK_LIMIT:
                # Codec-created peaks need more limiter headroom, not global gain loss.
                ceiling -= actual['true_peak_db']-TRUE_PEAK_LIMIT+.1
    raise RuntimeError('기준 음량과 -1 dBTP 피크를 함께 맞추지 못했습니다. '
                       '다른 기준 음원을 선택해 주세요. 검증되지 않은 결과는 저장하지 않았습니다.')

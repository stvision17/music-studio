from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
from pedalboard import Pedalboard, LowShelfFilter, HighShelfFilter, PeakFilter, Compressor, Gain
from scipy.io import wavfile
from scipy.signal import resample_poly

from .media import Cancelled, decode, ffmpeg


@dataclass(frozen=True)
class Preset:
    name: str
    label: str
    description: str
    recommended: str
    target: float
    max_boost: float
    low: float
    mud: float
    presence: float
    high: float
    ratio: float = 1
    threshold: float = -18


PRESETS = {
    p.name: p for p in [
        Preset('Universal', '범용 마스터링', '원곡의 균형을 유지하며 음량과 피크를 정돈합니다.', '모든 장르 · 기본 선택', -14, 5, .3, -.4, .3, .2, 1.15),
        Preset('Cinematic', '영화 · OST', '조용함과 웅장함의 대비, 원래의 공간감을 보존합니다.', '영화음악 · 오케스트라 · 게임 OST', -17, 2, .5, -.2, .1, .2),
        Preset('Warm', '감성 · 발라드', '따뜻한 저중역과 부드러운 고역으로 보컬을 감쌉니다.', '발라드 · 피아노 · 어쿠스틱', -15, 4, 1.1, -.3, .2, -1.1, 1.2),
        Preset('Clarity', '선명한 보컬', '혼탁한 중저역을 조금 덜고 가사 전달력을 돕습니다.', '가사 중심 음악 · 보컬 팝', -14, 5, -.2, -1.2, 1.3, .4, 1.2),
        Preset('Energy', '강렬한 음악', '드럼과 저역의 존재감, 전체 밀도를 높입니다.', '록 · EDM · 댄스 · 전투 OST', -12, 6, 1.5, -.6, .8, .8, 1.8, -16),
        Preset('Dark Ambient', '공포 · 몽환', '어두운 질감과 작은 소리, 침묵의 긴장을 지킵니다.', '공포 · 미스터리 · 앰비언트', -20, 0, .6, 0, -.3, -1.4),
    ]
}


def measure(data: np.ndarray, rate: int = 48000, true_peak=True) -> dict:
    if not data.size:
        raise ValueError('빈 음원입니다.')
    lufs = pyln.Meter(rate).integrated_loudness(data.T.astype(np.float64)) if data.shape[1] >= rate * .4 else float('-inf')
    peak = float(np.max(np.abs(data)))
    tp = peak
    if true_peak:
        # Four-times oversampled estimate, blocked to keep memory bounded.
        for i in range(0, data.shape[1], rate * 10):
            block = data[:, max(0, i-32):i + rate * 10+32]
            tp = max(tp, float(np.max(np.abs(resample_poly(block, 4, 1, axis=1)))))
    return {'lufs': round(float(lufs), 2) if math.isfinite(lufs) else None,
            'peak_db': round(20 * math.log10(max(peak, 1e-9)), 2),
            'true_peak_db': round(20 * math.log10(max(tp, 1e-9)), 2),
            'duration': data.shape[1] / rate, 'sample_rate': rate}


def gain_for(preset: str, intensity: int, metrics: dict) -> float:
    p = PRESETS[preset]
    strength = max(0, min(100, intensity)) / 50
    if metrics.get('lufs') is None:
        return 0
    return max(-12., min(p.max_boost, p.target - metrics['lufs'])) * min(strength, 1)


class MasteringChain:
    """Same streaming chain for playback/export, without limiter auto make-up gain."""
    def __init__(self, effects, enabled=True, match_gain=0):
        self.effects = Pedalboard(effects)
        self.enabled = enabled
        self.deficit = 0.
        self.match_gain = 10 ** (match_gain/20)

    def __call__(self, data, rate, reset=False):
        if reset:
            self.deficit = 0.
        out = self.effects(data, rate, reset=reset)
        if not self.enabled:
            return out
        # Linked stereo peak limiter. Immediate attenuation, exponential release;
        # vectorized recurrence is independent of processing block boundaries.
        ceiling = 10 ** (-1.5/20)
        peak = np.max(np.abs(out), axis=0)
        target = 1-np.minimum(1, ceiling/np.maximum(peak, 1e-9))
        decay = np.exp(-np.arange(1, out.shape[1]+1, dtype=np.float64)/(rate*.1))
        deficit = np.maximum.accumulate(np.maximum(target/decay, self.deficit))*decay
        self.deficit = float(deficit[-1]) if len(deficit) else self.deficit
        return (out*(1-deficit)[None, :]*self.match_gain).astype(np.float32)


def make_board(preset: str, intensity: int, metrics: dict, *, match_loudness=False):
    p = PRESETS[preset]
    strength = max(0, min(100, intensity)) / 50
    if strength == 0:
        return MasteringChain([], enabled=False)
    effects = [LowShelfFilter(cutoff_frequency_hz=120, gain_db=p.low * strength, q=.707),
               PeakFilter(cutoff_frequency_hz=330, gain_db=p.mud * strength, q=.8),
               PeakFilter(cutoff_frequency_hz=2800, gain_db=p.presence * strength, q=.7),
               HighShelfFilter(cutoff_frequency_hz=8500, gain_db=p.high * strength, q=.707)]
    if p.ratio > 1:
        effects.append(Compressor(threshold_db=p.threshold, ratio=1 + (p.ratio-1)*strength,
                                  attack_ms=30, release_ms=180))
    gain = gain_for(preset, intensity, metrics)
    effects += [Gain(gain_db=gain)]
    return MasteringChain(effects, match_gain=-max(0, gain) if match_loudness else 0)


def process(data, preset, intensity, metrics, rate=48000, progress=None, cancel=None):
    board = make_board(preset, intensity, metrics)
    result = np.empty_like(data)
    size = 4096
    for i in range(0, data.shape[1], size):
        if cancel and cancel.is_set():
            raise Cancelled('작업을 취소했습니다.')
        result[:, i:i+size] = board(data[:, i:i+size], rate, reset=False)
        if progress and i % (size * 32) == 0:
            progress(i / data.shape[1])
    return result


def export_master(source: Path, output: Path, preset='Universal', intensity=50, *, progress=lambda p: None, cancel=None):
    data = decode(source, cancel=cancel)
    before = measure(data)
    progress(.1)
    mastered = process(data, preset, intensity, before, progress=lambda p: progress(.1 + p*.6), cancel=cancel)
    after = measure(mastered)
    # A final whole-song trim protects inter-sample peaks without changing dynamics.
    trim = min(0, -1.0 - after['true_peak_db'])
    if trim < 0:
        mastered *= 10 ** (trim / 20)
        after = measure(mastered)
    progress(.85)
    temp = output.with_name(output.stem + '.processing.wav')
    partial = output.with_name(output.stem + '.partial' + output.suffix)
    try:
        wavfile.write(temp, 48000, mastered.T)
        codec = ['-c:a', 'libmp3lame', '-b:a', '320k'] if output.suffix.lower() == '.mp3' else ['-c:a', 'pcm_s24le']
        ffmpeg(['-i', str(temp), *codec, '-ar', '48000', str(partial)], cancel=cancel)
        partial.replace(output)
    finally:
        temp.unlink(missing_ok=True)
        partial.unlink(missing_ok=True)
    report = {'preset': preset, 'intensity': intensity, 'before': before, 'after': after,
              'true_peak_trim_db': round(trim, 3), 'sample_rate': 48000,
              'engine': 'pedalboard', 'note': 'true_peak_db는 4배 오버샘플링 추정치입니다. MP3 인코딩 후 피크는 달라질 수 있습니다.'}
    output.with_name(output.name+'.analysis.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    progress(1)
    return report

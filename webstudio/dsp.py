from __future__ import annotations

import hashlib
import json
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from scipy.signal import welch

from studio.audio import measure
from studio.media import decode, ffmpeg


class Tune(BaseModel):
    model_config = ConfigDict(validate_default=True)
    highpass: float = Field(25, ge=0, le=300)
    lowpass: float = Field(20000, ge=4000, le=22000)
    bass: float = Field(0, ge=-6, le=6)
    mud: float = Field(0, ge=-6, le=6)
    mid: float = Field(0, ge=-6, le=6)
    presence: float = Field(0, ge=-6, le=6)
    harsh: float = Field(0, ge=-6, le=6)
    air: float = Field(0, ge=-6, le=6)
    notch_hz: float = Field(1000, ge=40, le=16000)
    notch_db: float = Field(0, ge=-12, le=0)
    notch_q: float = Field(4, ge=.5, le=12)
    compression: float = Field(0, ge=0, le=100)
    width: float = Field(100, ge=0, le=130)
    fade_in: float = Field(0, ge=0, le=10)
    fade_out: float = Field(0, ge=0, le=15)
    cleanup: Literal['off', 'gentle', 'normal', 'strong'] = 'off'   # 다음에 만들 Deshimmer 정리본의 강도
    # 튜닝·마스터링에 쓸 소리. auto: 정리한 적이 있으면 마지막 정리본, 없으면 원본
    source: Literal['auto', 'original', 'cleaned'] = 'auto'
    target: float = Field(-14, ge=-24, le=-9)
    # 마스터링 방식: vocal(C · 보컬 또렷하게) / auto(B · 자동, phaselimiter) / reference(A · 기준곡처럼, Matchering)
    style: Literal['vocal', 'auto', 'reference'] = 'vocal'
    reference: str = Field('Universal', max_length=80)

    @field_validator('style', mode='before')
    @classmethod
    def legacy_style(cls, value):
        # 없앤 프리셋(균형·따뜻·선명·힘)으로 저장된 곡은 '보컬 또렷하게'로 옮긴다
        return 'vocal' if value in ('balanced', 'warm', 'clear', 'punch') else value

    @model_validator(mode='after')
    def finite(self):
        if any(isinstance(v, float) and not np.isfinite(v) for v in self.model_dump().values()):
            raise ValueError('유효한 숫자를 입력해 주세요.')
        return self


def tune_source(settings, track):
    """튜닝에 쓸 소리와 정리 강도: ('original', 'off') 또는 ('cleaned', 강도)."""
    tune = Tune(**settings)
    cleaned = (track or {}).get('cleaned')
    if tune.source == 'original' or (tune.source == 'auto' and not cleaned):
        return 'original', 'off'
    if cleaned:   # 마지막으로 만든 정리본(정리할 때마다 바뀐다)
        return 'cleaned', track.get('cleanup_rendered_mode') or tune.cleanup
    return 'cleaned', tune.cleanup   # 정리 이력 없이 정리본을 고르면 지금 강도로 정리부터 한다


def signature(settings, reference_file=None, track=None):
    chosen = (track or {}).get('bitwize_settings') or {}
    if track is not None and track.get('master_engine') == 'bitwize' and chosen.get('genre') and chosen.get('target') is not None:
        # bitwize 완성본은 튜닝 슬라이더와 무관하다: 장르·목표 음량·원본이 같으면 최신이다
        # 원본은 파일 해시 대신 경로 문자열로 본다(계획 결정). 원본 교체 기능을 만들면 bitwize_engine.signature를 바꿔야 한다.
        from . import bitwize_engine
        return bitwize_engine.signature(chosen['genre'], chosen['target'], track['source'])
    if track is not None and track.get('master_engine') == 'tuner':
        # 사운드 튜너 완성본도 튜닝 슬라이더와 무관하다: 튜너 설정과 원본이 같으면 최신이다
        return hashlib.sha256(json.dumps(['tuner', track.get('tuner_settings'), track.get('source')], sort_keys=True).encode()).hexdigest()[:16]
    if track is not None and track.get('master_engine') == 'external':
        # 밖에서 마스터링을 마친 음원을 그대로 쓴 완성본: 튜닝 슬라이더와 무관하다
        return 'external-'+hashlib.sha256(str(track.get('source')).encode()).hexdigest()[:9]
    normalized = Tune(**settings).model_dump()
    # 지문에는 고른 버튼이 아니라 실제로 쓴 소리를 넣는다(예전 지문과 같은 자리: cleanup)
    normalized.pop('source')
    if track is not None:
        normalized['cleanup'] = tune_source(settings, track)[1]
    if normalized['style'] == 'reference' and normalized['reference'] == 'custom':
        normalized['reference_asset'] = reference_file
    return hashlib.sha256(json.dumps(normalized, sort_keys=True).encode()).hexdigest()[:16]


def analyze(source, cancel=None):
    data = decode(source, cancel=cancel)
    metrics = measure(data)
    if not .4 <= metrics['duration'] <= 900:
        raise ValueError('0.4초 이상 15분 이하의 음원을 사용해 주세요.')
    # Every part of the track contributes; bounded FFT and waveform output.
    bins = np.array_split(np.max(np.abs(data), axis=0), min(700, data.shape[1]))
    waveform = [round(float(np.max(b)), 5) for b in bins]
    f, channel_power = welch(data, fs=48000, nperseg=4096, axis=-1)
    power = channel_power.mean(axis=0)
    boundaries = [20, 80, 250, 500, 2000, 5000, 10000, 20000]
    energies = [float(power[(f >= a) & (f < b)].sum()) for a, b in zip(boundaries, boundaries[1:])]
    total = max(sum(energies), 1e-20)
    shares = [round(e / total * 100, 2) for e in energies]
    spectrum = []
    for a, b in zip(np.geomspace(20, 22000, 101)[:-1], np.geomspace(20, 22000, 101)[1:]):
        values = power[(f >= a) & (f < b)]
        spectrum.append(round(float(10*np.log10(max(float(values.mean()) if len(values) else 0, 1e-12))), 2))
    correlation = 1.
    if np.std(data[0]) > 1e-9 and np.std(data[1]) > 1e-9:
        correlation = float(np.corrcoef(data[:, ::8])[0, 1])
    metrics.update(waveform=waveform, spectrum=spectrum, bands=shares,
                   correlation=round(correlation, 3), clipped_samples=int(np.sum(np.abs(data) >= 1)))
    return metrics


# EQ 슬라이더마다 비교할 대역: (설정 이름, 낮은 Hz, 높은 Hz, 이름, 중심, 조사)
EQ_BANDS = [('bass', 60, 160, '저음의 무게', '100 Hz', '가'), ('mud', 200, 500, '탁한 느낌', '320 Hz', '이'),
            ('mid', 700, 1400, '소리의 중심', '1 kHz', '이'), ('presence', 1800, 3600, '보컬 선명도', '2.6 kHz', '가'),
            ('harsh', 3800, 6200, '날카로운 느낌', '4.8 kHz', '이'), ('air', 7000, 14000, '공기감', '10 kHz', '이')]
_EDGES = np.geomspace(20, 22000, 101)
_CENTERS = np.sqrt(_EDGES[:-1] * _EDGES[1:])


def band_level(metrics, low, high):
    """analyze()의 100칸 스펙트럼에서 한 대역의 평균 세기(dB). 통합 음량(LUFS)을 빼서 곡 크기와 무관하게 비교한다."""
    values = np.asarray(metrics['spectrum'], dtype=float)[(_CENTERS >= low) & (_CENTERS < high)]
    return float(10 * np.log10(np.mean(10 ** (values / 10)))) - float(metrics['lufs'] or 0)


def recommend(metrics, reference=None, reference_name='기준곡'):
    tune = Tune()
    reasons = ['초저역은 25 Hz 아래만 가볍게 정리합니다.']
    if reference and reference.get('spectrum') and metrics.get('spectrum') and metrics.get('lufs') is not None:
        # 기준곡과 같은 음량으로 맞췄을 때 대역별 차이의 절반만(최대 ±3 dB) 따라간다. 1.5 dB 미만 차이는 그대로 둔다.
        changed = False
        for key, low, high, label, center, josa in EQ_BANDS:
            diff = band_level(reference, low, high) - band_level(metrics, low, high)
            if abs(diff) < 1.5:
                continue
            gain = float(np.clip(round(diff) / 2, -3, 3))   # 차이의 절반, 0.5 dB 단위
            if not gain:
                continue
            setattr(tune, key, gain)
            changed = True
            reasons.append(f"{label}({center}){josa} {reference_name}보다 {abs(diff):.1f} dB {'약해' if diff > 0 else '강해'} {gain:+.1f} dB 조정합니다.")
        if not changed:
            reasons.append(f'{reference_name}과 대역 균형이 비슷해 EQ는 그대로 둡니다.')
    else:
        bands = metrics['bands']
        if bands[2] > 22:
            tune.mud = -1.5
            reasons.append('250–500 Hz 에너지가 많아 탁한 느낌을 1.5 dB 줄입니다.')
        if bands[4] > 25:
            tune.harsh = -1
            reasons.append('2–5 kHz가 두드러져 날카로운 느낌을 조금 낮춥니다.')
    if metrics['correlation'] < 0:
        tune.width = 80
        reasons.append('좌우 위상 상관이 낮아 스테레오 폭을 80%로 줄입니다.')
    if metrics['true_peak_db'] > -1:
        reasons.append('최종 마스터링에서 -1 dBTP 이하로 피크를 제한합니다.')
    reasons.append('측정 기반 출발점입니다. 전후를 비교해 들으며 취향에 맞게 조절하세요.')
    return tune.model_dump(), reasons


def filters(tune: Tune, duration):
    chain = ['aresample=48000', 'aformat=channel_layouts=stereo']
    if tune.highpass:
        chain.append(f'highpass=f={tune.highpass}:p=2')
    if tune.lowpass < 22000:
        chain.append(f'lowpass=f={tune.lowpass}:p=2')
    for key, hz, q in [('bass', 100, .7), ('mud', 320, .8), ('mid', 1000, .7),
                       ('presence', 2600, .7), ('harsh', 4800, 1), ('air', 10000, .7)]:
        gain = getattr(tune, key)
        if gain:
            chain.append(f'equalizer=f={hz}:t=q:w={q}:g={gain}')
    if tune.notch_db:
        chain.append(f'equalizer=f={tune.notch_hz}:t=q:w={tune.notch_q}:g={tune.notch_db}')
    if tune.compression:
        chain.append(f'acompressor=threshold=0.125:ratio={1+tune.compression/40}:attack=25:release=180:makeup=1:knee=2.8:link=maximum')
    width = tune.width / 100
    if width != 1:
        a, b = (1+width)/2, (1-width)/2
        chain.append(f'pan=stereo|c0={a}*c0+{b}*c1|c1={b}*c0+{a}*c1')
    if tune.fade_in:
        chain.append(f'afade=t=in:st=0:d={min(tune.fade_in, duration/2)}')
    if tune.fade_out:
        length = min(tune.fade_out, duration/2)
        chain.append(f'afade=t=out:st={duration-length}:d={length}')
    return ','.join(chain) or 'anull'


def tune_audio(source, output, tune, duration, cancel):
    ffmpeg(['-i', str(source), '-vn', '-af', filters(tune, duration), '-ar', '48000',
            '-ac', '2', '-c:a', 'pcm_f32le', str(output)], cancel=cancel)

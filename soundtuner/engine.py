"""사운드 튜너 엔진: Bitwize 복사본의 함수만 불러 쓴다(미리듣기와 완성 파일이 같은 경로)."""
from __future__ import annotations

import math
import os
import sys
import tempfile
from pathlib import Path

from webstudio.bitwize_engine import BITWIZE_ROOT, BITWIZE_VERSION
from webstudio.bitwize_worker import mix_issues

sys.path.insert(0, str(BITWIZE_ROOT))
sys.dont_write_bytecode = True   # Bitwize 복사본 안에 캐시를 만들지 않는다
os.environ.setdefault('NUMBA_CACHE_DIR', str(Path(tempfile.gettempdir()) / 'suno-bitwize-numba' / BITWIZE_VERSION))

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from scipy import signal
from tools.mastering import master_tracks as M
from tools.mixing import mix_tracks as X

# 사용자 프로필의 덮어쓰기 프리셋이 결과를 바꾸지 않게 한다(작업실의 bitwize_engine과 같은 원칙)
M._get_overrides_path = X._get_overrides_path = lambda: None
MASTER = M.refresh_genre_presets()
X._refresh_mix_presets()

PREROLL = 1.0   # 초. 컴프레서·필터가 자리 잡을 시간. 미리듣기에서는 잘라 낸다


def f(key, label, low, high, step, unit, neutral=None, adv=False):
    """key: 'p.'는 다듬기(polish), 'm.'은 마스터링(master) 프리셋 값. neutral: 단계를 껐을 때 값."""
    return dict(key=key, label=label, min=low, max=high, step=step, unit=unit, neutral=neutral, adv=adv)


STEPS = [
    dict(id='low', name='저음', fields=[
        f('p.highpass_cutoff', '울림 자르기', 0, 120, 1, 'Hz', 0),
        f('m.eq_low_gain', '저음 무게', -6, 6, .5, 'dB', 0),
        f('m.eq_low_freq', '저음 위치', 40, 200, 5, 'Hz', adv=True)]),
    dict(id='mud', name='탁함', fields=[
        f('p.mud_cut_db', '탁함 줄이기', -8, 3, .5, 'dB', 0),
        f('p.mud_freq', '위치', 120, 600, 10, 'Hz')]),
    dict(id='presence', name='보컬 선명도', fields=[
        f('p.presence_boost_db', '선명도', -4, 6, .5, 'dB', 0),
        f('p.presence_freq', '위치', 1500, 6000, 100, 'Hz')]),
    dict(id='harsh', name='날카로움', fields=[
        f('m.cut_highmid', '날카로움 줄이기', -6, 3, .5, 'dB', 0),
        f('m.eq_highmid_freq', '위치', 2000, 6000, 100, 'Hz'),
        f('m.eq_highmid_q', '좁기(Q)', .5, 5, .1, '', adv=True)]),
    dict(id='high', name='고음', fields=[
        f('p.high_tame_db', '고음 전체', -6, 4, .5, 'dB', 0),
        f('p.high_tame_freq', '시작 위치', 4000, 14000, 250, 'Hz'),
        f('m.cut_highs', '고음 한 곳', -6, 4, .5, 'dB', 0, True),
        f('m.eq_highs_freq', '한 곳 위치', 5000, 14000, 250, 'Hz', adv=True),
        f('p.lowpass_cutoff', '위쪽 자르기', 6000, 20000, 500, 'Hz', 20000, True)]),
    dict(id='deess', name='치찰음', fields=[
        f('m.deess_threshold', '작동 기준', -50, -10, 1, 'dB'),
        f('m.deess_ratio', '누르는 세기', 1, 10, .5, ':1', 1),
        f('m.deess_freq', '위치', 4000, 10000, 100, 'Hz', adv=True)]),
    dict(id='comp', name='컴프레서', fields=[
        f('p.compress_ratio', '1차 세기', 1, 6, .1, ':1', 1),
        f('p.compress_threshold_db', '1차 기준', -40, 0, 1, 'dB'),
        f('m.compress_ratio', '2차 세기', 1, 6, .1, ':1', 1),
        f('m.compress_threshold', '2차 기준', -40, 0, 1, 'dB'),
        f('m.compress_mix', '섞는 양', 0, 1, .05, '', adv=True),
        f('m.compress_attack', '2차 어택', 1, 100, 1, 'ms', adv=True),
        f('m.compress_release', '2차 릴리즈', 30, 600, 10, 'ms', adv=True)]),
    dict(id='band', name='대역별 컴프', fields=[
        f('m.multiband_low_ratio', '저음 세기', 1, 5, .1, ':1'),
        f('m.multiband_mid_ratio', '중음 세기', 1, 5, .1, ':1'),
        f('m.multiband_high_ratio', '고음 세기', 1, 5, .1, ':1'),
        f('m.multiband_low_threshold', '저음 기준', -40, 0, 1, 'dB', adv=True),
        f('m.multiband_mid_threshold', '중음 기준', -40, 0, 1, 'dB', adv=True),
        f('m.multiband_high_threshold', '고음 기준', -40, 0, 1, 'dB', adv=True)]),
    dict(id='stereo', name='스테레오', fields=[
        f('m.stereo_width', '좌우 넓이', 0, 1.6, .05, '배', 1),
        f('m.stereo_bass_mono_freq', '저음 모으기', 0, 250, 10, 'Hz', 0),
        f('m.midside_high_gain', '고음만 넓히기', -6, 6, .5, 'dB', 0, True),
        f('m.midside_low_gain', '저음만 좁히기', -6, 6, .5, 'dB', 0, True)]),
    dict(id='loud', name='음량·리미터', fixed=True, fields=[
        f('m.target_lufs', '목표 음량', -24, -8, .5, 'LUFS'),
        f('m.ceiling', '피크 한계', -3, -.1, .1, 'dB'),
        f('m.limiter_release_ms', '리미터 릴리즈', 10, 300, 10, 'ms', adv=True)]),
]
FIELDS = {x['key']: x for s in STEPS for x in s['fields']}
SWITCHES = {'deess': 'deess_enabled', 'band': 'multiband_enabled'}   # Bitwize 자체 스위치가 있는 단계


def preset(genre: str) -> dict:
    """장르 프리셋을 화면 값으로. off: 그 장르가 쓰지 않는 단계."""
    if genre not in MASTER:
        raise ValueError('모르는 장르입니다.')
    both = {'p': X._get_full_mix_settings(genre), 'm': {'ceiling': -1.0, **MASTER[genre]}}
    values = {key: float(both[key[0]][key[2:]]) for key in FIELDS}
    return {'values': values, 'off': [step for step, name in SWITCHES.items() if not both['m'][name]]}


def resolve(genre: str, values: dict, off: list) -> tuple[dict, dict]:
    """화면 값 -> (다듬기 설정, 마스터링 설정). 범위를 벗어난 값은 안쪽으로, 끈 단계는 중립값으로."""
    chosen = {**preset(genre)['values']}
    for key, value in values.items():
        spec = FIELDS.get(key)
        if spec is None:
            continue
        value = float(value)
        if not math.isfinite(value):
            raise ValueError('숫자가 아닌 값이 있습니다.')
        chosen[key] = min(max(value, spec['min']), spec['max'])
    for step in STEPS:
        if step['id'] in off and not step.get('fixed'):
            chosen.update({x['key']: x['neutral'] for x in step['fields'] if x['neutral'] is not None})
    p = {**X._get_full_mix_settings(genre)}
    m = {'ceiling': -1.0, **MASTER[genre]}
    for key, value in chosen.items():
        (p if key[0] == 'p' else m)[key[2:]] = value
    for step, name in SWITCHES.items():
        m[name] = 0.0 if step in off else 1.0
    m['output_sample_rate'] = 0.0   # 원본 샘플레이트 유지
    return p, m


def polish(data, rate, p, linear_only=False):
    """mix_track_full의 순서 그대로. 그 함수는 장르 이름만 받아서 값을 바꿀 수 없다."""
    if p.get('noise_reduction', 0) > 0 and not linear_only:
        data = X.reduce_noise(data, rate, strength=p['noise_reduction'])
    if p['highpass_cutoff'] > 0:
        data = X.apply_highpass(data, rate, cutoff=p['highpass_cutoff'])
    if not linear_only:
        data = X._apply_click_removal(data, rate, p, {'clicks_removed': 0, 'clicks_detected': 0}, default_repair='linear')
    if p['mud_cut_db']:
        data = X.apply_eq(data, rate, freq=p['mud_freq'], gain_db=p['mud_cut_db'], q=1.0)
    if p['presence_boost_db']:
        data = X.apply_eq(data, rate, freq=p['presence_freq'], gain_db=p['presence_boost_db'], q=1.5)
    if p['high_tame_db']:
        data = X.apply_high_shelf(data, rate, freq=p['high_tame_freq'], gain_db=p['high_tame_db'])
    if p['compress_ratio'] > 1 and not linear_only:
        data = X.gentle_compress(data, rate, threshold_db=p['compress_threshold_db'], ratio=p['compress_ratio'])
    return X._apply_character_effects(data, rate, p, lowpass=True)


def loudness(data, rate):
    value = pyln.Meter(rate).integrated_loudness(data)
    return float(value) if math.isfinite(value) else None


def peak_db(data, rate):
    return 20 * math.log10(max(float(M.measure_true_peak(data, rate)), 1e-9))


def process(data, rate, genre, values, off, *, target_shift=0.0):
    p, m = resolve(genre, values, off)
    m['target_lufs'] += target_shift
    with tempfile.TemporaryDirectory(prefix='soundtuner-') as folder:
        source, out = Path(folder) / 'in.wav', Path(folder) / 'out.wav'
        sf.write(source, polish(data, rate, p), rate, subtype='DOUBLE')
        if M.master_track(source, out, preset=m, ceiling_db=m['ceiling']).get('skipped'):
            raise ValueError('소리가 거의 없는 구간입니다. 다른 구간을 고르세요.')
        return sf.read(out)[0]


def eq_curve(rate, genre, values, off, points=120):
    """직선 처리(EQ)만 임펄스에 통과시켜 잰 곡선(dB). 별도 수식이 없어 실제 소리와 어긋나지 않는다."""
    p, m = resolve(genre, values, off)
    impulse = np.zeros((rate, 2))
    impulse[0] = 1
    y = polish(impulse, rate, p, linear_only=True)
    if m['eq_low_gain']:
        y = M.apply_low_shelf(y, rate, freq=m['eq_low_freq'], gain_db=m['eq_low_gain'], q=m['eq_low_q'])
    for gain, freq, q in (('cut_highmid', 'eq_highmid_freq', 'eq_highmid_q'), ('cut_highs', 'eq_highs_freq', 'eq_highs_q')):
        if m[gain]:
            y = M.apply_eq(y, rate, m[freq], m[gain], m[q])
    level = 20 * np.log10(np.maximum(np.abs(np.fft.rfft(y[:, 0])), 1e-4))
    return np.round(np.interp(bands(points), np.fft.rfftfreq(rate, 1 / rate), level), 2).tolist()


def bands(points=120):
    return np.geomspace(20, 20000, points)


def spectrum(data, rate, points=120):
    """1/6옥타브쯤으로 묶은 스펙트럼(dB). 음량 차이를 빼서 모양만 비교한다."""
    freq, power = signal.welch(data.mean(axis=1), rate, nperseg=min(8192, len(data)))
    centers, half = bands(points), 2 ** (1 / 12)
    out = []
    for c in centers:
        mask = (freq >= c / half) & (freq <= c * half)
        out.append(power[mask].mean() if mask.any() else np.interp(c, freq, power))
    level = 10 * np.log10(np.maximum(out, 1e-14))
    return np.round(level - (loudness(data, rate) or 0), 1).tolist()


def analyze(data, rate, genre):
    peaks = [round(float(np.max(np.abs(b))), 3) for b in np.array_split(data, min(900, len(data)))]
    return dict(duration=len(data) / rate, rate=rate, lufs=loudness(data, rate), peak=peak_db(data, rate),
                waveform=peaks, issues=issues(data, rate, genre))


# 진단 -> 손볼 값. already_dark·harsh의 고음 값은 Bitwize 프리셋 주석의 권장값, 나머지는 이 도구가 정한 출발점.
ISSUES = {
    'muddy_low_mids': ('탁함', {'p.mud_cut_db': -3.0}, 'mud'),
    'harsh_highmids': ('날카로움', {'p.high_tame_db': -2.0, 'm.cut_highmid': -2.0}, 'harsh'),
    'already_dark': ('어두움', {'p.high_tame_db': 0.0, 'm.cut_highmid': 0.0}, 'high'),
    'sub_rumble': ('초저음 울림', {'p.highpass_cutoff': 40.0}, 'low'),
    'clicks_detected': ('틱 소리', {}, None),
    'elevated_noise_floor': ('배경 잡음', {}, None),
}


def issues(data, rate, genre):
    return [dict(id=i, name=ISSUES[i][0], values=ISSUES[i][1], step=ISSUES[i][2])
            for i in mix_issues(data, rate, genre)['issues'] if i in ISSUES]


def preview(data, rate, full_lufs, genre, values, off, start, length):
    """구간만 처리. 목표 음량을 (구간 - 곡 전체)만큼 옮겨 완성 파일의 같은 자리와 같은 세기로 만든다."""
    begin = int(min(max(start, 0), max(len(data) / rate - length, 0)) * rate)
    lead = min(begin, int(PREROLL * rate))
    piece = data[begin - lead:begin + int(length * rate)]
    here = loudness(piece, rate)
    if here is None or full_lufs is None:
        raise ValueError('소리가 거의 없는 구간입니다. 다른 구간을 고르세요.')
    out = process(piece, rate, genre, values, off, target_shift=here - full_lufs)[lead:]
    before = data[begin:begin + len(out)]
    return begin / rate, before, out

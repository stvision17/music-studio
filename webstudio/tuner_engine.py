"""사운드 튜너 엔진: 소리 처리는 '부드럽게'(soften)만 직접 만들었고 나머지는 Bitwize 복사본의 함수다.

하위 프로세스(webstudio.tuner_worker)와 시험에서만 가져온다. 작업실 서버는 이 모듈을 가져오지 않는다. 미리듣기와 완성 파일이 같은 경로."""
from __future__ import annotations

import math
import os
import sys
import tempfile
from contextlib import contextmanager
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
from scipy.ndimage import uniform_filter1d
from scipy.optimize import lsq_linear
from tools.mastering import album_signature, anchor_selector, coherence
from tools.mastering import master_tracks as M
from tools.mastering.analyze_tracks import analyze_track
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
    dict(id='soft', name='부드럽게', fields=[
        f('p.soften', '부드럽게', 0, 100, 5, '%', 0)]),
    dict(id='high', name='고음', fields=[
        f('p.high_tame_db', '고음 전체', -6, 4, .5, 'dB', 0),
        f('p.high_tame_freq', '시작 위치', 4000, 14000, 250, 'Hz'),
        f('m.cut_highs', '고음 한 곳', -6, 4, .5, 'dB', 0, True),
        f('m.eq_highs_freq', '한 곳 위치', 5000, 14000, 250, 'Hz', adv=True),
        f('p.lowpass_cutoff', '위쪽 자르기', 6000, 20000, 500, 'Hz', 20000, True),
        f('m.tilt_db', '전체 기울기', -.5, .5, .1, 'dB', 0, True)]),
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
STEMS = dict(vocals='보컬', backing_vocals='코러스', drums='드럼', bass='베이스', guitar='기타', keyboard='건반', strings='현악기',
             brass='금관', woodwinds='목관', percussion='타악기', synth='신스', other='그 밖')
FIELDS |= {'s.' + kind: f('s.' + kind, name, -12, 12, .5, 'dB') for kind, name in STEMS.items()}
SWITCHES = {'deess': 'deess_enabled', 'band': 'multiband_enabled'}   # Bitwize 자체 스위치가 있는 단계


def preset(genre: str, stems: bool = False) -> dict:
    """장르 프리셋을 화면 값으로. off: 그 장르가 쓰지 않는 단계. stems: 다듬기를 스템별로 하므로 전체 다듬기 값은 0에서 시작한다."""
    if genre not in MASTER:
        raise ValueError('모르는 장르입니다.')
    both = {'p': {'soften': 25, **X._get_full_mix_settings(genre)}, 'm': {'ceiling': -1.0, 'tilt_db': 0, **MASTER[genre]}}
    values = {key: float(both[key[0]][key[2:]]) for key in FIELDS if key[0] != 's'}
    if stems:
        values |= {key: float(x['neutral']) for key, x in FIELDS.items() if key[0] == 'p' and x['neutral'] is not None and key != 'p.soften'}
        values |= {'s.' + kind: X._setting_float(X._get_stem_settings(kind, genre), 'gain_db', 0.0) for kind in STEMS}
    return {'values': values, 'off': ['soft'] + [step for step, name in SWITCHES.items() if not both['m'][name]]}


def resolve(genre: str, values: dict, off: list, stems: bool = False) -> tuple[dict, dict]:
    """화면 값 -> (다듬기 설정, 마스터링 설정). 범위를 벗어난 값은 안쪽으로, 끈 단계는 중립값으로."""
    chosen = {**preset(genre, stems)['values']}
    for key, value in values.items():
        spec = FIELDS.get(key)
        if spec is None or key[0] == 's':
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
        if key[0] != 's':
            (p if key[0] == 'p' else m)[key[2:]] = value
    for step, name in SWITCHES.items():
        m[name] = 0.0 if step in off else 1.0
    m['output_sample_rate'] = 0.0   # 원본 샘플레이트 유지
    return p, m


def polish(data, rate, p, linear_only=False, stems=False):
    """mix_track_full의 순서 그대로. 그 함수는 장르 이름만 받아서 값을 바꿀 수 없다.

    stems: 잡음·틱·질감은 스템마다 이미 다듬었으므로 화면에서 준 EQ·컴프만 건다."""
    if p.get('noise_reduction', 0) > 0 and not linear_only and not stems:
        data = X.reduce_noise(data, rate, strength=p['noise_reduction'])
    if p['highpass_cutoff'] > 0:
        data = X.apply_highpass(data, rate, cutoff=p['highpass_cutoff'])
    if not linear_only and not stems:
        data = X._apply_click_removal(data, rate, p, {'clicks_removed': 0, 'clicks_detected': 0}, default_repair='linear')
    if p['mud_cut_db']:
        data = X.apply_eq(data, rate, freq=p['mud_freq'], gain_db=p['mud_cut_db'], q=1.0)
    if p['presence_boost_db']:
        data = X.apply_eq(data, rate, freq=p['presence_freq'], gain_db=p['presence_boost_db'], q=1.5)
    if p['high_tame_db']:
        data = X.apply_high_shelf(data, rate, freq=p['high_tame_freq'], gain_db=p['high_tame_db'])
    if p['compress_ratio'] > 1 and not linear_only:
        data = X.gentle_compress(data, rate, threshold_db=p['compress_threshold_db'], ratio=p['compress_ratio'])
    if stems:
        p = {'lowpass_cutoff': p['lowpass_cutoff']}
    return X._apply_character_effects(data, rate, p, lowpass=True)


# ── 스템 ──
def stem_kind(text):
    """파일 이름으로 악기를 고른다(Bitwize와 같은 낱말표, 없으면 우리말 이름)."""
    low = text.lower().replace('_', ' ')
    return next((kind for kind, words in X._STEM_KEYWORDS if any(w.replace('_', ' ') in low for w in words)),
                next((kind for kind, label in STEMS.items() if label in text), 'other'))


def _together(sounds):
    """길이가 조금 다른 소리를 더한다. 짧은 쪽 끝은 무음."""
    total = np.zeros((max(map(len, sounds)), 2))
    for x in sounds:
        total[:len(x)] += x
    return total


def fitted(x, frames):
    """길이를 원본에 맞춘다(자막이 어긋나지 않게)."""
    return _together([x, np.zeros((frames, 2))])[:frames]


def alike(stems, original):
    """합친 스템과 원본이 같은 자리의 같은 소리인지(1이면 같음). 시간이 어긋나거나 빠진 스템이 있으면 낮다."""
    a, b = fitted(stems, len(original))[:, 0], original[:, 0]
    return round(float(np.corrcoef(a, b)[0, 1]), 2) if np.std(a) > 1e-6 and np.std(b) > 1e-6 else None


def rms(x):
    return max(float(np.sqrt(np.mean(x ** 2))), 1e-9)


def loudest(x, rate, seconds=8):
    """가장 큰 구간의 시작 자리(0.5초 간격으로 찾는다)."""
    step = rate // 2
    blocks = [float(np.sum(x[i:i + step] ** 2)) for i in range(0, len(x), step)]
    return int(np.argmax(np.convolve(blocks, np.ones(seconds * 2), 'valid'))) * step if len(blocks) > seconds * 2 else 0


def stem_polish(kind, data, rate, genre, rec):
    settings = X._get_stem_settings(kind, genre, analyzer_rec=rec or None)
    return X.STEM_PROCESSORS[kind](data.copy(), rate, settings, report={'clicks_removed': 0, 'clicks_detected': 0})


def stem_notes(files, genre):
    """곡 전체로 한 번만 재는 것: 스템별 자동 보정값, 비어 있는 스템, 다듬은 뒤의 악기별 세기, 합친 소리의 피크. files: [(악기, 경로)]."""
    advice = dict(muddy_low_mids=('mud_cut_db', -3.0), harsh_highmids=('high_tame_db', -2.0), already_dark=('high_tame_db', 0.0), sub_rumble=('highpass_cutoff', 35))
    if any(kind not in STEMS for kind, _ in files):
        raise ValueError('모르는 악기입니다.')
    recs, silent, power, raw_power, whole = {}, [], {}, [], None
    for kind in STEMS:
        paths = [path for k, path in files if k == kind]
        if not paths:
            continue
        sounds, rate = [], 0
        for path in paths:
            data, rate = read(path, short=True)
            sounds.append(data)
        gate = X.resolve_silence_gate_dbfs(X._get_stem_settings(kind, genre))
        quiet = lambda x: 20 * math.log10(max(float(np.max(np.abs(x))), 1e-9)) < gate
        total = _together(sounds)
        power[kind] = 10 ** ((loudness(total, rate) or -120) / 10)
        raw_power.append(power[kind])
        if quiet(total):
            silent.append(kind)
        else:
            if not quiet(sounds[0]):   # Bitwize는 같은 악기가 여러 파일이면 첫 파일로 진단한다
                recs[kind] = dict(advice[i] for i in mix_issues(sounds[0], rate, genre)['issues'] if i in advice)
            loud = total[loudest(total, rate):][:8 * rate]   # 다듬으면 얼마나 커지고 작아지는지는 가장 큰 8초로 어림한다
            power[kind] *= (rms(stem_polish(kind, loud, rate, genre, recs.get(kind))) / rms(loud)) ** 2
        whole = total if whole is None else _together([whole, total])
    # 악기끼리 겹치는 만큼은 합이 어긋나므로 합친 소리로 맞춘다
    fit = 10 ** ((loudness(whole, rate) or -120) / 10) / sum(raw_power)
    return dict(recs=recs, silent=silent, power={k: v * fit for k, v in power.items()}, peak=float(np.max(np.abs(whole))))


def stem_parts(load, files, genre, notes):
    """악기마다 (이름, 더한 소리, 다듬은 소리)를 하나씩 내놓는다. mix_track_stems와 같은 순서·설정이고, 그 함수처럼 모든 스템을 들고 있지 않는다."""
    for kind in STEMS:
        sounds = [load(path) for k, path in files if k == kind]
        if not sounds:
            continue
        raw, rate = _together([x for x, _ in sounds]), sounds[0][1]
        if kind in notes['silent']:
            yield kind, raw, raw
            continue
        yield kind, raw, stem_polish(kind, raw, rate, genre, notes['recs'].get(kind))


def stem_level(kind, genre, values, notes):
    if kind in notes['silent'] and 's.' + kind not in values:
        return 1.0   # Bitwize는 빈 스템에 크기 설정을 쓰지 않는다
    value = values.get('s.' + kind)
    if value is None:
        value = X._setting_float(X._get_stem_settings(kind, genre), 'gain_db', 0.0)
    return 10 ** (min(max(float(value), -12), 12) / 20)


def stem_mix(parts, genre, values, notes, section=False):
    """(다듬은 스템을 합친 소리, 곡 전체를 그렇게 합쳤을 때의 음량 어림). 피크가 0.95를 넘으면 전체를 줄인다(remix_stems와 같음).

    section: 구간만 처리할 때. 줄이는 크기는 곡 전체 피크로 정해지므로, 그 구간에서 바뀐 비율로 곡 전체의 피크와 음량을 어림한다.
    shortcut: 가장 큰 순간이 구간 밖이면 미리듣기가 완성본과 1dB쯤 다르게 눌릴 수 있다. 정확히 하려면 곡 전체를 먼저 다듬어야 한다."""
    raw = mix = None
    power = 0.0
    for kind, before, after in parts:
        gain = stem_level(kind, genre, values, notes)
        power += notes['power'][kind] * gain ** 2
        after = after * gain
        raw = before if raw is None else _together([raw, before])
        mix = after if mix is None else _together([mix, after])
    peak = float(np.max(np.abs(mix)))
    if section:
        peak *= notes['peak'] / max(float(np.max(np.abs(raw))), 1e-9)
    shrink = min(1, .95 / max(peak, 1e-9))
    return mix * shrink, 10 * math.log10(max(power, 1e-12)) + 20 * math.log10(shrink)


def soften(data, rate, amount):
    """1옥타브 평균보다 솟은 1/6옥타브만 그 순간에 amount(0~1) 비율로, 최대 4dB 깎는다. 2~8kHz 중심, 좌우 같은 양."""
    if amount <= 0:
        return data
    size = 2048 * max(1, round(rate / 48000))
    hop = size // 4
    freq, bands_hz = np.fft.rfftfreq(size, 1 / rate), 700 * 2 ** (np.arange(56) / 12)
    group = np.abs(np.log2(np.maximum(freq, 1) / bands_hz[:, None])) <= 1 / 12
    group = group / group.sum(axis=1, keepdims=True)
    weight = np.interp(np.log(bands_hz), np.log([1000, 2000, 8000, 12000]), [0, 1, 1, 0])[:, None]
    spread = np.column_stack([np.interp(np.log(np.maximum(freq, 1)), np.log(bands_hz), row) for row in np.eye(56)])
    out, block, pad = np.empty_like(data), hop * 1500, hop * 16   # 긴 곡이 메모리를 다 쓰지 않게 나눠서 한다
    for at in range(0, len(data), block):
        begin = max(0, at - pad)
        piece = data[begin:at + block + pad]
        z = signal.stft(piece.T, rate, nperseg=size, noverlap=size - hop)[2]
        power = uniform_filter1d((np.abs(z) ** 2).sum(axis=0), 5, axis=1)
        level = 10 * np.log10(group @ power + 1e-12)
        over = np.maximum(level - uniform_filter1d(level, 13, axis=0, mode='nearest'), 0)
        z *= 10 ** (-(spread @ np.minimum(over * weight * amount, 4)) / 20)
        done = signal.istft(z, rate, nperseg=size, noverlap=size - hop)[1].T[:len(piece)]
        out[at:at + block] = done[at - begin:at - begin + block]
    return out


MAX_SECONDS, MAX_FRAMES = 900, 900 * 96000   # 풀었을 때 약 1.4GB(스테레오). 192kHz는 7분 30초까지


def wide(data):
    if not np.isfinite(data).all():
        raise ValueError('깨진 값이 들어 있는 음원입니다. 다시 내보내 주세요.')
    return np.repeat(data, 2, axis=1) if data.shape[1] == 1 else data[:, :2]


def read(path, short=False):
    """머리글의 길이·채널을 먼저 보고 푼다(작은 압축 파일이 메모리를 다 쓰지 않게)."""
    with sf.SoundFile(path) as audio:
        rate = audio.samplerate
        if not 44100 <= rate <= 192000 or audio.channels > 2:   # 44.1kHz 미만은 고음 EQ 자리가 없다
            raise ValueError('44.1~192kHz 모노·스테레오 음원을 써 주세요.')
        if audio.frames > MAX_SECONDS * rate or not short and audio.frames < rate:
            raise ValueError('1초 이상 15분 이하의 음원을 써 주세요.')
        if audio.frames > MAX_FRAMES:
            raise ValueError('음원이 너무 큽니다. 96kHz 이하로 바꿔서 열어 주세요.')
        return wide(audio.read(always_2d=True)), rate


def loudness(data, rate):
    value = pyln.Meter(rate).integrated_loudness(data)
    return float(value) if math.isfinite(value) else None


def peak_db(data, rate):
    return 20 * math.log10(max(float(M.measure_true_peak(data, rate)), 1e-9))


@contextmanager
def watch(lead, mix):
    """누르는 단계(컴프·대역별·치찰음)가 받은 소리의 크기를 기준과 견줘 적는다. 소리는 바꾸지 않는다.

    기준은 그 순간의 크기와 비교하므로 스펙트럼만 보고는 알 수 없다. 앞뒤 순서를 다시 만들지 않고 Bitwize 함수가
    실제로 받은 입력을 잰다. 다이내믹이 목표를 넘으면 마스터링이 컴프를 다시 걸므로 마지막 것만 남긴다."""
    seen, kept = {}, {(module, name): getattr(module, name) for module, name in
                      ((X, 'gentle_compress'), (M, 'gentle_compress'), (M, 'apply_multiband_compress'), (M, 'apply_deesser'))}
    split = []   # 대역별 컴프 안에서 차례로 불릴 (이름, 아래 끝, 위 끝)

    def note(step, name, low, high, data, rate, threshold, ratio, attack, release, mix=1.0):
        data = data.reshape(len(data), -1)
        envelopes = [X._envelope_follower(np.abs(channel), X._time_constant_coeff(rate, attack), X._time_constant_coeff(rate, release))[int(lead * rate):]
                     for channel in np.ascontiguousarray(data.T)]
        found = seen.setdefault((step, name), dict(step=step, name=name, low=low, high=high, threshold=threshold, levels=[]))
        found['levels'] += [20 * np.log10(np.maximum(x[::16], 1e-6)) for x in envelopes]
        found['ratio'], found['mix'] = ratio, mix

    def single(module, name):
        def compress(data, rate, threshold_db=-15.0, ratio=2.5, attack_ms=10.0, release_ms=100.0):
            if split:
                part = split.pop(0)
                split.append(part)
                note('band', *part, data, rate, threshold_db, ratio, attack_ms, release_ms, mix)
            elif ratio > 1:
                seen.pop(('comp', name), None)
                note('comp', name, 20, 20000, data, rate, threshold_db, ratio, attack_ms, release_ms, mix if module is M else 1.0)
            return kept[module, 'gentle_compress'](data, rate, threshold_db=threshold_db, ratio=ratio, attack_ms=attack_ms, release_ms=release_ms)
        return compress

    def multiband(data, rate, **s):
        for name in ('저음', '중음', '고음'):
            seen.pop(('band', name), None)
        edges = 20, s['low_crossover'], s['high_crossover'], 20000
        split[:] = [(name, edges[i], edges[i + 1]) for i, (name, key) in enumerate((('저음', 'low'), ('중음', 'mid'), ('고음', 'high'))) if s[key + '_ratio'] > 1]
        try:
            return kept[M, 'apply_multiband_compress'](data, rate, **s)
        finally:
            split.clear()

    def deess(data, rate, freq=6500.0, bandwidth=4000.0, threshold_db=-20.0, ratio=4.0):
        low, high = max(20, freq - bandwidth / 2), min(rate / 2 - 1, freq + bandwidth / 2)
        if ratio > 1 and low < high < rate / 2:   # apply_deesser와 같은 대역·속도
            note('deess', '치찰음', low, high, signal.lfilter(*signal.butter(2, [low / (rate / 2), high / (rate / 2)], btype='band'), data, axis=0), rate, threshold_db, ratio, 1, 20)
        return kept[M, 'apply_deesser'](data, rate, freq=freq, bandwidth=bandwidth, threshold_db=threshold_db, ratio=ratio)

    limits = []
    X.gentle_compress, M.gentle_compress = single(X, '1차'), single(M, '2차')
    M.apply_multiband_compress, M.apply_deesser = multiband, deess
    try:
        yield limits
    finally:
        for (module, name), original in kept.items():
            setattr(module, name, original)
    for x in seen.values():
        level = np.stack(x.pop('levels'))   # (좌우, 시간)
        over = np.maximum(level - x['threshold'], 0)
        gain = 10 ** (-over * (1 - 1 / x.pop('ratio')) / 20)
        cut = -20 * np.log10(1 - x['mix'] + x.pop('mix') * gain)
        quiet, loud = np.percentile(level, [10, 99])
        limits.append(dict(x, quiet=round(float(quiet), 1), loud=round(float(loud), 1), over=round(float((over > 0).mean() * 100)),
                           cut=round(float(cut[over > 0].mean()), 1) if over.any() else 0.0,
                           when=[round(float(part.max()), 1) for part in np.array_split(cut.max(axis=0), 120)]))   # 구간을 120칸으로 나눈 가장 많이 누른 dB


def process(data, rate, genre, values, off, *, target_shift=0.0, stems=False):
    """(완성된 소리, 부드럽게 직전, 부드럽게 직후)."""
    p, m = resolve(genre, values, off, stems)
    m['target_lufs'] += target_shift
    polished = polish(data, rate, p, stems=stems)
    soft = soften(polished, rate, p['soften'] / 100)
    with tempfile.TemporaryDirectory(prefix='suno-tuner-') as folder:
        source, out = Path(folder) / 'in.wav', Path(folder) / 'out.wav'
        sf.write(source, soft, rate, subtype='DOUBLE')
        if M.master_track(source, out, preset=m, ceiling_db=m['ceiling'], tilt_db=m.pop('tilt_db')).get('skipped'):
            raise ValueError('소리가 거의 없는 구간입니다. 다른 구간을 고르세요.')
        return sf.read(out)[0], polished, soft


def eq_curve(rate, genre, values, off, stems=False, points=120):
    """직선 처리(EQ)만 임펄스에 통과시켜 잰 곡선(dB). 별도 수식이 없어 실제 소리와 어긋나지 않는다."""
    p, m = resolve(genre, values, off, stems)
    impulse = np.zeros((rate, 2))
    impulse[0] = 1
    y = polish(impulse, rate, p, linear_only=True, stems=stems)
    if m['eq_low_gain']:
        y = M.apply_low_shelf(y, rate, freq=m['eq_low_freq'], gain_db=m['eq_low_gain'], q=m['eq_low_q'])
    for gain, freq, q in (('cut_highmid', 'eq_highmid_freq', 'eq_highmid_q'), ('cut_highs', 'eq_highs_freq', 'eq_highs_q')):
        if m[gain]:
            y = M.apply_eq(y, rate, m[freq], m[gain], m[q])
    y = M.apply_tilt_eq(y, rate, m['tilt_db'])
    level = 20 * np.log10(np.maximum(np.abs(np.fft.rfft(y[:, 0])), 1e-4))
    return np.round(np.interp(bands(points), np.fft.rfftfreq(rate, 1 / rate), level), 2).tolist()


def bands(points=120):
    return np.geomspace(20, 20000, points)


def spectrum(data, rate, points=120):
    """1/6옥타브쯤으로 묶은 스펙트럼(dB). 음량 차이를 빼서 모양만 비교한다."""
    # 음량(LUFS)처럼 좌우를 따로 재서 더한다. 모노로 합쳐 재면 좌우 넓이만 바꿔도 모든 높이가 달라진 것처럼 보인다
    freq, power = signal.welch(data, rate, nperseg=min(8192, len(data)), axis=0)
    power = power.mean(axis=1)
    centers, half = bands(points), 2 ** (1 / 12)
    out = []
    for c in centers:
        mask = (freq >= c / half) & (freq <= c * half)
        out.append(power[mask].mean() if mask.any() else np.interp(c, freq, power))
    level = 10 * np.log10(np.maximum(out, 1e-14))
    return np.round(level - (loudness(data, rate) or 0), 1).tolist()


def stereo(data, rate):
    """위상(좌우 닮음: 같으면 1, 반대면 -1), 120Hz 아래의 위상, 한 스피커로 합칠 때 줄어드는 크기(dB)."""
    def likeness(x):
        power = float((x[:, 0] ** 2).sum() * (x[:, 1] ** 2).sum()) ** .5
        return round(float((x[:, 0] * x[:, 1]).sum()) / power, 2) if power > 1e-9 else None
    both = float((data ** 2).sum()) * 2
    mono = float((data.sum(axis=1) ** 2).sum())
    low = signal.sosfilt(signal.butter(4, 120, 'lowpass', fs=rate, output='sos'), data, axis=0)
    return dict(phase=likeness(data), low_phase=likeness(low),
                mono=round(10 * math.log10(max(mono / both, 1e-6)), 1) if both > 1e-9 else None)


def measure(data, rate):
    """곡 전체 계측. lra: 조용한 곳과 큰 곳의 차이, plr: 피크와 평균 음량의 차이(클수록 덜 눌린 소리)."""
    lufs, peak = loudness(data, rate), peak_db(data, rate)
    out = dict(lufs=lufs, peak=peak, short=None, lra=None, plr=None if lufs is None else peak - lufs, **stereo(data, rate))
    if len(data) > 3 * rate and lufs is not None:
        meter = pyln.Meter(rate)
        spread = float(meter.loudness_range(data))   # 이 함수가 3초 음량들을 meter에 남긴다
        out.update(short=float(max(meter.blockwise_loudness)), lra=spread if math.isfinite(spread) else None)
    return out


def hum(data, rate):
    """전원 잡음(50·60Hz와 그 배음)이 이웃 주파수보다 몇 dB 솟아 있는지. 베이스 음과 달리 내내 있어야 하므로 가장 약한 순간들을 본다."""
    freq, _, power = signal.spectrogram(data.mean(axis=1), rate, nperseg=2 * rate, noverlap=0)
    power = power[:, power.sum(axis=0) > 1e-12]
    if power.shape[1] < 3:
        return 0.0
    floor = np.percentile(power, 10, axis=1)
    def stands(f):
        gap = np.abs(freq - f)
        near, side, away = gap <= .5, (gap > .5) & (gap <= 1.5), (gap >= 2) & (gap <= 6)
        if floor[near].max() < floor[side].max():   # 봉우리가 바로 옆에 있으면 전원 잡음이 아니라 낮은 솔(49Hz) 같은 음이다
            return 0.0
        return float(np.percentile(10 * np.log10((power[near].max(axis=0) + 1e-20) / (np.median(power[away], axis=0) + 1e-20)), 10))
    return max(min(stands(f), max(stands(2 * f), stands(3 * f))) for f in (50, 60))


def clipped(data):
    """0.99 이상이 3개 넘게 이어진 자리 수(Bitwize 검사와 같은 기준)."""
    over = np.concatenate([[0], np.any(np.abs(data) >= .99, axis=1).astype(np.int8), [0]])
    edge = np.diff(over)
    return int(np.sum(np.flatnonzero(edge == -1) - np.flatnonzero(edge == 1) >= 3))


def health(data, rate, m, ceiling=-1.0):
    """내보내도 되는지 보는 검사. values·step이 있으면 '진단대로 맞추기'가 그 값을 쓴다."""
    dc, clips, buzz = float(np.max(np.abs(data.mean(axis=0)))), clipped(data), hum(data, rate)
    ends = [20 * math.log10(max(float(np.max(np.abs(x))), 1e-6)) for x in (data[:2], data[-2:])]   # 0에서 시작·끝나지 않으면 틱 소리가 난다
    low, mono = m['low_phase'], m['mono']
    flipped = low is not None and low <= -.5   # 거의 반대 위상이면 모을 때 서로 지워져 나아지지 않는다
    row = lambda id, name, ok, value, advice, values=None, step=None: dict(
        id=id, name=name, ok=bool(ok), value=value, advice=advice, values=values or {}, step=step)
    return [
        row('clip', '찌그러짐', not clips, f'{clips}곳', '원본에서 이미 잘린 소리는 되살릴 수 없습니다. Suno에서 다시 받거나 다른 버전을 쓰세요.'),
        row('peak', '피크 여유', m['peak'] <= ceiling + .1, f"{m['peak']:.1f} dB", '압축(MP3·스트리밍)하면 찌그러질 수 있습니다. 완성 파일은 ‘음량·리미터’의 피크 한계가 막아 줍니다.'),
        row('low', '저음 위상', low is None or low >= .5, '–' if low is None else f'{low:+.2f}', 
            '한쪽 채널의 위상이 뒤집힌 것 같습니다. 가운데로 모으면 저음이 사라지니 원본을 고치세요.' if flipped else '저음이 좌우로 어긋나 작은 스피커에서 약해집니다. 저음을 가운데로 모으세요.',
            None if flipped else {'m.stereo_bass_mono_freq': 120.0}, 'stereo'),
        row('mono', '모노로 합치기', mono is None or mono >= -3, '–' if mono is None else f'{mono:+.1f} dB', '한 스피커로 합치면 많이 작아집니다. 좌우 넓이를 줄이고 ‘한 스피커’로 들어 보세요.', None, 'stereo'),
        row('hum', '전원 잡음', buzz < 12, f'{max(buzz, 0):.0f} dB', '50·60Hz 윙 소리가 곡 내내 깔려 있습니다. 조용한 구간에서 확인하세요.'),
        row('dc', '파형 치우침', dc < .002, f'{dc:.4f}', '파형이 한쪽으로 치우쳐 있습니다. 울림 자르기를 켜면 없어집니다.', {'p.highpass_cutoff': 30.0}, 'low'),
        row('edge', '시작과 끝', max(ends) < -40, f'{ends[0]:.0f} / {ends[1]:.0f} dB', '소리가 잘린 채로 시작하거나 끝나서 ‘틱’ 할 수 있습니다. 앞뒤를 들어 보세요.'),
    ]


def analyze(data, rate, genre):
    peaks = [round(float(np.max(np.abs(b))), 3) for b in np.array_split(data, min(900, len(data)))]
    m = measure(data, rate)
    checks = health(data, rate, m)
    found = issues(data, rate, genre) + [c for c in checks if not c['ok'] and c['values']]
    return dict(duration=len(data) / rate, rate=rate, lufs=m['lufs'], peak=m['peak'], waveform=peaks,
                issues=found, measure=m, checks=checks)


# ── 기준곡 ──
MATCH = ('m.eq_low_gain', 'p.mud_cut_db', 'p.presence_boost_db', 'm.cut_highmid', 'p.high_tame_db')


def match(mine, wanted, rate, genre, values, off, amount=.6, stems=False):
    """기준곡의 톤에 가까워지는 EQ 값. 좁은 봉우리는 그 곡의 음이므로 넓게 평균 낸 차이만, amount만큼만 따라간다."""
    steps = {s['id'] for s in STEPS for x in s['fields'] if x['key'] in MATCH}
    off = [x for x in off if x not in steps]
    curve = lambda **one: np.array(eq_curve(rate, genre, {**values, **dict.fromkeys(MATCH, 0), **one}, off, stems))
    flat = curve()
    columns = np.column_stack([(curve(**{key: 3}) - flat) / 3 for key in MATCH] + [np.ones(len(flat))])
    gap = uniform_filter1d(np.array(wanted) - np.array(mine), 9, mode='nearest') - flat
    use = (bands() > 50) & (bands() < 14000)
    # 마지막 5줄은 서로 반대로 크게 움직이는 답(이웃한 두 EQ가 +6, -6)을 피하게 한다
    A = np.vstack([columns[use], np.hstack([np.eye(len(MATCH)) * 1.5, np.zeros((len(MATCH), 1))])])
    y = np.concatenate([gap[use], np.zeros(len(MATCH))])
    low = [max(FIELDS[k]['min'], -6) for k in MATCH] + [-60]
    high = [min(FIELDS[k]['max'], 6) for k in MATCH] + [60]
    found = lsq_linear(A, y, (low, high)).x
    return {k: round(float(v) * amount * 2) / 2 for k, v in zip(MATCH, found)}, off


# ── 여러 곡 ── 기준곡 고르기·차이 판정·보정 계획은 Bitwize의 앨범 맞추기 함수 그대로
def signature(path):
    found = analyze_track(path)
    keep = ('lufs', 'peak_db', 'stl_95', 'short_term_range', 'low_rms', 'vocal_rms')
    plain = lambda v: None if v is None or not math.isfinite(v) else float(v)
    return {**{k: plain(found.get(k)) for k in keep}, 'band_energy': {k: float(v) for k, v in found['band_energy'].items()}}


def album(songs, anchor=None):
    """songs: signature 결과들(순서대로). anchor: 기준으로 삼을 순번(0부터), 없으면 가장 무난한 곡을 고른다."""
    if len(songs) < 2:
        raise ValueError('두 곡 이상 골라 주세요.')
    if any(s['lufs'] is None for s in songs):
        raise ValueError('소리가 거의 없는 곡이 있습니다. 빼고 다시 해 주세요.')
    named = [dict(s, filename=str(i)) for i, s in enumerate(songs)]
    chosen = anchor_selector.select_anchor(named, {}, None if anchor is None else anchor + 1)['selected_index'] or 1
    deltas = album_signature.compute_anchor_deltas(named, chosen)
    for d in deltas:   # Bitwize는 같은 음량으로 만든 곡끼리 견준다. 음량이 다른 곡은 그만큼 빼야 작기만 한 곡을 음색이 다르다고 하지 않는다
        for key in ('delta_low_rms', 'delta_vocal_rms'):
            if d[key] is not None:
                d[key] -= d['delta_lufs']
    limits = coherence.load_tolerances(None)
    plan = coherence.build_correction_plan(coherence.classify_outliers(deltas, named, limits, chosen), named, chosen, limits['coherence_tilt_max_db'])
    todo = {c['index'] - 1: c for c in plan['corrections'] if c['correctable']}
    round_ = lambda v: None if v is None else round(v, 1)
    return dict(anchor=chosen - 1, rows=[dict(
        lufs=round_(s['lufs']), d_lufs=round_(d['delta_lufs']), d_low=round_(d['delta_low_rms']), d_vocal=round_(d['delta_vocal_rms']),
        target=None if i not in todo else round(plan['anchor_lufs'], 2), tilt=round(todo[i].get('corrected_tilt_db', 0), 2) if i in todo else 0,
    ) for i, (s, d) in enumerate(zip(songs, deltas))])


# ── 재생 예측 ── 확인: 2026-12-29. Spotify는 공식 도움말, 나머지는 회사가 발표하지 않은 알려진 값
PLATFORMS = [
    dict(name='Spotify 보통', target=-14, up='headroom', official=True),
    dict(name='Spotify 크게', target=-11, up='limiter', official=True),
    dict(name='Spotify 조용히', target=-19, up='headroom', official=True),
    dict(name='YouTube', target=-14, up=None, official=False),
    dict(name='Apple Music', target=-16, up=None, official=False),
]


def playback(m):
    """스트리밍이 음량을 맞추려고 바꾸는 크기(dB)와 그 뒤의 피크."""
    if m['lufs'] is None:
        return []
    out = []
    for p in PLATFORMS:
        gain = p['target'] - m['lufs']
        limited = False
        if gain > 0 and p['up'] == 'headroom':       # 피크가 -1dB를 넘지 않는 만큼만 키운다
            gain = max(0.0, min(gain, -1 - m['peak']))
        elif gain > 0 and p['up'] == 'limiter':      # 다 키우고 넘친 피크를 누른다
            limited = m['peak'] + gain > -1
        elif gain > 0:
            gain = 0.0
        out.append(dict(name=p['name'], target=p['target'], official=p['official'], gain=round(gain, 1), limited=limited,
                        lufs=round(m['lufs'] + gain, 1), peak=round(min(m['peak'] + gain, -1) if limited else m['peak'] + gain, 1)))
    return out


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


def section(path, start, length, exact=False):
    """파일에서 그 구간과 앞 여유분만 읽는다: (소리, 앞 여유 길이, 샘플레이트, 시작 초). exact: 파일이 짧아도 시작을 당기지 않는다(스템은 원본과 같은 자리)."""
    with sf.SoundFile(path) as audio:
        rate = audio.samplerate
        begin = min(round((start if exact else min(max(start, 0), max(audio.frames / rate - length, 0))) * rate), audio.frames)
        lead = min(begin, int(PREROLL * rate))
        audio.seek(begin - lead)
        return wide(audio.read(lead + int(length * rate), always_2d=True)), lead, rate, begin / rate


def preview(piece, lead, rate, full_lufs, genre, values, off, mix=None):
    """(원본, 튜닝, 깎인 소리, 누르는 단계의 기준과 크기). 구간만 처리. 목표 음량을 (구간 - 곡 전체)만큼 옮겨 완성 파일의 같은 자리와 같은 세기로 만든다.
    mix: 스템을 다듬어 합친 같은 구간. 있으면 원본 대신 이것을 튜닝하고, full_lufs도 스템을 합친 곡 전체의 음량이다."""
    stems = mix is not None
    used = fitted(mix, len(piece)) if stems else piece
    here = loudness(used, rate)
    if here is None or full_lufs is None:
        raise ValueError('소리가 거의 없는 구간입니다. 다른 구간을 고르세요.')
    with watch(lead / rate, resolve(genre, values, off, stems)[1].get('compress_mix', 1.0)) as limits:
        out, polished, soft = (x[lead:] for x in process(used, rate, genre, values, off, target_shift=here - full_lufs, stems=stems))
    # 마스터링이 키운 만큼 같이 키워야 튜닝 소리에서 빠진 크기 그대로 들린다
    cut = (polished - soft) * 10 ** (((loudness(out, rate) or 0) - (loudness(soft, rate) or 0)) / 20)
    return piece[lead:lead + len(out)], out, cut, limits

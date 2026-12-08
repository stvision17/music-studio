"""bitwize 후보의 비교 구간 고르기와 9대역 값.

같은 음량으로 맞춘 원본(candidate-original.wav)과 결과(candidate.wav)를 3초 창(1초 이동)으로 나눠
대역별 RMS(dBFS)를 구하고, 대역 차이가 가장 큰 곳 3곳(서로 6초 이상 떨어짐)을 고른다.
위화감 여부는 판단하지 않는다. 화면이 "변화가 가장 큰 곳"으로 보여 줄 뿐이다.
"""
from __future__ import annotations

from math import gcd
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import butter, resample_poly, sosfilt

BANDS: list[tuple[int, int]] = [(20, 60), (60, 120), (120, 250), (250, 500), (500, 1000),
                                (1000, 2000), (2000, 4000), (4000, 8000), (8000, 16000)]
WINDOW = 3.0          # 초
HOP = 1.0             # 초
COUNT = 3
MIN_GAP = 6.0         # 고른 구간끼리 최소 간격(초)
SILENCE_DB = 20.0     # 곡 전체 RMS보다 이만큼 이상 작은 원본 창은 뺀다
QUIET_BAND_DB = 30.0  # 창 안에서 원본의 가장 큰 대역보다 이만큼 넘게 작은 대역은 점수에서 뺀다
MIN_DELTA = 0.5       # 이보다 덜 바뀐 창(dB)은 고르지 않는다. 바뀐 게 없으면 구간도 없다
FLOOR = 1e-12         # log(0) 방지 (-120 dB)


def _mono(path: Path) -> tuple[np.ndarray, int]:
    data, sr = sf.read(str(path), dtype='float32', always_2d=True)
    return data.mean(axis=1), sr


def _db(power: np.ndarray) -> np.ndarray:
    return 10 * np.log10(np.maximum(power, FLOOR))


def _round(values) -> list[float]:
    return [round(float(v), 1) for v in values]


def _band_power(x: np.ndarray, sr: int, starts: np.ndarray, width: int) -> tuple[np.ndarray, np.ndarray]:
    """대역마다 필터를 한 번 걸고 누적합으로 창 평균 제곱을 구한다. (whole[9], windows[n,9])"""
    whole = np.empty(len(BANDS))
    windows = np.empty((starts.size, len(BANDS)))
    nyquist = sr / 2
    for i, (lo, hi) in enumerate(BANDS):
        top = min(hi, nyquist * .95)
        if lo >= top:                                   # 표본 주파수가 낮아 대역이 없다
            whole[i] = 0.0
            windows[:, i] = 0.0
            continue
        y = sosfilt(butter(4, (lo, top), 'band', fs=sr, output='sos'), x).astype(np.float64)
        sq = y * y
        whole[i] = sq.mean() if sq.size else 0.0
        if starts.size:
            cs = np.concatenate(([0.0], np.cumsum(sq)))
            windows[:, i] = (cs[starts + width] - cs[starts]) / width
    return whole, windows


def listen_report(original: Path, result: Path) -> dict:
    a, sr = _mono(Path(original))
    b, sr_b = _mono(Path(result))
    if sr_b != sr:                                      # 보통은 둘 다 48 kHz다
        g = gcd(sr, sr_b)
        b = resample_poly(b, sr // g, sr_b // g).astype(np.float32)
    n = min(a.size, b.size)
    a, b = a[:n], b[:n]
    width, hop = int(round(WINDOW * sr)), int(round(HOP * sr))
    starts = np.arange(0, n - width + 1, hop, dtype=np.int64) if n >= width else np.zeros(0, dtype=np.int64)

    whole_a, win_a = _band_power(a, sr, starts, width)
    whole_b, win_b = _band_power(b, sr, starts, width)
    report = {'bands': [list(band) for band in BANDS],
              'whole': {'original': _round(_db(whole_a)), 'result': _round(_db(whole_b))},
              'passages': []}
    if not starts.size:
        return report

    # 무음 창 빼기: 원본 광대역 창 RMS가 곡 전체 RMS보다 20 dB 이상 작으면 제외
    sq = a.astype(np.float64) ** 2
    cs = np.concatenate(([0.0], np.cumsum(sq)))
    loud = _db((cs[starts + width] - cs[starts]) / width) > _db(np.array(sq.mean()))[()] - SILENCE_DB

    da, db = _db(win_a), _db(win_b)
    diff = db - da
    # 거의 빈 대역은 조금만 바뀌어도 dB가 크게 흔들린다. 원본에서 그 창의 가장 큰 대역보다
    # 30 dB 넘게 작은 대역은 점수에서 뺀다. 남는 대역이 없으면 그 창은 고르지 않는다.
    audible = da >= da.max(axis=1, keepdims=True) - QUIET_BAND_DB
    masked = np.where(audible, np.abs(diff), -1.0)
    best = masked.argmax(axis=1)
    score = masked[np.arange(starts.size), best]
    loud &= audible.any(axis=1)
    # 세 구간이 되도록 서로 다른 대역(저음·보컬·고음 등)을 가리키게 고른다. 1번은 점수가 가장 큰 창이다.
    # 다음 구간은 아직 안 쓴 대역이 가장 크게 바뀐 창 중 점수가 가장 큰 것이고, 그런 창이 없을 때만 대역에 상관없이 고른다.
    order = [int(k) for k in np.argsort(-score, kind='stable') if loud[k] and score[k] >= MIN_DELTA]
    chosen: list[int] = []
    while len(chosen) < COUNT:
        free = [k for k in order if all(abs(int(starts[k]) - int(starts[j])) >= MIN_GAP * sr for j in chosen)]
        if not free:
            break
        used = {int(best[j]) for j in chosen}
        chosen.append(next((k for k in free if int(best[k]) not in used), free[0]))
    report['passages'] = [{'start': round(float(starts[k]) / sr, 2),
                           'band': list(BANDS[best[k]]),
                           'delta': round(float(diff[k, best[k]]), 1),
                           'original': _round(da[k]), 'result': _round(db[k])} for k in chosen]
    return report

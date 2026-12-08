"""Isolated, cancellable Deshimmer processing. No web UI, optimizer or downloads."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from scipy.io import wavfile


def repair(data, mode, rate=48000):
    vendor = Path(__file__).resolve().parents[1]/'vendor'/'deshimmer-upstream'/'src'
    sys.path.insert(0, str(vendor))
    from deshimmer.core import Params, process_stft
    # Keep musical pitch, timing and stereo intact. These are deliberately
    # narrower/milder than upstream's general restoration defaults.
    wet, denoise, deres, cap = {
        'gentle': (.40, .12, .15, 4.),
        'normal': (.65, .22, .30, 6.),
        'strong': (.85, .35, .45, 8.),
    }[mode]
    params = Params(enhance=False, tonal_repair=0., start_hz=4000, end_hz=11000,
                    mix=wet, denoise=denoise, dn_start_hz=4000, dn_end_hz=14000,
                    dn_floor_db=-8, deres=deres, deq_start_hz=4000, deq_end_hz=12000,
                    deq_max_att_db=cap, total_att_cap_db=cap,
                    magnitude_inpaint=False, deq_inpaint=False,
                    noise_resynth=0., phase_blur=0., swish_repair=0., hf_resynth=False)
    # Fixed chunks bound STFT memory. Three seconds of context warm stateful
    # detectors; overlapping 200 ms output windows prevent chunk-edge clicks.
    n = len(data)
    result = np.zeros_like(data)
    weights = np.zeros(n, dtype=np.float32)
    step, context, overlap = rate*20, rate*3, rate//10
    # Align all frames to the same global STFT grid.
    step = (step//params.hop)*params.hop
    for start in range(0, n, step):
        lo, hi = max(0, start-overlap), min(n, start+step+overlap)
        ctx0 = (max(0, lo-context)//params.hop)*params.hop
        ctx1 = min(n, hi+context)
        wet_data = np.asarray(process_stft(data[ctx0:ctx1], rate, params), dtype=np.float32)
        wet_data = wet_data.reshape(-1, data.shape[1])[lo-ctx0:hi-ctx0]
        weight = np.ones(hi-lo, dtype=np.float32)
        if lo:
            size = min(2*overlap, len(weight))
            weight[:size] = np.linspace(0, 1, size)
        if hi < n:
            size = min(2*overlap, len(weight))
            weight[-size:] = np.linspace(1, 0, size)
        result[lo:hi] += wet_data*weight[:, None]
        weights[lo:hi] += weight
    return (result/np.maximum(weights[:, None], 1e-12)).astype(np.float32)


def main():
    job = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    rate, data = wavfile.read(job['input'])
    output = repair(data, job['mode'], rate)
    if output.shape != data.shape or not np.isfinite(output).all():
        raise RuntimeError('Invalid repair output')
    wavfile.write(job['output'], rate, output)


if __name__ == '__main__':
    main()

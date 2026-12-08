"""WORLD pitch detection with continuous Rubber Band waveform correction."""
import json
import shutil
import uuid
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.ndimage import gaussian_filter1d

from . import media
from .project import safe_name

RATE = 48000


def target_pitch(f0, key=0, scale='chromatic', strength=.65):
    voiced = f0 > 0
    midi = 69 + 12*np.log2(np.maximum(f0, 1)/440)
    steps = {'chromatic': range(12), 'major': [0, 2, 4, 5, 7, 9, 11],
             'minor': [0, 2, 3, 5, 7, 8, 10]}[scale]
    notes = np.array([n for n in range(12, 121) if (n-key) % 12 in steps])
    nearest = notes[np.argmin(abs(midi[:, None]-notes), axis=1)]
    correction = np.clip(nearest-midi, -2, 2)*strength
    if strength < 1:
        weights = gaussian_filter1d(voiced.astype(float), 3)
        correction = gaussian_filter1d(correction*voiced, 3)/np.maximum(weights, .001)
    return np.where(voiced, 440*2**((midi+correction-69)/12), 0)


def correct(vocal, *, key=0, scale='chromatic', strength=.65, progress=lambda p: None, cancel=None):
    import pyworld as pw
    if cancel and cancel.is_set(): raise media.Cancelled()
    if strength == 0: return vocal.copy()
    if not vocal.size or not np.isfinite(vocal).all(): raise ValueError('유효한 보컬 음원이 필요합니다.')
    mono = vocal.mean(axis=0).astype(np.float64)
    # Chunk only detection, never synthesis. Independent vocoder chunks and
    # dry/wet voiced-mask blending can create phase cancellations and buzzing.
    all_times, all_f0 = [], []
    step, overlap = RATE*8, RATE//5
    for start in range(0, len(mono), step):
        if cancel and cancel.is_set(): raise media.Cancelled()
        left, right = max(0, start-overlap), min(len(mono), start+step+overlap)
        x = np.ascontiguousarray(mono[left:right])
        if len(x) < RATE//10 or np.max(abs(x)) < 1e-6:
            times = np.arange(0, len(x)/RATE, .005)
            f0 = np.zeros(len(times))
        else:
            f0, times = pw.dio(x, RATE, f0_floor=60, f0_ceil=1000)
            f0 = pw.stonemask(x, f0, times, RATE)
        times += left/RATE
        keep = (times >= start/RATE) & (times < min(start+step, len(mono))/RATE)
        all_times.extend(times[keep]); all_f0.extend(f0[keep])
        progress(.4*right/len(mono))
    f0, times = np.array(all_f0), np.array(all_times)
    if not np.any(f0):
        raise ValueError('보정할 보컬 음정을 찾지 못했습니다. 보컬 파일을 확인하거나 보정 없음을 선택하세요.')
    if cancel and cancel.is_set(): raise media.Cancelled()
    tuned = target_pitch(f0, key, scale, strength)
    shift = np.zeros(len(f0))
    voiced = f0 > 0
    shift[voiced] = 12*np.log2(tuned[voiced]/f0[voiced])
    # Avoid rapid pitch-command flutter, including voiced/unvoiced boundaries.
    shift = gaussian_filter1d(shift, 6 if strength < 1 else 2)
    command_times = np.arange(0, len(mono)/RATE, .02)
    ratios = 2**(np.interp(command_times, times, shift)/12)
    with tempfile.TemporaryDirectory(prefix='vocal-pitch-') as work:
        folder = Path(work)
        sf.write(folder/'input.wav', vocal.T, RATE, subtype='FLOAT')
        (folder/'pitch.txt').write_text('\n'.join(
            f'{t:.6f} rubberband pitch {ratio:.9f};' for t, ratio in zip(command_times, ratios)), encoding='ascii')
        # One stateful stereo-linked processor for the entire recording, with
        # formants preserved and no original/reconstructed waveform blending.
        media.ffmpeg(['-i', 'input.wav', '-af',
            'asetnsamples=n=480:p=0,asendcmd=f=pitch.txt,'
            'rubberband=tempo=1:formant=preserved:pitchq=consistency:channels=together:transients=smooth,'
            f'apad,atrim=end_sample={len(mono)}',
            '-c:a', 'pcm_f32le', 'output.wav'], cancel=cancel, cwd=folder)
        result, rate = sf.read(folder/'output.wav', dtype='float32', always_2d=True)
    if result.shape != (len(mono), vocal.shape[0]) or not np.isfinite(result).all():
        raise ValueError('보정 결과의 길이 또는 오디오 데이터 검증에 실패했습니다.')
    progress(1)
    return result.T.copy()


def mix(vocal, backing, vocal_db=0, backing_db=0, gain=None):
    length = max(vocal.shape[1], backing.shape[1])
    result = np.zeros((2, length), np.float32)
    result[:, :vocal.shape[1]] += vocal*10**(vocal_db/20)
    result[:, :backing.shape[1]] += backing*10**(backing_db/20)
    if gain is None: gain = min(1., .94/max(float(np.max(abs(result))), 1e-9))
    return result*gain, gain


def save_bundle(root, name, vocal_path, backing_path, corrected, mixed, settings, cancel=None):
    folder = Path(root)/'wav_origin'/'autotune'/uuid.uuid4().hex[:12]
    folder.mkdir(parents=True)
    try:
        for source, target in [(vocal_path, 'vocal.wav'), (backing_path, 'backing.wav')]:
            if cancel and cancel.is_set(): raise media.Cancelled()
            shutil.copy2(source, folder/target)
        sf.write(folder/'corrected_vocal.wav', corrected.T, RATE, subtype='FLOAT')
        output = folder/(safe_name(name)+'.wav')
        # Reserved source names must never overwrite the retained stems.
        if output.name in ('vocal.wav', 'backing.wav', 'corrected_vocal.wav'):
            output = folder/(safe_name(name)+'_합성.wav')
        sf.write(output, mixed.T, RATE, subtype='PCM_24')
        (folder/'settings.json').write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding='utf-8')
        if cancel and cancel.is_set(): raise media.Cancelled()
        return output
    except Exception:
        # This unique directory was created by this call only.
        if folder.resolve().is_relative_to((Path(root)/'wav_origin'/'autotune').resolve()):
            shutil.rmtree(folder)
        raise

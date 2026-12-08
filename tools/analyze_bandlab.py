"""Measure supplied masters without changing the downloaded files."""
from __future__ import annotations
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from scipy.signal import welch, correlate, correlation_lags
from studio.audio import measure
from studio.media import decode, probe
from studio.project import Project, Track

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT/'Library'/'BandLab 마스터링 비교'
NAME = '회색이 오는 바다 (01.돌아온 바다)'
STYLES = {'Original': '', 'Universal': ' universal', 'Fire': ' fire', 'Clarity': ' Clarity', 'Tape': ' Tape'}
BANDS = [(20, 80), (80, 250), (250, 1000), (1000, 4000), (4000, 10000), (10000, 20000)]


def db(x):
    return 10*np.log10(np.maximum(x, 1e-20))


def profile(data):
    metrics = measure(data)
    power = float(np.mean(data.astype(np.float64)**2))
    mid, side = (data[0]+data[1])/2, (data[0]-data[1])/2
    frequencies, psd = welch(data, fs=48000, nperseg=8192, noverlap=4096, axis=1)
    psd = psd.mean(axis=0)
    total = psd[(frequencies >= 20) & (frequencies < 20000)].sum()
    frames = data[:, :data.shape[1]//48000*48000].reshape(2, -1, 48000)
    levels = db(np.mean(frames.astype(np.float64)**2, axis=(0, 2)))
    active = levels[levels > max(-60, levels.max()-40)]
    metrics.update(rms_db=round(float(db(power)), 2), crest_db=round(metrics['peak_db']-float(db(power)), 2),
                   side_mid_db=round(float(db(np.mean(side**2)/max(np.mean(mid**2), 1e-20))), 2),
                   stereo_correlation=round(float(np.corrcoef(data)[0, 1]), 4),
                   active_1s_p95_p10_db=round(float(np.percentile(active, 95)-np.percentile(active, 10)), 2),
                   bands_relative_db=[round(float(db(psd[(frequencies>=lo) & (frequencies<hi)].sum()/total)), 2) for lo, hi in BANDS])
    return metrics, frequencies, psd, levels


def comparison(original, result):
    # Check delay on a continuous musical region, then measure a gain-compensated residual.
    a, b = original.mean(axis=0)[48000*15:48000*45], result.mean(axis=0)[48000*15:48000*45]
    step = 8
    correlations = correlate(b[::step], a[::step], method='fft')
    lags = correlation_lags(len(b[::step]), len(a[::step]))
    valid = np.abs(lags) <= 48000//step
    coarse = int(lags[valid][np.argmax(correlations[valid])])*step
    best = None
    for lag in range(coarse-8, coarse+9):
        start = max(0, -lag)
        end = min(len(a), len(b)-lag)
        aa, bb = a[start:end:4], b[start+lag:end+lag:4]
        score = float(np.dot(aa, bb)/max(np.linalg.norm(aa)*np.linalg.norm(bb), 1e-20))
        if best is None or score > best[0]: best = (score, lag)
    lag = best[1]
    start, end = max(0, -lag), min(original.shape[1], result.shape[1]-lag)
    a, b = original[:, start:end:4].astype(np.float64), result[:, start+lag:end+lag:4].astype(np.float64)
    gain = float(np.sum(a*b)/max(np.sum(a*a), 1e-20))
    residual = float(db(np.mean((b-gain*a)**2)/max(np.mean(b*b), 1e-20)))
    return {'delay_samples_48k': lag, 'correlation_30s': round(best[0], 5),
            'best_linear_gain_db': round(20*np.log10(max(gain, 1e-20)), 2),
            'gain_removed_residual_db': round(residual, 2)}


def main():
    project = Project.load(PROJECT) if (PROJECT/'project.json').exists() else Project(PROJECT, 'BandLab 마스터링 비교')
    out = PROJECT/'analysis'
    out.mkdir(exist_ok=True)
    records, spectra, levels = {}, {}, {}
    reference_manifest = []
    original = None
    for style, suffix in STYLES.items():
        source = Path.home()/'Downloads'/f'{NAME}{suffix}.wav'
        relative = project.import_file(source)
        data = decode(project.path(relative))
        metrics, freq, psd, envelope = profile(data)
        stream = next(s for s in probe(source)['streams'] if s['codec_type'] == 'audio')
        metrics.update(file=relative, native_sample_rate=int(stream['sample_rate']), native_channels=stream['channels'],
                       native_bits=stream.get('bits_per_raw_sample') or stream.get('bits_per_sample'),
                       sha256=project.assets[relative]['sha256'])
        if style == 'Original':
            original = data
            if not project.tracks:
                project.tracks.append(Track(name=NAME, audio=relative, duration=metrics['duration']))
        else:
            metrics['vs_original'] = comparison(original, data)
            reference_manifest.append({'name': style, 'file': relative, 'origin': 'BandLab user export', 'settings': 'User confirmed default Intensity and EQ'})
        records[style], spectra[style], levels[style] = metrics, psd, envelope
        print(style, json.dumps(metrics, ensure_ascii=False), flush=True)
    sample_project = ROOT/'Library'/'회색이 오는 바다 - 검증 프로젝트'
    if sample_project.exists() and len(project.tracks) == 1:
        for track in Project.load(sample_project).tracks:
            project.tracks.append(Track(name=track.name, audio=project.import_file(sample_project/track.audio), duration=track.duration))
    project.save()
    assert not project.verify_assets()
    manifest = {'project': str(PROJECT.relative_to(ROOT)), 'references': reference_manifest}
    (ROOT/'reference_library.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    report = {'settings': 'All four BandLab results: default settings, confirmed by user',
              'analysis_rate': 48000, 'bands_hz': BANDS, 'files': records,
              'limitations': ['Metrics are not a listening-quality verdict.', 'One source track cannot reveal the BandLab algorithm.']}
    (out/'bandlab_measurements.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    np.savez_compressed(out/'spectra.npz', frequency=freq, **spectra)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    plt.style.use('dark_background')
    fig, axes = plt.subplots(2, 1, figsize=(12, 8), constrained_layout=True)
    colors = {'Original': '#a8b0c0', 'Universal': '#b199ff', 'Fire': '#ff796a', 'Clarity': '#60ccff', 'Tape': '#e8be73'}
    for style, psd in spectra.items():
        if style != 'Original':
            # LUFS normalization removes global level difference; the remainder is spectral balance.
            delta = db(psd)-db(spectra['Original'])-(records[style]['lufs']-records['Original']['lufs'])
            centers = np.geomspace(30, 18000, 100)
            smooth = [np.median(delta[(freq>=c/2**(1/6)) & (freq<c*2**(1/6))]) for c in centers]
            axes[0].semilogx(centers, smooth, label=style, color=colors[style])
        axes[1].plot(np.arange(len(levels[style])), levels[style], label=style, color=colors[style], alpha=.85)
    axes[0].axhline(0, color='gray', linewidth=.7)
    axes[0].set(title='BandLab tonal change after equal-loudness compensation', xlabel='Frequency (Hz)', ylabel='Relative to original (dB)', xlim=(30, 18000))
    axes[1].set(title='Actual file level / 1-second RMS', xlabel='Time (s)', ylabel='dBFS')
    for ax in axes: ax.grid(alpha=.15); ax.legend(ncol=5)
    fig.savefig(out/'bandlab_comparison.png', dpi=160)
    plt.close(fig)


if __name__ == '__main__': main()

"""VST3 vocal correction, hosted in an isolated child process."""
import json
import os
from pathlib import Path
import sys
import tempfile
import numpy as np
from . import media
from .project import file_hash

ROOT = Path(__file__).resolve().parents[1]
NAMES = {'graillon': 'Graillon 3 Free', 'mautopitch': 'MAutoPitch'}
NOTES = ['c', 'c_sharp', 'd', 'd_sharp', 'e', 'f', 'f_sharp', 'g', 'g_sharp', 'a', 'a_sharp', 'b']


def find_plugin(engine):
    if engine not in NAMES: raise ValueError('알 수 없는 보컬 보정 엔진입니다.')
    roots = [Path(os.environ.get('COMMONPROGRAMFILES', r'C:\Program Files\Common Files'))/'VST3',
             Path(os.environ.get('LOCALAPPDATA', ''))/'Programs'/'Common'/'VST3']
    needle = 'graillon 3' if engine == 'graillon' else 'mautopitch'
    for root in roots:
        if root.is_dir():
            for path in root.rglob('*.vst3'):
                # Pedalboard on Windows needs the actual module, not some bundles.
                if path.is_file() and needle in path.name.lower(): return path
    return None


def configure(plugin, engine, key, scale, strength):
    steps = {'chromatic': range(12), 'major': [0, 2, 4, 5, 7, 9, 11], 'minor': [0, 2, 3, 5, 7, 8, 10]}[scale]
    allowed = [(n-key) % 12 in steps for n in range(12)]
    if engine == 'graillon':
        natural = strength < .8
        values = dict(pitch_engine='Graillon3', correction=True, pitch_lr_link=True,
            fx_enabled=False, ptm_enabled=False, midi_in_enabled=False, formant=False,
            wet_mix_db=0., dry_mix_db=float('-inf'), output_gain_db=0., pitch_shift_st=0.,
            corr_amount=65. if natural else 90. if strength < 1 else 100.,
            smooth=15. if natural else 6. if strength < 1 else 1.,
            inertia=40. if natural else 25., snap_min_st=.15 if natural else 0.,
            snap_max_st=1. if natural else 2.)
        values.update({'allow_'+note: value for note, value in zip(NOTES, allowed)})
    elif engine == 'mautopitch':
        natural = strength < .8
        values = dict(depth_automatic_tuning=50. if natural else 85. if strength < 1 else 100.,
            speed_automatic_tuning=25. if natural else 60. if strength < 1 else 100.,
            detune_automatic_tuning='0.0 cents', dry_wet_effects='100% wet, 0% dry',
            width_effects='0.0 cents', keep_formants_effects=100., formant_shift_effects=0.,
            stabilization_detector=40. if natural else 10.,
            min_frequency_detector=60., max_frequency_detector=1000.,
            base_frequency_automatic_tuning=440., pitch_detection_mode_detector='Robust')
        values.update(dict(zip(NOTES, allowed)))
    else:
        raise ValueError('알 수 없는 보컬 보정 엔진입니다.')
    for name, value in values.items():
        if name not in plugin.parameters: raise ValueError(f'{NAMES[engine]} 필수 설정 없음: {name}')
        setattr(plugin, name, value)
    return {name: str(getattr(plugin, name)) for name in values}


def process(vocal, engine, *, key=0, scale='chromatic', strength=.65, progress=lambda p: None, cancel=None):
    if cancel and cancel.is_set(): raise media.Cancelled()
    if strength == 0: return vocal.copy(), {'engine': 'bypass'}
    path = find_plugin(engine)
    if path is None: raise ValueError(f'{NAMES[engine]} VST3가 없습니다. 공식 설치 후 다시 열어주세요.')
    with tempfile.TemporaryDirectory(prefix='vocal-vst-') as work:
        folder = Path(work)
        np.save(folder/'input.npy', vocal)
        options = dict(engine=engine, path=str(path), key=key, scale=scale, strength=strength)
        (folder/'request.json').write_text(json.dumps(options), encoding='utf-8')
        progress(.1)
        media.run([sys.executable, '-m', 'studio.vocal_plugins', str(folder)], cancel=cancel, cwd=ROOT)
        output = np.load(folder/'output.npy')
        report = json.loads((folder/'report.json').read_text(encoding='utf-8'))
    if output.shape != vocal.shape or not np.isfinite(output).all():
        raise ValueError('플러그인 결과 길이/데이터 검증에 실패했습니다.')
    progress(1)
    return output, report


def render_child(folder):
    from pedalboard import load_plugin
    options = json.loads((folder/'request.json').read_text(encoding='utf-8'))
    vocal = np.load(folder/'input.npy')
    plugin = load_plugin(options['path'])
    parameters = configure(plugin, options['engine'], options['key'], options['scale'], options['strength'])
    # One continuous render. Padding flushes delayed tails; host latency handling
    # is verified by impulse/bypass tests, rather than guessing an offset.
    padded = np.pad(vocal, ((0, 0), (0, 48000)))
    output = plugin(padded, 48000, buffer_size=1024, reset=True)
    if output.shape[1] < vocal.shape[1]: raise ValueError('플러그인 출력이 너무 짧습니다.')
    # At 48 kHz, the installed MAutoPitch 17.10.01 impulse path leaves
    # 32 samples after the host's reported-latency compensation.
    # Leave this sub-millisecond residual intact rather than hard-code an
    # offset that could become wrong with another plugin version.
    np.save(folder/'output.npy', output[:, :vocal.shape[1]])
    report = dict(engine=NAMES[options['engine']], plugin_path=options['path'],
                  plugin_sha256=file_hash(Path(options['path'])), parameters=parameters,
                  reported_latency_samples=plugin.reported_latency_samples)
    (folder/'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__': render_child(Path(sys.argv[1]))

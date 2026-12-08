import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import json
import numpy as np
import soundfile as sf
from pedalboard import load_plugin
from studio import media, autotune, vocal_plugins as vp
from studio.project import file_hash

root = Path(__file__).resolve().parents[1]/'validation'/'vocal-plugin-comparison'
root.mkdir(exist_ok=True)
source = Path(os.environ.get('SUNO_VALIDATE_STEMS') or sys.exit('SUNO_VALIDATE_STEMS 환경 변수에 리드 보컬 스템 폴더(0 Lead Vocal.wav, 1 Lead Vocal.wav)를 지정하세요.'))
paths = [source/'0 Lead Vocal.wav', source/'1 Lead Vocal.wav']
hashes = [file_hash(p) for p in paths]
vocal, backing = [media.decode(p) for p in paths]
signals = {'Original': vocal}
reports = {}
for engine in vp.NAMES:
    plugin = load_plugin(str(vp.find_plugin(engine)))
    vp.configure(plugin, engine, 0, 'chromatic', .65)
    if engine == 'graillon': plugin.correction = False
    else: plugin.depth_automatic_tuning = 0.
    impulse = np.zeros((2, 48000), np.float32)
    impulse[:, 12000] = .5
    test = plugin(impulse, 48000, buffer_size=1024)
    delay = int(np.argmax(abs(test[0])))-12000
    print(engine, 'impulse delay:', delay, 'samples', flush=True)
    result, report = vp.process(vocal, engine)
    report['impulse_delay_samples'] = delay
    report['rms_change'] = float(np.sqrt(np.mean((result-vocal)**2)))
    assert result.shape == vocal.shape and np.isfinite(result).all()
    assert report['rms_change'] > 1e-5
    signals[vp.NAMES[engine]] = result
    reports[engine] = report
    print(engine, 'rendered', flush=True)
# Identical gain across all engines and original: no loudness advantage.
mixes = {name: autotune.mix(data, backing, gain=1)[0] for name, data in signals.items()}
gain = min(1., .94/max(float(np.max(abs(x))) for x in list(signals.values())+list(mixes.values())))
for name in signals:
    sf.write(root/(name+'_보컬.wav'), signals[name].T*gain, 48000, subtype='PCM_24')
    sf.write(root/(name+'_반주합성.wav'), mixes[name].T*gain, 48000, subtype='PCM_24')
assert hashes == [file_hash(p) for p in paths]
(root/'report.json').write_text(json.dumps(dict(duration=vocal.shape[1]/48000,
    comparison_gain=gain, sources=hashes, plugins=reports), ensure_ascii=False, indent=2), encoding='utf-8')

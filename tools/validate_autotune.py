"""Run on supplied stems without changing the user's active project."""
import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import json
import hashlib
import numpy as np
import soundfile as sf
from studio import autotune, media

source = Path(os.environ.get('SUNO_VALIDATE_STEMS') or sys.exit('SUNO_VALIDATE_STEMS 환경 변수에 리드 보컬 스템 폴더(0 Lead Vocal.wav, 1 Lead Vocal.wav)를 지정하세요.'))
paths = [source/'0 Lead Vocal.wav', source/'1 Lead Vocal.wav']
hashes = [hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]
out = Path(__file__).resolve().parents[1]/'validation'/'autotune-rubberband-sample'
out.mkdir(exist_ok=True)
vocal, backing = [media.decode(p) for p in paths]
corrected = autotune.correct(vocal, progress=lambda p: print(f'{p:.0%}', flush=True))
after, ga = autotune.mix(corrected, backing)
before, gb = autotune.mix(vocal, backing)
gain = min(ga, gb)
after *= gain/ga; before *= gain/gb
for name, data in [('보정 전 합성', before), ('보정 후 합성', after), ('보정 보컬', corrected)]:
    sf.write(out/(name+'.wav'), data.T, 48000, subtype='FLOAT')
assert hashes == [hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]
assert corrected.shape == vocal.shape and np.isfinite(after).all()
assert np.max(abs(after)) <= .941
report = dict(source_seconds=vocal.shape[1]/48000, output_seconds=after.shape[1]/48000,
              source_sha256=hashes, peak=float(np.max(abs(after))),
              vocal_change_rms=float(np.sqrt(np.mean((corrected-vocal)**2))), comparison_gain=float(gain))
(out/'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
print(report)

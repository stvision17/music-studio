import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import json
import re
import subprocess
import numpy as np
from studio.project import Project, Track, file_hash
from studio.confirmation import confirm_wav
from studio import media

base = Path(__file__).resolve().parents[1]/'validation'/'streaming-delivery'
base.mkdir(exist_ok=True)
project = Project.create(base, '실제 음원 검증')
source = base.parent/'autotune-sample'/'보정 전 합성.wav'
if len(sys.argv) > 1: source = Path(sys.argv[1])
digest = file_hash(source)
track = Track(name=source.stem, audio=project.import_file(source))
reports = {}
original = media.decode(source)
for mode in ['keep', 'streaming']:
    track.delivery_mode = mode
    path, report, _ = confirm_wav(project, track, source)
    project.record_output(path, 'master', report)
    # Independent FFmpeg EBU R128 / oversampled true-peak verification.
    process = subprocess.run([media.executable('ffmpeg'), '-hide_banner', '-nostdin', '-i', str(path),
        '-af', 'loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json', '-f', 'null', '-'],
        capture_output=True, creationflags=media.FLAGS, check=True)
    stats = json.loads(re.findall(r'\{[^{}]+\}', process.stderr.decode('utf-8', 'replace'))[-1])
    actual = media.decode(path)
    assert actual.shape == original.shape
    gain = 10**(report.get('delivery', {}).get('gain_db', 0)/20)
    error = float(np.max(abs(actual-original*gain)))
    assert error < 3e-7
    if mode == 'streaming':
        assert float(stats['input_tp']) <= -1.5
        if not report['delivery']['peak_limited']: assert abs(float(stats['input_i'])+14) < .15
    reports[mode] = dict(path=str(path), report=report, independent_ffmpeg=stats, gain_residual_max=error)
assert file_hash(source) == digest
(base/(source.stem+'-report.json')).write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({k: {'path': v['path'], 'lufs': v['independent_ffmpeg']['input_i'],
    'true_peak': v['independent_ffmpeg']['input_tp'], 'residual': v['gain_residual_max']} for k,v in reports.items()}, ensure_ascii=False))

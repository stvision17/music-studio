"""Render and inspect an isolated copy of the user's song; never edit its library."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_SCALE_FACTOR', '1')
import copy
import json
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PIL import Image, ImageOps, ImageDraw
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QPoint
from studio import app as ui, media
from studio.project import Project, file_hash
from studio.video import render, output_size
from studio.visuals import srgb_image
from studio.workflow import subtitle_signature, video_signature

ROOT = Path(__file__).resolve().parents[1]
config = json.loads((ROOT/'settings.json').read_text(encoding='utf-8'))
original = Project.load(config['last_project'], read_only=True)
song = next(t for t in original.all_tracks if t.master_confirmed and t.video_profiles['shorts'].image)
protected = [ROOT/'settings.json', original.root/'project.json', original.path(song.master),
             original.path(song.video_profiles['shorts'].image)]
before = {str(p): file_hash(p) for p in protected}
project = (Project.load(ROOT/'validation'/'영상 버그 수정 검증') if '--ui-only' in sys.argv
           else Project.create(ROOT/'validation', '영상 버그 수정 검증'))
print(str(project.root), flush=True)
track = copy.deepcopy(song)
track.audio = track.master = project.import_file(original.path(song.master), folder='wav_origin')
track.subtitle_output = project.import_file(original.path(song.subtitle_output), folder='sub')
track.files = []
track.subtitle = track.subtitle_output
track.reference = track.source_audio = track.reference_preview = ''
track.reference_results = {}
for kind, profile in track.video_profiles.items():
    if profile.image:
        profile.image = project.import_file(original.path(profile.image), folder='short_img' if kind == 'shorts' else 'ply_img')
track.image = track.video_profiles['shorts'].image
track.subtitle_confirmed = subtitle_signature(track)
track.video_profiles['shorts'].settings.visualizer_thickness = 5
track.video_profiles['shorts'].confirmed = video_signature(track, 'shorts')
project.tracks = [track]
project.save()
app = QApplication([])
failures = []
ui.MainWindow.error = lambda self, value: failures.append(str(value))
window = ui.MainWindow(project.root, config_path=project.root/'validation-settings.json')
window.show()
deadline = time.monotonic()+120
while window.worker and window.worker.isRunning() or window.after_job_action:
    app.processEvents()
    if time.monotonic() > deadline: raise TimeoutError('GUI')
    time.sleep(.01)
app.processEvents()
assert not failures, failures
window.tabs.setCurrentIndex(2)
window.player.seek(0)
assert window.preview.caption_position() > 0
window.font_size.setValue(36)  # Exercise readable typography without touching user preferences.
window.confirm_video_settings()
for size in ((1420, 980), (1100, 780)):
    window.resize(*size)
    app.processEvents()
    for tab in (1, 2, 3, 4):
        window.tabs.setCurrentIndex(tab)
        app.processEvents()
        window.grab().save(str(project.root/f'ui-{size[0]}-tab{tab+1}.png'))
    origin = window.content_panel.mapTo(window, QPoint(0, 0)).x()
    assert window.track_title.mapTo(window, QPoint(0, 0)).x() == origin
    assert window.wave.mapTo(window, QPoint(0, 0)).x() == origin
    assert abs(window.tabs.widget(2).mapTo(window, QPoint(0, 0)).x()-origin) <= 2
window.tabs.setCurrentIndex(2)
settings = copy.deepcopy(window.active_video_settings())
output_track = copy.deepcopy(window.track)
window.close()
if '--ui-only' in sys.argv:
    assert before == {str(p): file_hash(p) for p in protected}
    print('UI PASS; original files unchanged', flush=True)
    sys.exit(0)
out = project.root/'short_mov'/f'{song.name}_자막_두께_색상검증.mp4'
render(project, [output_track], out, settings,
       progress=lambda p: print(f'render {p:.0%}', flush=True) if int(p*100) % 20 == 0 else None)
media.ffmpeg(['-i', str(out), '-f', 'null', '-'])
w, h = output_size(project.path(track.image), settings)
image = ImageOps.contain(srgb_image(project.path(track.image)), (w, h), Image.Resampling.LANCZOS)
expected = Image.new('RGB', (w, h))
expected.paste(image, ((w-image.width)//2, (h-image.height)//2))
source = np.asarray(expected).astype(float)
files = [*sorted((original.root/'short_mov').glob('*.mp4')), out]
results = []
contact = Image.new('RGB', (300*(len(files)+1), 580), '#151924')
draw = ImageDraw.Draw(contact)
contact.paste(ImageOps.contain(expected, (300, 535)), (0, 35))
draw.text((10, 10), 'Original image', fill='white')
for i, path in enumerate(files):
    probe = media.probe(path)['streams'][0]
    raw = media.ffmpeg(['-ss', '6', '-i', str(path), '-frames:v', '1', '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1'])
    actual = np.frombuffer(raw, np.uint8).reshape(probe['height'], probe['width'], 3)
    frame = Image.fromarray(actual)
    frame.save(project.root/f'frame-{i}.png')
    contact.paste(ImageOps.contain(frame, (300, 535)), ((i+1)*300, 35))
    draw.text(((i+1)*300+10, 10), f'{"NEW" if path == out else "OLD"} {i}', fill='white')
    delta = actual[:h//2].astype(float)-source[:h//2]
    result = {'path': str(path), 'brightness_shift': float(delta.mean()),
              'color_tags': {k:v for k,v in probe.items() if k.startswith('color')}}
    results.append(result)
    if path == out: assert abs(result['brightness_shift']) < 2
contact.save(project.root/'brightness-comparison.png')
assert before == {str(p): file_hash(p) for p in protected}
report = {'files': results, 'user_files_unchanged': True, 'full_duration': media.duration(out),
          'output': str(out), 'settings': vars(settings)}
(project.root/'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(report, ensure_ascii=True), flush=True)

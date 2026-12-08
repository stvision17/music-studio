"""Render the user's current song, compare real frames, and keep work untouched."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_SCALE_FACTOR', '1')
import copy
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
from PIL import Image, ImageOps, ImageDraw
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage, QFontDatabase
from studio import media
from studio.project import Project, Track, Cue, ensure_profiles, file_hash
from studio.video import render, output_size
from studio.production import export_playlist
from studio.workflow import subtitle_signature, video_signature
from studio.widgets import VideoCanvas

ROOT = Path(__file__).resolve().parents[1]
config = json.loads((ROOT/'settings.json').read_text(encoding='utf-8'))
original = Project.load(Path(config['last_project']), read_only=True)
song = next(t for t in original.all_tracks if ensure_profiles(t)['shorts'].image and t.master_confirmed)
protected = [ROOT/'settings.json', original.root/'project.json',
             original.path(song.master), original.path(song.video_profiles['shorts'].image)]
before = {str(p): file_hash(p) for p in protected}
project = (Project.load(ROOT/'validation'/'영상 출력 비교 검증') if '--reuse' in sys.argv
           else Project.create(ROOT/'validation', '영상 출력 비교 검증'))
source = project.import_file(original.path(song.master), folder='wav_origin')
image = project.import_file(original.path(song.video_profiles['shorts'].image), folder='short_img')
settings = copy.deepcopy(song.video_profiles['shorts'].settings)
length = song.duration if '--full' in sys.argv else min(12, song.duration)
track = Track(name=song.name, audio=source, image=image, duration=length,
              cues=[Cue(c.start, min(c.end, length), c.text) for c in song.cues if c.start < length],
              master=source, use_master=True, master_confirmed=True)
project.tracks = [track]
project.save()
out = project.root/'short_mov'/f'{song.name}_화면수정검증.mp4'
print(f'OUTPUT {project.root}', flush=True)
if '--reuse' not in sys.argv:
    render(project, [track], out, settings,
           progress=lambda p: print(f'shorts {p:.0%}', flush=True) if int(p*100) % 10 == 0 else None)
media.ffmpeg(['-i', str(out), '-f', 'null', '-'])
app = QApplication.instance() or QApplication([])
for name in ('malgun.ttf', 'malgunbd.ttf'):
    QFontDatabase.addApplicationFont(str(Path('C:/Windows/Fonts')/name))
canvas = VideoCanvas()
w, h = output_size(project.path(image), settings)
canvas.resize(w, h)
canvas.output_size = w, h
canvas.set_image(project.path(image))
canvas.settings = settings
canvas.audio = media.decode(project.path(source))
canvas.cues = track.cues
canvas.show()
app.processEvents()

def frame(path, seconds):
    raw = media.ffmpeg(['-ss', str(seconds), '-i', str(path), '-frames:v', '1',
                        '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1'])
    return np.frombuffer(raw, np.uint8).reshape(h, w, 3)

metrics, pairs = [], []
old = next((original.root/'short_mov').glob('*.mp4'), None)
for t in (2., 6., min(length-1, 11.)):
    canvas.position = t
    canvas.update()
    app.processEvents()
    qimage = canvas.grab().toImage().convertToFormat(QImage.Format.Format_RGB888)
    expected = np.frombuffer(qimage.bits(), np.uint8).reshape(h, qimage.bytesPerLine())[:, :w*3].reshape(h, w, 3).copy()
    actual = frame(out, t)
    Image.fromarray(expected).save(project.root/f'preview-{t:g}.png')
    Image.fromarray(actual).save(project.root/f'output-{t:g}.png')
    # The top half contains the background only, no lyrics or equalizer.
    delta = actual[:h//2].astype(float)-expected[:h//2]
    record = {'time': t, 'mean_rgb_error': float(np.abs(delta).mean()),
              'brightness_shift': float(delta.mean())}
    # Image resampling and H.264 move detailed edges; averaged patches isolate color.
    a = np.array(Image.fromarray(actual[:h//2]).resize((w//8, h//16), Image.Resampling.BOX)).astype(float)
    b = np.array(Image.fromarray(expected[:h//2]).resize((w//8, h//16), Image.Resampling.BOX)).astype(float)
    record['patch_color_error'] = float(np.abs(a-b).mean())
    assert abs(record['brightness_shift']) < 2
    assert record['patch_color_error'] < 2.5
    if old:
        previous = frame(old, t)
        # Simulate a common HD player's BT.709 interpretation of the old untagged file.
        raw = media.ffmpeg(['-ss', str(t), '-i', str(old), '-vf', 'scale=in_color_matrix=bt709',
                           '-frames:v', '1', '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1'])
        assumed709 = np.frombuffer(raw, np.uint8).reshape(h, w, 3)
        record['old_untagged_hd_error'] = float(np.abs(assumed709[:h//2].astype(float)-expected[:h//2]).mean())
        Image.fromarray(previous).save(project.root/f'previous-{t:g}.png')
    metrics.append(record)
    pairs.append((expected, actual))

sheet = Image.new('RGB', (900, 850), '#151924')
draw = ImageDraw.Draw(sheet)
draw.text((15, 10), 'Qt preview / Encoded MP4 / Equalizer detail', fill='white')
for i, (preview, actual) in enumerate(pairs):
    for j, pixels in enumerate((preview, actual)):
        thumb = ImageOps.contain(Image.fromarray(pixels), (140, 265))
        sheet.paste(thumb, (i*300+j*145, 40))
        top = round(h*(settings.visualizer_y/100-.05))
        bottom = round(h*(settings.visualizer_y/100+.05))
        crop = Image.fromarray(pixels).crop((round(w*.13), top, round(w*.87), bottom))
        crop = ImageOps.contain(crop, (280, 180))
        sheet.paste(crop, (i*300, 340+j*190))
    draw.text((i*300+8, 318), f't={metrics[i]["time"]}s', fill='white')
sheet.save(project.root/'comparison.png')
canvas.close()

# Two real music excerpts, two pictures, a loop and fade-to-black transitions.
playlist_image = Path(os.environ.get('SUNO_VALIDATE_PLAYLIST_IMAGE') or sys.exit('SUNO_VALIDATE_PLAYLIST_IMAGE 환경 변수에 플레이리스트 이미지 파일을 지정하세요.'))
tracks = []
for i, offset in enumerate((0, 24)):
    audio = project.root/'wav_origin'/f'playlist-{i}.wav'
    media.ffmpeg(['-ss', str(offset), '-i', str(project.path(source)), '-t', '8',
                  '-c:a', 'pcm_s24le', str(audio)])
    part = Track(name=f'{song.name} {i+1}', audio=project.relative(audio), master=project.relative(audio),
                 use_master=True, master_confirmed=True, duration=8, subtitle_skipped=True)
    part.subtitle_confirmed = subtitle_signature(part)
    profile = ensure_profiles(part)['playlist']
    profile.image = project.import_file(playlist_image if i == 0 else project.path(image), folder='ply_img')
    profile.show_subtitles = False
    profile.settings = copy.deepcopy(settings)
    profile.settings.canvas = '1280x720'
    profile.settings.visualizer_y = 20
    profile.settings.visualizer = 'bars' if i == 0 else 'wave'
    profile.confirmed = video_signature(part, 'playlist')
    tracks.append(part)
playlist, report = export_playlist(project, tracks, loops=2, fade_seconds=.5, name='이퀄라이저와 파형_2회_검증')
assert abs(media.duration(playlist)-35) < .15
media.ffmpeg(['-i', str(playlist), '-f', 'null', '-'])
for t in (2, 8.1, 8.45, 8.55, 8.9, 10, 19):
    media.ffmpeg(['-ss', str(t), '-i', str(playlist), '-frames:v', '1', '-update', '1',
                  str(project.root/f'playlist-{t}.png')])
assert before == {str(p): file_hash(p) for p in protected}
result = {'shorts': str(out), 'playlist': str(playlist), 'length': length,
          'frames': metrics, 'user_files_unchanged': True,
          'color_tags': {k: v for k, v in media.probe(out)['streams'][0].items() if k.startswith('color')}}
(project.root/'검증.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(result, ensure_ascii=True), flush=True)

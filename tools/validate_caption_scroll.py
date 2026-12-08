"""Render actual user media through both the export and preview caption paths."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import copy
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication
from PIL import Image, ImageDraw

from studio.project import Project, Track, Cue
from studio.video import render, canvas_size
from studio.widgets import VideoCanvas
from studio import media

ROOT = Path(__file__).resolve().parents[1]


def main():
    source = Project.load(ROOT/'Library'/'내 음악 프로젝트')
    original = source.tracks[0]
    project = Project.create(ROOT/'Library', '자막 흐름 검증')
    # Start inside the song so a short sample includes several lyric changes.
    offset, length = 20.5, 12.
    audio = project.root/'originals'/'검증 구간.wav'
    media.ffmpeg(['-ss', str(offset), '-i', str(source.path(original.audio)), '-t', str(length),
                  '-c:a', 'pcm_s24le', str(audio)])
    track = Track(name='돌아온 바다 · 위로 흐르는 자막', audio=project.relative(audio),
                  image=project.import_file(source.path(original.image)), duration=length)
    track.cues = [Cue(max(0, c.start-offset), min(length, c.end-offset), c.text)
                  for c in original.cues if c.end > offset and c.start < offset+length]
    project.tracks = [track]
    project.video = copy.deepcopy(source.video)
    project.save()
    manifest = {'source_offset_seconds': offset, 'sample_duration_seconds': length, 'variants': []}
    app = QApplication([])
    for file in (Path('C:/Windows/Fonts')/'malgun.ttf', Path('C:/Windows/Fonts')/'malgunbd.ttf'):
        QFontDatabase.addApplicationFont(str(file))
    for lines, mode in [(1, 'both'), (2, 'both'), (2, 'next')]:
        settings = copy.deepcopy(project.video)
        settings.lines, settings.neighbors = lines, mode
        path = project.root/'videos'/f'위로 흐르는 자막_{lines}줄_{mode}.mp4'
        info = render(project, [track], path, settings)
        media.ffmpeg(['-i', str(path), '-f', 'null', '-'])
        project.record_output(path, 'caption-scroll-validation', info)
        frame_dir = project.root/'cache'/f'frames-{lines}-{mode}'
        frame_dir.mkdir()
        frame_times = [1.56, 1.66, 1.76, 1.86, 1.96]  # New current begins at 1.95 s.
        width, height = canvas_size(project.path(track.image))
        samples = []
        preview = VideoCanvas()
        preview.resize(480, 800)
        preview.settings, preview.cues = settings, track.cues
        preview.output_size = (width, height)
        preview.set_image(project.path(track.image))
        for i, moment in enumerate(frame_times):
            frame = frame_dir/f'{i}.png'
            media.ffmpeg(['-ss', str(moment), '-i', str(path), '-frames:v', '1', str(frame)])
            with Image.open(frame) as image:
                # Crop only the caption area for an easy frame-by-frame inspection.
                crop = image.crop((0, int(height*.64), width, int(height*.94))).convert('RGB')
                crop.thumbnail((350, 550))
                samples.append(crop.copy())
            preview.position = moment
            preview.grab().save(str(frame_dir/f'preview-{i}.png'))
        sheet = Image.new('RGB', (sum(im.width for im in samples), max(im.height for im in samples)+36), '#10131b')
        draw = ImageDraw.Draw(sheet)
        x = 0
        for moment, image in zip(frame_times, samples):
            draw.text((x+8, 8), f'{moment:.2f} s', fill='white')
            sheet.paste(image, (x, 36))
            x += image.width
        sheet.save(project.root/f'frames-{lines}-{mode}.png')
        preview.close()
        manifest['variants'].append({'lines': lines, 'mode': mode, 'output': project.relative(path),
                                     'frame_sheet': f'frames-{lines}-{mode}.png'})
        print(f'PASS: {lines} lines / {mode}: {path}', flush=True)
    (project.root/'scroll-validation.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    (ROOT/'validation'/'caption-scroll-project.txt').write_text(str(project.root), encoding='utf-8')
    print(project.root, flush=True)


if __name__ == '__main__':
    main()

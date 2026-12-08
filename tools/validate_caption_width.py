"""Compare the user's original video with a fresh 32-second, isolated render."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import copy
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps
from PySide6.QtWidgets import QApplication

from studio import media
from studio.caption_preferences import apply_caption_style
from studio.captions import caption_timeline, font_pixels
from studio.project import Project, Cue, file_hash
from studio.text_geometry import text_width
from studio.video import render, output_size
from studio.widgets import VideoCanvas

root = Path(__file__).resolve().parents[1]
config_path = root/'settings.json'
config = json.loads(config_path.read_text(encoding='utf-8'))
original = Project.load(config['last_project'], read_only=True)
source = next(t for t in original.all_tracks if t.name == '밥 먹고 한 바퀴')
old_video = original.root/'short_mov'/'밥 먹고 한 바퀴_쇼츠 (2).mp4'
protected = [config_path, original.root/'project.json', old_video]
before = {str(p): file_hash(p) for p in protected}
project = Project.create(root/'validation', '자막 폭 80퍼센트 검증')
settings = copy.deepcopy(source.video_profiles['shorts'].settings)
original_image = original.path(source.video_profiles['shorts'].image)
width, height = output_size(original_image, settings)
apply_caption_style(settings, config.get('caption_styles', {}).get('shorts', {}), height)
start, duration = 44, 32  # Include neighboring cues around the original 01:07 frame.
position_in_clip = 67-start
track = copy.deepcopy(source)
audio = project.root/'wav_origin'/'검증 구간.wav'
media.ffmpeg(['-ss', str(start), '-i', str(original.path(source.master)), '-t', str(duration), '-c:a', 'pcm_s24le', str(audio)])
track.audio = track.master = project.relative(audio)
track.image = project.import_file(original_image, folder='short_img')
track.duration = duration
track.cues = [Cue(max(0, c.start-start), min(duration, c.end-start), c.text)
              for c in source.cues if c.end > start and c.start < start+duration]
track.use_master = True
track.show_subtitles = True
app = QApplication([])
output = project.root/'short_mov'/'밥 먹고 한 바퀴_자막폭80_검증.mp4'
render(project, [track], output, settings)
media.ffmpeg(['-i', str(output), '-f', 'null', '-'])
for label, video, position in (('수정 전', old_video, 67), ('수정 후', output, position_in_clip)):
    media.ffmpeg(['-ss', str(position), '-i', str(video), '-frames:v', '1', '-update', '1', str(project.root/f'{label}.png')])
canvas = VideoCanvas()
canvas.resize(width, height)
canvas.output_size = (width, height)
canvas.set_image(project.path(track.image))
canvas.settings, canvas.cues = settings, track.cues
canvas.audio, canvas.position = media.decode(audio), position_in_clip
canvas.layout_preview = False
canvas.show()
app.processEvents()
canvas.grab().save(str(project.root/'미리보기.png'))
canvas.close()
font = ImageFont.truetype('C:/Windows/Fonts/malgun.ttf', 19)
comparison = Image.new('RGB', (1080, 710), '#171923')
draw = ImageDraw.Draw(comparison)
for i, label in enumerate(('수정 전', '수정 후', '미리보기')):
    picture = Image.open(project.root/f'{label}.png').convert('RGB')
    picture = ImageOps.contain(picture, (360, 640))
    comparison.paste(picture, (i*360, 45))
    draw.text((i*360+12, 10), label, fill='white', font=font)
    for x in (i*360+36, i*360+324):
        draw.line((x, 45, x, 685), fill='#FFCB66', width=1)
comparison.save(project.root/'자막 폭 비교.png')
timeline = caption_timeline(track.cues, settings, width, height)
rows = timeline.at(position_in_clip)
report = {'video': str(output), 'seconds': media.duration(output), 'canvas': [width, height],
          'selected_pt': settings.font_size_pt, 'rows_at_original_67s': [
              {'text': r.text, 'pt': r.size*r.scale/(96/72),
               'glyph_width_percent': text_width(r.text, settings.font, settings.bold)*r.size*r.scale/width*100}
              for r in rows], 'user_files_unchanged': before == {str(p): file_hash(p) for p in protected}}
assert report['user_files_unchanged']
(project.root/'검증.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'root': str(project.root), **report}, ensure_ascii=True), flush=True)

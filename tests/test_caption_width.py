import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
import pytest
from PIL import Image
from scipy.ndimage import distance_transform_edt
from PySide6.QtWidgets import QApplication

from studio import media
from studio.captions import caption_timeline, font_pixels
from studio.project import Cue, VideoSettings
from studio.video import subtitle_ass
from studio.widgets import VideoCanvas
from test_video_parity import pixels


def test_fitting_uses_glyph_width_and_keeps_short_text_at_selected_pt():
    settings = VideoSettings(font='Arial', font_size_pt=60, lines=1)
    cues = [Cue(0, 1, 'i'*16), Cue(1, 2, 'W'*16), Cue(2, 3, '짧은 가사')]
    timeline = caption_timeline(cues, settings, 640, 360)
    narrow, wide, short = (timeline.at(t)[0] for t in (.1, 1.1, 2.1))
    assert narrow.size == short.size == font_pixels(settings, 360) == 80
    assert wide.size < narrow.size*.65
    settings.lines = 2
    narrow = caption_timeline(cues, settings, 640, 360).at(.1)[0]
    assert '\n' not in narrow.text  # Character count alone used to wrap this.


@pytest.mark.parametrize('width,height,font,lines,bold', [
    (1080, 1920, '맑은 고딕', 1, True),
    (1080, 1920, '맑은 고딕', 2, False),
    (1920, 1080, 'Arial', 1, False),
    (1920, 1080, 'Arial', 2, True),
])
def test_actual_caption_uses_eighty_percent_without_extra_export_shrink(tmp_path, width, height, font, lines, bold):
    app = QApplication.instance() or QApplication([])
    settings = VideoSettings(font=font, font_size_pt=180, bold=bold, lines=lines,
        width=30, x=30, visualizer='none', y=50, outline=3, outline_color='#FF0000',
        shadow_enabled=True, shadow_size=7, shadow_color='#0000FF')
    # Even older hidden width/position values must not make the safe area narrower.
    sentence = ('같은 걸음으로 함께 걷는 길 위의 아주 긴 가사와 짧은 쉼표 ' if font == '맑은 고딕'
                else 'Wide W and narrow iii use their real glyph widths {\\pos(0,0)} ')*(2 if lines == 2 else 1)
    cue = Cue(0, 1, sentence)
    (tmp_path/'width.ass').write_text(subtitle_ass([cue], settings, width, height), encoding='utf-8-sig')
    raw = media.ffmpeg(['-f', 'lavfi', '-i', f'color=black:s={width}x{height}:d=1',
        '-vf', 'ass=width.ass', '-frames:v', '1', '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1'], cwd=tmp_path)
    actual = np.frombuffer(raw, np.uint8).reshape(height, width, 3)
    Image.fromarray(actual).save(tmp_path/'export.png')
    background = tmp_path/'black.png'
    Image.new('RGB', (width, height)).save(background)
    canvas = VideoCanvas()
    canvas.resize(width, height)
    canvas.set_image(background)
    canvas.output_size, canvas.settings, canvas.cues = (width, height), settings, [cue]
    canvas.position = .1
    canvas.show()
    app.processEvents()
    expected = pixels(canvas)
    Image.fromarray(expected).save(tmp_path/'preview.png')
    for picture in (actual, expected):
        ys, xs = np.where(picture.max(axis=2) > 80)
        assert width*.1-2 <= xs.min() < width*.12
        assert width*.88 < xs.max() <= width*.9+2
        assert .775 < (xs.max()-xs.min()+1)/width <= .802
        assert abs((ys.min()+ys.max())/2-height/2) < 8
    # Independent rasterizers may round an edge by 1px, but use identical outlines.
    a, b = actual.min(axis=2) > 130, expected.min(axis=2) > 130
    assert .9 < a.sum()/b.sum() < 1.1
    assert np.quantile(distance_transform_edt(~b)[a], .95) < 2
    assert np.quantile(distance_transform_edt(~a)[b], .95) < 2
    canvas.close()

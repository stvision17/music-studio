import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
import pytest
from PIL import Image
from scipy.io import wavfile
from scipy.ndimage import distance_transform_edt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QLabel

from studio import media
from studio.captions import font_pixels, caption_timeline
from studio.project import Project, Track, Cue, VideoSettings
from studio.video import render, subtitle_ass
from studio.widgets import VideoCanvas
from test_project_workflow import editor


def pixels(canvas):
    image = canvas.grab().toImage().convertToFormat(QImage.Format.Format_RGB888)
    return np.frombuffer(image.bits(), np.uint8).reshape(image.height(), image.bytesPerLine())[:, :image.width()*3].reshape(image.height(), image.width(), 3).copy()


@pytest.mark.parametrize('fps,mode,shadow', [(24, 'bars', 0), (30, 'bars', 0), (60, 'bars', 0), (30, 'wave', 0),
                                           (30, 'bars', 12), (30, 'wave', 12), (30, 'columns', 0), (30, 'columns', 12)])
def test_real_output_matches_preview_color_geometry_and_time(tmp_path, fps, mode, shadow):
    app = QApplication.instance() or QApplication([])
    project = Project.create(tmp_path, 'parity')
    # Include colored swatches to catch a wrong 601/709 matrix, plus dark/bright grays.
    source = np.zeros((360, 640, 3), np.uint8)
    colors = [(16, 16, 16), (64, 64, 64), (128, 128, 128), (235, 235, 235),
              (180, 70, 40), (40, 170, 70), (40, 70, 180), (180, 140, 80)]
    for i, color in enumerate(colors):
        source[:, i*80:(i+1)*80] = color
    source[100:] = 32
    image = tmp_path/'swatches.png'
    Image.fromarray(source).save(image)
    t = np.arange(48000)/48000
    signal = (.25*np.sin(2*np.pi*(120*t+1800*t*t))*(.6+.4*np.sin(2*np.pi*3*t))).astype(np.float32)
    signal += (.13*np.random.default_rng(42).normal(size=len(t))*(.6+.4*np.sin(2*np.pi*3*t))).astype(np.float32)
    audio = tmp_path/'changing.wav'
    wavfile.write(audio, 48000, signal)
    data = media.decode(audio)
    settings = VideoSettings(canvas='640x360', fps=fps, encoder='cpu', visualizer=mode,
                             visualizer_y=50, visualizer_color='#FFFF00',
                             visualizer_thickness=6 if shadow else None,
                             visualizer_shadow_size=shadow, visualizer_shadow_color='#FF00FF')
    track = Track(image=project.import_file(image), audio=project.import_file(audio),
                  duration=1, show_subtitles=False)
    if mode == 'columns':
        settings.visualizer_roundness=80
    out = project.root/'short_mov'/'parity.mp4'
    render(project, [track], out, settings)
    video = media.probe(out)['streams'][0]
    assert (video['color_range'], video['color_space'], video['color_transfer']) == ('tv', 'bt709', 'bt709')
    frames = [fps//4, fps//2]
    raw = media.ffmpeg(['-i', str(out), '-vf', f"select='eq(n,{frames[0]})+eq(n,{frames[1]})'",
                        '-fps_mode', 'passthrough', '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1'])
    decoded = np.frombuffer(raw, np.uint8).reshape(2, 360, 640, 3)
    canvas = VideoCanvas()
    canvas.resize(640, 360)
    canvas.set_image(image)
    canvas.settings, canvas.audio, canvas.output_size = settings, data, (640, 360)
    canvas.show_subtitles = False
    canvas.show()
    app.processEvents()
    masks = []
    for n, actual in zip(frames, decoded):
        canvas.position = n/fps
        canvas.update()
        app.processEvents()
        expected = pixels(canvas)
        Image.fromarray(actual).save(tmp_path/f'output-{n}.png')
        Image.fromarray(expected).save(tmp_path/f'preview-{n}.png')
        # Background should keep its RGB brightness and colors (allow codec rounding).
        error = actual[:100].astype(float)-expected[:100]
        assert np.abs(error).mean() < 2.5
        assert abs(error.mean()) < 2
        def mask(p):
            rgb = p.astype(np.int16)
            result = (rgb[:, :, 0] > 80) & (rgb[:, :, 1] > 80) & (rgb[:, :, 0]-rgb[:, :, 2] > 30) & (rgb[:, :, 1]-rgb[:, :, 2] > 30)
            result[:100] = False
            return result
        a, b = mask(actual), mask(expected)
        # H.264 4:2:0 and two different rasterizers can shift thin edges by 1px.
        # Detect yellow by chroma difference; compression desaturates narrow bars.
        assert a.sum() > 30 and b.sum() > 30
        assert np.quantile(distance_transform_edt(~b)[a], .95) <= 1.5
        assert np.quantile(distance_transform_edt(~a)[b], .95) <= 1.5
        masks.append(a)
        if mode == 'bars':
            y = np.where(a)[0]
            assert abs((y.min()+y.max())/2-180) <= 2
        def shadow_mask(image):
            rgb = image.astype(np.int16)
            mask = (rgb[:, :, 0]-rgb[:, :, 1] > 60) & (rgb[:, :, 2]-rgb[:, :, 1] > 60)
            mask[:100] = False
            return mask
        sa, sb = shadow_mask(actual), shadow_mask(expected)
        if shadow:
            assert sa.sum() > 100 and sb.sum() > 100
            assert np.quantile(distance_transform_edt(~sb)[sa], .95) <= 1.5
            assert np.quantile(distance_transform_edt(~sa)[sb], .95) <= 1.5
            assert np.where(sa)[0].max() > np.where(a)[0].max()+shadow-3
        else:
            assert not sa.any() and not sb.any()
    assert np.count_nonzero(masks[0] != masks[1]) > 40
    canvas.close()


def test_pt_size_is_resolution_independent_and_legacy_layout_survives():
    settings = VideoSettings(font_size_pt=24)
    assert font_pixels(settings, 1080) == font_pixels(settings, 1920) == 32
    cues = [Cue(0, 1, '가사')]
    assert caption_timeline(cues, settings, 1080, 1920).at(.5)[0].size == 32
    assert r'\fs32.000' in subtitle_ass(cues, settings, 1080, 1920)
    legacy = VideoSettings(font_size=2.8)
    assert font_pixels(legacy, 1920) == pytest.approx(53.76)


def test_song_navigation_simple_controls_and_output_folders(editor, monkeypatch):
    from studio import production_ui
    window, settle, app = editor
    window.tabs.setCurrentIndex(4)
    window.select_track(0)
    settle()
    assert window.tabs.currentIndex() == 0
    window.confirm_master()
    settle()
    window.select_track(0)
    settle()
    assert window.tabs.currentIndex() == 1
    window.skip_subtitles.setChecked(True)
    window.confirm_subtitles()
    window.select_track(1)
    settle()
    assert window.tabs.currentIndex() == 0
    window.select_track(0)
    settle()
    assert window.tabs.currentIndex() == 2
    labels = [w.text() for w in window.video_controls.widget(0).findChildren(QLabel)]
    assert labels == ['폰트 종류', '폰트 크기', '굵게', '자막 색상', '그림자 두께', '그림자 색상',
                      '테두리 두께', '테두리 색상', '세로 높이', '줄 수']
    assert window.font_size.suffix() == ' pt'
    window.font_size.setValue(27)
    window.shadow_size.setValue(0)
    assert window.active_video_settings().font_size_pt == 27
    assert not window.active_video_settings().shadow_enabled
    window.shadow_size.setValue(3)
    assert window.active_video_settings().shadow_enabled
    opened = []
    monkeypatch.setattr(production_ui.QDesktopServices, 'openUrl', lambda url: opened.append(url.toLocalFile()) or True)
    window.short_folder_button.click()
    window.playlist_folder_button.click()
    from pathlib import Path
    assert [Path(p).name for p in opened] == ['short_mov', 'ply_mov']
    window.save_project()
    window.set_project(Project.load(window.project.root))
    settle()
    assert window.font_size.value() == 27

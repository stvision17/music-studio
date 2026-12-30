import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import copy
import json
import threading
from dataclasses import asdict
from datetime import datetime

import numpy as np
import pytest
from PIL import Image
from scipy.io import wavfile
from scipy.ndimage import distance_transform_edt
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QColorDialog

from studio import media, production
from studio.project import Project, Track, VideoSettings, TitleSettings, file_hash
from studio.workflow import video_signature, signature, subtitle_signature
from studio.production import export_shorts, export_playlist
from studio.video import render
from studio.visuals import visualizer_paths
from studio.widgets import VideoCanvas
from test_production import complete
from test_project_workflow import editor
from test_video_parity import pixels


def test_empty_titles_and_default_width_preserve_older_video_confirmations():
    track = Track()
    video_signature(track, 'shorts')  # Populate profiles.
    profile = track.video_profiles['shorts']
    older = asdict(profile.settings)
    for field in ('title', 'subtitle', 'visualizer_width', 'visualizer_thickness', 'font_size_pt',
                  'visualizer_shadow_size', 'visualizer_shadow_color'):
        older.pop(field)
    expected = signature({'image': profile.image, 'show': profile.show_subtitles,
                          'settings': older, 'subtitles': subtitle_signature(track), 'master': track.master})
    assert video_signature(track, 'shorts') == expected
    profile.settings.title.text = '새 제목'
    assert video_signature(track, 'shorts') != expected


@pytest.mark.parametrize('mode', ['bars', 'wave'])
@pytest.mark.parametrize('percent', [5, 35, 100])
def test_visualizer_width_is_centered_and_stays_inside_canvas(mode, percent):
    signal = np.sin(np.arange(48000)*.06)[None, :].astype(np.float32)
    settings = VideoSettings(visualizer=mode, visualizer_width=percent, visualizer_thickness=5)
    points = np.concatenate(visualizer_paths(signal, 0, settings, 640, 360))
    assert points[:, 0].min() == pytest.approx(320-3.2*percent)
    assert points[:, 0].max() == pytest.approx(320+3.2*percent)


def test_titles_preview_and_real_output_share_pixels_even_without_captions(tmp_path):
    app = QApplication.instance() or QApplication([])
    project = Project.create(tmp_path, 'titles')
    image = tmp_path/'image.png'
    Image.new('RGB', (640, 360), '#202020').save(image)
    audio = tmp_path/'audio.wav'
    wavfile.write(audio, 48000, np.zeros(24000, np.float32))
    track = Track(image=project.import_file(image), audio=project.import_file(audio), duration=.5, show_subtitles=False)
    settings = VideoSettings(canvas='640x360', visualizer='none', encoder='cpu',
        title=TitleSettings(text='제목 {\\literal}\n두 번째 줄', font_size_pt=24, x=28, y=24, color='#FFFFFF', shadow_size=4, outline=2),
        subtitle=TitleSettings(text='소제목 · 2026', font_size_pt=18, x=72, y=76, color='#00FFFF', shadow_color='#550000'))
    canvas = VideoCanvas()
    canvas.resize(640, 360)
    canvas.set_image(image)
    canvas.settings = settings
    canvas.show_subtitles = False
    canvas.show()
    app.processEvents()
    expected = pixels(canvas)
    out = project.root/'short_mov'/'titles.mp4'
    render(project, [track], out, settings)
    raw = media.ffmpeg(['-ss', '0.2', '-i', str(out), '-frames:v', '1', '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1'])
    actual = np.frombuffer(raw, np.uint8).reshape(360, 640, 3)
    assert np.abs(actual.astype(float)-expected).mean() < 2.5
    a, b = actual.max(axis=2) > 130, expected.max(axis=2) > 130
    assert a[:180].sum() > 500 and a[180:].sum() > 100
    assert np.quantile(distance_transform_edt(~b)[a], .95) <= 1.5
    assert np.quantile(distance_transform_edt(~a)[b], .95) <= 1.5
    # 배경과 제목은 한 장만 읽어 되풀이한다: 길이가 맞고 마지막 장까지 그대로 남아 있어야 한다
    every = np.frombuffer(media.ffmpeg(['-i', str(out), '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1']), np.uint8).reshape(-1, 360, 640, 3)
    assert len(every) == round(.5*settings.fps)
    assert np.abs(every[-1].astype(float)-expected).mean() < 2.5
    canvas.close()


def test_titles_and_width_persist_per_song_and_format(editor, monkeypatch):
    window, settle, app = editor
    window.confirm_master()
    settle()
    window.skip_subtitles.setChecked(True)
    window.confirm_subtitles()
    controls = window.title_editors['title']
    controls['text'].setPlainText('쇼츠 제목')
    controls['font_size_pt'].setValue(55)
    controls['x'].setValue(42)
    window.title_editors['subtitle']['text'].setPlainText('쇼츠 소제목')
    window.viz_width.setValue(100)
    monkeypatch.setattr(QColorDialog, 'getColor', lambda *args: QColor('#22aacc'))
    window.color_buttons['title.shadow_color'].click()
    window.video_mode.setCurrentIndex(1)
    assert window.title_editors['title']['text'].toPlainText() == ''
    assert window.viz_width.value() == 70
    window.title_editors['title']['text'].setPlainText('플리 제목')
    window.select_track(1)
    settle()
    assert window.title_editors['title']['text'].toPlainText() == ''
    window.select_track(0)
    settle()
    assert window.title_editors['title']['text'].toPlainText() == '플리 제목'
    window.video_mode.setCurrentIndex(0)
    assert window.title_editors['title']['text'].toPlainText() == '쇼츠 제목'
    window.save_project()
    restored = Project.load(window.project.root).tracks[0].video_profiles['shorts'].settings
    assert restored.title.text == '쇼츠 제목' and restored.title.x == 42
    assert restored.title.font_size_pt == 55 and restored.title.shadow_color == '#22aacc'
    assert restored.subtitle.text == '쇼츠 소제목' and restored.visualizer_width == 100


def test_shorts_replace_only_same_song_and_playlist_never_replaces(tmp_path, monkeypatch):
    project = Project.create(tmp_path, 'naming')
    image = tmp_path/'image.png'
    Image.new('RGB', (320, 180), '#202020').save(image)
    audio = tmp_path/'audio.wav'
    wavfile.write(audio, 48000, np.zeros(24000, np.float32))
    track = Track(name='동일 이름', audio=project.import_file(audio), duration=.5)
    project.tracks = [track]
    complete(project, track, image, skip=True)
    out = export_shorts(project, [track])[0]
    previous = file_hash(out)
    profile = track.video_profiles['shorts']
    profile.settings.title.text = '다시 제작'
    profile.settings.title.font_size_pt = 20
    profile.confirmed = video_signature(track, 'shorts')
    assert export_shorts(project, [track])[0] == out
    assert file_hash(out) != previous
    assert len([o for o in project.outputs if o['kind'] == 'shorts']) == 1
    assert json.loads(out.with_suffix('.recipe.json').read_text(encoding='utf-8'))['video']['title']['text'] == '다시 제작'
    other = copy.deepcopy(track)
    other.id = 'another-song'
    project.tracks.append(other)
    preserved = file_hash(out)
    another = export_shorts(project, [other])[0]
    assert another != out and file_hash(out) == preserved
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(media.Cancelled): export_shorts(project, [track], cancel=cancel)
    assert file_hash(out) == preserved
    with monkeypatch.context() as patch:
        patch.setattr(media, 'encode', lambda *a, **kw: (_ for _ in ()).throw(RuntimeError('encode failed')))
        with pytest.raises(RuntimeError, match='encode failed'):
            export_shorts(project, [track])
    assert file_hash(out) == preserved
    class FixedDate:
        @staticmethod
        def now(tz): return datetime(2026, 10, 21, 10, 5, tzinfo=tz)
    monkeypatch.setattr(production, 'datetime', FixedDate)
    one, _ = export_playlist(project, [track], fade_seconds=0, name='내 플레이리스트')
    digest = file_hash(one)
    two, _ = export_playlist(project, [track], fade_seconds=0, name='내 플레이리스트')
    assert one.name == '내 플레이리스트_1021_1005.mp4'
    assert two.name == '내 플레이리스트_1021_1005 (2).mp4'
    assert file_hash(one) == digest and two.is_file()

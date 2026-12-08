import copy
import json
import time
from dataclasses import fields

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QColorDialog

from studio import app as ui
from studio.project import Project, Track, Cue, VideoSettings, ensure_profiles
from studio.caption_preferences import CAPTION_FIELDS
from studio.video_preferences import VIDEO_FIELDS, video_options
from test_project_workflow import editor

SAVE_CONFIG = ui.MainWindow.save_config


def test_every_video_setting_is_covered_except_per_song_text():
    assert set(VIDEO_FIELDS) | set(CAPTION_FIELDS) | {'font_size', 'title', 'subtitle'} == {
        field.name for field in fields(VideoSettings)}
    profile = ensure_profiles(Track())['shorts']
    profile.image = 'song-specific.png'
    profile.settings.title.text = 'private song title'
    profile.settings.subtitle.text = 'private song subtitle'
    saved = video_options(profile)
    assert 'text' not in saved and 'image' not in saved
    assert 'private song' not in json.dumps(saved)


def test_all_options_follow_format_and_survive_restart_in_new_library(editor, tmp_path, monkeypatch):
    window, settle, app = editor
    monkeypatch.setattr(ui.MainWindow, 'save_config', SAVE_CONFIG)
    first, second = window.project.tracks
    first.cues = [Cue(.1, .8, 'Caption')]
    window.refresh_preview()
    for kind in ('shorts', 'playlist'):
        ensure_profiles(second)[kind].settings.title.text = 'Second title '+kind
        ensure_profiles(second)[kind].settings.subtitle.text = 'Second subtitle '+kind
    snapshots = {}
    for mode, kind in enumerate(('shorts', 'playlist')):
        window.video_mode.setCurrentIndex(mode)
        window.visualizer.setCurrentIndex(1 if mode == 0 else 0)
        window.viz_y.setValue(45+mode*20)
        window.viz_width.setValue(40+mode*40)
        window.viz_thickness.setValue(6+mode*4)
        window.viz_shadow_size.setValue(3+mode*2)
        monkeypatch.setattr(QColorDialog, 'getColor', lambda *a: QColor('#1a2b3c'))
        window.choose_color('visualizer_color')
        monkeypatch.setattr(QColorDialog, 'getColor', lambda *a: QColor('#5d6e7f'))
        window.choose_color('visualizer_shadow_color')
        window.canvas.setCurrentIndex(window.canvas.findData('720x1280' if mode == 0 else '1280x720'))
        window.fps.setCurrentIndex(1 if mode == 0 else 2)
        window.encoder.setCurrentIndex(1 if mode == 0 else 2)
        window.transition.setCurrentIndex(2 if mode == 0 else 1)
        window.transition_time.setValue(2+mode)
        window.show_captions.setChecked(mode == 1)
        window.preview_layout_toggle.setChecked(mode == 1)
        window.title_editors['title']['text'].setPlainText('First title '+kind)
        snapshots[kind] = copy.deepcopy(window.config['video_options'][kind])
        assert snapshots[kind]['show_subtitles'] == (mode == 1)
    window.select_track(1)
    settle()
    for mode, kind in enumerate(('shorts', 'playlist')):
        window.video_mode.setCurrentIndex(mode)
        assert video_options(window.active_profile(), window.preview_layout_toggle.isChecked()) == snapshots[kind]
        assert window.title_editors['title']['text'].toPlainText() == 'Second title '+kind
        assert window.title_editors['subtitle']['text'].toPlainText() == 'Second subtitle '+kind
        assert not window.active_profile().image
    window.video_mode.setCurrentIndex(0)
    window.viz_width.setValue(95)
    snapshots['shorts']['visualizer_width'] = 95
    window.select_track(0)
    settle()
    assert window.viz_width.value() == 40
    assert window.config['video_options']['shorts']['visualizer_width'] == 95
    assert window.title_editors['title']['text'].toPlainText() == 'First title shorts'
    config, source = window.config_path, window.project.path(first.audio)
    window.close()
    assert json.loads(config.read_text(encoding='utf-8'))['video_options'] == snapshots
    other = Project.create(tmp_path, 'Fresh video defaults')
    other.tracks = [Track(name='New song', audio=other.import_file(source))]
    other.save()
    reopened = ui.MainWindow(other.root, config_path=config)
    try:
        deadline = time.monotonic()+30
        while reopened.worker.isRunning() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        app.processEvents()
        assert not reopened.worker.isRunning()
        for mode, kind in enumerate(('shorts', 'playlist')):
            reopened.video_mode.setCurrentIndex(mode)
            assert video_options(reopened.active_profile(), reopened.preview_layout_toggle.isChecked()) == snapshots[kind]
            assert reopened.active_video_settings().title.text == ''
            assert reopened.active_video_settings().subtitle.text == ''
    finally:
        reopened.close()

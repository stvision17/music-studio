import copy
import json
import time

import pytest
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QColorDialog

from studio import app as ui
from studio.caption_preferences import caption_style, apply_caption_style
from studio.project import Project, Track, VideoSettings, ensure_profiles
from studio.workflow import video_signature
from test_project_workflow import editor

SAVE_CONFIG = ui.MainWindow.save_config


def test_styles_follow_last_edit_across_songs_and_keep_formats_separate(editor, monkeypatch):
    window, settle, app = editor
    first, second = window.project.tracks
    ensure_profiles(second)['shorts'].settings.visualizer = 'none'
    window.font_size.setValue(32)
    window.font_bold.setChecked(False)
    window.pos_y.setValue(72)
    window.shadow_size.setValue(0)
    window.outline_size.setValue(4)
    window.line_mode.setCurrentIndex(0)
    window.neighbor_mode.setCurrentIndex(1)
    window.neighbor_size.setValue(5)
    monkeypatch.setattr(QColorDialog, 'getColor', lambda *args: QColor('#aabbcc'))
    window.color_button.click()
    short_style = copy.deepcopy(window.config['caption_styles']['shorts'])
    window.video_mode.setCurrentIndex(1)
    window.font_size.setValue(20)
    window.pos_y.setValue(85)
    window.line_mode.setCurrentIndex(1)
    monkeypatch.setattr(QColorDialog, 'getColor', lambda *args: QColor('#ffaa22'))
    window.neighbor_color_button.click()
    playlist_style = copy.deepcopy(window.config['caption_styles']['playlist'])
    window.select_track(1)
    settle()
    assert window.font_size.value() == 20 and window.pos_y.value() == 85
    assert caption_style(window.active_video_settings(), 1080) == playlist_style
    window.video_mode.setCurrentIndex(0)
    assert caption_style(window.active_video_settings(), 1080) == short_style
    assert window.visualizer.currentIndex() == 0  # Effects now follow the format's last settings too.
    assert not window.active_profile().image
    window.font_size.setValue(44)
    window.select_track(0)
    settle()
    assert window.font_size.value() == 32  # Returning to an edited song preserves its own settings.
    assert window.config['caption_styles']['shorts']['font_size_pt'] == 44
    assert window.config['caption_styles']['playlist'] == playlist_style
    window.video_mode.setCurrentIndex(1)
    assert window.font_size.value() == 20
    window.save_project()
    restored = Project.load(window.project.root)
    assert restored.tracks[0].video_profiles['shorts'].settings.font_size_pt == 32
    assert restored.tracks[0].audio == first.audio and restored.tracks[1].audio == second.audio


def test_styles_survive_real_config_write_restart_and_a_new_library(editor, tmp_path, monkeypatch):
    window, settle, app = editor
    monkeypatch.setattr(ui.MainWindow, 'save_config', SAVE_CONFIG)
    config_path = window.config_path
    window.font_size.setValue(37)
    window.pos_y.setValue(66)
    window.shadow_size.setValue(3.5)
    window.video_mode.setCurrentIndex(1)
    window.font_size.setValue(18)
    window.pos_y.setValue(88)
    window.neighbor_size.setValue(7)
    window.close()
    saved = json.loads(config_path.read_text(encoding='utf-8'))
    assert saved['caption_styles']['shorts']['font_size_pt'] == 37
    assert saved['caption_styles']['playlist']['font_size_pt'] == 18
    assert not config_path.with_suffix('.json.tmp').exists()

    # A fresh window reads from disk, rather than reusing a Python preferences dict.
    other = Project.create(tmp_path, 'New library')
    other.tracks = [Track(name='새 음원', audio=other.import_file(
        window.project.path(window.project.tracks[0].audio)), master_engine='reference')]
    other.save()
    reopened = ui.MainWindow(other.root, config_path=config_path)
    try:
        deadline = time.monotonic()+30
        while reopened.worker and reopened.worker.isRunning() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        app.processEvents()
        assert not reopened.worker or not reopened.worker.isRunning()
        assert reopened.font_size.value() == 37 and reopened.pos_y.value() == 66
        assert reopened.shadow_size.value() == 3.5
        reopened.video_mode.setCurrentIndex(1)
        assert reopened.font_size.value() == 18 and reopened.pos_y.value() == 88
        assert reopened.neighbor_size.value() == 7
        reopened.font_size.setValue(19)
        assert json.loads(config_path.read_text(encoding='utf-8'))['caption_styles']['playlist']['font_size_pt'] == 19
    finally:
        if reopened.worker and reopened.worker.isRunning():
            reopened.worker.cancel.set()
            reopened.worker.wait(10000)
        reopened.close()


def test_legacy_size_keeps_confirmation_until_the_effective_style_changes():
    track = Track()
    settings = ensure_profiles(track)['shorts'].settings
    settings.font_size = 2.8
    previous = video_signature(track, 'shorts')
    style = caption_style(settings, 1920)
    assert not apply_caption_style(settings, style, 1920)
    assert video_signature(track, 'shorts') == previous
    target = VideoSettings(canvas='1280x720', visualizer='wave')
    assert apply_caption_style(target, style, 720)
    assert target.font_size_pt == pytest.approx(40.32)
    assert target.visualizer == 'wave' and target.canvas == '1280x720'
    style['font_size_pt'] = 30
    assert apply_caption_style(settings, style, 1920)
    assert video_signature(track, 'shorts') != previous

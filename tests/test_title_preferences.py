import copy
import json
import time

from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QColorDialog

from studio import app as ui
from studio.project import Project, Track, ensure_profiles
from studio.title_preferences import title_styles
from test_project_workflow import editor

SAVE_CONFIG = ui.MainWindow.save_config


def test_last_title_styles_follow_format_while_text_stays_with_each_song(editor, monkeypatch):
    window, settle, app = editor
    first, second = window.project.tracks
    for kind in ('shorts', 'playlist'):
        s = ensure_profiles(second)[kind].settings
        s.title.text = '둘째 '+kind
        s.subtitle.text = '둘째 소제목 '+kind
        s.title.font_size_pt = 100
        s.subtitle.font_size_pt = 90
    snapshots = {}
    for mode, kind in enumerate(('shorts', 'playlist')):
        window.video_mode.setCurrentIndex(mode)
        for i, part in enumerate(('title', 'subtitle')):
            controls = window.title_editors[part]
            controls['text'].setPlainText('첫째 '+part+' '+kind)
            controls['font'].setCurrentFont(QFont('Arial' if mode == 0 else 'Consolas'))
            controls['font_size_pt'].setValue(30+mode*10+i*3)
            controls['bold'].setChecked(mode == 0)
            controls['x'].setValue(30+mode*10+i*5)
            controls['y'].setValue(10+mode*5+i*5)
            controls['shadow_size'].setValue(4+mode+i)
            controls['outline'].setValue(1+mode+i)
            for key, color in (('color', '#12aabb'), ('shadow_color', '#bb2211'), ('outline_color', '#4433ff')):
                monkeypatch.setattr(QColorDialog, 'getColor', lambda *args, c=color: QColor(c))
                window.choose_color(part+'.'+key)
        snapshots[kind] = copy.deepcopy(window.config['title_styles'][kind])
        assert all('text' not in style for style in snapshots[kind].values())
    window.select_track(1)
    settle()
    for mode, kind in enumerate(('shorts', 'playlist')):
        window.video_mode.setCurrentIndex(mode)
        assert title_styles(window.active_video_settings()) == snapshots[kind]
        assert window.title_editors['title']['text'].toPlainText() == '둘째 '+kind
        assert window.title_editors['subtitle']['text'].toPlainText() == '둘째 소제목 '+kind
    window.title_editors['title']['font_size_pt'].setValue(68)
    window.title_editors['subtitle']['y'].setValue(70)
    latest = copy.deepcopy(window.config['title_styles']['playlist'])
    window.title_editors['title']['text'].setPlainText('둘째 문구 수정')
    assert window.config['title_styles']['playlist'] == latest
    window.select_track(0)
    settle()
    assert title_styles(window.active_video_settings()) == snapshots['playlist']
    assert window.config['title_styles']['playlist'] == latest
    assert window.title_editors['title']['text'].toPlainText() == '첫째 title playlist'
    assert window.title_editors['subtitle']['text'].toPlainText() == '첫째 subtitle playlist'
    window.video_mode.setCurrentIndex(0)
    assert title_styles(window.active_video_settings()) == snapshots['shorts']
    assert window.title_editors['title']['text'].toPlainText() == '첫째 title shorts'
    window.save_project()
    saved = Project.load(window.project.root)
    assert saved.tracks[1].video_profiles['playlist'].settings.title.text == '둘째 문구 수정'
    assert saved.tracks[0].video_profiles['playlist'].settings.title.font_size_pt == 40


def test_title_styles_and_effect_shadow_survive_real_restart_without_copying_text(editor, tmp_path, monkeypatch):
    window, settle, app = editor
    monkeypatch.setattr(ui.MainWindow, 'save_config', SAVE_CONFIG)
    config_path, root = window.config_path, window.project.root
    snapshots = {}
    for mode, kind in enumerate(('shorts', 'playlist')):
        window.video_mode.setCurrentIndex(mode)
        window.title_editors['title']['text'].setPlainText('저장된 제목 '+kind)
        window.title_editors['title']['font_size_pt'].setValue(51-mode*20)
        window.title_editors['subtitle']['text'].setPlainText('저장된 소제목 '+kind)
        window.title_editors['subtitle']['x'].setValue(40+mode*10)
        window.title_editors['subtitle']['shadow_size'].setValue(7-mode*2)
        window.viz_shadow_size.setValue(8-mode*4)
        monkeypatch.setattr(QColorDialog, 'getColor', lambda *a: QColor('#331155'))
        window.choose_color('visualizer_shadow_color')
        snapshots[kind] = copy.deepcopy(window.config['title_styles'][kind])
    window.close()
    saved = json.loads(config_path.read_text(encoding='utf-8'))
    assert saved['title_styles'] == snapshots
    assert '저장된 제목' not in json.dumps(saved['title_styles'], ensure_ascii=False)
    reopened = ui.MainWindow(root, config_path=config_path)

    def wait():
        deadline = time.monotonic()+30
        while reopened.worker and reopened.worker.isRunning() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        app.processEvents()
        assert not reopened.worker or not reopened.worker.isRunning()

    try:
        wait()
        for mode, kind in enumerate(('shorts', 'playlist')):
            reopened.video_mode.setCurrentIndex(mode)
            assert title_styles(reopened.active_video_settings()) == snapshots[kind]
            assert reopened.title_editors['title']['text'].toPlainText() == '저장된 제목 '+kind
            assert reopened.title_editors['subtitle']['text'].toPlainText() == '저장된 소제목 '+kind
            assert reopened.viz_shadow_size.value() == 8-mode*4
            assert reopened.active_video_settings().visualizer_shadow_color == '#331155'
        reopened.select_track(1)
        wait()
        for mode, kind in enumerate(('shorts', 'playlist')):
            reopened.video_mode.setCurrentIndex(mode)
            assert title_styles(reopened.active_video_settings()) == snapshots[kind]
            assert reopened.title_editors['title']['text'].toPlainText() == ''
            assert reopened.title_editors['subtitle']['text'].toPlainText() == ''
            assert reopened.viz_shadow_size.value() == 8-mode*4
        # The style also survives moving into a fresh library, with no inherited text.
        other = Project.create(tmp_path, 'Fresh library')
        other.tracks = [Track(name='새 노래', audio=other.import_file(reopened.project.path(reopened.track.audio)),
                              master_engine='reference')]
        other.save()
        reopened.set_project(other)
        wait()
        for mode, kind in enumerate(('shorts', 'playlist')):
            reopened.video_mode.setCurrentIndex(mode)
            assert title_styles(reopened.active_video_settings()) == snapshots[kind]
            assert reopened.active_video_settings().title.text == reopened.active_video_settings().subtitle.text == ''
    finally:
        if reopened.worker and reopened.worker.isRunning():
            reopened.worker.cancel.set()
            reopened.worker.wait(10000)
        reopened.close()


def test_effect_shadow_controls_can_be_disabled_and_saved_independently(editor, monkeypatch):
    window, settle, app = editor
    window.confirm_master()
    settle()
    window.skip_subtitles.setChecked(True)
    window.confirm_subtitles()
    assert not window.viz_shadow_color.isEnabled()
    window.viz_shadow_size.setValue(6)
    assert window.viz_shadow_color.isEnabled()
    monkeypatch.setattr(QColorDialog, 'getColor', lambda *a: QColor('#224466'))
    window.viz_shadow_color.click()
    assert window.active_video_settings().visualizer_shadow_color == '#224466'
    window.visualizer.setCurrentIndex(2)
    assert not window.viz_shadow_size.isEnabled() and not window.viz_shadow_color.isEnabled()
    window.visualizer.setCurrentIndex(1)
    assert window.viz_shadow_color.isEnabled() and window.viz_shadow_size.value() == 6
    window.viz_shadow_size.setValue(0)
    assert not window.viz_shadow_color.isEnabled()
    assert window.active_video_settings().visualizer_shadow_size == 0

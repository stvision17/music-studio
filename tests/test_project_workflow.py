import json
import os
import time
import threading

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
import pytest
from scipy.io import wavfile
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from studio import app as ui
from studio.project import Project, Track, file_hash


@pytest.fixture
def editor(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    source = tmp_path/'duplicate.wav'
    samples = (.1*np.sin(np.arange(48000)*2*np.pi*440/48000)).astype(np.float32)
    wavfile.write(source, 48000, samples)
    project = Project.create(tmp_path, 'Duplicate stacks')
    audio = project.import_file(source)
    project.tracks = [Track(name='Same song', audio=audio, master_engine='reference') for _ in range(2)]
    project.video.font_size = 7.5
    export = project.root/'wav_mastering'/'previous.wav'
    export.write_bytes(source.read_bytes())
    project.record_output(export, 'master', {})
    project.save()
    monkeypatch.setattr(ui, 'reference_library', lambda: [])
    monkeypatch.setattr(ui.MainWindow, 'save_config', lambda self: None)
    errors = []
    monkeypatch.setattr(ui.MainWindow, 'error', lambda self, error: errors.append(str(error)))
    window = ui.MainWindow(project.root, config_path=tmp_path/'settings.json')

    def settle():
        deadline = time.monotonic()+30
        while time.monotonic() < deadline:
            app.processEvents()
            if not window.worker or not window.worker.isRunning():
                app.processEvents()
                if not window.after_job_action and (not window.worker or not window.worker.isRunning()):
                    assert not errors, errors
                    return
            time.sleep(.01)
        pytest.fail('UI worker did not finish')

    settle()
    try:
        yield window, settle, app
    finally:
        if window.worker and window.worker.isRunning():
            window.worker.cancel.set()
            window.worker.wait(10000)
        window.close()


def test_list_reset_during_job_discards_late_result_and_archives_songs(editor, monkeypatch):
    window, settle, app = editor
    project = window.project
    first, second = (t.id for t in project.tracks)
    source = project.path(project.tracks[0].audio)
    digest = file_hash(source)
    window.select_track(1)
    settle()
    assert window.track_list.currentRow() == 1 and window.track.id == second
    started, late_results = threading.Event(), []

    def slow_job(progress, cancel):
        started.set()
        assert cancel.wait(5), 'resetting the list must cancel the job'
        return 'late result'

    window.job('Busy', slow_job, late_results.append)
    assert started.wait(5)
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Yes)
    window.reset_list_button.click()
    settle()
    assert late_results == []
    assert not project.tracks and window.track is None and window.player.data is None
    assert window.track_list.count() == 0 and not window.confirm_button.isEnabled()
    assert window.track_info.text() == '' and window.time_label.text() == '00:00 / 00:00'
    assert file_hash(source) == digest and project.outputs
    assert not Project.load(project.root).tracks
    assert [t.id for t in Project.load(project.root).archived_tracks] == [first, second]
    assert len(list((project.root/'history').glob('*-before-project-reset.json'))) == 1


def test_reset_confirmation_retains_files_and_history_can_restore(editor, monkeypatch):
    window, settle, app = editor
    project = window.project
    old_ids = [t.id for t in project.tracks]
    protected = {project.path(p): file_hash(project.path(p)) for p in project.assets}
    protected.update({project.path(o['path']): file_hash(project.path(o['path'])) for o in project.outputs})
    original_outputs = list(project.outputs)
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.No)
    window.reset_project()
    assert [t.id for t in project.tracks] == old_ids
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Yes)
    window.reset_project()
    settle()
    assert not project.tracks and project.video.font_size == 7.5
    assert project.outputs == original_outputs and window.outputs.count() == len(original_outputs)
    assert all(file_hash(path) == digest for path, digest in protected.items())
    snapshot = next((project.root/'history').glob('*-before-project-reset.json'))
    saved = json.loads(snapshot.read_text(encoding='utf-8'))
    assert [t['id'] for t in saved['tracks']] == old_ids and saved['video']['font_size'] == 7.5
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *args: (str(snapshot), ''))
    window.restore_history()
    settle()
    assert [t.id for t in project.tracks] == old_ids
    assert project.video.font_size == 7.5 and window.font_size.value() == 60.75  # 1080 × 7.5% → pt
    assert all(file_hash(path) == digest for path, digest in protected.items())
    assert not project.verify_assets()


def test_unconfirmed_playlist_and_alignment_are_blocked(editor):
    window, settle, app = editor
    window.confirm_master()
    settle()
    assert window.track.master_confirmed
    before = list(window.project.outputs)
    window.render_video(True)
    assert '확정' in window.status.text() and window.project.outputs == before
    window.select_track(1)
    settle()
    window.auto_align()
    assert '확정' in window.status.text()
    assert window.tabs.currentIndex() == 0


def test_confirmation_failure_stays_on_mastering_and_reuse_verifies_file(editor, monkeypatch):
    window, settle, app = editor
    import studio.confirmation as confirmation
    window.confirm_master()
    settle()
    path = window.project.path(window.track.master)
    count = len(window.project.outputs)
    assert path.suffix == '.wav' and path.parent.name == 'wav_mastering'
    # Even an already-confirmed WAV must clean newly generated, unused candidates.
    candidate = window.project.root/'cache'/'reference-unused.wav'
    candidate.write_bytes(b'candidate')
    candidate.with_suffix('.json').write_text(json.dumps({
        'source_sha256': file_hash(window.project.path(window.track.audio)),
        'output_sha256': file_hash(candidate)}))
    window.tabs.setCurrentIndex(0)
    window.confirm_master()
    settle()
    assert len(window.project.outputs) == count and window.tabs.currentIndex() == 1
    assert not candidate.exists()
    # A changed result must never count as an already saved, matching WAV.
    path.write_bytes(b'corrupted synthetic export')
    window.confirm_master()
    settle()
    assert len(window.project.outputs) == count  # Replaced, then discarded the bad prior WAV.
    assert not path.exists()
    assert window.project.path(window.track.master) != path
    window.choose_source('original')
    settle()
    window.tabs.setCurrentIndex(0)
    failures = []
    monkeypatch.setattr(window, 'error', lambda error: failures.append(str(error)))
    monkeypatch.setattr(ui, 'confirm_wav', lambda *a, **kw: (_ for _ in ()).throw(OSError('test write failure')))
    window.confirm_master()
    settle()
    assert failures and not window.track.master_confirmed and window.tabs.currentIndex() == 0


def test_video_controls_colors_arrows_and_restoration(editor, monkeypatch):
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QColorDialog, QPushButton
    window, settle, app = editor
    window.confirm_master()
    settle()
    window.skip_subtitles.setChecked(True)
    window.confirm_subtitles()
    window.tabs.setCurrentIndex(2)
    monkeypatch.setattr(QColorDialog, 'getColor', lambda *args: QColor('#22aacc'))
    window.color_button.click()
    window.neighbor_mode.setCurrentIndex(1)
    window.neighbor_color_button.click()
    window.viz_color.click()
    window.shadow_on.setChecked(False)
    window.neighbor_shadow_size.setValue(7)
    window.neighbor_size.setValue(3)
    before = window.pos_y.value()
    arrows = window.caption_height.findChildren(QPushButton)
    arrows[0].click()
    assert window.pos_y.value() == before-1
    arrows[1].click()
    assert window.pos_y.value() == before
    before_viz = window.viz_y.value()
    window.visualizer_height.findChildren(QPushButton)[0].click()
    assert window.active_video_settings().visualizer_y == before_viz-1
    window.save_project()
    window.set_project(Project.load(window.project.root))
    settle()
    settings = window.active_video_settings()
    assert settings.color == settings.neighbor_color == settings.visualizer_color == '#22aacc'
    assert not settings.shadow_enabled and settings.neighbor_shadow_size == 7
    assert window.neighbor_size.value() == 3 and window.viz_y.value() == before_viz-1
    assert '#22AACC' in window.viz_color.text()

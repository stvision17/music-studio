"""Queue boundaries and preset/reference selection through the real Qt controls."""
import copy
import json
import os
import threading
import time
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
import pytest
from scipy.io import wavfile
from PySide6.QtWidgets import QApplication

import studio.app as ui
import studio.mastering_ui as batch_ui
from studio.audio import measure
from studio.media import decode
from studio.project import Project, Track, Cue, file_hash


@pytest.fixture
def editor(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    t = np.arange(144000)/48000
    rng = np.random.default_rng(17)
    sound = (.08*np.sin(2*np.pi*220*t)+.03*np.sin(2*np.pi*1850*t)+.01*rng.normal(size=t.size))
    sound = np.stack([sound, sound*.9], axis=1).astype(np.float32)
    source, reference = tmp_path/'song.wav', tmp_path/'reference.wav'
    wavfile.write(source, 48000, sound)
    wavfile.write(reference, 48000, sound*1.7)
    monkeypatch.setattr(ui, 'reference_library', lambda: [
        {'name': name, 'path': reference} for name in ('Universal', 'Fire', 'Clarity', 'Tape')])
    errors = []
    monkeypatch.setattr(ui.MainWindow, 'error', lambda self, text: errors.append(str(text)))
    project = Project.create(tmp_path, 'Batch QA')
    project.tracks = [Track(name=f'Song {i}', audio=project.import_file(source), master_engine='reference',
                            duration=3, lyrics=f'Untouched lyrics {i}', cues=[Cue(.1, 2., f'Caption {i}')])
                      for i in range(3)]
    project.save()
    config = tmp_path/'settings.json'
    config.write_text(json.dumps({'library': str(tmp_path)}), encoding='utf-8')
    window = ui.MainWindow(project.root, config_path=config)

    def settle(allow_errors=False):
        deadline = time.monotonic()+120
        while time.monotonic() < deadline:
            app.processEvents()
            if not window.worker or not window.worker.isRunning():
                app.processEvents()
                if not window.batch_active and not window.after_job_action and (not window.worker or not window.worker.isRunning()):
                    if not allow_errors:
                        assert not errors, errors
                    return
            time.sleep(.01)
        pytest.fail('Mastering worker did not finish')

    settle()
    yield window, settle, app, errors
    if window.worker and window.worker.isRunning():
        window.worker.cancel.set()
        window.worker.wait(10000)
    window.close()


def fake_result(project, track, reference, *, progress, message, cancel):
    """Only DSP is substituted; actual queue, saving, retention and reloading run."""
    track = copy.deepcopy(track)
    track.master_selection = track.reference_label = 'Universal'
    track.reference = reference
    track.source_choice = 'cleaned'
    track.source_cleanup_mode = track.cleanup_mode = 'gentle'
    track.eq_enabled = track.draft_eq_enabled = False
    track.eq_gains = track.draft_eq_gains = [0., 0., 0.]
    target = project.root/'wav_mastering'/f'{track.id}_Universal.wav'
    target.write_bytes(project.path(track.audio).read_bytes())
    stats = measure(decode(target))
    report = {'after': stats, 'reference': stats, 'output_sha256': file_hash(target),
              'eq_gains_db': [0., 0., 0.]}
    progress(1)
    return track, target, report, False


def test_batch_processes_only_active_unfinished_in_order_and_preserves_subtitles(editor, monkeypatch):
    window, settle, app, _ = editor
    project = window.project
    done, first, second = project.tracks
    done.master_confirmed = True
    archived = Track(name='Archived', audio=first.audio, master_engine='reference')
    project.archived_tracks.append(archived)
    window.clear_selection()  # Sidebar job also works without a selected song.
    captions = [(t.lyrics, copy.deepcopy(t.cues)) for t in project.tracks]
    hashes = {p: file_hash(project.path(p)) for p in project.assets}
    calls = []
    def work(*args, **kwargs):
        calls.append(args[1].id)
        assert all(t.master_confirmed for t in (first, second) if t.id in calls[:-1])
        return fake_result(*args, **kwargs)
    monkeypatch.setattr(batch_ui, 'prepare_default_master', work)
    window.start_batch_mastering()
    settle()
    assert calls == [first.id, second.id]
    assert not archived.master_confirmed
    assert all(t.master_confirmed for t in project.tracks)
    assert [(t.lyrics, t.cues) for t in project.tracks] == captions
    assert not any(t.subtitle_confirmed for t in project.tracks)
    assert all(t.cleanup_mode == 'gentle' and not t.eq_enabled for t in (first, second))
    assert window.progress.value() == 100
    assert not window.batch_button.isEnabled()
    assert all(file_hash(project.path(p)) == digest for p, digest in hashes.items())
    assert all(t.master_confirmed for t in Project.load(project.root).tracks)
    window.start_batch_mastering()
    assert len(calls) == 2


@pytest.mark.parametrize('stage', ['노이즈 약하게 · 권장', 'Universal 마스터링', 'WAV 저장 · 음원 확정'])
def test_stop_finishes_current_song_then_resume_only_remaining(editor, monkeypatch, stage):
    window, settle, app, _ = editor
    started, release = threading.Event(), threading.Event()
    calls, tokens = [], []
    def held(*args, **kwargs):
        calls.append(args[1].id)
        tokens.append(kwargs['cancel'])
        kwargs['message'](stage)
        started.set()
        assert release.wait(10)
        assert not kwargs['cancel'].is_set()
        return fake_result(*args, **kwargs)
    monkeypatch.setattr(batch_ui, 'prepare_default_master', held)
    window.batch_button.click()
    assert started.wait(5)
    try:
        app.processEvents()
        assert not window.reset_list_button.isEnabled()
        window.cancel_button.click()
        window.close()  # A close request must not turn graceful stop into cancellation.
        assert window.batch_stop_requested and not tokens[0].is_set()
    finally:
        release.set()
    settle()
    assert len(calls) == 1 and window.batch_completed == 1
    assert window.progress.value() == 33
    assert [t.master_confirmed for t in window.project.tracks] == [True, False, False]
    final = window.project.path(window.project.tracks[0].master)
    digest = file_hash(final)
    window.batch_button.click()
    settle()
    assert calls == [t.id for t in window.project.tracks]
    assert all(t.master_confirmed for t in window.project.tracks)
    assert file_hash(final) == digest


def test_batch_failure_does_not_start_next_song_or_lose_completed_one(editor, monkeypatch):
    window, settle, app, errors = editor
    calls = []
    def failing(*args, **kwargs):
        calls.append(args[1].id)
        if len(calls) == 2:
            raise RuntimeError('Intentional engine failure for QA')
        return fake_result(*args, **kwargs)
    monkeypatch.setattr(batch_ui, 'prepare_default_master', failing)
    window.start_batch_mastering()
    settle(allow_errors=True)
    assert len(calls) == 2
    assert [t.master_confirmed for t in window.project.tracks] == [True, False, False]
    assert 'Intentional engine failure' in errors[-1]
    assert window.project.path(window.project.tracks[0].master).is_file()
    assert Project.load(window.project.root).tracks[0].master_confirmed
    errors.clear()


def test_import_during_batch_waits_and_is_not_added_to_running_queue(editor, monkeypatch, tmp_path):
    window, settle, app, _ = editor
    started, release = threading.Event(), threading.Event()
    original_ids = [t.id for t in window.project.tracks]
    calls = []
    def held(*args, **kwargs):
        calls.append(args[1].id)
        started.set()
        assert release.wait(10)
        return fake_result(*args, **kwargs)
    monkeypatch.setattr(batch_ui, 'prepare_default_master', held)
    rate, data = wavfile.read(window.project.path(window.track.audio))
    extra = tmp_path/'Added during batch.wav'
    wavfile.write(extra, rate, data*.5)
    window.start_batch_mastering()
    assert started.wait(5)
    try:
        window.add_audio([str(extra)])
        assert window.pending_imports == [str(extra)]
        assert len(window.project.tracks) == 3
    finally:
        release.set()
    settle()
    assert calls == original_ids
    assert not window.pending_imports
    assert len(window.project.tracks) == 4
    assert window.project.tracks[-1].name == extra.stem
    assert not window.project.tracks[-1].master_confirmed
    assert window.batch_button.isEnabled()


def test_preset_click_generates_only_one_then_reuses_it(editor, monkeypatch):
    window, settle, app, _ = editor
    original = ui.prepare_reference_set
    calls = []
    def counted(source, references, *args, **kwargs):
        calls.append(list(references))
        return original(source, references, *args, **kwargs)
    monkeypatch.setattr(ui, 'prepare_reference_set', counted)
    assert not window.reference_buffers
    window.reference_option_buttons['Fire'].click()
    settle()
    assert calls == [['Fire']]
    assert list(window.reference_buffers) == ['Fire']
    assert window.track.master_selection == 'Fire'
    worker = window.worker
    window.reference_option_buttons['Original'].click()
    window.reference_option_buttons['Fire'].click()
    assert window.worker is worker and calls == [['Fire']]
    window.eq_enabled.setChecked(True)
    window.eq_dials[0].setValue(2)
    window.confirm_button.click()
    settle()
    assert calls == [['Fire'], ['Fire']]
    assert window.track.master_confirmed and window.tabs.currentIndex() == 1
    assert tuple(window.track.confirmed_report['eq_gains_db']) == (1., 0., 0.)
    assert list(window.reference_buffers) == ['Fire']


def test_external_folder_reference_replacement_and_confirmation_uses_auditioned_file(editor, monkeypatch):
    window, settle, app, _ = editor
    card = window.reference_option_buttons[batch_ui.EXTERNAL]
    assert card.isEnabled() and card.property('needsFile')
    folder = window.external_reference_folder()
    folder.mkdir()
    reference = folder/'Cleaner master.wav'
    original = Path(window.reference_choices[0]['path'])
    reference.write_bytes(original.read_bytes())
    window.refresh_external_references()
    assert card.isEnabled()
    card.click()
    settle()
    assert list(window.reference_buffers) == [batch_ui.EXTERNAL]
    saved_ref = window.track.reference
    assert file_hash(window.project.path(saved_ref)) == file_hash(reference)
    assert window.track.master_selection == batch_ui.EXTERNAL
    rate, data = wavfile.read(reference)
    wavfile.write(reference, rate, data*.7)
    card.click()  # Replacement of a same-named reference must invalidate the result.
    settle()
    assert window.track.reference != saved_ref
    selected_ref = window.track.reference
    assert file_hash(window.project.path(selected_ref)) == file_hash(reference)
    reference.unlink()
    window.refresh_external_references()
    assert card.isEnabled() and card.property('needsFile')
    # Removing/changing the folder never changes the reference behind an auditioned result.
    window.eq_enabled.setChecked(True)
    window.eq_dials[2].setValue(-2)
    window.confirm_button.click()
    settle()
    assert window.track.master_confirmed and window.track.reference == selected_ref
    assert window.track.confirmed_report['reference_sha256'] == file_hash(window.project.path(selected_ref))
    path = window.project.path(window.track.master)
    window.select_track(1)
    settle()
    window.select_track(0)
    settle()
    assert window.track.master_confirmed and window.reference_buffers[batch_ui.EXTERNAL][2] == path
    assert card.isEnabled() and card.property('needsFile')
    assert json.loads(window.config_path.read_text(encoding='utf-8'))['external_mastering_file'] == str(reference)


def test_external_folder_and_selected_reference_survive_restart(editor, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QFileDialog
    window, settle, app, errors = editor
    folder = tmp_path/'My reference folder'
    folder.mkdir()
    original = Path(window.reference_choices[0]['path'])
    for name in ('A.wav', 'B.WAV'):
        (folder/name).write_bytes(original.read_bytes())
    (folder/'ignored.mp3').write_bytes(b'Not a WAV')
    monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *a: str(folder))
    window.choose_external_reference_folder()
    assert window.external_reference_combo.count() == 2
    window.external_reference_combo.setCurrentIndex(1)
    config, project = window.config_path, window.project.root
    window.close()
    reopened = ui.MainWindow(project, config_path=config)
    try:
        deadline = time.monotonic()+30
        while reopened.worker.isRunning() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        app.processEvents()
        assert not reopened.worker.isRunning() and not errors
        assert reopened.external_reference_folder() == folder
        assert reopened.external_reference_path() == folder/'B.WAV'
        assert reopened.reference_option_buttons[batch_ui.EXTERNAL].isEnabled()
    finally:
        reopened.close()


def test_external_card_opens_picker_and_locks_controls_until_matching_finishes(editor, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QFileDialog
    window, settle, app, _ = editor
    folder = tmp_path/'Picked references'
    folder.mkdir()
    source = Path(window.reference_choices[0]['path'])
    for filename in ('A.wav', 'B.wav'):
        (folder/filename).write_bytes(source.read_bytes())
    calls, matches = [], []
    chosen = folder/'B.wav'
    def pick(*args):
        calls.append(args)
        return str(chosen), ''
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', pick)
    original = ui.prepare_reference_set
    started, release = threading.Event(), threading.Event()
    def held(source, references, *args, **kwargs):
        matches.append(dict(references))
        started.set()
        assert release.wait(10)
        return original(source, references, *args, **kwargs)
    monkeypatch.setattr(ui, 'prepare_reference_set', held)
    card = window.reference_option_buttons[batch_ui.EXTERNAL]
    assert card.isEnabled() and window.external_reference_path() is None
    card.click()
    assert started.wait(5)
    try:
        app.processEvents()
        window.refresh_external_references()  # Periodic scan must not unlock processing UI.
        assert not card.isEnabled() and not window.external_reference_combo.isEnabled()
        assert window.external_reference_path() == chosen
        window.activate_master_option(batch_ui.EXTERNAL)
        window.choose_external_reference_folder()
        assert len(calls) == 1 and len(matches) == 1
        assert list(matches[0]) == [batch_ui.EXTERNAL]
        assert file_hash(matches[0][batch_ui.EXTERNAL]) == file_hash(chosen)
    finally:
        release.set()
    settle()
    assert card.isEnabled() and window.track.master_selection == batch_ui.EXTERNAL
    worker = window.worker
    card.click()
    assert window.worker is worker and len(matches) == 1


def test_external_file_picker_cancel_does_not_change_selection_or_start_job(editor, monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    window, settle, app, _ = editor
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *a: ('', ''))
    previous_worker = window.worker
    window.reference_option_buttons[batch_ui.EXTERNAL].click()
    assert window.worker is previous_worker
    assert window.track.master_selection == 'Original'
    assert not window.reference_option_buttons[batch_ui.EXTERNAL].isChecked()
    assert window.reference_option_buttons['Original'].isChecked()

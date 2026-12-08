import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import json
import threading
import time

import numpy as np
import pytest
from scipy.io import wavfile
from scipy.signal import butter, sosfilt

from studio.audio import measure
from studio.finishing import prepare_cleanup, cached_cleanup, prepare_eq, cached_eq
from studio.media import decode, Cancelled
from studio.project import Project, Track, file_hash
from studio.reference import export_reference


def sample(path, duration=4):
    t = np.arange(round(48000*duration))/48000
    rng = np.random.default_rng(97)
    hiss = sosfilt(butter(3, [4500, 12000], btype='bandpass', fs=48000, output='sos'), rng.normal(size=len(t)))
    base = .12*np.sin(2*np.pi*120*t)+.08*np.sin(2*np.pi*1800*t)
    # A steady non-harmonic upper whistle plus high-frequency noise.
    data = np.stack([base+.025*hiss+.05*np.sin(2*np.pi*6100*t),
                     base+.025*hiss+.04*np.sin(2*np.pi*6100*t+.3)]).astype(np.float32)
    wavfile.write(path, 48000, data.T)
    return data


def component(data, hz):
    t = np.arange(data.shape[1])/48000
    return abs(np.mean(data[0]*np.exp(-2j*np.pi*hz*t)))*2


def test_repair_residual_timeline_chunks_cache_and_cancellation(tmp_path):
    source = tmp_path/'music.wav'
    original = sample(source, 22)
    digest = file_hash(source)
    output, info = prepare_cleanup(source, 'normal', tmp_path)
    cleaned = decode(output)
    removed = decode(output.with_name(output.stem+'-removed.wav'))
    assert cleaned.shape == original.shape
    np.testing.assert_allclose(cleaned+removed, original, atol=2e-8)
    assert info['after']['duration'] == 22
    assert np.isfinite(cleaned).all()
    assert np.sqrt(np.mean(removed**2)) > 1e-5
    assert abs(20*np.log10(component(cleaned, 120)/component(original, 120))) < .05
    assert component(cleaned, 6100) < component(original, 6100)
    # No artificial jump where the two restoration chunks join.
    seam = (48000*20//512)*512
    assert np.max(np.abs(np.diff(removed[:, seam-500:seam+500]))) < .02
    assert file_hash(source) == digest
    assert prepare_cleanup(source, 'off', tmp_path) == (source, {})
    stamp = output.stat().st_mtime_ns
    assert prepare_cleanup(source, 'normal', tmp_path)[0] == output
    assert output.stat().st_mtime_ns == stamp
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(Cancelled):
        prepare_cleanup(source, 'strong', tmp_path, cancel=cancel)
    # Corrupt output is not accepted just because a sidecar still exists.
    output.write_bytes(b'broken cache')
    assert cached_cleanup(source, 'normal', tmp_path) is None


def test_eq_changes_tone_without_loudness_or_timeline_loss_and_exports_exact_cache(tmp_path, monkeypatch):
    source = tmp_path/'source.wav'
    data = sample(source)
    stats = measure(data)
    info = {'engine': 'test', 'reference': stats, 'before': stats, 'after': stats}
    path, report = prepare_eq(source, info, (3, 0, -3), tmp_path)
    result = decode(path)
    assert result.shape == data.shape
    assert abs(report['after']['lufs']-stats['lufs']) <= .05
    assert report['after']['true_peak_db'] <= -1
    ratio_before = component(data, 120)/component(data, 6100)
    ratio_after = component(result, 120)/component(result, 6100)
    assert 20*np.log10(ratio_after/ratio_before) > 2
    assert prepare_eq(source, info, (0, 0, 0), tmp_path)[0] == source
    assert cached_eq(source, info, (3, 0, -3), tmp_path)[0] == path
    import studio.reference as reference
    monkeypatch.setattr(reference, 'prepare_reference', lambda *a, **kw: pytest.fail('must export selected cache'))
    saved = tmp_path/'selected.wav'
    export_reference(source, source, saved, tmp_path, prepared=(path, report))
    np.testing.assert_allclose(decode(saved), result, atol=2e-7)
    sidecar = json.loads(saved.with_name(saved.name+'.analysis.json').read_text(encoding='utf-8'))
    assert sidecar['eq_gains_db'] == [3, 0, -3]


def test_ui_cleanup_eq_bank_original_export_and_restore(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QMessageBox
    from PIL import Image
    import studio.app as ui
    from studio.master_widgets import RepairAudition
    app = QApplication.instance() or QApplication([])
    source = tmp_path/'source.wav'
    data = sample(source)
    ref = tmp_path/'reference.wav'
    wavfile.write(ref, 48000, (data.T*1.35).astype(np.float32))
    monkeypatch.setattr(ui, 'reference_library', lambda: [{'name': n, 'path': ref} for n in ('Universal', 'Fire', 'Clarity', 'Tape')])
    monkeypatch.setattr(ui.MainWindow, 'save_config', lambda self: None)
    monkeypatch.setattr(QMessageBox, 'information', lambda *args: None)
    questions = []
    def answer(*args):
        questions.append(args[1:3])
        return QMessageBox.StandardButton.Yes
    monkeypatch.setattr(QMessageBox, 'question', answer)
    failures = []
    monkeypatch.setattr(ui.MainWindow, 'error', lambda self, message: failures.append(str(message)))
    project = Project.create(tmp_path, 'Restoration and EQ')
    image = tmp_path/'cover.png'
    Image.new('RGB', (320, 180), '#303546').save(image)
    project.tracks = [Track(audio=project.import_file(source), name='Music', master_engine='reference',
                            image=project.import_file(image), show_subtitles=False)]
    project.video.visualizer, project.video.encoder = 'none', 'cpu'
    project.save()
    window = ui.MainWindow(project.root, config_path=tmp_path/'settings.json')

    def settle():
        deadline = time.monotonic()+120
        while time.monotonic() < deadline:
            app.processEvents()
            if not window.worker or not window.worker.isRunning():
                app.processEvents()
                if window.after_job_action or (window.worker and window.worker.isRunning()):
                    continue
                assert not failures, failures
                return
            time.sleep(.01)
        pytest.fail('job timeout')

    try:
        settle()
        window.cleanup_mode.setCurrentIndex(window.cleanup_mode.findData('gentle'))
        window.preview_cleanup()
        settle()
        dialog = window.repair_dialog
        assert len(dialog.waves) == 3
        from studio.media import waveform
        np.testing.assert_array_equal(dialog.waves[0].peaks, waveform(data))
        np.testing.assert_array_equal(dialog.waves[1].peaks, waveform(dialog.choices[1][1]))
        np.testing.assert_array_equal(dialog.waves[2].peaks, waveform(dialog.choices[2][1]))
        dialog.player.seek(1.5)
        assert all(wave.position == 1.5 for wave in dialog.waves)
        dialog.choices[2][0].click()
        removed = dialog.player.rendered
        dialog.enlarge.setChecked(True)
        assert dialog.waves[2].display_gain == 100 and dialog.player.rendered is removed
        dialog.use_cleaned.click()
        settle()
        assert not questions  # Selecting an input no longer prompts or starts mastering.
        assert window.track.source_choice == 'cleaned'
        assert not window.reference_buffers
        window.reference_analyze.click()
        settle()
        assert len(window.reference_buffers) == 4
        assert not window.track.master_confirmed
        window.reference_option_buttons['Fire'].click()
        window.eq_enabled.setChecked(True)
        window.eq_dials[0].setValue(3)
        window.eq_dials[2].setValue(-2)
        assert window.processing_pending()
        # A draft setting cannot silently save or render the old sound.
        window.save_master()
        window.render_video(True)
        assert not window.project.outputs
        window.confirm_master()  # Applies pending EQ, exports WAV, then navigates.
        settle()
        assert window.track.master_confirmed and window.tabs.currentIndex() == 1
        assert not window.processing_pending()
        assert list(window.reference_buffers) == ['Fire']
        assert window.reference_option_buttons['Tape'].isEnabled()
        assert not window.reference_option_buttons['Tape'].ready
        assert window.track.cleanup_mode == 'gentle'
        # Confirmation removes comparison caches; generate again to compare all four.
        assert not list((project.root/'cache').glob('tone-*.wav'))
        window.reference_analyze.click()
        settle()
        window.player.seek(1.5)
        for name in window.reference_buffers:
            window.reference_option_buttons[name].click()
            assert window.player.position == 1.5
            rendered, info, path = window.reference_buffers[name]
            assert path.name.startswith('tone-')
            assert info['cleanup']['mode'] == 'gentle'
            assert tuple(info['eq_gains_db']) == (1.5, 0, -1)
            np.testing.assert_array_equal(window.player.processor(data[:, 72000:72512], 72000), rendered[:, 72000:72512])
        window.confirm_master()
        settle()
        window.save_master()
        settle()
        assert 'Deshimmer-gentle_EQ' in window.track.master
        saved = decode(window.project.path(window.track.master))
        np.testing.assert_allclose(saved, window.player.rendered, atol=2e-7)
        window.only_selected.setChecked(True)
        window.skip_subtitles.setChecked(True)
        window.confirm_subtitles()
        window.confirm_video_settings()
        window.check_all_shorts(True)
        window.start_shorts()
        settle()
        video = window.project.path(window.project.outputs[-1]['path'])
        assert abs(measure(decode(video))['lufs']-measure(saved)['lufs']) < .2
        window.set_project(Project.load(project.root))
        settle()
        assert window.track.cleanup_mode == 'gentle' and window.eq_enabled.isChecked()
        assert list(window.reference_buffers) == ['Tape'] and window.track.master_selection == 'Tape'
        assert window.track.master_confirmed
        # A cleaned input can be confirmed directly without a popup or mastering.
        monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.No)
        window.preview_cleanup()
        settle()
        window.repair_dialog.accept()
        window.choose_source('cleaned', 'gentle')
        settle()
        assert not window.track.master_confirmed and window.track.master_selection == 'Original'
        window.confirm_master()
        settle()
        assert window.track.use_master and window.track.master.startswith('wav_mastering/')
        window.save_master()
        settle()
        assert window.project.outputs[-1]['kind'] == 'audio-cleaned'
        np.testing.assert_allclose(decode(window.project.path(window.project.outputs[-1]['path'])),
                                   window.player.data, atol=2e-7)
        # Choosing raw input and declining mastering also bypasses restoration.
        window.choose_source('original')
        settle()
        assert not window.track.use_master
        np.testing.assert_array_equal(window.player.processor(data[:, :512], 0), data[:, :512])
        window.confirm_master()
        settle()
        assert window.use_master.isChecked() and not window.use_master.isEnabled()
        window.save_master()
        settle()
        output = window.project.path(window.project.outputs[-1]['path'])
        np.testing.assert_allclose(decode(output), data, atol=2e-7)
        # Audition switches instantaneously without committing to video selection.
        window.preview_cleanup()
        settle()
        dialog = window.repair_dialog
        assert isinstance(dialog, RepairAudition)
        dialog.choices[1][0].click()
        assert dialog.player.mastered and window.track.master_selection == 'Original'
        dialog.choices[2][0].click()
        assert dialog.player.rendered is dialog.choices[2][1]
        dialog.accept()
        # EQ-only change reuses expensive restoration and mastering.
        stamp = {p: p.stat().st_mtime_ns for p in (project.root/'cache').glob('reference-*.wav')}
        window.reset_eq()
        window.reference_analyze.click()
        settle()
        assert not window.track.eq_enabled
        assert all(p.stat().st_mtime_ns == t for p, t in stamp.items())
        assert all(value[2].name.startswith('reference-') for value in window.reference_buffers.values())
        assert not window.project.verify_assets()
    finally:
        if window.worker and window.worker.isRunning():
            window.worker.cancel.set()
            window.worker.wait(10000)
        window.close()

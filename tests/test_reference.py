import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import json
import threading
import time
from pathlib import Path
import numpy as np
import pytest
from scipy.io import wavfile
from studio.audio import measure
from studio.media import Cancelled, decode
from studio.project import Project, Track, file_hash
from studio.reference import prepare_reference, comparison_gains, export_reference


@pytest.fixture
def pair(tmp_path):
    rate = 48000
    t = np.arange(rate*4)/rate
    envelope = .65+.3*np.sin(2*np.pi*1.2*t)
    low, high = np.sin(2*np.pi*120*t), np.sin(2*np.pi*3200*t)
    original = np.array([.13*low+.03*high, .12*low+.025*np.sin(2*np.pi*3200*t+.4)])*envelope
    reference = np.array([.1*low+.12*high, .09*low+.1*np.sin(2*np.pi*3200*t+.4)])*envelope
    a, b = tmp_path/'source.wav', tmp_path/'reference.wav'
    wavfile.write(a, rate, original.T.astype(np.float32))
    wavfile.write(b, rate, reference.T.astype(np.float32))
    return a, b


def test_real_reference_pipeline_cache_export_and_loudness(pair, tmp_path):
    source, ref = pair
    cache = tmp_path/'cache'
    path, report = prepare_reference(source, ref, cache)
    data, original = decode(path), decode(source)
    assert data.shape == original.shape
    assert report['after']['true_peak_db'] <= -.95
    assert abs(report['after']['lufs']-report['reference']['lufs']) <= .051
    assert np.sqrt(np.mean((data-original)**2)) > .01
    timestamp = path.stat().st_mtime_ns
    cached, _ = prepare_reference(source, ref, cache)
    assert cached == path and cached.stat().st_mtime_ns == timestamp
    ga, gb = comparison_gains(report['before'], report['after'])
    assert ga <= 1 and gb <= 1
    assert abs(measure(original*ga)['lufs']-measure(data*gb)['lufs']) < .03
    output = tmp_path/'master.wav'
    export_reference(source, ref, output, cache)
    np.testing.assert_allclose(decode(output), data, atol=2e-7)
    mp3 = tmp_path/'master.mp3'
    exported = export_reference(source, ref, mp3, cache)
    assert exported['after']['true_peak_db'] <= -.95
    assert abs(exported['after']['lufs']-report['reference']['lufs']) <= .051
    assert abs(exported['after']['duration']-4) < .03
    # WAV and MP3 with the same stem must retain separate measurement records.
    for path in (output, mp3):
        saved = json.loads(path.with_name(path.name+'.analysis.json').read_text(encoding='utf-8'))
        assert saved['output_sha256'] == file_hash(path)
    canceled = threading.Event()
    canceled.set()
    with pytest.raises(Cancelled):
        export_reference(source, ref, tmp_path/'cancel.wav', cache, cancel=canceled)
    assert not (tmp_path/'cancel.wav').exists()


def test_reference_ui_ab_and_project_restore(pair, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    import studio.app as ui
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(ui.MainWindow, 'save_config', lambda self: None)
    monkeypatch.setattr(ui, 'reference_library', lambda: [{'name': 'Test', 'path': pair[1]}])
    failures = []
    monkeypatch.setattr(ui.MainWindow, 'error', lambda self, message: failures.append(str(message)))
    project = Project.create(tmp_path, 'UI reference')
    project.tracks = [Track(name='Test', audio=project.import_file(pair[0]), duration=4)]
    project.save()
    window = ui.MainWindow(project.root, config_path=tmp_path/'settings.json')

    def settle():
        deadline = time.monotonic()+60
        while time.monotonic() < deadline:
            app.processEvents()
            if not window.worker or not window.worker.isRunning():
                app.processEvents()
                assert not failures, failures
                return
            time.sleep(.01)
        pytest.fail('UI job timed out')

    try:
        settle()
        window.master_engine.setCurrentIndex(0)
        assert window.track.reference and not window.mastered.isEnabled()
        window.prepare_reference_preview()
        settle()
        assert window.track.master_selection == 'Original' and not window.track.use_master
        window.reference_option_buttons['Test'].click()
        assert window.mastered.isEnabled() and window.player.mastered
        assert not window.match.isChecked()
        assert '실제 출력 음량' in window.reference_status.text()
        assert '기준' in window.reference_status.text()
        original = window.player.data
        rendered = window.player.rendered
        window.set_ab(False)
        np.testing.assert_array_equal(window.player.processor(original[:, :512], 0), original[:, :512])
        window.set_ab(True)
        np.testing.assert_array_equal(window.player.processor(original[:, 1024:1536], 1024), rendered[:, 1024:1536])
        window.match.setChecked(True)
        assert np.isfinite(window.player.processor(original[:, :512], 0)).all()
        assert '청취 음량만' in window.reference_status.text()
        # Switching modes must not leak an old processor into the new mode.
        window.master_engine.setCurrentIndex(1)
        window.select_preset('Warm')
        assert not window.player.reference_mode and window.player.board is not None
        window.reference_shortcut.click()
        settle()
        assert not window.match.isChecked()
        assert window.player.rendered is not None
        assert '실제 출력 음량' in window.reference_status.text()
        window.save_project()
        window.set_project(Project.load(project.root))
        settle()
        assert window.player.rendered is not None and window.mastered.isEnabled()
        assert window.track.master_engine == 'reference'
        screenshot = Path(__file__).resolve().parents[1]/'validation'/'ui-reference.png'
        window.show()
        app.processEvents()
        window.grab().save(str(screenshot))
    finally:
        if window.worker and window.worker.isRunning():
            window.worker.cancel.set()
            window.worker.wait(10000)
        window.close()


def test_cancel_running_reference_engine_removes_partial_work(pair, tmp_path):
    event = threading.Event()
    timers = []
    def progress(value):
        if value == .12:
            timer = threading.Timer(.3, event.set)
            timer.start()
            timers.append(timer)
    cache = tmp_path/'cancel-cache'
    try:
        with pytest.raises(Cancelled):
            prepare_reference(*pair, cache, progress=progress, cancel=event)
        assert not list(cache.iterdir())
    finally:
        for timer in timers: timer.cancel()


def test_peak_limiting_reaches_reference_loudness_without_moving_transients(tmp_path):
    from studio.loudness import match_loudness
    rate = 48000
    t = np.arange(rate*5)/rate
    # Quiet sustained music with isolated sharp transients: whole-file peak
    # attenuation would leave this several LU below the requested loudness.
    base = .075*np.sin(2*np.pi*220*t)+.025*np.sin(2*np.pi*2100*t)
    data = np.stack([base, base*.93]).astype(np.float32)
    for center in (rate, 3*rate, len(t)-240):
        pulse = .8*np.exp(-((np.arange(-60, 61)/18)**2))
        data[:, center-60:center+61] += pulse
    source = tmp_path/'transients.wav'
    wavfile.write(source, rate, data.T)
    stats = measure(data)
    target = -12.
    assert stats['lufs']-stats['true_peak_db']-1 < target-3
    output = tmp_path/'calibrated.wav'
    info = match_loudness(source, output, target, source_stats=stats)
    result = decode(output)
    assert result.shape == data.shape
    assert abs(info['after']['lufs']-target) <= .051
    assert info['after']['true_peak_db'] <= -1
    for center in (rate, 3*rate, len(t)-240):
        offset = int(np.argmax(result[0, center-100:center+101]))-100
        assert abs(offset) <= 2
    # MP3 is calibrated after decoding so codec peak overshoot cannot silently
    # force a global trim and reintroduce the loudness deficit.
    mp3 = tmp_path/'calibrated.mp3'
    encoded = match_loudness(source, mp3, target, source_stats=stats,
                             codec=['-c:a', 'libmp3lame', '-b:a', '320k'])
    assert abs(encoded['after']['lufs']-target) <= .051
    assert encoded['after']['true_peak_db'] <= -1


def test_four_presets_one_analysis_selection_export_video_and_reopen(pair, tmp_path, monkeypatch):
    from PIL import Image
    from PySide6.QtWidgets import QApplication, QMessageBox
    import studio.app as ui
    from studio.reference import prepare_reference_set
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(ui.MainWindow, 'save_config', lambda self: None)
    monkeypatch.setattr(QMessageBox, 'information', lambda *args: None)
    rate, ref_data = wavfile.read(pair[1])
    references = {}
    for name, gain in zip(('Universal', 'Fire', 'Clarity', 'Tape'), (1., 1.8, 1.25, 1.5)):
        path = tmp_path/f'{name}.wav'
        wavfile.write(path, rate, (ref_data*gain).astype(np.float32))
        references[name] = path
    monkeypatch.setattr(ui, 'reference_library', lambda: [{'name': name, 'path': path} for name, path in references.items()])
    failures = []
    monkeypatch.setattr(ui.MainWindow, 'error', lambda self, text: failures.append(str(text)))
    project = Project.create(tmp_path, 'Four presets')
    image = tmp_path/'image.png'
    Image.new('RGB', (320, 180), '#182540').save(image)
    project.tracks = [Track(name=f'Song {i}', audio=project.import_file(pair[0]), duration=4,
                            image=project.import_file(image), master_engine='reference', show_subtitles=False)
                      for i in range(2)]
    project.video.visualizer, project.video.encoder = 'none', 'cpu'
    project.save()
    # Cancel after one completed preset; the next click must reuse that result.
    cancel = threading.Event()
    with pytest.raises(Cancelled):
        prepare_reference_set(pair[0], references, project.root/'cache', cancel=cancel,
                              progress=lambda p: cancel.set() if p >= .25 else None)
    first_cache = list((project.root/'cache').glob('reference-*.wav'))
    assert len(first_cache) == 1
    timestamp = first_cache[0].stat().st_mtime_ns
    window = ui.MainWindow(project.root, config_path=tmp_path/'settings.json')

    def settle():
        deadline = time.monotonic()+90
        while time.monotonic() < deadline:
            app.processEvents()
            if not window.worker or not window.worker.isRunning():
                app.processEvents()
                assert not failures, failures
                return
            time.sleep(.01)
        pytest.fail('Four-preset job timed out')

    try:
        settle()
        assert all(window.reference_option_buttons[n].isEnabled() for n in references)
        window.reference_analyze.click()
        settle()
        assert set(window.reference_buffers) == set(references)
        assert first_cache[0].stat().st_mtime_ns == timestamp
        assert window.track.master_selection == 'Original'
        assert not window.player.mastered and not window.track.use_master
        times = {p: p.stat().st_mtime_ns for p in (project.root/'cache').glob('reference-*.wav')}
        window.player.seek(1.25)
        for name in references:
            window.reference_option_buttons[name].click()
            assert window.player.position == 1.25
            assert window.track.master_selection == name and not window.track.master_confirmed
            rendered = window.reference_buffers[name][0]
            np.testing.assert_array_equal(window.player.processor(window.player.data[:, 60000:60512], 60000), rendered[:, 60000:60512])
        assert all(p.stat().st_mtime_ns == stamp for p, stamp in times.items())
        # Confirm writes the chosen WAV automatically and opens subtitles.
        window.reference_option_buttons['Fire'].click()
        window.confirm_master()
        settle()
        chosen = project.path(window.track.master)
        assert chosen.parent.name == 'wav_mastering' and window.tabs.currentIndex() == 1
        count = len(window.project.outputs)
        window.confirm_master()
        settle()
        assert len(window.project.outputs) == count and project.path(window.track.master) == chosen
        window.tabs.setCurrentIndex(2)
        window.only_selected.setChecked(True)
        assert window.use_master.isChecked()
        window.skip_subtitles.setChecked(True)
        window.confirm_subtitles()
        window.confirm_video_settings()
        window.check_all_shorts(True)
        window.start_shorts()
        settle()
        video = window.project.path(window.project.outputs[-1]['path'])
        assert abs(measure(decode(video))['lufs']-measure(decode(chosen))['lufs']) < .2
        assert not window.use_master.isEnabled()
        assert window.track.master_selection == 'Fire' and window.track.master_confirmed
        # Saving uses the selected preset. Selecting Original exports the source.
        window.save_master()
        settle()
        assert 'Fire' in window.track.master
        assert window.track.reference_results['Fire']['master'] == window.track.master
        window.reference_option_buttons['Original'].click()
        assert not window.track.use_master and not window.use_master.isChecked()
        window.confirm_master()
        settle()
        window.save_master()
        settle()
        original_export = window.project.path(window.project.outputs[-1]['path'])
        assert window.project.outputs[-1]['settings']['engine'] == 'original'
        np.testing.assert_allclose(decode(original_export), decode(pair[0]), atol=2e-7)
        # Discarded alternatives must be generated again before selection.
        window.reference_analyze.click()
        settle()
        window.reference_option_buttons['Tape'].click()
        window.confirm_master()
        settle()
        window.save_project()
        # Each song restores its confirmed choice without keeping unused candidates.
        window.select_track(1)
        settle()
        assert window.track.master_selection == 'Original' and not window.track.use_master
        window.set_project(Project.load(project.root))
        settle()
        window.select_track(0)
        settle()
        assert window.track.master_selection == 'Tape' and window.player.mastered
        assert list(window.reference_buffers) == ['Tape'] and window.track.use_master
        assert not window.project.verify_assets()
        window.tabs.setCurrentIndex(0)
        window.show()
        app.processEvents()
        window.grab().save(str(Path(__file__).resolve().parents[1]/'validation'/'ui-four-presets.png'))
    finally:
        if window.worker and window.worker.isRunning():
            window.worker.cancel.set()
            window.worker.wait(10000)
        window.close()

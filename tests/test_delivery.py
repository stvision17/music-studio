import numpy as np
import pytest
import soundfile as sf
from studio.project import Project, Track, file_hash
from studio.confirmation import confirm_wav
from studio.media import decode
from test_project_workflow import editor


@pytest.mark.parametrize('spikes', [False, True])
def test_constant_gain_and_peak_ceiling(tmp_path, spikes):
    project = Project.create(tmp_path, 'delivery')
    t = np.arange(48000*3)/48000
    x = .08*np.sin(t*2*np.pi*440)
    if spikes: x[48000:48020] = .95
    source = tmp_path/'source.wav'
    sf.write(source, np.stack([x, x], axis=1), 48000, subtype='PCM_24')
    track = Track(name='song', audio=project.import_file(source), delivery_mode='streaming')
    before_hash = file_hash(source)
    path, report, reused = confirm_wav(project, track, source)
    assert not reused
    assert report['after']['true_peak_db'] <= -1.5
    assert report['delivery']['peak_limited'] == spikes
    if not spikes: assert report['after']['lufs'] == pytest.approx(-14, abs=.05)
    else: assert report['after']['lufs'] < -14
    # A single constant multiplier preserves every passage's relative dynamics.
    original, actual = decode(source), decode(path)
    gain = 10**(report['delivery']['gain_db']/20)
    assert np.max(abs(actual-original*gain)) < 3e-7
    project.record_output(path, 'master', report)
    assert confirm_wav(project, track, source)[2]
    track.delivery_mode = 'keep'
    kept, keep_report, reused = confirm_wav(project, track, source)
    assert not reused and kept != path
    assert np.max(abs(decode(kept)-original)) < 2e-7
    assert file_hash(source) == before_hash


def test_delivery_mode_is_per_track_and_invalidates_confirmation(editor, tmp_path):
    window, settle, app = editor
    first = window.track
    window.delivery_mode.setCurrentIndex(window.delivery_mode.findData('streaming'))
    window.show()
    window.resize(1420, 980)
    app.processEvents()
    window.master_scroll.verticalScrollBar().setValue(window.master_scroll.verticalScrollBar().maximum())
    app.processEvents()
    window.grab().save(str(tmp_path/'streaming-option.png'))
    window.confirm_master(); settle()
    assert first.master_confirmed and first.confirmed_report['delivery_mode'] == 'streaming'
    window.select_track(1); settle()
    assert window.delivery_mode.currentData() == 'keep'
    window.select_track(0); settle()
    assert window.delivery_mode.currentData() == 'streaming'
    window.delivery_mode.setCurrentIndex(window.delivery_mode.findData('keep'))
    assert not first.master_confirmed
    window.save_project()
    assert Project.load(window.project.root).tracks[0].delivery_mode == 'keep'
    window.confirm_master(); settle()
    assert first.confirmed_report['delivery_mode'] == 'keep'


def test_streaming_does_not_clip_float_source_before_gain(tmp_path):
    project = Project.create(tmp_path, 'float source')
    t = np.arange(48000)/48000
    samples = 1.1*np.sin(2*np.pi*440*t)
    source = tmp_path/'float.wav'
    sf.write(source, np.stack([samples, samples], axis=1), 48000, subtype='FLOAT')
    track = Track(name='float', delivery_mode='streaming')
    path, report, _ = confirm_wav(project, track, source)
    gain = 10**(report['delivery']['gain_db']/20)
    assert np.max(abs(decode(path)-decode(source)*gain)) < 3e-7
    track.delivery_mode = 'keep'
    kept, _, _ = confirm_wav(project, track, source)
    assert np.array_equal(decode(kept), decode(source))

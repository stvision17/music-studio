import threading
import time
import numpy as np
import pytest
from studio import autotune, media
from studio.autotune_ui import AutotuneDialog
from test_project_workflow import editor


def test_pitch_targets_and_unvoiced():
    f0 = np.array([0., 450., 450., 450.])
    result = autotune.target_pitch(f0, strength=1.)
    assert result[0] == 0
    assert result[1:] == pytest.approx([440]*3)
    assert autotune.target_pitch(np.array([277.18]), key=0, scale='major', strength=1)[0] == pytest.approx(261.626, rel=.001)


def test_actual_pitch_correction_and_length():
    t = np.arange(48000*2)/48000
    tone = sum(.1/k*np.sin(2*np.pi*450*k*t) for k in range(1, 6))
    vocal = np.array([tone, tone], np.float32)
    result = autotune.correct(vocal, strength=1.)
    assert result.shape == vocal.shape and np.isfinite(result).all()
    segment = result[0, 24000:72000]
    spectrum = abs(np.fft.rfft(segment*np.hanning(len(segment))))
    peak = np.argmax(spectrum)*48000/len(segment)
    assert peak == pytest.approx(440, abs=2)
    assert np.array_equal(autotune.correct(vocal, strength=0), vocal)
    cancel = threading.Event(); cancel.set()
    with pytest.raises(media.Cancelled): autotune.correct(vocal, cancel=cancel)


def test_mix_keeps_alignment_and_protects_peaks():
    vocal = np.zeros((2, 100)); vocal[:, 40] = .8
    backing = np.zeros((2, 150)); backing[:, 40] = .8
    result, gain = autotune.mix(vocal, backing)
    assert result.shape == (2, 150) and np.argmax(result[0]) == 40
    assert np.max(result) == pytest.approx(.94) and gain < 1


def test_continuous_correction_has_no_chunk_clicks_and_keeps_silence_and_stereo():
    t = np.arange(48000*10)/48000
    tone = .2*np.sin(2*np.pi*450*t)
    envelope = np.minimum(1, np.maximum(0, (t-.5)/.05))*np.minimum(1, np.maximum(0, (9.5-t)/.05))
    tone *= envelope
    source = np.array([tone, tone], np.float32)
    corrected = autotune.correct(source, strength=1.)
    assert np.array_equal(corrected[0], corrected[1])
    assert np.max(abs(corrected[:, :4800])) < 1e-5
    assert np.max(abs(corrected[:, -4800:])) < 1e-5
    # Former independently synthesized 8-second joins must not create clicks.
    around_join = corrected[0, 8*48000-4800:8*48000+4800]
    assert np.max(abs(np.diff(around_join))) < .04
    # A steady test vowel's fundamental must not become broadband buzzing.
    segment = corrected[0, 2*48000:4*48000]
    energy = abs(np.fft.rfft(segment*np.hanning(len(segment))))**2
    frequency = np.fft.rfftfreq(len(segment), 1/48000)
    assert energy[frequency > 2000].sum()/energy.sum() < .001


def test_popup_gate_process_register_and_existing_import(editor, tmp_path):
    import soundfile as sf
    window, settle, app = editor
    vocal = tmp_path/'voice.wav'; backing = tmp_path/'back.wav'
    t = np.arange(48000)/48000
    sf.write(vocal, .2*np.sin(2*np.pi*450*t), 48000)
    sf.write(backing, .1*np.sin(2*np.pi*110*t), 48000)
    dialog = AutotuneDialog(window)
    errors = []
    dialog.error = errors.append
    def wait():
        deadline = time.monotonic()+30
        while dialog.worker and time.monotonic() < deadline:
            app.processEvents(); time.sleep(.01)
        app.processEvents()
        assert dialog.worker is None and not errors, errors
    assert not dialog.register_button.isEnabled()
    dialog.set_path(0, vocal); dialog.set_path(1, backing)
    assert not dialog.register_button.isEnabled()
    dialog.process(); wait()
    assert dialog.register_button.isEnabled()
    dialog.scale.setCurrentIndex(1)
    assert not dialog.register_button.isEnabled()
    dialog.process(); wait()
    dialog.name.setText('vocal')  # Reserved filename must not overwrite stems.
    dialog.show(); app.processEvents()
    dialog.grab().save(str(tmp_path/'autotune-popup.png'))
    dialog.register(); wait()
    assert dialog.output.is_file()
    assert (dialog.output.parent/'vocal.wav').read_bytes() == vocal.read_bytes()
    assert (dialog.output.parent/'backing.wav').read_bytes() == backing.read_bytes()
    count = len(window.project.tracks)
    window.add_audio([str(dialog.output)]); settle()
    assert len(window.project.tracks) == count+1
    assert not window.track.master_confirmed
    dialog.deleteLater()

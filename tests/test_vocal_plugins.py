import time
import threading
import numpy as np
import pytest
import soundfile as sf
from studio import vocal_plugins as vp, media
from studio.autotune_ui import AutotuneDialog
from test_project_workflow import editor


@pytest.mark.parametrize('engine', list(vp.NAMES))
def test_installed_engine_correction_and_scale(engine):
    if not vp.find_plugin(engine): pytest.skip('Optional VST3 is not installed')
    from pedalboard import load_plugin
    plugin = load_plugin(str(vp.find_plugin(engine)))
    values = vp.configure(plugin, engine, 2, 'major', 1.)
    note_name = 'allow_c' if engine == 'graillon' else 'c'
    assert values[note_name] == 'False'
    t = np.arange(3*48000)/48000
    x = sum(.1/k*np.sin(2*np.pi*450*k*t) for k in range(1, 6))
    vocal = np.array([x,x], np.float32)
    output, report = vp.process(vocal, engine, strength=1.)
    assert output.shape == vocal.shape and np.isfinite(output).all()
    segment = output[0, 48000:96000]
    spectrum = abs(np.fft.rfft(segment*np.hanning(len(segment))))
    assert np.argmax(spectrum) == pytest.approx(440, abs=3)
    assert report['plugin_sha256'] and report['parameters']
    assert np.array_equal(vp.process(vocal, engine, strength=0)[0], vocal)
    cancel = threading.Event(); cancel.set()
    with pytest.raises(media.Cancelled): vp.process(vocal, engine, cancel=cancel)


def test_missing_plugin_does_not_use_custom_engine(monkeypatch):
    monkeypatch.setattr(vp, 'find_plugin', lambda engine: None)
    with pytest.raises(ValueError, match='VST3'):
        vp.process(np.zeros((2, 48000), np.float32), 'graillon')


def test_popup_can_switch_both_plugins(editor, tmp_path, monkeypatch):
    if not all(vp.find_plugin(e) for e in vp.NAMES): pytest.skip('Both plugins required')
    window, settle, app = editor
    dialog = AutotuneDialog(window)
    errors = []
    dialog.error = errors.append
    t = np.arange(48000)/48000
    for i, hz in enumerate([450, 110]):
        path = tmp_path/f'{i}.wav'
        sf.write(path, .1*np.sin(2*np.pi*hz*t), 48000)
        dialog.set_path(i, path)
    try:
        dialog.process()
        deadline = time.monotonic()+30
        while dialog.worker and time.monotonic()<deadline:
            app.processEvents(); time.sleep(.01)
        assert not dialog.worker and not errors, errors
        assert set(dialog.results) == {'original', 'graillon', 'mautopitch'}
        monkeypatch.setattr(dialog.player, 'play', lambda: setattr(dialog.player, 'playing', True))
        for engine in vp.NAMES:
            dialog.player.seek(.4)
            dialog.player.play()
            dialog.engine.setCurrentIndex(dialog.engine.findData(engine))
            assert dialog.player.position == pytest.approx(.4)
            assert dialog.player.playing
            assert dialog.worker is None
            assert dialog.register_button.isEnabled()
            assert dialog.result['settings']['plugin_report']['engine'] == vp.NAMES[engine]
            dialog.show(); app.processEvents()
            dialog.grab().save(str(tmp_path/f'{engine}-popup.png'))
        dialog.audition.setCurrentIndex(1)
        assert dialog.player.position == pytest.approx(.4)
        assert dialog.player.playing
        chosen = dialog.result['after'].copy()
        dialog.register()
        deadline = time.monotonic()+30
        while dialog.worker and time.monotonic()<deadline:
            app.processEvents(); time.sleep(.01)
        assert not dialog.worker and not errors
        import json
        assert json.loads((dialog.output.parent/'settings.json').read_text(encoding='utf-8'))['engine'] == 'mautopitch'
        assert np.max(abs(media.decode(dialog.output)-chosen)) < 3e-7
    finally:
        if dialog.worker:
            dialog.worker.cancel.set()
            dialog.worker.wait(10000)
            app.processEvents()
        dialog.close()

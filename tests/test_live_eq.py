import numpy as np
from pedalboard import Pedalboard
from PySide6.QtWidgets import QApplication

from studio.audio import measure
from studio.finishing import audition_eq, tone_filters
from studio.widgets import AudioPlayer
from studio.workflow import progress_label
from studio.project import Project
from test_project_workflow import editor


def sound(seconds=2):
    t = np.arange(round(seconds*48000))/48000
    x = .08*(np.sin(2*np.pi*60*t)+np.sin(2*np.pi*1800*t)+np.sin(2*np.pi*12000*t))
    return np.stack([x, .8*x]).astype(np.float32)


def level(data, hz):
    data = data[:, 9600:]
    t = np.arange(data.shape[1])/48000
    return abs(np.mean(data[0]*np.exp(-2j*np.pi*hz*t)))*2


def test_streaming_eq_changes_frequency_balance_without_mutating_audio():
    raw = sound()
    original = raw.copy()
    chain = audition_eq((3, 0, -3), (0, 0, 0))
    live = np.concatenate([chain(raw[:, i:i+512], 48000, reset=False)
                           for i in range(0, raw.shape[1], 512)], axis=1)
    assert live.shape == raw.shape and np.isfinite(live).all()
    assert 20*np.log10(level(live, 60)/level(raw, 60)) > 2.5
    assert 20*np.log10(level(live, 12000)/level(raw, 12000)) < -2.3
    np.testing.assert_array_equal(raw, original)
    offline = audition_eq((3, 0, -3), (0, 0, 0))(raw, 48000, reset=False)
    np.testing.assert_allclose(live, offline, atol=2e-6)
    assert audition_eq((3, 0, -3), (3, 0, -3)) is None


def test_existing_eq_is_compensated_and_loud_preview_is_peak_protected():
    raw = sound()
    baked = Pedalboard(tone_filters((3, -2, 1)))(raw, 48000)
    preview = audition_eq((0, 0, 0), (3, -2, 1))(baked, 48000)
    # Cascaded float32 IIR filters have a small rounding residual. Verify the
    # compensated tone response and residual level instead of bitwise identity.
    residual = np.sqrt(np.mean((preview[:, 9600:]-raw[:, 9600:])**2))
    assert residual/np.sqrt(np.mean(raw[:, 9600:]**2)) < .001
    for hz in (60, 1800, 12000):
        assert abs(20*np.log10(level(preview, hz)/level(raw, hz))) < .02
    loud = audition_eq((3, 3, 3), (0, 0, 0))(raw*8, 48000)
    assert np.isfinite(loud).all()
    assert np.abs(loud).max() <= 10**(-1.5/20)+2e-6


def test_player_eq_switch_keeps_cursor_crossfades_and_original_bypasses():
    app = QApplication.instance() or QApplication([])
    player = AudioPlayer()
    raw = sound()
    player.reference_mode = True
    player.load(raw, measure(raw))
    player.rendered = raw*.9
    player.rendered_metrics = measure(player.rendered)
    player.mastered = True
    player.configure()
    before = player.processor
    player.position = .5
    player.write_position = 24000
    player.playing = True  # Exercise configuration without opening the user's speaker.
    player.set_equalizer((3, 0, -3))
    assert player.position == .5 and player.write_position == 24000
    assert player.previous_processing is before and player.fade_at == 0
    assert player.live_eq_active
    at = 24000
    changed = player.processor(raw[:, at:at+4096], at)
    assert not np.allclose(changed, player.rendered[:, at:at+4096])
    class Sink:
        def processedUSecs(self): return 0
        def bytesFree(self): return 512*8
    class Writer:
        def __init__(self): self.blocks = []
        def write(self, block):
            self.blocks.append(block)
            return len(block)
    player.sink, player.io = Sink(), Writer()
    player.origin = player.position
    player.frame_bytes, player.float_output, player.pending = 8, True, b''
    for _ in range(3):
        player.tick()
    assert player.write_position == at+512*3
    assert player.previous_processing is None
    output = np.frombuffer(b''.join(player.io.blocks), dtype='<f4')
    assert output.size == 512*3*2 and np.isfinite(output).all()
    assert np.abs(output).max() <= 1
    player.sink = None
    player.mastered = False
    player.configure()
    assert not player.live_eq_active
    np.testing.assert_array_equal(player.processor(raw[:, at:at+512], at), raw[:, at:at+512])
    player.playing = False
    player.stop()


def test_gui_eq_is_immediate_without_jobs_and_waiting_is_per_song(editor, monkeypatch):
    window, settle, app = editor
    first, second = window.project.tracks
    assert progress_label(first) == progress_label(second) == '대기'
    assert all('대기' in window.tabs.tabText(i) for i in range(3))
    # A generated reference buffer suffices to test the live path, independently
    # of expensive matching (the existing finishing integration test covers that).
    raw = window.player.data
    rendered = raw*.8
    stats = measure(rendered)
    info = {'after': stats, 'reference': stats}
    first.reference_results['Fire'] = {'reference': first.audio}
    window.reference_buffers['Fire'] = rendered, info, window.project.path(first.audio)
    window.add_reference_option('Fire')
    window.select_master_option('Fire')
    assert progress_label(first) == '마스터링 작업중'
    assert progress_label(second) == '대기'
    window.player.seek(.25)
    with monkeypatch.context() as patch:
        patch.setattr(window, 'job', lambda *a, **k: (_ for _ in ()).throw(AssertionError('EQ must not launch a worker')))
        window.eq_enabled.setChecked(True)
        window.eq_dials[0].setValue(6)
        assert window.player.live_eq_active
        assert window.player.position == .25
        assert '실시간' in window.processing_note.text()
        assert 'EQ 변경 전' in window.metrics.text()
        changed = window.player.processor(raw[:, 12000:18000], 12000)
        assert not np.allclose(changed, rendered[:, 12000:18000])
        window.eq_enabled.setChecked(False)
        assert not window.player.live_eq_active
        np.testing.assert_array_equal(window.player.processor(raw[:, :512], 0), rendered[:, :512])
        window.eq_enabled.setChecked(True)
        window.select_master_option('Original')
        assert not window.player.live_eq_active
        np.testing.assert_array_equal(window.player.processor(raw[:, :512], 0), raw[:, :512])
    window.select_track(1)
    settle()
    assert progress_label(second) == '대기'
    assert not window.eq_enabled.isChecked() and not window.player.live_eq_active
    window.save_project()
    assert not Project.load(window.project.root).tracks[1].master_started

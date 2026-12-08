import copy
import numpy as np
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from studio.project import Cue, VideoSettings
from studio.workflow import subtitle_signature
from studio.visuals import visualizer_paths
from studio.widgets import VideoCanvas
from test_video_parity import pixels
from test_project_workflow import editor


def test_caption_layout_preview_is_visible_before_first_cue_and_updates(tmp_path):
    app = QApplication.instance() or QApplication([])
    source = tmp_path/'background.png'
    Image.new('RGB', (360, 640), '#202020').save(source)
    canvas = VideoCanvas()
    canvas.resize(360, 640)
    canvas.output_size = (1080, 1920)
    canvas.set_image(source)
    canvas.settings = VideoSettings(font_size_pt=24, y=50, visualizer='none', outline=0, shadow_enabled=False)
    canvas.cues = [Cue(5, 9, '자막 미리보기')]
    canvas.layout_preview = True
    canvas.show()
    app.processEvents()
    small = pixels(canvas)
    assert canvas.caption_position() == 5.2
    assert (small[:, :, 0] > 100).sum() > 30
    canvas.settings.font_size_pt = 60
    canvas.update()
    app.processEvents()
    assert (pixels(canvas)[:, :, 0] > 100).sum() > (small[:, :, 0] > 100).sum()*2
    canvas.playing = True
    canvas.update()
    app.processEvents()
    assert canvas.caption_position() == 0
    assert (pixels(canvas)[:, :, 0] > 100).sum() == 0
    canvas.position = 6
    canvas.update()
    app.processEvents()
    assert canvas.caption_position() == 6
    assert (pixels(canvas)[:, :, 0] > 100).sum() > 30
    canvas.close()


def test_effect_width_controls_bars_and_wave():
    audio = np.zeros((2, 48000), dtype=np.float32)
    for mode in ('bars', 'wave'):
        settings = VideoSettings(visualizer=mode, visualizer_thickness=8)
        paths = visualizer_paths(audio, 0, settings, 1080, 1920)
        p = np.asarray(paths[0])
        assert np.ptp(p[:, 1]) == 8
        if mode == 'bars': assert np.ptp(p[:, 0]) == 8


def test_steps_are_per_song_and_export_history_are_independent(editor):
    window, settle, app = editor
    assert [window.tabs.isTabEnabled(i) for i in range(5)] == [True, False, False, True, True]
    window.tabs.setCurrentIndex(2)
    assert window.tabs.currentIndex() == 0
    window.confirm_master()
    settle()
    assert window.tabs.currentIndex() == 1
    assert not window.tabs.isTabEnabled(2)
    window.skip_subtitles.setChecked(True)
    window.confirm_subtitles()
    assert window.tabs.currentIndex() == 2 and window.tabs.isTabEnabled(2)
    window.select_track(1)
    settle()
    assert [window.tabs.isTabEnabled(i) for i in range(5)] == [True, False, False, True, True]
    window.tabs.setCurrentIndex(3)
    window.clear_selection()
    assert window.tabs.currentIndex() == 3
    assert [window.tabs.isTabEnabled(i) for i in range(5)] == [False, False, False, True, True]
    window.tabs.setCurrentIndex(4)
    assert window.tabs.currentIndex() == 4


def test_completed_songs_stay_listed_sorted_after_export_and_reset(editor):
    window, settle, app = editor
    first, second = window.project.tracks
    first.name, second.name = '가 노래', '나 노래'
    first.registered_at, second.registered_at = '2026-10-20T10:00:00+09:00', '2026-10-21T10:00:00+09:00'
    for track in (first, second):
        track.master_confirmed = track.subtitle_skipped = True
        track.master = track.audio
        track.subtitle_confirmed = subtitle_signature(track)
    window.project.outputs.append({'kind': 'shorts', 'path': 'short_mov/old.mp4', 'settings': {'track': first.id}})
    window.refresh_production()
    def ids(listing):
        return [listing.item(i).data(Qt.ItemDataRole.UserRole) for i in range(listing.count())]
    assert ids(window.short_ready) == ids(window.playlist_available) == [second.id, first.id]
    assert '영상 설정 확인 필요' in window.short_ready.item(0).text()
    window.production_sort.setCurrentIndex(2)
    assert ids(window.short_ready) == [first.id, second.id]
    window.playlist_available.selectAll()
    window.append_playlist()
    order = copy.copy(window.project.playlist['tracks'])
    window.production_sort.setCurrentIndex(0)
    assert window.project.playlist['tracks'] == order
    window.project.replace_active_tracks([])
    window.clear_selection()
    window.refresh_production()
    assert ids(window.short_ready) == [second.id, first.id]


def test_confirmed_master_can_reopen_without_reference_catalog(editor):
    window, settle, app = editor
    window.confirm_master()
    settle()
    track = window.track
    track.master_selection = 'Universal'
    track.reference_results = {}
    track.reference = ''
    track.confirmed_report = {}
    window.save_project()
    window.select_track(1)
    settle()
    window.select_track(0)
    settle()
    assert window.track.master_confirmed
    assert window.track.master_selection == 'Universal'
    assert window.player.rendered is not None

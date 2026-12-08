import copy
import json
import time
from dataclasses import asdict

from PIL import Image

from studio import app as ui
from studio.project import Project, Track, ensure_profiles
from studio.workflow import subtitle_signature, video_signature, video_ready, ready_for_export
from test_project_workflow import editor


def test_completed_profiles_keep_settings_and_export_readiness_after_other_song_edits(editor, tmp_path):
    window, settle, app = editor
    first, second = window.project.tracks
    image = tmp_path/'cover.png'
    Image.new('RGB', (80, 120), '#224466').save(image)
    first.master = first.audio
    first.master_confirmed = True
    first.subtitle_skipped = True
    first.subtitle_confirmed = subtitle_signature(first)
    snapshots = {}
    for mode, kind in enumerate(('shorts', 'playlist')):
        window.video_mode.setCurrentIndex(mode)
        profile = ensure_profiles(first)[kind]
        profile.image = window.project.import_file(image, folder='short_img' if mode == 0 else 'ply_img')
        window.font_size.setValue(24+mode*10)
        window.viz_width.setValue(35+mode*15)
        window.title_editors['title']['text'].setPlainText('Keep this title '+kind)
        profile.confirmed = video_signature(first, kind)
        assert ready_for_export(window.project, first, kind)
        snapshots[kind] = copy.deepcopy(asdict(profile))
    window.save_project()
    window.select_track(1)
    settle()
    for mode, kind in enumerate(('shorts', 'playlist')):
        window.video_mode.setCurrentIndex(mode)
        window.font_size.setValue(88)
        window.viz_width.setValue(90)
        window.title_editors['title']['font_size_pt'].setValue(111)
        window.title_editors['title']['text'].setPlainText('Different song')
    window.select_track(0)
    settle()
    for mode, kind in enumerate(('shorts', 'playlist')):
        window.video_mode.setCurrentIndex(mode)
        assert asdict(window.active_profile()) == snapshots[kind]
        assert video_ready(first, kind) and ready_for_export(window.project, first, kind)
    window.save_project()
    root, config = window.project.root, window.config_path
    window.close()
    reopened = ui.MainWindow(root, config_path=config)
    try:
        deadline = time.monotonic()+30
        while reopened.worker.isRunning() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        app.processEvents()
        assert not reopened.worker.isRunning()
        for mode, kind in enumerate(('shorts', 'playlist')):
            reopened.video_mode.setCurrentIndex(mode)
            assert asdict(reopened.active_profile()) == snapshots[kind]
            assert ready_for_export(reopened.project, reopened.track, kind)
    finally:
        reopened.close()


def test_legacy_saved_profiles_are_treated_as_individual_work(tmp_path):
    project = Project.create(tmp_path, 'Legacy settings')
    track = Track(name='Existing work')
    profile = ensure_profiles(track)['shorts']
    profile.settings.visualizer_width = 43
    profile.settings.title.text = 'Existing title'
    project.tracks = [track]
    project.save()
    path = project.root/'project.json'
    payload = json.loads(path.read_text(encoding='utf-8'))
    for saved in payload['tracks'][0]['video_profiles'].values():
        saved.pop('settings_initialized')
        saved.pop('preview_layout')
    path.write_text(json.dumps(payload), encoding='utf-8')
    restored = Project.load(path).tracks[0].video_profiles['shorts']
    assert restored.settings_initialized
    assert restored.settings.visualizer_width == 43
    assert restored.settings.title.text == 'Existing title'

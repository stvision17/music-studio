import copy
from dataclasses import asdict

from PIL import Image
from PySide6.QtWidgets import QPushButton

from studio.project import Track, Project, ensure_profiles
from studio.track_library import LibraryEntry
from studio.video_templates import recent_profiles
from studio.workflow import video_signature, subtitle_signature
from test_project_workflow import editor


def completed(project, name, date, kind='shorts'):
    track = Track(name=name, registered_at=date)
    profile = ensure_profiles(track)[kind]
    profile.settings.visualizer_width = 44
    profile.settings.title.text = 'Do not copy title'
    profile.settings.subtitle.text = 'Do not copy subtitle'
    profile.confirmed = video_signature(track, kind)
    profile.confirmed_at = date
    return LibraryEntry(project, track)


def test_recent_five_filter_by_format_exclude_self_and_fall_back_to_registration(tmp_path):
    project = Project.create(tmp_path, 'Templates')
    entries = [completed(project, f'Example {i}', f'2026-10-{i+1:02}T10:00:00+09:00') for i in range(7)]
    entries[6].track.video_profiles['shorts'].confirmed_at = ''
    playlist = completed(project, 'Playlist', '2026-11-01T10:00:00+09:00', 'playlist')
    entries.append(playlist)
    assert [e.track.name for e in recent_profiles(entries, 'shorts')] == [f'Example {i}' for i in (6, 5, 4, 3, 2)]
    assert recent_profiles(entries, 'playlist') == [playlist]
    assert recent_profiles(entries[:2], 'shorts', entries[1].key) == [entries[0]]
    entries[0].track.video_profiles['shorts'].settings.visualizer_width = 20
    assert recent_profiles(entries[:1], 'shorts') == []  # Modified after confirmation.


def test_select_completed_template_copies_settings_only_and_preserves_source(editor, tmp_path):
    window, settle, app = editor
    project, target = window.project, window.track
    window.config['library'] = str(project.root.parent)
    short = completed(project, 'Short template', '2026-10-20T10:00:00+09:00')
    playlist = completed(project, 'Playlist template', '2026-10-21T10:00:00+09:00', 'playlist')
    project.archived_tracks.extend([short.track, playlist.track])
    for entry, kind in ((short, 'shorts'), (playlist, 'playlist')):
        source = entry.track.video_profiles[kind]
        source.settings.title.font_size_pt = 75
        source.settings.visualizer_color = '#ab1234'
        source.settings.visualizer_shadow_size = 6
        source.show_subtitles = False
        source.preview_layout = False
        source.confirmed = video_signature(entry.track, kind)
    project.save()
    assert not any(b.text() == 'SRT 불러오기' for b in window.tabs.widget(2).findChildren(QPushButton))
    for mode, kind, entry in ((0, 'shorts', short), (1, 'playlist', playlist)):
        window.video_mode.setCurrentIndex(mode)
        current = window.active_profile()
        current.settings.title.text = 'My title '+kind
        current.settings.subtitle.text = 'My subtitle '+kind
        image = tmp_path/(kind+'.png')
        Image.new('RGB', (64, 96), '#334466').save(image)
        current.image = project.import_file(image, folder='short_img' if mode == 0 else 'ply_img')
        own_image = current.image
        window.refresh_video_templates()
        assert [e.track.name for e in window.video_template_entries] == [entry.track.name]
        before = copy.deepcopy(asdict(entry.track))
        window.video_templates.activated.emit(1)
        assert current.image == own_image
        assert current.settings.title.text == 'My title '+kind
        assert current.settings.subtitle.text == 'My subtitle '+kind
        expected = asdict(entry.track.video_profiles[kind].settings)
        expected['title']['text'] = current.settings.title.text
        expected['subtitle']['text'] = current.settings.subtitle.text
        assert asdict(current.settings) == expected
        assert not current.show_subtitles and not current.preview_layout
        assert not current.confirmed and current.settings_initialized
        assert asdict(entry.track) == before
        assert window.config['video_options'][kind]['visualizer_color'] == '#ab1234'
        restored = Project.load(project.root).tracks[0].video_profiles[kind]
        assert asdict(restored) == asdict(current)


def test_confirmation_records_time_and_old_project_remains_loadable(editor, tmp_path):
    window, settle, app = editor
    track = window.track
    track.master_confirmed = True
    track.master = track.audio
    track.subtitle_skipped = True
    track.subtitle_confirmed = subtitle_signature(track)
    image = tmp_path/'cover.png'
    Image.new('RGB', (64, 96)).save(image)
    window.active_profile().image = window.project.import_file(image)
    window.confirm_video_settings()
    assert window.active_profile().confirmed_at
    assert Project.load(window.project.root).tracks[0].video_profiles['shorts'].confirmed_at == window.active_profile().confirmed_at
    source = completed(window.project, '최근 쇼츠 설정 예제', '2026-10-21T10:00:00+09:00')
    window.project.archived_tracks.append(source.track)
    window.config['library'] = str(window.project.root.parent)
    window.refresh_video_templates()
    window.tabs.setCurrentIndex(2)
    window.show()
    for width, height in ((1420, 980), (1100, 780)):
        window.resize(width, height)
        app.processEvents()
        assert window.video_templates.isVisible()
        assert window.video_templates.width() >= 200
        window.grab().save(str(tmp_path/f'video-settings-{width}.png'))

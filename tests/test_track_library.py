import copy
import json
from dataclasses import asdict
from pathlib import Path

from PIL import Image
from PySide6.QtCore import Qt, QLockFile
from PySide6.QtWidgets import QMessageBox, QFileDialog

from studio.project import Project, Track, Cue, file_hash
from studio.workflow import progress_label, subtitle_signature
from studio.track_library import scan_library, delete_bundles, deletion_plan
from studio.subtitle_library import subtitle_versions
from test_project_workflow import editor


def choose(window, track_id, root=None):
    root = root or window.project.root
    window.refresh_library(reload=True)
    window.history_table.clearSelection()
    for i in range(window.history_table.rowCount()):
        key = window.history_table.item(i, 0).data(Qt.ItemDataRole.UserRole)
        if key == (str(root), track_id):
            window.history_table.selectRow(i)
            return i
    raise AssertionError(f'Missing library row {track_id}')


def test_individual_status_ignores_open_page_and_video_profiles(editor):
    window, settle, app = editor
    window.config['library'] = str(window.project.root.parent)
    first, second = window.project.tracks
    window.confirm_master()
    settle()
    assert progress_label(first) == '자막 작업중'
    assert progress_label(second) == '대기'
    for page in (1, 2, 3, 4, 0):
        window.tabs.setCurrentIndex(page)
        assert '대기' in window.track_list.item(1).text()
    first.cues = [Cue(.1, .8, '첫 음원만 완료')]
    first.lyrics = '첫 음원만 완료'
    window.populate_cues()
    window.confirm_subtitles()
    assert progress_label(first) == '전체 완료'
    assert progress_label(second) == '대기'
    for profile in first.video_profiles.values():
        profile.settings.color = '#FF0000'
        profile.confirmed = ''
    window.changed()
    assert '전체 완료' in window.track_list.item(0).text()
    assert '쇼츠' not in window.track_list.item(0).text()
    window.tabs.setCurrentIndex(4)
    row = choose(window, first.id)
    assert window.history_table.item(row, 1).text() == '전체 완료'
    window.select_track(1)
    settle()
    assert progress_label(first) == '전체 완료'
    assert progress_label(second) == '대기'
    first.cues[0].text = '완료 후 수정'
    window.changed()
    assert '자막 작업중' in window.track_list.item(0).text()
    assert '대기' in window.track_list.item(1).text()


def test_reset_reopen_and_same_audio_restore_exact_song(editor, monkeypatch):
    window, settle, app = editor
    window.config['library'] = str(window.project.root.parent)
    first = window.track
    window.confirm_master()
    settle()
    first.cues = [Cue(.1, .8, '계속 보관')]
    first.lyrics = '계속 보관'
    window.populate_cues()
    window.confirm_subtitles()
    source = window.project.path(first.audio)
    original_id, master = first.id, first.master
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.StandardButton.Yes)
    window.reset_project()
    settle()
    assert not window.project.tracks
    assert len(window.project.archived_tracks) == 2
    window.set_project(Project.load(window.project.root))
    settle()
    assert not window.project.tracks and window.track_list.count() == 0
    assert window.history_table.rowCount() == 2
    window.add_audio([str(source), str(source)])
    settle()
    assert len(window.project.tracks) == 1
    assert window.track.id == original_id and window.track.master == master
    assert window.track.cues[0].text == '계속 보관'
    assert progress_label(window.track) == '전체 완료'
    window.reset_project()
    settle()
    choose(window, original_id)
    window.resume_history_button.click()
    settle()
    assert len(window.project.tracks) == 1 and window.track.id == original_id
    assert window.tabs.currentIndex() == 2


def test_delete_ui_is_confirmed_persistent_and_reimport_starts_new(editor, monkeypatch):
    window, settle, app = editor
    project = window.project
    window.config['library'] = str(project.root.parent)
    # Keep one song; the other is an independently retained duplicate of its source.
    first, second = project.tracks
    window.confirm_master()
    settle()
    first.cues = [Cue(.1, .8, '지울 가사')]
    first.lyrics = '지울 가사'
    window.populate_cues()
    window.confirm_subtitles()
    master, subtitle = project.path(first.master), project.path(first.subtitle_output)
    project.snapshot('completed')
    source = project.path(first.audio)
    external = project.assets[first.audio]['original_path']
    protected_digest = file_hash(source)
    before = project.root/'history'/'external-backup.json'
    before.write_text(json.dumps({'tracks': [asdict(first)], 'video': asdict(project.video)}), encoding='utf-8')
    choose(window, first.id)
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.StandardButton.No)
    window.delete_history_button.click()
    assert master.is_file() and first in project.tracks
    choose(window, first.id)
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.StandardButton.Yes)
    window.delete_history_button.click()
    settle()
    assert first.id in project.deleted_track_ids
    assert [t.id for t in project.all_tracks] == [second.id]
    assert not master.exists() and not subtitle.exists()
    assert source.is_file() and file_hash(source) == protected_digest
    assert file_hash(Path(external)) == protected_digest
    assert not any(v.track_id == first.id for v in subtitle_versions(project))
    # Even an externally saved pre-deletion record cannot resurrect the song.
    backup = project.root.parent/'stale.json'
    backup.write_text(json.dumps({'tracks': [asdict(first)], 'video': asdict(project.video)}), encoding='utf-8')
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *a: (str(backup), ''))
    window.restore_history()
    settle()
    assert first.id not in {t.id for t in project.all_tracks}
    # Remove the remaining duplicate to forget this audio's history completely.
    choose(window, second.id)
    window.delete_history_button.click()
    settle()
    assert not project.all_tracks and not source.exists()
    window.add_audio([external])
    settle()
    assert len(project.tracks) == 1
    assert window.track.id not in (first.id, second.id)
    assert not window.track.master_confirmed and not window.track.cues
    assert progress_label(window.track) == '대기'
    assert len(Project.load(project.root).all_tracks) == 1


def test_legacy_reset_recovery_and_global_catalog_are_read_only(tmp_path):
    project = Project.create(tmp_path, '이전 보관함')
    source = tmp_path/'original.wav'
    source.write_bytes(b'untouched source')
    track = Track(name='초기화로 숨겨졌던 곡', audio=project.import_file(source), cues=[Cue(0, 1, '복원')])
    project.tracks = [track]
    project.save()
    project.snapshot('before-old-reset')
    manifest = project.root/'project.json'
    value = json.loads(manifest.read_text(encoding='utf-8'))
    value.pop('archived_tracks')
    value['tracks'] = []
    manifest.write_text(json.dumps(value), encoding='utf-8')
    digest = file_hash(manifest)
    current = Project.create(tmp_path, '현재 보관함')
    entries, errors = scan_library(tmp_path, current)
    assert not errors
    assert [(e.track.id, e.track.name) for e in entries] == [(track.id, track.name)]
    assert file_hash(manifest) == digest
    loaded = Project.load(project.root)
    assert not loaded.tracks and loaded.archived_tracks[0].id == track.id
    delete_bundles(loaded, [track.id])
    assert not Project.load(project.root).all_tracks
    assert source.read_bytes() == b'untouched source'
    assert not Project.load(project.root).verify_assets()


def test_deletion_protects_archived_song_shared_outputs_and_outside_paths(tmp_path):
    project = Project.create(tmp_path, '안전한 삭제')
    source = tmp_path/'original.wav'
    source.write_bytes(b'shared')
    audio = project.import_file(source)
    first, second = Track(audio=audio, name='one'), Track(audio=audio, name='two')
    project.tracks = [first]
    project.archived_tracks = [second]
    own = project.root/'wav_mastering'/'first.wav'
    own.write_bytes(b'first master')
    first.master = project.relative(own)
    shared = project.root/'ply_mov'/'together.mp4'
    shared.write_bytes(b'combined video')
    shared.with_suffix('.recipe.json').write_text(json.dumps({'tracks': [asdict(first), asdict(second)]}), encoding='utf-8')
    project.record_output(shared, 'playlist', {})
    # An untrusted old snapshot must never make an external file a deletion target.
    project.save()
    snap = {'tracks': [dict(asdict(first), files=['../../original.wav'])]}
    (project.root/'history'/'bad.json').write_text(json.dumps(snap), encoding='utf-8')
    plan = deletion_plan(project, [first.id])
    assert own in plan['files'] and shared not in plan['files']
    assert source not in plan['files'] and project.path(audio) not in plan['files']
    delete_bundles(project, [first.id])
    assert shared.is_file() and shared.with_suffix('.recipe.json').is_file()
    assert project.path(second.audio).is_file() and source.is_file()
    assert not own.exists()
    assert len(project.outputs) == 1 and len(project.archived_tracks) == 1


def test_external_history_resume_and_locked_delete(editor, tmp_path, monkeypatch):
    window, settle, app = editor
    library = window.project.root.parent
    window.config['library'] = str(library)
    external = Project.create(library, '다른 보관함')
    track = Track(name='다른 보관함의 곡', audio=external.import_file(window.project.path(window.track.audio)))
    external.archived_tracks = [track]
    external.save()
    choose(window, track.id, external.root)
    lock = QLockFile(str(external.root/'.studio.lock'))
    assert lock.tryLock(0)
    errors = []
    monkeypatch.setattr(window, 'error', errors.append)
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.StandardButton.Yes)
    window.delete_history_button.click()
    assert errors and '사용 중' in str(errors[0])
    assert Project.load(external.root).archived_tracks[0].id == track.id
    lock.unlock()
    choose(window, track.id, external.root)
    window.resume_history_button.click()
    settle()
    assert window.project.root == external.root and window.track.id == track.id
    assert not window.project.archived_tracks


def test_media_folders_keep_image_roles_and_bundle_ownership_separate(editor, tmp_path, monkeypatch):
    from studio.project import MEDIA_FOLDERS
    window, settle, app = editor
    project = window.project
    assert all((project.root/folder).is_dir() for folder in MEDIA_FOLDERS)
    assert Path(window.track.audio).parts[0] == 'wav_origin'
    window.confirm_master()
    settle()
    assert Path(window.track.master).parts[0] == 'wav_mastering'
    window.track.cues = [Cue(.1, .8, '분류 확인')]
    window.populate_cues()
    window.confirm_subtitles()
    assert Path(window.track.subtitle_output).parts[0] == 'sub'
    image = tmp_path/'same-image.png'
    Image.new('RGB', (64, 64), '#999999').save(image)
    window.video_mode.setCurrentIndex(0)
    window.import_image(str(image))
    short = window.active_profile().image
    assert Path(short).parts[0] == 'short_img'
    window.video_mode.setCurrentIndex(1)
    window.import_image(str(image))
    playlist = window.active_profile().image
    assert Path(playlist).parts[0] == 'ply_img' and playlist != short
    window.import_image(str(image))
    assert window.active_profile().image == playlist  # Deduplicate within this role only.
    assert file_hash(project.path(playlist)) == file_hash(project.path(short))
    window.save_project()
    assert {short, playlist} <= set(window.track.files)
    window.confirm_video_settings()
    window.video_mode.setCurrentIndex(0)
    window.confirm_video_settings()
    window.playlist_available.selectAll()
    window.append_playlist()
    order = list(project.playlist['tracks'])
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.StandardButton.Yes)
    window.reset_project()
    settle()
    assert window.track_list.count() == 0
    assert window.short_ready.count() == window.playlist_available.count() == 1
    assert project.playlist['tracks'] == order
    assert window.playlist_order.count() == 1
    assert '삭제된' not in window.playlist_order.item(0).text()

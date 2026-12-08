import copy
import json
import threading
import time
from dataclasses import asdict

import numpy as np
import pytest
from PIL import Image
from scipy.io import wavfile
from PySide6.QtCore import Qt

from studio import media
from studio.project import Project, Track, Cue, ensure_profiles, file_hash
from studio.workflow import subtitle_signature, video_signature, subtitles_ready, ready_for_export
from studio.production import export_shorts, export_playlist
from studio.audio_retention import discard_alternatives
from test_project_workflow import editor


def complete(project, track, image, *, skip=False):
    if not track.duration:
        track.duration = media.duration(project.path(track.audio))
    track.master = track.audio
    track.use_master = track.master_confirmed = True
    track.subtitle_skipped = skip
    if not skip:
        from studio.subtitles import write_srt
        path = project.root/'sub'/f'{track.id}.srt'
        write_srt(track.cues, path)
        track.subtitle_output = project.relative(path)
    track.subtitle_confirmed = subtitle_signature(track)
    for kind, profile in ensure_profiles(track).items():
        profile.image = project.import_file(image)
        profile.settings.canvas = '320x180'
        profile.settings.encoder = 'cpu'
        profile.settings.fps = 30
        profile.settings.visualizer = 'none'
        profile.settings.font_size = 9
        profile.confirmed = video_signature(track, kind)


def test_song_profiles_and_checkpoints_survive_switches(editor, tmp_path):
    window, settle, app = editor
    first = window.track
    window.confirm_master()
    settle()
    first.cues = [Cue(.1, .7, '보관된 가사')]
    first.lyrics = '보관된 가사'
    window.populate_cues()
    window.confirm_subtitles()
    assert subtitles_ready(first) and window.tabs.currentIndex() == 2
    assert window.project.path(first.subtitle_output).is_file()
    image = tmp_path/'portrait.png'
    Image.new('RGB', (180, 320), '#907020').save(image)
    window.import_image(str(image))
    window.pos_y.setValue(60)
    window.confirm_video_settings()
    assert ready_for_export(window.project, first, 'shorts')
    assert not ready_for_export(window.project, first, 'playlist')
    assert window.short_ready.count() == 1
    window.video_mode.setCurrentIndex(1)
    assert window.pos_y.value() == 79 and not window.active_profile().image
    window.import_image(str(image))
    window.pos_y.setValue(40)
    window.confirm_video_settings()
    assert window.playlist_available.count() == 1
    window.select_track(1)
    settle()
    assert not window.track.master_confirmed and window.pos_y.value() == 40
    assert not window.active_profile().image
    window.select_track(0)
    settle()
    assert first.master_confirmed and subtitles_ready(first)
    assert window.pos_y.value() == 40
    window.video_mode.setCurrentIndex(0)
    assert window.pos_y.value() == 60
    assert '완료' in window.tabs.tabText(2)
    window.pos_y.setValue(61)
    assert not ready_for_export(window.project, first, 'shorts')
    assert ready_for_export(window.project, first, 'playlist')
    first.cues[0].text = '수정'
    window.populate_cues()
    window.changed()
    assert not subtitles_ready(first) and window.short_ready.count() == 0
    assert window.playlist_available.count() == 0
    window.save_project()
    restored = Project.load(window.project.root).tracks[0]
    assert restored.video_profiles['shorts'].settings.y == 61
    assert restored.video_profiles['playlist'].settings.y == 40


def test_add_during_processing_queues_without_changing_current_song(editor, tmp_path):
    window, settle, app = editor
    old_ids = [t.id for t in window.project.tracks]
    old_track = window.track
    old_track.lyrics = '완료한 기존 가사'
    old_track.cues = [Cue(.1, .8, '기존 자막')]
    new_audio = tmp_path/'새로운 음원.wav'
    wavfile.write(new_audio, 48000, np.zeros(48000, np.float32))
    release = threading.Event()
    window.job('기존 음원 작업', lambda p, c: release.wait(5), lambda result: None)
    window.add_audio([str(new_audio)])
    assert window.pending_imports == [str(new_audio)]
    assert '새로운 음원' in window.track_list.item(window.track_list.count()-1).text()
    assert window.track is old_track
    release.set()
    settle()
    assert not window.pending_imports
    assert [t.id for t in window.project.tracks[:2]] == old_ids
    assert window.project.tracks[-1].name == '새로운 음원'
    assert old_track.cues[0].text == '기존 자막'
    assert not window.project.tracks[-1].cues
    assert window.track is window.project.tracks[-1]


def test_eq_draft_and_guidance_belong_to_each_song(editor):
    window, settle, app = editor
    window.eq_enabled.setChecked(True)
    window.eq_dials[0].setValue(4)
    assert '프리셋 카드' in window.processing_note.text()
    assert '분석하기' not in window.processing_note.text()
    window.select_track(1)
    settle()
    assert not window.eq_enabled.isChecked() and window.eq_dials[0].value() == 0
    window.select_track(0)
    settle()
    assert window.eq_enabled.isChecked() and window.eq_dials[0].value() == 4
    assert window.processing_pending()


def test_locked_library_never_silently_creates_another_list(editor, monkeypatch):
    window, settle, app = editor
    import studio.app as ui
    digest = file_hash(window.project.root/'project.json')
    def unexpected_create(*args):
        pytest.fail('Opening a locked library must not create an unrelated project')
    monkeypatch.setattr(ui.Project, 'create', unexpected_create)
    with pytest.raises(RuntimeError, match='새 목록은 만들지 않았습니다'):
        ui.MainWindow(window.project.root)
    assert file_hash(window.project.root/'project.json') == digest


def test_playlist_ui_order_loop_and_independent_selection(editor, tmp_path):
    window, settle, app = editor
    image = tmp_path/'image.png'
    Image.new('RGB', (320, 180)).save(image)
    for track in window.project.tracks:
        complete(window.project, track, image, skip=True)
    window.refresh_production()
    window.check_all_shorts(True)
    assert all(window.short_ready.item(i).checkState() == Qt.CheckState.Checked for i in range(2))
    window.playlist_available.selectAll()
    window.append_playlist()
    ids = [t.id for t in window.project.tracks]
    assert window.project.playlist['tracks'] == ids
    window.playlist_order.setCurrentRow(1)
    window.move_playlist(-1)
    assert window.project.playlist['tracks'] == ids[::-1]
    window.playlist_loops.setValue(2)
    window.playlist_fade.setValue(.5)
    assert '4곡' in window.playlist_summary.text() and '7.0초' in window.playlist_summary.text()
    window.save_project()
    assert Project.load(window.project.root).playlist == window.project.playlist
    window.playlist_order.setCurrentRow(0)
    window.remove_playlist()
    assert window.project.playlist['tracks'] == [ids[0]]


def test_cleanup_removes_only_owned_candidates_after_confirm(tmp_path):
    project = Project.create(tmp_path, 'retention')
    raw = tmp_path/'original.wav'
    raw.write_bytes(b'original')
    track = Track(audio=project.import_file(raw), name='song')
    project.tracks.append(track)
    final = project.root/'wav_mastering'/'chosen.wav'
    final.write_bytes(b'chosen')
    track.master = project.relative(final)
    track.master_confirmed = True
    sha = file_hash(raw)
    for name in ('reference-selected', 'reference-other', 'clean-source', 'tone-output'):
        path = project.root/'cache'/f'{name}.wav'
        path.write_bytes(name.encode())
        path.with_suffix('.json').write_text(json.dumps({'source_sha256': sha, 'output_sha256': file_hash(path)}))
    shared = project.root/'cache'/'reference-shared.wav'
    shared.write_bytes(b'other song requires this')
    shared.with_suffix('.json').write_text(json.dumps({'source_sha256': sha}))
    project.tracks.append(Track(audio=track.audio, reference_preview=project.relative(shared)))
    other_export = project.root/'wav_mastering'/'other-song.wav'
    other_export.write_bytes(b'previous export of the other independent entry')
    project.record_output(other_export, 'master', {'track': project.tracks[1].id, 'source_sha256': sha})
    old_own_export = project.root/'wav_mastering'/'old-own-export.wav'
    old_own_export.write_bytes(b'old output of the confirmed song')
    project.record_output(old_own_export, 'master', {'track': track.id, 'source_sha256': sha})
    unrelated = project.root/'cache'/'reference-unrelated.wav'
    unrelated.write_bytes(b'other source')
    unrelated.with_suffix('.json').write_text(json.dumps({'source_sha256': 'different'}))
    report = discard_alternatives(project, track)
    assert report['bytes'] > 0 and not report['failures']
    assert file_hash(raw) == sha and project.path(track.audio).exists() and final.exists()
    assert shared.exists() and shared.with_suffix('.json').exists() and unrelated.exists()
    assert other_export.exists() and not old_own_export.exists()
    assert not (project.root/'cache'/'reference-other.wav').exists()
    assert not (project.root/'cache'/'reference-selected.wav').exists()
    track.master_confirmed = False
    with pytest.raises(ValueError):
        discard_alternatives(project, track)


def test_actual_shorts_and_looped_playlist_have_full_songs_and_added_silent_fades(tmp_path):
    project = Project.create(tmp_path, 'actual files')
    for i, length in enumerate((1., 1.2)):
        source = tmp_path/f'song{i}.wav'
        data = .2*np.sin(np.arange(round(length*48000))*2*np.pi*(440+220*i)/48000)
        wavfile.write(source, 48000, data.astype(np.float32))
        image = tmp_path/f'image{i}.png'
        Image.new('RGB', (320, 180), ('#ff6060', '#60ff60')[i]).save(image)
        track = Track(name=f'곡 {i}', audio=project.import_file(source), duration=length,
                      cues=[Cue(.1, length-.1, f'가사 {i}')])
        project.tracks.append(track)
        complete(project, track, image, skip=i == 1)
    project.save()
    shorts = export_shorts(project, project.tracks)
    assert len(shorts) == 2 and shorts[0] != shorts[1]
    for path, duration in zip(shorts, (1., 1.2)):
        assert path.parent.name == 'short_mov'
        assert abs(media.duration(path)-duration) < .1
        media.ffmpeg(['-i', str(path), '-f', 'null', '-'])
    output, report = export_playlist(project, project.tracks, loops=2, fade_seconds=.2)
    assert output.parent.name == 'ply_mov'
    assert report['duration'] == pytest.approx(5.6)
    assert abs(media.duration(output)-5.6) < .15
    media.ffmpeg(['-i', str(output), '-f', 'null', '-'])
    decoded = media.decode(output, rate=48000)
    rms = lambda start, end: np.sqrt(np.mean(decoded[:, int(start*48000):int(end*48000)]**2))
    assert rms(.3, .6) > .05 and rms(1.6, 1.9) > .05 and rms(3.3, 3.6) > .05
    assert rms(1.12, 1.28) < .002  # Additional silence between intact songs.
    recipe = json.loads(output.with_suffix('.recipe.json').read_text(encoding='utf-8'))
    assert [c['start'] for c in recipe['chapters']] == pytest.approx([0, 1.4, 3., 4.4])
    assert [t['id'] for t in recipe['tracks']] == [t.id for t in project.tracks]*2
    from studio.subtitles import parse, read_text
    merged = parse(read_text(output.with_suffix('.srt')))
    assert [c.start for c in merged] == pytest.approx([.1, 3.1])
    assert [c.text for c in merged] == ['가사 0', '가사 0']
    group, = Project.load(project.root).playlist_groups
    assert report['playlist_group_id'] == group['id']
    assert group['outputs'][0]['path'] == project.relative(output)
    assert group['options']['tracks'] == [t.id for t in project.tracks]
    assert group['options']['loops'] == 2
    project.tracks[0].video_profiles['shorts'].settings.y += 1
    with pytest.raises(ValueError):
        export_shorts(project, project.tracks)

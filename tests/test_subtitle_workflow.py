import copy

from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QListWidget, QPushButton
from PIL import Image

from studio.project import Cue, Project, Track, file_hash
from studio.subtitle_library import subtitle_versions
from studio.subtitles import write_srt
from studio.video import subtitle_ass
from test_project_workflow import editor


def put_cues(window):
    window.track.cues = [Cue(.2, .4, '첫 가사'), Cue(.6, .8, '둘째 가사')]
    window.populate_cues()
    window.tabs.setCurrentIndex(1)


def test_subtitles_autosave_and_share_with_video_without_srt(editor, tmp_path):
    window, settle, app = editor
    put_cues(window)
    window.lyrics.setPlainText('원본 가사\n두 번째 줄')
    before = subtitle_ass(window.track.cues, window.project.video, 640, 360)
    window.cue_table.item(0, 2).setText('수정된 가사')
    assert '저장 중' in window.save_state.text()
    QTest.qWait(700)
    restored = Project.load(window.project.root)
    assert restored.tracks[0].cues == window.track.cues
    assert restored.tracks[0].lyrics == '원본 가사\n두 번째 줄'
    assert not list((window.project.root/'sub').glob('*.srt'))
    assert '저장됨' in window.save_state.text()
    window.tabs.setCurrentIndex(2)
    assert window.preview.cues is window.track.cues
    assert window.show_captions.isChecked()
    assert '2개 공유 중' in window.video_subtitle_status.text()
    # The actual burn-in renderer consumes embedded cues without an SRT path.
    path = tmp_path/'captions.ass'
    path.write_text(subtitle_ass(restored.tracks[0].cues, restored.video, 640, 360), encoding='utf-8-sig')
    # The embedded edit changes the actual glyph drawing without an SRT import.
    assert path.read_text(encoding='utf-8-sig') != before
    assert r'\p1' in path.read_text(encoding='utf-8-sig')


def test_uncommitted_cell_survives_tab_track_switch_and_close(editor):
    window, settle, app = editor
    put_cues(window)
    window.lyrics.setPlainText('원래 가사 초안')
    window.show()
    app.processEvents()

    def edit_start(text):
        window.tabs.setCurrentIndex(1)
        window.cue_table.editItem(window.cue_table.item(0, 0))
        app.processEvents()
        assert window.cue_delegate.editor is not None
        window.cue_delegate.editor.setText(text)

    edit_start('.25')
    window.tabs.setCurrentIndex(2)
    assert Project.load(window.project.root).tracks[0].cues[0].start == .25
    edit_start('.3')
    window.select_track(1)
    settle()
    assert Project.load(window.project.root).tracks[0].cues[0].start == .3
    assert window.track.cues == []  # The other stack was not edited.
    window.select_track(0)
    settle()
    edit_start('.32')
    window.close()
    assert Project.load(window.project.root).tracks[0].cues[0].start == .32


def test_four_edges_preserve_opposite_edge_selection_undo_and_limits(editor):
    window, settle, app = editor
    window.confirm_master()
    settle()
    put_cues(window)
    for i in (0, 1):
        window.cue_table.item(i, 0).setSelected(True)
    window.delta.setValue(.1)
    original = copy.deepcopy(window.track.cues)
    window.edge_buttons['start', 1].click()
    assert [(c.start, c.end) for c in window.track.cues] == [(.3, .4), (.7, .8)]
    assert window.selected_cues() == [0, 1]
    window.edge_buttons['start', -1].click()
    assert window.track.cues == original
    window.edge_buttons['end', 1].click()
    assert [(c.start, c.end) for c in window.track.cues] == [(.2, .5), (.6, .9)]
    window.edge_buttons['end', -1].click()
    assert window.track.cues == original
    window.undo()
    assert [(c.start, c.end) for c in window.track.cues] == [(.2, .5), (.6, .9)]
    window.all_cues.setChecked(True)
    window.delta.setValue(60)
    window.resize_cues(-1, edge='start')
    assert all(c.start == 0 for c in window.track.cues)
    window.resize_cues(1, edge='start')
    assert all(abs(c.end-c.start-.05) < 1e-6 for c in window.track.cues)
    window.resize_cues(1, edge='end')
    assert all(c.end == window.track.duration for c in window.track.cues)
    window.resize_cues(-1, edge='end')
    assert all(abs(c.end-c.start-.05) < 1e-6 for c in window.track.cues)
    QTest.qWait(700)
    assert Project.load(window.project.root).tracks[0].cues == window.track.cues


def test_history_reuse_reads_other_project_without_changing_it(editor, tmp_path):
    window, settle, app = editor
    put_cues(window)
    window.lyrics.setPlainText('원래 가사 초안')
    old = copy.deepcopy(window.track.cues)
    external = Project.create(tmp_path, '지난 자막 프로젝트')
    external.tracks = [Track(name='이전 곡', cues=copy.deepcopy(old), lyrics='이전 원문')]
    external.save()
    external.snapshot('before-edit')
    external.tracks[0].cues[0].text = '최근 수정'
    external.save()
    srt = external.root/'sub'/'export.srt'
    write_srt([Cue(.1, .3, '내보낸 버전')], srt)
    external.record_output(srt, 'subtitle', {'track': external.tracks[0].id})
    (external.root/'history'/'broken.json').write_text('{', encoding='utf-8')
    hashes = {p: file_hash(p) for p in external.root.rglob('*') if p.is_file()}
    versions = subtitle_versions(external.root/'project.json')
    assert len(versions) == 3  # Current, exported, older; duplicate previous is hidden.
    assert hashes == {p: file_hash(p) for p in external.root.rglob('*') if p.is_file()}
    window.apply_subtitle_version(versions[0])
    assert window.track.cues[0].text == '최근 수정'
    assert window.track.lyrics == '이전 원문'
    assert window.preview.cues is window.track.cues and window.show_captions.isChecked()
    assert not window.project.tracks[1].cues
    assert window.track.cues is not versions[0].cues
    assert Project.load(window.project.root).tracks[0].cues == window.track.cues
    assert list((window.project.root/'history').glob('*-before-subtitle-reuse.json'))
    window.undo()
    assert window.track.cues == old
    assert window.track.lyrics == '원래 가사 초안'


def test_history_dialog_can_reuse_another_stack_and_render(editor, tmp_path, monkeypatch):
    window, settle, app = editor
    other = window.project.tracks[1]
    other.cues = [Cue(.1, .5, '공유할 자막')]
    window.project.save()
    window.tabs.setCurrentIndex(2)

    def accept_version():
        dialog = window.findChild(QDialog)
        listing = dialog.findChild(QListWidget)
        assert listing.count() == 1
        assert '공유할 자막' == subtitle_versions(window.project)[0].cues[0].text
        next(b for b in dialog.findChildren(QPushButton) if b.text() == '선택한 자막 사용').click()

    QTimer.singleShot(20, accept_version)
    window.choose_subtitle_version()
    assert window.track.cues == other.cues and window.track.cues is not other.cues
    assert window.show_captions.isChecked()
    # Run the video command path with the actual in-memory data handed to rendering.
    import studio.production as production
    image = tmp_path/'image.png'
    Image.new('RGB', (320, 180), '#182030').save(image)
    window.confirm_master()
    settle()
    window.confirm_subtitles()
    window.import_image(str(image))
    window.confirm_video_settings()
    window.check_all_shorts(True)
    received = []
    monkeypatch.setattr(production, 'render', lambda project, tracks, *args, **kwargs:
                        (received.extend(tracks) or {'width': 320, 'height': 180}))
    window.start_shorts()
    settle()
    assert received[0].cues == other.cues and received[0].show_subtitles
    assert received[0].subtitle == ''


def test_failed_save_does_not_close_window(editor, monkeypatch):
    window, settle, app = editor
    messages = []
    monkeypatch.setattr(window, 'error', messages.append)
    def fail():
        raise OSError('test write failure')
    with monkeypatch.context() as patch:
        patch.setattr(window.project, 'save', fail)
        assert window.close() is False
        assert '저장 실패' in window.save_state.text()
    assert messages and window.save_project()

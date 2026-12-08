import copy
import pytest
from studio.project import Cue, Project
from studio.subtitles import fill_short_gaps, write_srt, parse, read_text


def test_fill_only_strictly_short_positive_gaps_and_preserve_other_times(tmp_path):
    cues = [Cue(1, 2, '첫 줄'), Cue(4.999, 6, '둘째'), Cue(9, 10, '정확히 3초'),
            Cue(14, 15, '긴 간주'), Cue(14.9, 16, '겹침'), Cue(16, 17, '붙어 있음')]
    starts = [c.start for c in cues]
    assert fill_short_gaps(cues, 3) == 1
    assert cues[0].end == 4.999
    assert [c.start for c in cues] == starts
    assert [c.end for c in cues[1:]] == [6, 10, 15, 16, 17]
    assert fill_short_gaps(cues, 3) == 0
    path = tmp_path/'connected.srt'
    write_srt(cues[:4], path)
    assert parse(read_text(path)) == cues[:4]
    assert fill_short_gaps(cues, 0) == 0


def test_gap_option_controls_generation_and_persists(editor, monkeypatch):
    # Uses the same editor fixture as workflow tests; no Whisper download needed.
    window, settle, app = editor
    import studio.app as ui
    generated = [Cue(.01, .1, 'A'), Cue(.2, .3, 'B'), Cue(.6, .8, 'C')]
    inputs = []
    def align(path, *args, **kwargs):
        inputs.append(path)
        return copy.deepcopy(generated), {'review_count': 0, 'device': 'test'}
    monkeypatch.setattr(ui, 'align_lyrics', align)
    window.confirm_master()
    settle()
    assert window.tabs.currentIndex() == 1
    window.lyrics.setPlainText('A\nB\nC')
    assert window.fill_gaps.isChecked() and window.gap_seconds.value() == 3
    window.gap_seconds.setValue(.3)
    window.auto_align()
    settle()
    assert window.track.cues[0].end == .2 and window.track.cues[1].end == .3
    assert inputs[-1] == window.project.path(window.track.master)
    window.fill_gaps.setChecked(False)
    window.auto_align()
    settle()
    assert window.track.cues == generated
    window.save_project()
    restored = Project.load(window.project.root).tracks[0]
    assert restored.fill_lyric_gaps is False and restored.lyric_gap_seconds == .3


# Share the real Qt editor fixture without creating another app configuration.
from test_project_workflow import editor

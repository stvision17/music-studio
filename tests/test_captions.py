import numpy as np
import pytest

from studio.captions import caption_timeline
from studio.project import Cue, VideoSettings
from studio.video import subtitle_ass
from studio import media


@pytest.mark.parametrize('mode', ['both', 'next'])
def test_scroll_identity_continuity_gaps_and_seek(mode):
    cues = [Cue(0, 1, '첫 줄\n이어지는 줄'), Cue(1.3, 2.5, '다음 문장'),
            Cue(2.5, 3.8, '세 번째\n같은 줄바꿈'), Cue(7, 8, '간주 뒤')]
    timeline = caption_timeline(cues, VideoSettings(neighbors=mode), 942, 1672)
    assert timeline.at(1.1)  # The short lyric gap must not blank the whole block.
    assert not timeline.at(5)
    # Both the old current and new current remain visible and move only upward.
    for cue_index, boundary in [(1, 1.3), (2, 2.5)]:
        positions = []
        for t in np.linspace(boundary-.35, boundary, 20):
            rows = {r.index: r for r in timeline.at(t)}
            assert rows[cue_index].opacity >= 142
            positions.append(rows[cue_index].y)
        assert np.all(np.diff(positions) <= 1e-7)
        assert positions[0]-positions[-1] > 50
    for earlier, later in zip(timeline.scenes, timeline.scenes[1:]):
        if earlier.end != later.start:
            continue
        a = {r.index: r for r in earlier.rows_at(earlier.end)}
        b = {r.index: r for r in later.rows_at(later.start)}
        for index in a.keys() & b.keys():
            assert a[index].text == b[index].text
            assert abs(a[index].y-b[index].y) < 1e-7
            assert abs(a[index].scale-b[index].scale) < 1e-7
            assert abs(a[index].opacity-b[index].opacity) < 1e-7
        assert all(a[i].opacity == 0 for i in a.keys()-b.keys())
        assert all(b[i].opacity == 0 for i in b.keys()-a.keys())
    before = timeline.at(1.15)
    timeline.at(7.5)
    assert timeline.at(1.15) == before  # A seek does not depend on previous playback.
    at_center = {r.index: r for r in timeline.at(1.3)}
    assert at_center[1].scale == 1 and at_center[1].opacity == 255
    if mode == 'both':
        assert at_center[0].text == '첫 줄\n이어지는 줄'
        assert at_center[0].scale < at_center[1].scale
    else:
        assert 0 not in at_center


def test_current_only_keeps_exact_intervals_and_short_cues_remain_ordered():
    cues = [Cue(0, .03, 'A'), Cue(.03, .06, 'B'), Cue(.06, .09, 'C'), Cue(.5, 1, 'D')]
    current = caption_timeline(cues, VideoSettings(neighbors='current'), 640, 360)
    assert not current.at(.2)
    assert [r.index for r in current.at(.04)] == [1]
    timeline = caption_timeline(cues, VideoSettings(neighbors='both'), 640, 360)
    assert all(s.end > s.start for s in timeline.scenes)
    assert all(a.end <= b.start for a, b in zip(timeline.scenes, timeline.scenes[1:]))


@pytest.mark.parametrize('mode', ['both', 'next'])
def test_actual_ass_frames_do_not_blink_at_transition_or_short_gap(tmp_path, mode):
    cues = [Cue(0, 1, '흐르는 첫 번째 자막'), Cue(1.2, 2.2, '흐르는 두 번째 자막'),
            Cue(4, 5, '간주 뒤의 세 번째 자막')]
    settings = VideoSettings(neighbors=mode, lines=1, font_size=8, y=50, visualizer='none')
    ass = subtitle_ass(cues, settings, 640, 360)
    (tmp_path/'motion.ass').write_text(ass, encoding='utf-8-sig')
    raw = media.ffmpeg(['-f', 'lavfi', '-i', 'color=c=black:s=640x360:r=50:d=4.3',
                        '-vf', 'ass=motion.ass', '-pix_fmt', 'gray', '-f', 'rawvideo', 'pipe:1'], cwd=tmp_path)
    frames = np.frombuffer(raw, np.uint8).reshape(-1, 360, 640)
    visible = (frames > 35).sum(axis=(1, 2))
    # Includes the 200 ms SRT gap and the exact cue boundary (old fade blanked both).
    boundary = visible[40:66]
    assert boundary.min() > 500
    assert boundary.min()/boundary.max() > .5
    assert visible[150] == 0  # A real instrumental gap stays empty.
    # Motion is spread over multiple frames instead of one replacement at the start.
    changes = np.abs(np.diff(frames[43:61].astype(np.int16), axis=0)).sum(axis=(1, 2))
    assert np.count_nonzero(changes > 1000) >= 12


def test_neighbor_style_size_and_shadow_blend_continuously():
    settings = VideoSettings(neighbors='both', font_size=8, y=50, color='#FFCC88',
                             neighbor_color='#668899', shadow_enabled=False,
                             neighbor_shadow_size=5, neighbor_shadow_color='#112233')
    timeline = caption_timeline([Cue(0, 1, '첫 줄'), Cue(1, 2, '다음 줄')], settings, 640, 360)
    current, next_row = timeline.at(.1)
    assert current.color == (255, 204, 136) and current.shadow == 0
    assert next_row.color == (102, 136, 153) and next_row.shadow == 5
    assert current.size-next_row.size*next_row.scale == pytest.approx(4.)  # 3pt
    for earlier, later in zip(timeline.scenes, timeline.scenes[1:]):
        if earlier.end != later.start:
            continue
        a = {r.index: r for r in earlier.rows_at(earlier.end)}
        b = {r.index: r for r in later.rows_at(later.start)}
        for index in a.keys() & b.keys():
            assert a[index].color == pytest.approx(b[index].color)
            assert a[index].shadow == pytest.approx(b[index].shadow)
            assert a[index].shadow_color == pytest.approx(b[index].shadow_color)


def test_actual_caption_colors_and_optional_shadow(tmp_path):
    settings = VideoSettings(neighbors='next', font_size=9, y=50, outline=0, color='#FF0000',
                             neighbor_color='#00FF00', shadow_color='#0000FF',
                             shadow_size=6, neighbor_shadow_enabled=False)
    cues = [Cue(0, 1, '현재 가사'), Cue(1, 2, '이웃 가사')]
    def frame(enabled):
        settings.shadow_enabled = enabled
        (tmp_path/'style.ass').write_text(subtitle_ass(cues, settings, 640, 360), encoding='utf-8-sig')
        raw = media.ffmpeg(['-f', 'lavfi', '-i', 'color=black:s=640x360:d=1',
                            '-vf', 'ass=style.ass', '-frames:v', '1', '-pix_fmt', 'rgb24',
                            '-f', 'rawvideo', 'pipe:1'], cwd=tmp_path)
        return np.frombuffer(raw, np.uint8).reshape(360, 640, 3)
    with_shadow, without_shadow = frame(True), frame(False)
    assert (with_shadow[:, :, 0] > 150).sum() > 100
    assert (with_shadow[:, :, 1] > 150).sum() > 100
    assert (with_shadow[:, :, 2] > 150).sum() > 100
    assert (without_shadow[:, :, 2] > 150).sum() == 0

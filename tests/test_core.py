import copy
import json
import threading
from pathlib import Path
import numpy as np
import pytest
from PIL import Image
from scipy.io import wavfile

from studio.project import Project, Track, Cue, VideoSettings, safe_name
from studio.audio import PRESETS, process, measure
from studio.subtitles import parse, write_srt, read_text, validate, timestamp, shift, layout_text
from studio.video import subtitle_ass, render
from studio import media


def test_legacy_and_standard_roundtrip(tmp_path):
    source = '0:00:01.500,0:00:03.100\n첫 줄\n둘째 줄\n\n0:00:05.000,0:00:06.000\n끝'
    cues = parse(source)
    assert len(cues) == 2 and cues[0].text == '첫 줄\n둘째 줄'
    output = tmp_path/'자막.srt'
    write_srt(cues, output)
    assert parse(read_text(output)) == cues
    assert timestamp(59.9996) == '00:01:00,000'
    assert layout_text('첫 줄\n둘째 줄', 1) == '첫 줄 둘째 줄'
    cp949 = tmp_path/'legacy.txt'
    cp949.write_bytes('가사입니다'.encode('cp949'))
    assert read_text(cp949) == '가사입니다'


def test_cue_validation_and_bounds():
    cues = [Cue(.1, 1, 'a'), Cue(.8, 2, 'b')]
    assert validate(cues, 1.5)
    shift(cues, [0], -10, 3)
    assert cues[0].start == 0 and cues[0].end == .9
    shift(cues, [0], 10, 3)
    assert cues[0].end == 3


def test_portable_project_copy_and_integrity(tmp_path):
    original = tmp_path/'download.wav'
    original.write_bytes(b'audio data')
    p = Project.create(tmp_path/'library', 'album')
    asset = p.import_file(original)
    assert p.import_file(original) == asset
    p.tracks.append(Track(audio=asset, name='노래', cues=[Cue(0, 1, '가사')]))
    p.save()
    # Removing this synthetic source proves the project uses its copied assets.
    original.unlink()
    q = Project.load(p.root)
    assert q.path(q.tracks[0].audio).read_bytes() == b'audio data'
    assert not q.verify_assets()
    q.path(asset).write_bytes(b'changed')
    assert q.verify_assets()
    with pytest.raises(ValueError): q.path('../escape')


def test_audio_presets_are_finite_and_bypass_is_identity():
    rate = 48000
    x = np.arange(rate)/rate
    data = np.array([.5*np.sin(2*np.pi*220*x), .4*np.sin(2*np.pi*330*x)], dtype=np.float32)
    stats = measure(data)
    for name in PRESETS:
        out = process(data, name, 50, stats)
        assert out.shape == data.shape and np.isfinite(out).all()
        assert np.abs(out).max() <= 10**(-1.5/20)+1e-6
    np.testing.assert_allclose(process(data, 'Warm', 0, stats), data, atol=1e-7)


def test_streaming_matches_export_blocks():
    from studio.audio import make_board
    data = np.random.default_rng(1).normal(0, .6, (2, 16000)).astype(np.float32)
    stats = {'lufs': -16}
    offline = process(data, 'Energy', 80, stats)
    board = make_board('Energy', 80, stats)
    live = np.concatenate([board(data[:, i:i+512], 48000, reset=False) for i in range(0, data.shape[1], 512)], axis=1)
    np.testing.assert_allclose(live, offline, atol=2e-6)


def test_ass_shapes_literal_lyric_commands_and_animates_neighbors():
    cues = [Cue(0, 1, '{\\pos(0,0)}첫 줄'), Cue(1, 2, '둘째')]
    s = VideoSettings(neighbors='both')
    ass = subtitle_ass(cues, s, 942, 1672)
    # Lyrics are glyph outlines, so braces/backslashes cannot become ASS tags.
    assert r'\pos(0,0)' not in ass
    assert r'\p1' in ass and '}m ' in ass
    assert r'\move(' in ass and r'\fad(' not in ass


def make_project(tmp_path):
    p = Project.create(tmp_path, 'render')
    for i in range(2):
        image = tmp_path/f'{i}.png'
        Image.new('RGB', (321 if i == 0 else 250, 180), ('#293550' if i == 0 else '#985740')).save(image)
        wav = tmp_path/f'{i}.wav'
        tone = (.1*np.sin(np.arange(48000*2)*2*np.pi*(220+i*110)/48000)).astype(np.float32)
        wavfile.write(wav, 48000, tone)
        p.tracks.append(Track(name=str(i), image=p.import_file(image), audio=p.import_file(wav), duration=2,
                              cues=[Cue(.2, 1.8, '한글 자막')], show_subtitles=i == 0))
    p.save()
    return p


@pytest.mark.parametrize('transition', ['cut', 'fade', 'black'])
def test_real_ffmpeg_transitions_optional_captions(tmp_path, transition):
    p = make_project(tmp_path)
    p.video = VideoSettings(encoder='cpu', fps=24, visualizer='wave', transition=transition, transition_seconds=.4, neighbors='next')
    out = p.root/'short_mov'/'test.mp4'
    report = render(p, p.tracks, out)
    info = media.probe(out)
    v = next(s for s in info['streams'] if s['codec_type'] == 'video')
    assert (v['width'], v['height']) == (322, 180)
    assert abs(float(info['format']['duration'])-(4 if transition == 'cut' else 3.6)) < .2
    media.ffmpeg(['-i', str(out), '-f', 'null', '-'])
    assert report['tracks'] == 2


def test_cancel_leaves_no_final_output(tmp_path):
    p = make_project(tmp_path)
    cancelled = threading.Event()
    cancelled.set()
    output = p.root/'short_mov'/'cancel.mp4'
    with pytest.raises(media.Cancelled): render(p, p.tracks, output, cancel=cancelled)
    assert not output.exists()

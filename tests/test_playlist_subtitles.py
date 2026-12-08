import copy
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from scipy.io import wavfile

from studio import media, production
from studio.project import Project, Track, Cue
from studio.playlist_subtitles import merge_playlist_cues
from studio.subtitles import parse, read_text, write_srt
from studio.workflow import video_signature
from studio.track_library import bundle_files
from test_production import complete


def test_merge_preserves_lines_skips_no_subtitle_songs_and_never_mutates_sources(tmp_path):
    first = Track(duration=2, cues=[Cue(.1, 1.95, '첫 줄\n둘째 줄')])
    silent = Track(duration=3, subtitle_skipped=True, cues=[Cue(0, 2, '제외')])
    original = copy.deepcopy(first.cues)
    chapters = [{'start': 0., 'track': first.id}, {'start': 2.6, 'track': silent.id},
                {'start': 6.2, 'track': first.id}]
    cues = merge_playlist_cues(chapters, {t.id: t for t in (first, silent)})
    path = tmp_path/'merged.srt'
    write_srt(cues, path, lines=None)
    restored = parse(read_text(path))
    assert [(c.start, c.end) for c in restored] == [(.1, 1.95), (6.3, 8.15)]
    assert [c.text for c in restored] == ['첫 줄\n둘째 줄']*2
    assert first.cues == original
    assert merge_playlist_cues([{'start': 0., 'track': silent.id}], {silent.id: silent}) == []


@pytest.mark.parametrize('fade', [0, .13])
def test_real_playlist_srt_uses_encoded_durations_fades_and_all_repetitions(tmp_path, monkeypatch, fade):
    project = Project.create(tmp_path, '통합 자막')
    for index, length in enumerate((1.013, 1.227)):
        audio = tmp_path/f'audio{index}.wav'
        t = np.arange(round(48000*length))/48000
        wavfile.write(audio, 48000, (.1*np.sin(2*np.pi*440*t)).astype(np.float32))
        image = tmp_path/f'cover{index}.png'
        Image.new('RGB', (320, 180), ('#cc4444', '#44cc44')[index]).save(image)
        track = Track(name=f'곡 {index}', audio=project.import_file(audio), duration=length,
                      cues=[Cue(.15, length-.1, f'가사 {index}\n두 번째 줄')])
        complete(project, track, image)
        profile = track.video_profiles['playlist']
        profile.settings.fps = 24
        profile.show_subtitles = False  # Separate subtitles remain useful without burned-in text.
        profile.confirmed = video_signature(track, 'playlist')
        project.tracks.append(track)
    original_render, original_encode = production.render, media.encode
    durations, bridges = {}, []
    def render(*args, **kwargs):
        result = original_render(*args, **kwargs)
        durations[args[1][0].id] = media.duration(args[2])
        return result
    def encode(args, *more, **kwargs):
        result = original_encode(args, *more, **kwargs)
        output = Path(args[-1])
        if output.name.startswith('bridge-'):
            bridges.append(media.duration(output))
        return result
    monkeypatch.setattr(production, 'render', render)
    monkeypatch.setattr(media, 'encode', encode)
    output, report = production.export_playlist(project, project.tracks, loops=3, fade_seconds=fade)
    subtitle = output.with_suffix('.srt')
    assert subtitle.exists() and subtitle.parent == output.parent
    assert report['subtitle'] == project.relative(subtitle) and report['subtitle_cues'] == 6
    recipe = json.loads(output.with_suffix('.recipe.json').read_text(encoding='utf-8'))
    cues = parse(read_text(subtitle))
    elapsed = 0.
    for i, (chapter, cue) in enumerate(zip(recipe['chapters'], cues)):
        track = project.tracks[i % 2]
        assert chapter['start'] == pytest.approx(elapsed)
        assert cue.start == pytest.approx(elapsed+.15, abs=.00051)
        assert cue.end == pytest.approx(elapsed+track.duration-.1, abs=.00051)
        assert cue.text == track.cues[0].text
        elapsed += durations[track.id] + (bridges[0] if bridges and i < 5 else 0)
    assert abs(report['duration']-media.duration(output)) < .1
    assert len(cues) == 6 and cues[-1].end < media.duration(output)
    assert subtitle in bundle_files(project, [project.tracks[0].id], include_snapshots=False)
    media.ffmpeg(['-i', str(output), '-f', 'null', '-'])


def test_orphan_srt_is_not_overwritten_when_publishing(tmp_path):
    source, requested = tmp_path/'temp.mp4', tmp_path/'playlist.mp4'
    source.write_bytes(b'new video')
    requested.with_suffix('.srt').write_text('Keep existing subtitle', encoding='utf-8')
    result = production.publish_new_file(source, requested, reserved_suffixes=('.srt',))
    assert result.name == 'playlist (2).mp4'
    assert requested.with_suffix('.srt').read_text(encoding='utf-8') == 'Keep existing subtitle'

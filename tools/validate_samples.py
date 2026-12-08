"""Reproducible integration validation against the user's supplied media."""
from __future__ import annotations
import argparse
import copy
import json
import sys
import threading
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from studio.project import Project, Track, VideoSettings, unique_path
from studio import media
from studio.audio import PRESETS, measure, process, export_master
from studio.subtitles import parse, read_text, write_srt, align_lyrics, validate, clamp_ends
from studio.video import render, canvas_size

ROOT = Path(__file__).resolve().parents[1]
ALBUM = Path.home()/'Downloads'/'회색이오는바다앨범'
NAMES = ['회색이 오는 바다 (03. 기분 탓이 아니야)', '회색이 오는 바다 (05. 살아라, 살아남아라)']
PROJECT = ROOT/'Library'/'회색이 오는 바다 - 검증 프로젝트'
REPORT_PATH = ROOT/'validation'/'report.json'


def report_update(key, value):
    report = json.loads(REPORT_PATH.read_text(encoding='utf-8')) if REPORT_PATH.exists() else {}
    report[key] = value
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')


def prepare():
    project = Project(PROJECT, '회색이 오는 바다 - 검증 프로젝트')
    for name in NAMES:
        track = Track(name=name, audio=project.import_file(ALBUM/'음원'/f'{name}.wav'),
                      image=project.import_file(ALBUM/f'{name}.png'), subtitle=project.import_file(ALBUM/f'{name}.srt'))
        track.cues = parse(read_text(project.path(track.subtitle)))
        track.lyrics = '\n'.join(c.text for c in track.cues)
        track.duration = media.duration(project.path(track.audio))
        trimmed = clamp_ends(track.cues, track.duration)
        if trimmed:
            report_update('input_subtitle_correction', {'track': name, 'end_trim_count': trimmed, 'audio_duration': track.duration,
                                                       'reason': 'Supplied manual last cue ends after audio; copied original preserved.'})
        assert not validate(track.cues, track.duration), validate(track.cues, track.duration)
        path = project.root/'subtitles'/f'{name}_표준.srt'
        write_srt(track.cues, path)
        project.tracks.append(track)
        project.record_output(path, 'subtitle', {'source': 'supplied-manual', 'format': 'standard SRT'})
    playlist = Path.home()/'AppData'/'Local'/'Temp'/'codex-clipboard-77f58841-fabb-4e71-b229-e345436f4488.png'
    project.import_file(playlist)
    project.video.neighbors = 'both'
    project.save()
    assert not project.verify_assets()
    report_update('inputs', [{'name': t.name, 'duration': t.duration, 'cues': len(t.cues),
                             'canvas': canvas_size(project.path(t.image))} for t in project.tracks])
    report_update('originals_sha256', 'all verified')
    print(PROJECT, flush=True)


def audio():
    project = Project.load(PROJECT)
    results = []
    for track in project.tracks:
        data = media.decode(project.path(track.audio))
        metrics = measure(data)
        preset_results = {}
        for name in PRESETS:
            clip = data[:, 48000*25:48000*45]
            out = process(clip, name, 50, metrics)
            stats = measure(out)
            assert out.shape == clip.shape
            import numpy as np
            assert np.isfinite(out).all()
            assert np.abs(out).max() <= 1.001
            preset_results[name] = stats
        name = 'Clarity' if track == project.tracks[0] else 'Cinematic'
        path = project.root/'masters'/f'{track.name}_{name}_마스터링.wav'
        result = export_master(project.path(track.audio), path, name, 50)
        assert abs(media.duration(path)-track.duration) < .03
        assert result['after']['true_peak_db'] <= -0.98
        track.preset, track.master = name, project.relative(path)
        project.record_output(path, 'master', result)
        if track == project.tracks[0]:
            mp3 = path.with_suffix('.mp3')
            mp3_result = export_master(project.path(track.audio), mp3, name, 50)
            project.record_output(mp3, 'master', mp3_result)
        results.append({'name': track.name, 'presets_20s': preset_results, 'full_export': result})
        print('audio complete:', track.name, flush=True)
    project.save()
    report_update('audio', results)


def alignment():
    project = Project.load(PROJECT)
    reports = []
    for track in project.tracks:
        begin = time.time()
        cues, info = align_lyrics(project.path(track.audio), track.lyrics, ROOT/'models', progress=lambda p: print(f'{track.id} align {p:.0%}', flush=True))
        issues = validate(cues, track.duration)
        info['validation_issues'] = issues
        info['elapsed_seconds'] = round(time.time()-begin, 1)
        path = project.root/'subtitles'/f'{track.name}_자동정렬.srt'
        if not issues:
            write_srt(cues, path, 1)
            project.record_output(path, 'subtitle-auto', info)
        path.with_suffix('.json').write_text(json.dumps([vars(c) for c in cues], ensure_ascii=False, indent=2), encoding='utf-8')
        # Manual source uses two lyric lines per cue. Compare each corresponding group.
        import numpy as np
        differences = []
        cursor = 0
        for manual in track.cues:
            count = len(manual.text.splitlines())
            if cursor+count <= len(cues):
                differences.append({'manual_start': manual.start, 'auto_start': cues[cursor].start,
                                    'manual_end': manual.end, 'auto_end': cues[cursor+count-1].end})
            cursor += count
        if differences:
            info['manual_start_difference_median_seconds'] = round(float(np.median([abs(d['auto_start']-d['manual_start']) for d in differences])), 2)
            info['manual_end_difference_median_seconds'] = round(float(np.median([abs(d['auto_end']-d['manual_end']) for d in differences])), 2)
        info['manual_comparison'] = differences
        reports.append({'name': track.name, **info})
        print('alignment complete:', info, flush=True)
    report_update('alignment', reports)


def videos():
    project = Project.load(PROJECT)
    reports = []
    for i, track in enumerate(project.tracks):
        settings = copy.deepcopy(project.video)
        settings.neighbors = 'both' if i == 0 else 'next'
        settings.visualizer = 'bars' if i == 0 else 'wave'
        path = project.root/'videos'/f'{track.name}_쇼츠.mp4'
        report = render(project, [track], path, settings,
                        progress=lambda p: print(f'short {i+1}: {p:.0%}', flush=True))
        project.record_output(path, 'video', report)
        reports.append(check_video(path, track.duration, *canvas_size(project.path(track.image))))
    tracks = copy.deepcopy(project.tracks)
    landscape = next(k for k in project.assets if '77f58841' in k)
    for track in tracks:
        track.image = landscape
        track.show_subtitles = False
        track.use_master = True
    settings = copy.deepcopy(project.video)
    settings.visualizer_y = 17
    settings.neighbors = 'current'
    settings.transition = 'fade'
    path = project.root/'videos'/'회색이 오는 바다_2곡_플레이리스트.mp4'
    report = render(project, tracks, path, settings, progress=lambda p: print(f'playlist: {p:.0%}', flush=True))
    project.record_output(path, 'video', report)
    reports.append(check_video(path, sum(t.duration for t in tracks)-1, *canvas_size(project.path(landscape))))
    report_update('videos', reports)


def check_video(path, expected_duration, w, h):
    probe = media.probe(path)
    video = next(s for s in probe['streams'] if s['codec_type'] == 'video')
    audio = next(s for s in probe['streams'] if s['codec_type'] == 'audio')
    assert (video['width'], video['height']) == (w, h)
    actual = float(probe['format']['duration'])
    assert abs(actual-expected_duration) < .25, (actual, expected_duration)
    # Decode the full output to detect corrupt frames/audio, not only metadata.
    media.ffmpeg(['-i', str(path), '-f', 'null', '-'])
    return {'file': str(path), 'duration': actual, 'expected_duration': expected_duration,
            'width': w, 'height': h, 'video_codec': video['codec_name'], 'audio_codec': audio['codec_name'],
            'full_decode': 'passed', 'bytes': path.stat().st_size}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('stage', choices=['prepare', 'audio', 'alignment', 'videos'])
    args = parser.parse_args()
    globals()[args.stage]()

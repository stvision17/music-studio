"""Render completed songs separately or assemble a reusable, ordered playlist."""
from __future__ import annotations

import copy
import json
import os
import shutil
import tempfile
import threading
from dataclasses import asdict
from datetime import datetime, timezone, timedelta

from PIL import Image, ImageOps

from . import media
from .project import safe_name, unique_path, ensure_profiles
from .video import render, output_size, video_codec
from .visuals import srgb_image, RGB_TO_VIDEO, VIDEO_COLOR_ARGS
from .workflow import ready_for_export
from .titles import title_pil
from .playlist_subtitles import check_playlist_cues, merge_playlist_cues
from .subtitles import write_srt
from .playlist_groups import record_export


def shorts_output_path(project, track):
    folder = project.root/'short_mov'
    for record in reversed(project.outputs):
        if record['kind'] == 'shorts' and record.get('settings', {}).get('track') == track.id:
            path = project.path(record['path'])
            if path.parent == folder and path.suffix.lower() == '.mp4':
                return path
    path = folder/f'{safe_name(track.name)}_쇼츠.mp4'
    owners = {o.get('settings', {}).get('track') for o in project.outputs
              if o['path'] == project.relative(path) and o['kind'] == 'shorts'}
    if owners - {None, track.id}:
        # Different songs can have the same name; never replace one another.
        path = folder/f'{safe_name(track.name)}_{safe_name(track.id)}_쇼츠.mp4'
    return path


def publish_new_file(source, requested, *, reserved_suffixes=()):
    """Publish without replacing any file, including same-minute collisions."""
    while True:
        output = unique_path(requested)
        number = 2
        while output.exists() or any(output.with_suffix(suffix).exists() for suffix in reserved_suffixes):
            output = requested.with_name(f'{requested.stem} ({number}){requested.suffix}')
            number += 1
        try:
            os.link(source, output)  # Same-volume publication, no extra large-video copy.
            return output
        except FileExistsError:
            continue
        except OSError:
            # Filesystems without hard links still get exclusive creation.
            try:
                destination = output.open('xb')
            except FileExistsError:
                continue
            try:
                with destination, source.open('rb') as src:
                    shutil.copyfileobj(src, destination, 1024*1024)
            except BaseException:
                output.unlink(missing_ok=True)
                raise
            return output


def prepared_track(project, track, kind):
    if not ready_for_export(project, track, kind):
        raise ValueError(f'{track.name}: 마스터링·자막·{kind} 설정을 먼저 확정하세요.')
    result = copy.deepcopy(track)
    profile = ensure_profiles(result)[kind]
    result.image = profile.image
    result.show_subtitles = profile.show_subtitles and not result.subtitle_skipped
    result.use_master = True
    return result, copy.deepcopy(profile.settings)


def export_shorts(project, tracks, *, progress=lambda p: None, cancel=None):
    cancel = cancel or threading.Event()
    if not tracks:
        raise ValueError('제작할 음원을 선택하세요.')
    prepared = [prepared_track(project, t, 'shorts') for t in tracks]
    results = []
    for i, (track, settings) in enumerate(prepared):
        if cancel.is_set():
            raise media.Cancelled()
        output = shorts_output_path(project, track)
        report = render(project, [track], output, settings, cancel=cancel,
                        progress=lambda p, n=i: progress((n+p)/len(prepared)))
        report.update(track=track.id, mode='shorts')
        project.record_output(output, 'shorts', report, replace=True)
        results.append(output)
    return results


def export_playlist(project, tracks, *, loops=1, fade_seconds=1., name='플레이리스트',
                    progress=lambda p: None, cancel=None, group_id=''):
    cancel = cancel or threading.Event()
    if not tracks or not 1 <= loops <= 100 or not 0 <= fade_seconds <= 10:
        raise ValueError('음원 목록, 반복 횟수(1~100), 전환 시간(0~10초)을 확인하세요.')
    unique = {t.id: prepared_track(project, t, 'playlist') for t in tracks}
    check_playlist_cues(t for t, _ in unique.values())
    sequence = [t.id for t in tracks] * loops
    first, settings = unique[sequence[0]]
    w, h = output_size(project.path(first.image), settings)
    codec = video_codec(settings)
    stamp = datetime.now(timezone(timedelta(hours=9))).strftime('%m%d_%H%M')
    output = project.root/'ply_mov'/f'{safe_name(name)}_{stamp}.mp4'
    # Frame-align both transition halves so the duration display matches export.
    fade = round(fade_seconds*settings.fps)/settings.fps
    with tempfile.TemporaryDirectory(prefix='playlist-', dir=project.root/'cache') as folder:
        from pathlib import Path
        work = Path(folder)
        clips, bridges, durations = {}, {}, {}
        for i, (track_id, (track, song_settings)) in enumerate(unique.items()):
            if cancel.is_set():
                raise media.Cancelled()
            song_settings.canvas = f'{w}x{h}'
            song_settings.fps, song_settings.encoder = settings.fps, settings.encoder
            clip = work/f'song-{i}.mp4'
            render(project, [track], clip, song_settings, cancel=cancel, edge_fade_seconds=fade,
                   progress=lambda p, n=i: progress(.78*(n+p)/len(unique)))
            clips[track_id] = clip
            durations[clip] = media.duration(clip)
        pairs = list(dict.fromkeys(zip(sequence, sequence[1:]))) if fade else []
        for i, (left, right) in enumerate(pairs):
            if cancel.is_set():
                raise media.Cancelled()
            # Transitions occupy additional time, never overlap or shorten songs.
            for role, track_id in (('left', left), ('right', right)):
                with srgb_image(project.path(unique[track_id][0].image)) as original:
                    frame = ImageOps.contain(original, (w, h))
                    canvas = Image.new('RGB', (w, h))
                    canvas.paste(frame, ((w-frame.width)//2, (h-frame.height)//2))
                    overlay = title_pil(unique[track_id][1], w, h)
                    if overlay is not None:
                        canvas = Image.alpha_composite(canvas.convert('RGBA'), overlay).convert('RGB')
                    canvas.save(work/f'{role}.png')
            bridge = work/f'bridge-{i}.mp4'
            graph = (f'[0:v]format=rgb24,trim=duration={fade},setpts=PTS-STARTPTS,fade=t=out:st=0:d={fade}[a];'
                     f'[1:v]format=rgb24,trim=duration={fade},setpts=PTS-STARTPTS,fade=t=in:st=0:d={fade}[b];'
                     f'[a][b]concat=n=2:v=1:a=0,{RGB_TO_VIDEO}[v]')
            media.encode(['-filter_complex_threads', '2', '-loop', '1', '-framerate', str(settings.fps), '-i', 'left.png',
                          '-loop', '1', '-framerate', str(settings.fps), '-i', 'right.png',
                          '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo', '-filter_complex', graph,
                          '-map', '[v]', '-map', '2:a', '-t', str(2*fade), *codec, *VIDEO_COLOR_ARGS,
                          '-c:a', 'aac', '-b:a', '256k', '-ar', '48000', '-ac', '2',
                          '-video_track_timescale', '30000', str(bridge)], 2*fade,
                         lambda p, n=i: progress(.78+.17*(n+p)/max(1, len(pairs))), cancel, cwd=work)
            bridges[left, right] = bridge
            durations[bridge] = media.duration(bridge)
        inputs, chapters, elapsed = [], [], 0.
        for i, track_id in enumerate(sequence):
            track = unique[track_id][0]
            chapters.append({'start': elapsed, 'track': track_id, 'name': track.name, 'loop': i//len(tracks)+1})
            inputs.append(clips[track_id])
            elapsed += durations[clips[track_id]]
            if fade and i+1 < len(sequence):
                inputs.append(bridges[track_id, sequence[i+1]])
                elapsed += durations[bridges[track_id, sequence[i+1]]]
        cues = merge_playlist_cues(chapters, {key: value[0] for key, value in unique.items()})
        subtitle = work/'final.srt'
        write_srt(cues, subtitle, lines=None)
        (work/'concat.txt').write_text('\n'.join(f"file '{p.name}'" for p in inputs), encoding='ascii')
        final = work/'final.mp4'
        media.encode(['-f', 'concat', '-safe', '0', '-i', 'concat.txt', '-c', 'copy',
                      '-movflags', '+faststart', str(final)], elapsed,
                     lambda p: progress(.95+.05*p), cancel, cwd=work)
        if cancel.is_set():
            raise media.Cancelled()
        output = publish_new_file(final, output, reserved_suffixes=('.srt', '.recipe.json', '.chapters.txt'))
        subtitle.replace(output.with_suffix('.srt'))
    recipe = {'version': 1, 'project': project.name, 'video': asdict(settings),
              'tracks': [asdict(unique[t][0]) for t in sequence], 'mode': 'playlist',
              'loops': loops, 'fade_seconds': fade, 'chapters': chapters, 'canvas': [w, h], 'playlist_name': name,
              'subtitle': output.with_suffix('.srt').name, 'subtitle_cues': len(cues)}
    output.with_suffix('.recipe.json').write_text(json.dumps(recipe, ensure_ascii=False, indent=2), encoding='utf-8')
    def chapter(c):
        sec = int(c['start'])
        return f"{sec//3600:02}:{sec//60%60:02}:{sec%60:02} {c['name']} · {c['loop']}회차"
    output.with_suffix('.chapters.txt').write_text('\n'.join(map(chapter, chapters)), encoding='utf-8-sig')
    report = {'width': w, 'height': h, 'duration': elapsed, 'songs': len(sequence),
              'loops': loops, 'fade_seconds': fade, 'mode': 'playlist',
              'subtitle': project.relative(output.with_suffix('.srt')), 'subtitle_cues': len(cues)}
    group = record_export(project, {'name': name, 'tracks': [t.id for t in tracks], 'loops': loops,
                                   'fade_seconds': fade_seconds}, output, group_id)
    report['playlist_group_id'] = group['id']
    project.record_output(output, 'playlist', report)
    return output, report

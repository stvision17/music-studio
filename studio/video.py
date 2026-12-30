from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageOps

from . import media
from .project import Project, Track, VideoSettings
from .subtitles import timestamp, validate
from .captions import caption_timeline, font_pixels
from .visuals import srgb_image, write_visualizer_ass, RGB_TO_VIDEO, VIDEO_COLOR_ARGS
from .titles import title_layer
from .text_geometry import ass_drawing


def canvas_size(image: Path):
    with Image.open(image) as source:
        w, h = ImageOps.exif_transpose(source).size
    return w + w % 2, h + h % 2


def output_size(image, settings):
    if settings.canvas == 'image':
        return canvas_size(image)
    match = re.fullmatch(r'(\d{2,5})x(\d{2,5})', settings.canvas)
    if not match:
        raise ValueError('영상 해상도를 확인하세요.')
    w, h = map(int, match.groups())
    if not 64 <= w <= 7680 or not 64 <= h <= 7680:
        raise ValueError('지원하지 않는 영상 크기입니다.')
    return w+w % 2, h+h % 2


def highlight_tags(settings):
    # 현재 구절 음영의 색·투명도(ASS 태그). 기본은 예전과 같은 검정 56%.
    color = getattr(settings, 'caption_highlight_color', '#000000') or '#000000'
    opacity = min(1., max(0., float(getattr(settings, 'caption_highlight_opacity', .56))))
    return '\\1c&H%s%s%s&\\alpha&H%02X&' % (color[5:7], color[3:5], color[1:3], round(255*(1-opacity)))


def ass_color(value: str, alpha='00'):
    if not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
        raise ValueError('색상은 #RRGGBB 형식이어야 합니다.')
    return f'&H{alpha}{value[5:7]}{value[3:5]}{value[1:3]}'


def row_style(row):
    color = lambda value: '&H'+''.join(f'{round(v):02X}' for v in reversed(value))+'&'
    return rf'\1c{color(row.color)}\4c{color(row.shadow_color)}\shad{row.shadow:.3f}'


def subtitle_ass(cues, settings: VideoSettings, width, height) -> str:
    size = font_pixels(settings, height)
    font = settings.font.replace(',', ' ').replace('\n', ' ')
    head = f'''[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: None

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Main,{font},{size:.2f},{ass_color(settings.color)},&H00FFFFFF,{ass_color(settings.outline_color)},{ass_color(settings.shadow_color)},{-1 if settings.bold else 0},{-1 if getattr(settings, 'italic', False) else 0},0,0,{settings.scale_x},{settings.scale_y},0,0,1,{settings.outline},{settings.shadow_size if settings.shadow_enabled else 0},5,0,0,0,1

[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
'''
    events = []
    timeline = caption_timeline(cues, settings, width, height)
    clip = ','.join(str(round(v)) for v in timeline.clip)
    for scene in timeline.scenes:
        from .captions import highlight_boxes
        for box in highlight_boxes(scene.rows_at((scene.start+scene.end)/2),settings,timeline,height):
            left,top,right,bottom=box
            drawing=f'm {left:.2f} {top:.2f} l {right:.2f} {top:.2f} {right:.2f} {bottom:.2f} {left:.2f} {bottom:.2f} c'
            events.append(f'Dialogue: 0,{timestamp(scene.start/100, True)},{timestamp(scene.end/100, True)},Main,,0,0,0,,'
                          +r'{\an7\pos(0,0)\p1\bord0\shad0\fscx100\fscy100'+highlight_tags(settings)+'}'+drawing)
        duration_ms = (scene.end-scene.start)*10
        for a, b in scene.pairs:
            if a.opacity <= 0 and b.opacity <= 0:
                continue
            if abs(a.y-b.y) < .0001:
                position = rf'\pos({timeline.x:.3f},{a.y:.3f})'
            else:
                position = rf'\move({timeline.x:.3f},{a.y:.3f},{timeline.x:.3f},{b.y:.3f},0,{duration_ms})'
            alpha_a = 255-round(a.opacity)
            alpha_b = 255-round(b.opacity)
            # 기울임: 가사는 글자 윤곽(도형)으로 그리므로 스타일 대신 가로 기울이기(\fax)로 표현한다
            slant = r'\fax-0.21' if getattr(settings, 'italic', False) else ''
            override = (rf'{{\an7{position}\fs{a.size:.3f}\p1{slant}\fscx{settings.scale_x*a.scale:.3f}'
                        rf'\fscy{settings.scale_y*a.scale:.3f}\alpha&H{alpha_a:02X}&{row_style(a)}')
            if settings.neighbors in ('both', 'next', 'stack') or getattr(settings,'caption_region',None):
                override += rf'\clip({clip})'
            if a != b:
                override += (rf'\t(0,{duration_ms},\fscx{settings.scale_x*b.scale:.3f}'
                             rf'\fscy{settings.scale_y*b.scale:.3f}\alpha&H{alpha_b:02X}&{row_style(b)})')
            override += '}'
            drawing = ass_drawing(a.text, settings.font, settings.bold, a.size)
            events.append(f'Dialogue: 1,{timestamp(scene.start/100, True)},{timestamp(scene.end/100, True)},Main,,0,0,0,,{override}{drawing}')
    return head+'\n'.join(events)+'\n'


@lru_cache(maxsize=1)
def nvenc_available():
    try:
        # 인코딩에 1.2GB쯤 쓴다. AI 작업이 그래픽 메모리를 채우고 있으면 그쪽이 몇 배 느려지므로 CPU에 맡긴다
        free = media.run(['nvidia-smi', '--query-gpu=memory.free', '--format=csv,noheader,nounits'])
        if int(free.split()[0]) < 2000:
            return False
        # 64x64처럼 작은 화면은 그래픽카드가 받지 않아, 쓸 수 있는데도 없다고 나온다
        media.ffmpeg(['-f', 'lavfi', '-i', 'color=s=256x256:d=0.1', '-c:v', 'h264_nvenc', '-f', 'null', '-'])
        return True
    except (RuntimeError, OSError, ValueError, IndexError):
        return False


def video_codec(settings):
    if settings.encoder == 'gpu' and not nvenc_available():
        raise RuntimeError('NVIDIA 인코더를 사용할 수 없습니다. 자동 또는 CPU를 선택하세요.')
    if settings.encoder != 'cpu' and nvenc_available():
        # 아래 CPU 설정보다 화질(VMAF·SSIM)이 낮지 않으면서 파일이 가장 덜 커지는 값
        return ['-c:v', 'h264_nvenc', '-preset', 'p5', '-rc', 'vbr', '-cq', '25', '-b:v', '0', '-profile:v', 'high']
    return ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-threads', '4']


def check_length(path: Path, length: float, name: str):
    """ffmpeg가 오류 없이 끝나도 화면이나 소리가 중간에 끊긴 파일이 나올 때가 있다."""
    for stream in media.probe(path)['streams']:
        made = float(stream.get('duration') or 0)
        if made < length-.5:
            part = "화면이" if stream["codec_type"] == "video" else "소리가"
            raise RuntimeError(f'{name}: 영상의 {part} {made:.0f}초에서 끊겼습니다(전체 {length:.0f}초). PC 메모리가 모자랄 때 생깁니다. 다시 만들어 주세요.')


def render(project: Project, tracks: list[Track], output: Path, settings: VideoSettings | None = None,
           *, progress=lambda p: None, cancel=None, preview_seconds=0, edge_fade_seconds=0, preview_start=0):
    settings = settings or project.video
    cancel = cancel or threading.Event()
    if not tracks:
        raise ValueError('스택을 한 개 이상 추가하세요.')
    for track in tracks:
        if not track.image or not project.path(track.image).is_file():
            raise ValueError(f'{track.name}: 이미지가 없습니다.')
        if not track.audio or not project.path(track.audio).is_file():
            raise ValueError(f'{track.name}: 음원이 없습니다.')
        if track.use_master and (not track.master or not project.path(track.master).is_file()):
            raise ValueError(f'{track.name}: 마스터 음원이 없습니다.')
        if track.show_subtitles and track.cues:
            issues = validate(track.cues, track.duration)
            if issues:
                raise ValueError(track.name+'\n'+'\n'.join(issues[:6]))
    w, h = output_size(project.path(tracks[0].image), settings)
    codec = video_codec(settings)
    if preview_start and (len(tracks) != 1 or not preview_seconds or preview_start < 0):
        raise ValueError('구간 미리보기는 한 곡과 미리보기 길이가 필요합니다.')
    durations = [min(t.duration-preview_start, preview_seconds) if preview_seconds else t.duration for t in tracks]
    if any(d <= 0 for d in durations):
        raise ValueError('음원 길이를 읽지 못했습니다.')
    fade = 0 if settings.transition == 'cut' or len(tracks) == 1 else min(settings.transition_seconds, min(durations)/3)
    temp_root = project.root / 'cache'
    with tempfile.TemporaryDirectory(prefix='render-', dir=temp_root) as directory:
        work = Path(directory)
        segments = []
        for i, (track, length) in enumerate(zip(tracks, durations)):
            if cancel.is_set():
                raise media.Cancelled()
            srgb_image(project.path(track.image)).save(work / f'image{i}.png')
            audio = project.path(track.master if track.use_master else track.audio)
            motion=getattr(track,'motion_background',None)
            hold='tpad=stop_mode=clone:stop_duration=1,' if motion else ''
            # 정지 배경은 한 번만 읽고 줄인 뒤 그 한 장을 되풀이한다(-loop 1은 프레임마다 PNG를 다시 푼다). 길이는 아래 -t가 정한다
            still='' if motion else f'format=rgb24,loop=loop=-1:size=1,setpts=N/({settings.fps}*TB),'
            filters = [f'[0:v]{hold}format=rgb24,scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,{still}fps={settings.fps},format=rgb24[base]']
            current = 'base'
            if settings.visualizer != 'none':
                data = media.decode(audio, cancel=cancel)
                write_visualizer_ass(work/f'viz{i}.ass', data, settings, w, h, length+preview_start, cancel)
                del data
                filters.append(f'[{current}]ass=viz{i}.ass[visual]')
                current = 'visual'
            if track.show_subtitles and track.cues:
                (work / f'lyrics{i}.ass').write_text(subtitle_ass(track.cues, settings, w, h), encoding='utf-8-sig')
                filters.append(f'[{current}]ass=lyrics{i}.ass[captioned]')
                current = 'captioned'
            title_input = []
            layer = title_layer(settings, w, h)
            if layer is not None:
                if not layer.save(str(work/f'titles{i}.png')):
                    raise OSError('제목 이미지를 저장하지 못했습니다.')
                title_input = ['-i', f'titles{i}.png']   # overlay가 마지막 장을 끝까지 되풀이한다
                filters.append(f'[{current}][2:v]overlay=format=rgb[titled]')
                current = 'titled'
            filters.append(f'[{current}]{RGB_TO_VIDEO}[vout]')
            audio_map = '1:a:0'
            if edge_fade_seconds:
                edge = min(edge_fade_seconds, length/3)
                audio_input = '1:a'
                filters.append(f'[{audio_input}]afade=t=in:st=0:d={edge},afade=t=out:st={length-edge}:d={edge}[afaded]')
                audio_map = '[afaded]'
            segment = work / f'segment{i}.mp4'
            background_input=['-i',str(project.path(motion))] if motion else ['-framerate',str(settings.fps),'-i',f'image{i}.png']
            args = ['-filter_complex_threads', '2', *background_input,
                    '-i', str(audio), *title_input, '-filter_complex', ';'.join(filters), '-map', '[vout]',
                    '-map', audio_map, *(['-ss', str(preview_start)] if preview_start else []), '-t', str(length),
                    *codec, *VIDEO_COLOR_ARGS, '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '256k', '-ar', '48000', '-ac', '2',
                    '-video_track_timescale', '30000', str(segment)]
            media.encode(args, length, lambda p, idx=i: progress(.8*(idx+p)/len(tracks)), cancel, cwd=work)
            check_length(segment, length, track.name)
            segments.append(segment)
        final = work / 'final.mp4'
        total = sum(durations) - fade*(len(tracks)-1)
        if len(segments) == 1:
            media.encode(['-i', str(segments[0]), '-c', 'copy', '-movflags', '+faststart', str(final)], total,
                         lambda p: progress(.8+.19*p), cancel)
        elif not fade:
            (work / 'concat.txt').write_text('\n'.join(f"file '{p.name}'" for p in segments), encoding='ascii')
            media.encode(['-f', 'concat', '-safe', '0', '-i', 'concat.txt', '-c', 'copy', '-movflags', '+faststart', str(final)],
                         total, lambda p: progress(.8+.19*p), cancel, cwd=work)
        else:
            args = []
            graph = []
            for i, segment in enumerate(segments):
                args += ['-i', str(segment)]
                graph += [f'[{i}:v]settb=AVTB,setpts=PTS-STARTPTS[v{i}]', f'[{i}:a]asetpts=PTS-STARTPTS[a{i}]']
            v, a, elapsed = 'v0', 'a0', durations[0]
            for i in range(1, len(segments)):
                transition = 'fadeblack' if settings.transition == 'black' else 'fade'
                graph += [f'[{v}][v{i}]xfade=transition={transition}:duration={fade}:offset={elapsed-fade}[vx{i}]',
                          f'[{a}][a{i}]acrossfade=d={fade}:c1=tri:c2=tri[ax{i}]']
                v, a = f'vx{i}', f'ax{i}'
                elapsed += durations[i]-fade
            media.encode(['-filter_complex_threads', '2', *args, '-filter_complex', ';'.join(graph), '-map', f'[{v}]', '-map', f'[{a}]',
                          *codec, *VIDEO_COLOR_ARGS, '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '256k', '-movflags', '+faststart', str(final)],
                         total, lambda p: progress(.8+.19*p), cancel)
        if cancel.is_set():
            raise media.Cancelled()
        os.replace(final, output)  # Completed encode only; a failed/cancelled render preserves the old file.
    chapters, elapsed = [], 0.
    for track, length in zip(tracks, durations):
        sec = int(elapsed)
        chapters.append(f'{sec//3600:02}:{sec//60%60:02}:{sec%60:02} {track.name}')
        elapsed += length-fade
    output.with_suffix('.chapters.txt').write_text('\n'.join(chapters)+'\n', encoding='utf-8-sig')
    recipe = {'version': 1, 'project': project.name, 'video': asdict(settings),
              'tracks': [asdict(t) for t in tracks], 'preview_seconds': preview_seconds,
              'output': output.name, 'canvas': [w, h]}
    output.with_suffix('.recipe.json').write_text(json.dumps(recipe, ensure_ascii=False, indent=2), encoding='utf-8')
    progress(1)
    return {'width': w, 'height': h, 'duration': total, 'tracks': len(tracks),
            'encoder': codec[1], 'transition_seconds': fade, 'settings': asdict(settings)}

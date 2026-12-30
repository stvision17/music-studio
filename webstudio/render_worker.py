"""Isolated Qt/FFmpeg renderer; the same path makes previews and final files."""
import json
import os
import shutil
import sys
import threading
from pathlib import Path

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtWidgets import QApplication
from studio import media
from studio.project import Cue, Project, Track, VideoProfile as DesktopProfile
from studio.subtitles import parse, validate, write_srt
from studio.workflow import subtitle_signature, video_signature
from studio.video import render, video_codec
from studio.production import export_playlist
from .video_profiles import VideoProfile,canvas,LYRIC_KINDS
from .video_composition import compose_image, render_settings


def prepare(project, item, kind, options, preview, preview_at, cancel,progress=lambda p:None):
    p = VideoProfile(**options)
    folder = project.root/item['id']
    folder.mkdir(exist_ok=True)
    motion=None
    if kind=='i2mv':
        from .motion import render_motion
        width,height=canvas(p)
        motion=render_motion(item['scenes'],folder/'motion.mp4',width,height,item['scene_fade'],cancel,progress)
        image=folder/'background.jpg'
        media.ffmpeg(['-i',str(motion),'-frames:v','1',str(image)],cancel=cancel)
    else:
        image = compose_image(item, kind, p, folder/'background.jpg')
    settings = render_settings(item, kind, options)
    if preview:
        settings.encoder = 'cpu'   # 한 장뿐이라 그래픽카드를 준비하는 시간이 더 든다
    cues = parse(item['srt']) if item.get('srt', '').strip() else []
    issues = validate(cues, item['duration'])
    if issues:
        raise ValueError('\n'.join(issues[:4]))
    if kind in LYRIC_KINDS and p.captions and not cues:
        raise ValueError('리릭 비디오는 가사 타이밍(SRT)을 저장한 뒤 제작해 주세요.')
    start = min(p.clip_start, item['duration']) if kind == 'lyric_short' else 0
    length = min(p.clip_duration, item['duration']-start) if kind == 'lyric_short' else item['duration']
    if length < .1:
        raise ValueError('하이라이트 시작 위치가 음원 끝보다 앞이어야 합니다.')
    audio = folder/'audio.wav'
    if start or length < item['duration']:
        # 하이라이트 앞뒤 음성 페이드(초, 설정값). 구간 길이의 절반을 넘지 않게
        fade_in, fade_out = min(p.clip_fade_in, length/2), min(p.clip_fade_out, length/2)
        fades = ([f'afade=t=in:st=0:d={fade_in:.3f}'] if fade_in > 0 else []) + \
                ([f'afade=t=out:st={length-fade_out:.3f}:d={fade_out:.3f}'] if fade_out > 0 else [])
        media.ffmpeg(['-ss', str(start), '-i', item['audio'], '-t', str(length),
                      *(['-af', ','.join(fades)] if fades else []), '-ar', '48000',
                      '-ac', '2', '-c:a', 'pcm_s24le', str(audio)], cancel=cancel)
    else:
        try:
            os.link(item['audio'], audio)
        except OSError:
            shutil.copy2(item['audio'], audio)
    cues = [Cue(max(0,c.start-start), min(length,c.end-start), c.text) for c in cues if c.end>start and c.start<start+length]
    track = Track(id=item['id'],name=item['name'],audio=project.relative(audio),master=project.relative(audio),
                  image=project.relative(image),duration=media.duration(audio),cues=cues,use_master=True,
                  master_confirmed=True,subtitle_skipped=not p.captions or not cues,show_subtitles=p.captions)
    subtitle = folder/'lyrics.srt'
    write_srt(cues, subtitle, lines=None)
    track.subtitle_output = project.relative(subtitle)
    track.video_profiles['playlist'] = DesktopProfile(image=track.image,settings=settings,show_subtitles=p.captions)
    if motion:track.motion_background=project.relative(motion)
    # New confirmations describe these validated web-owned job inputs, not legacy signatures.
    track.subtitle_confirmed = subtitle_signature(track)
    track.video_profiles['playlist'].confirmed = video_signature(track, 'playlist')
    return track, settings


def make(project, tracks, output, settings_list, payload, cancel, progress):
    if payload.get('playlist'):
        result, report = export_playlist(project,tracks,loops=payload['loops'],fade_seconds=payload['fade_seconds'],
                                        name=payload.get('name','내 플레이리스트'),cancel=cancel,
                                        progress=lambda p:progress(.25+.74*p))
        for suffix in ('.chapters.txt','.srt','.recipe.json'):
            source = result.with_suffix(suffix)
            if source.exists():
                shutil.copy2(source,output.with_suffix(suffix))
        result.replace(output)
    else:
        preview_at = min(payload.get('preview_at',0),max(0,tracks[0].duration-.1))
        report = render(project,[tracks[0]],output,settings_list[0],cancel=cancel,
                        preview_seconds=1 if payload.get('preview') else 0,
                        preview_start=preview_at if payload.get('preview') else 0,
                        progress=lambda p:progress(.25+.74*p))
    return report


def main():
    gui = QApplication([])
    payload = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    output = Path(payload['output'])
    cancel = threading.Event()
    def watch():
        while not cancel.wait(.1):
            if Path(payload['cancel_file']).exists():
                cancel.set()
    threading.Thread(target=watch,daemon=True).start()
    def progress(value):
        Path(payload['progress_file']).write_text(str(value),encoding='utf-8')
    project = Project(output.parent/'project',name=payload.get('name','hoon’s music studio'))
    kind = payload['profile']
    tracks, settings_list = [], []
    for i, item in enumerate(payload['items']):
        track, settings = prepare(project,item,kind,item['profile'],payload.get('preview',False),payload.get('preview_at',0),cancel,
                                  progress=lambda p,n=i:progress(.25*(n+p)/len(payload['items'])))
        tracks.append(track)
        settings_list.append(settings)
        progress(.25*(i+1)/len(payload['items']))
    project.tracks = tracks
    try:
        report = make(project, tracks, output, settings_list, payload, cancel, progress)
    except RuntimeError:
        # 시작할 때는 되던 그래픽카드도 메모리가 차면 도중에 실패한다. 여러 곡은 다시 인코딩하지 않고 이어 붙이므로
        # 두 방식이 섞이지 않게 실패한 곡만이 아니라 작업 전체를 CPU로 다시 만든다.
        if cancel.is_set() or video_codec(settings_list[0])[1] != 'h264_nvenc':
            raise
        for track, settings in zip(tracks, settings_list):
            settings.encoder = 'cpu'
            track.video_profiles['playlist'].confirmed = video_signature(track, 'playlist')
        report = make(project, tracks, output, settings_list, payload, cancel, progress)
    if payload.get('preview'):
        media.ffmpeg(['-i',str(output),'-frames:v','1',str(output.with_suffix('.jpg'))],cancel=cancel)
    # Verify container streams and dimensions before the parent publishes a download.
    metadata = media.probe(output)
    video = next(s for s in metadata['streams'] if s['codec_type']=='video')
    if not any(s['codec_type']=='audio' for s in metadata['streams']):
        raise RuntimeError('영상에 오디오가 없습니다.')
    report.update(width=video['width'],height=video['height'],duration=float(metadata['format']['duration']))
    output.with_suffix('.report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    progress(1)


if __name__ == '__main__':
    main()

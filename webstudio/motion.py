"""Frame-aligned i2MV backgrounds. Visual fades never shorten the music."""
from pathlib import Path
from PIL import Image, ImageOps
from studio import media
from studio.visuals import VIDEO_COLOR_ARGS, RGB_TO_VIDEO
from .image_tools import Framing, crop_box, full_image_box
from .motion_frames import encode_frames, sample_frame, padded_viewports
from .i2mv import Scene


def render_motion(scenes,output,width,height,fade_seconds,cancel,progress=lambda p:None,fps=30):
    folder=output.parent/'motion'
    folder.mkdir(exist_ok=True)
    clips=[]
    for index,scene in enumerate(scenes):
        if cancel.is_set():raise media.Cancelled()
        with Image.open(scene['image']) as raw:
            picture=ImageOps.exif_transpose(raw).convert('RGB')
        ratio=width/height
        if scene['effect']=='zoom':
            normalized=Scene(**{k:v for k,v in scene.items() if k in Scene.model_fields and k!='asset'},asset=scene.get('asset') or '0'*32)
            a=full_image_box(picture.size,ratio)
            b=crop_box(picture.size,ratio,normalized.end)
        else:
            a=full_image_box(picture.size,ratio) if scene.get('full_image') else crop_box(picture.size,ratio,Framing(**scene['start']))
            b=a
        picture,a,b=padded_viewports(picture,a,b)
        frames=scene['frames'];duration=frames/fps
        clip=folder/f'raw-{index}.mp4'
        codec=['-c:v','libx264','-preset','veryfast','-crf','18','-threads','2',*VIDEO_COLOR_ARGS,'-video_track_timescale','30000']
        report=lambda p:progress((index+p*.7)/len(scenes))
        if a==b:
            # Static scenes only need one resample, however long the song is.
            source=folder/f'source-{index}.png'
            sample_frame(picture,(width,height),a,b,0,1).save(source)
            media.encode(['-loop','1','-framerate',str(fps),'-i',str(source),'-vf',RGB_TO_VIDEO,
                          '-frames:v',str(frames),'-an',*codec,str(clip)],duration,report,cancel)
            source.unlink(missing_ok=True)
        else:
            encode_frames(picture,(width,height),a,b,frames,clip,codec,cancel,report,fps)
        fade_frames=min(round(fade_seconds*fps),frames)
        if clips and fade_frames>0:
            still=folder/f'previous-{index}.png'
            media.ffmpeg(['-sseof',str(-1/fps),'-i',str(clips[-1]),'-frames:v','1',str(still)],cancel=cancel)
            fade=fade_frames/fps
            result=folder/f'scene-{index}.mp4'
            graph=(f'[0:v]settb=AVTB,setpts=PTS-STARTPTS[a];[1:v]settb=AVTB,setpts=PTS-STARTPTS[b];'
                   f'[a][b]xfade=transition=fade:duration={fade}:offset=0,format=yuv420p[v]')
            media.encode(['-filter_complex_threads','1','-loop','1','-framerate',str(fps),'-t',str(fade),'-i',str(still),
                          '-i',str(clip),'-filter_complex',graph,'-map','[v]','-frames:v',str(frames),'-an',*codec,str(result)],
                         duration,lambda p:progress((index+.7+p*.3)/len(scenes)),cancel)
            clip=result
        clips.append(clip)
        progress((index+1)/len(scenes))
    listing=folder/'concat.txt'
    listing.write_text('\n'.join(f"file '{p.name}'" for p in clips),encoding='utf-8')
    media.encode(['-f','concat','-safe','0','-i','concat.txt','-c','copy','-movflags','+faststart',str(output)],
                 sum(s['frames'] for s in scenes)/fps,lambda p:None,cancel,cwd=folder)
    return output

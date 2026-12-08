"""Subpixel camera sampling, streamed to FFmpeg with bounded memory."""
import subprocess
import tempfile
import threading
import math
from PIL import Image
from studio import media
from studio.visuals import RGB_TO_VIDEO

MOTION_VERSION=3


def padded_viewports(picture,start,end):
    """Add whole pixels of black padding without scaling the source image."""
    left=max(0,math.ceil(-min(start[0],end[0])))
    top=max(0,math.ceil(-min(start[1],end[1])))
    right=max(0,math.ceil(max(start[2],end[2])-picture.width))
    bottom=max(0,math.ceil(max(start[3],end[3])-picture.height))
    if any((left,top,right,bottom)):
        canvas=Image.new('RGB',(picture.width+left+right,picture.height+top+bottom),'black')
        canvas.paste(picture,(left,top));picture=canvas
    def shifted(box):return box[0]+left,box[1]+top,box[2]+left,box[3]+top
    return picture,shifted(start),shifted(end)


def sample_frame(picture,size,start,end,index,count):
    # Keep the same linear rectangle interpolation as the browser preview.
    # Never crop/round to integer source pixels before resampling.
    t=index/max(1,count-1)
    box=start if index==0 else end if index==count-1 else tuple(a+(b-a)*t for a,b in zip(start,end))
    return picture.resize(size,Image.Resampling.LANCZOS,box=box,reducing_gap=None)


def encode_frames(picture,size,start,end,count,output,codec,cancel,progress,fps=30):
    if cancel.is_set():raise media.Cancelled()
    width,height=size
    command=[media.executable('ffmpeg'),'-hide_banner','-loglevel','error','-nostdin','-y',
             '-f','rawvideo','-pix_fmt','rgb24','-video_size',f'{width}x{height}',
             '-framerate',str(fps),'-i','pipe:0','-vf',f'setsar=1,{RGB_TO_VIDEO}',
             '-frames:v',str(count),'-an',*codec,str(output)]
    with tempfile.TemporaryFile() as errors:
        proc=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,
                              stderr=errors,creationflags=media.FLAGS)
        done=threading.Event()
        def watch():
            while not done.wait(.05) and proc.poll() is None:
                if cancel.is_set():
                    proc.kill()
                    break
        watcher=threading.Thread(target=watch,daemon=True);watcher.start()
        try:
            for index in range(count):
                if cancel.is_set():raise media.Cancelled()
                frame=sample_frame(picture,size,start,end,index,count)
                proc.stdin.write(frame.tobytes())
                progress(.999*(index+1)/count)
            proc.stdin.close()
            code=proc.wait()
            if cancel.is_set():raise media.Cancelled()
            if code:
                errors.seek(0)
                raise RuntimeError(errors.read().decode('utf-8','replace')[-5000:])
            progress(1.)
        except OSError as error:
            if cancel.is_set():raise media.Cancelled() from error
            if proc.poll() is None:proc.kill()
            proc.wait();errors.seek(0)
            detail=errors.read().decode('utf-8','replace')[-5000:]
            raise RuntimeError(detail or str(error)) from error
        finally:
            done.set()
            if proc.poll() is None:proc.kill()
            try:proc.stdin.close()
            except OSError:pass
            proc.wait();watcher.join(.3)

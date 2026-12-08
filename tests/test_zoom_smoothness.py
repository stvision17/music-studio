"""Measure motion through encoded frames, not just the first/last crop."""
import threading
import numpy as np
import pytest
from PIL import Image
from studio import media
from webstudio.image_tools import Framing, crop_box
from webstudio.motion import render_motion


def measure_motion(folder,name='motion',pan=False):
    folder.mkdir(parents=True,exist_ok=True)
    yy,xx=np.mgrid[:108,:192]
    # Grayscale avoids chroma-subsampling artifacts in motion measurements.
    blob=np.uint8(230*np.exp(-((xx+.5-126)**2+(yy+.5-44)**2)/50))
    image=folder/'marker.png';Image.fromarray(blob).convert('RGB').save(image)
    a={'zoom':1,'x':50,'y':50}
    b={'zoom':1.04,'x':70 if pan else 50,'y':30 if pan else 50}
    scene=dict(image=str(image),frames=90,frame=0,start=a,end=b,effect='zoom')
    output=folder/(name+'.mp4')
    render_motion([scene],output,768,432,0,threading.Event())
    raw=media.ffmpeg(['-i',str(output),'-pix_fmt','gray','-f','rawvideo','pipe:1'])
    frames=np.frombuffer(raw,np.uint8).reshape(-1,432,768)
    assert len(frames)==90
    positions=[]
    a=crop_box((192,108),16/9,Framing(**a));b=crop_box((192,108),16/9,Framing(**b))
    for i,frame in enumerate(frames):
        mass=np.where(frame>4,frame,0).astype(float)
        actual=np.array([(mass.sum(axis=0)*np.arange(768)).sum(),(mass.sum(axis=1)*np.arange(432)).sum()])/mass.sum()
        l,t,r,bot=np.array(a)+(np.array(b)-a)*i/89
        expected=np.array([(126-l)*768/(r-l)-.5,(44-t)*432/(bot-t)-.5])
        positions.append(actual-expected)
    errors=np.array(positions)
    return {'max_step_error_px':float(np.max(np.abs(np.diff(errors,axis=0)))),
            'max_position_error_px':float(np.abs(errors).max())}


@pytest.mark.parametrize('pan',[False,True])
def test_slow_zoom_and_pan_have_subpixel_motion(tmp_path,pan):
    result=measure_motion(tmp_path,pan=pan)
    assert result['max_step_error_px']<.15,result
    # H.264 quantization shifts the measured intensity centroid slightly;
    # stay within half an output pixel and reject frame-to-frame jumps.
    assert result['max_position_error_px']<.5,result


def test_stream_cancels_during_encoding_and_reports_encoder_failure(tmp_path):
    from webstudio.motion_frames import encode_frames
    image=Image.new('RGB',(256,144),'white')
    cancel=threading.Event();progress=[]
    def report(value):
        progress.append(value)
        if len(progress)==3:cancel.set()
    with pytest.raises(media.Cancelled):
        encode_frames(image,(256,144),(0,0,256,144),(10,10,200,116),300,
                      tmp_path/'cancel.mp4',['-c:v','libx264'],cancel,report)
    assert len(progress)<300
    with pytest.raises(RuntimeError,match='encoder|Encoder'):
        encode_frames(image,(256,144),(0,0,256,144),(10,10,200,116),30,
                      tmp_path/'bad.mp4',['-c:v','missing_test_encoder'],threading.Event(),lambda p:None)


def test_single_frame_and_exact_endpoint():
    from webstudio.motion_frames import sample_frame
    image=Image.fromarray(np.arange(64*64,dtype=np.uint8).reshape(64,64)).convert('RGB')
    start=(.25,.5,60.25,60.5);end=(10.125,12.25,50.125,52.25)
    assert sample_frame(image,(32,32),start,end,0,1).tobytes()==image.resize((32,32),Image.Resampling.LANCZOS,box=start).tobytes()
    assert sample_frame(image,(32,32),start,end,9,10).tobytes()==image.resize((32,32),Image.Resampling.LANCZOS,box=end).tobytes()

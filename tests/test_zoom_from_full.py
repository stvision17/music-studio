import threading
import numpy as np
import pytest
from PIL import Image, ImageOps
from studio import media
from webstudio.i2mv import Scene, cue_slots, scene_plan
from webstudio.image_tools import Framing, full_image_box, crop_box
from webstudio.motion import render_motion


def test_legacy_box_becomes_final_target_once_and_explicit_end_survives():
    start={'zoom':2.32,'x':72,'y':39}
    old=dict(asset='a'*32,start=start,end={'zoom':2.32,'x':50,'y':50},effect='zoom')
    scene=Scene(**old)
    assert scene.start==Framing()
    assert scene.end.model_dump()==start
    assert scene.legacy_framing.start.model_dump()==start
    assert scene.legacy_framing.end.x==50
    assert Scene(**scene.model_dump())==scene
    explicit=Scene(**{**old,'end':{'zoom':3,'x':30,'y':70}})
    assert explicit.end==Framing(zoom=3,x=30,y=70)
    # Current clients' chosen final positions must never be reinterpreted.
    current=Scene(**{**old,'framing_version':2})
    assert current.end==Framing(zoom=2.32)
    still=Scene(**{**old,'effect':'none'})
    assert still.start.model_dump()==start


@pytest.mark.parametrize('size,output_size', [((180,320),(320,180)),((320,180),(180,320))])
def test_movie_starts_with_entire_original_then_reaches_offset_target(tmp_path,size,output_size):
    w,h=size;ow,oh=output_size
    pixels=np.zeros((h,w,3),np.uint8)
    pixels[:h//2,:w//2]=[230,40,40];pixels[:h//2,w//2:]=[40,220,40]
    pixels[h//2:,:w//2]=[40,40,230];pixels[h//2:,w//2:]=[220,220,40]
    source=tmp_path/'corners.png';Image.fromarray(pixels).save(source)
    end={'zoom':2.5,'x':75,'y':20}
    scene=dict(image=str(source),frame=0,frames=30,start={'zoom':2.5,'x':25,'y':80},
               end=end,effect='zoom',framing_version=2)
    dest=tmp_path/'full-to-target.mp4'
    render_motion([scene],dest,ow,oh,0,threading.Event())
    raw=media.ffmpeg(['-i',str(dest),'-vf',"select='eq(n,0)+eq(n,29)'",'-fps_mode','passthrough','-pix_fmt','rgb24','-f','rawvideo','pipe:1'])
    first,last=np.frombuffer(raw,np.uint8).reshape(2,oh,ow,3)
    expected_first=np.array(ImageOps.pad(Image.fromarray(pixels),output_size,color='black'))
    expected_last=np.array(Image.fromarray(pixels).resize(output_size,Image.Resampling.LANCZOS,box=crop_box(size,ow/oh,Framing(**end))))
    assert np.abs(first.astype(float)-expected_first).mean()<5
    assert np.abs(last.astype(float)-expected_last).mean()<5
    # The first viewport contains all four original corners; the destination
    # is nested inside it and strictly shrinks rather than panning at fixed size.
    a=full_image_box(size,ow/oh);b=crop_box(size,ow/oh,Framing(**end))
    assert a[0]<=0 and a[1]<=0 and a[2]>=w and a[3]>=h
    assert b[2]-b[0]<a[2]-a[0] and b[3]-b[1]<a[3]-a[1]


def test_pre_cue_fallback_holds_full_image_without_restarting_zoom():
    track={'srt':'1\n00:00:02,000 --> 00:00:04,000\none','analysis':{'duration':5},'i2mv_assets':{'a'*32:'a.jpg'}}
    revision,slots=cue_slots(track)
    first=next(s for s in slots if not s.get('gap'))   # 첫 가사(앞 2초는 간주 구간)
    plan=scene_plan(track,{'revision':revision,'scenes':{first['key']:{'asset':'a'*32,'effect':'zoom'}}})
    assert plan[0]['effect']=='none' and plan[0]['full_image']
    assert plan[0]['frames']==60 and plan[1]['effect']=='zoom'

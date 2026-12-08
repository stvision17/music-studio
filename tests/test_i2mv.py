import hashlib
import io
import threading
import numpy as np
import pytest
from PIL import Image, ImageOps
from test_webstudio import client,upload,run,wait
from webstudio import store
from webstudio.i2mv import cue_slots,scene_plan,Timeline,validate_timeline
from webstudio.image_tools import Framing,crop_box
from webstudio.motion import render_motion
from webstudio.video_profiles import defaults,profile
from studio import media


def picture(color,size=(160,100)):
    buffer=io.BytesIO();Image.new('RGB',size,color).save(buffer,'PNG');return buffer.getvalue()


def test_defaults_and_text_controls():
    from webstudio.video_composition import render_settings
    p=defaults('i2mv')
    assert (p['font'],p['title_font'],p['blur'],p['darkness'],p['lines'])==('hoonsGotic','hoonsGotic SemiBold',10,.05,1)
    # 크기는 화면 짧은 변 대비 %: FHD(짧은 변 1080)에서 5%는 54px = 40.5pt, HD(720)에서는 2/3
    p.update(title_font='Arial',title_x=28,subtitle_font='Georgia',subtitle_x=72,subtitle_y=66,subtitle='부제',subtitle_size=5,visualizer_thickness=1)
    s=render_settings({'name':'Song'},'i2mv',p)
    assert s.title.font=='Arial' and s.title.x==28 and s.title.text=='Song'
    assert s.subtitle.font=='Georgia' and s.subtitle.x==72 and s.subtitle.y==66 and s.subtitle.font_size_pt==pytest.approx(40.5)
    assert s.visualizer_thickness==pytest.approx(10.8) and s.font_size_pt==pytest.approx(36)
    hd=render_settings({'name':'Song'},'i2mv',{**p,'resolution':'hd'})
    assert hd.subtitle.font_size_pt==pytest.approx(27) and hd.font_size_pt==pytest.approx(24)
    off=render_settings({'name':'Song'},'i2mv',{**p,'title_show':False,'subtitle_show':False})
    assert off.title.text=='' and off.subtitle.text==''


def test_old_pt_sizes_are_read_as_percent_and_keep_video_signature():
    from webstudio.video_profiles import profile, provenance
    from webstudio.video_units import to_legacy
    old={'font_size':36.0,'title_size':38.0,'subtitle_size':24.0,'outline':2.0,'shadow':2.0,'visualizer_thickness':4.0,'visualizer_shadow':4.0}
    t={'name':'x','video_profiles':{'i2mv':dict(old)}}
    p=profile(t,'i2mv').model_dump()
    assert p['size_unit']=='pct' and p['font_size']==pytest.approx(4.444444) and p['outline']==pytest.approx(.185185)
    assert t['video_profiles']['i2mv']==old                      # 저장된 원본은 그대로
    back=to_legacy(p)
    assert all(back[k]==v for k,v in old.items())
    # 예전 단위로 만든 영상의 지문 = %로 읽은 지금의 지문 (다시 만들 필요 없음)
    legacy={k:v for k,v in back.items() if k not in ('title_show','subtitle_show')}   # 예전 코드가 지문에 넣던 값 그대로
    assert provenance(t,'i2mv')==provenance(t,'i2mv',legacy)
    assert provenance(t,'i2mv',{**p,'title_show':False})!=provenance(t,'i2mv')


def test_plan_holds_images_and_rejects_stale_or_foreign_assets():
    srt='1\n00:00:00,000 --> 00:00:01,000\none\n\n2\n00:00:01,000 --> 00:00:02,000\ntwo\n\n3\n00:00:02,000 --> 00:00:03,000\nthree'
    asset='a'*32;t={'srt':srt,'analysis':{'duration':3},'album_cover':'cover.jpg','i2mv_assets':{asset:'image.jpg'}}
    revision,slots=cue_slots(t)
    config={'revision':revision,'fade_seconds':.6,'scenes':{slots[1]['key']:{'asset':asset}}}
    plan=scene_plan(t,config)
    assert [(s['frame'],s['frames']) for s in plan]==[(0,30),(30,60)]
    assert sum(s['frames'] for s in plan)==90
    with pytest.raises(ValueError):validate_timeline({**t,'srt':srt+'\n'},Timeline(**config))
    with pytest.raises(ValueError):validate_timeline({**t,'i2mv_assets':{}},Timeline(**config))
    with pytest.raises(ValueError):Framing(zoom=float('nan'))
    for aspect in [16/9,9/16]:
        x,y,r,b=crop_box((1000,600),aspect,Framing(zoom=2,x=100,y=0))
        assert r<=1000 and b<=600 and x>=0 and y==0
        assert (r-x)/(b-y)==pytest.approx(aspect)


def test_timing_edits_keep_scene_and_preserve_download(client):
    track = upload(client)
    track_id = track['id']
    path = f'/api/tracks/{track_id}'
    original = '1\n00:00:00,500 --> 00:00:01,900\n첫째 줄\n둘째 줄\n'
    updated = original.replace('00:00:00,500', '00:00:00,600')
    assert client.patch(path, json={'srt': original}).status_code == 200
    timeline = client.get(path + '/i2mv').json()
    asset = 'd' * 32
    scene = {'asset': asset, 'effect': 'zoom', 'framing_version': 2}
    store.update(track_id, i2mv_assets={asset: 'scene.jpg'},
                 i2mv={**timeline['config'], 'scenes': {timeline['slots'][0]['key']: scene}})

    payload = {'expected_srt': original, 'srt': updated, 'cue_origins': [0]}
    assert client.patch(path, json=payload).status_code == 200
    assert client.patch(path, json=payload).status_code == 409
    moved = client.get(path + '/i2mv').json()
    new_key = moved['slots'][0]['key']
    assert new_key != timeline['slots'][0]['key']
    assert moved['config']['revision'] == moved['revision']
    assert moved['config']['scenes'][new_key]['asset'] == asset
    download = client.get(path + '/media/srt?download=true')
    assert download.content.decode('utf-8') == updated

    # Removing the cue leaves its scene recoverable if the cue is restored.
    assert client.patch(path, json={'expected_srt': updated, 'srt': '', 'cue_origins': []}).status_code == 200
    assert client.patch(path, json={'expected_srt': '', 'srt': updated, 'cue_origins': [None]}).status_code == 200
    restored = client.get(path + '/i2mv').json()
    assert restored['config']['revision'] == restored['revision']
    assert restored['config']['scenes'][new_key]['asset'] == asset


def test_motion_fade_keeps_exact_timeline(tmp_path):
    red=tmp_path/'red.png';blue=tmp_path/'blue.png'
    Image.new('RGB',(160,100),'red').save(red);Image.new('RGB',(160,100),'blue').save(blue)
    frame={'zoom':1,'x':50,'y':50}
    scenes=[dict(image=str(p),frame=i*30,frames=30,start=frame,end={**frame,'zoom':1.4},effect='zoom') for i,p in enumerate([red,blue])]
    output=tmp_path/'motion.mp4'
    render_motion(scenes,output,160,90,.4,threading.Event())
    info=media.probe(output)
    assert float(info['format']['duration'])==pytest.approx(2,abs=.04)
    raw=media.ffmpeg(['-i',str(output),'-vf',"select='eq(n,15)+eq(n,36)+eq(n,55)'",'-fps_mode','passthrough','-pix_fmt','rgb24','-f','rawvideo','pipe:1'])
    frames=np.frombuffer(raw,np.uint8).reshape(3,90,160,3).mean(axis=(1,2))
    assert frames[0,0]>200 and frames[0,2]<30
    assert frames[1,0]>50 and frames[1,2]>50
    assert frames[2,2]>200 and frames[2,0]<30


@pytest.mark.parametrize('size,aspect,end',[
    ((320,180),(160,90),{'zoom':2,'x':100,'y':0}),
    ((216,384),(160,90),{'zoom':6,'x':100,'y':0}),
    ((384,216),(90,160),{'zoom':6,'x':0,'y':100}),
])
def test_zoom_reaches_selected_boundary_and_cancel_stops(tmp_path,size,aspect,end):
    # A spatial gradient exposes incorrect pan/zoom even when solid-color tests pass.
    iw,ih=size;ow,oh=aspect
    pixels=np.zeros((ih,iw,3),dtype=np.uint8)
    pixels[:,:,0]=np.linspace(0,255,iw,dtype=np.uint8)
    pixels[:,:,1]=np.linspace(0,255,ih,dtype=np.uint8)[:,None]
    source=tmp_path/'gradient.png';Image.fromarray(pixels).save(source)
    scene=dict(image=str(source),frame=0,frames=30,start={'zoom':1,'x':50,'y':50},
               end=end,effect='zoom')
    output=tmp_path/'zoom.mp4'
    render_motion([scene],output,ow,oh,0,threading.Event())
    raw=media.ffmpeg(['-i',str(output),'-vf',"select='eq(n,0)+eq(n,29)'",'-fps_mode','passthrough','-pix_fmt','rgb24','-f','rawvideo','pipe:1'])
    frames=np.frombuffer(raw,np.uint8).reshape(2,oh,ow,3)
    for index,frame in enumerate([scene['start'],scene['end']]):
        expected=np.array(ImageOps.pad(Image.fromarray(pixels),aspect,color='black') if index==0 else Image.fromarray(pixels).transform(aspect,Image.Transform.EXTENT,crop_box(size,ow/oh,Framing(**frame))))
        assert np.abs(frames[index].astype(float)-expected).mean()<10
    cancelled=threading.Event();cancelled.set()
    with pytest.raises(media.Cancelled):render_motion([scene],tmp_path/'cancelled.mp4',160,90,0,cancelled)
    assert not (tmp_path/'cancelled.mp4').exists()


def test_crop_original_preserved_and_stale_rejected(client):
    t=upload(client)
    client.post(f"/api/tracks/{t['id']}/asset",data={'kind':'album_cover'},files={'file':('cover.png',picture('red'),'image/png')})
    info=client.get(f"/api/tracks/{t['id']}/image-frame/album_cover").json()
    original=store.track(t['id'])['album_cover']
    request={'kind':'album_cover','ratio':'9:16','zoom':1.2,'x':80,'y':30,'source_version':info['source_version']}
    assert client.post(f"/api/tracks/{t['id']}/image-crop",json=request).status_code==200
    changed=store.track(t['id']);assert changed['asset_originals']['album_cover']==original and changed['album_cover']!=original
    im=Image.open(store.path(changed['album_cover']));assert abs(im.width/im.height-9/16)<.01
    client.post(f"/api/tracks/{t['id']}/asset",data={'kind':'album_cover'},files={'file':('cover.png',picture('blue'),'image/png')})
    assert client.post(f"/api/tracks/{t['id']}/image-crop",json=request).status_code==400


def test_i2mv_real_export(client):
    t=run(client,upload(client),'master')
    srt='1\n00:00:00,000 --> 00:00:01,000\n첫 장면\n\n2\n00:00:01,000 --> 00:00:02,000\n두 번째\n\n3\n00:00:02,000 --> 00:00:02,900\n이어지는 장면'
    client.patch(f"/api/tracks/{t['id']}",json={'srt':srt})
    data=client.get(f"/api/tracks/{t['id']}/i2mv").json()
    assets=[client.post(f"/api/tracks/{t['id']}/i2mv/images",files={'file':('scene.png',picture(c),'image/png')}).json()['asset'] for c in ['red','blue']]
    config={'revision':data['revision'],'fade_seconds':.3,'scenes':{data['slots'][i]['key']:{'asset':assets[i],'effect':'zoom','end':{'zoom':1.4,'x':70,'y':50}} for i in range(2)}}
    assert client.put(f"/api/tracks/{t['id']}/i2mv",json=config).status_code==200
    p={**defaults('i2mv'),'resolution':'hd','visualizer':'none'}
    assert client.put(f"/api/tracks/{t['id']}/video-profiles/i2mv",json=p).status_code==200
    response=client.post(f"/api/tracks/{t['id']}/render",json={'profile':'i2mv'})
    assert response.status_code==200,response.text
    job=wait(client,response.json()['id'],120)
    assert job['status']=='done',job
    done=store.track(t['id']);meta=media.probe(store.path(done['video_i2mv']))
    assert float(meta['format']['duration'])==pytest.approx(3,abs=.08)
    assert {s['codec_type'] for s in meta['streams']}=={'audio','video'}
    assert client.get(f"/api/tracks/{t['id']}/media/video_i2mv",headers={'Range':'bytes=0-99'}).status_code==206


def test_i2mv_draft_is_720p_preview_not_final(client):
    """전체 영상 돌려보기: 저장한 해상도와 관계없이 720p로 곡 전체를 인코딩하고, 최종 파일·이력에는 넣지 않는다."""
    t=run(client,upload(client),'master')
    srt='1\n00:00:00,000 --> 00:00:01,500\n첫 장면\n\n2\n00:00:01,500 --> 00:00:02,900\n두 번째'
    client.patch(f"/api/tracks/{t['id']}",json={'srt':srt})
    data=client.get(f"/api/tracks/{t['id']}/i2mv").json()
    asset=client.post(f"/api/tracks/{t['id']}/i2mv/images",files={'file':('scene.png',picture('green'),'image/png')}).json()['asset']
    config={'revision':data['revision'],'fade_seconds':.3,'scenes':{data['slots'][0]['key']:{'asset':asset,'effect':'zoom','end':{'zoom':1.3,'x':50,'y':50}}}}
    assert client.put(f"/api/tracks/{t['id']}/i2mv",json=config).status_code==200
    assert client.put(f"/api/tracks/{t['id']}/video-profiles/i2mv",json={**defaults('i2mv'),'resolution':'fhd','visualizer':'none'}).status_code==200
    outputs=len(store.track(t['id'])['outputs'])
    response=client.post(f"/api/tracks/{t['id']}/i2mv/draft")
    assert response.status_code==200,response.text
    job=wait(client,response.json()['id'],120)
    assert job['status']=='done',job
    done=client.get('/api/workspace').json()['tracks'][t['id']]
    meta=media.probe(store.path(done['i2mv_draft']))
    video=next(s for s in meta['streams'] if s['codec_type']=='video')
    assert (video['width'],video['height'])==(720,1280)   # 기본 화면 9:16
    assert done['i2mv_draft_current'] is True and not done.get('video_i2mv') and len(done['outputs'])==outputs
    assert client.get(f"/api/tracks/{t['id']}/media/i2mv_draft",headers={'Range':'bytes=0-99'}).status_code==206
    client.put(f"/api/tracks/{t['id']}/i2mv",json={**config,'fade_seconds':.5})
    assert client.get('/api/workspace').json()['tracks'][t['id']]['i2mv_draft_current'] is False   # 장면이 바뀌면 다시 인코딩 안내


def test_interludes_become_their_own_slots():
    # 앞 3초 · 가사 사이 2.5초 · 1초 · 끝 4초 빈 곳: 2초 이상만 간주 구간이 된다
    srt=('1\n00:00:03,000 --> 00:00:05,000\none\n\n2\n00:00:07,500 --> 00:00:09,000\ntwo\n\n'
         '3\n00:00:10,000 --> 00:00:12,000\nthree')
    t={'srt':srt,'analysis':{'duration':16},'i2mv_assets':{'a'*32:'a.jpg'}}
    revision,slots=cue_slots(t)
    assert [(s['start'],s['end'],bool(s.get('gap'))) for s in slots]==[
        (0,3,True),(3,5,False),(5,7.5,True),(7.5,9,False),(10,12,False),(12,16,True)]
    assert all(s['text']=='' for s in slots if s.get('gap'))
    assert [s['text'] for s in cue_slots(t,gaps=False)[1]]==['one','two','three']
    # 간주에 넣은 장면은 간주가 시작될 때 바뀐다
    plan=scene_plan(t,{'revision':revision,'scenes':{slots[2]['key']:{'asset':'a'*32}}})
    assert [s['frame'] for s in plan]==[0,150]


def test_interlude_scene_follows_preceding_lyric_on_timing_edit(client,monkeypatch):
    track=upload(client);path=f"/api/tracks/{track['id']}"
    # 시험 음원이 2초라 시각을 줄이고 간주 기준도 낮춘다
    monkeypatch.setattr('webstudio.i2mv.GAP_MIN',.5)
    original='1\n00:00:00,100 --> 00:00:00,400\none\n\n2\n00:00:01,200 --> 00:00:01,500\ntwo\n'
    updated=original.replace('00:00:01,200','00:00:01,300')
    assert client.patch(path,json={'srt':original}).status_code==200
    timeline=client.get(path+'/i2mv').json()
    gap=next(s for s in timeline['slots'] if s.get('gap') and s['start']==.4)
    asset='e'*32
    store.update(track['id'],i2mv_assets={asset:'scene.jpg'},
                 i2mv={**timeline['config'],'scenes':{gap['key']:{'asset':asset,'effect':'none'}}})
    assert client.patch(path,json={'expected_srt':original,'srt':updated,'cue_origins':[0,1]}).status_code==200
    moved=client.get(path+'/i2mv').json()
    new_gap=next(s for s in moved['slots'] if s.get('gap') and s['start']==.4)
    assert new_gap['key']!=gap['key'] and moved['config']['revision']==moved['revision']
    assert moved['config']['scenes'][new_gap['key']]['asset']==asset


def test_plan_request_marks_interludes():
    from webstudio.i2mv_plan import build_plan_request
    t={'name':'Song','srt':'1\n00:00:03,000 --> 00:00:05,000\none','analysis':{'duration':5}}
    _,slots=cue_slots(t)
    text=build_plan_request(t,slots,'','watercolor','16:9')
    assert '0 · 0:00 · [간주 3초 · 가사 없음]' in text and '1 · 0:03 · one' in text and '우선 구간' in text

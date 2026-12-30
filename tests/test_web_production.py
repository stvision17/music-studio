"""Real renderer, catalog migration and public listening acceptance checks."""
import io
import json
import shutil
import numpy as np
import pytest
from PIL import Image
from test_webstudio import client, upload, run, wait, audio_bytes, open_steps
from webstudio import store, catalog
from webstudio.video_profiles import defaults
from studio import media


@pytest.mark.parametrize('aspect,resolution', [('16:9','hd'),('9:16','fhd')])
@pytest.mark.parametrize('neighbors', ['current','both'])
def test_adaptive_lyric_cover_and_caption_pixels(tmp_path,aspect,resolution,neighbors):
    from dataclasses import asdict
    from webstudio.video_composition import compose_image, render_settings, LyricSettings
    from webstudio.video_profiles import VideoProfile, canvas
    from studio.project import Cue, VideoSettings
    from studio.video import subtitle_ass
    from studio.captions import caption_timeline
    Image.new('RGB',(200,200),'red').save(tmp_path/'cover.png')
    Image.new('RGB',(160,90),'black').save(tmp_path/'back.png')
    p=VideoProfile(**{**defaults('lyric'),'aspect':aspect,'resolution':resolution,'background':'fixed',
                     'cover_ratio':'1:1','neighbors':neighbors,'font_color':'#00FF00','outline':0,'shadow':0,'visualizer':'none',
                     'lyric_highlight_color':'#000000'})   # 커버(빨강) 찾기와 겹치지 않게 음영은 검정
    width,height=canvas(p)
    item={'cover':str(tmp_path/'cover.png'),'lyric_background':str(tmp_path/'back.png'),'name':''}
    compose_image(item,'lyric',p,tmp_path/'background.jpg')
    config=render_settings(item,'lyric',p.model_dump())
    config.neighbor_color='#00FF00'
    cues=[Cue(0,1,'왼쪽에는 앨범 커버, 오른쪽에는 마음에 남을 노랫말을 씁니다'),
          Cue(1,2,'この歌があなたの心に残りますように、音楽を聴いてください')]
    legacy=VideoSettings()
    old=caption_timeline(cues,legacy,width,height)
    split=caption_timeline(cues,config,width,height)
    assert split.x==pytest.approx(width*(.5 if aspect=='9:16' else .7)) and old.x==width/2
    assert caption_timeline(cues,legacy,width,height)==old
    assert asdict(LyricSettings())==asdict(VideoSettings())
    (tmp_path/'split.ass').write_text(subtitle_ass(cues,config,width,height),encoding='utf-8-sig')
    raw=media.ffmpeg(['-i','background.jpg','-vf','ass=split.ass','-frames:v','1',
                      '-pix_fmt','rgb24','-f','rawvideo','pipe:1'],cwd=tmp_path)
    pixels=np.frombuffer(raw,np.uint8).reshape(height,width,3).astype(int)
    green=(pixels[:,:,1]>70)&(pixels[:,:,1]>pixels[:,:,0]*1.8)&(pixels[:,:,1]>pixels[:,:,2]*1.8)
    red=(pixels[:,:,0]>120)&(pixels[:,:,0]>pixels[:,:,1]*2)
    gy,gx=np.where(green);ry,rx=np.where(red)
    assert len(gx)>100 and len(rx)>100
    from webstudio.lyric_layout import layout
    spec=layout(aspect);cx,cy,bw,bh=spec['cover'];left,top,right,bottom=spec['captions']
    assert gx.min()>=width*left/100-2 and gx.max()<=width*right/100+2
    assert gy.min()>=height*top/100-2 and gy.max()<=height*bottom/100+2
    assert abs((rx.min()+rx.max())/2-width*cx)<2
    assert abs((ry.min()+ry.max())/2-height*cy)<2
    if aspect=='9:16':assert ry.max()<gy.min()
    else:assert rx.max()<gx.min()


@pytest.mark.parametrize('aspect',['16:9','9:16'])
@pytest.mark.parametrize('ratio',['1:1','16:9','9:11','4:3','3:4'])
def test_cover_ratios_fit_adaptive_layout_without_stretching(tmp_path,aspect,ratio):
    from webstudio.video_profiles import VideoProfile,canvas
    from webstudio.video_composition import compose_image
    Image.new('RGB',(60,40),'red').save(tmp_path/'cover.png')
    Image.new('RGB',(50,50),'black').save(tmp_path/'back.png')
    p=VideoProfile(**{**defaults('lyric'),'aspect':aspect,'resolution':'hd','background':'fixed','cover_ratio':ratio})
    width,height=canvas(p)
    compose_image({'cover':str(tmp_path/'cover.png'),'lyric_background':str(tmp_path/'back.png')},'lyric',p,tmp_path/'result.jpg')
    a=np.asarray(Image.open(tmp_path/'result.jpg')).astype(int)
    ys,xs=np.where((a[:,:,0]>150)&(a[:,:,1]<40)&(a[:,:,2]<40))
    rw,rh=xs.max()-xs.min()+1,ys.max()-ys.min()+1
    n,d=map(int,ratio.split(':'))
    assert abs(rw/rh-n/d)<.025
    from webstudio.lyric_layout import layout
    cx,cy,bw,bh=layout(aspect)['cover']
    assert xs.min()>=width*(cx-bw/2)-2 and xs.max()<=width*(cx+bw/2)+2
    assert abs((xs.min()+xs.max())/2-width*cx)<2
    assert abs((ys.min()+ys.max())/2-height*cy)<2
    assert abs(rw-width*bw)<3 or abs(rh-height*bh)<3


def image(c,t,kind,color='#3c715a'):
    buf=io.BytesIO();Image.new('RGB',(160,100),color).save(buf,'PNG')
    r=c.post(f"/api/tracks/{t['id']}/asset",data={'kind':kind},files={'file':('cover.png',buf.getvalue(),'image/png')})
    assert r.status_code==200,r.text


def settings(c,t,kind,**values):
    r=c.put(f"/api/tracks/{t['id']}/video-profiles/{kind}",json={**defaults(kind),**values})
    assert r.status_code==200,r.text


def render(c,t,kind,preview=False,preview_at=0):
    r=c.post(f"/api/tracks/{t['id']}/render",json={'profile':kind,'preview':preview,'preview_at':preview_at})
    assert r.status_code==200,r.text
    result=wait(c,r.json()['id'],180)
    assert result['status']=='done',result
    return c.get('/api/workspace').json()['tracks'][t['id']]


def test_lyric_modes_preview_resolution_and_staleness(client,tmp_path):
    t=run(client,upload(client),'master')
    image(client,t,'album_cover')
    image(client,t,'lyric_background','#244077')
    srt='1\n00:00:00,000 --> 00:00:00,800\n첫 문장\n\n2\n00:00:01,000 --> 00:00:01,800\n한 곡쯤 마음에\n\n3\n00:00:02,000 --> 00:00:02,900\n남으면 충분해요'
    assert client.patch(f"/api/tracks/{t['id']}",json={'srt':srt}).status_code==200
    settings(client,t,'lyric_wide',resolution='hd',background='mirror',cover_ratio='1:1',neighbors='both',visualizer='none')
    t=render(client,t,'lyric_wide')
    report=t['outputs'][-2]['report'] if t['outputs'][-1]['kind']=='chapters' else t['outputs'][-1]['report']
    assert (report['width'],report['height'])==(1280,720)
    assert abs(report['duration']-3)<.1
    t=render(client,t,'lyric_wide',True,1.3)
    assert t['video_status']['lyric_wide']['preview_current']
    frame=tmp_path/'final-frame.jpg'
    media.ffmpeg(['-ss','1.3','-i',str(store.path(t['video_lyric_wide'])),'-frames:v','1',str(frame)])
    a=np.asarray(Image.open(frame)).astype(float)
    b=np.asarray(Image.open(store.path(t['video_preview_lyric_wide']))).astype(float)
    assert np.abs(a-b).mean()<3  # Identical adjacent-cue context at the selected final-frame time.
    settings(client,t,'lyric',resolution='fhd',background='fixed',cover_ratio='4:6',visualizer='none',font_color='#FFFF88')
    assert client.get('/api/workspace').json()['tracks'][t['id']]['video_status']['lyric_wide']['current']   # 세로형을 바꿔도 가로형은 그대로
    t=render(client,t,'lyric',True,1.2)
    assert Image.open(store.path(t['video_preview_lyric'])).size==(1080,1920)
    response=client.get(f"/api/tracks/{t['id']}/media/video_lyric_wide",headers={'Range':'bytes=0-99'})
    assert response.status_code==206


def test_short_clip_and_full_playlist_independent_settings(client):
    first=run(client,upload(client),'master');second=run(client,upload(client),'master')
    for t,color in ((first,'#804020'),(second,'#204080')):
        image(client,t,'album_cover',color)
        settings(client,t,'lyric',resolution='hd',captions=False,visualizer='none')   # 하이라이트 화면은 세로형 설정
        settings(client,t,'lyric_short',clip_start=1,clip_duration=1)
        settings(client,t,'lyric_wide',resolution='hd',captions=False,visualizer='none',font_color='#88FFEE')
    first=render(client,first,'lyric_short')
    probe=media.probe(store.path(first['video_lyric_short']))
    assert abs(float(probe['format']['duration'])-1)<.1
    assert next(s for s in probe['streams'] if s['codec_type']=='video')['width']==720   # 하이라이트는 세로
    first=render(client,first,'lyric_wide')
    single=first['video_lyric_wide']
    r=client.post('/api/playlists/render',json={'tracks':[second['id'],first['id']],'loops':2,'fade_seconds':.2,'name':'순서 검증'})
    assert r.status_code==200,r.text
    result=wait(client,r.json()['id'],180)
    assert result['status']=='done',result
    state=client.get('/api/workspace').json()['tracks']
    assert state[first['id']]['video_lyric_wide']==single
    assert not state[second['id']].get('video_lyric_wide')
    output=next(o for o in reversed(state[second['id']]['outputs']) if o['kind']=='mp4')
    assert output['report']['combined_playlist'] and output['report']['songs']==4
    assert abs(output['report']['duration']-13.2)<.2
    assert state[first['id']]['video_profiles']['lyric_short']['aspect']=='9:16'
    assert state[first['id']]['video_profiles']['lyric_wide']['aspect']=='16:9'   # 합치기는 가로형끼리(기본)
    chapters=store.path(output['file']).with_suffix('.chapters.txt').read_text(encoding='utf-8-sig')
    assert len(chapters.splitlines())==4


def test_playlist_needs_saved_settings_of_that_kind(client):
    t=run(client,upload(client),'master')
    image(client,t,'album_cover')
    settings(client,t,'lyric',resolution='hd',captions=False,visualizer='none')   # 세로형만 저장
    r=client.post('/api/playlists/render',json={'tracks':[t['id']],'kind':'lyric_wide'})
    assert r.status_code==400 and '가로형 영상 설정' in r.text, r.text


def test_catalog_migration_idempotent_preserves_web_edits(client,monkeypatch):
    t=upload(client)
    root=store.LEGACY/'보관함';root.mkdir(parents=True)
    (root/'source.wav').write_bytes(audio_bytes())
    shutil.copy2(root/'source.wav',root/'master.wav')
    Image.new('RGB',(40,60),'green').save(root/'cover.png')
    item={'id':'desktop-1','name':'보관된 완성곡','audio':'source.wav','master':'master.wav','master_confirmed':True,
          'registered_at':'2026-10-01T12:00:00+09:00','cues':[],'video_profiles':{'shorts':{'image':'cover.png','settings':{'canvas':'1080x1920'}}}}
    (root/'project.json').write_text(json.dumps({'tracks':[],'archived_tracks':[item,item], 'deleted_track_ids':[]}),encoding='utf-8')
    store.update(t['id'],legacy_key='보관함/source.wav')
    original=catalog.file_hash
    def edit_during_import(path):
        store.update(t['id'],name='가져오는 동안 바꾼 이름',visible=False)
        return original(path)
    monkeypatch.setattr(catalog,'file_hash',edit_during_import)
    result=catalog.migrate_completed()
    assert result['updated']==[t['id']] and not result['added']
    migrated=store.track(t['id'])
    assert migrated['name']=='가져오는 동안 바꾼 이름' and migrated['visible'] is False
    assert migrated['master'] and migrated['album_cover'] and migrated['video_profiles']['shorts']['aspect']=='9:16'
    assert catalog.migrate_completed()['skipped']==[t['id']]
    assert len(store.track(t['id'])['outputs'])==1
    assert client.get('/api/catalog').json()['songs']==[]
    assert client.get(f"/api/catalog/{t['id']}/audio").status_code==404
    client.patch(f"/api/tracks/{t['id']}",json={'visible':True})
    open_steps(client,t['id'])
    song=client.get('/api/catalog').json()['songs'][0]
    assert song['finished'] and 'source' not in song and 'master' not in song
    assert client.get(song['audio'],headers={'Range':'bytes=0-31'}).status_code==206
    assert client.get(song['cover']).status_code==200


def test_deshimmer_standalone_and_video_input_errors(client):
    t=run(client,upload(client),'cleanup',settings={'cleanup':'gentle'})
    assert t['cleaned'] and t['residual'] and t['cleanup_rendered_mode']=='gentle'
    assert not t.get('master')
    assert client.get(f"/api/tracks/{t['id']}/media/cleaned").status_code==200
    assert client.post(f"/api/tracks/{t['id']}/render",json={'profile':'lyric'}).status_code==400
    assert client.put(f"/api/tracks/{t['id']}/video-profiles/lyric",json={'font_color':'red;injection'}).status_code==422
    t=run(client,t,'master');image(client,t,'album_cover')
    settings(client,t,'lyric',background='fixed',resolution='hd',visualizer='none')
    r=client.post(f"/api/tracks/{t['id']}/render",json={'profile':'lyric','preview':True})
    assert wait(client,r.json()['id'])['status']=='failed'
    assert not store.track(t['id']).get('video_lyric')


def test_tune_source_defaults_to_last_cleanup(client):
    """튜닝할 소리: 정리 이력이 없으면 원본, 있으면 마지막 정리본, 고르면 그 소리."""
    from webstudio.dsp import signature, tune_source
    t=run(client,upload(client),'preview')
    tr=store.track(t['id'])
    assert not tr.get('cleaned') and tune_source(tr['settings'],tr)==('original','off')
    t=run(client,t,'cleanup',settings={**tr['settings'],'cleanup':'gentle'})
    t=run(client,t,'cleanup',settings={**store.track(t['id'])['settings'],'cleanup':'normal'})
    tr=store.track(t['id'])
    assert tr['cleanup_rendered_mode']=='normal' and tune_source(tr['settings'],tr)==('cleaned','normal')
    t=run(client,t,'preview')
    tr=store.track(t['id'])
    assert tr['preview_signature']==signature(tr['settings'],None,tr)
    original=dict(tr['settings'],source='original')
    assert tune_source(original,tr)==('original','off')
    assert signature(original,None,tr)!=tr['preview_signature']
    # 예전 곡(강도=마지막 정리 강도)은 지문이 바뀌지 않아 완성본이 낡았다고 표시되지 않는다
    legacy=dict(tr['settings'],cleanup='normal')
    assert signature(legacy,None,tr)==signature(legacy)


def test_auto_tune_compares_chosen_source_with_reference():
    """자동 튜닝: 기준곡보다 약한 대역은 올리고 강한 대역은 내린다(차이의 절반, 최대 ±3 dB)."""
    from webstudio.dsp import recommend, EQ_BANDS, _CENTERS
    flat=[-30.0]*100
    louder_bass=[-30.0+(8 if 60<=c<160 else 0)-(4 if 3800<=c<6200 else 0) for c in _CENTERS]
    track={'spectrum':flat,'lufs':-14,'bands':[0]*7,'correlation':1,'true_peak_db':-3}
    reference={'spectrum':louder_bass,'lufs':-14}
    suggested,reasons=recommend(track,reference,'기준곡 Universal')
    assert suggested['bass']==3 and suggested['harsh']==-2 and suggested['mid']==0
    assert any('저음의 무게' in r and '약해' in r for r in reasons)
    same,why=recommend(track,{'spectrum':flat,'lufs':-14},'기준곡 Universal')
    assert all(same[k]==0 for k,*_ in EQ_BANDS) and any('비슷해' in r for r in why)


def test_auto_tune_endpoint_uses_cleaned_source(client):
    t=upload(client)
    r=client.post(f"/api/tracks/{t['id']}/recommend",json={})
    assert r.status_code==200,r.text
    assert r.json()['reasons'][0]=='원본을 분석했습니다.'
    t=run(client,t,'cleanup',settings={**store.track(t['id'])['settings'],'cleanup':'gentle'})
    tr=store.track(t['id'])
    assert tr['cleaned_analysis']['file']==tr['cleaned'] and len(tr['cleaned_analysis']['spectrum'])==100
    r=client.post(f"/api/tracks/{t['id']}/recommend",json={'settings':{'source':'auto'}})
    assert r.json()['reasons'][0]=='정리본을 분석했습니다.'
    r=client.post(f"/api/tracks/{t['id']}/recommend",json={'settings':{'source':'original'}})
    assert r.json()['reasons'][0]=='원본을 분석했습니다.'


@pytest.mark.parametrize('style', ['vocal', 'auto'])
def test_mastering_engines_reach_target(client, style):
    """B(자동 · phaselimiter)와 C(보컬 또렷하게 · VST3 체인)도 목표 음량·피크를 지킨다."""
    t=upload(client)
    t=run(client,t,'master',settings={**store.track(t['id'])['settings'],'style':style,'target':-14})
    after=store.track(t['id'])['master_report']['after']
    assert abs(after['lufs']+14)<=.1 and after['true_peak_db']<=-.9


def test_removed_presets_move_to_vocal_and_auto_tune_skips_its_bands():
    from webstudio.dsp import Tune
    from webstudio.jobs import engine_aware
    assert all(Tune(style=s).style=='vocal' for s in ('balanced','warm','clear','punch')) and Tune().style=='vocal'
    suggested={'mud':-1.5,'presence':1.0,'bass':1.0}
    reasons=['초저역','탁한 느낌(320 Hz)이 …','보컬 선명도(2.6 kHz)가 …','저음의 무게(100 Hz)가 …','마무리']
    s,r=engine_aware(dict(suggested),list(reasons),{'style':'vocal'})
    assert s['mud']==0 and s['presence']==0 and s['bass']==1.0 and not any(x.startswith(('탁한','보컬 선명도')) for x in r)
    s,r=engine_aware(dict(suggested),list(reasons),{'style':'reference'})
    assert s['mud']==-1.5 and any('기준곡처럼' in x for x in r)

import numpy as np
import pytest
from webstudio.video_profiles import profile, defaults, from_legacy
from webstudio.lyric_layout import lyric_preset
from webstudio.video_composition import render_settings
from studio.captions import caption_timeline, highlight_box
from studio.project import Cue, VideoSettings
from studio.visuals import visualizer_paths
from test_webstudio import client
from webstudio import store
from webstudio.video_units import pt_pct, px_pct


@pytest.mark.parametrize('aspect,y,mode',[('16:9',50,'stack'),('9:16',75,'current')])
def test_old_layout_migrates_once_and_preserves_visualizer(aspect,y,mode):
    kind='lyric_wide' if aspect=='16:9' else 'lyric'     # 가로는 가로형 칸
    track={'video_profiles':{kind:{'aspect':aspect,'font_size':36,'lyric_y':50,'cover_scale':100,
                                     'visualizer':'wave','visualizer_color':'#12ABEF'}},
           'legacy_video_settings':{kind:{'visualizer_width':44,'visualizer_shadow_size':7,'visualizer_shadow_color':'#334455'}}}
    p=profile(track,kind)
    assert (p.font_size,p.lyric_y,p.neighbors)==(pt_pct(48),y,mode)          # 크기는 화면 %로 읽는다
    assert (p.visualizer,p.visualizer_color,p.visualizer_width,p.visualizer_shadow)==('wave','#12ABEF',44,px_pct(7))
    track['video_profiles'][kind]={**p.model_dump(),'font_size':6,'lyric_auto_layout':False,'lyric_y':50}
    saved=profile(track,kind)
    assert saved.font_size==6
    assert saved.lyric_y==(68 if aspect=='9:16' else 50)
    assert from_legacy({'settings':{'visualizer_width':44,'visualizer_shadow_size':7}},'playlist')['visualizer_width']==44
    assert from_legacy({'settings':{'visualizer_width':15}},'playlist')['visualizer_width']==15


def test_five_readable_rows_highlight_and_vertical_clip():
    p={**defaults('lyric'),**lyric_preset('16:9'),'aspect':'16:9'}   # 가로 화면 기준
    settings=render_settings({'name':'Song'},'lyric',p)
    cues=[Cue(i,i+1,'마음에 남는 노래 한 줄') for i in range(7)]
    timeline=caption_timeline(cues,settings,1920,1080)
    rows=timeline.at(3.2)
    assert len(rows)==5
    assert min(row.size for row in rows)>40
    assert timeline.x==pytest.approx(1344)
    assert timeline.clip[0]==864 and timeline.clip[2]==1824
    box=highlight_box(rows,settings,timeline,1080)
    assert box[1]<540<box[3]
    assert timeline.clip[1]<=box[1]<box[3]<=timeline.clip[3]
    p.update(aspect='9:16',neighbors='current')
    portrait=render_settings({'name':'Song'},'lyric',p)
    other=caption_timeline(cues,portrait,1080,1920)
    assert other.x==540 and other.clip[1]>=1920*.65 and other.clip[3]<=1920*.86
    assert other.at(3.2)[0].y==1440


def test_rounded_bars_keep_levels_and_bounds():
    s=VideoSettings(visualizer='columns')
    a=np.stack([np.sin(np.arange(48000)*.1)]*2)
    square=np.asarray(visualizer_paths(a,.5,s,1280,720))
    s.visualizer_roundness=80
    rounded=np.asarray(visualizer_paths(a,.5,s,1280,720))
    assert rounded.shape==(48,20,2)
    np.testing.assert_allclose(square.min(axis=1),rounded.min(axis=1))
    np.testing.assert_allclose(square.max(axis=1),rounded.max(axis=1))


def test_profile_save_normalizes_manual_position(client):
    store.STATE['tracks']['sample']={'id':'sample','name':'Song'}
    p={**defaults('lyric'),'aspect':'9:16','lyric_auto_layout':False,'lyric_y':50}
    response=client.put('/api/tracks/sample/video-profiles/lyric',json=p)
    assert response.status_code==200
    assert response.json()['profile']['lyric_y']==68
    assert store.STATE['tracks']['sample']['video_profiles']['lyric']['lyric_y']==68


def test_lyric_highlight_defaults_to_complement_at_half_opacity():
    # 현재 구절 음영: 색을 비우면 글자색의 보색, 불투명도 기본 50%. 기본값은 예전 영상 지문을 바꾸지 않는다.
    from studio.video import subtitle_ass
    from webstudio.video_profiles import provenance
    p=defaults('lyric')|{'lyric_highlight':True,'font_color':'#FFD700'}
    s=render_settings({'name':'Song'},'lyric',p)
    assert (s.caption_highlight_color,s.caption_highlight_opacity)==('#0028FF',.5)
    ass=subtitle_ass([Cue(0,2,'첫 구절'),Cue(2,4,'둘째 구절')],s,1920,1080)
    assert r'\1c&HFF2800&\alpha&H80&' in ass
    s=render_settings({'name':'Song'},'lyric',p|{'lyric_highlight_color':'#112233','lyric_highlight_opacity':80})
    assert r'\1c&H332211&\alpha&H33&' in subtitle_ass([Cue(0,2,'첫 구절')],s,1920,1080)
    from webstudio.video_profiles import profile
    track={'name':'Song','video_profiles':{'lyric':defaults('lyric')}}
    now=profile(track,'lyric').model_dump()
    old={k:v for k,v in now.items() if not k.startswith('lyric_highlight_')}
    assert provenance(track,'lyric',now)==provenance(track,'lyric',old)
    assert provenance(track,'lyric',now|{'lyric_highlight_opacity':70})!=provenance(track,'lyric',old)


@pytest.mark.parametrize('kind',['lyric','lyric_wide','lyric_short','i2mv'])
def test_new_text_fields_keep_old_fingerprints(kind):
    # 제목·부제목·가사 공통 설정과 막대 높이: 기본값(비워 둔 칸)이면 예전 영상 지문이 그대로
    from webstudio.video_profiles import profile, provenance, NEW_DEFAULTS
    track={'name':'Song','video_profiles':{kind:defaults(kind)},
           'legacy_video_settings':{kind:{'title':{'color':'#ABCDEF','outline':3}}}}
    now=profile(track,kind).model_dump()
    old={k:v for k,v in now.items() if k not in NEW_DEFAULTS}
    assert provenance(track,kind,now)==provenance(track,kind,old)
    assert provenance(track,kind,now|{'title_italic':True})!=provenance(track,kind,old)


def test_title_style_fields_override_only_when_set():
    p=defaults('playlist')
    legacy={'title':{'color':'#ABCDEF','outline':3.}}
    s=render_settings({'name':'Song','legacy_settings':legacy},'playlist',p)
    assert (s.title.color,s.title.outline,s.title.italic,s.title.band)==('#ABCDEF',3.,False,False)
    s=render_settings({'name':'Song','legacy_settings':legacy},'playlist',
                      p|{'title_color':'#FFD700','title_italic':True,'title_band':True,'title_band_opacity':70,
                         'subtitle_bold':False,'subtitle_shadow':0})
    assert (s.title.color,s.title.italic,s.title.band,s.title.band_color,s.title.band_opacity)==('#FFD700',True,True,'#0028FF',.7)
    assert (s.subtitle.bold,s.subtitle.shadow_size)==(False,0)


def test_title_band_paints_full_width_row(tmp_path):
    from studio.titles import title_pil
    p=defaults('playlist')|{'title':'Band','title_band':True,'title_band_color':'#0000FF','title_band_opacity':100,'subtitle_show':False}
    s=render_settings({'name':'Song'},'playlist',p)
    image=np.asarray(title_pil(s,1280,720))
    y=round(720*p['title_y']/100)
    assert tuple(image[y,3])==(0,0,255,255) and tuple(image[y,1276])==(0,0,255,255)
    assert image[min(719,y+120),3,3]==0


def test_lyric_italic_position_and_effect_scope():
    from studio.video import subtitle_ass
    from studio.captions import highlight_boxes
    p=defaults('playlist')|{'italic':True,'lyric_x':30,'lyric_highlight':True,'lyric_fx_all':True,'lyric_fx_current':False,'neighbors':'both'}
    s=render_settings({'name':'Song'},'playlist',p)
    cues=[Cue(0,2,'첫 구절'),Cue(2,4,'둘째 구절'),Cue(4,6,'셋째 구절')]
    assert 'Style: Main' in (ass:=subtitle_ass(cues,s,1920,1080)) and ',-1,-1,0,0,' in ass.split('Style: Main')[1].split('\n')[0]
    assert r'\p1\fax-0.21' in ass   # 글자 윤곽(도형)은 \fax로 기울인다
    timeline=caption_timeline(cues,s,1920,1080)
    assert timeline.x==pytest.approx(1920*.3)
    boxes=highlight_boxes(timeline.at(3),s,timeline,1080)
    assert boxes==[tuple(timeline.clip)]                       # 전체 가사 음영만(표시 구절 음영 끔)
    assert s.shadow_enabled is False and s.neighbor_shadow_enabled is True
    default=render_settings({'name':'Song'},'playlist',defaults('playlist'))
    assert caption_timeline(cues,default,1920,1080).x==960


def test_visualizer_height_scales_bars():
    s=VideoSettings(visualizer='columns')
    a=np.stack([np.sin(np.arange(48000)*.05)]*2)
    base=np.asarray(visualizer_paths(a,.5,s,1280,720))
    s.visualizer_height=2.
    tall=np.asarray(visualizer_paths(a,.5,s,1280,720))
    y=720*s.visualizer_y/100
    grow=(y-tall[:,:,1].min(axis=1))/(y-base[:,:,1].min(axis=1))
    assert grow.max()==pytest.approx(2,rel=.05)

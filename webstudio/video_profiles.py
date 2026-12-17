"""Independent, validated settings for shorts, playlists, and lyric videos."""
from __future__ import annotations

import hashlib
import json
from typing import Literal, Annotated
from pathlib import Path
from pydantic import BaseModel, ConfigDict, Field
from .lyric_layout import lyric_preset, layout, LAYOUT_VERSION
REELS_VERSION = 'reels-safe-v2'
from .video_units import pt_pct, px_pct, to_pct, to_legacy

# 리릭 엔진 세 칸: 세로형(곡 전체) · 가로형(곡 전체) · 세로 하이라이트(쇼츠 구간). 비율은 칸이 정한다
LYRIC_KINDS = ('lyric', 'lyric_wide', 'lyric_short')
ASPECTS = {'lyric': '9:16', 'lyric_wide': '16:9', 'lyric_short': '9:16'}
KINDS = LYRIC_KINDS + ('i2mv',)
FONT_NAMES = ['맑은 고딕', 'Arial', 'Georgia', 'Segoe UI', '바탕', '궁서']
font_file=Path(__file__).parent/'static'/'fonts.json'
if font_file.exists():
    FONT_NAMES=list(dict.fromkeys(FONT_NAMES+json.loads(font_file.read_text(encoding='utf-8-sig'))))
# 서버를 켤 때 이 PC에 설치된 글꼴을 더한다(새로 설치한 글꼴은 서버만 다시 켜면 목록에 나온다)
from .system_fonts import installed_families
FONT_NAMES=list(dict.fromkeys(FONT_NAMES+sorted(installed_families())))
FontName=Annotated[str,Field(min_length=1,max_length=120,pattern=r'^[^,\r\n"\\<>;{}]+$')]
Color = str


class VideoProfile(BaseModel):
    model_config = ConfigDict(validate_default=True, extra='forbid', allow_inf_nan=False)
    aspect: Literal['9:16', '16:9'] = '16:9'
    resolution: Literal['fhd', 'hd'] = 'fhd'
    background: Literal['fixed', 'mirror'] = 'mirror'
    cover_ratio: Literal['original', '1:1', '16:9', '9:11', '4:3', '3:4', '9:16', '6:4', '4:6'] = 'original'
    font: FontName = 'hoonsGotic'                 # 새 곡의 가사 글꼴 기본값
    size_unit: Literal['pct'] = 'pct'   # 크기는 모두 화면 짧은 변 대비 % (video_units)
    font_size: float = Field(pt_pct(36), ge=1, le=15)
    font_color: str = Field('#FFFFFF', pattern=r'^#[0-9a-fA-F]{6}$')
    bold: bool = True
    outline: float = Field(px_pct(2), ge=0, le=1)
    outline_color: str = Field('#101018', pattern=r'^#[0-9a-fA-F]{6}$')
    shadow: float = Field(px_pct(2), ge=0, le=1.5)
    shadow_color: str = Field('#000000', pattern=r'^#[0-9a-fA-F]{6}$')
    lyric_y: float = Field(79, ge=15, le=92)
    lines: int = Field(1, ge=1, le=3)
    neighbors: Literal['current', 'next', 'both', 'stack'] = 'current'
    layout_version: Literal[2] = 2
    lyric_auto_layout: bool = True
    lyric_layout: Literal['default', 'reels'] = 'default'     # 화면 가림 피하기(릴스: 세로 화면의 버튼·설명 자리를 비움)
    lyric_highlight: bool = False
    lyric_highlight_color: str = Field('', pattern=r'^(#[0-9a-fA-F]{6})?$')   # 현재 구절 음영 색 · 비우면 글자색의 보색
    lyric_highlight_opacity: float = Field(50, ge=0, le=100)                 # 음영 불투명도 %
    italic: bool = False                                     # 가사 기울임
    lyric_x: float | None = Field(None, ge=0, le=100)        # 가사 가로 위치 · 비우면 가운데(리릭은 가사 영역 가운데)
    lyric_fx_all: bool = False                               # 전체 가사(앞뒤 구절 포함)에 음영·그림자
    lyric_fx_current: bool = True                            # 표시 구절(현재 구절)에 음영·그림자
    visualizer_height: float = Field(100, ge=20, le=300)     # 막대 높이 최대 · 기본 대비 %
    # 제목: 비워 둔 칸(None)은 예전 그대로(기존 Studio 설정 또는 흰 글자·굵게·2px 테두리와 그림자)
    title_color: str | None = Field(None, pattern=r'^#[0-9a-fA-F]{6}$')
    title_bold: bool | None = None
    title_italic: bool = False
    title_outline: float | None = Field(None, ge=0, le=1)
    title_outline_color: str | None = Field(None, pattern=r'^#[0-9a-fA-F]{6}$')
    title_shadow: float | None = Field(None, ge=0, le=1.5)
    title_shadow_color: str | None = Field(None, pattern=r'^#[0-9a-fA-F]{6}$')
    title_band: bool = False                                   # 글자 줄 음영(가로 띠)
    title_band_color: str = Field('', pattern=r'^(#[0-9a-fA-F]{6})?$')       # 비우면 글자색의 보색
    title_band_opacity: float = Field(50, ge=0, le=100)
    # 부제목: 비워 둔 칸(None)은 예전 그대로(기존 Studio 설정 또는 흰 글자·굵게·2px 테두리와 그림자)
    subtitle_color: str | None = Field(None, pattern=r'^#[0-9a-fA-F]{6}$')
    subtitle_bold: bool | None = None
    subtitle_italic: bool = False
    subtitle_outline: float | None = Field(None, ge=0, le=1)
    subtitle_outline_color: str | None = Field(None, pattern=r'^#[0-9a-fA-F]{6}$')
    subtitle_shadow: float | None = Field(None, ge=0, le=1.5)
    subtitle_shadow_color: str | None = Field(None, pattern=r'^#[0-9a-fA-F]{6}$')
    subtitle_band: bool = False                                   # 글자 줄 음영(가로 띠)
    subtitle_band_color: str = Field('', pattern=r'^(#[0-9a-fA-F]{6})?$')       # 비우면 글자색의 보색
    subtitle_band_opacity: float = Field(50, ge=0, le=100)
    captions: bool = True
    visualizer: Literal['bars', 'columns', 'wave', 'none'] = 'bars'
    visualizer_color: str = Field('#B8F4D2', pattern=r'^#[0-9a-fA-F]{6}$')
    visualizer_y: float = Field(92, ge=5, le=97)
    visualizer_shadow: float = Field(px_pct(4), ge=0, le=1.5)
    visualizer_shadow_color: str = Field('#000000', pattern=r'^#[0-9a-fA-F]{6}$')
    visualizer_roundness: float = Field(70, ge=0, le=100)
    visualizer_width: float = Field(70, ge=5, le=100)
    visualizer_thickness: float = Field(px_pct(4), ge=.05, le=3)
    visualizer_bars: int = Field(48, ge=8, le=64)                 # 막대 수(짝수)
    visualizer_fill: float | None = Field(60, ge=5, le=100)       # 막대 굵기 · 한 칸 대비 %(None: 예전 굵기)
    visualizer_scale: Literal['db', 'auto'] = 'auto'               # 막대 높이: auto=40Hz~16kHz · 곡마다 막대별 평소 범위를 0~1로, db=예전 한 기준
    title: str = Field('', max_length=160)
    subtitle: str = Field('', max_length=200)
    title_show: bool = True
    title_size: float = Field(pt_pct(38), ge=1, le=15)
    title_y: float = Field(10, ge=3, le=95)
    title_x: float = Field(50, ge=0, le=100)
    title_font: FontName = 'hoonsGotic SemiBold'    # 새 곡의 제목 글꼴 기본값
    subtitle_font: FontName = 'Segoe UI'
    subtitle_show: bool = True
    subtitle_size: float = Field(pt_pct(24), ge=.5, le=15)
    subtitle_x: float = Field(50, ge=0, le=100)
    subtitle_y: float = Field(19, ge=0, le=100)
    clip_start: float = Field(0, ge=0, le=899)
    clip_duration: float = Field(60, ge=1, le=900)
    clip_fade_in: float = Field(.25, ge=0, le=5)     # 하이라이트 앞 음성 페이드 인(초)
    clip_fade_out: float = Field(1.5, ge=0, le=5)    # 하이라이트 끝 음성 페이드 아웃(초)
    blur: float = Field(10, ge=5, le=80)
    darkness: float = Field(.05, ge=0, le=.85)
    cover_scale: float = Field(80, ge=35, le=150)
    # 앨범 커버 가운데 위치(화면 %). 비워 두면(None) 배치(lyric-layouts.json)의 자리를 따른다
    cover_x: float | None = Field(None, ge=0, le=100)
    cover_y: float | None = Field(None, ge=0, le=100)


def defaults(kind):
    # 하이라이트(lyric_short) 기본 길이 30초. 비율은 칸마다 정해져 있다(ASPECTS)
    # 기본 화면 9:16, 앨범 커버 1:1 (모든 형식)
    result = VideoProfile(aspect=ASPECTS.get(kind, '9:16'), cover_ratio='1:1', font_size=pt_pct(36),
                        clip_duration=30 if kind == 'lyric_short' else 60,
                        cover_scale=100 if kind in LYRIC_KINDS else 80).model_dump()
    if kind in LYRIC_KINDS:
        result.update(lyric_preset(result['aspect']))
    return result


def platform_default(kind):
    """곡에 저장된 설정이 없을 때 쓰는 값: Instagram 기본값 칸(가로형은 YouTube 칸). 없으면 빈 값 → 내장 기본값."""
    from . import store
    platform='youtube' if kind == 'lyric_wide' else 'instagram'
    slot=((store.STATE.get('video_presets') or {}).get(platform) or {}).get(kind)
    return dict(slot) if isinstance(slot, dict) and slot else {}


def profile(track, kind):
    if kind not in KINDS:
        raise ValueError('지원하지 않는 영상 종류입니다.')
    own=track.get('video_profiles', {})
    if kind == 'lyric_short':      # 하이라이트는 세로형 설정 그대로, 가사로 고른 구간만 따로 저장한다
        clip=own.get('lyric_short') or {}
        clip_keys=('clip_start', 'clip_duration', 'clip_fade_in', 'clip_fade_out')
        saved={**{k: v for k, v in (own.get('lyric') or platform_default('lyric')).items() if k not in clip_keys},
               **{k: clip[k] for k in clip_keys if k in clip}}
    else:
        saved=own.get(kind, {}) or platform_default(kind)
    if not saved and kind == 'lyric_wide':     # 가로형은 배치가 달라 제목·부제 글자만 가져온다
        saved={k: v for k, v in (own.get('lyric') or {}).items() if k in ('title', 'subtitle')}
        if saved:
            saved['visualizer_fill']=60     # 새 곡과 같은 막대 굵기(예전 가는 막대로 돌아가지 않게)
    legacy=track.get('legacy_video_settings',{}).get(kind,{})
    preserved={new:legacy[old] for old,new in {'visualizer_width':'visualizer_width',
               'visualizer_shadow_size':'visualizer_shadow','visualizer_shadow_color':'visualizer_shadow_color',
               'visualizer_thickness':'visualizer_thickness'}.items() if legacy.get(old) is not None}
    for section in ('title','subtitle'):
        for old,new in {'font':section+'_font','x':section+'_x','y':section+'_y','font_size_pt':section+'_size'}.items():
            if old in legacy.get(section,{}):
                preserved[new]=legacy[section][old]
    # 예전 단위(pt·px)로 저장된 값은 여기서 %로 바꾼다
    saved=to_pct(saved) if saved else {}
    if saved and 'visualizer_fill' not in saved:   # 예전에 저장한 설정은 예전 막대 굵기 그대로
        saved['visualizer_fill'] = None
    preserved={k:v for k,v in to_pct(preserved).items() if k!='size_unit'}
    values={**defaults(kind), **preserved, **saved}
    if kind in LYRIC_KINDS:
        values['aspect']=ASPECTS[kind]
        if values['aspect']=='16:9':
            values['lyric_layout']='default'    # 릴스 배치는 세로 화면 전용
        variant=values.get('lyric_layout','default')
        if saved.get('layout_version') != 2:
            values.update(lyric_preset(values['aspect'], variant))
        if values['lyric_auto_layout']:
            values['lyric_y']=layout(values['aspect'], variant)['lyric_y']
        else:
            _,top,_,bottom=layout(values['aspect'], variant)['captions']
            values['lyric_y']=min(bottom-3,max(top+3,values['lyric_y']))
    return VideoProfile(**values)


# 새로 생긴 칸의 기본값(예전 영상과 똑같이 나온다)
NEW_DEFAULTS = {'clip_fade_in': .25, 'clip_fade_out': 1.5, 'lyric_layout': 'default', 'italic': False, 'lyric_x': None, 'lyric_fx_all': False, 'lyric_fx_current': True,
                'visualizer_height': 100, 'cover_x': None, 'cover_y': None, **{f'{s}_{k}': v for s in ('title', 'subtitle') for k, v in {
                    'color': None, 'bold': None, 'italic': False, 'outline': None, 'outline_color': None,
                    'shadow': None, 'shadow_color': None, 'band': False, 'band_color': '', 'band_opacity': 50}.items()}}


def complement(color):
    """#RRGGBB의 보색(각 채널을 255에서 뺀 색)."""
    return '#%06X' % (0xFFFFFF - int(color[1:7], 16))


def highlight_color(p):
    return p.lyric_highlight_color or complement(p.font_color)


def canvas(settings):
    size = (1920, 1080) if settings.resolution == 'fhd' else (1280, 720)
    return size[::-1] if settings.aspect == '9:16' else size


def provenance(track, kind, settings=None):
    settings = to_legacy(settings or profile(track, kind).model_dump())
    for key in ('title_show', 'subtitle_show'):   # 켜져 있으면(기본) 예전에 만든 영상과 지문이 같다
        if settings.get(key, True):
            settings.pop(key, None)
    if settings.get('visualizer_bars', 48) == 48:      # 예전 막대(48개 · 예전 굵기)면 예전 지문과 같다
        settings.pop('visualizer_bars', None)
    for key, value in NEW_DEFAULTS.items():             # 새로 생긴 칸이 기본값이면 예전 영상 지문과 같다
        if settings.get(key, value) == value:
            settings.pop(key, None)
    if not settings.get('lyric_highlight_color'):      # 음영 기본값(보색 · 50%)이면 예전 지문과 같다
        settings.pop('lyric_highlight_color', None)
    if settings.get('lyric_highlight_opacity', 50) == 50:
        settings.pop('lyric_highlight_opacity', None)
    if settings.get('visualizer_fill', None) is None:
        settings.pop('visualizer_fill', None)
    if settings.get('visualizer') not in ('bars', 'columns') or settings.get('visualizer_scale') == 'db':
        settings.pop('visualizer_scale', None)   # 막대가 아니면 결과가 같다 · db는 예전 지문 그대로
    values = dict(settings=settings, master=track.get('master'),
                  srt=track.get('srt'), image=track.get(kind+'_image') or track.get('image'),
                  cover=track.get('album_cover'), background=track.get('lyric_background'), name=track['name'])
    if kind == 'i2mv':
        from .motion_frames import MOTION_VERSION
        values['motion_version']=MOTION_VERSION
        values['i2mv']=track.get('i2mv',{})
        values['i2mv_assets']=track.get('i2mv_assets',{})
    if kind in LYRIC_KINDS:
        values['layout'] = LAYOUT_VERSION
        if settings.get('lyric_layout', 'default') != 'default':
            values['layout_variant'] = REELS_VERSION   # 릴스 배치를 다듬으면 릴스 영상만 다시 만든다
    if values['settings'].get('visualizer') in ('bars', 'columns'):
        values['visualizer_version'] = 'mirrored-stereo-energy-v2'
    return hashlib.sha256(json.dumps(values, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:20]


def from_legacy(item, kind):
    old = item.get('settings', {})
    value = to_legacy(defaults(kind))
    size = old.get('canvas', '')
    value.update(aspect='9:16' if size in ('1080x1920', '720x1280') else '16:9' if size in ('1920x1080','1280x720') else value['aspect'],
                 resolution='hd' if size in ('1280x720', '720x1280') else 'fhd')
    mapping = {'font':'font', 'font_size_pt':'font_size', 'color':'font_color', 'bold':'bold',
               'outline':'outline', 'outline_color':'outline_color', 'shadow_size':'shadow',
               'shadow_color':'shadow_color', 'y':'lyric_y', 'lines':'lines', 'neighbors':'neighbors',
               'visualizer':'visualizer', 'visualizer_color':'visualizer_color', 'visualizer_y':'visualizer_y',
               'visualizer_width':'visualizer_width','visualizer_shadow_size':'visualizer_shadow',
               'visualizer_shadow_color':'visualizer_shadow_color'}
    for source, target in mapping.items():
        if old.get(source) is not None:
            value[target] = old[source]
    value['captions'] = item.get('show_subtitles', True)
    value['title'] = old.get('title', {}).get('text', '')
    value['subtitle'] = old.get('subtitle', {}).get('text', '')
    for section in ('title','subtitle'):
        for field,key in {'font':section+'_font','x':section+'_x','y':section+'_y','font_size_pt':section+'_size'}.items():
            if field in old.get(section,{}):
                value[key]=old[section][field]
    value['title_size'] = min(100, max(12, old.get('title', {}).get('font_size_pt', 38)))
    value['title_y'] = min(95, max(3, old.get('title', {}).get('y', 10)))
    if value['font'] not in FONT_NAMES:
        value['font'] = '맑은 고딕'
    if value['visualizer'] not in ('bars', 'columns', 'wave', 'none'):
        value['visualizer'] = 'wave'
    for key, bounds in {'font_size':(12,100),'lyric_y':(15,92),'lines':(1,3),'outline':(0,8),'shadow':(0,12),'visualizer_y':(5,97)}.items():
        value[key] = min(bounds[1], max(bounds[0], value[key]))
    return VideoProfile(**to_pct(value)).model_dump()

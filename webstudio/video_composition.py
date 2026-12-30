"""One composition path for render previews and final music videos."""
from pathlib import Path
from PIL import Image, ImageOps, ImageFilter, ImageEnhance
from studio.project import VideoSettings
from .video_profiles import VideoProfile, canvas, highlight_color, complement, LYRIC_KINDS
from .video_units import pixels, BASE
from .lyric_layout import layout


class LyricSettings(VideoSettings):
    # Render-only region; keep the desktop dataclass/schema and signatures intact.
    caption_region = (45., 95.)
    caption_vertical = (17., 83.)


def compose_image(item, kind, settings, output):
    width, height = canvas(settings)
    if kind not in LYRIC_KINDS:
        source = item.get('background_image')
        if not source:
            raise ValueError('이 형식의 배경 이미지를 등록해 주세요.')
        with Image.open(source) as raw:
            raw = ImageOps.exif_transpose(raw).convert('RGB')
            picture = ImageOps.contain(raw, (width, height), Image.Resampling.LANCZOS)
            background = Image.new('RGB', (width, height), '#101413')
            background.paste(picture, ((width-picture.width)//2, (height-picture.height)//2))
    else:
        if not item.get('cover'):
            raise ValueError('리릭 비디오의 앨범 커버를 등록해 주세요.')
        with Image.open(item['cover']) as raw:
            cover = ImageOps.exif_transpose(raw).convert('RGB')
        if settings.background == 'mirror':
            background = ImageOps.fit(cover, (width, height), Image.Resampling.LANCZOS)
            background = background.filter(ImageFilter.GaussianBlur(settings.blur*width/1080))
        else:
            if not item.get('lyric_background'):
                raise ValueError('고정 배경 이미지를 별도로 등록해 주세요.')
            with Image.open(item['lyric_background']) as raw:
                background = ImageOps.fit(ImageOps.exif_transpose(raw).convert('RGB'), (width, height), Image.Resampling.LANCZOS)
        background = ImageEnhance.Brightness(background).enhance(1-settings.darkness)
        if settings.cover_ratio != 'original':
            a, b = map(int, settings.cover_ratio.split(':'))
            target = (max(1, round(cover.height*a/b)), cover.height)
            cover = ImageOps.fit(cover, target, Image.Resampling.LANCZOS)
        scale = settings.cover_scale/100
        spec = layout(settings.aspect, settings.lyric_layout)
        cx, cy, bw, bh = spec['cover']
        if settings.cover_x is not None: cx = settings.cover_x/100     # 직접 옮긴 커버 위치
        elif not settings.captions: cx = .5                            # 일반형: 가사 자리가 없으니 가운데
        if settings.cover_y is not None: cy = settings.cover_y/100
        box = (round(width*bw*scale), round(height*bh*scale))
        cover = ImageOps.contain(cover, box, Image.Resampling.LANCZOS)
        x, y = round(width*cx-cover.width/2), round(height*cy-cover.height/2)
        portrait = settings.aspect == '9:16'
        length = height if portrait else width
        shade = Image.new('RGBA',(1,length) if portrait else (length,1))
        shade.putdata([(0,0,0,round(85*max(0,min(1,(px/length-(.52 if portrait else .40))/.20)))) for px in range(length)])
        background = Image.alpha_composite(background.convert('RGBA'),shade.resize((width,height)))
        # A soft shadow separates the original cover from its blurred surroundings.
        shadow = Image.new('RGBA', background.size)
        from PIL import ImageDraw
        ImageDraw.Draw(shadow).rounded_rectangle((x-8,y+8,x+cover.width+8,y+cover.height+20),radius=12,fill=(0,0,0,160))
        background = Image.alpha_composite(background.convert('RGBA'),shadow.filter(ImageFilter.GaussianBlur(18)))
        background.paste(cover,(x,y))
        background = background.convert('RGB')
    background.save(output, quality=95)
    return output


def render_settings(item, kind, options):
    p = VideoProfile(**options)
    width, height = canvas(p)
    # Preserve unexposed desktop title/visualizer properties while replacing editable controls.
    legacy = item.get('legacy_settings') or {}
    allowed = VideoSettings.__dataclass_fields__
    legacy = {k:v for k,v in legacy.items() if k in allowed}
    settings = (LyricSettings if kind in LYRIC_KINDS else VideoSettings)(**legacy)
    # 크기는 화면 짧은 변 대비 %: 픽셀은 이 화면 크기로, pt는 픽셀의 3/4(96/72)
    px = lambda pct: pixels(pct, width, height)
    pt = lambda pct: px(pct)*3/4
    settings.canvas = f'{width}x{height}'
    settings.encoder = 'auto'   # 그래픽카드 우선, 쓸 수 없으면 CPU(도중에 실패하면 render_worker가 CPU로 다시)
    settings.fps = 30
    settings.font = p.font
    settings.font_size_pt = pt(p.font_size)
    settings.color, settings.bold = p.font_color, p.bold
    settings.outline, settings.outline_color = px(p.outline), p.outline_color
    settings.shadow_size, settings.shadow_color = px(p.shadow), p.shadow_color
    settings.italic = p.italic
    # 음영·그림자 범위: 표시 구절(현재) / 전체 가사(앞뒤 구절까지). 전체를 끄면 앞뒤 구절은 예전 기본 그림자
    settings.shadow_enabled = p.shadow > 0 and p.lyric_fx_current
    if p.lyric_fx_all:
        settings.neighbor_shadow_enabled = p.shadow > 0
        settings.neighbor_shadow_size, settings.neighbor_shadow_color = px(p.shadow), p.shadow_color
    settings.caption_highlight = p.lyric_highlight and p.lyric_fx_current
    settings.caption_highlight_all = p.lyric_highlight and p.lyric_fx_all
    settings.caption_highlight_color = highlight_color(p)
    settings.caption_highlight_opacity = p.lyric_highlight_opacity/100
    settings.caption_x = p.lyric_x
    settings.y, settings.lines, settings.neighbors = p.lyric_y, p.lines, p.neighbors
    if kind in LYRIC_KINDS:
        spec=layout(p.aspect, p.lyric_layout)
        left,top,right,bottom=spec['captions']
        settings.caption_region=(left,right)
        settings.caption_vertical=(top,bottom)
        settings.y=spec['lyric_y'] if p.lyric_auto_layout else min(bottom-3,max(top+3,p.lyric_y))
        if p.lyric_auto_layout:
            settings.caption_x = None     # 자동 배치: 가사 영역 가운데
        settings.neighbor_color='#AAB3C2'
    settings.visualizer, settings.visualizer_color, settings.visualizer_y = p.visualizer, p.visualizer_color, p.visualizer_y
    settings.visualizer_shadow_size=px(p.visualizer_shadow)
    settings.visualizer_shadow_color=p.visualizer_shadow_color
    settings.visualizer_roundness=p.visualizer_roundness
    settings.visualizer_width=p.visualizer_width
    settings.visualizer_thickness=px(p.visualizer_thickness)
    settings.visualizer_column_weight=p.visualizer_thickness/100*BASE   # 막대그래프 굵기 비율(FHD 기준 값)
    settings.visualizer_bars, settings.visualizer_fill = p.visualizer_bars, p.visualizer_fill
    settings.visualizer_scale = p.visualizer_scale
    settings.title.text = (p.title or item['name']) if p.title_show else ''
    settings.title.font_size_pt, settings.title.y = pt(p.title_size), p.title_y
    settings.title.font,settings.title.x=p.title_font,p.title_x
    settings.subtitle.text = p.subtitle if p.subtitle_show else ''
    settings.subtitle.font,settings.subtitle.font_size_pt=p.subtitle_font,pt(p.subtitle_size)
    settings.subtitle.x,settings.subtitle.y=p.subtitle_x,p.subtitle_y
    settings.visualizer_height = p.visualizer_height/100
    for name in ('title', 'subtitle'):    # 비워 둔 칸은 예전 값 그대로
        t, get = getattr(settings, name), lambda k: getattr(p, f'{name}_{k}')
        if get('color') is not None: t.color = get('color')
        if get('bold') is not None: t.bold = get('bold')
        if get('outline') is not None: t.outline = px(get('outline'))
        if get('outline_color') is not None: t.outline_color = get('outline_color')
        if get('shadow') is not None: t.shadow_size = px(get('shadow'))
        if get('shadow_color') is not None: t.shadow_color = get('shadow_color')
        t.italic, t.band = get('italic'), get('band')
        t.band_color = get('band_color') or complement(t.color)
        t.band_opacity = get('band_opacity')/100
    settings.transition = 'cut'
    return settings

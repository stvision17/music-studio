"""Shared, seekable lyric-scroll timeline for Qt preview and ASS export."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, replace
from functools import lru_cache

from .text_geometry import fitted_lines, text_width

SCROLL_CS = 36
BRIDGE_GAP_CS = 150
PT_TO_PX = 96/72
CAPTION_WIDTH = .8  # Always reserve 10% on each side, including older projects.


def font_pixels(settings, height):
    return (settings.font_size_pt*PT_TO_PX if settings.font_size_pt is not None
            else height*settings.font_size/100)


def rgb(value):
    return tuple(int(value[i:i+2], 16) for i in (1, 3, 5))


@dataclass(frozen=True)
class CaptionRow:
    index: int
    text: str
    y: float
    size: float
    scale: float = 1.
    opacity: float = 255.
    color: tuple = (255, 255, 255)
    shadow_color: tuple = (0, 0, 0)
    shadow: float = 0.


def blend_row(a, b, progress):
    return replace(a, y=a.y+(b.y-a.y)*progress,
                   scale=a.scale+(b.scale-a.scale)*progress,
                   opacity=a.opacity+(b.opacity-a.opacity)*progress,
                   color=tuple(x+(y-x)*progress for x, y in zip(a.color, b.color)),
                   shadow_color=tuple(x+(y-x)*progress for x, y in zip(a.shadow_color, b.shadow_color)),
                   shadow=a.shadow+(b.shadow-a.shadow)*progress)


@dataclass(frozen=True)
class CaptionScene:
    start: int  # Centiseconds: exactly the same boundaries as ASS events.
    end: int
    pairs: tuple[tuple[CaptionRow, CaptionRow], ...]

    def rows_at(self, time_cs):
        progress = min(1., max(0., (time_cs-self.start)/(self.end-self.start)))
        return tuple(blend_row(a, b, progress) for a, b in self.pairs)


@dataclass(frozen=True)
class CaptionTimeline:
    scenes: tuple[CaptionScene, ...]
    starts: tuple[int, ...]
    x: float
    clip: tuple[float, float, float, float]

    def at(self, seconds):
        time_cs = seconds*100
        index = bisect_right(self.starts, time_cs)-1
        if index < 0 or time_cs >= self.scenes[index].end:
            return ()
        return self.scenes[index].rows_at(time_cs)


def caption_timeline(cues, settings, width, height):
    records = tuple((c.start, c.end, c.text) for c in cues)
    options = (font_pixels(settings, height), settings.font, settings.bold, settings.y,
               settings.scale_x, settings.scale_y, settings.lines, settings.neighbors, settings.outline,
               settings.color, settings.shadow_enabled, settings.shadow_color, settings.shadow_size,
               settings.neighbor_color, settings.neighbor_size_offset, settings.neighbor_shadow_enabled,
               settings.neighbor_shadow_color, settings.neighbor_shadow_size,
               tuple(settings.caption_region) if getattr(settings,'caption_region',None) else None,
               tuple(settings.caption_vertical) if getattr(settings,'caption_vertical',None) else None,
               getattr(settings,'caption_x',None))
    return _compile(records, options, width, height)


def highlight_boxes(rows, settings, timeline, height):
    """줄 음영: 전체 가사(가사 영역 전체 한 장) + 표시 구절(현재 줄)."""
    boxes = []
    if rows and getattr(settings, 'caption_highlight_all', False):
        boxes.append(tuple(timeline.clip))
    box = highlight_box(rows, settings, timeline, height)
    return boxes+[box] if box else boxes


def highlight_box(rows, settings, timeline, height):
    if not getattr(settings,'caption_highlight',False) or not rows:
        return None
    y=height*settings.y/100
    current=min(rows,key=lambda row:abs(row.y-y))
    half=current.size*((current.text.count('\n')+1)*.625+.25)
    left,top,right,bottom=timeline.clip
    return (left,max(top,y-half),right,min(bottom,y+half))


@lru_cache(maxsize=12)
def _compile(records, options, width, height):
    (font_size, family, bold, y_pct, scale_x, scale_y, lines, mode, outline,
     color, shadow_on, shadow_color, shadow_size, neighbor_color, size_offset,
     neighbor_shadow_on, neighbor_shadow_color, neighbor_shadow_size, region, vertical, center_x) = options
    size = font_size
    x, y = width/2, height*y_pct/100
    left, right = (width*region[0]/100,width*region[1]/100) if region else (width*.1,width*.9)
    if region:
        x = (left+right)/2
    # Include the outer stroke/shadow in the safe area, not only the glyph fill.
    shadow = max(shadow_size if shadow_on else 0.,
                 neighbor_shadow_size if neighbor_shadow_on and mode != 'current' else 0.)
    padding = outline*max(1., scale_x/100)+shadow+1.
    usable = max(1., (right-left if region else width*CAPTION_WIDTH)-2*padding)
    if center_x is not None:   # 가로 위치: 화면(리릭은 가사 영역) 안에서 옮기고, 넘치지 않게 폭을 줄인다
        low, high = (left, right) if region else (0., float(width))
        x = min(high, max(low, width*center_x/100))
        usable = max(1., min(usable, 2*min(x-low, high-x)-2*padding))
    # Keep each lyric's line breaks and font shape throughout its entire journey.
    texts = [fitted_lines(text, lines, usable/max(.01, size*scale_x/100), family, bold)
             for _, _, text in records]
    max_lines = max((text.count('\n')+1 for text in texts), default=1)
    radius = 2 if mode == 'stack' else 1
    if mode == 'stack' and vertical:
        # Five large lyric rows must fit between the cover/title and visualizer.
        size=min(size,height*(vertical[1]-vertical[0])/100/(5*(max_lines*1.25+.3)))
    gap = size*(max_lines*.8+.65)*scale_y/100
    if mode == 'stack':
        gap=size*(max_lines*1.25+.3)*scale_y/100
    margin = size*max_lines*.7*scale_y/100 + outline*2 + max(shadow_size, neighbor_shadow_size) + 2
    clip = (0., max(0., y-radius*gap-margin), float(width), min(float(height), y+radius*gap+margin))
    if region:
        clip = (left,clip[1],right,clip[3])
    if vertical:
        clip = (clip[0],max(clip[1],height*vertical[0]/100),clip[2],min(clip[3],height*vertical[1]/100))
    rows = [CaptionRow(i, text, y, min(size, usable/max(.01, text_width(text, family, bold)*scale_x/100)))
            for i, text in enumerate(texts)]
    rows = [replace(r, color=rgb(color), shadow_color=rgb(shadow_color),
                    shadow=shadow_size if shadow_on else 0.) for r in rows]
    times = [(max(0, round(start*100)), max(round(start*100)+1, round(end*100)))
             for start, end, _ in records]
    scenes = []

    def neighbor(row, **kwargs):
        return replace(row, scale=max(1., row.size-size_offset*PT_TO_PX)/row.size,
                       color=rgb(neighbor_color), shadow_color=rgb(neighbor_shadow_color),
                       shadow=neighbor_shadow_size if neighbor_shadow_on else 0., **kwargs)

    def slots(index):
        result = {index: rows[index]}
        if mode == 'stack':
            for offset in (-2,-1,1,2):
                if 0 <= index+offset < len(rows):
                    result[index+offset]=neighbor(rows[index+offset],y=y+gap*offset,opacity=170 if abs(offset)==1 else 95)
            return result
        if mode == 'both' and index:
            result[index-1] = neighbor(rows[index-1], y=y-gap)
        if mode in ('both', 'next') and index+1 < len(rows):
            result[index+1] = neighbor(rows[index+1], y=y+gap)
        return result

    def stationary(start, end, state):
        if end > start:
            scenes.append(CaptionScene(start, end, tuple((r, r) for r in state.values())))

    for i, (start, end) in enumerate(times):
        state = slots(i)
        next_start = times[i+1][0] if i+1 < len(times) else None
        joins = (mode in ('both', 'next', 'stack') and next_start is not None
                 and 0 <= next_start-end <= BRIDGE_GAP_CS and next_start > start)
        if not joins:
            stationary(start, end, state)
            continue
        # Arrive at the center exactly at the next cue's timestamp.
        duration = min(SCROLL_CS, max(1, (next_start-start)//2))
        transition = next_start-duration
        stationary(start, transition, state)
        destination = slots(i+1)
        pairs = []
        for index in sorted(state.keys() | destination.keys()):
            a, b = state.get(index), destination.get(index)
            if a is None:
                a = replace(b, y=b.y+gap, opacity=0)
            if b is None:
                b = neighbor(a, y=a.y-gap, opacity=0)
            pairs.append((a, b))
        # ASS supports linear moves. Six continuous pieces approximate smoothstep;
        # Qt samples these same pieces, including the same rounded time boundaries.
        boundaries = sorted({transition+round(duration*j/6) for j in range(7)})
        for begin, finish in zip(boundaries, boundaries[1:]):
            u, v = (begin-transition)/duration, (finish-transition)/duration
            ease_a, ease_b = u*u*(3-2*u), v*v*(3-2*v)
            scenes.append(CaptionScene(begin, finish, tuple(
                (blend_row(a, b, ease_a), blend_row(a, b, ease_b)) for a, b in pairs)))
    return CaptionTimeline(tuple(scenes), tuple(s.start for s in scenes), x, clip)

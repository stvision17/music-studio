"""Identical image colors and audio visualization geometry in preview/export."""
from __future__ import annotations

import io
import math

import numpy as np
from PIL import Image, ImageCms, ImageOps

from . import media
from .subtitles import timestamp

RATE = 48000
WINDOW = 8192
HANN = np.hanning(WINDOW)
# 24 distinct logarithmic bands, 20 Hz–20 kHz. Mirror them for 48 bars.
# The old 2048-point FFT repeated the first bin across five adjacent bars.
BINS = np.rint(np.geomspace(20, 20000, 25)*WINDOW/RATE).astype(int)
POWER_SCALE = 2/(WINDOW*np.sum(HANN**2))
_EDGES = {24: BINS}


def band_edges(half):
    """half개 로그 대역의 FFT 칸 경계(20 Hz–20 kHz). 기본 24대역(막대 48개)은 예전 경계 그대로."""
    if half not in _EDGES:
        edges = np.rint(np.geomspace(20, 20000, half+1)*WINDOW/RATE).astype(int)
        for i in range(1, len(edges)):          # 낮은 대역이 같은 칸으로 겹치지 않게
            edges[i] = max(edges[i], edges[i-1]+1)
        _EDGES[half] = edges
    return _EDGES[half]


def bar_count(settings):
    """막대 수(짝수, 8~64). 가운데를 기준으로 좌우가 대칭이다."""
    count = int(getattr(settings, 'visualizer_bars', None) or 48)
    return max(8, min(64, count - count % 2))
CORNER_ARCS = tuple(tuple((math.cos(math.radians(a)),math.sin(math.radians(a)))
                         for a in np.linspace(begin,begin+90,5)) for begin in (-90,0,90,180))


def spectrum_levels(audio, seconds, fps, bars=48):
    """Seek-independent stereo band energy; bass at the center, treble outside."""
    half = max(1, bars//2)
    if audio is None or audio.size == 0:
        return np.zeros(2*half)
    frame = max(0, math.floor(seconds*fps+1e-6))
    center = round(frame*RATE/fps)
    start, end = center-WINDOW//2, center+WINDOW//2
    chunk = audio[:, max(0, start):max(0, min(audio.shape[1], end))]
    if not chunk.size:
        return np.zeros(2*half)
    chunk = chunk-chunk.mean(axis=1, keepdims=True)
    chunk = np.pad(chunk, ((0, 0), (max(0, -start), max(0, end-audio.shape[1]))))
    chunk = chunk[:, :WINDOW]
    # Sum channel power, not channel waveforms: opposite-phase stereo must react.
    power = np.mean(np.abs(np.fft.rfft(chunk*HANN, axis=1))**2, axis=0)*POWER_SCALE
    edges = band_edges(half)
    energy = np.array([power[a:b].sum() for a, b in zip(edges[:-1], edges[1:])])
    levels = np.clip((10*np.log10(np.maximum(energy, 1e-12))+65)/56, 0, 1)
    return np.concatenate((levels[::-1], levels))


AUTO_RANGE = (40, 16000)   # 노래에 거의 없는 초저역·초고역은 막대에서 뺀다
_AUTO = {}


def _band_db(audio, center, edges):
    start, end = center-WINDOW//2, center+WINDOW//2
    chunk = audio[:, max(0, start):max(0, min(audio.shape[1], end))]
    if not chunk.size:
        return np.full(len(edges)-1, -120.)
    chunk = chunk-chunk.mean(axis=1, keepdims=True)
    chunk = np.pad(chunk, ((0, 0), (max(0, -start), max(0, end-audio.shape[1]))))[:, :WINDOW]
    power = np.mean(np.abs(np.fft.rfft(chunk*HANN, axis=1))**2, axis=0)*POWER_SCALE
    return 10*np.log10(np.maximum([power[a:b].sum() for a, b in zip(edges[:-1], edges[1:])], 1e-12))


def auto_levels(audio, seconds, fps, bars=48):
    """40 Hz–16 kHz 로그 대역. 곡 전체에서 막대마다 평소 범위(하위 10%~상위 97%)를 재서 0~1로 펼쳐
    가운데(저음)부터 끝(고음)까지 모든 막대가 고르게 움직인다. 저음이 가운데, 고음이 바깥."""
    half = max(1, bars//2)
    if audio is None or audio.size == 0:
        return np.zeros(2*half)
    key = (id(audio), audio.shape, half)
    if key not in _AUTO:
        edges = np.rint(np.geomspace(*AUTO_RANGE, half+1)*WINDOW/RATE).astype(int)
        for i in range(1, len(edges)):
            edges[i] = max(edges[i], edges[i-1]+1)
        song = np.array([_band_db(audio, c, edges) for c in range(0, audio.shape[1], RATE//10)])
        _AUTO.clear()   # 한 번에 한 곡만 기억(렌더 중 같은 배열을 다시 씀)
        _AUTO[key] = (edges, np.percentile(song, 10, axis=0), np.percentile(song, 97, axis=0))
    edges, low, high = _AUTO[key]
    frame = max(0, math.floor(seconds*fps+1e-6))
    db = _band_db(audio, round(frame*RATE/fps), edges)
    levels = np.clip((db-low)/np.maximum(high-low, 6.), 0, 1)
    levels[db < -90] = 0   # 무음은 막대 없음
    return np.concatenate((levels[::-1], levels))

# Keep RGB composition until the final, explicit conversion to limited-range HD.
RGB_TO_VIDEO = 'scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p'
VIDEO_COLOR_ARGS = ['-color_range', 'tv', '-colorspace', 'bt709',
                    '-color_primaries', 'bt709', '-color_trc', 'bt709']


def srgb_image(path):
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert('RGB')
        profile = source.info.get('icc_profile')
        if profile:
            image = ImageCms.profileToProfile(image, ImageCms.ImageCmsProfile(io.BytesIO(profile)),
                                             ImageCms.createProfile('sRGB'), outputMode='RGB')
        # Pixels have been normalized; do not carry the old profile into FFmpeg.
        image.info.clear()
        return image


def rounded_bar(left,top,right,bottom,amount):
    radius=min((right-left)/2,(bottom-top)/2)*max(0,min(100,amount))/100
    if radius<=0:
        return ((left,top),(right,top),(right,bottom),(left,bottom))
    points=[]
    centers=((right-radius,top+radius),(right-radius,bottom-radius),(left+radius,bottom-radius),(left+radius,top+radius))
    for (cx,cy),arc in zip(centers,CORNER_ARCS):
        points.extend((cx+radius*x,cy+radius*y) for x,y in arc)
    return tuple(points)


def visualizer_paths(audio, seconds, settings, width, height):
    """Closed polygons in output pixels; time is snapped to the output frame."""
    if settings.visualizer == 'none' or audio is None or audio.size == 0:
        return ()
    frame = max(0, math.floor(seconds*settings.fps+1e-6))
    start = round(frame*RATE/settings.fps)
    chunk = audio[:, start:start+2048].mean(axis=0)
    if not len(chunk):
        return ()
    chunk = np.pad(chunk, (0, 2048-len(chunk)))
    y = height*settings.visualizer_y/100
    # Sub-two-pixel colored strokes disappear unevenly in H.264 4:2:0 chroma.
    thickness = (max(2., width/480) if settings.visualizer_thickness is None
                 else max(1., float(settings.visualizer_thickness)))
    span = width*max(5., min(100., settings.visualizer_width))/100
    left, right = (width-span)/2, (width+span)/2
    thickness = min(thickness, span)
    reach = max(.2, min(3., float(getattr(settings, 'visualizer_height', 1.) or 1.)))   # 막대 높이 최대 배율
    if settings.visualizer in ('bars', 'columns'):
        count = bar_count(settings)
        levels = (auto_levels if getattr(settings, 'visualizer_scale', 'db') == 'auto' else spectrum_levels)(audio, seconds, settings.fps, count)
        result = []
        columns = settings.visualizer == 'columns'
        cell = span/count
        fill = getattr(settings, 'visualizer_fill', None)
        if fill is not None:   # 막대 굵기 = 한 칸 대비 %: 막대 수·해상도가 바뀌어도 비율이 같다
            bar_width = cell*max(5., min(100., float(fill)))/100
        elif columns and getattr(settings,'visualizer_column_weight',None) is not None:
            bar_width=min(cell*.95,cell*.72*settings.visualizer_column_weight/4)
        else:
            bar_width = cell*.72 if columns else min(thickness, cell*.95)
        for i, magnitude in enumerate(levels):
            x = left+bar_width/2+(span-bar_width)*i/max(1, count-1)
            if columns:
                top, bottom = max(0, y-max(thickness, magnitude*height*.08*reach)), y
            else:
                amplitude = min(y, height-y, max(thickness/2, magnitude*height*.04*reach))
                top, bottom = y-amplitude, y+amplitude
            result.append(rounded_bar(x-bar_width/2,top,x+bar_width/2,bottom,
                                      getattr(settings,'visualizer_roundness',0)))
        return tuple(result)
    values = chunk[::16]
    points = np.column_stack((np.linspace(left, right, len(values)),
                              y+values*height*.035*reach))
    # One continuous ribbon, including joints, rather than disjoint line pieces.
    tangent = np.gradient(points, axis=0)
    normal = np.column_stack((-tangent[:, 1], tangent[:, 0]))
    normal *= thickness/2/np.linalg.norm(normal, axis=1)[:, None]
    polygon = np.concatenate((points+normal, (points-normal)[::-1]))
    polygon[:, 0] = np.clip(polygon[:, 0], left, right)
    return (polygon,)


def visualizer_layers(audio, seconds, settings, width, height):
    """Paint the complete shadow first, then the foreground, in both renderers."""
    paths = visualizer_paths(audio, seconds, settings, width, height)
    if not paths:
        return ()
    layers = []
    offset = max(0., settings.visualizer_shadow_size)
    if offset:
        shadow = tuple(np.asarray(points)+offset for points in paths)
        layers.append((settings.visualizer_shadow_color, shadow))
    layers.append((settings.visualizer_color, paths))
    return tuple(layers)


def write_visualizer_ass(path, audio, settings, width, height, length, cancel):
    """Stream frame events to disk; no overlay video or full-frame RGB buffers."""
    color = '&H00'+settings.visualizer_color[5:7]+settings.visualizer_color[3:5]+settings.visualizer_color[1:3]
    with path.open('w', encoding='utf-8-sig') as out:
        out.write(f'''[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
YCbCr Matrix: None
WrapStyle: 2

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Viz,Arial,10,{color},{color},{color},{color},0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1

[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
''')
        for frame in range(math.ceil(length*settings.fps)):
            if cancel.is_set():
                raise media.Cancelled()
            layers = visualizer_layers(audio, frame/settings.fps, settings, width, height)
            # ASS has centisecond precision. Floor boundaries so each actual
            # 24/30/60 fps frame sees its own event, never the preceding one.
            start = math.floor(frame*100/settings.fps)/100
            end = math.floor((frame+1)*100/settings.fps)/100
            for layer, (rgb, paths) in enumerate(layers):
                drawing = ' '.join('m '+f'{p[0][0]:.2f} {p[0][1]:.2f} l '+
                                   ' '.join(f'{x:.2f} {y:.2f}' for x, y in p[1:])+' c' for p in paths)
                bgr = rgb[5:7]+rgb[3:5]+rgb[1:3]
                out.write(f'Dialogue: {layer},{timestamp(start, True)},{timestamp(end, True)},Viz,,0,0,0,,'
                          + r'{\an7\pos(0,0)\bord0\shad0\p1\1c&H'+bgr+'&}'+drawing+'\n')

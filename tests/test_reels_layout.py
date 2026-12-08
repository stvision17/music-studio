"""Instagram 릴스 배치: 버튼·설명에 가려지는 자리를 비우고, 예전 영상의 지문은 그대로 둔다."""
import numpy as np
import pytest
from PIL import Image
from webstudio.lyric_layout import layout, lyric_preset, placement
from webstudio.video_profiles import VideoProfile, defaults, profile, provenance, canvas


def inside(box, safe):
    return box[0] >= safe[0] and box[1] >= safe[1] and box[2] <= safe[2] and box[3] <= safe[3]


def hits_zone(x0, y0, x1, y1, zones):
    return [z['label'] for z in zones if x0 < z['box'][2] and x1 > z['box'][0] and y0 < z['box'][3] and y1 > z['box'][1]]


def test_layout_variant_resolution_and_fallback():
    assert layout('9:16', 'reels') is not layout('9:16')
    assert layout('16:9', 'reels') is layout('16:9')          # 가로 화면에는 릴스 배치가 없다
    assert layout('9:16', 'default') is layout('9:16')
    # 기본 배치의 추천값은 예전과 똑같다(새 칸이 끼어들지 않는다)
    assert set(lyric_preset('9:16')) == set(lyric_preset('16:9'))
    assert 'visualizer_y' not in lyric_preset('9:16')
    assert placement('9:16')['visualizer_y'] == 92 and placement('9:16')['title_y'] == 8


def test_reels_static_boxes_stay_out_of_hidden_zones():
    spec = layout('9:16', 'reels')
    zones, safe = spec['zones'], spec['safe']
    cx, cy, bw, bh = spec['cover']
    cover = (100*(cx-bw/2), 100*(cy-bh/2), 100*(cx+bw/2), 100*(cy+bh/2))
    left, top, right, bottom = spec['captions']
    assert inside(cover, safe) and not hits_zone(*cover, zones)
    # 가사 영역은 넓게 열어 두고(보면서 옮길 수 있게), 자동 위치의 한 줄(±4%)만 가림 영역 밖에 둔다
    assert top <= spec['lyric_y']-4 and spec['lyric_y']+4 <= bottom
    line = (left, spec['lyric_y']-4, right, spec['lyric_y']+4)
    assert inside(line, safe) and not hits_zone(*line, zones)
    # 제목(중심 16%)·부제목(20%)은 큰 글자(화면 짧은 변의 6%=세로 3.4%)여도 위 메뉴 밖
    for y in (spec['title_y'], spec['subtitle_y']):
        assert y - 3.4/2 >= safe[1]
    # 제목·부제목·커버·가사가 서로 겹치지 않게 위에서 아래로
    assert spec['title_y'] < spec['subtitle_y'] < cover[1] and cover[3] < line[1]
    # 대칭 막대: 최대 높이(기본 4% × 50%) 안에서 아래 설명과 오른쪽 버튼을 피한다
    half = spec['visualizer_width']/2
    reach = 4*spec['visualizer_height']/100
    bars = (50-half, spec['visualizer_y']-reach, 50+half, spec['visualizer_y']+reach)
    assert not hits_zone(*bars, zones) and bars[1] >= line[3]


def test_reels_profile_clamps_manual_lyric_position():
    track = {'name': 'x', 'video_profiles': {'lyric': {**defaults('lyric'), 'aspect': '9:16', 'lyric_layout': 'reels',
                                                      'lyric_auto_layout': False, 'lyric_y': 90}}}
    _, top, _, bottom = layout('9:16', 'reels')['captions']
    assert profile(track, 'lyric').lyric_y == bottom-3
    track['video_profiles']['lyric']['lyric_y'] = 15
    assert profile(track, 'lyric').lyric_y == top+3
    track['video_profiles']['lyric']['lyric_auto_layout'] = True
    assert profile(track, 'lyric').lyric_y == layout('9:16', 'reels')['lyric_y']


def test_default_variant_keeps_old_signature_and_reels_changes_it():
    base = {**defaults('lyric'), 'aspect': '9:16'}
    old = dict(base); old.pop('lyric_layout')
    track = {'name': 'x', 'master': 'm.wav', 'video_profiles': {'lyric': old}}
    sig_old = provenance(track, 'lyric')
    track['video_profiles']['lyric'] = {**base, 'lyric_layout': 'default'}
    assert provenance(track, 'lyric') == sig_old                # 기본값이면 예전 영상이 ↻가 되지 않는다
    track['video_profiles']['lyric'] = {**base, 'lyric_layout': 'reels'}
    assert provenance(track, 'lyric') != sig_old


@pytest.mark.parametrize('lines', [1, 3])
def test_reels_render_pixels_stay_in_safe_area(tmp_path, lines):
    from webstudio.video_composition import compose_image, render_settings
    from studio.project import Cue
    from studio.video import subtitle_ass
    from studio import media
    Image.new('RGB', (200, 200), 'red').save(tmp_path/'cover.png')
    Image.new('RGB', (160, 90), 'black').save(tmp_path/'back.png')
    p = VideoProfile(**{**defaults('lyric'), 'aspect': '9:16', 'resolution': 'fhd', 'background': 'fixed',
                        'lyric_layout': 'reels', **placement('9:16', 'reels'), 'lines': lines,
                        'cover_ratio': '1:1', 'font_color': '#00FF00', 'outline': 0, 'shadow': 0,
                        'visualizer': 'none', 'title_show': False, 'lyric_highlight': False})
    width, height = canvas(p)
    item = {'cover': str(tmp_path/'cover.png'), 'lyric_background': str(tmp_path/'back.png'), 'name': ''}
    compose_image(item, 'lyric', p, tmp_path/'background.jpg')
    config = render_settings(item, 'lyric', p.model_dump())
    cues = [Cue(0, 1, '창가 자리에 앉아 오래된 노래를 듣는 밤, 마음이 조용히 내려앉아요 아주 길게 이어지는 가사')]
    (tmp_path/'s.ass').write_text(subtitle_ass(cues, config, width, height), encoding='utf-8-sig')
    raw = media.ffmpeg(['-i', 'background.jpg', '-vf', 'ass=s.ass', '-frames:v', '1',
                        '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1'], cwd=tmp_path)
    px = np.frombuffer(raw, np.uint8).reshape(height, width, 3).astype(int)
    green = (px[:, :, 1] > 70) & (px[:, :, 1] > px[:, :, 0]*1.8) & (px[:, :, 1] > px[:, :, 2]*1.8)
    red = (px[:, :, 0] > 120) & (px[:, :, 0] > px[:, :, 1]*2)
    spec = layout('9:16', 'reels')
    for mask in (green, red):
        ys, xs = np.where(mask)
        assert len(xs) > 100
        box = (xs.min()/width*100, ys.min()/height*100, xs.max()/width*100, ys.max()/height*100)
        assert not hits_zone(*box, spec['zones']), box


def test_cover_position_override_keeps_old_signature_and_resets():
    base = {**defaults('lyric'), 'aspect': '9:16'}
    old = {k: v for k, v in base.items() if k not in ('cover_x', 'cover_y')}
    track = {'name': 'x', 'master': 'm.wav', 'video_profiles': {'lyric': old}}
    sig_old = provenance(track, 'lyric')
    track['video_profiles']['lyric'] = {**base, 'cover_x': None, 'cover_y': None}
    assert provenance(track, 'lyric') == sig_old            # 비워 두면 예전 영상 그대로 최신
    track['video_profiles']['lyric'] = {**base, 'cover_y': 45}
    assert provenance(track, 'lyric') != sig_old
    # 배치를 바꾸거나 추천값으로 되돌리면 직접 옮긴 커버 위치·크기도 배치 기본으로
    for values in (placement('9:16', 'reels'), placement('16:9'), lyric_preset('9:16', 'reels')):
        assert values['cover_x'] is None and values['cover_y'] is None and values['cover_scale'] == 100


def test_cover_position_override_moves_rendered_cover(tmp_path):
    from webstudio.video_composition import compose_image
    Image.new('RGB', (200, 200), 'red').save(tmp_path/'cover.png')
    Image.new('RGB', (160, 90), 'black').save(tmp_path/'back.png')
    item = {'cover': str(tmp_path/'cover.png'), 'lyric_background': str(tmp_path/'back.png'), 'name': ''}
    centers = []
    for y in (None, 60):
        p = VideoProfile(**{**defaults('lyric'), 'aspect': '9:16', 'resolution': 'hd', 'background': 'fixed',
                            'cover_ratio': '1:1', 'cover_x': 40 if y else None, 'cover_y': y})
        compose_image(item, 'lyric', p, tmp_path/'b.jpg')
        px = np.asarray(Image.open(tmp_path/'b.jpg')).astype(int)
        ys, xs = np.where((px[:, :, 0] > 150) & (px[:, :, 1] < 80))
        centers.append(((xs.min()+xs.max())/2/px.shape[1]*100, (ys.min()+ys.max())/2/px.shape[0]*100))
    cx, cy = layout('9:16')['cover'][:2]
    assert abs(centers[0][0]-cx*100) < 1 and abs(centers[0][1]-cy*100) < 1
    assert abs(centers[1][0]-40) < 1 and abs(centers[1][1]-60) < 1


def test_reels_preset_fits_large_real_sizes():
    # 실제 곡에서 쓰는 큰 글자(제목 8%, 가사 6%, 두 줄)로도 위 메뉴·오른쪽 버튼을 피하고 서로 겹치지 않는다
    spec = layout('9:16', 'reels'); zones = spec['zones']
    short = 720/1280                                   # 화면 짧은 변 % → 세로 %
    title = (20, spec['title_y']-8*short*.625, 80, spec['title_y']+8*short*.625)
    sub = (30, spec['subtitle_y']-2.96*short*.625, 70, spec['subtitle_y']+2.96*short*.625)
    cx, cy, bw, bh = spec['cover']
    cover = (100*(cx-bw/2), 100*(cy-bh/2), 100*(cx+bw/2), 100*(cy+bh/2))
    lyric = (20, spec['lyric_y']-2*6*short*.625, 80, spec['lyric_y']+2*6*short*.625)
    for box in (title, sub, cover, lyric):
        assert not hits_zone(*box, zones), box
    assert title[3] <= sub[1] and sub[3] <= cover[1] and cover[3] <= lyric[1]

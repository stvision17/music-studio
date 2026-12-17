from webstudio import store
from webstudio.video_profiles import profile, defaults, KINDS


def test_builtin_defaults_are_portrait_with_square_cover():
    for kind in KINDS:
        d = defaults(kind)
        assert d['aspect'] == ('16:9' if kind == 'lyric_wide' else '9:16') and d['cover_ratio'] == '1:1'


def test_empty_track_uses_instagram_slot(monkeypatch):
    slot = {**defaults('lyric'), 'font': '빗썸고딕', 'title_y': 23.0, 'lyric_highlight': True,
            'lyric_highlight_opacity': 40, 'lyric_layout': 'reels', 'layout_version': 2}
    monkeypatch.setattr(store, 'STATE', {'tracks': {}, 'jobs': {}, 'video_presets': {'instagram': {'lyric': slot}}})
    p = profile({}, 'lyric')
    assert p.font == '빗썸고딕' and p.title_y == 23.0 and p.lyric_layout == 'reels'
    assert p.lyric_highlight_opacity == 40
    own = profile({'video_profiles': {'lyric': {**defaults('lyric'), 'font': 'Arial', 'layout_version': 2}}}, 'lyric')
    assert own.font == 'Arial'                                   # 곡에 저장된 설정이 있으면 그대로
    monkeypatch.setattr(store, 'STATE', {'tracks': {}, 'jobs': {}})
    assert profile({}, 'i2mv').aspect == '9:16'                  # 칸이 비면 내장 기본값


def test_lyric_kinds_fix_aspect_and_fall_back_to_portrait(monkeypatch):
    """가로형·세로형·하이라이트: 비율은 칸이 정하고, 빈 칸은 같은 곡의 세로형에서 시작한다."""
    monkeypatch.setattr(store, 'STATE', {'tracks': {}, 'jobs': {}})
    tall = {**defaults('lyric'), 'font': 'Arial', 'title': '봄', 'subtitle': '부', 'lyric_layout': 'reels', 'layout_version': 2}
    track = {'video_profiles': {'lyric': tall}}
    short = profile(track, 'lyric_short')
    assert short.aspect == '9:16' and short.font == 'Arial' and short.lyric_layout == 'reels'
    assert short.clip_start == 0 and short.clip_duration == 30
    wide = profile(track, 'lyric_wide')
    assert wide.aspect == '16:9' and wide.title == '봄' and wide.subtitle == '부' and wide.font != 'Arial'
    assert wide.lyric_layout == 'default'                              # 릴스 배치는 세로 전용
    assert wide.visualizer_fill == 60                                  # 새 곡과 같은 막대 굵기
    yt = {**defaults('lyric_wide'), 'font': 'Georgia', 'layout_version': 2}
    monkeypatch.setattr(store, 'STATE', {'tracks': {}, 'jobs': {}, 'video_presets': {'youtube': {'lyric_wide': yt}}})
    assert profile(track, 'lyric_wide').font == 'Georgia'             # 가로형 기본은 YouTube 칸
    forced = profile({'video_profiles': {'lyric_wide': {**tall, 'aspect': '9:16'}}}, 'lyric_wide')
    assert forced.aspect == '16:9' and forced.lyric_layout == 'default'


def test_old_landscape_lyric_moves_to_wide_once(monkeypatch):
    """한 칸이던 시절의 가로 리릭은 서버를 켤 때 가로형 칸으로 옮긴다(영상·지문 포함)."""
    tracks = {'a': {'video_profiles': {'lyric': {'aspect': '16:9', 'font': 'Arial'}}, 'video_lyric': 'v.mp4',
                    'video_signature_lyric': 's'},
              'b': {'video_profiles': {'lyric': {'aspect': '9:16'}}, 'video_lyric': 'w.mp4'}}
    monkeypatch.setattr(store, 'STATE', {'tracks': tracks, 'jobs': {}})
    store.recover()
    store.recover()                                                    # 두 번 켜도 같다
    a, b = tracks['a'], tracks['b']
    assert a['video_profiles'] == {'lyric_wide': {'aspect': '16:9', 'font': 'Arial'}}
    assert a['video_lyric_wide'] == 'v.mp4' and a['video_signature_lyric_wide'] == 's' and 'video_lyric' not in a
    assert b['video_profiles'] == {'lyric': {'aspect': '9:16'}} and b['video_lyric'] == 'w.mp4'


def test_ai_fixed_background_follows_the_open_kind(monkeypatch):
    from webstudio.ai_design import aspect_of
    monkeypatch.setattr(store, 'STATE', {'tracks': {}, 'jobs': {}})
    assert aspect_of({}, 'lyric_background', 'lyric_wide') == '16:9'
    assert aspect_of({}, 'lyric_background', 'lyric') == aspect_of({}, 'lyric_background') == '9:16'
    assert aspect_of({}, 'album_cover', 'lyric_wide') == '1:1'


def test_plain_wide_video_centers_the_cover(tmp_path, monkeypatch):
    """일반형(가사 없음) 가로 화면: 가사 자리가 비지 않게 커버를 가운데 둔다."""
    from PIL import Image
    from webstudio.video_composition import compose_image
    monkeypatch.setattr(store, 'STATE', {'tracks': {}, 'jobs': {}})
    cover = tmp_path/'c.png'
    Image.new('RGB', (400, 400), (255, 0, 0)).save(cover)
    for captions, red_at_center in ((False, True), (True, False)):
        p = profile({'video_profiles': {'lyric_wide': {'captions': captions, 'resolution': 'hd', 'darkness': 0}}}, 'lyric_wide')
        out = tmp_path/f'{captions}.jpg'
        compose_image({'cover': str(cover), 'name': 'x'}, 'lyric_wide', p, out)
        r, g, b = Image.open(out).getpixel((640, 360))
        assert (r > 200 and g < 60) == red_at_center

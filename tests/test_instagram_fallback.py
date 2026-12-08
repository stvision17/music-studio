from webstudio import store
from webstudio.video_profiles import profile, defaults, KINDS


def test_builtin_defaults_are_portrait_with_square_cover():
    for kind in KINDS:
        d = defaults(kind)
        assert d['aspect'] == '9:16' and d['cover_ratio'] == '1:1'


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
    assert profile({}, 'shorts').aspect == '9:16'                # 칸이 비면 내장 기본값

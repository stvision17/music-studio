"""시각화 막대: 개수(8~64)와 굵기(한 칸 대비 %). 예전 설정·예전 영상은 그대로(48개 · 예전 굵기)."""
import numpy as np
import pytest

from studio.project import VideoSettings
from studio.visuals import spectrum_levels, visualizer_paths, BINS, band_edges
from webstudio.video_profiles import profile, provenance, VideoProfile
from webstudio.video_composition import render_settings


def audio(seconds=1.0):
    t = np.arange(int(48000*seconds))/48000
    wave = (np.sin(2*np.pi*80*t)+.5*np.sin(2*np.pi*1200*t)+.3*np.sin(2*np.pi*6000*t)).astype(np.float32)
    return np.vstack([wave, wave])


def widths(paths):
    return [max(p[0] for p in poly)-min(p[0] for p in poly) for poly in paths]


def test_bar_count_and_fill_ratio_follow_settings_at_any_resolution():
    a = audio()
    assert band_edges(24) is BINS and len(spectrum_levels(a, .5, 30)) == 48          # 기본은 예전과 같다
    for count in (10, 20, 64):
        assert len(spectrum_levels(a, .5, 30, count)) == count
    for size in ((1920, 1080), (3840, 2160), (1280, 720)):
        s = VideoSettings(visualizer='bars', visualizer_bars=10, visualizer_fill=50, visualizer_width=70, fps=30)
        paths = visualizer_paths(a, .5, s, *size)
        cell = size[0]*.7/10
        assert len(paths) == 10 and widths(paths)[0] == pytest.approx(cell*.5, rel=.02)   # 칸의 50%, 해상도와 무관한 비율
    s = VideoSettings(visualizer='columns', visualizer_bars=20, visualizer_fill=80, fps=30)
    assert len(visualizer_paths(a, .5, s, 1920, 1080)) == 20
    legacy = VideoSettings(visualizer='bars', fps=30)                                       # 예전 설정: 48개
    assert len(visualizer_paths(a, .5, legacy, 1920, 1080)) == 48


def test_old_profiles_keep_legacy_bars_and_signature():
    old = {'visualizer': 'bars', 'visualizer_thickness': 4.0}                                # 예전에 저장한 설정(굵기 키 없음)
    t = {'name': 'x', 'video_profiles': {'shorts': dict(old)}}
    p = profile(t, 'shorts')
    assert p.visualizer_bars == 48 and p.visualizer_fill is None
    s = render_settings({'name': 'x'}, 'shorts', p.model_dump())
    assert s.visualizer_bars == 48 and s.visualizer_fill is None
    legacy = {k: v for k, v in p.model_dump().items() if k not in ('visualizer_bars', 'visualizer_fill')}
    assert provenance(t, 'shorts') == provenance(t, 'shorts', legacy)                     # 예전 영상은 '다시 만들기'로 안 바뀜
    fresh = profile({'name': 'y', 'video_profiles': {}}, 'shorts')
    assert fresh.visualizer_bars == 48 and fresh.visualizer_fill == 60                     # 새 곡은 칸 대비 60%
    changed = {**p.model_dump(), 'visualizer_bars': 16, 'visualizer_fill': 50}
    assert provenance(t, 'shorts', changed) != provenance(t, 'shorts')
    with pytest.raises(Exception):
        VideoProfile(visualizer_bars=100)

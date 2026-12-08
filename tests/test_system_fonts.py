"""설치된 글꼴 자동 등록: 서버를 켤 때 설치 글꼴 이름을 목록에 더하고, 목록에 있는 이름만 파일을 내준다."""
import os
import pytest
from webstudio import system_fonts, video_profiles
from test_webstudio import client   # noqa: F401  (픽스처 재사용)


def test_installed_names_join_the_list(monkeypatch):
    assert set(video_profiles.FONT_NAMES) >= set(system_fonts.installed_families())
    assert system_fonts.NAME_OK.match('신야르체 B') and not system_fonts.NAME_OK.match('a"b')


@pytest.mark.skipif(os.name != 'nt', reason='Windows 글꼴')
def test_font_file_route_serves_only_listed_fonts(client):
    r = client.get('/api/video-fonts/file', params={'name': '맑은 고딕'})
    assert r.status_code == 200 and r.headers['content-type'].startswith('font/') and len(r.content) > 1000
    assert 'max-age' in r.headers['cache-control']
    assert client.get('/api/video-fonts/file', params={'name': '없는 글꼴 이름'}).status_code == 404
    assert client.get('/api/video-fonts/file', params={'name': r'..\..\Windows\win.ini'}).status_code == 404


def test_used_fonts_counts_profiles_defaults_and_presets():
    from webstudio.routes import used_fonts
    state = {
        'tracks': {'a': {'video_profiles': {'lyric': {'font': '빗썸고딕', 'title_font': 'hoonsGotic SemiBold'},
                                            'shorts': {'font': '빗썸고딕', 'subtitle_font': None}}},
                   'b': {}},
        'video_defaults': {'lyric': {'font': '맑은 고딕'}},
        'video_presets': {'instagram': {'shorts': {'font': '빗썸고딕', 'title_font': '맑은 고딕'}}},
    }
    assert used_fonts(state) == ['빗썸고딕', '맑은 고딕', 'hoonsGotic SemiBold']
    assert used_fonts({}) == []

"""테스트 공통: 이 PC에서 실제 ComfyUI가 켜져 있어도 결과가 흔들리지 않도록 기본은 '꺼짐'으로 둔다.
ComfyUI 엔진을 시험하는 테스트는 comfy.running을 True로 바꿔 쓴다."""
import pytest

from webstudio import comfy, streams


@pytest.fixture(autouse=True)
def comfy_stopped(monkeypatch):
    monkeypatch.setattr(comfy, 'running', lambda: False)
    monkeypatch.setitem(comfy._cache, 'at', 0.0)
    monkeypatch.setitem(comfy._phase, 'name', None)
    monkeypatch.setitem(comfy._phase, 'error', '')


@pytest.fixture(autouse=True)
def no_background_streams(monkeypatch):
    """홈페이지용 사본은 뒤에서 만들어져 시험이 끝난 뒤 다른 폴더를 건드릴 수 있다. 시험에서는 _fill()을 직접 부른다."""
    monkeypatch.setattr(streams, 'refresh', lambda: None)

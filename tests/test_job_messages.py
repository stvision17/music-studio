"""작업 오류 문구는 원인 한 줄만, 끝난 작업 기록은 지울 수 있다 (격리된 데이터)."""
import pytest
from fastapi.testclient import TestClient

from webstudio import jobs, store
from webstudio.server import app

TRACE = '''Traceback (most recent call last):
  File "<frozen runpy>", line 198, in _run_module_as_main
  File "E:\\webServer\\SunoStudio\\webstudio\\render_worker.py", line 33, in prepare
    image = compose_image(item, kind, p, folder/'background.jpg')
  File "E:\\webServer\\SunoStudio\\webstudio\\video_composition.py", line 28, in compose_image
    raise ValueError('쇼츠 배경 이미지를 먼저 등록해 주세요.')
ValueError: 쇼츠 배경 이미지를 먼저 등록해 주세요.
'''


def test_concise_error_keeps_only_the_cause():
    assert jobs.concise_error(TRACE) == '쇼츠 배경 이미지를 먼저 등록해 주세요.'
    assert jobs.concise_error('Traceback (most recent call last):\n  x\nKeyError: \'cover\'') == \
        "처리 중 오류가 발생했습니다 (KeyError: 'cover')"
    assert jobs.concise_error('간단한 오류') == '간단한 오류'
    assert jobs.concise_error('') == '알 수 없는 오류가 발생했습니다.'


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    monkeypatch.setattr(store, 'DB', tmp_path/'workspace.json')
    monkeypatch.setattr(store, 'STATE', {'tracks': {}, 'jobs': {
        'f': {'id': 'f', 'track_id': 't', 'kind': 'video_preview', 'status': 'failed', 'message': TRACE},
        'r': {'id': 'r', 'track_id': 't', 'kind': 'master', 'status': 'running', 'message': ''}}})
    with TestClient(app, headers={'X-Studio-Request': '1'}) as c:
        yield c


def test_finished_job_records_can_be_deleted(client):
    assert client.delete('/api/jobs/f').status_code == 200 and 'f' not in store.STATE['jobs']
    running = client.delete('/api/jobs/r')
    assert running.status_code == 400 and 'r' in store.STATE['jobs']
    assert client.delete('/api/jobs/nope').status_code == 404

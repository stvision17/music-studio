"""진행률은 메모리에 즉시 반영하되 workspace.json 저장은 일정 간격으로만 한다."""
from webstudio import jobs, store


def test_progress_updates_memory_but_throttles_disk(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    monkeypatch.setattr(store, 'DB', tmp_path/'workspace.json')
    monkeypatch.setattr(store, 'STATE', {'tracks': {}, 'jobs': {'j': {'id': 'j', 'progress': 0, 'message': ''}}})
    saves = []
    monkeypatch.setattr(store, 'save', lambda: saves.append(1))
    clock = [1000.0]
    monkeypatch.setattr(jobs.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(jobs, '_last_progress_save', 0.0)

    for step in range(100):            # 0.3초 간격 진행률 100번 = 30초
        jobs.progress('j', step/100, '렌더링 중')
        clock[0] += .3
    assert store.STATE['jobs']['j']['progress'] == .99
    assert store.STATE['jobs']['j']['message'] == '렌더링 중'
    assert 5 <= len(saves) <= 7        # 30초 / 5초 간격 (이전에는 100번)

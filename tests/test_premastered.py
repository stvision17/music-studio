"""오토튠·마스터링을 끝낸 음원 업로드: 분석이 끝나면 올린 파일을 그대로 완성본으로 쓰고 가사·자막 단계를 연다."""
from webstudio import store
from test_webstudio import client, audio_bytes, wait


def post(c, mastered):
    data = {'mastered': '1'} if mastered else {}
    r = c.post('/api/tracks', files={'file': ('완성본.wav', audio_bytes(), 'audio/wav')}, data=data)
    assert r.status_code == 200, r.text
    t = r.json()
    job = next(j for j in c.get('/api/workspace').json()['jobs'].values() if j['track_id'] == t['id'])
    assert wait(c, job['id'])['status'] == 'done'
    return c.get('/api/workspace').json()['tracks'][t['id']]


def test_mastered_upload_becomes_master_and_opens_lyrics(client):
    t = post(client, True)
    assert t['master'] == t['source'] and t['master_engine'] == 'external'
    assert t['stage'] == 2
    assert t['master_report']['imported'] and t['master_report']['after']['lufs'] == t['analysis']['lufs']
    assert t['master_report']['target_lufs'] == t['analysis']['lufs']
    assert t['settings_signature'] == t['master_signature']      # 튜닝 설정 바뀜 표시가 뜨지 않는다
    # 튜닝 값을 바꿔도 외부 완성본은 최신으로 본다
    settings = {**t['settings'], 'bass': 3}
    assert client.patch(f"/api/tracks/{t['id']}", json={'settings': settings}).status_code == 200
    again = client.get('/api/workspace').json()['tracks'][t['id']]
    assert again['settings_signature'] == again['master_signature']


def test_normal_upload_unchanged(client):
    t = post(client, False)
    assert not t.get('master') and t['stage'] == 0 and not t.get('master_engine')


def test_reanalyze_does_not_overwrite_later_master(client):
    t = post(client, True)
    with store.LOCK:
        store.update(t['id'], master='tracks/x/other.wav', master_engine=None)
    from webstudio import jobs
    job = jobs.submit(t['id'], 'analyze')
    assert wait(client, job['id'])['status'] == 'done'
    assert client.get('/api/workspace').json()['tracks'][t['id']]['master'] == 'tracks/x/other.wav'

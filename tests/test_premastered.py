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


def test_outside_master_can_be_given_to_a_song_without_one(client):
    t = post(client, False)
    url = f"/api/tracks/{t['id']}/master-file"
    assert client.get('/api/workspace').json()['capabilities']['external_master']
    done = client.post(url, files={'file': ('마스터.wav', audio_bytes(), 'audio/wav')}).json()
    assert done['master'] and done['master'] != done['source'] and done['master_engine'] == 'external'
    from webstudio import flow
    assert flow.stage_of(store.track(t['id'])) == flow.STEPS.index('lyrics')
    seen = client.get('/api/workspace').json()['tracks'][t['id']]
    assert seen['settings_signature'] == seen['master_signature']
    # 튜닝할 원본이 따로 있는 곡은 길이가 다른 파일로 원본을 덮지 않는다
    assert client.post(url, files={'file': ('짧은.wav', audio_bytes(length=2), 'audio/wav')}).status_code == 400
    assert store.track(t['id'])['source'] == t['source']


def test_outside_master_waits_for_analysis(client):
    t = post(client, False)
    store.update(t['id'], analysis=None)
    r = client.post(f"/api/tracks/{t['id']}/master-file", files={'file': ('마스터.wav', audio_bytes(), 'audio/wav')})
    assert r.status_code == 400 and '분석' in r.json()['detail']


def test_outside_master_of_another_length_replaces_the_source_and_keeps_lyrics(client):
    t = post(client, False)
    store.update(t['id'], lyrics='첫 줄', srt='1\n00:00:00,000 --> 00:00:01,000\n첫 줄\n', cleaned='tracks/x.wav')
    url = f"/api/tracks/{t['id']}/master-file"
    assert client.post(url, files={'file': ('다른길이.wav', audio_bytes(length=2), 'audio/wav')}).status_code == 200
    job = next(j for j in store.STATE['jobs'].values() if j['track_id'] == t['id'] and j['status'] != 'done')
    wait(client, job['id'])
    now = store.track(t['id'])
    assert now['premastered'] and now['master'] == now['source'] != t['source'] and now['cleaned'] is None
    assert abs(now['analysis']['duration'] - 2) < .05 and now['lyrics'] == '첫 줄' and now['srt']
    assert now['original_source'] == t['source'] and store.path(t['source']).is_file()
    # 파일을 잘못 골랐으면 완료하기 전까지 다시 바꿀 수 있고, 새 길이를 넘는 자막은 다듬되 이전 것을 남긴다
    long = '1\n00:00:00,000 --> 00:00:01,900\n첫 줄\n'
    store.update(t['id'], srt=long, mp3='tracks/x.mp3')
    assert client.post(url, files={'file': ('또.wav', audio_bytes(length=1), 'audio/wav')}).status_code == 200
    job = next(j for j in store.STATE['jobs'].values() if j['track_id'] == t['id'] and j['status'] not in ('done', 'error'))
    assert wait(client, job['id'])['status'] == 'done'
    again = store.track(t['id'])
    assert again['master'] == again['source'] != now['source'] and again['mp3'] is None
    assert abs(again['analysis']['duration'] - 1) < .05 and again['original_source'] == t['source']
    from studio.subtitles import parse, validate
    assert again['audition_source'] != now['audition_source'] and store.path(again['audition_source']).is_file()   # 앞 소리가 남지 않는다
    assert client.get(f"/api/tracks/{t['id']}/media/source").status_code == 200
    assert again['srt_previous'] == long and not validate(parse(again['srt']), again['analysis']['duration'])
    # 완료한 곡과 씬 구성을 만든 곡은 길이가 다르면 막는다
    for guard in ({'stage': 4}, {'stage': 3, 'i2mv_plan': {'x': 1}}):
        store.update(t['id'], **guard)
        assert client.post(url, files={'file': ('또.wav', audio_bytes(length=2), 'audio/wav')}).status_code == 400
        assert store.track(t['id'])['source'] == again['source']


def test_premastered_song_never_shows_as_analyzed_without_a_master(client, monkeypatch):
    seen = []
    keep = store.update
    def watch(track_id, **values):
        keep(track_id, **values)
        x = store.track(track_id)
        seen.append(bool(x.get('analysis')) and not x.get('master'))
    monkeypatch.setattr(store, 'update', watch)
    post(client, True)
    assert seen and not any(seen)

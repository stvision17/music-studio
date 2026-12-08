"""Suno 링크 등록: Claude CLI(Suno MCP) 응답을 흉내 내서 서버 흐름만 확인한다(실제 Suno 호출 없음)."""
import json
import time

import pytest

from webstudio import suno_link, store
from test_webstudio import client, audio_bytes, wait

CLIP = '79047806-fdd2-4e39-801d-9b02a039701c'
INFO = {'id': CLIP, 'title': 'Upload 중 (Ballad)', 'status': 'complete', 'visibility': 'private',
        'song_url': f'https://suno.com/song/{CLIP}', 'cover_image_large_url': 'https://cdn1.suno.ai/c.jpeg',
        'created_at': '2026-11-25T15:22:59Z',
        'metadata': {'lyrics': '[Verse]\n업로드 중\n(whisper) 잠깐만', 'style': 'Korean ballad, piano',
                     'negative_style': 'trot', 'model': 'v6', 'controls': {'variety': 1}, 'duration': 3, 'type': 'generate'}}
WORDS = [{'word': '업로드', 'start_s': .2, 'end_s': .6}, {'word': ' 중', 'start_s': .6, 'end_s': 1.0},
         {'word': '\n잠깐', 'start_s': 1.5, 'end_s': 1.9}, {'word': '만!\nUpload!\n\n', 'start_s': 2.0, 'end_s': 2.6}]
ALIGN = {'audio_id': CLIP, 'status': 'complete', 'words': WORDS}
USAGE = {'suno_account': {'download_credits_remaining': 14, 'credits_remaining': 1610, 'plan': {'name': 'Pro Plan'}}}


def stream(*calls):
    """(도구 이름, 입력, 결과) → stream-json 줄"""
    lines = []
    for i, (name, args, value) in enumerate(calls):
        lines.append(json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'id': f't{i}', 'name': name, 'input': args}]}}))
        lines.append(json.dumps({'type': 'user', 'message': {'content': [{'type': 'tool_result', 'tool_use_id': f't{i}',
                                 'content': [{'type': 'text', 'text': json.dumps(value, ensure_ascii=False)}]}]}}))
    lines.append(json.dumps({'type': 'result', 'is_error': False, 'result': 'done'}))
    return '\n'.join(lines)


@pytest.fixture
def fake(monkeypatch):
    seen = {'requests': [], 'download': {'status': 'ok', 'format': 'wav', 'url': 'https://cdn1.suno.ai/x.wav'}}
    monkeypatch.setattr(suno_link, 'CLIPS', {})
    monkeypatch.setattr(suno_link, 'NEEDS_CREDIT', set())

    def run(command, request, folder, timeout=0, name='', env=None):
        seen['requests'].append(request)
        confirm = 'confirm set to true' in request
        if suno_link.TOOLS['retrieve'] in request:
            return stream((suno_link.TOOLS['retrieve'], {'id': CLIP}, INFO), (suno_link.TOOLS['align'], {'id': CLIP}, ALIGN),
                          (suno_link.TOOLS['usage'], {}, USAGE))
        answer = seen['download'] if not confirm else {'status': 'ok', 'format': 'wav', 'url': 'https://cdn1.suno.ai/x.wav'}
        return stream((suno_link.TOOLS['download'], {'id': CLIP, 'format': 'wav', **({'confirm': True} if confirm else {})}, answer),
                      (suno_link.TOOLS['usage'], {}, USAGE))
    import webstudio.ai_image as ai_image
    monkeypatch.setattr(ai_image, 'run_cli', run)
    monkeypatch.setattr(ai_image, 'claude_bin', lambda: 'claude')

    def fetch(url, dest):
        seen['fetched'] = url
        dest.write_bytes(audio_bytes())
    monkeypatch.setattr(suno_link, 'download', fetch)
    return seen


def finish(c, response):
    assert response.status_code == 200, response.text
    task = response.json()['task']
    for _ in range(200):
        t = c.get(f'/api/suno/tasks/{task}').json()
        if t['status'] != 'running':
            return t
        time.sleep(.05)
    pytest.fail('timeout')


def test_clip_id_accepts_song_links_and_rejects_other_sites():
    assert suno_link.clip_id(f'https://suno.com/song/{CLIP.upper()}?sh=abc') == CLIP
    assert suno_link.clip_id(f'suno.com/song/{CLIP}') == CLIP
    assert suno_link.clip_id(CLIP) == CLIP
    with pytest.raises(ValueError):
        suno_link.clip_id(f'https://example.com/song/{CLIP}')


def test_download_refuses_non_suno_hosts(tmp_path):
    with pytest.raises(ValueError):
        suno_link.download('https://example.com/x.wav', tmp_path/'x.wav')
    with pytest.raises(ValueError):
        suno_link.download('http://cdn1.suno.ai/x.wav', tmp_path/'x.wav')


def test_lookup_then_import_registers_track_with_lyrics_and_style(client, fake):
    t = finish(client, client.post('/api/suno/lookup', json={'link': f'https://suno.com/song/{CLIP}'}))
    assert t['status'] == 'done', t
    r = t['result']
    assert r['clip']['lyrics'].startswith('[Verse]') and r['clip']['style'] == 'Korean ballad, piano'
    assert r['credits'] == {'download': 14, 'credits': 1610, 'plan': 'Pro Plan', 'renews_on': None} and r['existing'] is None
    t = finish(client, client.post('/api/suno/import', json={'id': CLIP}))
    assert t['status'] == 'done', t
    track = t['result']['track']
    assert 'never send confirm' in fake['requests'][-1] and fake['fetched'].endswith('x.wav')
    saved = client.get('/api/workspace').json()['tracks'][track['id']]
    assert saved['name'] == 'Upload 중 (Ballad)' and saved['lyrics'] == INFO['metadata']['lyrics']
    assert saved['style_prompt'] == 'Korean ballad, piano'
    assert saved['suno']['id'] == CLIP and saved['suno']['negative_style'] == 'trot' and saved['suno']['model'] == 'v6'
    job = next(j for j in client.get('/api/workspace').json()['jobs'].values() if j['track_id'] == track['id'])
    assert wait(client, job['id'])['status'] == 'done'
    again = finish(client, client.post('/api/suno/lookup', json={'link': CLIP}))
    assert again['result']['existing']['id'] == track['id']


def test_credit_needed_asks_first_and_confirm_only_after(client, fake):
    fake['download'] = {'status': 'requires_credit', 'credits_remaining': 14}
    assert client.post('/api/suno/import', json={'id': CLIP, 'confirm': True}).status_code == 400   # 확인 전 승인 불가
    t = finish(client, client.post('/api/suno/import', json={'id': CLIP}))
    assert t['status'] == 'done' and t['result']['need_confirm'] and t['result']['credits']['download'] == 14
    assert not client.get('/api/workspace').json()['tracks']                                   # 아직 받지 않음
    t = finish(client, client.post('/api/suno/import', json={'id': CLIP, 'confirm': True}))
    assert t['status'] == 'done', t
    assert 'confirm set to true' in fake['requests'][-1] and t['result']['track']['suno']['id'] == CLIP


def test_refusal_reason_is_explained(client, fake):
    fake['download'] = {'error': 'quota', 'code': 'quota_exceeded', 'reason': 'daily_limit_exceeded'}
    t = finish(client, client.post('/api/suno/import', json={'id': CLIP}))
    assert t['status'] == 'failed' and '오늘' in t['error']
    assert not client.get('/api/workspace').json()['tracks']


def test_parse_stream_ignores_non_suno_tools():
    out = stream(('ToolSearch', {}, {'x': 1}), (suno_link.TOOLS['usage'], {}, USAGE))
    assert [r[0] for r in suno_link.parse_stream(out)] == [suno_link.TOOLS['usage']]


def test_download_accepts_suno_s3_bucket_only():
    assert suno_link._download_host('https://suno-data-uploads.s3.amazonaws.com/studio/uploads/x.wav')
    assert suno_link._download_host('https://suno-data-uploads.s3.us-west-2.amazonaws.com/x.wav')
    assert not suno_link._download_host('https://evil.s3.amazonaws.com/x.wav')
    assert not suno_link._download_host('https://suno-x.s3.amazonaws.com.evil.com/x.wav')


def test_attach_info_to_own_upload_without_download(client, fake):
    finish(client, client.post('/api/suno/lookup', json={'link': CLIP}))
    calls = len(fake['requests'])
    t = client.post('/api/tracks', files={'file': ('mine.wav', audio_bytes(), 'audio/wav')}).json()
    r = client.post('/api/suno/attach', json={'id': CLIP, 'track': t['id']})
    assert r.status_code == 200, r.text
    saved = client.get('/api/workspace').json()['tracks'][t['id']]
    assert saved['suno']['id'] == CLIP and saved['suno']['audio'] == 'upload'
    assert saved['lyrics'] == INFO['metadata']['lyrics'] and saved['style_prompt'] == 'Korean ballad, piano'
    assert len(fake['requests']) == calls and 'fetched' not in fake            # 다운로드를 부르지 않는다
    assert client.post('/api/suno/attach', json={'id': '0'*36, 'track': t['id']}).status_code == 400


def test_link_existing_track_keeps_lyrics_unless_overwrite(client, fake):
    finish(client, client.post('/api/suno/lookup', json={'link': CLIP}))
    t = client.post('/api/tracks', files={'file': ('old.wav', audio_bytes(), 'audio/wav')}).json()
    client.patch(f"/api/tracks/{t['id']}", json={'lyrics': '내가 쓴 가사'})
    r = client.post('/api/suno/attach', json={'id': CLIP, 'track': t['id'], 'source': 'linked'}).json()['track']
    assert r['lyrics'] == '내가 쓴 가사' and r['suno']['audio'] == 'linked' and r['style_prompt'] == 'Korean ballad, piano'
    r = client.post('/api/suno/attach', json={'id': CLIP, 'track': t['id'], 'source': 'linked', 'overwrite': True}).json()['track']
    assert r['lyrics'] == INFO['metadata']['lyrics']
    again = finish(client, client.post('/api/suno/lookup', json={'link': CLIP}))
    assert again['result']['existing']['id'] == t['id']


def test_words_to_lines_keeps_line_breaks_inside_words():
    cues = suno_link.words_to_cues(WORDS)
    assert [c.text for c in cues] == ['업로드 중', '잠깐만!', 'Upload!']
    assert (cues[0].start, cues[1].start, cues[2].start) == (.2, 1.5, 2.0)
    assert cues[0].end == 1.5                     # 1초 미만 빈틈은 앞 줄이 채운다


def test_suno_timing_used_as_is_when_length_matches(client, fake):
    finish(client, client.post('/api/suno/lookup', json={'link': CLIP}))
    assert suno_link.CLIPS[CLIP]['timing_lines'] == 3
    t = client.post('/api/tracks', files={'file': ('same.wav', audio_bytes(), 'audio/wav')}).json()   # 3초 = 원곡 길이
    r = client.post('/api/suno/attach', json={'id': CLIP, 'track': t['id']}).json()['track']
    assert r['suno']['timing'] == 'suno' and '00:00:01,500 --> ' in r['srt'] and 'Upload!' in r['srt']


def test_existing_timing_kept_without_overwrite(client, fake):
    finish(client, client.post('/api/suno/lookup', json={'link': CLIP}))
    t = client.post('/api/tracks', files={'file': ('mine.wav', audio_bytes(), 'audio/wav')}).json()
    mine = '1\n00:00:00,100 --> 00:00:02,000\n내 자막'
    with store.LOCK:
        store.STATE['tracks'][t['id']]['srt'] = mine
    r = client.post('/api/suno/attach', json={'id': CLIP, 'track': t['id'], 'source': 'linked'}).json()['track']
    assert r['srt'] == mine and r['suno']['timing'] == 'kept' and r['suno']['srt']


def test_long_tool_result_saved_to_file_is_read(tmp_path, monkeypatch):
    home = tmp_path/'home'
    saved = home/'.claude'/'projects'/'p'/'s'/'tool-results'/'x.txt'
    saved.parent.mkdir(parents=True)
    saved.write_text(json.dumps(ALIGN, ensure_ascii=False), encoding='utf-8')
    monkeypatch.setattr(suno_link.Path, 'home', classmethod(lambda cls: home))
    note = f'<persisted-output>\nOutput too large (60.1KB). Full output saved to: {saved}\n\nPreview (first 2KB):\n{{"audio_id'
    assert suno_link._json(suno_link._persisted(note)) == ALIGN
    outside = tmp_path/'other'/'tool-results'/'y.txt'
    outside.parent.mkdir(parents=True)
    outside.write_text('{}', encoding='utf-8')
    note = f'<persisted-output>\nFull output saved to: {outside}\n'
    assert suno_link._persisted(note) == note                      # Claude 폴더 밖 파일은 읽지 않는다


def test_timing_kept_when_scenes_exist_even_with_overwrite(client, fake):
    finish(client, client.post('/api/suno/lookup', json={'link': CLIP}))
    t = client.post('/api/tracks', files={'file': ('scene.wav', audio_bytes(), 'audio/wav')}).json()
    mine = '1\n00:00:00,100 --> 00:00:02,000\n내 자막'
    with store.LOCK:
        store.STATE['tracks'][t['id']].update(srt=mine, i2mv={'cuts': []})
    r = client.post('/api/suno/attach', json={'id': CLIP, 'track': t['id'], 'source': 'linked', 'overwrite': True}).json()['track']
    assert r['srt'] == mine and r['suno']['timing'] == 'kept_scenes'


def test_different_length_upload_gets_suno_timing_without_speech_recognition(client, fake, monkeypatch):
    import studio.subtitles as subtitles
    monkeypatch.setattr(subtitles, 'align_lyrics', lambda *a, **k: pytest.fail('음성인식을 쓰면 안 된다'))
    finish(client, client.post('/api/suno/lookup', json={'link': CLIP}))
    t = client.post('/api/tracks', files={'file': ('long.wav', audio_bytes(length=4), 'audio/wav')}).json()
    r = client.post('/api/suno/attach', json={'id': CLIP, 'track': t['id']}).json()['track']
    assert r['suno']['timing'] == 'suno_diff' and r['srt'].startswith('1\n00:00:00,200 --> ')
    assert not [j for j in client.get('/api/workspace').json()['jobs'].values() if j['track_id'] == t['id'] and j['kind'] != 'analyze']

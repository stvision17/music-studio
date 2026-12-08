"""i2MV AI 컷 계획: Claude 계획 → Codex 컷 생성 → 승인·재생성·되돌리기 · 자동 생성 (Claude·Codex는 가짜, 격리된 데이터)."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from webstudio import ai_image, comfy, i2mv_plan, store
from webstudio.i2mv import cue_slots
from webstudio.server import app
from test_webstudio import wait


def style_has(text, word):
    """규칙 명세의 화풍 블록(Style 줄)에 word가 있는지."""
    return any(line.startswith('Style:') and word in line for line in text.splitlines())


SRT = '\n\n'.join(f'{i+1}\n00:00:{i*4:02d},000 --> 00:00:{i*4+3:02d},000\n{text}' for i, text in enumerate(
    ['바다 마을에 아침이 와', '너의 뒷모습을 따라', '파도가 이름을 지워', '그래도 나는 기억해']))


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    monkeypatch.setattr(store, 'DB', tmp_path/'workspace.json')
    monkeypatch.setattr(store, 'STATE', {'tracks': {}, 'jobs': {}})
    store.STATE['tracks']['t'] = dict(id='t', name='바다 마을', created=store.now(), updated=store.now(), stage=3,
                                      analysis={'duration': 20}, master='tracks/t/m.wav', settings={}, outputs=[],
                                      srt=SRT, lyrics='')
    (tmp_path/'tracks/t').mkdir(parents=True)
    with TestClient(app, headers={'X-Studio-Request': '1'}) as c:
        yield c


PLAN = {'flow_ko': '아침 바다에서 시작해 기억으로 끝납니다.', 'tone_ko': '푸른 새벽빛', 'tone_en': 'cool teal dawn light with peach highlights',
        'cuts': [{'start': 0, 'role_ko': '도입', 'scene_ko': '아침 바다 마을', 'camera': 'zoom', 'transition_ko': '새벽빛으로 영상을 연다',
                  'en': {'primary': 'a seaside village at dawn', 'scene': 'harbor', 'subject': 'white houses', 'composition': 'wide',
                         'lighting': 'soft dawn', 'palette': 'teal and peach', 'details': 'wet cobblestones and moored boats',
                         'camera': '35mm eye-level, deep focus', 'mood': 'quiet hope'}},
                 {'start': 2, 'role_ko': '전개', 'scene_ko': '파도', 'camera': 'none', 'transition_ko': '마을에서 바다로, 푸른색으로 잇는다',
                  'en': {'primary': 'waves'}},
                 {'start': 2, 'role_ko': '중복', 'scene_ko': 'x'}, {'start': 99, 'scene_ko': '범위 밖'}]}


STORY = {'logline_ko': '바다마을에서 기억을 되찾는 이야기', 'story_ko': '나는 바다 마을에 도착해 사라진 이름을 찾는다.',
         'setting_ko': '새벽 바다 마을', 'characters': [{'name': '나', 'role_ko': '화자', 'look_ko': '노란 비옷',
                                                  'look_en': 'a young woman in a yellow raincoat', 'shown_ko': '늘 뒷모습'}],
         'acts': [{'from': 0, 'to': 1, 'title_ko': '1막 · 도착', 'beat_ko': '마을에 도착한다', 'emotion_ko': '설렘'},
                  {'from': 2, 'to': 3, 'title_ko': '2막 · 기억', 'beat_ko': '파도 앞에서 기억한다', 'emotion_ko': '그리움'}],
         'motifs_ko': '파도', 'tone_ko': '푸른 새벽', 'tone_en': 'cool dawn'}
STORY_MARK = '이 단계에서는 그림이나 프롬프트가 아니라'


@pytest.fixture
def ai(monkeypatch):
    calls = {'plan': [], 'codex': [], 'story': []}
    monkeypatch.setattr(ai_image, 'claude_bin', lambda: 'claude')
    monkeypatch.setattr(ai_image, 'codex_bin', lambda: 'codex.cmd')
    def ask_claude(request, folder, cancel=None, timeout=240):
        if STORY_MARK in request:   # 1단계: 스토리
            calls['story'].append(request)
            return json.dumps(STORY, ensure_ascii=False)
        calls['plan'].append(request)
        return '계획입니다\n' + json.dumps(PLAN, ensure_ascii=False)
    def run_cli(command, request, folder, cancel=None, timeout=420, name='CLI'):
        calls['codex'].append((command, request))
        filename = next(line.split(' 이름으로')[0].split('폴더에 ')[-1] for line in request.splitlines() if '이름으로 복사' in line)
        Image.new('RGB', (1600, 900), (40, 120, 200)).save(folder/filename)
        spec_file = ai_image.prompt_spec_file(filename)
        if spec_file in request:
            (folder/spec_file).write_text('Use case: illustration-story\nSubject: revised', encoding='utf-8-sig')
        return filename
    monkeypatch.setattr(ai_image, 'ask_claude', ask_claude)
    monkeypatch.setattr(ai_image, 'run_cli', run_cli)
    return calls


def track(c):
    return c.get('/api/workspace').json()['tracks']['t']


def make_plan(c):
    r = c.post('/api/tracks/t/i2mv/plan', json={'concept': '첫사랑의 바다', 'style': 'watercolor', 'use_reference': True})
    assert r.status_code == 200, r.text
    assert wait(c, r.json()['id'])['status'] == 'done'
    return track(c)['i2mv_plan']


def test_plan_places_cuts_on_lyrics_and_writes_specs(client, ai):
    plan = make_plan(client)
    _, slots = cue_slots(store.STATE['tracks']['t'])
    assert [c['start'] for c in plan['cuts']] == [slots[0]['key'], slots[2]['key']]   # 중복·범위 밖 컷은 버림
    assert plan['flow_ko'].startswith('아침 바다') and plan['concept'] == '첫사랑의 바다'
    first = plan['cuts'][0]
    assert first['status'] == 'planned' and first['camera'] == 'zoom'
    for line in ('a seaside village at dawn', 'shared color grade across the video: cool teal',
                 'Style: 2D illustration, hand-made artwork.', 'Frame: Vertical 9:16 frame', '\nNegative: text',
                 'wet cobblestones and moored boats', 'soft dawn; quiet hope'):
        assert line in first['spec'], line
    assert 'Recurring look' not in first['spec']                                        # 인물·소품을 이어 그리지 않는다
    assert [c['transition_ko'] for c in plan['cuts']] == ['새벽빛으로 영상을 연다', '마을에서 바다로, 푸른색으로 잇는다']
    request = ai['plan'][0]
    assert '첫사랑의 바다' in request and '2 · 0:08 · 파도가 이름을 지워' in request
    # 1단계 스토리: 가사와 컨셉을 읽고 이야기·인물·막을 짠다
    story_request = ai['story'][0]
    assert '첫사랑의 바다' in story_request and '파도가 이름을 지워' in story_request and '결말' in story_request
    assert '세로 9:16 화면' in story_request and '세로 9:16 화면' in request          # 비율에 맞는 구도를 스토리 단계부터
    # 2단계 콘티: 확정된 스토리를 기준으로 씬을 배분하고, 컷마다 이야기·가사·장면을 쓴다
    for rule in ('가장 중요한 원칙 — 이야기', '확정된 스토리', '바다마을에서 기억을 되찾는 이야기', 'a young woman in a yellow raincoat',
                 '"story_ko"', '"lyric_ko"', '"act"', 'transition_ko', 'tone_en', '"details"', '20-40 words', '추상어 대신'):
        assert rule in request, rule
    assert '두 컷 이상에 이어서 등장시키지 않습니다' not in request              # 이야기를 막던 예전 원칙은 없앰
    assert plan['story']['characters'][0]['name'] == '나' and len(plan['story']['acts']) == 2
    assert 'look_en' in request   # 반복 인물의 생김새(look_en)를 컷마다 같은 말로 쓰게 한다


def test_old_plan_with_recurring_look_still_reads():
    from webstudio.i2mv_plan import cut_spec
    old = {'style': 'watercolor', 'look_en': 'a girl in a yellow raincoat'}
    assert 'recurring look kept identical across the video: a girl' in cut_spec(old, {'en': {'primary': 'x'}}, '16:9')


def test_manual_cut_review_approve_regenerate_and_revert(client, ai):
    plan = make_plan(client)
    cut = plan['cuts'][0]['id']
    r = client.post(f'/api/tracks/t/i2mv/plan/cuts/{cut}/generate', json={})
    assert wait(client, r.json()['id'])['status'] == 'done'
    t = track(client)
    first = t['i2mv_plan']['cuts'][0]
    assert first['status'] == 'review' and len(first['takes']) == 1
    scene = t['i2mv']['scenes'][first['start']]
    assert scene['asset'] == first['current'] and scene['effect'] == 'zoom'      # 검토 대기로 그 구간에 바로 배치
    command, request = ai['codex'][0]
    assert '-i' not in command                                                     # 참고 이미지·기준 컷 없음
    assert 'a seaside village at dawn' in request and '35mm' not in request   # 일러스트: 렌즈 표현 없음
    assert t['i2mv_plan']['anchor'] is None                                          # 수동 모드: 승인 전에는 기준 없음
    t = client.post(f'/api/tracks/t/i2mv/plan/cuts/{cut}/approve', json={'approved': True}).json()
    assert t['i2mv_plan']['cuts'][0]['status'] == 'approved' and t['i2mv_plan']['anchor'] == first['current']
    # 수정 요청을 붙여 다시 그리면 승인 컷이 기준 이미지로 첨부되고 고친 명세가 남는다
    r = client.post(f'/api/tracks/t/i2mv/plan/cuts/{cut}/generate', json={'feedback': '노을빛으로 바꿔 줘'})
    assert wait(client, r.json()['id'])['status'] == 'done'
    command, request = ai['codex'][1]
    assert '-i' not in command and '노을빛으로 바꿔 줘' in request and '--- 현재 명세 ---' in request
    assert style_has(request, '계획입니다')   # 기준 컷의 화풍은 글로 화풍 블록에
    again = track(client)['i2mv_plan']['cuts'][0]
    assert len(again['takes']) == 2 and again['status'] == 'review' and again['spec'].endswith('Subject: revised')
    # 첫 그림으로 되돌리기
    t = client.post(f'/api/tracks/t/i2mv/plan/cuts/{cut}/take', json={'asset': first['current']}).json()
    assert t['i2mv_plan']['cuts'][0]['current'] == first['current']
    assert t['i2mv']['scenes'][first['start']]['asset'] == first['current']


def test_uploaded_reference_wins_over_anchor(client, ai):
    Image.new('RGB', (40, 40), 'red').save(store.DATA/'tracks/t/ref.jpg')
    store.STATE['tracks']['t']['ai_reference'] = 'tracks/t/ref.jpg'
    plan = make_plan(client)
    r = client.post(f"/api/tracks/t/i2mv/plan/cuts/{plan['cuts'][1]['id']}/generate", json={})
    assert wait(client, r.json()['id'])['status'] == 'done'
    command, request = ai['codex'][0]
    assert '-i' not in command and style_has(request, '계획입니다')   # 그림은 넘기지 않고 화풍만 글로(화풍 블록)
    assert any('style-reference.jpg' in r and '적지 말 것' in r for r in ai['plan'])   # Claude가 참고 이미지의 화풍만 읽음


def test_auto_generates_in_order_and_first_cut_becomes_anchor(client, ai):
    plan = make_plan(client)
    r = client.post('/api/tracks/t/i2mv/plan/auto')
    assert wait(client, r.json()['id'])['status'] == 'done'
    t = track(client)
    cuts = t['i2mv_plan']['cuts']
    assert all(c['status'] == 'review' and c['current'] for c in cuts)
    assert t['i2mv_plan']['anchor'] == cuts[0]['current']                     # 자동 모드: 처음 그린 컷이 기준
    assert all('-i' not in c[0] for c in ai['codex'])                          # 기준 컷도 그림으로 넘기지 않음
    assert not style_has(ai['codex'][0][1], '계획입니다') and style_has(ai['codex'][1][1], '계획입니다')   # 두 번째 컷부터 기준 컷의 화풍(글)
    assert t['i2mv']['scenes'][cuts[1]['start']]['effect'] == 'none'
    again = client.post('/api/tracks/t/i2mv/plan/auto')
    assert again.status_code == 400                                          # 모두 그렸으면 더 그리지 않음


def test_add_edit_delete_cut_and_requires_video_step(client, ai):
    plan = make_plan(client)
    _, slots = cue_slots(store.STATE['tracks']['t'])
    t = client.post('/api/tracks/t/i2mv/plan/cuts', json={'start': slots[3]['key'], 'scene_ko': '혼자 남은 부두'}).json()
    added = t['i2mv_plan']['cuts'][-1]
    assert added['spec'] == '' and added['scene_ko'] == '혼자 남은 부두'
    assert client.post('/api/tracks/t/i2mv/plan/cuts', json={'start': slots[3]['key']}).status_code == 400
    r = client.post(f"/api/tracks/t/i2mv/plan/cuts/{added['id']}/generate", json={})
    assert wait(client, r.json()['id'])['status'] == 'done'
    assert '혼자 남은 부두' in ai['codex'][0][1]                               # 명세가 없으면 한글 설명으로 Codex가 명세 작성
    t = client.patch(f"/api/tracks/t/i2mv/plan/cuts/{added['id']}", json={'camera': 'none'}).json()
    assert t['i2mv']['scenes'][added['start']]['effect'] == 'none'
    t = client.delete(f"/api/tracks/t/i2mv/plan/cuts/{added['id']}").json()
    assert len(t['i2mv_plan']['cuts']) == 2 and added['start'] not in t['i2mv']['scenes']
    store.STATE['tracks']['t']['stage'] = 2
    assert client.post('/api/tracks/t/i2mv/plan', json={}).status_code == 400
    assert client.post('/api/tracks/t/i2mv/draft').status_code == 400


def test_plan_follows_lyric_timing_edits(client, ai):
    plan = make_plan(client)
    moved = SRT.replace('00:00:08,000 --> 00:00:11,000', '00:00:08,500 --> 00:00:11,000')
    r = client.patch('/api/tracks/t', json={'srt': moved, 'expected_srt': SRT, 'cue_origins': [0, 1, 2, 3]})
    assert r.status_code == 200, r.text
    new = r.json()['i2mv_plan']
    _, slots = cue_slots(store.STATE['tracks']['t'])
    assert new['cuts'][1]['start'] == slots[2]['key'] != plan['cuts'][1]['start']
    assert new['revision'] == cue_slots(store.STATE['tracks']['t'])[0]


@pytest.fixture
def qwen(monkeypatch):
    calls = {'prompts': [], 'free': 0, 'claude': []}
    monkeypatch.setattr(ai_image, 'COMFY_ENABLED', True)
    monkeypatch.setattr(comfy, 'model_installed', lambda: True)
    monkeypatch.setattr(comfy, 'running', lambda: True)   # ComfyUI 가동 중
    monkeypatch.setattr(comfy, 'free', lambda: calls.__setitem__('free', calls['free']+1))
    def generate(prompt, width, height, seed, cancel=None, timeout=900, negative='', reference=None, edit=False, characters=()):
        import io
        calls['prompts'].append(dict(prompt=prompt, size=(width, height), reference=reference, negative=negative, edit=edit, characters=list(characters)))
        buffer = io.BytesIO()
        Image.new('RGB', (width, height), (90, 160, 200)).save(buffer, 'PNG')
        return buffer.getvalue()
    monkeypatch.setattr(comfy, 'generate', generate)
    return calls


def test_comfy_engine_plan_auto_and_revise(client, ai, qwen, monkeypatch):
    r = client.post('/api/tracks/t/i2mv/plan', json={'concept': '바다', 'style': 'watercolor', 'engine': 'comfy'})
    assert wait(client, r.json()['id'])['status'] == 'done'
    plan = track(client)['i2mv_plan']
    assert plan['engine'] == 'comfy'
    r = client.post('/api/tracks/t/i2mv/plan/auto')
    job = wait(client, r.json()['id'])
    assert job['status'] == 'done'
    t = track(client)
    cuts = t['i2mv_plan']['cuts']
    assert all(c['current'] and c['takes'][-1]['engine'] == 'comfy' for c in cuts) and not ai['codex']
    assert qwen['free'] == 1 and qwen['prompts'][0]['size'] == (896, 1600)          # 자동 생성은 끝난 뒤 한 번만 비운다
    assert 'a seaside village at dawn' in qwen['prompts'][0]['prompt'] and qwen['prompts'][0]['reference'] is None
    assert qwen['prompts'][1]['reference'] is None and '계획입니다' in qwen['prompts'][1]['prompt']   # 기준 컷은 화풍 글로만(그림을 넘기면 인물이 따라 나옴)
    # 수정 요청: Claude가 명세를 고치고 ComfyUI가 그린다
    def revise(request, folder, cancel=None, timeout=240):
        ai['plan'].append(request)
        return 'Primary request: a harbor at night\nSubject: the girl\nAvoid: text'
    monkeypatch.setattr(ai_image, 'ask_claude', revise)
    r = client.post(f"/api/tracks/t/i2mv/plan/cuts/{cuts[0]['id']}/generate", json={'feedback': '밤으로'})
    assert wait(client, r.json()['id'])['status'] == 'done'
    assert '밤으로' in ai['plan'][-1] and 'a harbor at night. the girl.' in qwen['prompts'][-1]['prompt']   # 화풍 글이 맨 앞
    first = track(client)['i2mv_plan']['cuts'][0]
    assert first['spec'].startswith('Primary request: a harbor at night') and len(first['takes']) == 2
    # ComfyUI를 끄면 다음 컷부터 Codex
    monkeypatch.setattr(comfy, 'running', lambda: False)
    r = client.post(f"/api/tracks/t/i2mv/plan/cuts/{cuts[1]['id']}/generate", json={})
    assert wait(client, r.json()['id'])['status'] == 'done' and len(ai['codex']) == 1


def test_restart_recovers_cuts_left_generating(monkeypatch):
    """서버가 그리는 도중 재시작되면 '그리는 중' 컷을 다시 그릴 수 있게 되돌린다."""
    monkeypatch.setattr(store, 'STATE', {'jobs': {'j': dict(id='j', track_id='t', kind='i2mv_auto', status='running')},
                                         'tracks': {'t': {'i2mv_plan': {'cuts': [
                                             dict(id='a', status='generating', current=None, error=''),
                                             dict(id='b', status='generating', current='f'*32, error=''),
                                             dict(id='c', status='approved', current='e'*32, error='')]}}}})
    store.recover()
    cuts = store.STATE['tracks']['t']['i2mv_plan']['cuts']
    assert store.STATE['jobs']['j']['status'] == 'interrupted'
    assert [c['status'] for c in cuts] == ['planned', 'review', 'approved']
    assert '다시 그려' in cuts[0]['error'] and cuts[1]['error'] == ''


def test_plan_with_photo_person_focus(client, ai):
    r = client.post('/api/tracks/t/i2mv/plan', json={'concept': '첫사랑', 'style': 'photo_cinestill', 'focus': 'person', 'use_reference': True})
    assert wait(client, r.json()['id'])['status'] == 'done'
    plan = track(client)['i2mv_plan']
    assert (plan['style'], plan['focus'], plan['style_ref']) == ('photo_cinestill', 'person', False)
    assert 'CineStill 800T' in plan['cuts'][0]['spec'] and 'a single fictional person is the main subject' in plan['cuts'][0]['spec']
    assert '실사 · 인물 중심' in ai['plan'][0] and 'CineStill' in ai['plan'][0]
    # 배경 중심 · 일러스트로 바꾸면 명세의 화풍 줄도 바뀐다
    t = client.patch('/api/tracks/t/i2mv/plan', json={'concept': '첫사랑', 'style': 'watercolor', 'focus': 'scene'}).json()
    spec = t['i2mv_plan']['cuts'][0]['spec']
    assert 'watercolor' in spec and 'CineStill' not in spec and 'person-focused' not in spec


def test_cut_camera_overrides_focus_lens():
    """컷마다 카메라를 정했으면 '배경 중심'의 광각 지시 대신 의도만 남겨 렌즈 지시가 부딪히지 않게 한다."""
    from webstudio.i2mv_plan import cut_spec
    plan = {'style': 'photo_portra', 'focus': 'scene'}
    close = cut_spec(plan, {'en': {'primary': 'curtain', 'camera': '50mm close view, shallow depth of field'}}, '16:9')
    assert '50mm close view' in close and '24-35mm' not in close and 'the place or object is the main subject' in close
    wide = cut_spec(plan, {'en': {'primary': 'street'}}, '16:9')
    assert '24-35mm wide lens' in wide


def test_reset_plan_returns_to_start_and_keeps_manual_scenes(client, ai):
    plan = make_plan(client)
    r = client.post(f"/api/tracks/t/i2mv/plan/cuts/{plan['cuts'][0]['id']}/generate", json={})
    assert wait(client, r.json()['id'])['status'] == 'done'
    t = track(client)
    drawn = t['i2mv_plan']['cuts'][0]['current']
    _, slots = cue_slots(store.STATE['tracks']['t'])
    manual = next(k for k in t['i2mv_assets'] if k != drawn) if len(t['i2mv_assets']) > 1 else None
    live = store.STATE['tracks']['t']
    live['i2mv_assets']['a'*32] = live['i2mv_assets'][drawn]
    live['i2mv']['scenes'][slots[3]['key']] = dict(asset='a'*32, start=dict(zoom=1, x=50, y=50), end=dict(zoom=1.35, x=50, y=50),
                                                   effect='none', framing_version=2)   # 직접 넣은 장면
    live['i2mv_draft'] = 'tracks/t/draft.mp4'
    t = client.post('/api/tracks/t/i2mv/plan/reset').json()
    assert 'i2mv_plan' not in t and 'i2mv_draft' not in t
    assert list(t['i2mv']['scenes']) == [slots[3]['key']]                               # 추천이 배치한 장면만 빠짐
    assert drawn in t['i2mv_assets'] and store.path(t['i2mv_assets'][drawn]).is_file()  # 그림 파일은 남김
    assert client.post('/api/tracks/t/i2mv/plan/reset').status_code == 400              # 지울 추천 없음


def test_approve_all_and_choosing_current_take_keeps_approval(client, ai):
    plan = make_plan(client)
    assert client.post('/api/tracks/t/i2mv/plan/approve-all').status_code == 400        # 그린 컷이 없으면 승인할 것도 없음
    r = client.post('/api/tracks/t/i2mv/plan/auto')
    assert wait(client, r.json()['id'])['status'] == 'done'
    store.STATE['tracks']['t']['i2mv_plan']['anchor'] = None
    t = client.post('/api/tracks/t/i2mv/plan/approve-all').json()
    cuts = t['i2mv_plan']['cuts']
    assert all(c['status'] == 'approved' for c in cuts) and t['i2mv_plan']['anchor'] == cuts[0]['current']
    # 이미 쓰는 그림을 다시 눌러도 승인이 풀리지 않는다
    t = client.post(f"/api/tracks/t/i2mv/plan/cuts/{cuts[0]['id']}/take", json={'asset': cuts[0]['current']}).json()
    assert t['i2mv_plan']['cuts'][0]['status'] == 'approved'
    # 구간에서 빠진 같은 그림은 다시 배치하고, 승인 상태는 그대로 둔다
    del store.STATE['tracks']['t']['i2mv']['scenes'][cuts[0]['start']]
    t = client.post(f"/api/tracks/t/i2mv/plan/cuts/{cuts[0]['id']}/take", json={'asset': cuts[0]['current']}).json()
    assert t['i2mv']['scenes'][cuts[0]['start']]['asset'] == cuts[0]['current'] and t['i2mv_plan']['cuts'][0]['status'] == 'approved'


def test_saving_scenes_keeps_cuts_placed_by_server_meanwhile(client, ai):
    plan = make_plan(client)
    first, second = plan['cuts']
    r = client.post(f"/api/tracks/t/i2mv/plan/cuts/{first['id']}/generate", json={})
    assert wait(client, r.json()['id'])['status'] == 'done'
    seen = track(client)['i2mv']                     # 화면이 받아 본 장면(첫 컷만 있음)
    r = client.post(f"/api/tracks/t/i2mv/plan/cuts/{second['id']}/generate", json={})
    assert wait(client, r.json()['id'])['status'] == 'done'   # 그사이 서버가 둘째 컷을 배치
    mine = json.loads(json.dumps(seen))
    mine['scenes'][first['start']]['effect'] = 'none'      # 화면은 첫 컷 효과만 바꿈
    assert client.put('/api/tracks/t/i2mv', json={**mine, 'base': seen['scenes']}).status_code == 200
    scenes = track(client)['i2mv']['scenes']
    assert scenes[first['start']]['effect'] == 'none' and second['start'] in scenes
    # 화면에서 지운 구간은 지운다(화면은 아직 갱신 전이라 base는 처음 받아 본 장면 그대로)
    mine['scenes'].pop(first['start'])
    assert client.put('/api/tracks/t/i2mv', json={**mine, 'base': seen['scenes']}).status_code == 200
    scenes = track(client)['i2mv']['scenes']
    assert first['start'] not in scenes and second['start'] in scenes
    # base 없이 보내면 예전처럼 통째로 바꾼다
    assert client.put('/api/tracks/t/i2mv', json={**mine, 'scenes': {}}).status_code == 200
    assert track(client)['i2mv']['scenes'] == {}


def test_cut_drawn_after_aspect_change_uses_current_aspect(client, ai):
    store.STATE['tracks']['t']['video_profiles'] = {'i2mv': {'aspect': '16:9'}}   # 가로로 계획한 뒤 세로로 바꾼다
    plan = make_plan(client)
    assert 'Frame: Horizontal 16:9 frame' in plan['cuts'][0]['spec']
    store.STATE['tracks']['t']['video_profiles'] = {'i2mv': {'aspect': '9:16'}}
    r = client.post(f"/api/tracks/t/i2mv/plan/cuts/{plan['cuts'][0]['id']}/generate", json={})
    assert wait(client, r.json()['id'])['status'] == 'done'
    _, request = ai['codex'][0]
    assert 'Frame: Vertical 9:16 frame' in request and '16:9' not in request
    assert i2mv_plan.fit_aspect('Constraints: no text; 16:9 aspect ratio', '1:1') == 'Constraints: no text; 1:1 aspect ratio'


def test_generating_status_is_saved_while_drawing(client, ai, monkeypatch):
    plan = make_plan(client)
    cut = plan['cuts'][0]['id']
    seen = []
    real = ai_image.run_cli
    def watch(*args, **kwargs):
        seen.append(store.STATE['tracks']['t']['i2mv_plan']['cuts'][0]['status'])
        return real(*args, **kwargs)
    monkeypatch.setattr(ai_image, 'run_cli', watch)
    r = client.post(f'/api/tracks/t/i2mv/plan/cuts/{cut}/generate', json={})
    assert wait(client, r.json()['id'])['status'] == 'done'
    assert seen == ['generating'] and track(client)['i2mv_plan']['cuts'][0]['status'] == 'review'


def test_edited_scene_rewrites_prompt_before_redraw(client, ai, monkeypatch):
    plan = make_plan(client)
    cut = plan['cuts'][0]
    r = client.post(f"/api/tracks/t/i2mv/plan/cuts/{cut['id']}/generate", json={})
    assert wait(client, r.json()['id'])['status'] == 'done'
    assert track(client)['i2mv']['scenes'][cut['start']]['end']['zoom'] == 1.25    # 기본 확대: 화면의 80%
    t = client.patch(f"/api/tracks/t/i2mv/plan/cuts/{cut['id']}", json={'scene_ko': '비 내리는 밤의 등대'}).json()
    assert t['i2mv_plan']['cuts'][0]['spec_stale'] is True
    asked = []
    monkeypatch.setattr(i2mv_plan, 'claude_text', lambda request, work, cancel: asked.append(request) or json.dumps(
        {'primary': 'a lighthouse on a rainy night', 'scene': 'rocky coast', 'subject': 'white lighthouse', 'camera': '50mm'}))
    r = client.post(f"/api/tracks/t/i2mv/plan/cuts/{cut['id']}/generate", json={})
    assert wait(client, r.json()['id'])['status'] == 'done'
    assert '비 내리는 밤의 등대' in asked[0]
    _, request = ai['codex'][-1]
    assert 'a lighthouse on a rainy night' in request and 'seaside village' not in request
    again = track(client)['i2mv_plan']['cuts'][0]
    assert again['spec_stale'] is False and again['en']['primary'].startswith('a lighthouse')
    # 명세를 직접 고치면 그대로 쓴다
    client.patch(f"/api/tracks/t/i2mv/plan/cuts/{cut['id']}", json={'scene_ko': '바뀐 설명'})
    t = client.patch(f"/api/tracks/t/i2mv/plan/cuts/{cut['id']}", json={'spec': 'Primary request: my own'}).json()
    assert t['i2mv_plan']['cuts'][0]['spec_stale'] is False


def test_pressing_edit_marks_prompt_for_rewrite(client, ai):
    plan = make_plan(client)
    cut = plan['cuts'][0]['id']
    t = client.patch(f'/api/tracks/t/i2mv/plan/cuts/{cut}', json={'rewrite': True}).json()
    assert t['i2mv_plan']['cuts'][0]['spec_stale'] is True          # 내용이 같아도 '수정'을 누르면 새로 쓴다


def test_cut_base_picture_edits_from_that_picture(client, ai, qwen, monkeypatch):
    plan = make_plan(client)
    first, second = plan['cuts']
    r = client.post(f"/api/tracks/t/i2mv/plan/cuts/{first['id']}/generate", json={})
    assert wait(client, r.json()['id'])['status'] == 'done'
    approved = track(client)['i2mv_plan']['cuts'][0]['current']
    assert client.patch(f"/api/tracks/t/i2mv/plan/cuts/{second['id']}", json={'base': 'f'*32}).status_code == 400   # 이 곡의 그림만
    t = client.patch(f"/api/tracks/t/i2mv/plan/cuts/{second['id']}", json={'base': approved}).json()
    assert t['i2mv_plan']['cuts'][1]['base'] == approved
    r = client.post(f"/api/tracks/t/i2mv/plan/cuts/{second['id']}/generate", json={})
    assert wait(client, r.json()['id'])['status'] == 'done'
    sent = qwen['prompts'][-1]
    assert sent['edit'] is True and str(sent['reference']).endswith('base.jpg')       # 기준 그림을 바탕으로 고쳐 그림
    assert track(client)['i2mv_plan']['cuts'][1]['takes'][-1]['base'] == approved
    t = client.patch(f"/api/tracks/t/i2mv/plan/cuts/{second['id']}", json={'base': ''}).json()
    assert t['i2mv_plan']['cuts'][1]['base'] is None
    # Codex도 기준 그림만 첨부한다
    monkeypatch.setattr(comfy, 'running', lambda: False)
    client.patch(f"/api/tracks/t/i2mv/plan/cuts/{second['id']}", json={'base': approved})
    r = client.post(f"/api/tracks/t/i2mv/plan/cuts/{second['id']}/generate", json={})
    assert wait(client, r.json()['id'])['status'] == 'done'
    command, request = ai['codex'][-1]
    assert command[command.index('-i')+1].endswith('base.jpg') and '기준 그림' in request


def test_old_image1_wording_is_rewritten_to_style_text():
    plan = {'style': 'watercolor', 'focus': 'scene'}
    old = 'Style/medium: the same art style and medium as Image 1\nInput images: Image 1: x\nAvoid: text'
    new = i2mv_plan.restyle(old, plan, 'grainy instant film, warm faded colors')
    assert 'Image 1' not in new and 'Reference style' in new and new.endswith('Avoid: text')
    plain = i2mv_plan.restyle(old, plan, None)
    assert 'Image 1' not in plain and 'Reference style' not in plain and 'watercolor' in plain.lower()


def test_registered_character_is_sent_with_cut(client, ai, qwen, monkeypatch):
    import io
    buffer = io.BytesIO(); Image.new('RGB', (300, 200), (20, 20, 20)).save(buffer, 'PNG')
    r = client.post('/api/characters', data={'name': '제나'}, files={'file': ('jena.png', buffer.getvalue(), 'image/png')})
    assert r.status_code == 200, r.text
    jena = r.json()['id']
    assert client.get('/api/workspace').json()['characters'][jena]['name'] == '제나'
    assert client.get(f'/api/characters/{jena}/image').status_code == 200
    plan = make_plan(client)
    cut = plan['cuts'][0]['id']
    assert client.patch(f'/api/tracks/t/i2mv/plan/cuts/{cut}', json={'characters': ['0'*32]}).status_code == 400
    t = client.patch(f'/api/tracks/t/i2mv/plan/cuts/{cut}', json={'characters': [jena]}).json()
    assert t['i2mv_plan']['cuts'][0]['characters'] == [jena]
    r = client.post(f'/api/tracks/t/i2mv/plan/cuts/{cut}/generate', json={})
    assert wait(client, r.json()['id'])['status'] == 'done'
    sent = qwen['prompts'][-1]
    assert sent['reference'] is None and [Path(p).name for p in sent['characters']] == ['character-1.jpg']
    assert 'Image 1 = person "제나": match face' in sent['prompt']   # 첨부 그림을 번호·이름으로 지정
    assert track(client)['i2mv_plan']['cuts'][0]['takes'][-1]['characters'] == [jena]
    # Codex도 인물 그림을 첨부한다
    monkeypatch.setattr(comfy, 'running', lambda: False)
    r = client.post(f'/api/tracks/t/i2mv/plan/cuts/{cut}/generate', json={})
    assert wait(client, r.json()['id'])['status'] == 'done'
    command, request = ai['codex'][-1]
    assert command[command.index('-i')+1].endswith('character-1.jpg') and '제나' in request and '얼굴·머리 모양' in request and 'Character reference' in request
    # 인물을 지우면 컷에서도 빠진다
    assert client.delete(f'/api/characters/{jena}').status_code == 200
    assert track(client)['i2mv_plan']['cuts'][0]['characters'] == []


def test_prop_reference_gets_prop_wording():
    from webstudio.characters import note
    text = note([('제나', 'person'), ('빨간 우산', 'prop')], 2)
    assert 'Character reference: Image 2 (제나)' in text and 'Prop reference: Image 3 (빨간 우산)' in text
    assert 'same shape, color, material' in text


def test_draw_several_takes_at_once(client, ai, qwen, monkeypatch):
    """다시 그리기를 2~3장 한 번에: 수정 요청은 첫 장에서 한 번만 명세에 반영하고, 그린 그림은 모두 그림 기록에 남는다."""
    plan = make_plan(client)
    cut = plan['cuts'][0]['id']
    r = client.post(f'/api/tracks/t/i2mv/plan/cuts/{cut}/generate', json={'engine': 'comfy', 'count': 3})
    assert r.status_code == 200, r.text
    job = wait(client, r.json()['id'])
    assert job['status'] == 'done' and '3장' in job['message']
    c = track(client)['i2mv_plan']['cuts'][0]
    assert len(c['takes']) == 3 and c['current'] == c['takes'][-1]['asset'] and len(qwen['prompts']) == 3
    revised = []
    monkeypatch.setattr(i2mv_plan, 'claude_revise_spec', lambda spec, feedback, work, cancel: revised.append(feedback) or spec+'\nScene: darker.')
    r = client.post(f'/api/tracks/t/i2mv/plan/cuts/{cut}/generate', json={'engine': 'comfy', 'count': 2, 'feedback': '더 어둡게'})
    assert wait(client, r.json()['id'])['status'] == 'done'
    c = track(client)['i2mv_plan']['cuts'][0]
    assert revised == ['더 어둡게'] and len(c['takes']) == 5 and [t['feedback'] for t in c['takes'][-2:]] == ['더 어둡게', '']
    assert client.post(f'/api/tracks/t/i2mv/plan/cuts/{cut}/generate', json={'count': 4}).status_code == 422

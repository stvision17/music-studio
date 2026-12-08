"""씬 구성: 긴 가사·간주는 '이어서' 구간으로 나누고, AI 영상 방식은 가사 경계에 맞춘 3~7.5초 컷으로 추천한다.
(Claude는 가짜, 격리된 데이터)"""
import json

from webstudio import ai_image, store
from webstudio.i2mv import cue_slots, cue_moves, is_lyric
from webstudio.i2mv_plan import ai_cut_starts, AI_MAX
from test_i2mv_plan import client   # noqa: F401
from test_webstudio import wait

# 0~2초 앞 간주(2초), 2~14초 긴 가사(12초), 짧은 줄 두 개(2초씩), 6초 줄, 끝 간주 12초 · 곡 40초
SRT = ('1\n00:00:02,000 --> 00:00:14,000\n아주 긴 첫 줄\n\n'
       '2\n00:00:14,500 --> 00:00:16,000\n짧은 줄\n\n'
       '3\n00:00:16,200 --> 00:00:18,000\n또 짧은 줄\n\n'
       '4\n00:00:18,000 --> 00:00:24,000\n여섯 초 줄\n\n'
       '5\n00:00:24,000 --> 00:00:28,000\n마지막 줄')


def song():
    return {'srt': SRT, 'analysis': {'duration': 40}}


def test_long_lyrics_and_gaps_get_continuation_slots():
    _, slots = cue_slots(song())
    spans = [(b['start'] if b else 40)-a['start'] for a, b in zip(slots, slots[1:]+[None])]
    assert max(spans) <= AI_MAX                                   # 어느 구간도 7.5초를 넘지 않는다
    lyric = [s for s in slots if is_lyric(s)]
    assert [s['text'] for s in lyric] == ['아주 긴 첫 줄', '짧은 줄', '또 짧은 줄', '여섯 초 줄', '마지막 줄']
    cont = [s for s in slots if s.get('cont')]
    assert {c['parent_gap'] for c in cont} == {False, True}        # 긴 가사(12초)와 끝 간주(12초)가 나뉨
    first = next(s for s in slots if s['text'] == '아주 긴 첫 줄')
    assert first['end'] == 14                                      # 가사 줄 자체는 그대로(자막 표시용)
    # 가사를 고쳐도 '이어서' 구간은 부모를 따라 옮겨 간다
    srt = SRT.replace('아주 긴 첫 줄', '고친 첫 줄')
    _, new, moves = cue_moves(song(), srt, [0, 1, 2, 3, 4])
    old_cont = next(s for s in slots if s.get('cont') and s['parent'] == first['key'])
    assert moves[old_cont['key']] in {s['key'] for s in new if s.get('cont')}


def test_ai_cut_starts_respect_min_target_max():
    _, slots = cue_slots(song())
    starts = ai_cut_starts(slots, 40)
    bounds = [0.0]+[s['start'] for s in slots[1:]]+[40]
    lengths = [bounds[b]-bounds[a] for a, b in zip(starts, starts[1:]+[len(slots)])]
    assert starts[0] == 0 and all(3 <= x <= AI_MAX for x in lengths), lengths
    # 짧은 두 줄(1.5초·1.8초)은 다른 줄과 묶이고, 컷은 가사·간주·이어서 구간의 시작에서만 시작한다
    assert all(a < b for a, b in zip(starts, starts[1:]))


def test_ai_mode_plan_has_one_cut_per_fixed_start(client, monkeypatch):
    store.STATE['tracks']['t'].update(srt=SRT, analysis={'duration': 40})
    asked = []
    monkeypatch.setattr(ai_image, 'claude_bin', lambda: 'claude')
    def ask(request, folder, cancel=None, timeout=240):
        if '이 단계에서는 그림이나 프롬프트가 아니라' in request:
            return json.dumps({'story_ko': '이야기', 'acts': [{'from': 0, 'to': 3, 'title_ko': '1막', 'beat_ko': '도착'}]}, ensure_ascii=False)
        asked.append(request)
        # Claude가 첫 컷만 쓰고 위치도 하나 더 지어낸 경우 → 정해 둔 위치만 남고 빠진 컷은 빈 컷
        return json.dumps({'flow_ko': '흐름', 'tone_ko': '톤', 'tone_en': 'tone',
                           'cuts': [{'start': 0, 'scene_ko': '여는 장면', 'en': {'primary': 'opening'}},
                                    {'start': 1, 'scene_ko': '지어낸 컷', 'en': {'primary': 'x'}}]}, ensure_ascii=False)
    monkeypatch.setattr(ai_image, 'ask_claude', ask)
    r = client.post('/api/tracks/t/i2mv/plan', json={'concept': '', 'style': 'watercolor', 'mode': 'ai'})
    assert r.status_code == 200, r.text
    assert wait(client, r.json()['id'])['status'] == 'done'
    plan = client.get('/api/workspace').json()['tracks']['t']['i2mv_plan']
    _, slots = cue_slots(store.STATE['tracks']['t'])
    fixed = ai_cut_starts(slots, 40)
    assert plan['mode'] == 'ai' and [c['start'] for c in plan['cuts']] == [slots[i]['key'] for i in fixed]
    assert '컷 위치는 이미 정해져 있습니다' in asked[-1] and '↳' in asked[-1]
    assert plan['cuts'][0]['scene_ko'] == '여는 장면' and plan['cuts'][0]['spec']
    for c in plan['cuts'][1:]:
        if c['start'] != slots[1]['key']:          # Claude가 쓰지 않은 컷은 빈 컷(사용자가 채움)
            assert c['scene_ko'] == '' and c['spec'] == ''
    if 1 not in fixed:                             # 정해 둔 위치가 아닌 컷은 버린다
        assert '지어낸 컷' not in [c['scene_ko'] for c in plan['cuts']]
    # 슬라이드 방식은 예전처럼 Claude가 위치를 고른다
    r = client.post('/api/tracks/t/i2mv/plan', json={'concept': '', 'style': 'watercolor'})
    assert wait(client, r.json()['id'])['status'] == 'done'
    assert '컷 위치는 이미 정해져 있습니다' not in asked[-1]
    assert client.get('/api/workspace').json()['tracks']['t']['i2mv_plan']['mode'] == 'slide'

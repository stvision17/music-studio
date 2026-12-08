"""i2MV AI 컷 계획.

Claude가 가사·컨셉으로 컷 계획(컷마다 시작 가사·역할·한글 장면 설명·영어 명세)과 장면 흐름 설명을 쓰고,
선택한 엔진(Codex 또는 ComfyUI · Qwen Image 2.1)이 컷마다 한 장씩 그린다. 그린 그림은 바로 그 컷의 가사 구간에 '검토 대기'로 배치되고,
사용자가 승인하거나 수정 요청을 붙여 다시 그리게 한다. 컷마다 그린 그림은 모두 보관해 되돌릴 수 있다.

장면 전환 원칙(2026-11-17): 컷마다 완전히 다른 장면을 추천한다. 같은 인물·캐릭터·소품이 여러 컷에 이어지면
AI 이미지로는 외형을 똑같이 맞추기 어렵고 사람은 작은 차이에도 어색함을 느낀다. 그래서 컷 사이를 이야기의 연속이 아니라
색·빛·형태·감정의 전환으로 잇고, 영상 전체에 공유하는 것은 색감·빛의 톤뿐이다.

화풍 일관성: 참고 이미지를 올렸으면 그 이미지를, 없으면 기준 컷(첫 승인 컷 · 자동 모드에서는 처음 그린 컷)을
다음 컷들의 참고 이미지로 붙인다. 참고 이미지는 화풍·색감만 따르고 인물·소품·장소·구도는 따르지 않는다.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from fastapi import APIRouter
from PIL import Image
from pydantic import BaseModel, Field

from studio import media
from . import characters as cast, comfy, flow, jobs, store
from .i2mv import cue_moves, cue_slots
from . import prompt_rules as rules
from .video_profiles import profile

router = APIRouter()
MAX_CUTS = 60
# AI 영상(LTX)용 컷 길이: 최소 3초 · 목표 4초 이상 · 최대 7.5초(1080p 다듬기가 12GB VRAM에 들어가는 길이)
AI_MIN, AI_TARGET, AI_MAX = 3.0, 4.0, 7.5


def ai_cut_starts(slots, duration):
    """AI 영상용 컷 시작 구간 번호. 가사·간주 구간 경계에서만 자르고, 짧은 구간은 4초가 될 때까지 다음 구간과 묶되
    7.5초를 넘기지 않는다. 긴 구간은 이미 6초 안쪽의 '이어서' 구간으로 나뉘어 있다(i2mv.cue_slots)."""
    if not slots:
        return []
    bounds = [0.0]+[s['start'] for s in slots[1:]]+[max(duration, slots[-1]['end'])]
    starts, i, n = [], 0, len(slots)
    while i < n:
        j = i+1
        while j < n and bounds[j]-bounds[i] < AI_TARGET and bounds[j+1]-bounds[i] <= AI_MAX:
            j += 1
        starts.append(i)
        i = j
    # 3초보다 짧은 컷은 앞 컷이나 뒤 컷과 합쳐도 7.5초를 넘지 않으면 합친다
    k = 0
    while k < len(starts):
        end = lambda i: bounds[starts[i+1]] if i+1 < len(starts) else bounds[-1]
        if end(k)-bounds[starts[k]] < AI_MIN:
            if k > 0 and end(k)-bounds[starts[k-1]] <= AI_MAX:
                starts.pop(k)
                continue
            if k+1 < len(starts) and end(k+1)-bounds[starts[k]] <= AI_MAX:
                starts.pop(k+1)
                continue
        k += 1
    return starts
ZOOM_END = 1.25         # 점점 커지기 기본: 끝에서 화면의 80%만 보이게(확대해도 깨짐이 덜 보임)
MAX_TAKES = 12          # 컷마다 보관하는 그림 수(파일은 i2MV 이미지로 남는다)
PLAN_TIMEOUT = 600
CAMERAS = ('zoom', 'none')
EN_FIELDS = ('primary', 'scene', 'subject', 'details', 'composition', 'camera', 'lighting', 'palette', 'mood')
ENGINES = ('codex', 'comfy')


def _ai():
    from . import ai_image   # 순환 참조를 피한다
    return ai_image


def clock(seconds):
    return f'{int(seconds//60)}:{int(seconds % 60):02d}'


# ---------- 계획 ----------

# 화면 비율에 따라 그릴 수 있는 구도가 다르다: 스토리·콘티 단계부터 알려 준다
ASPECT_GUIDE = {'9:16': '세로 9:16 화면입니다. 위아래로 긴 구도(골목, 계단, 창, 문틈, 높은 하늘, 수직으로 선 인물)가 잘 맞고, '
                        '한 화면에 인물은 1~2명이 알맞습니다. 넓게 펼쳐진 풍경이나 여럿이 나란히 선 장면은 피하거나 위아래로 쌓아 보여 줍니다.',
                '16:9': '가로 16:9 화면입니다. 넓은 풍경, 여럿이 나란히 선 장면, 좌우로 이동하는 동선과 대비가 잘 맞습니다.',
                '1:1': '정사각 1:1 화면입니다. 가운데 중심의 단순한 구도가 잘 맞습니다.'}


def lyric_lines(slots):
    return '\n'.join(f'{i} · {clock(s["start"])} · ' + ('[↳ 앞 구간이 이어짐]' if s.get('cont') else f'[간주 {s["end"]-s["start"]:.0f}초 · 가사 없음]' if s.get('gap')
                                                         else s['text'].replace(chr(10), ' / '))
                     for i, s in enumerate(slots))


def build_story_request(track, slots, concept, style, focus, reference, group, cast_names=(), aspect='16:9'):
    """1단계: 가사와 컨셉을 읽고 뮤직비디오의 스토리(누가·어디서·무엇이 어떻게 변하는가)와 가사 구간별 전개를 짠다.
    씬 배분과 장면 설명(2단계)은 이 스토리를 기준으로 쓴다."""
    ai = _ai()
    duration = track.get('analysis', {}).get('duration', 0)
    cast = (f'\n등록된 인물·소품(생김새는 그림으로 맞추므로 스토리에서 이 이름으로 부를 수 있음): {", ".join(cast_names)}' if cast_names else '')
    return f"""당신은 뮤직비디오의 각본가이자 감독입니다. 이 단계에서는 그림이나 프롬프트가 아니라 '이야기'를 짭니다.
코드 작업이 아닙니다. 파일을 만들지 말고 JSON만 답하세요.

곡 제목: {track['name']} · 곡 길이: {clock(duration)}
화면: {ASPECT_GUIDE.get(aspect, '')} 이야기의 장면도 이 화면에 담기 좋은 상황으로 짭니다.
화풍: {ai.style_brief(style, focus, reference)}
사용자 컨셉(이야기의 뼈대 · 가장 우선): {concept.strip() or '(없음 · 가사에서 이야기를 찾아 정하세요)'}{cast}

가사 구간 (번호 · 시작 시각 · 가사, [간주]는 가사 없이 음악만 흐르는 구간):
{lyric_lines(slots)}

하는 일:
1. 가사를 처음부터 끝까지 한 줄씩 읽고, 화자가 누구이며 어떤 감정이 어떻게 변하는지 파악합니다.
2. 사용자 컨셉의 사건(인물, 장소, 일어나는 일, 결말)을 빠짐없이 이야기의 뼈대로 삼습니다. 컨셉에 있는 결말은 반드시 마지막 막에 넣습니다.
   컨셉이 없으면 가사에서 이야기를 만듭니다.
3. 컨셉의 사건을 가사의 흐름 위에 얹습니다. 가사의 뜻과 감정이 바뀌는 곳에서 사건이 진행되게 하고,
   가사가 말하는 감정(예: 친절한데 불안하다)이 그 순간의 사건으로 보이게 합니다.
4. 이야기를 4~6막으로 나누고, 막마다 덮는 가사 구간 번호(from~to)를 정합니다. 막은 0번부터 마지막 번호까지 빈틈없이 순서대로 이어집니다.
5. 반복해서 나오는 인물은 생김새(옷·머리·나이대)를 정하고, AI 그림에서 얼굴이 매번 달라 보이지 않도록 화면에 보이는 방식을 정합니다
   (예: 늘 뒷모습·어깨 너머 시점·손과 발·그림자·멀리 작은 실루엣, 얼굴 클로즈업 없음).

지킬 것:
- 막마다 실제로 일어나는 일을 구체적으로 씁니다(누가, 어디서, 무엇을, 무엇을 알아채고, 어떻게 반응하는지). 분위기 설명만 쓰지 않습니다.
- 폭력·범죄는 직접 보여 주지 않고 암시합니다(그림자, 떨어진 소지품, 닫히는 문, 멀어지는 불빛). 립싱크·노래하는 장면은 없습니다.
- 실존 인물·유명 캐릭터·작가 이름은 쓰지 않습니다.

JSON 형식:
{{"logline_ko": "이야기 한 줄 요약",
 "story_ko": "기승전결이 있는 이야기 6~12문장. 컨셉의 사건을 모두 담고 가사의 감정과 맞물리게",
 "setting_ko": "주 무대와 시간의 흐름(예: 해 질 녘 바다마을 → 밤의 해안도로)",
 "characters": [{{"name": "나", "role_ko": "주인공 · 화자", "look_ko": "생김새·옷", "look_en": "appearance and outfit in English, 10-20 words",
                 "shown_ko": "화면에 보이는 방식"}}],
 "acts": [{{"from": 0, "to": 5, "title_ko": "1막 · 도착", "beat_ko": "이 막에서 일어나는 일 2~4문장", "emotion_ko": "이 막의 감정"}}],
 "motifs_ko": "반복되는 상징·소품과 그 의미",
 "tone_ko": "영상 전체가 공유하는 색감·빛의 톤 한 줄",
 "tone_en": "shared color grade and light tone only (no people, objects or places)"}}"""


def parse_story(text, slots):
    match = re.search(r'\{.*\}', text or '', re.S)
    try:
        data = json.loads(match.group(0)) if match else {}
    except json.JSONDecodeError:
        data = {}
    if not str(data.get('story_ko', '')).strip():
        raise ValueError('Claude가 스토리를 짜지 못했습니다. 컨셉을 조금 더 구체적으로 적어 다시 시도해 주세요.')
    acts = []
    for raw in data.get('acts') or []:
        try:
            a, b = int(raw.get('from')), int(raw.get('to'))
        except (TypeError, ValueError, AttributeError):
            continue
        acts.append(dict(start=max(0, min(a, len(slots)-1)), end=max(0, min(b, len(slots)-1)), title_ko=str(raw.get('title_ko', ''))[:80],
                         beat_ko=str(raw.get('beat_ko', ''))[:800], emotion_ko=str(raw.get('emotion_ko', ''))[:120]))
    people = [dict(name=str(c.get('name', ''))[:40], role_ko=str(c.get('role_ko', ''))[:80], look_ko=str(c.get('look_ko', ''))[:200],
                   look_en=str(c.get('look_en', ''))[:200], shown_ko=str(c.get('shown_ko', ''))[:200])
              for c in (data.get('characters') or []) if isinstance(c, dict) and c.get('name')]
    return dict(logline_ko=str(data.get('logline_ko', ''))[:200], story_ko=str(data['story_ko'])[:3000],
                setting_ko=str(data.get('setting_ko', ''))[:300], characters=people[:6], acts=acts[:8],
                motifs_ko=str(data.get('motifs_ko', ''))[:400], tone_ko=str(data.get('tone_ko', ''))[:300],
                tone_en=str(data.get('tone_en', ''))[:500])


def story_brief(story, slots):
    """2단계 요청에 넣을 스토리 요약(막별 가사 구간 포함)."""
    acts = '\n'.join(f"- {a['title_ko']} · 구간 {a['start']}~{a['end']} · {a['emotion_ko']}: {a['beat_ko']}" for a in story['acts'])
    people = '\n'.join(f"- {c['name']} ({c['role_ko']}): {c['look_ko']} / 영어 {c['look_en']} / 보이는 방식: {c['shown_ko']}"
                       for c in story['characters'])
    return f"""한 줄 요약: {story['logline_ko']}
이야기: {story['story_ko']}
무대: {story['setting_ko']}
인물:
{people or '- (반복 인물 없음)'}
막과 가사 구간:
{acts or '- (막 구분 없음)'}
상징·소품: {story['motifs_ko']}"""


def build_plan_request(track, slots, concept, style, aspect, focus='scene', reference=False, fixed=None, group=None, story=None):
    ai = _ai()
    duration = track.get('analysis', {}).get('duration', 0)
    lines = '\n'.join(f'{i} · {clock(s["start"])} · ' + ('[↳ 앞 구간이 이어짐]' if s.get('cont') else f'[간주 {s["end"]-s["start"]:.0f}초 · 가사 없음]' if s.get('gap')
                                                           else s['text'].replace(chr(10), ' / '))
                      for i, s in enumerate(slots))
    group = group or rules.group_of(style)
    viewpoint = rules.viewpoint_field(group)
    person = focus == 'person' and ai.is_photo(style)
    people = ('- 실사 · 인물 중심: 인물이 화면의 주인공이 되는 컷을 많이 쓰되, 반복 인물은 스토리에서 정한 방식으로 보여 줍니다.' if person else
              '- 반복 인물은 스토리에서 정한 방식(뒷모습·어깨 너머·손·그림자·작은 실루엣)으로 보여 주고 얼굴 클로즈업은 피합니다.')
    if fixed is not None:
        bounds = [0.0]+[s['start'] for s in slots[1:]]+[max(duration, slots[-1]['end'] if slots else 0)]
        ends = fixed[1:]+[len(slots)]
        listing = '\n'.join(f'- start {a} · {clock(bounds[a])}~{clock(bounds[b])} ({bounds[b]-bounds[a]:.1f}초)'
                             + (' · ↳ 앞 컷과 같은 가사 줄이 이어지는 컷' if slots[a].get('cont') else '') for a, b in zip(fixed, ends))
        intro = '이미지에서 시작하는 AI 움직임 영상(LTX) 뮤직비디오'
        what = ('각 컷은 그림 한 장이고, 그 그림이 3~7.5초 길이의 AI 움직임 영상(바람·빛·물·카메라의 느린 움직임)의 첫 장면이 됩니다.\n'
                '다음 컷이 시작되는 곳에서 다른 장면으로 바뀝니다.')
        rule = (f'- 컷 위치는 이미 정해져 있습니다(AI 영상은 한 컷이 7.5초를 넘을 수 없음). 아래 {len(fixed)}개 start마다 정확히 하나씩 컷을 쓰고, '
                f'start 값을 그대로 씁니다. 컷을 더하거나 빼거나 합치지 않습니다.\n{listing}\n'
                '- ↳ 표시가 있는 컷은 앞 컷과 같은 가사 줄(또는 같은 간주)이 이어지는 곳입니다. 이 컷만은 예외로, 앞 컷과 같은 장소·같은 분위기를 '
                '다른 시점(더 가까이, 다른 각도, 장면의 다른 부분)에서 본 새 그림으로, 같은 순간의 다음 동작을 보여 줍니다.\n'
                '- 간주 컷은 음악만 흐르는 장면(풍경·사물·빛의 변화)으로, 곡 처음 컷은 영상을 여는 컷, 마지막 컷은 닫는 컷으로 씁니다.\n'
                '- 같은 이야기 순간이라도 움직임이 생기기 좋은 요소(바람에 흔들리는 천·나뭇잎, 물결, 구름, 빛과 그림자, 김, 먼지)를 화면에 둡니다. '
                '립싱크·노래하는 장면은 만들지 않습니다.')
    else:
        intro = '이미지 슬라이드형 뮤직비디오(i2MV)'
        what = ('각 컷은 그림 한 장입니다. 화면은 그 그림을 천천히 확대(zoom)하거나 고정(none)해서 보여 주고, 다음 컷이 시작되는 가사에서\n'
                '완전히 다른 장면으로 바뀝니다.')
        rule = (f'- 스토리의 순간이 바뀌는 곳(사건이 진행되는 곳, 가사의 뜻·감정이 바뀌는 곳)에서 컷을 나눕니다. 보통 10~20컷, 최대 {MAX_CUTS}컷.\n'
                '  한 컷은 보통 가사 1~3구간을 덮고 25초를 넘지 않게 합니다. 막이 바뀌는 구간에서는 반드시 새 컷을 시작합니다.\n'
                '- [간주] 구간은 장면을 바꾸기 좋은 우선 구간입니다. 가사가 멈추면 화면이 비어 보이므로, 간주에서는 가능한 한 새 컷을 시작해\n'
                '  음악만 흐르는 장면(풍경·사물·빛의 변화처럼 여운이 있는 그림)을 보여 줍니다. 곡 앞 간주(번호 0)는 영상을 여는 컷, 곡 끝 간주는 닫는 컷으로 씁니다.\n'
                '- [↳ 앞 구간이 이어짐] 구간은 긴 가사·간주의 뒷부분입니다. 슬라이드 영상에서는 보통 여기서 컷을 시작하지 않습니다.')
    return f"""당신은 뮤직비디오 감독입니다. 아래 곡으로 {intro}의 콘티(씬 구성)를 씁니다.
{what} 코드 작업이 아닙니다. 파일을 만들지 말고 JSON만 답하세요.

가장 중요한 원칙 — 이야기:
이 영상은 아래 '확정된 스토리'를 가사 흐름에 맞춰 보여 줍니다. 컷은 스토리의 한 순간이고, 컷을 순서대로 보면 스토리가 읽혀야 합니다.
컷마다 (1) 그 시점에 스토리에서 일어나는 일과 (2) 그 컷이 덮는 가사의 뜻·감정을 함께 담은 장면을 정합니다.
색·빛·형태의 연결은 컷 사이를 부드럽게 하는 보조 수단일 뿐, 이야기를 대신하지 않습니다.

곡 제목(그림에는 넣지 않음): {track['name']}
곡 길이: {clock(duration)} · 화면 비율: {aspect}
화면 구도: {ASPECT_GUIDE.get(aspect, '')} composition에는 이 비율에 맞는 배치를 씁니다.
화풍: {ai.style_brief(style, focus, reference)}
{rules.writing_rule(group)}
사용자 컨셉: {concept.strip() or '(없음)'}

확정된 스토리(이 스토리를 바꾸지 말고 그대로 따릅니다):
{story_brief(story, slots) if story else '(없음 · 가사에서 이야기를 읽어 정하세요)'}

가사 구간 (번호 · 시작 시각 · 가사, [간주]는 가사 없이 음악만 흐르는 구간):
{lines}

규칙:
{rule}
- 각 컷의 start는 그 컷이 시작되는 가사 구간 번호입니다. 첫 컷은 0이고 번호는 반드시 커집니다.
- 각 컷은 스토리의 막 하나에 속합니다(act에 막 번호, 0부터). 컷의 구간은 그 막의 가사 구간 안에 있어야 합니다.
- story_ko: 이 컷에서 이야기상 일어나는 일을 1~2문장으로 씁니다. 앞 컷의 다음 순간이어야 하고, 막의 사건을 차례대로 진행시킵니다.
- lyric_ko: 이 컷이 덮는 가사를 그대로 옮깁니다(간주면 '간주'). scene_ko는 story_ko의 순간을, 이 가사의 감정이 보이도록 그립니다.
  예: 가사가 '골목마다 인사하고 누구나 친절한데'이고 스토리가 '친구들과 마을에 도착해 환대를 받지만 나만 위화감을 느낀다'면,
  골목에서 주민들이 친구들에게 손을 흔드는데, 맨 뒤의 나는 웃지 않는 한 주민의 시선을 알아채는 장면처럼 씁니다.
- 같은 장소가 이어져도 됩니다. 대신 시점·거리·빛·인물의 동작을 바꿔 이야기가 진행되는 것이 보이게 합니다.
- 반복 인물(스토리의 characters)은 생김새를 매번 같은 말로 씁니다: en.subject에 그 인물의 look_en을 그대로 넣습니다.
{people}
- transition_ko: 앞 컷에서 이야기가 어떻게 이어지는지(무엇이 일어나서 이 장면이 되는지) 한 문장으로 씁니다. 첫 컷은 영상을 여는 방식을 씁니다.
- 후렴이 반복되면 같은 장면을 다시 쓰지 말고, 이야기가 진행된 만큼 달라진 장면으로 씁니다.
- 영상 전체에 공유하는 색감·빛의 톤은 스토리의 tone을 따릅니다(tone_en에는 인물·사물·장소를 쓰지 않음).
- 실존 인물, 유명 캐릭터, 작가 이름은 쓰지 않습니다. 그림 안에 글자, 자막, 로고는 넣지 않습니다. 화면 아래쪽은 자막 자리라 단순하게 둡니다.
- camera: 정적인 장면·클로즈업은 none, 넓은 장면·감정이 고조되는 장면은 zoom.
- en 항목은 영어로, _ko 항목은 한국어로 씁니다. en 항목에는 그 컷의 장면만 쓰고 다른 컷을 언급하지 않습니다.
- en은 이미지 생성 모델에 그대로 넘어가는 프롬프트입니다. 항목마다 정해진 길이로 자세히, 눈에 보이는 것만 씁니다.
  '아름다운', '감성적인' 같은 추상어 대신 형태·재질·색·빛·위치로 묘사합니다(예: 'a chipped white enamel mug with a thin blue rim
  on a sunlit oak windowsill'). details에는 앞·중간·뒤 공간에 무엇이 있는지와 작은 질감(먼지, 물방울, 천의 결)을 씁니다.
- scene_ko는 2~3문장으로, 누가(어떤 모습으로) 어디에서 무엇을 하고 있고 무엇이 어디에 보이는지 구체적으로 씁니다.

JSON 형식:
{{"flow_ko": "스토리가 컷으로 어떻게 펼쳐지는지 4~8문장. 막마다 어느 가사에서 무엇을 보여 주는지",
 "tone_ko": "영상 전체가 공유하는 색감·빛의 톤 한 줄",
 "tone_en": "shared color grade and light tone only (no people, objects or places)",
 "cuts": [{{"start": 0, "act": 0, "role_ko": "1막 · 도착 · 이 컷의 역할", "lyric_ko": "이 컷이 덮는 가사",
   "story_ko": "이 컷에서 이야기상 일어나는 일 1~2문장", "scene_ko": "한국어 장면 설명 2~3문장",
   "transition_ko": "앞 컷에서 이야기가 어떻게 이어지는지 한 문장", "camera": "zoom",
   "en": {{"primary": "one vivid sentence describing the whole image, 20-35 words",
          "scene": "place, season, time of day, weather and atmosphere, 15-30 words",
          "subject": "the main subject with concrete visual attributes: shape, material, color, pose or state, 15-30 words",
          "details": "foreground, midground and background elements and small textures that make it believable, 20-40 words",
          "composition": "framing, angle, subject placement and negative space; keep the lower part simple, 12-25 words",
          "camera": "{viewpoint}",
          "lighting": "light source, direction, quality, shadows and reflections, 10-20 words",
          "palette": "4-6 specific colors, 8-15 words",
          "mood": "emotional tone in 3-6 words"}}}}]}}"""


def parse_plan(text, slots):
    match = re.search(r'\{.*\}', text or '', re.S)
    if not match:
        raise ValueError('Claude 응답에서 장면 전환 계획을 찾지 못했습니다. 다시 시도해 주세요.')
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError as error:
        raise ValueError('Claude가 보낸 장면 전환 계획 형식이 올바르지 않습니다. 다시 시도해 주세요.') from error
    cuts, seen = [], set()
    for raw in data.get('cuts') or []:
        if not isinstance(raw, dict):
            continue
        try:
            start = int(raw.get('start'))
        except (TypeError, ValueError):
            continue
        if not 0 <= start < len(slots) or start in seen:
            continue
        seen.add(start)
        en = raw.get('en') if isinstance(raw.get('en'), dict) else {}
        try:
            act = int(raw.get('act'))
        except (TypeError, ValueError):
            act = None
        cuts.append(dict(start=start, role_ko=str(raw.get('role_ko', ''))[:80], scene_ko=str(raw.get('scene_ko', ''))[:500],
                         story_ko=str(raw.get('story_ko', ''))[:400], lyric_ko=str(raw.get('lyric_ko', ''))[:300], act=act,
                         transition_ko=str(raw.get('transition_ko', ''))[:300],
                         camera=raw.get('camera') if raw.get('camera') in CAMERAS else 'zoom',
                         en={k: str(en.get(k, ''))[:400] for k in EN_FIELDS}))
    cuts.sort(key=lambda c: c['start'])
    cuts = cuts[:MAX_CUTS]
    if not cuts:
        raise ValueError('Claude가 컷을 만들지 못했습니다. 컨셉을 조금 더 구체적으로 적어 다시 시도해 주세요.')
    if cuts[0]['start'] != 0:   # 첫 가사부터 장면이 있어야 한다
        cuts[0]['start'] = 0
    return dict(flow_ko=str(data.get('flow_ko', ''))[:2000], tone_ko=str(data.get('tone_ko', ''))[:300],
                tone_en=str(data.get('tone_en', ''))[:500]), cuts


SHAPES = {'9:16': 'vertical 9:16', '16:9': 'horizontal 16:9', '1:1': 'square 1:1'}


def fit_aspect(spec, aspect):
    """추천을 받은 뒤 영상 형태를 바꿨으면 명세의 화면 비율 줄도 지금 형태로 맞춘다."""
    spec = re.sub(r'(?:vertical 9:16|horizontal 16:9|square 1:1)', SHAPES[aspect], spec)
    return re.sub(r'(?<![\d:])(?:16:9|9:16|1:1) aspect ratio', f'{aspect} aspect ratio', spec)


def cut_spec(plan, cut, aspect, style_text=None, group=None):
    """컷 명세(이미지_프롬프트_규칙): 화풍 → 비율·해상도 → 장면 → (첨부 그림) → 후보정 → 네거티브.
    화면 움직임(i2MV의 천천히 확대)은 영상에서만 쓰므로 넣지 않는다."""
    group = group or plan.get('style_group') or rules.group_of(plan['style'])
    en = dict(cut.get('en') or {})
    if plan.get('look_en') and not plan.get('tone_en'):   # 예전 계획(인물·소품을 이어 그리던 방식)
        en['details'] = '; '.join(x for x in (en.get('details'), f"recurring look kept identical across the video: {plan['look_en']}") if x)
    return rules.build(plan['style'], group, aspect, en, plan.get('tone_en', ''),
                       style_text if isinstance(style_text, str) else None, plan.get('focus', 'scene'))


def new_cut(slot_key, **values):
    return {**dict(id=store.uid(), start=slot_key, role_ko='', scene_ko='', camera='zoom', spec='',
                   status='planned', takes=[], current=None, error=''), **values}


def make_plan(job_id, track, options, work, cancel):
    ai = _ai()
    revision, slots = cue_slots(track)
    if not slots:
        raise ValueError('가사·자막 단계에서 SRT를 저장해야 장면 전환을 추천받을 수 있습니다.')
    aspect = profile(track, 'i2mv').aspect
    jobs.progress(job_id, .05, 'Claude가 가사와 컨셉을 읽고 장면 전환을 추천하는 중')
    style, focus = ai.style_key(options['style']), options.get('focus', 'scene')
    style_ref = bool(options['use_reference'] and track.get('ai_reference'))   # 참고 이미지가 있으면 화풍 대신 참고 이미지를 따른다
    style_text = (ai.reference_style(track['id'], store.path(track['ai_reference']), work, cancel, track.get('ai_reference_style'))
                  if style_ref and store.path(track['ai_reference']).is_file() else style_ref)
    mode = 'ai' if options.get('mode') == 'ai' else 'slide'
    fixed = ai_cut_starts(slots, track.get('analysis', {}).get('duration', 0)) if mode == 'ai' else None
    if fixed is not None and len(fixed) > MAX_CUTS:
        raise ValueError(f'AI 영상용 컷이 {len(fixed)}개로 최대 {MAX_CUTS}컷을 넘습니다. 곡이 너무 깁니다.')
    group = ai.group_for(track['id'], style, style_ref)
    # 1단계: 가사와 컨셉으로 스토리를 짠다 → 2단계: 그 스토리를 기준으로 씬을 배분하고 장면을 쓴다
    jobs.progress(job_id, .1, 'Claude가 가사와 컨셉을 읽고 스토리를 짜는 중 (1/2)')
    cast_names = [c['name'] for c in cast.all_characters().values()]
    story = parse_story(ai.ask_claude(build_story_request(track, slots, options['concept'], style, focus, style_text, group, cast_names, aspect),
                                      work, cancel, timeout=PLAN_TIMEOUT), slots)
    jobs.progress(job_id, .5, 'Claude가 스토리에 맞춰 씬을 배분하고 장면을 쓰는 중 (2/2)')
    answer = ai.ask_claude(build_plan_request(track, slots, options['concept'], style, aspect, focus, style_text, fixed, group, story),
                           work, cancel, timeout=PLAN_TIMEOUT)
    head, cuts = parse_plan(answer, slots)
    if fixed is not None:   # AI 영상: 정해 둔 위치마다 컷 하나. Claude가 빠뜨린 컷은 빈 컷으로 두고 사용자가 채운다
        found = {c['start']: c for c in cuts}
        cuts = [found.get(a) or dict(start=a, role_ko='', scene_ko='', story_ko='', lyric_ko='', act=None, transition_ko='', camera='zoom', en={})
                for a in fixed]
    if story['tone_en'] and not head.get('tone_en'):
        head.update(tone_en=story['tone_en'], tone_ko=story['tone_ko'])
    plan = dict(id=store.uid(), concept=options['concept'], style=style, focus=focus, style_ref=style_ref,
                use_reference=options['use_reference'],
                engine=options.get('engine', 'codex'),
                revision=revision, aspect=aspect, anchor=None, created=store.now(), mode=mode, style_group=group, story=story, **head, cuts=[])
    for cut in cuts:
        item = new_cut(slots[cut['start']]['key'], role_ko=cut['role_ko'], scene_ko=cut['scene_ko'], camera=cut['camera'],
                       transition_ko=cut['transition_ko'], story_ko=cut.get('story_ko', ''), lyric_ko=cut.get('lyric_ko', ''), act=cut.get('act'))
        item['en'] = cut['en']
        item['spec'] = cut_spec(plan, item, aspect, style_text, group) if cut['en'].get('primary') else ''
        plan['cuts'].append(item)
    with store.LOCK:
        if cancel.is_set():
            raise media.Cancelled()
        # 다시 추천받아도 앞 추천에서 그린 그림을 기억해 '추천 지우고 처음부터'가 그 장면도 함께 지우게 한다.
        old = store.STATE['tracks'][track['id']].get('i2mv_plan') or {}
        plan['prior_assets'] = sorted(set(old.get('prior_assets', [])) |
                                      {t['asset'] for c in old.get('cuts', []) for t in c.get('takes', [])})
        store.update(track['id'], i2mv_plan=plan)


# ---------- 컷 그리기 ----------

def find_cut(plan, cut_id):
    cut = next((c for c in (plan or {}).get('cuts', []) if c['id'] == cut_id), None)
    if not cut:
        raise ValueError('컷을 찾을 수 없습니다. 추천이 바뀌었으면 화면을 새로 고쳐 주세요.')
    return cut


def reference_for(track, plan):
    """화풍 참고(그림 경로, 화풍 예시 키): 직접 올린 참고 이미지 → 화풍 기준 컷 순서. 화풍만 글로 따른다."""
    if plan.get('use_reference') and track.get('ai_reference') and store.path(track['ai_reference']).is_file():
        return store.path(track['ai_reference']), track.get('ai_reference_style')
    if plan.get('anchor') and track.get('i2mv_assets', {}).get(plan['anchor']):
        source = store.path(track['i2mv_assets'][plan['anchor']])
        if source.is_file():
            return source, None
    return None


# 예전 명세에 남아 있는 '그림 입력' 화풍 문구 → 지금 문구('Reference style' 줄을 따름)
_OLD_LOOK = {'the same art style and medium as Image 1': 'medium', 'the same textures and rendering as Image 1': 'texture',
             'lighting in the spirit of Image 1': 'lighting', 'the same color palette as Image 1': 'palette'}


def restyle(spec, plan, style):
    """명세의 화풍 참고를 글로 맞춘다. 참고 그림은 생성 모델에 넘기지 않으므로(넘기면 인물·구도까지 복제됨)
    화풍만 'Reference style' 줄로 붙이고, 참고가 없으면 그 줄과 참고 문구를 계획의 화풍으로 되돌린다."""
    ai = _ai()
    now = ai.look(plan['style'], plan.get('focus', 'scene'), True)
    for old, key in _OLD_LOOK.items():
        spec = spec.replace(old, now[key])
    lines = [line for line in spec.splitlines()
             if not line.startswith(('Reference style', 'Input images:'))]
    if style:
        note = f'Reference style (copy only this style; add none of the reference picture\'s people, objects, place or composition): {style}'
        at = next((i for i, line in enumerate(lines) if line.startswith('Avoid:')), len(lines))
        lines.insert(at, note)
    else:   # 참고가 사라졌으면 화풍 줄을 계획의 화풍으로
        base = ai.look(plan['style'], plan.get('focus', 'scene'), False)
        for k in ('medium', 'texture', 'lighting', 'palette'):
            lines = [line.replace(now[k], base[k]) for line in lines]
    return '\n'.join(lines)


BASE_NOTE = ('첨부한 이미지(Image 1)는 이 컷의 기준 그림입니다. 이 그림을 바탕으로 고쳐 그립니다. '
             '주요 대상·구도·배치는 유지하고, 명세와 다른 부분만 명세에 맞게 바꿉니다.')


def revise_request(spec, feedback, base, filename):
    """사용자의 수정 요청(한국어)을 반영해 명세를 고친 뒤 그린다. base가 있으면 그 기준 그림을 바탕으로 고친다."""
    spec_file = _ai().prompt_spec_file(filename)
    return f"""음악 영상(i2MV) 장면 그림을 다시 그립니다. 코드 작업이 아니라 그림 생성 작업입니다.
{BASE_NOTE if base else ''}

사용자의 수정 요청(한국어): {feedback.strip()}

1단계 · 아래 명세에서 수정 요청에 해당하는 부분만 고쳐 영어로 현재 작업 폴더의 {spec_file} 파일에 저장합니다.
  요청과 관계없는 줄, 특히 Style/medium, Constraints, Avoid 줄은 그대로 둡니다.
2단계 · 고친 명세를 그대로 내장 image_gen 도구에 넣어 그림을 정확히 1장 생성합니다.
3단계 · 생성된 그림을 현재 작업 폴더에 {filename} 이름으로 복사합니다. 이 두 파일 말고는 만들거나 바꾸지 않습니다.
마지막 답에는 파일 이름만 씁니다.

--- 현재 명세 ---
{spec.strip()}"""


def claude_text(request, work, cancel):
    return _ai().ask_claude(request, work, cancel, timeout=300)


def claude_revise_spec(spec, feedback, work, cancel):
    """[ComfyUI] 수정 요청을 반영해 명세를 고친다(그림은 ComfyUI가 그림)."""
    answer = claude_text(f"""아래 이미지 생성 명세(영어)를 사용자의 수정 요청에 맞게 고쳐 주세요. 코드 작업이 아닙니다. 파일을 만들지 마세요.
요청과 관계없는 줄, 특히 Style, Frame, Negative 줄(예전 형식이면 Style/medium, Materials/textures, Constraints, Avoid 줄)은 그대로 둡니다.
한 줄에 '항목: 값' 형식을 유지하고, 고친 명세 전체만 출력합니다. 다른 말이나 코드 블록 표시는 쓰지 않습니다.

수정 요청(한국어): {feedback.strip()}

--- 현재 명세 ---
{spec.strip()}""", work, cancel)
    text = re.sub(r'^```\w*\n|\n```\s*$', '', answer.strip()).strip()
    if 'Subject:' not in text and 'Primary request:' not in text and 'Scene:' not in text:
        raise ValueError('Claude가 명세를 고치지 못했습니다. 수정 요청을 조금 바꿔 다시 시도해 주세요.')
    return text[:6000]


def claude_cut_fields(plan, cut, work, cancel, group=None):
    """[ComfyUI] 한글 설명만 있는 컷: Claude가 명세 항목을 영어로 채운다."""
    answer = claude_text(f"""뮤직비디오 장면 그림 한 장의 명세를 씁니다. 코드 작업이 아닙니다. 파일을 만들지 말고 JSON만 답하세요.
아래 한국어 장면 설명을 충실히 영어로 옮기고, 설명에 없는 인물·사물은 더하지 않습니다(반복 인물은 아래 생김새 그대로). 글자·자막·로고는 넣지 않습니다.
장면 설명: {cut['scene_ko'].strip()}
영상 전체가 공유하는 색감·빛의 톤(색과 빛만 맞춤, 인물·사물은 새로): {plan.get('tone_en') or '(없음)'}
{('이 컷의 이야기: '+cut['story_ko']) if cut.get('story_ko') else ''}
{('반복 인물(생김새는 이 영어 그대로 subject에 씀): '+'; '.join(c['name']+' = '+c['look_en'] for c in (plan.get('story') or {}).get('characters', []) if c.get('look_en'))) if (plan.get('story') or {}).get('characters') else ''}
{rules.writing_rule(group or plan.get('style_group') or rules.group_of(plan['style']))}

항목마다 정해진 길이로 자세히, 형태·재질·색·빛·위치처럼 눈에 보이는 것만 씁니다.
JSON 형식: {{"primary": "one vivid sentence, 20-35 words", "scene": "place, season, time of day, weather, atmosphere, 15-30 words",
"subject": "main subject with concrete visual attributes, 15-30 words",
"details": "foreground, midground and background elements and small textures, 20-40 words",
"composition": "framing, placement, negative space; lower part simple, 12-25 words",
"camera": "{rules.viewpoint_field(group or plan.get('style_group') or rules.group_of(plan['style']))}", "lighting": "light source, direction, quality, 10-20 words",
"palette": "4-6 specific colors", "mood": "emotional tone in 3-6 words"}}""", work, cancel)
    match = re.search(r'\{.*\}', answer or '', re.S)
    try:
        data = json.loads(match.group(0)) if match else {}
    except json.JSONDecodeError:
        data = {}
    if not data.get('primary'):
        raise ValueError('Claude가 장면 명세를 쓰지 못했습니다. 장면 설명을 조금 더 구체적으로 적어 주세요.')
    return {k: str(data.get(k, ''))[:400] for k in EN_FIELDS}


def desc_request(plan, cut, aspect, reference, filename):
    """명세 없이 한글 설명만 있는 컷(사용자가 추가한 컷): Codex가 명세를 쓰고 그린다."""
    ai = _ai()
    tone = plan.get('tone_ko') or plan.get('look_ko')
    description = cut['scene_ko'] + (f' (영상 전체 색감·빛의 톤: {tone})' if tone else '')
    return ai.build_codex_desc_request(description, plan['style'], aspect, reference, 0, 1, filename, plan.get('focus', 'scene'))


def place(track_id, slot_key, asset, camera):
    """그림을 그 컷의 가사 구간 장면으로 배치한다(점점 커지기는 전체 원본 → 1.25배(화면의 80%))."""
    live = store.STATE['tracks'][track_id]
    revision, slots = cue_slots(live)
    config = live.get('i2mv') or dict(revision=revision, scenes={}, fade_seconds=.6)
    if config.get('revision') != revision:
        raise ValueError('가사가 바뀌었습니다. 영상 설정 · i2MV에서 장면 구간을 동기화한 뒤 다시 해 주세요.')
    if slot_key not in {s['key'] for s in slots}:
        raise ValueError('이 컷의 시작 가사가 지금 가사에 없습니다. 장면 전환을 다시 추천받아 주세요.')
    config['scenes'][slot_key] = dict(asset=asset, start=dict(zoom=1, x=50, y=50), end=dict(zoom=ZOOM_END, x=50, y=50),
                                      effect=camera, framing_version=2)
    live['i2mv'] = config


def draw_cut(job_id, track_id, cut_id, feedback, work, cancel, auto=False, label='', at=.05, engine=None):
    """한 컷을 그려 i2MV 이미지로 등록하고 그 구간에 '검토 대기'로 배치한다."""
    ai = _ai()
    with store.LOCK:
        track = store.track(track_id)
        plan = track.get('i2mv_plan')
        cut = dict(find_cut(plan, cut_id))
        plan_id, aspect = plan['id'], profile(track, 'i2mv').aspect
        engine = engine or plan.get('engine', 'codex')
        revision, slots = cue_slots(track)
        # 다 그린 뒤 배치하지 못하는 일이 없게, 배치 조건(가사 동기화)을 그리기 전에 확인한다.
        if (track.get('i2mv') or {}).get('revision', revision) != revision:
            raise ValueError('가사가 바뀌었습니다. 영상 설정 · i2MV에서 장면 구간을 동기화한 뒤 다시 해 주세요.')
        if cut['start'] not in {s['key'] for s in slots}:
            raise ValueError('이 컷의 시작 가사가 지금 가사에 없습니다. 장면 전환을 다시 추천받아 주세요.')
        # store.track()은 복사본이므로 실제 상태에 '그리는 중'을 적고 저장해야 화면에 보인다.
        find_cut(store.STATE['tracks'][track_id]['i2mv_plan'], cut_id).update(status='generating', error='')
        store.save()
        style_source = reference_for(track, plan)
        # 컷의 기준 그림: 있으면 그 그림을 바탕으로 고쳐 그린다(새로 올린 그림 또는 승인 컷에서 가져온 그림)
        base = None
        if cut.get('base') and track.get('i2mv_assets', {}).get(cut['base']):
            source = store.path(track['i2mv_assets'][cut['base']])
            if source.is_file():
                base = work/('base'+source.suffix)
                shutil.copy2(source, base)
        # 등장 인물: 등록한 인물 그림을 함께 넘겨 얼굴·머리·옷을 맞춘다(자세·구도는 장면대로)
        people, names = cast.copies(cut.get('characters', []), work)
    name = ai.ENGINE_NAMES[engine]
    jobs.progress(job_id, at, f'[{name}] '+(label or '컷을 그리는 중'))
    filename = f'cut-{cut_id[:8]}-{store.uid()[:6]}.png'
    spec = fit_aspect((cut.get('spec') or '').strip(), aspect)
    fresh = None
    try:
        style = None
        if style_source:
            jobs.progress(job_id, at, f'[{name}] 참고 이미지의 화풍을 읽는 중')
            style = ai.reference_style(track_id, style_source[0], work, cancel, style_source[1])
        # 분류: 곡의 참고 이미지를 쓰면 참고 이미지의 분류(자동·사용자 지정), 아니면 계획 화풍의 분류
        group = ai.group_for(track_id, plan['style'], bool(plan.get('use_reference') and track.get('ai_reference')))
        if cut.get('spec_stale') and cut['scene_ko'].strip():
            jobs.progress(job_id, at, f'[{name}] 고친 장면 설명으로 Claude가 프롬프트를 다시 쓰는 중')
            fresh = claude_cut_fields(plan, cut, work, cancel, group)
            spec = cut_spec(plan, {'en': fresh}, aspect, style, group)
        elif (cut.get('en') or {}).get('primary') and not cut.get('spec_edited'):
            spec = cut_spec(plan, cut, aspect, style, group)       # 지금 규칙·화풍으로 다시 조립
        elif spec and not rules.is_rule_spec(spec):
            spec = restyle(spec, plan, style)                      # 직접 고친 예전 형식 명세
        if engine == 'comfy':
            if feedback.strip():
                if not spec:
                    raise ValueError('수정 요청은 명세가 있는 컷에만 쓸 수 있습니다. 먼저 이 컷을 한 번 그려 주세요.')
                jobs.progress(job_id, at, f'[{name}] Claude가 수정 요청을 명세에 반영하는 중')
                spec = claude_revise_spec(spec, feedback, work, cancel)
            elif not spec:
                if not cut['scene_ko'].strip():
                    raise ValueError('이 컷의 장면 설명을 먼저 적어 주세요.')
                jobs.progress(job_id, at, f'[{name}] Claude가 장면 설명으로 명세를 쓰는 중')
                spec = cut_spec(plan, {'en': claude_cut_fields(plan, cut, work, cancel, group)}, aspect, style, group)
            jobs.progress(job_id, at, f'[{name}] '+(label or '컷을 그리는 중'))
            comfy.require_running()
            if rules.is_rule_spec(spec):    # ①~⑤ 프롬프트 · ⑥ 네거티브(첨부 그림 번호·이름 포함)
                prompt, negative = rules.to_comfy(rules.attach(spec, bool(base), names))
            else:
                prompt, negative = ai.comfy_prompt(spec, style, group)
                prompt = cast.note(names, 2 if base else 1)+prompt
            width, height = comfy.SIZES[aspect]
            png = comfy.generate(prompt, width, height, ai.random.randint(1, 2**48), cancel, negative=negative,
                                 reference=base, edit=bool(base), characters=people)
            picture = work/filename
            picture.write_bytes(png)
        elif feedback.strip():
            if not spec:
                raise ValueError('수정 요청은 명세가 있는 컷에만 쓸 수 있습니다. 먼저 이 컷을 한 번 그려 주세요.')
            request = revise_request(spec, feedback, base, filename)
        elif spec:
            request = ai.build_codex_spec_request(rules.attach(spec, bool(base), names), None, filename)
            if base:
                request = BASE_NOTE+'\n'+request
        else:
            if not cut['scene_ko'].strip():
                raise ValueError('이 컷의 장면 설명을 먼저 적어 주세요.')
            request = desc_request(plan, cut, aspect, style, filename)
            if base:
                request = BASE_NOTE+'\n'+request
        if engine != 'comfy':
            if names:
                first = 2 if base else 1
                request = (f'첨부한 참고 그림(Image {first}~{first+len(names)-1}: {", ".join(n for n, _ in names)})은 이 장면에 나오는 사람·소품입니다. '
                           '사람은 얼굴·머리 모양·머리색·옷을, 소품은 모양·색·재질을 똑같이 하고, 자세·카메라 각도·구도·배경은 이 장면대로 그립니다. '
                           '참고 그림의 배경·글자·서 있는 자세는 따라 하지 않습니다.\n'+cast.note(names, first)+'\n'+request)
            picture = ai.ask_codex_image(request, work, filename, base, cancel, extra=people)
            spec_path = work/ai.prompt_spec_file(filename)
            used = spec_path.read_text(encoding='utf-8-sig', errors='replace').strip()[:6000] if spec_path.is_file() else spec
        else:
            used = spec
        uid = store.uid()
        dest = store.folder(track_id)/(uid+'.jpg')
        with Image.open(picture) as image:
            image.convert('RGB').save(dest, quality=94)
        picture.unlink(missing_ok=True)
    except Exception as error:
        with store.LOCK:
            live = store.STATE['tracks'].get(track_id, {}).get('i2mv_plan')
            if live and live['id'] == plan_id:
                target = next((c for c in live['cuts'] if c['id'] == cut_id), None)
                if target:
                    cancelled = isinstance(error, media.Cancelled)
                    target.update(status='review' if target.get('current') else 'planned' if cancelled else 'failed',
                                  error='' if cancelled else jobs.concise_error(error)[:300])
            store.save()
        raise
    with store.LOCK:
        live_track = store.STATE['tracks'][track_id]
        live_track.setdefault('i2mv_assets', {})[uid] = store.relative(dest)
        live = live_track.get('i2mv_plan')
        if not live or live['id'] != plan_id:   # 그리는 사이 계획을 새로 세웠으면 그림만 보관한다
            store.save()
            return
        target = next((c for c in live['cuts'] if c['id'] == cut_id), None)
        if not target:
            store.save()
            return
        target['takes'] = (target.get('takes', []) + [dict(asset=uid, spec=used, feedback=feedback.strip(), engine=engine,
                                                         base=cut.get('base') if base else None, characters=cut.get('characters', []) if people else [],
                                                         created=store.now())])[-MAX_TAKES:]
        try:
            place(track_id, target['start'], uid, target['camera'])
        except ValueError as error:   # 그리는 사이 가사가 바뀜: 그림은 기록에 남기고(나중에 골라 배치) 컷은 바꾸지 않는다
            target.update(status='review' if target.get('current') else 'failed', error=str(error)[:300])
            store.save()
            raise
        target.update(current=uid, status='review', error='', spec=used or target.get('spec', ''),
                      spec_edited=bool(feedback.strip()) or (target.get('spec_edited', False) and not fresh))
        if fresh and target.get('scene_ko') == cut['scene_ko']:   # 그리는 사이 설명을 또 고쳤으면 다음에 다시 쓴다
            target.update(en=fresh, spec_stale=False)
        if auto and not live.get('anchor'):
            live['anchor'] = uid       # 자동 모드: 처음 그린 컷을 기준으로 다음 컷의 화풍을 맞춘다
        store.save()


def generate(job_id, track, options, work, cancel):
    """컷을 1~3장 그린다. 수정 요청은 첫 장에서 명세에 반영하고, 나머지 장은 그 명세로 시드만 바꿔 그린다.
    그린 그림은 모두 컷의 그림 기록에 남아 눌러서 고를 수 있다(마지막 장이 지금 그림)."""
    count = max(1, min(3, int(options.get('count') or 1)))
    try:
        for index in range(count):
            if cancel.is_set():
                raise media.Cancelled()
            label = f'컷을 그리는 중 ({index+1}/{count}장)' if count > 1 else ''
            draw_cut(job_id, track['id'], options['cut'], options.get('feedback', '') if index == 0 else '', work, cancel,
                     label=label, at=.05+.9*index/count, engine=options.get('engine'))
        if count > 1:
            with store.LOCK:
                store.STATE['jobs'][job_id]['summary'] = f'{count}장을 그렸습니다. 그린 그림에서 눌러 골라 쓰세요.'
    finally:
        if (options.get('engine') or (track.get('i2mv_plan') or {}).get('engine')) == 'comfy':
            comfy.free()   # 영상 렌더·가사 정렬과 GPU를 나눠 쓰도록 모델을 내린다


def auto_generate(job_id, track, options, work, cancel):
    """아직 그림이 없는 컷을 순서대로 한 장씩 그린다. 한 컷이 끝나면 바로 저장되므로 멈춰도 이어서 할 수 있다."""
    plan = track.get('i2mv_plan') or {}
    todo = [c['id'] for c in plan.get('cuts', []) if not c.get('current') and c.get('status') != 'approved']
    if not todo:
        raise ValueError('그릴 컷이 없습니다. 모든 컷에 그림이 있습니다.')
    engine = options.get('engine') or plan.get('engine', 'codex')
    try:
        _auto_loop(job_id, track, todo, work, cancel, engine)
    finally:
        if engine == 'comfy':
            comfy.free()   # 자동 생성은 끝난 뒤 한 번만 내린다(컷마다 다시 올리지 않음)


def _auto_loop(job_id, track, todo, work, cancel, engine):
    failed = 0
    for index, cut_id in enumerate(todo):
        if cancel.is_set():
            raise media.Cancelled()
        try:
            draw_cut(job_id, track['id'], cut_id, '', work, cancel, auto=True, at=index/len(todo),
                     label=f'자동 생성 {index+1}/{len(todo)} · 컷을 그리는 중', engine=engine)
        except media.Cancelled:
            raise
        except Exception:   # 한 컷이 실패해도 다음 컷으로 넘어간다(실패한 컷은 다시 시도 가능)
            failed += 1
    if failed == len(todo):
        raise ValueError('모든 컷을 그리지 못했습니다. 컷의 오류 메시지를 확인해 주세요.')
    if failed:
        summary = f'{len(todo)-failed}컷 완료 · {failed}컷 실패(컷에서 다시 시도)'
        jobs.progress(job_id, 1, summary)
        with store.LOCK:
            store.STATE['jobs'][job_id]['summary'] = summary   # 작업 완료 뒤에도 이 요약을 남긴다


# ---------- 가사 편집에 맞춰 컷 위치 옮기기 ----------

def rekey_plan(track, srt, origins):
    plan = track.get('i2mv_plan')
    found = cue_moves(track, srt, origins) if plan else None
    if not found:
        return None
    revision, new, moves = found
    valid = {slot['key'] for slot in new}
    cuts = [dict(c, start=moves.get(c['start'], c['start'])) for c in plan['cuts']]
    return {**plan, 'cuts': cuts, 'revision': revision if all(c['start'] in valid for c in cuts) else plan['revision']}


# ---------- API ----------

class PlanRequest(BaseModel):
    concept: str = Field('', max_length=2000)
    style: str = Field('watercolor', max_length=40)
    focus: str = Field('scene', pattern='^(person|scene)$')   # 실사: 인물 중심 / 배경 중심
    use_reference: bool = True
    engine: str = Field('codex', pattern='^(codex|comfy)$')
    mode: str = Field('slide', pattern='^(slide|ai)$')   # 영상 방식: i2MV 슬라이드 / AI 영상(컷 3~7.5초)


class CutAdd(BaseModel):
    start: str = Field(pattern=r'^[a-f0-9]{24}$')
    scene_ko: str = Field('', max_length=500)


class CutEdit(BaseModel):
    scene_ko: str | None = Field(None, max_length=500)
    spec: str | None = Field(None, max_length=6000)
    camera: str | None = Field(None, pattern='^(zoom|none)$')
    rewrite: bool | None = None   # 장면 설명 '수정'을 누름: 다음 그리기 때 프롬프트를 새로 쓴다
    base: str | None = Field(None, pattern=r'^([a-f0-9]{32})?$')   # 컷의 기준 그림(i2MV 이미지). ''이면 해제
    characters: list[str] | None = Field(None, max_length=3)       # 이 컷의 등장 인물(등록한 인물 id)


class Draw(BaseModel):
    feedback: str = Field('', max_length=800)
    count: int = Field(1, ge=1, le=3)   # 한 번에 그릴 장 수(그린 그림에서 골라 씀)
    engine: str | None = Field(None, pattern='^(codex|comfy)$')   # 비우면 계획의 엔진


class Approve(BaseModel):
    approved: bool = True


class Take(BaseModel):
    asset: str = Field(pattern=r'^[a-f0-9]{32}$')


def editable(track_id):
    track = store.track(track_id)
    flow.require(track, 'video')
    if track.get('archived'):
        raise ValueError('보관된 곡입니다. 복원한 뒤 진행해 주세요.')
    if not track.get('i2mv_plan'):
        raise ValueError('먼저 AI 장면 전환을 추천받아 주세요.')
    return track


def engine_ready(engine):
    ai = _ai()
    if engine == 'comfy':
        if not ai.COMFY_ENABLED:
            raise ValueError('ComfyUI 생성이 꺼져 있습니다(SUNO_COMFY_IMAGE=0).')
        if not comfy.model_installed():
            raise ValueError(f'ComfyUI 워크플로의 모델 파일을 찾을 수 없습니다({comfy.WORKFLOW.name}).')
    elif not ai.codex_bin():
        raise ValueError('Codex CLI(codex)를 찾을 수 없습니다.')


@router.post('/api/tracks/{track_id}/i2mv/plan')
def plan_route(track_id: str, request: PlanRequest):
    track = store.track(track_id)
    flow.require(track, 'video')
    ai = _ai()
    request.style = ai.style_key(request.style)
    if not ai.claude_bin():
        raise ValueError('Claude CLI(claude)를 찾을 수 없습니다. 이 PC에 Claude Code가 설치되어 있어야 합니다.')
    if not cue_slots(track)[1]:
        raise ValueError('가사·자막 단계에서 SRT를 저장해야 장면 전환을 추천받을 수 있습니다.')
    return jobs.submit(track_id, 'i2mv_plan', request.model_dump())


@router.patch('/api/tracks/{track_id}/i2mv/plan')
def plan_settings(track_id: str, request: PlanRequest):
    """컨셉·화풍·참고 이미지 사용 여부만 바꾼다(다시 계획하지 않음). 화풍이 바뀌면 명세의 화풍 줄도 바뀐다."""
    with store.LOCK:
        editable(track_id)
        plan = store.STATE['tracks'][track_id]['i2mv_plan']
        style = _ai().style_key(request.style)
        style_ref = bool(request.use_reference and store.STATE['tracks'][track_id].get('ai_reference'))
        restyle = (style, request.focus, style_ref) != (plan['style'], plan.get('focus', 'scene'), plan.get('style_ref', False))
        plan.update(concept=request.concept, style=style, focus=request.focus, style_ref=style_ref,
                    use_reference=request.use_reference, engine=request.engine,
                    style_group=_ai().group_for(track_id, style, style_ref))
        if restyle:   # 화풍·촬영 중심·참고 이미지 사용이 바뀌면 컷 명세의 화풍 줄도 바꾼다
            for cut in plan['cuts']:
                if cut.get('en'):
                    if not cut.get('spec_edited'):
                        cut['spec'] = cut_spec(plan, cut, plan.get('aspect', '16:9'))
        store.save()
        return store.track(track_id)


@router.post('/api/tracks/{track_id}/i2mv/plan/reset')
def reset_plan(track_id: str):
    """장면 전환 추천을 지우고 처음(추천받기 전) 상태로 되돌린다. 추천이 배치한 장면도 구간에서 빼고,
    직접 넣은 장면과 그린 그림 파일은 그대로 둔다."""
    with store.LOCK:
        editable(track_id)
        if any(j['track_id'] == track_id and j['status'] in ('queued', 'running') and j['kind'].startswith('i2mv_')
               for j in store.STATE['jobs'].values()):
            raise ValueError('i2MV 작업이 진행 중입니다. 끝나거나 취소한 뒤 다시 시도해 주세요.')
        live = store.STATE['tracks'][track_id]
        plan = live.pop('i2mv_plan')
        drawn = {take['asset'] for cut in plan.get('cuts', []) for take in cut.get('takes', [])} | set(plan.get('prior_assets', []))
        scenes = (live.get('i2mv') or {}).get('scenes', {})
        for key in [k for k, scene in scenes.items() if scene.get('asset') in drawn]:
            del scenes[key]
        for key in ('i2mv_draft', 'i2mv_draft_signature', 'i2mv_draft_created'):
            live.pop(key, None)
        store.save()
        return store.track(track_id)


@router.post('/api/tracks/{track_id}/i2mv/plan/anchor/clear')
def clear_anchor(track_id: str):
    with store.LOCK:
        editable(track_id)
        store.STATE['tracks'][track_id]['i2mv_plan']['anchor'] = None
        store.save()
        return store.track(track_id)


@router.post('/api/tracks/{track_id}/i2mv/plan/cuts')
def add_cut(track_id: str, request: CutAdd):
    with store.LOCK:
        track = editable(track_id)
        _, slots = cue_slots(track)
        keys = [s['key'] for s in slots]
        if request.start not in keys:
            raise ValueError('지금 가사에 없는 구간입니다.')
        plan = store.STATE['tracks'][track_id]['i2mv_plan']
        if any(c['start'] == request.start for c in plan['cuts']):
            raise ValueError('이 구간에서는 이미 컷이 시작됩니다.')
        if len(plan['cuts']) >= MAX_CUTS:
            raise ValueError(f'컷은 최대 {MAX_CUTS}개까지 만들 수 있습니다.')
        plan['cuts'].append(new_cut(request.start, scene_ko=request.scene_ko.strip(), role_ko='직접 추가한 컷'))
        order = {key: i for i, key in enumerate(keys)}
        plan['cuts'].sort(key=lambda c: order.get(c['start'], len(keys)))
        store.save()
        return store.track(track_id)


@router.patch('/api/tracks/{track_id}/i2mv/plan/cuts/{cut_id}')
def edit_cut(track_id: str, cut_id: str, request: CutEdit):
    with store.LOCK:
        editable(track_id)
        live = store.STATE['tracks'][track_id]
        cut = find_cut(live['i2mv_plan'], cut_id)
        if request.scene_ko is not None:
            scene_ko = request.scene_ko.strip()
            if scene_ko != cut.get('scene_ko', '') and cut.get('spec'):
                cut['spec_stale'] = True   # 다음 그리기 때 고친 장면 설명으로 프롬프트(명세)를 다시 쓴다
            cut['scene_ko'] = scene_ko
        if request.spec is not None:
            cut['spec'] = request.spec.strip()
            cut['spec_stale'] = False      # 명세를 직접 고쳤으면 그대로 쓴다
            cut['spec_edited'] = True
        if request.rewrite:
            cut['spec_stale'] = True       # 내용 비교 없이 '수정'을 누른 것만으로 새로 쓴다
            cut['spec_edited'] = False
        if request.base is not None:
            if request.base and request.base not in live.get('i2mv_assets', {}):
                raise ValueError('이 곡에 등록된 그림만 기준 그림으로 쓸 수 있습니다.')
            cut['base'] = request.base or None
        if request.characters is not None:
            cut['characters'] = cast.check_ids(request.characters)
        if request.camera is not None:
            cut['camera'] = request.camera
            scene = (live.get('i2mv') or {}).get('scenes', {}).get(cut['start'])
            if scene and scene.get('asset') == cut.get('current'):
                scene['effect'] = request.camera
        store.save()
        return store.track(track_id)


@router.delete('/api/tracks/{track_id}/i2mv/plan/cuts/{cut_id}')
def delete_cut(track_id: str, cut_id: str):
    """컷을 지우면 앞 컷이 그 구간까지 이어진다. 배치했던 그림은 구간에서만 빠지고 파일은 남는다."""
    with store.LOCK:
        editable(track_id)
        live = store.STATE['tracks'][track_id]
        plan = live['i2mv_plan']
        cut = find_cut(plan, cut_id)
        if any(j['track_id'] == track_id and j['status'] in ('queued', 'running') and j['kind'].startswith('i2mv_')
               for j in store.STATE['jobs'].values()):
            raise ValueError('컷을 그리는 중에는 지울 수 없습니다. 작업이 끝난 뒤 다시 시도해 주세요.')
        plan['cuts'] = [c for c in plan['cuts'] if c['id'] != cut_id]
        scene = (live.get('i2mv') or {}).get('scenes', {}).get(cut['start'])
        if scene and scene.get('asset') in {t['asset'] for t in cut.get('takes', [])}:
            del live['i2mv']['scenes'][cut['start']]
        store.save()
        return store.track(track_id)


@router.post('/api/tracks/{track_id}/i2mv/plan/cuts/{cut_id}/generate')
def generate_route(track_id: str, cut_id: str, request: Draw):
    track = editable(track_id)
    find_cut(track['i2mv_plan'], cut_id)
    engine = _ai().check_engine(request.engine or _ai().active_engine())   # ComfyUI 가동 여부로 엔진이 정해진다
    engine_ready(engine)
    return jobs.submit(track_id, 'i2mv_cut', {'cut': cut_id, 'feedback': request.feedback, 'engine': engine, 'count': request.count})


@router.post('/api/tracks/{track_id}/i2mv/plan/auto')
def auto_route(track_id: str):
    track = editable(track_id)
    engine = _ai().active_engine()
    engine_ready(engine)
    if not any(not c.get('current') and c.get('status') != 'approved' for c in track['i2mv_plan']['cuts']):
        raise ValueError('그릴 컷이 없습니다. 모든 컷에 그림이 있습니다. 바꾸고 싶은 컷은 컷에서 다시 생성하세요.')
    return jobs.submit(track_id, 'i2mv_auto', {'engine': engine})


@router.post('/api/tracks/{track_id}/i2mv/plan/cuts/{cut_id}/approve')
def approve(track_id: str, cut_id: str, request: Approve):
    with store.LOCK:
        editable(track_id)
        plan = store.STATE['tracks'][track_id]['i2mv_plan']
        cut = find_cut(plan, cut_id)
        if request.approved:
            if not cut.get('current'):
                raise ValueError('승인할 그림이 없습니다. 먼저 이 컷을 그려 주세요.')
            cut['status'] = 'approved'
            if not plan.get('anchor'):
                plan['anchor'] = cut['current']   # 첫 승인 컷을 다음 컷들의 화풍 기준으로
        elif cut['status'] == 'approved':
            cut['status'] = 'review'
        store.save()
        return store.track(track_id)


@router.post('/api/tracks/{track_id}/i2mv/plan/approve-all')
def approve_all(track_id: str):
    """그림이 있는 '검토 대기' 컷을 한 번에 승인한다(그리는 중·그림 없는 컷은 그대로)."""
    with store.LOCK:
        editable(track_id)
        plan = store.STATE['tracks'][track_id]['i2mv_plan']
        ready = [c for c in plan['cuts'] if c['status'] == 'review' and c.get('current')]
        if not ready:
            raise ValueError('승인할 검토 대기 컷이 없습니다.')
        for cut in ready:
            cut['status'] = 'approved'
        if not plan.get('anchor'):
            plan['anchor'] = ready[0]['current']
        store.save()
        return store.track(track_id)


@router.post('/api/tracks/{track_id}/i2mv/plan/cuts/{cut_id}/take')
def choose_take(track_id: str, cut_id: str, request: Take):
    """이전에 그린 그림으로 되돌린다."""
    with store.LOCK:
        editable(track_id)
        plan = store.STATE['tracks'][track_id]['i2mv_plan']
        cut = find_cut(plan, cut_id)
        take = next((t for t in cut.get('takes', []) if t['asset'] == request.asset), None)
        if not take:
            raise ValueError('이 컷에서 그린 그림이 아닙니다.')
        same = take['asset'] == cut.get('current')
        scene = ((store.STATE['tracks'][track_id].get('i2mv') or {}).get('scenes') or {}).get(cut['start'])
        if same and scene and scene.get('asset') == take['asset']:   # 이미 배치된 그림: 승인 상태를 건드리지 않는다
            return store.track(track_id)
        place(track_id, cut['start'], take['asset'], cut['camera'])
        # 구간에서 빠졌던 같은 그림을 다시 놓을 때는 승인 상태를 그대로 둔다.
        cut.update(current=take['asset'], status=cut['status'] if same else 'review', spec=take.get('spec') or cut['spec'], error='')
        store.save()
        return store.track(track_id)


@router.post('/api/tracks/{track_id}/i2mv/draft')
def draft_route(track_id: str):
    """지금 장면 구성으로 곡 전체를 720p로 빠르게 인코딩해 돌려본다(최종 파일과 별개)."""
    track = store.track(track_id)
    flow.require(track, 'video')
    if not track.get('master'):
        raise ValueError('완성 음원이 필요합니다.')
    return jobs.submit(track_id, 'i2mv_draft', {'profile': 'i2mv'})

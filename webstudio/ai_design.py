"""쇼츠·플레이리스트·리릭 비디오 이미지를 i2MV 한 컷처럼 만든다.

적용할 곳(쇼츠 배경·플레이리스트 배경·앨범 커버·리릭 고정 배경)마다 '디자인' 하나를 둔다.
- 장면 설명(한글): 사용자가 원하는 무드·장면. 비워 두면 Claude가 가사를 읽고 제안한다.
- 프롬프트(영어 명세): '프롬프트 쓰기'로 Claude가 쓴다. 사용자가 직접 고칠 수 있다.
- 참고 이미지: 베이스(배경·구도 바탕 그림 1장) + 사람·소품(스튜디오 전체 목록에서 최대 4개).
그리기는 ai_image의 후보 방식을 그대로 쓴다(ComfyUI가 가동 중이면 ComfyUI, 아니면 Codex).
"""
from __future__ import annotations

import io
import json
import random
import re
import shutil
from typing import Literal

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import BaseModel, Field

from studio import media
from . import characters as cast, comfy, flow, jobs, store
from .image_tools import upload_image

router = APIRouter()
TARGETS = ('shorts_image', 'playlist_image', 'album_cover', 'lyric_background')
EN_FIELDS = ('primary', 'scene', 'subject', 'details', 'composition', 'camera', 'lighting', 'palette', 'mood')
USES = {'shorts_image': '세로 쇼츠 영상의 배경(아래쪽에 가사 자막이 올라감)',
        'playlist_image': '가로 플레이리스트 영상의 배경(제목·시각화가 올라감)',
        'album_cover': '정사각 앨범 커버(작은 썸네일로도 잘 읽혀야 함)',
        'lyric_background': '리릭 비디오의 고정 배경(앨범 커버와 가사가 위에 올라감)'}
BASE_NOTE = ('첨부한 이미지(Image 1)는 이 그림의 베이스(배경·구도 바탕 그림)입니다. 이 그림을 바탕으로 고쳐 그립니다. '
             '주요 대상·구도·배치는 유지하고, 명세와 다른 부분만 명세에 맞게 바꿉니다.')


def _ai():
    from . import ai_image
    return ai_image


def check_target(target):
    if target not in TARGETS:
        raise HTTPException(404, '이 이미지는 장면 설명으로 만들 수 없습니다.')


def design_of(track, target):
    return {**dict(scene_ko='', en={}, spec='', spec_edited=False, spec_stale=False, base=None, characters=[]),
            **(track.get('ai_designs') or {}).get(target, {})}


def _live(track_id, target):
    live = store.STATE['tracks'][track_id]
    designs = live.setdefault('ai_designs', {})
    designs[target] = design_of(live, target)
    return designs[target]


def aspect_of(track, target, kind=None):
    from .video_profiles import profile, LYRIC_KINDS
    if target == 'album_cover':
        return '1:1'
    # 고정 배경은 지금 고치는 칸(가로형이면 16:9)의 비율로 그린다
    return profile(track, kind if target == 'lyric_background' and kind in LYRIC_KINDS else _ai().TARGETS[target]).aspect


def build_spec(en, target, aspect, style, focus='scene', reference=None, group=None):
    """영어 명세(이미지_프롬프트_규칙): 화풍 → 비율·해상도 → 장면 → (첨부 그림) → 후보정 → 네거티브."""
    from . import prompt_rules as rules
    return rules.build(style, group or rules.group_of(style), aspect, en, '', reference if isinstance(reference, str) else None, focus)


def write_request(track, target, design, names, has_base, group='illust'):
    """Claude: 장면 설명(없으면 가사로 제안)을 영어 명세 항목으로."""
    ai = _ai()
    scene = design['scene_ko'].strip()
    who = ', '.join(f'{n}({"사람" if k == "person" else "소품"})' for n, k in names)
    if scene:
        task = f"""아래 한국어 장면 설명을 충실히 영어로 옮깁니다. 설명이 짧으면 구도·빛·질감처럼 그림에 도움이 되는 정도만 보태고,
설명에 없는 인물·사물·이야기는 더하지 않습니다.
장면 설명: {scene}"""
    else:
        task = f"""아래 가사를 읽고 감정, 계절, 장소, 시간대를 파악해 곡을 대표하는 장면 하나를 정합니다.
가사를 글자 그대로 그리기보다 분위기를 담고, 사람이 나오면 얼굴이 보이지 않는 뒷모습이나 작은 실루엣으로 둡니다.
정한 장면을 "scene_ko"에 한국어 2~3문장으로 자세히 적습니다(사용자가 읽고 고칠 설명입니다).
곡 제목(그림에는 넣지 않음): {track['name']}
가사:
{ai.lyric_text(track) or '(가사 없음 · 연주곡. 제목으로 분위기를 정하세요)'}"""
    from . import prompt_rules as rules
    return f"""음악 영상에 쓸 그림 한 장의 명세를 씁니다. 코드 작업이 아닙니다. 파일을 만들지 말고 JSON만 답하세요.
{rules.writing_rule(group)}
용도: {USES[target]}. 글자·제목·자막·로고는 넣지 않습니다(관련 단어도 쓰지 않음). 실존 인물·유명 캐릭터·작가 이름은 쓰지 않습니다.
{task}
{f'이 그림에 나오는 사람·소품(생김새는 첨부 그림으로 맞추므로 이름과 자리만 정함): {who}' if who else ''}
{'베이스 그림(배경·구도 바탕)을 따로 붙여 고쳐 그리므로, 구도는 크게 바꾸지 않는 방향으로 씁니다.' if has_base else ''}

항목마다 정해진 길이로 자세히, 형태·재질·색·빛·위치처럼 눈에 보이는 것만 씁니다.
JSON 형식: {{"scene_ko": "{'(설명을 주었으면 빈 문자열)' if scene else '한국어 장면 설명'}", "primary": "one vivid sentence, 20-35 words",
"scene": "place, season, time of day, weather, atmosphere, 15-30 words",
"subject": "main subject with concrete visual attributes, 15-30 words",
"details": "foreground, midground and background elements and small textures, 20-40 words",
"composition": "framing, placement, negative space, 12-25 words",
"camera": "{rules.viewpoint_field(group)}", "lighting": "light source, direction, quality, 10-20 words",
"palette": "4-6 specific colors", "mood": "emotional tone in 3-6 words"}}"""


def parse_fields(answer):
    match = re.search(r'\{.*\}', answer or '', re.S)
    try:
        data = json.loads(match.group(0)) if match else {}
    except json.JSONDecodeError:
        data = {}
    if not data.get('primary'):
        raise ValueError('Claude가 명세를 쓰지 못했습니다. 장면 설명을 조금 더 구체적으로 적어 다시 시도해 주세요.')
    return str(data.get('scene_ko', '')).strip()[:500], {k: str(data.get(k, ''))[:400] for k in EN_FIELDS}


def style_reference(job_id, track, options, work, cancel, at):
    """곡 전체 화풍 참고 이미지 → 화풍 글(없으면 None)."""
    ai = _ai()
    if options.get('use_reference', True) and track.get('ai_reference'):
        source = store.path(track['ai_reference'])
        if source.is_file():
            jobs.progress(job_id, at, '참고 이미지의 화풍을 읽는 중')
            return ai.reference_style(track['id'], source, work, cancel, track.get('ai_reference_style'))
    return None


def write_fields(job_id, track, target, design, work, cancel, at, group='illust'):
    names = [(c['name'], c.get('kind', 'person')) for c in map(cast.all_characters().get, design['characters']) if c]
    jobs.progress(job_id, at, 'Claude가 '+('장면 설명으로 프롬프트를 쓰는 중' if design['scene_ko'].strip() else '가사를 읽고 장면을 제안하는 중'))
    return parse_fields(_ai().ask_claude(write_request(track, target, design, names, bool(design.get('base')), group), work, cancel, timeout=300))


def save_fields(track_id, target, asked_scene, scene_ko, en, spec):
    with store.LOCK:
        live = _live(track_id, target)
        if live['scene_ko'].strip() != asked_scene:   # 쓰는 사이 설명을 또 고쳤으면 명세만 낡은 것으로 둔다
            live.update(en=en, spec=spec, spec_edited=False, spec_stale=True)
        else:
            live.update(scene_ko=live['scene_ko'] if asked_scene else scene_ko, en=en, spec=spec,
                        spec_edited=False, spec_stale=False)
        store.save()


def write_prompt(job_id, track, options, work, cancel):
    """'프롬프트 쓰기' 작업: 장면 설명(또는 가사)으로 영어 명세를 쓴다."""
    target = options['target']
    design = design_of(track, target)
    reference = style_reference(job_id, track, options, work, cancel, .05)
    group = _ai().group_for(track['id'], options['style'], bool(reference))
    scene_ko, en = write_fields(job_id, track, target, design, work, cancel, .2, group)
    spec = build_spec(en, target, aspect_of(track, target, options.get('kind')), options['style'], options.get('focus', 'scene'), reference, group)
    save_fields(track['id'], target, design['scene_ko'].strip(), scene_ko, en, spec)


def draw(job_id, track, options, work, cancel):
    """디자인대로 후보를 그린다. 수정 요청이 있으면 고른 후보의 명세를 고쳐 1장 그린다."""
    from . import prompt_rules as rules
    ai = _ai()
    target, style, focus = options['target'], options['style'], options.get('focus', 'scene')
    engine = options.get('engine', 'codex')
    name = ai.ENGINE_NAMES[engine]
    aspect = aspect_of(track, target, options.get('kind'))
    design = design_of(track, target)
    feedback = (options.get('feedback') or '').strip()
    base = None
    if design.get('base') and store.path(design['base']).is_file():
        source = store.path(design['base'])
        base = work/('base'+source.suffix)
        shutil.copy2(source, base)
    people, names = cast.copies(design['characters'], work)
    reference = style_reference(job_id, track, options, work, cancel, .02)
    group = ai.group_for(track['id'], style, bool(reference))
    count = 1 if feedback else options['count']
    if feedback:
        source = next((c for c in track.get('ai_images', []) if c['id'] == options.get('from_candidate')), None)
        spec = (source or {}).get('prompt') or design['spec']
        if not spec.strip():
            raise ValueError('수정 요청은 명세가 있는 그림에만 쓸 수 있습니다. 먼저 한 번 그려 주세요.')
        from .i2mv_plan import claude_revise_spec
        jobs.progress(job_id, .08, f'[{name}] Claude가 수정 요청을 명세에 반영하는 중')
        spec = claude_revise_spec(spec, feedback, work, cancel)
    elif design['spec'].strip() and (design['spec_edited'] or not design['en']) and not design['spec_stale']:
        spec = design['spec']                       # 사용자가 고친 명세는 그대로
    else:
        en = design['en']
        if design['spec_stale'] or not en:          # 설명을 고쳤거나 아직 프롬프트가 없으면 먼저 쓴다
            scene_ko, en = write_fields(job_id, track, target, design, work, cancel, .08, group)
            spec = build_spec(en, target, aspect, style, focus, reference, group)
            save_fields(track['id'], target, design['scene_ko'].strip(), scene_ko, en, spec)
        spec = build_spec(en, target, aspect, style, focus, reference, group)   # 지금 고른 화풍으로
    with store.LOCK:   # 다음 그리기·수정 요청은 이 명세에서 이어 간다
        live = _live(track['id'], target)
        if feedback:
            live.update(spec=spec, spec_edited=True, spec_stale=False)
        elif not live['spec_edited']:
            live['spec'] = spec
        store.save()
    summary = feedback and f'수정: {feedback}' or design['scene_ko'].strip()[:120] or '장면 설명으로 그림'
    first = 2 if base else 1
    created, errors = [], []
    try:
        if engine == 'comfy':
            comfy.require_running()
        for index in range(count):
            jobs.progress(job_id, .15+.8*index/count, f'[{name}] 그리는 중 ({index+1}/{count})')
            try:
                if engine == 'comfy':
                    if rules.is_rule_spec(spec):   # 규칙 명세: 첨부 그림 줄을 붙여 ①~⑤ 프롬프트와 ⑥ 네거티브로
                        prompt, negative = rules.to_comfy(rules.attach(spec, bool(base), names))
                    else:                          # 예전 형식(사용자가 고친 명세)
                        prompt, negative = ai.comfy_prompt(spec, reference, group)
                        prompt = cast.note(names, first)+prompt
                    width, height = comfy.SIZES[aspect]
                    seed = random.randint(1, 2**48)
                    png = comfy.generate(prompt, width, height, seed, cancel, negative=negative,
                                         reference=base, edit=bool(base), characters=people)
                    picture = io.BytesIO(png)
                else:
                    seed = None
                    filename = f'design-{index+1}.png'
                    request = ai.build_codex_spec_request(rules.attach(spec, bool(base), names), None, filename)
                    if names:
                        request = (f'첨부한 참고 그림(Image {first}~{first+len(names)-1}: {", ".join(n for n, _ in names)})은 이 그림에 나오는 사람·소품입니다. '
                                   '사람은 얼굴·머리 모양·머리색·옷을, 소품은 모양·색·재질을 똑같이 하고, 자세·카메라 각도·구도·배경은 명세대로 그립니다. '
                                   '참고 그림의 배경·글자·서 있는 자세는 따라 하지 않습니다.\n'+cast.note(names, first)+'\n'+request)
                    if base:
                        request = BASE_NOTE+'\n'+request
                    picture = ai.ask_codex_image(request, work, filename, base, cancel, extra=people)
                with Image.open(picture) as image:
                    rgb = image.convert('RGB')
                    output = work/f'design-{index+1}.jpg'
                    rgb.save(output, quality=94)
                    size = list(rgb.size)
            except media.Cancelled:
                raise
            except Exception as error:   # 한 장이 실패해도 나머지는 계속
                errors.append(str(error))
                continue
            created.append(dict(id=store.uid(), file=store.relative(output), target=target, style=style, prompt=spec,
                                summary=summary, mood='', seed=seed, size=size, engine=engine, design=True,
                                base=bool(base), characters=list(design['characters']), created=store.now()))
    finally:
        if engine == 'comfy':
            comfy.free()
    if not created and errors:
        raise ValueError(errors[0][:300])
    ai.save_candidates(track['id'], created)


# ---------- 화면에서 부르는 API ----------

class DesignEdit(BaseModel):
    scene_ko: str | None = Field(None, max_length=500)
    spec: str | None = Field(None, max_length=6000)
    characters: list[str] | None = None


class PromptRequest(BaseModel):
    style: str = Field('watercolor', max_length=40)
    focus: Literal['person', 'scene'] = 'scene'
    use_reference: bool = True
    kind: Literal['lyric', 'lyric_wide', 'lyric_short', 'i2mv'] | None = None   # 지금 고치는 영상 칸(고정 배경 비율)


def _editable(track_id, target):
    check_target(target)
    track = store.track(track_id)
    flow.require(track, 'video')
    return track


@router.patch('/api/tracks/{track_id}/ai-design/{target}')
def edit_design(track_id: str, target: str, request: DesignEdit):
    _editable(track_id, target)
    with store.LOCK:
        live = _live(track_id, target)
        if request.scene_ko is not None and request.scene_ko.strip() != live['scene_ko'].strip():
            live['scene_ko'] = request.scene_ko.strip()
            if live['spec'].strip() or live['en']:
                live['spec_stale'] = True    # 다음 그리기 때 이 설명으로 프롬프트를 새로 쓴다
        if request.spec is not None and request.spec.strip() != live['spec'].strip():
            live.update(spec=request.spec.strip(), spec_edited=bool(request.spec.strip()), spec_stale=False)
        if request.characters is not None:
            live['characters'] = cast.check_ids(request.characters)
        store.save()
    return store.track(track_id)


@router.post('/api/tracks/{track_id}/ai-design/{target}/base')
async def upload_base(track_id: str, target: str, file: UploadFile = File(...)):
    _editable(track_id, target)
    dest = await upload_image(file, store.folder(track_id), f'ai-base-{target}-{store.uid()[:8]}')
    with store.LOCK:
        live = _live(track_id, target)
        old = live.get('base')
        live['base'] = store.relative(dest)
        store.save()
    if old and old != live['base']:
        store.path(old).unlink(missing_ok=True)
    return store.track(track_id)


@router.delete('/api/tracks/{track_id}/ai-design/{target}/base')
def clear_base(track_id: str, target: str):
    _editable(track_id, target)
    with store.LOCK:
        live = _live(track_id, target)
        old, live['base'] = live.get('base'), None
        store.save()
    if old:
        store.path(old).unlink(missing_ok=True)
    return store.track(track_id)


@router.get('/api/tracks/{track_id}/ai-design/{target}/base')
def base_image(track_id: str, target: str):
    check_target(target)
    base = design_of(store.track(track_id), target).get('base')
    if not base or not store.path(base).is_file():
        raise HTTPException(404, '베이스 그림이 없습니다.')
    return FileResponse(store.path(base))


@router.post('/api/tracks/{track_id}/ai-design/{target}/prompt')
def prompt_route(track_id: str, target: str, request: PromptRequest):
    _editable(track_id, target)
    ai = _ai()
    if not ai.claude_bin():
        raise ValueError('프롬프트를 쓸 Claude CLI(claude)를 찾을 수 없습니다.')
    return jobs.submit(track_id, 'ai_prompt', dict(target=target, style=ai.style_key(request.style), focus=request.focus,
                                                   use_reference=request.use_reference, kind=request.kind))

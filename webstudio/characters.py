"""참고 이미지 등록: 사람·소품(스튜디오 전체에서 재사용). 베이스(배경·구도)는 컷의 기준 그림으로 따로 둔다.

인물 설정표(정면·측면·뒷모습 등)나 인물 사진을 등록해 두고, i2MV 컷마다 '등장 인물'로 고르면
그 컷을 그릴 때 인물 그림을 함께 넘겨 얼굴·머리·옷을 맞춘다(자세·각도·구도는 그 장면대로).
Qwen Image 2.1 시험(같은 지시·같은 시드)에서 설정표를 넣으면 같은 인물이 유지되고, 설정표의 글자·격자는 따라오지 않았다.
"""
from __future__ import annotations

import shutil

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import store
from .image_tools import upload_image

router = APIRouter()
MAX_CHARACTERS = 30
MAX_PER_CUT = 4
KINDS = {'person': '사람', 'prop': '소품'}


def folder():
    path = store.DATA/'characters'
    path.mkdir(parents=True, exist_ok=True)
    return path


def all_characters():
    with store.LOCK:
        return store.STATE.setdefault('characters', {})


def get(character_id):
    character = all_characters().get(character_id)
    if not character:
        raise ValueError('등록된 참고 이미지(사람·소품)를 찾을 수 없습니다.')
    return character


def image_path(character_id):
    return store.path(get(character_id)['file'])


def check_ids(ids):
    ids = list(dict.fromkeys(ids))
    if len(ids) > MAX_PER_CUT:
        raise ValueError(f'한 컷에는 사람·소품 참고 이미지를 {MAX_PER_CUT}개까지 넣을 수 있습니다.')
    for character_id in ids:
        get(character_id)
    return ids


@router.post('/api/characters')
async def add_character(name: str = Form(..., min_length=1, max_length=40), file: UploadFile = File(...),
                        kind: str = Form('person', pattern='^(person|prop)$')):
    name = name.strip()
    if not name:
        raise ValueError(KINDS[kind]+' 이름을 적어 주세요.')
    if len(all_characters()) >= MAX_CHARACTERS:
        raise ValueError(f'참고 이미지(사람·소품)는 {MAX_CHARACTERS}개까지 등록할 수 있습니다.')
    character_id = store.uid()
    dest = await upload_image(file, folder(), character_id)
    with store.LOCK:
        all_characters()[character_id] = dict(id=character_id, name=name, kind=kind, file=store.relative(dest), created=store.now())
        store.save()
        return all_characters()[character_id]


class Rename(BaseModel):
    name: str = Field(min_length=1, max_length=40)


@router.patch('/api/characters/{character_id}')
def rename(character_id: str, request: Rename):
    with store.LOCK:
        character = get(character_id)
        character['name'] = request.name.strip() or character['name']
        store.save()
        return character


@router.delete('/api/characters/{character_id}')
def remove(character_id: str):
    """인물을 지우면 그 인물을 고른 컷에서도 빠진다(이미 그린 그림은 그대로)."""
    with store.LOCK:
        character = get(character_id)
        del all_characters()[character_id]
        for track in store.STATE['tracks'].values():
            for cut in (track.get('i2mv_plan') or {}).get('cuts', []):
                if character_id in cut.get('characters', []):
                    cut['characters'] = [c for c in cut['characters'] if c != character_id]
        store.save()
    try:
        store.path(character['file']).unlink(missing_ok=True)
    except OSError:
        pass
    return {'ok': True}


@router.get('/api/characters/{character_id}/image')
def character_image(character_id: str):
    return FileResponse(image_path(character_id))


def copies(ids, work):
    """그리기용으로 작업 폴더에 복사한 그림들과 (이름, 종류)들."""
    files, names = [], []
    for character_id in ids:
        character = all_characters().get(character_id)
        if not character:
            continue
        source = store.path(character['file'])
        if source.is_file():
            target = work/f'character-{len(files)+1}{source.suffix.lower()}'
            shutil.copy2(source, target)
            files.append(target)
            names.append((character['name'], character.get('kind', 'person')))
    return files, names


def note(names, first_index=1):
    """사람·소품 그림을 함께 넘길 때 붙이는 지시(영어). 생김새는 같게, 자세·각도·구도·배경은 장면대로.
    names: [(이름, 'person'|'prop')]"""
    people = [(first_index+i, n) for i, (n, kind) in enumerate(names) if kind == 'person']
    props = [(first_index+i, n) for i, (n, kind) in enumerate(names) if kind != 'person']
    text = ''
    if people:
        images = ', '.join(f'Image {i} ({n})' for i, n in people)
        text += (f'Character reference: {images} show the same person(s) who appear in this scene. Keep exactly the same face, '
                 'hairstyle, hair color and outfit, but use this scene\'s pose, camera angle, framing, lighting and background; '
                 'do not copy the reference sheet\'s plain background, layout, labels or standing pose. ')
    if props:
        images = ', '.join(f'Image {i} ({n})' for i, n in props)
        text += (f'Prop reference: {images} show object(s) that appear in this scene. Keep the same shape, color, material and '
                 'details, but place them naturally in this scene\'s composition and lighting; do not copy the reference\'s background. ')
    return text

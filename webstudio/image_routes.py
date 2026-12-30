from typing import Literal
from fastapi import APIRouter, UploadFile, File, HTTPException
from fastapi.responses import FileResponse
import hashlib
from pydantic import BaseModel, Field
from PIL import Image
from . import store
from .image_tools import Framing, IMAGE_KINDS, crop_box, upload_image
from .i2mv import Scene, Timeline, cue_slots, validate_timeline

router=APIRouter()


def source_for(t,kind):
    return t.get('asset_originals',{}).get(kind) or t.get(kind) or (next((t[k] for k in ('playlist_image','shorts_image','image') if t.get(k)),None) if kind=='album_cover' else None)


@router.get('/api/tracks/{track_id}/image-frame/{kind}')
def frame_info(track_id:str,kind:str):
    if kind not in IMAGE_KINDS:raise HTTPException(404)
    t=store.track(track_id);source=source_for(t,kind)
    if not source:raise HTTPException(404,'이미지가 없습니다.')
    return {'source_version':hashlib.sha256(source.encode()).hexdigest(),'crop':t.get('asset_crops',{}).get(kind,{'ratio':'original','zoom':1,'x':50,'y':50})}


@router.get('/api/tracks/{track_id}/image-original/{kind}')
def original(track_id:str,kind:str):
    t=store.track(track_id)
    if kind not in IMAGE_KINDS:raise HTTPException(404)
    source=source_for(t,kind)
    if not source:raise HTTPException(404,'이미지가 없습니다.')
    return FileResponse(store.path(source))


class CropRequest(Framing):
    source_version:str=Field(pattern=r'^[a-f0-9]{64}$')
    kind:Literal['image','album_cover','shorts_image','playlist_image','lyric_background']
    ratio:Literal['original','1:1','16:9','9:16','9:11','4:3','3:4','6:4','4:6']='original'


@router.post('/api/tracks/{track_id}/image-crop')
def crop(track_id:str,value:CropRequest):
    t=store.track(track_id)
    source=source_for(t,value.kind)
    if not source:raise ValueError('이미지를 먼저 등록해 주세요.')
    if hashlib.sha256(source.encode()).hexdigest()!=value.source_version:
        raise ValueError('조정 중 원본 이미지가 변경되었습니다. 다시 열어 주세요.')
    dest=store.folder(track_id)/(store.uid()+'.jpg')
    with Image.open(store.path(source)) as raw:
        ratio=raw.width/raw.height if value.ratio=='original' else int(value.ratio.split(':')[0])/int(value.ratio.split(':')[1])
        box=crop_box(raw.size,ratio,value)
        width=max(2,min(3840,round(box[2]-box[0])));height=max(2,round(width/ratio))
        raw.transform((width,height),Image.Transform.EXTENT,box,Image.Resampling.BICUBIC).convert('RGB').save(dest,quality=95)
    with store.LOCK:
        live=store.STATE['tracks'][track_id]
        if source_for(live,value.kind)!=source:
            dest.unlink(missing_ok=True)
            raise ValueError('이미지가 변경되었습니다. 다시 열어 조정해 주세요.')
        live.setdefault('asset_originals',{})[value.kind]=source
        live.setdefault('asset_crops',{})[value.kind]=value.model_dump()
        live[value.kind]=store.relative(dest)
        store.save()
    return {'ok':True}


@router.get('/api/tracks/{track_id}/i2mv')
def timeline(track_id:str):
    t=store.track(track_id)
    revision,slots=cue_slots(t)
    config=Timeline(**t.get('i2mv',{'revision':revision,'scenes':{},'fade_seconds':.6})).model_dump()
    return {'revision':revision,'slots':slots,'config':config,
            'assets':{key:f'/api/tracks/{track_id}/i2mv/images/{key}' for key in t.get('i2mv_assets',{})}}


class TimelineSave(Timeline):
    # 화면이 마지막으로 받아 본 서버 장면들. 있으면 화면이 바꾼 구간만 반영하고,
    # 그사이 서버(AI 컷 그리기)가 배치한 구간은 지우지 않는다.
    base:dict[str,dict]|None=None


def merge_scenes(server,mine,base):
    """3-way 병합: 화면이 base에서 바꾸지 않은 구간은 서버 값을 따른다."""
    def norm(value):
        try:return Scene(**value).model_dump()
        except Exception:return {'invalid':True}
    base={key:norm(value) for key,value in base.items()}
    merged={}
    for key in set(server)|set(mine)|set(base):
        source=server if mine.get(key)==base.get(key) else mine
        if source.get(key) is not None:merged[key]=source[key]
    return merged


@router.put('/api/tracks/{track_id}/i2mv')
def save_timeline(track_id:str,value:TimelineSave):
    with store.LOCK:
        track=store.track(track_id)
        data=value.model_dump(exclude={'base'})
        if value.base is not None:
            data['scenes']=merge_scenes((track.get('i2mv') or {}).get('scenes',{}),data['scenes'],value.base)
        timeline=Timeline(**data)
        validate_timeline(track,timeline)
        store.update(track_id,i2mv=timeline.model_dump())
        return {'ok':True,'config':store.track(track_id)['i2mv']}


@router.post('/api/tracks/{track_id}/i2mv/images')
async def image_upload(track_id:str,file:UploadFile=File(...)):
    folder=store.folder(track_id);uid=store.uid()
    dest=await upload_image(file,folder,uid)
    with store.LOCK:
        store.STATE['tracks'][track_id].setdefault('i2mv_assets',{})[uid]=store.relative(dest)
        store.save()
    return {'asset':uid,'url':f'/api/tracks/{track_id}/i2mv/images/{uid}'}


@router.get('/api/tracks/{track_id}/i2mv/images/{asset}')
def scene_image(track_id:str,asset:str):
    path=store.track(track_id).get('i2mv_assets',{}).get(asset)
    if not path:raise HTTPException(404,'이미지가 없습니다.')
    return FileResponse(store.path(path))

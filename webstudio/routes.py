from typing import Literal
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from . import store, jobs, catalog, flow, streams
from .image_tools import thumbnail
from .video_profiles import VideoProfile, profile, provenance, canvas, KINDS, LYRIC_KINDS, FONT_NAMES
from .video_jobs import snapshot_item

router=APIRouter()


@router.get('/api/catalog')
def music_catalog():
    return catalog.public_catalog()


@router.get('/api/catalog/{track_id}/{kind}')
def catalog_media(track_id:str,kind:Literal['audio','cover'],size:Literal['full','thumb']='full'):
    track=store.track(track_id)
    if not catalog.is_public(track):
        raise HTTPException(404,'음원을 찾을 수 없습니다.')
    if kind=='audio':
        light=streams.ready(track)
        if light:
            return FileResponse(light)
        key=next((k for k in ('mp3','master','audition_source','source') if track.get(k)),None)
    else:
        key=next((k for k in ('album_cover','playlist_image','shorts_image','image') if track.get(k)),None)
    if not key or not store.path(track[key]).is_file():
        raise HTTPException(404,'파일이 없습니다.')
    if kind=='cover' and size=='thumb':
        return FileResponse(thumbnail(store.path(track[key]),store.DATA/'thumbs'),media_type='image/webp')
    return FileResponse(store.path(track[key]))


@router.post('/api/library/import-completed')
def import_completed():
    return catalog.submit_import()


@router.get('/api/library/completed')
def completed_inventory():
    return {'songs':[{'key':r['key'],'name':r['item']['name']} for r in catalog.legacy_completed()]}


@router.put('/api/tracks/{track_id}/video-profiles/{kind}')
def save_profile(track_id:str,kind:Literal['lyric','lyric_wide','lyric_short','i2mv'],value:VideoProfile):
    store.track(track_id)
    value=profile({'video_profiles':{kind:value.model_dump()}},kind)
    with store.LOCK:
        profiles=store.STATE['tracks'][track_id].setdefault('video_profiles',{})
        profiles[kind]=value.model_dump()
        store.save()
    return {'profile':value.model_dump(),'signature':provenance(store.track(track_id),kind)}


# 형식(세로형·가로형·하이라이트·i2MV)마다 따로 두는 기본값. 곡마다 다른 값(제목·부제 글자, 하이라이트 구간)은 넣지 않는다.
DEFAULT_SKIP=('title','subtitle','clip_start','clip_duration','clip_fade_in','clip_fade_out')


# 리릭에만 쓰는 칸(화면 가림 배치·커버). 다른 형식의 기본값에 들어가면 엉키므로 뺀다
LYRIC_ONLY=('lyric_layout','lyric_auto_layout','cover_x','cover_y','cover_scale','cover_ratio')


# platform: common(예전 형식별 기본값, video_defaults) 또는 플랫폼별 칸(video_presets[플랫폼][형식])
@router.put('/api/video-defaults/{kind}')
def save_video_defaults(kind:Literal['lyric','lyric_wide','lyric_short','i2mv'],value:VideoProfile,
                        platform:Literal['common','youtube','instagram','tiktok']='common'):
    data={k:v for k,v in value.model_dump().items() if k not in DEFAULT_SKIP}
    if platform!='common' and kind not in LYRIC_KINDS:
        data={k:v for k,v in data.items() if k not in LYRIC_ONLY}
    # 부제목이 있는 리릭 화면은 제목·부제 배치가 달라 따로 둔다
    slot=kind+'_subtitle' if kind in LYRIC_KINDS and value.subtitle.strip() else kind
    with store.LOCK:
        if platform=='common':
            store.STATE.setdefault('video_defaults',{})[slot]=data
        else:
            store.STATE.setdefault('video_presets',{}).setdefault(platform,{})[slot]=data
        store.save()
    return {'kind':slot,'platform':platform,'defaults':data}


class VideoRequest(BaseModel):
    profile:Literal['lyric','lyric_wide','lyric_short','i2mv']='lyric'
    preview:bool=False
    preview_at:float=Field(0,ge=0,le=899)


@router.post('/api/tracks/{track_id}/render')
def render_track(track_id:str,request:VideoRequest):
    track=store.track(track_id)
    item=snapshot_item(track,request.profile)
    return jobs.submit(track_id,'video_preview' if request.preview else 'video_export',
                       {**request.model_dump(),'video_items':[item]})


class PlaylistRequest(BaseModel):
    tracks:list[str]=Field(min_length=1,max_length=30)
    loops:int=Field(1,ge=1,le=100)
    fade_seconds:float=Field(1,ge=0,le=10)
    name:str=Field('내맘플리',min_length=1,max_length=100)
    kind:Literal['lyric_wide','lyric']='lyric_wide'   # 가로형끼리 또는 세로형끼리 이어 붙인다


@router.post('/api/playlists/render')
def render_playlist(request:PlaylistRequest):
    if len(set(request.tracks))!=len(request.tracks):
        raise ValueError('같은 음원은 한 번씩 선택하고 반복 횟수를 지정해 주세요.')
    tracks=[store.track(key) for key in request.tracks]
    if any(t.get('archived') for t in tracks):
        raise ValueError('보관된 곡은 플레이리스트에 넣을 수 없습니다. 복원 후 다시 선택해 주세요.')
    for t in tracks:
        if flow.stage_of(t) < flow.STEPS.index('export'):
            raise ValueError(f'‘{t["name"]}’은(는) 아직 영상 설정을 완료하지 않았습니다. 영상 설정까지 마친 곡만 넣어 주세요.')
        if not (t.get('video_profiles') or {}).get(request.kind):
            raise ValueError(f'‘{t["name"]}’은(는) {"세로형" if request.kind=="lyric" else "가로형"} 영상 설정을 저장하지 않았습니다.')
    # 곡마다 저장한 플레이리스트 설정의 해상도가 같아야 합친다(비율·크기가 섞이면 화면이 깨진다).
    sizes=[(t['name'],canvas(profile(t,request.kind))) for t in tracks]  # 이름이 같은 곡도 있으므로 목록으로 비교
    if len({size for _,size in sizes})>1:
        listed=', '.join(f'{name} {w}×{h}' for name,(w,h) in sizes)
        raise ValueError('해상도가 서로 다른 곡은 합칠 수 없습니다. 영상 설정에서 해상도를 맞춰 주세요. ('+listed+')')
    if sum(t.get('analysis',{}).get('duration',0) for t in tracks)*request.loops>12*3600:
        raise ValueError('한 파일은 최대 12시간까지 제작할 수 있습니다.')
    items=[snapshot_item(t,request.kind) for t in tracks]
    with store.LOCK:
        store.STATE['playlist_draft']=request.model_dump()
        store.save()
    return jobs.submit(tracks[0]['id'],'playlist_video',
                       {**request.model_dump(),'profile':request.kind,'video_items':items})


@router.get('/api/video-fonts')
def fonts():
    return {'fonts':FONT_NAMES,'used':used_fonts(store.STATE)}


# 사용한 이력이 있는 글꼴: 곡별 영상 설정·형식별 기본값·플랫폼 기본값에 들어 있는 글꼴 이름(많이 쓴 순)
def used_fonts(state):
    counts={}
    def add(profile):
        if isinstance(profile,dict):
            for key in ('font','title_font','subtitle_font'):
                name=profile.get(key)
                if isinstance(name,str) and name:
                    counts[name]=counts.get(name,0)+1
    with store.LOCK:
        tracks=state.get('tracks') or {}
        for track in (tracks.values() if isinstance(tracks,dict) else tracks):
            for value in (track.get('video_profiles') or {}).values():
                add(value)
        for value in (state.get('video_defaults') or {}).values():
            add(value)
        for slot in (state.get('video_presets') or {}).values():
            for value in (slot or {}).values():
                add(value)
    return [name for name,_ in sorted(counts.items(),key=lambda kv:(-kv[1],kv[0]))]


# 다른 기기의 미리보기용 글꼴 파일(목록에 있는 이름만). 이 PC 브라우저는 설치본을 그대로 쓴다
@router.get('/api/video-fonts/file')
def font_file(name:str):
    from .system_fonts import font_path
    path=font_path(name) if name in FONT_NAMES else None
    if not path:
        raise HTTPException(404,'이 글꼴 파일을 찾지 못했습니다.')
    return FileResponse(path,media_type='font/otf' if path.lower().endswith('.otf') else 'font/ttf')

"""Single-song image timelines; assignments follow stable lyric cue identities."""
import hashlib
import math
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from studio.subtitles import parse, validate
from .image_tools import Framing


class LegacyFraming(BaseModel):
    start:Framing
    end:Framing


class Scene(BaseModel):
    model_config=ConfigDict(extra='forbid')
    asset:str=Field(pattern=r'^[a-f0-9]{32}$')
    start:Framing=Field(default_factory=Framing)
    end:Framing=Field(default_factory=lambda:Framing(zoom=1.25))
    effect:Literal['none','zoom']='none'
    framing_version:Literal[1,2]=1
    legacy_framing:LegacyFraming|None=None

    @model_validator(mode='after')
    def full_image_zoom(self):
        if self.effect=='zoom':
            if self.framing_version==1:
                self.legacy_framing=self.legacy_framing or LegacyFraming(start=self.start.model_copy(),end=self.end.model_copy())
                # The old start editor raised end.zoom automatically while
                # leaving its position at the default center. Retain the box
                # the user actually positioned, along with the original pair.
                if (self.start.zoom>1 and self.end.zoom==self.start.zoom
                    and self.end.x==50 and self.end.y==50
                    and (self.start.x!=50 or self.start.y!=50)):
                    self.end=self.start.model_copy()
            self.start=Framing()
            self.framing_version=2
        return self


class Timeline(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    revision:str=Field(pattern=r'^[a-f0-9]{64}$')
    fade_seconds:float=Field(.6,ge=0,le=3)
    scenes:dict[str,Scene]=Field(default_factory=dict,max_length=500)


GAP_MIN=2.0   # 가사가 이만큼(초) 비면 간주 구간으로 따로 두어 장면을 넣을 수 있게 한다
# 다음 구간까지 7.5초가 넘는 가사·간주는 6초 안쪽의 '이어서' 구간(cont)으로 나눈다. AI 영상(LTX)은 한 컷이 7.5초를 넘을 수 없어
# 긴 가사 줄에서도 새 컷을 시작할 자리가 필요하다. 첫 조각은 원래 키를 그대로 써서 이미 배치한 장면이 유지된다.
SPLIT_OVER=7.5
SPLIT_PIECE=6.0


def is_lyric(slot):
    return not slot.get('gap') and not slot.get('cont')


def _split_long(slots,duration):
    out=[]
    for i,slot in enumerate(slots):
        nxt=slots[i+1]['start'] if i+1<len(slots) else max(duration,slot['end'])
        span=nxt-slot['start']
        if span<=SPLIT_OVER:
            out.append(slot);continue
        n=math.ceil(span/SPLIT_PIECE)
        step=span/n
        first=dict(slot)
        if slot.get('gap'):first['end']=slot['start']+step
        out.append(first)
        for k in range(1,n):
            start=slot['start']+k*step
            key=hashlib.sha256(f"{slot['key']}|{k}".encode()).hexdigest()[:24]
            out.append(dict(key=key,start=start,end=start+step,text='',cont=True,parent=slot['key'],part=k,
                            parent_gap=bool(slot.get('gap'))))
    return out


def cue_slots(track,gaps=True):
    """가사 구간들. gaps이면 가사 사이·앞·뒤로 GAP_MIN초 이상 빈 곳을 간주 구간(gap=True, text='')으로 끼워 넣는다.
    간주는 장면을 바꾸기 좋은 우선 구간이다(그 구간에 장면이 없으면 앞 장면이 이어진다)."""
    srt=track.get('srt','')
    revision=hashlib.sha256(srt.encode()).hexdigest()
    cues=parse(srt) if srt.strip() else []
    duration=track.get('analysis',{}).get('duration',900)
    if validate(cues,duration):
        raise ValueError('가사·자막 단계에서 SRT 타이밍을 확인해 주세요.')
    slots=[]
    def gap(start,end):
        if gaps and end-start>=GAP_MIN:
            key=hashlib.sha256(f'gap|{start:.3f}|{end:.3f}'.encode()).hexdigest()[:24]
            slots.append(dict(key=key,start=start,end=end,text='',gap=True))
    previous=0.0
    for cue in cues:
        gap(previous,cue.start)
        key=hashlib.sha256(f'{cue.start:.3f}|{cue.end:.3f}|{cue.text}'.encode()).hexdigest()[:24]
        slots.append(dict(key=key,start=cue.start,end=cue.end,text=cue.text))
        previous=max(previous,cue.end)
    if cues and track.get('analysis',{}).get('duration'):
        gap(previous,duration)
    return revision,_split_long(slots,duration)


def _gap_owners(slots):
    """간주 키 → 바로 앞 가사 번호(-1: 첫 가사 앞)."""
    owners,lyric={},-1
    for slot in slots:
        if slot.get('gap'):owners[slot['key']]=lyric
        elif is_lyric(slot):lyric+=1
    return owners


def cue_moves(track, srt, origins):
    """SRT를 고칠 때 옛 구절 키 → 새 구절 키. 옛 SRT가 잘못되어 있으면 None."""
    try:
        _, old = cue_slots(track)
    except ValueError:
        # An invalid legacy SRT can still be replaced with a valid one.
        return None
    revision, new = cue_slots({**track, 'srt': srt})
    old_lyrics = [s for s in old if is_lyric(s)]
    new_lyrics = [s for s in new if is_lyric(s)]
    if len(origins) != len(new_lyrics):
        raise ValueError('자막 구절 연결 정보를 확인해 주세요.')
    present = [index for index in origins if index is not None]
    if len(present) != len(set(present)) or any(index >= len(old_lyrics) for index in present):
        raise ValueError('자막 구절 연결 정보를 확인해 주세요.')
    moves = {old_lyrics[index]['key']: slot['key'] for index, slot in zip(origins, new_lyrics) if index is not None}
    # 간주는 '바로 앞 가사'를 따라 옮긴다(첫 가사 앞 간주는 그대로 첫 간주로).
    old_gaps = {lyric: key for key, lyric in _gap_owners(old).items()}
    for key, lyric in _gap_owners(new).items():
        source = -1 if lyric < 0 else origins[lyric]
        if source is not None and source in old_gaps:
            moves[old_gaps[source]] = key
    # '이어서' 구간은 부모 구간을 따라 같은 번째 조각으로 옮긴다
    new_keys = {s['key'] for s in new}
    for slot in old:
        if slot.get('cont') and slot['parent'] in moves:
            key = hashlib.sha256(f"{moves[slot['parent']]}|{slot['part']}".encode()).hexdigest()[:24]
            if key in new_keys:
                moves[slot['key']] = key
    return revision, new, moves


def rekey_timeline(track, srt, origins):
    """Keep scene assignments attached to their edited cues."""
    found = cue_moves(track, srt, origins)
    if not found:
        return None
    revision, new, moves = found
    config = track.get('i2mv')
    if not config:
        return None
    original = config['scenes']
    # Retain unmatched assignments for existing resync/recovery. Moved scenes take priority.
    scenes = {key: value for key, value in original.items() if key not in moves}
    scenes.update({new_key: original[key] for key, new_key in moves.items() if key in original})
    valid = {slot['key'] for slot in new}
    return {**config, 'scenes': scenes, 'revision': revision if set(scenes) <= valid else config['revision']}


def validate_timeline(track,value):
    revision,slots=cue_slots(track)
    if value.revision!=revision:
        raise ValueError('가사가 변경되었습니다. 장면 구간을 동기화한 뒤 다시 저장해 주세요.')
    allowed={s['key'] for s in slots}
    if not set(value.scenes)<=allowed:
        raise ValueError('현재 가사에 없는 장면 구간입니다.')
    assets=track.get('i2mv_assets',{})
    if any(s.asset not in assets for s in value.scenes.values()):
        raise ValueError('이 곡에 등록한 이미지만 사용할 수 있습니다.')
    return slots


def scene_plan(track,config,fps=30):
    value=Timeline(**config)
    slots=validate_timeline(track,value)
    total=max(1,round(track['analysis']['duration']*fps))
    points={}
    for slot in slots:
        if slot['key'] in value.scenes:
            frame=round(slot['start']*fps)
            if frame<total:points[frame]=value.scenes[slot['key']].model_dump()
    fallback=track.get('album_cover') or track.get('image') or track.get('playlist_image')
    if 0 not in points:
        if fallback:points[0]=dict(asset=None,start=Framing().model_dump(),end=Framing().model_dump(),effect='none')
        elif points:points[0]=dict(points[min(points)],effect='none',full_image=True)
        else:raise ValueError('앨범 커버 또는 가사 구간 이미지를 먼저 등록해 주세요.')
    order=sorted(points)
    return [dict(**points[start],frame=start,frames=(order[i+1] if i+1<len(order) else total)-start)
            for i,start in enumerate(order)]

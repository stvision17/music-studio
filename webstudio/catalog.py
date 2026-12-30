"""Listener-facing catalog and idempotent migration from the desktop registry."""
import copy
import json
import shutil
import threading
from pathlib import Path
from dataclasses import asdict
from studio.audio import measure
from studio.media import decode, Cancelled
from studio.project import file_hash
from studio.subtitles import parse, timestamp
from . import flow, store, streams
from .dsp import Tune, analyze, recommend, signature
from .video_profiles import from_legacy


def lyric_style(track):
    """홈페이지 폰 화면용: 곡의 리릭 영상 설정(9:16). 가로(16:9)로 저장한 곡은 Instagram 기본값으로 그린다."""
    from .lyric_layout import layout
    from .video_profiles import profile
    p = profile(track, 'lyric')
    if p.aspect != '9:16':
        p = profile({**track, 'video_profiles': {}, 'legacy_video_settings': {}}, 'lyric')
    style = p.model_dump()
    style['layout'] = layout(p.aspect, p.lyric_layout)
    legacy = (track.get('legacy_video_settings') or {}).get('lyric') or {}
    style['legacy'] = {s: {k: legacy[s][k] for k in ('color','bold','outline','outline_color','shadow_size','shadow_color') if k in legacy[s]}
                       for s in ('title','subtitle') if isinstance(legacy.get(s), dict)}
    return style


def is_public(track):
    """홈페이지에 나오는 곡: '작업 완료'까지 마쳤고, 숨기거나 보관하지 않은 곡."""
    return track.get('visible',True) and not track.get('archived') and flow.stage_of(track)==flow.LAST


def public_catalog():
    songs = []
    for track in store.snapshot()['tracks'].values():
        if not is_public(track):
            continue
        cover = next((key for key in ('album_cover','playlist_image','shorts_image','image') if track.get(key)),None)
        audio = 'master' if track.get('master') else 'source'
        prefix = '/api/catalog/'+track['id']
        light = streams.ready(track)
        songs.append(dict(id=track['id'],name=track['name'],duration=track['analysis']['duration'],
                          created=track.get('published_at') or track['created'],finished=bool(track.get('master')),
                          audio=prefix+'/audio'+(f'?v={light.stem}' if light else ''),cover=prefix+'/cover?size=thumb&v='+track[cover].replace('\\','/')+'&t='+str(int(store.path(track[cover]).stat().st_mtime)) if cover and store.path(track[cover]).is_file() else None,
                          description=track.get('description',''),lyrics=track.get('lyrics',''),
                          cues=[[c.start,c.end,c.text] for c in parse(track['srt'])] if (track.get('srt') or '').strip() else [],
                          style=lyric_style(track),
                          format='MASTER' if track.get('master') else 'ORIGINAL'))
    songs.sort(key=lambda s:s['created'],reverse=True)
    return {'songs':songs,'artist':'내맘플리','lab':"hoon's music studio"}


def legacy_completed():
    result=[]
    if not store.LEGACY.is_dir():
        return result
    for manifest in store.LEGACY.glob('*/project.json'):
        data=json.loads(manifest.read_text(encoding='utf-8-sig'))
        deleted=set(data.get('deleted_track_ids',[]))
        seen=set()
        for item in data.get('tracks',[])+data.get('archived_tracks',[]):
            if item.get('id') in seen or item.get('id') in deleted or not item.get('master_confirmed'):
                continue
            seen.add(item.get('id'))
            def safe(value):
                path=(manifest.parent/value).resolve() if value else None
                return path if path and path.is_relative_to(manifest.parent.resolve()) and path.is_file() else None
            source, master=safe(item.get('audio')),safe(item.get('master'))
            if not source or not master:
                continue
            key=manifest.parent.relative_to(store.LEGACY).as_posix()+':'+item['id']
            result.append(dict(key=key,item=item,source=source,master=master,root=manifest.parent,
                               old_key=source.relative_to(store.LEGACY).as_posix(),project=data))
    return result


def migrate_completed(progress=lambda p,m:None,cancel=None):
    records=legacy_completed()
    added,updated,skipped=[],[],[]
    for index,record in enumerate(records):
        if cancel and cancel.is_set():
            raise Cancelled()
        item=record['item']
        progress(index/max(1,len(records)),item['name']+' · 완성곡 가져오기')
        existing=next((t for t in store.snapshot()['tracks'].values()
                       if t.get('legacy_completed_key')==record['key'] or t.get('legacy_key')==record['old_key']),None)
        if existing and existing.get('legacy_completed_key')==record['key']:
            skipped.append(existing['id'])
            continue
        track_id=existing['id'] if existing else store.uid()
        folder=store.DATA/'tracks'/track_id
        folder.mkdir(parents=True,exist_ok=True)
        def copy_asset(value,label):
            path=(record['root']/value).resolve() if value else None
            if not path or not path.is_relative_to(record['root'].resolve()) or not path.is_file():
                return None
            destination=folder/(label+path.suffix.lower())
            shutil.copy2(path,destination)
            return store.relative(destination)
        source=existing['source'] if existing else copy_asset(item['audio'],'original')
        master=copy_asset(item['master'],'desktop-master')
        metrics=existing.get('analysis') if existing else None
        metrics=metrics or analyze(store.path(source),cancel)
        suggested,reasons=recommend(metrics)
        report=copy.deepcopy(item.get('confirmed_report') or {})
        if not report.get('after') or report['after'].get('lufs') is None:
            report['after']=measure(decode(store.path(master),cancel=cancel))
        report['target_lufs']=report.get('target_lufs') or report.get('loudness_calibration',{}).get('target_lufs') or report['after']['lufs']
        report['imported']=True
        report['note']='데스크톱에서 확정한 완성본을 재처리 없이 가져왔습니다.'
        cues=item.get('cues') or []
        srt='\n\n'.join(f"{i+1}\n{timestamp(c['start'])} --> {timestamp(c['end'])}\n{c['text']}" for i,c in enumerate(cues))
        profiles={kind:from_legacy(item.get('video_profiles',{}).get(kind,{}),kind) for kind in ('shorts','playlist')}
        values=dict(id=track_id,name=item['name'],source=source,created=item.get('registered_at') or store.now(),
                    updated=store.now(),status='ready',analysis=metrics,suggested=suggested,reasons=reasons,
                    settings=Tune().model_dump(),lyrics=item.get('lyrics',''),srt=srt,master=master,master_report=report,
                    master_signature=signature(Tune().model_dump()),outputs=[],video_profiles=profiles,
                    legacy_video_settings={k:v.get('settings',{}) for k,v in item.get('video_profiles',{}).items()},
                    legacy_completed_key=record['key'],legacy_key=record['old_key'],visible=True,
                    legacy_origin={'project':record['root'].name,'track_id':item['id'],'master_sha256':file_hash(store.path(master))})
        for kind in ('shorts','playlist'):
            asset=copy_asset(item.get('video_profiles',{}).get(kind,{}).get('image'),kind+'-image')
            if asset:
                values[kind+'_image']=asset
        values['album_cover']=values.get('playlist_image') or values.get('shorts_image') or copy_asset(item.get('image'),'cover')
        values['image']=values['album_cover']
        with store.LOCK:
            existing=copy.deepcopy(store.STATE['tracks'].get(track_id))
            if existing:
                # Re-read while committing so edits made during audio analysis survive.
                merged={**values,**existing,'legacy_completed_key':record['key'],'legacy_origin':values['legacy_origin']}
                for key in ('master','master_report','master_signature','album_cover','image','shorts_image','playlist_image','video_profiles','legacy_video_settings','srt','lyrics'):
                    if not merged.get(key) and values.get(key):
                        merged[key]=values[key]
                values=merged
                updated.append(track_id)
            else:
                added.append(track_id)
            values.setdefault('outputs',[]).append(dict(id=store.uid(),file=master,kind='wav',signature=values['master_signature'],
                                                        created=values['created'],report=report))
            store.STATE['tracks'][track_id]=values
            store.save()
        progress((index+1)/max(1,len(records)),item['name']+' · 등록 완료')
    return dict(added=added,updated=updated,skipped=skipped,total=len(records))


def submit_import():
    from . import jobs
    with store.LOCK:
        if any(j['kind']=='catalog_import' and j['status'] in ('queued','running') for j in store.STATE['jobs'].values()):
            raise ValueError('완성곡 가져오기가 이미 진행 중입니다.')
        job_id=store.uid()
        event=threading.Event()
        jobs.CANCEL[job_id]=event
        job=dict(id=job_id,track_id='catalog',name='기존 완성곡 등록',kind='catalog_import',status='queued',progress=0,message='보관함 확인 중',created=store.now())
        store.STATE['jobs'][job_id]=job
        store.save()
    def run():
        try:
            with store.LOCK:
                job['status']='running'
            result=migrate_completed(lambda p,m:jobs.progress(job_id,p,m),event)
            with store.LOCK:
                job.update(status='done',progress=1,message=f"{len(result['added'])}곡 추가 · {len(result['updated'])}곡 보완 · {len(result['skipped'])}곡 이미 등록",result=result,finished=store.now())
            streams.refresh()
        except Exception as error:
            with store.LOCK:
                job.update(status='cancelled' if isinstance(error,Cancelled) else 'failed',message=str(error) or '취소되었습니다.',finished=store.now())
        finally:
            jobs.CANCEL.pop(job_id,None)
            store.save()
    jobs.POOL.submit(run)
    return dict(job)

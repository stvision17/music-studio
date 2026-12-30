"""Build immutable video requests and relay cancellation/progress to the worker."""
import json
import hashlib
import sys
import threading
from . import store
from .video_profiles import profile, provenance, LYRIC_KINDS
from .lyric_layout import LAYOUT_VERSION
from studio import media


def snapshot_item(track, kind, override=None):
    if not track.get('master'):
        raise ValueError(track['name']+': 완성 음원이 필요합니다. 마스터링하거나 완성곡을 가져오세요.')
    if kind == 'lyric_short' and not (track.get('video_profiles') or {}).get('lyric_short'):
        raise ValueError('하이라이트 가사 구간을 가사·자막에서 먼저 태그하세요.')
    p = override or profile(track,kind).model_dump()
    def asset(key):
        return str(store.path(track[key])) if track.get(key) else None
    item=dict(id=track['id'],name=track['name'],audio=asset('master'),duration=track['analysis']['duration'],
                srt=track.get('srt',''),profile=p,cover=asset('album_cover') or asset('image'),
                background_image=asset(kind+'_image') or asset('image'),lyric_background=asset('lyric_background'),
                legacy_settings=track.get('legacy_video_settings',{}).get(kind,{}),
                signature=provenance(track,kind,p))
    if kind=='i2mv':
        from .i2mv import cue_slots,scene_plan
        config=track.get('i2mv') or dict(revision=cue_slots(track)[0],scenes={},fade_seconds=.6)
        scenes=scene_plan(track,config)
        fallback=asset('album_cover') or asset('image') or asset('playlist_image')
        for scene in scenes:
            scene['image']=str(store.path(track['i2mv_assets'][scene['asset']])) if scene['asset'] else fallback
        item.update(scenes=scenes,scene_fade=config.get('fade_seconds',.6))
    return item


def process(job_id, track, kind, options, work, cancel):
    from .jobs import progress, add_output
    profile_kind = options.get('profile','lyric')
    preview = kind == 'video_preview'
    draft = kind == 'i2mv_draft'   # i2MV 돌려보기: 곡 전체를 720p로 빠르게. 최종 파일·이력과 별개
    if draft:
        items = [snapshot_item(track,'i2mv',{**profile(track,'i2mv').model_dump(),'resolution':'hd'})]
        items[0]['signature'] = provenance(track,'i2mv')
    else:
        items = options.get('video_items') or [snapshot_item(track,profile_kind)]
    output = work/(('preview-' if preview else 'draft-' if draft else '')+profile_kind+'.mp4')
    payload = dict(items=items,profile=profile_kind,output=str(output),cancel_file=str(work/'cancel.signal'),
                   progress_file=str(work/'progress.txt'),preview=preview,preview_at=options.get('preview_at',0),
                   playlist=kind=='playlist_video',loops=options.get('loops',1),fade_seconds=options.get('fade_seconds',0),
                   name=options.get('name') or track['name'])
    request = work/'render-job.json'
    request.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf-8')
    progress(job_id,.01,'미리보기 렌더링 중' if preview else 'i2MV 돌려보기 · 720p 인코딩 중' if draft else '영상·가사·음원 제작 중')
    done = threading.Event()
    def relay():
        last = -1
        while not done.wait(.3):
            if cancel.is_set():
                (work/'cancel.signal').touch()
            try:
                value = float((work/'progress.txt').read_text())
                if value != last:
                    progress(job_id,value)
                    last = value
            except (OSError,ValueError):
                pass
    watcher=threading.Thread(target=relay,daemon=True)
    watcher.start()
    try:
        # -X utf8: 작업자 오류 문구(한국어)를 UTF-8로 내보내야 서버에서 깨지지 않는다.
        media.run([sys.executable,'-X','utf8','-m','webstudio.render_worker',str(request)],cwd=store.ROOT)
    except Exception:
        if cancel.is_set():
            raise media.Cancelled()
        raise
    finally:
        done.set()
        watcher.join(2)
    if cancel.is_set():
        raise media.Cancelled()
    report = json.loads(output.with_suffix('.report.json').read_text(encoding='utf-8'))
    report.update(profile=profile_kind,settings=items[0]['profile'],tracks=[i['id'] for i in items],name=payload['name'])
    if profile_kind in LYRIC_KINDS:
        report['layout'] = LAYOUT_VERSION
    # Publication is the terminal commit: a cancellation that arrives later must
    # not turn a downloadable completed output into a cancelled job.
    with store.LOCK:
        if cancel.is_set():
            raise media.Cancelled()
        if draft:
            store.update(track['id'],i2mv_draft=store.relative(output),i2mv_draft_signature=items[0]['signature'],
                         i2mv_draft_created=store.now())
        elif preview:
            store.update(track['id'],**{'video_preview_'+profile_kind:store.relative(output.with_suffix('.jpg')),
                                        'video_preview_signature_'+profile_kind:items[0]['signature']})
        else:
            sig = (hashlib.sha256(json.dumps([items,options.get('loops'),options.get('fade_seconds')],sort_keys=True).encode()).hexdigest()[:20]
                   if kind=='playlist_video' else items[0]['signature'])
            report['combined_playlist'] = kind=='playlist_video'
            report['master'] = store.relative(items[0]['audio'])   # 어느 완성본의 소리인지(server.audio_changed)
            add_output(track['id'],output,'mp4',sig,report)
            for suffix, label in (('.chapters.txt','chapters'),('.srt','srt')):
                if output.with_suffix(suffix).is_file():
                    add_output(track['id'],output.with_suffix(suffix),label,sig,report)
            # Keep completed older versions in history if the user edited during rendering.
            if kind!='playlist_video' and provenance(store.track(track['id']),profile_kind) == items[0]['signature']:
                store.update(track['id'],**{'video_'+profile_kind:store.relative(output),
                                            'video_signature_'+profile_kind:items[0]['signature']})
        store.STATE['jobs'][job_id]['published']=True
        store.save()

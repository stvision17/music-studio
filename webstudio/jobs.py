from __future__ import annotations

import copy
import json
import re
import shutil
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

from studio import media
from studio.audio import measure
from studio.finishing import prepare_cleanup
from studio.loudness import match_loudness
from studio.reference import prepare_reference, reference_library
from studio.subtitles import align_lyrics, parse, validate, write_srt
from . import bitwize_engine, bitwize_genre, bitwize_listen, flow, store, streams
from .dsp import Tune, analyze, recommend, signature, tune_audio, tune_source
from .mastering_engines import phaselimiter, vocal_chain

POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix='studio')
# AI 영상(LTX·RTX)은 몇 시간 걸릴 수 있어 별도의 줄에서 하나씩 돈다. 그동안 마스터링 같은 다른 작업은 막히지 않는다.
VIDEO_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix='aimv')
CANCEL = {}


PROGRESS_SAVE_SECONDS = 5.0
_last_progress_save = 0.0


def progress(job_id, value, message=None):
    """진행률은 메모리에서 바로 갱신하고(화면은 메모리 상태를 읽음), 파일 저장은 몇 초에 한 번만 한다.
    작업 시작·완료·실패 시점은 submit/execute에서 즉시 저장한다."""
    global _last_progress_save
    with store.LOCK:
        job = store.STATE['jobs'][job_id]
        job['progress'] = round(max(0, min(1, value)), 3)
        if message:
            job['message'] = message
        now = time.monotonic()
        if now - _last_progress_save >= PROGRESS_SAVE_SECONDS:
            store.save()
            _last_progress_save = now


_ERROR_LINE = re.compile(r'^\s*(?:[\w.]+\.)?(\w*(?:Error|Exception|Cancelled))\s*:\s*(.+?)\s*$')


def concise_error(text):
    """하위 프로세스 트레이스백에서 마지막 오류 한 줄만 남긴다. 사용자에게는 원인 문장만 보여 준다."""
    text = str(text or '').strip()
    if 'Traceback (most recent call last)' not in text:
        return text[-1200:] or '알 수 없는 오류가 발생했습니다.'
    for line in reversed(text.splitlines()):
        match = _ERROR_LINE.match(line)
        if match:
            kind, message = match.groups()
            return message if kind in ('ValueError', 'ComfyError') else f'처리 중 오류가 발생했습니다 ({kind}: {message})'[:600]
    return '처리 중 오류가 발생했습니다. 서버 로그를 확인해 주세요.'


def submit(track_id, kind, options=None):
    options = options or {}
    current = store.track(track_id)
    if current.get('archived'):
        raise ValueError('보관된 곡입니다. 음원 보관함에서 복원한 뒤 작업해 주세요.')
    # 작업 순서 강제: 해당 단계가 열려 있어야 한다.
    # (마스터링은 음원 보관함의 '자동 완성'이 어느 단계에서든 쓰므로 막지 않는다.)
    needed = {'align': 'lyrics', 'video_preview': 'video', 'ai_image': 'video', 'ai_prompt': 'video', 'video_export': 'export', 'mp3': 'export',
              'video': 'export', 'playlist_video': 'export', 'i2mv_plan': 'video', 'i2mv_cut': 'video',
              'i2mv_auto': 'video', 'i2mv_draft': 'video', 'aimv_prompt': 'video', 'aimv_gen': 'video',
              'aimv_sr': 'video', 'aimv_prepare': 'video'}.get(kind)
    if needed:
        flow.require(current, needed)
    with store.LOCK:
        active = [j for j in store.STATE['jobs'].values() if j['status'] in ('queued', 'running')]
        if len(active) >= 30:
            raise ValueError('대기 작업이 많습니다. 완료 후 다시 시도해 주세요.')
        video = kind.startswith('aimv_')
        # AI 영상 작업은 같은 곡의 다른 AI 영상 작업하고만 겹치지 않으면 된다(곡의 aimv 정보만 바꿈)
        if any(j['track_id'] == track_id and j['kind'].startswith('aimv_') == video for j in active):
            raise ValueError('이 음원의 AI 영상 작업이 이미 진행 중입니다.' if video else '이 음원의 작업이 이미 진행 중입니다.')
        if kind in ('master', 'preview', 'cleanup') and options.get('settings'):
            current['settings'] = Tune(**options['settings']).model_dump()
            store.STATE['tracks'][track_id]['settings'] = current['settings']
        job_id = store.uid()
        event = threading.Event()
        CANCEL[job_id] = event
        job = dict(id=job_id, track_id=track_id, name=current['name'], kind=kind,
                   status='queued', progress=0, message='차례를 기다리고 있습니다.', created=store.now())
        store.STATE['jobs'][job_id] = job
        store.save()
        (VIDEO_POOL if video else POOL).submit(execute, job_id, current, kind, copy.deepcopy(options), event)
        return dict(job)


def execute(job_id, track, kind, options, cancel):
    with store.LOCK:
        if store.STATE['jobs'][job_id]['status'] != 'queued':   # 차례가 오기 전에 취소된 작업
            CANCEL.pop(job_id, None)
            return
        store.STATE['jobs'][job_id]['status'] = 'running'
    work = store.folder(track['id']) / 'renders' / job_id
    work.mkdir(parents=True, exist_ok=True)
    try:
        if cancel.is_set():
            raise media.Cancelled()
        if kind == 'analyze':
            progress(job_id, .1, '파형 · 음량 · 주파수 밸런스 분석 중')
            metrics = analyze(store.path(track['source']), cancel)
            audition = store.folder(track['id'])/f"{store.path(track['source']).stem}-listen.wav"   # 음원을 바꾸면 이름도 바뀌어 앞 소리가 나오지 않는다
            media.ffmpeg(['-i', str(store.path(track['source'])), '-vn', '-ar', '48000', '-ac', '2',
                          '-c:a', 'pcm_s24le', str(audition)], cancel=cancel)
            suggested, reasons = engine_aware(*recommend(metrics, *reference_curve(track['settings'], track)), track['settings'])
            adopt_premastered(track['id'], metrics)   # 분석보다 먼저: 화면이 '완성본 없는 분석된 곡'을 보는 순간이 없게
            store.update(track['id'], analysis=metrics, suggested=suggested, reasons=reasons, status='ready',
                         audition_source=store.relative(audition))
        elif kind == 'cleanup':
            mode=track['settings']['cleanup']
            if mode=='off':
                raise ValueError('Deshimmer 강도를 먼저 선택해 주세요.')
            cleaned,report=prepare_cleanup(store.path(track['source']),mode,store.folder(track['id'])/'cleanup-cache',
                cancel=cancel,progress=lambda p:progress(job_id,p,'Deshimmer · AI 고역 노이즈 정리 중'))
            store.update(track['id'],cleaned=store.relative(cleaned),cleanup_report=report,cleanup_rendered_mode=mode,
                         residual=store.relative(cleaned.with_name(cleaned.stem+'-removed.wav')))
            progress(job_id, .97, '정리본 주파수 분석 중')
            source_metrics(store.track(track['id']), {'source': 'cleaned'})   # 튜닝 그래프·자동 튜닝이 정리본을 보도록
        elif kind in ('preview', 'master'):
            render_audio(job_id, track, kind, options, work, cancel)
        elif kind in ('bitwize_analyze', 'bitwize'):
            render_bitwize(job_id, track, kind, options, work, cancel)
        elif kind == 'tuner':
            from . import tuner
            tuner.render(job_id, track, options, work, cancel)
        elif kind == 'mp3':
            if not track.get('master'):
                raise ValueError('먼저 마스터링을 완료해 주세요.')
            progress(job_id, .2, 'MP3 320 kbps 저장 · 인코딩 후 피크 검사')
            result = work / 'master.mp3'
            # 완성본에서 잰 음량에 맞춘다(가져온 곡은 목표값이 실제 음량과 다를 수 있다)
            loudness = (track['master_report'].get('after') or {}).get('lufs')
            report = match_loudness(store.path(track['master']), result,
                                   track['master_report']['target_lufs'] if loudness is None else loudness,
                                   codec=['-c:a', 'libmp3lame', '-b:a', '320k'], cancel=cancel,
                                   progress=lambda p: progress(job_id, .2+p*.75))
            progress(job_id, .96, 'MP3에 곡 제목·아티스트·앨범 커버 넣는 중')
            tag_mp3(track, result, cancel)
            add_output(track['id'], result, 'mp3', track.get('master_signature'), report)
            store.update(track['id'], mp3=store.relative(result))
        elif kind == 'align':
            model_dir = Path(__import__('os').environ.get('SUNO_MODEL_DIR', str(store.ROOT/'models')))
            language = options.get('language', 'auto')
            if language == 'auto':
                language = 'ja' if re.search(r'[\u3040-\u30ff]', options['lyrics']) else 'ko' if re.search(r'[\uac00-\ud7af]', options['lyrics']) else 'en'
            cues, report = align_lyrics(store.path(track.get('master') or track['source']), options['lyrics'],
                                       model_dir, progress=lambda p: progress(job_id, p, '가사를 음원에 맞춰 자동 배치 중'), cancel=cancel, language=language)
            report['language'] = language
            text = '\n\n'.join(f'{i+1}\n{__import__("studio.subtitles", fromlist=["timestamp"]).timestamp(c.start)} --> '
                               f'{__import__("studio.subtitles", fromlist=["timestamp"]).timestamp(c.end)}\n{c.text}' for i, c in enumerate(cues))
            with store.LOCK:   # 바꾸기 직전 자막을 한 벌 남긴다('이전 자막으로')
                before = store.track(track['id']).get('srt') or ''
                store.update(track['id'], srt=text, lyrics=options['lyrics'], alignment=report,
                             srt_previous=before if before.strip() else None)
        elif kind == 'video':
            render_video(job_id, track, options, work, cancel)
        elif kind == 'ai_prompt':
            from .ai_design import write_prompt
            write_prompt(job_id, track, options, work, cancel)
        elif kind == 'ai_image':
            from .ai_image import process as ai_process
            ai_process(job_id, track, options, work, cancel)
        elif kind in ('i2mv_plan', 'i2mv_cut', 'i2mv_auto'):
            from . import i2mv_plan
            {'i2mv_plan': i2mv_plan.make_plan, 'i2mv_cut': i2mv_plan.generate,
             'i2mv_auto': i2mv_plan.auto_generate}[kind](job_id, track, options, work, cancel)
        elif kind.startswith('aimv_'):
            from . import aimv
            aimv.process(job_id, track, kind, options, work, cancel)
        elif kind in ('video_export','video_preview','playlist_video','i2mv_draft'):
            from .video_jobs import process
            process(job_id,track,kind,options,work,cancel)
        else:
            raise ValueError('지원하지 않는 작업입니다.')
        with store.LOCK:
            job = store.STATE['jobs'][job_id]
            # 작업이 남긴 요약(예: 자동 생성 'N컷 완료 · M컷 실패')이 있으면 그대로 보여 준다.
            job.update(status='done', progress=1, message=job.pop('summary', None) or '완료되었습니다.', finished=store.now())
        if kind in ('master', 'tuner', 'analyze'):   # 완성본이 생기는 작업(분석은 마스터링을 끝내고 올린 음원)
            streams.refresh()
    except Exception as error:
        cancelled = isinstance(error, media.Cancelled)
        if kind in WORK_KINDS:
            # 실패·취소한 bitwize·튜너 작업 폴더는 쓸 일이 없다. 상태를 바꾸기 전에 지워서, 끝난 것으로 보일 때는 이미 정리돼 있게 한다.
            drop_job_folder(track['id'], job_id)
        with store.LOCK:
            store.STATE['jobs'][job_id].update(status='cancelled' if cancelled else 'failed',
                message='작업을 취소했습니다.' if cancelled else concise_error(error), finished=store.now())
        if not cancelled:
            traceback.print_exc()
        if kind == 'analyze':
            store.update(track['id'], status='error')
    finally:
        CANCEL.pop(job_id, None)
        store.save()


_REFERENCE_CURVES = {}


def reference_curve(settings, track):
    """자동 튜닝의 기준: 마스터링에서 고른 기준곡(없으면 Universal)의 분석값과 이름. 기준곡이 없으면 (None, None)."""
    tune = Tune(**settings)
    if tune.reference == 'custom' and track.get('reference_file'):
        path, name = store.path(track['reference_file']), '내 기준 음원'
    else:
        refs = {item['name']: item['path'] for item in reference_library()}
        name = tune.reference if tune.reference in refs else 'Universal'
        if name not in refs:
            return None, None
        path, name = refs[name], f'기준곡 {name}'
    try:
        key = (str(path), Path(path).stat().st_mtime_ns)
        if key not in _REFERENCE_CURVES:
            metrics = analyze(path)
            _REFERENCE_CURVES[key] = {k: metrics[k] for k in ('spectrum', 'lufs')}
        return _REFERENCE_CURVES[key], name
    except Exception:
        return None, None


def source_metrics(track, settings):
    """튜닝할 소리의 분석값과 종류. 정리본은 한 번 분석해 track['cleaned_analysis']에 둔다(파일이 바뀌면 다시)."""
    use, _ = tune_source({**track.get('settings', {}), **(settings or {})}, track)
    if use == 'original' or not track.get('cleaned'):
        return track['analysis'], 'original'
    cached = track.get('cleaned_analysis')
    if cached and cached.get('file') == track['cleaned']:
        return cached, 'cleaned'
    metrics = analyze(store.path(track['cleaned']))
    metrics = {k: metrics[k] for k in ('spectrum', 'lufs', 'bands', 'correlation', 'true_peak_db', 'peak_db', 'duration')}
    metrics['file'] = track['cleaned']
    store.update(track['id'], cleaned_analysis=metrics)
    return metrics, 'cleaned'


def engine_aware(suggested, reasons, settings):
    """자동 튜닝을 마스터링 방식에 맞춘다: 마스터링이 대신하는 칸은 두 번 처리하지 않는다."""
    style = Tune(**settings).style
    if style == 'vocal':
        for key in ('mud', 'presence'):
            suggested[key] = 0.0
        reasons = [r for r in reasons if not r.startswith(('탁한 느낌', '보컬 선명도'))]
        reasons.insert(len(reasons) - 1, "‘보컬 또렷하게’ 마스터링이 탁함 정리와 보컬 선명도를 대신하므로 두 칸은 그대로 둡니다.")
    elif style == 'reference':
        reasons.insert(len(reasons) - 1, "‘기준곡처럼’은 마스터링에서 음색을 기준곡에 다시 맞추므로, 여기 EQ는 결과에 거의 남지 않습니다.")
    elif style == 'auto':
        reasons.insert(len(reasons) - 1, "‘자동’ 마스터링이 압축과 음색 균형을 스스로 잡으므로, EQ는 방향만 조금 남습니다.")
    return suggested, reasons


def recommend_for(track_id, settings=None):
    """자동 튜닝: 고른 소리를 기준곡과 비교해 추천값·이유를 저장하고 곡을 돌려준다."""
    track = store.track(track_id)
    if not track.get('analysis'):
        raise ValueError('음원 분석이 끝난 뒤에 자동 튜닝을 적용해 주세요.')
    settings = {**track['settings'], **(settings or {})}
    metrics, used = source_metrics(track, settings)
    suggested, reasons = engine_aware(*recommend(metrics, *reference_curve(settings, track)), settings)
    reasons.insert(0, '정리본을 분석했습니다.' if used == 'cleaned' else '원본을 분석했습니다.')
    store.update(track_id, suggested=suggested, reasons=reasons)
    return store.track(track_id)


MP3_ARTIST = 'hoons'


def tag_mp3(track, mp3, cancel=None):
    """MP3에 곡 제목·아티스트를 넣고, 앨범 커버가 있으면 앨범 아트(ID3 APIC)로 넣는다. 음원은 다시 인코딩하지 않는다."""
    cover = store.path(track['album_cover']) if track.get('album_cover') else None
    tagged = mp3.with_name(mp3.stem+'.tagged.mp3')
    args = ['-i', str(mp3)]
    if cover and cover.is_file():
        # 플레이어마다 잘 보이게 JPEG, 긴 변 최대 1400px로 넣는다
        args += ['-i', str(cover), '-map', '0:a', '-map', '1:v', '-c:v', 'mjpeg', '-q:v', '2',
                 '-vf', "scale='min(1400,iw)':'min(1400,ih)':force_original_aspect_ratio=decrease",
                 '-disposition:v', 'attached_pic', '-metadata:s:v', 'title=Album cover', '-metadata:s:v', 'comment=Cover (front)']
    else:
        args += ['-map', '0:a']
    args += ['-c:a', 'copy', '-id3v2_version', '3', '-metadata', f"title={track['name']}",
             '-metadata', f'artist={MP3_ARTIST}', str(tagged)]
    media.ffmpeg(args, cancel=cancel)
    tagged.replace(mp3)


def adopt_premastered(track_id, metrics):
    """오토튠·마스터링을 끝내고 올린 음원이면, 올린 파일을 재처리 없이 완성본으로 쓰고 가사·자막 단계를 연다.
    이미 다른 완성본이 있으면(다시 분석한 경우 등) 건드리지 않는다."""
    with store.LOCK:
        track = store.STATE['tracks'].get(track_id)
        if not track or not track.get('premastered') or track.get('master'):
            return
        after = {k: metrics.get(k) for k in ('lufs', 'true_peak_db', 'duration')}
        report = dict(after=after, target_lufs=metrics.get('lufs'), imported=True, engine='external',
                      note='오토튠·마스터링을 마친 음원을 재처리 없이 완성본으로 썼습니다.')
        track.update(master=track['source'], master_engine='external', master_report=report, mp3=None, video=None,
                     bitwize_settings=None, bitwize_candidate=None)
        track['master_signature'] = signature(track['settings'], track.get('reference_file'), track)
        track['stage'] = max(int(track.get('stage') or 0), flow.STEPS.index('lyrics'))
        store.save()


def add_output(track_id, path, kind, sig, report=None):
    with store.LOCK:
        outputs = store.STATE['tracks'][track_id].setdefault('outputs', [])
        outputs.append(dict(id=store.uid(), file=store.relative(path), kind=kind, signature=sig,
                            created=store.now(), report=report or {}))
        store.save()


def render_audio(job_id, track, kind, options, work, cancel):
    tune = Tune(**options.get('settings', track['settings']))
    settings = tune.model_dump()
    # 이 결과는 일반 완성본이므로 bitwize 완성본 지문이 아니라 튜닝 지문을 쓴다
    sig = signature(settings, track.get('reference_file'), {**track, 'master_engine': None})
    source = store.path(track['source'])
    use, mode = tune_source(settings, track)
    metrics = track.get('analysis') or analyze(source, cancel)
    if metrics['lufs'] is None:
        raise ValueError('무음은 마스터링할 수 없습니다. 다른 음원을 선택해 주세요.')
    progress(job_id, .04, '마스터링 전 사운드 정리')
    if use == 'cleaned':
        if mode == 'off':
            raise ValueError('정리본으로 튜닝하려면 Deshimmer 강도를 고르거나 정리본을 먼저 만들어 주세요.')
        # 정리본은 원본·강도별로 저장해 두므로, 이미 만든 정리본이면 그 파일을 그대로 쓴다
        source, cleanup_report = prepare_cleanup(source, mode, store.folder(track['id'])/'cleanup-cache', cancel=cancel,
                                    progress=lambda p: progress(job_id, .04+p*.22, '고역 노이즈 정리 중'))
        residual = source.with_name(source.stem+'-removed.wav')
        if residual.exists():
            store.update(track['id'], residual=store.relative(residual),cleaned=store.relative(source),
                         cleanup_report=cleanup_report,cleanup_rendered_mode=mode)
    tuned = work / 'tuned.wav'
    tune_audio(source, tuned, tune, metrics['duration'], cancel)
    progress(job_id, .3, '주파수 필터 · EQ · 다이내믹 처리 완료')
    if kind == 'preview':
        stats = measure(media.decode(tuned, cancel=cancel))
        preview = work/'preview.wav'
        # Preview never clips on browser playback; preserve a report of this attenuation.
        gain = min(0, -.5-stats['true_peak_db'])
        media.ffmpeg(['-i', str(tuned), '-af', f'volume={gain}dB', '-c:a', 'pcm_s24le', str(preview)], cancel=cancel)
        after = measure(media.decode(preview, cancel=cancel))
        store.update(track['id'], preview=store.relative(preview), preview_signature=sig, preview_metrics=after)
        return
    mastered_input = tuned
    if tune.style == 'reference':
        refs = {item['name']: item['path'] for item in reference_library()}
        if tune.reference == 'custom' and track.get('reference_file'):
            ref = store.path(track['reference_file'])
        elif tune.reference in refs:
            ref = refs[tune.reference]
        else:
            raise ValueError('기준 음원을 등록하거나 내장 기준을 선택해 주세요.')
        mastered_input, _ = prepare_reference(tuned, ref, work/'reference', cancel=cancel,
                                             progress=lambda p: progress(job_id, .32+p*.35, '기준 음원과 음색 매칭 중'))
    elif tune.style == 'auto':
        mastered_input = work/'auto.wav'
        progress(job_id, .32, '자동 마스터링 · 곡을 분석해 균형과 음량을 맞추는 중')
        phaselimiter(tuned, mastered_input, tune.target, work, cancel)
    else:
        mastered_input = work/'vocal.wav'
        progress(job_id, .32, '보컬 또렷하게 · 탁함·치찰음 정리 → 압축 → 리미터')
        vocal_chain(tuned, mastered_input, tune.target, work, cancel)
    result = work/'master.wav'
    progress(job_id, .68, '최종 음량 · True Peak 보정 및 출력 검증')
    report = match_loudness(mastered_input, result, tune.target, codec=['-c:a', 'pcm_s24le'], cancel=cancel,
                           progress=lambda p: progress(job_id, .68+p*.3))
    report.update(before={k: metrics[k] for k in ('lufs', 'true_peak_db', 'duration')}, settings=settings,
                  note='True Peak는 4배 오버샘플링 추정값입니다.')
    report_file = work/'report.json'
    report_file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    add_output(track['id'], result, 'wav', sig, report)
    with store.LOCK:
        before = store.track(track['id'])
        previous, old_master = before.get('bitwize_candidate'), before.get('master')
        # 우리 방식으로 다시 완성하면 bitwize 후보는 비교 대상이 아니므로 지우고, 완성본 표시도 일반으로 되돌린다.
        store.update(track['id'], master=store.relative(result), master_signature=sig, master_report=report,
                     report_file=store.relative(report_file), mp3=None, video=None,
                     master_engine=None, bitwize_settings=None, bitwize_candidate=None)
    # 통과해서 완성본이 된 후보 폴더는 이전 완성본으로 출력 목록에 남으므로 지우지 않는다.
    drop_candidate_folder(track['id'], previous, keep=old_master)


def bitwize_target(genre):
    """장르 프리셋의 target_lufs, 없으면 -14."""
    value = bitwize_genre.target_lufs(genre)
    return -14.0 if value is None else value


def bitwize_options(genre, target, style_prompt):
    """bitwize 작업 옵션을 시작할 때 확정한다: 장르(없으면 스타일 문구에서), 목표 음량, 스타일 문구."""
    style_prompt = style_prompt or ''
    genre = genre or bitwize_genre.pick_genre(style_prompt)['genre']
    if genre not in bitwize_genre.genres():
        raise ValueError(f'bitwize에 없는 장르입니다: {genre}')
    target = bitwize_target(genre) if target is None else float(target)
    return {'genre': genre, 'target': target, 'style_prompt': style_prompt}


WORK_KINDS = ('bitwize_analyze', 'bitwize', 'tuner')   # 작업 폴더에 큰 임시 파일을 두는 작업


def drop_candidate_folder(track_id, candidate, keep=None):
    """이전 후보의 작업 폴더(renders/<job_id>)를 지운다. 남기는 규칙은 drop_job_folder와 같다."""
    if not candidate or not candidate.get('job_id'):
        return
    drop_job_folder(track_id, candidate['job_id'], keep=keep)


def drop_job_folder(track_id, job_id, keep=None):
    """작업 폴더(renders/<job_id>)를 지운다. 곡이 없거나, renders 바로 아래가 아니거나, 지금 완성본
    (또는 keep으로 받은 직전 완성본)이나 지금 bitwize 후보, 출력 목록이 가리키는 폴더는 남긴다. 예외를 내지 않는다."""
    try:
        _drop_job_folder(track_id, job_id, keep)
    except Exception:           # 정리는 덤이다. 기록이 이상해도 작업 결과·서버 동작을 막지 않는다
        pass


def _drop_job_folder(track_id, job_id, keep):
    try:
        item = store.track(track_id)
    except ValueError:          # 곡이 지워졌다
        return
    renders = (store.DATA / 'tracks' / str(track_id) / 'renders').resolve()
    target = (renders / str(job_id)).resolve()
    if target.parent != renders or not target.is_dir():
        return
    candidate = item.get('bitwize_candidate') or {}
    if candidate.get('job_id') == job_id:
        return
    outputs = [o.get('file') for o in item.get('outputs') or [] if isinstance(o, dict)]
    for kept in (item.get('master'), keep, candidate.get('file'), candidate.get('listen_original'), *outputs):
        if not kept:
            continue
        try:
            inside = store.path(kept).is_relative_to(target)
        except ValueError:      # 경로를 확인할 수 없으면 지우지 않는다(끝난 작업을 실패로 만들지 않는다)
            return
        if inside:
            return
    shutil.rmtree(target, ignore_errors=True)


def sweep_interrupted_bitwize():
    """서버를 다시 켰을 때 store.recover()가 '중단됨'으로 바꾼 bitwize·튜너 작업의 폴더를 지운다(남기는 규칙은 같다)."""
    for job_id, job in store.snapshot()['jobs'].items():
        if job.get('kind') in WORK_KINDS and job.get('status') == 'interrupted':
            drop_job_folder(job.get('track_id'), job_id)


QC_KO = (('Leading silence:', '앞 무음'), ('Trailing silence:', '뒤 무음'), ('internal gap(s) > 0.5s', '곳에서 0.5초 넘게 소리가 끊김'),
         ('High-mid spike', '중고음이 튐'), ('tinniness ratio', '비율'), ('Sub-bass very low', '아주 낮은 저음이 적음'), ('No highs', '고음이 거의 없음'))


def judge_qc(checked, before):
    """bitwize 검사는 정상 파일도 모두 '실패'로 낸다. 소리와 무관한 것은 통과로, 클릭은 원본보다 늘었을 때만 경고로 바꾼다."""
    status, details = dict(checked.get('qc') or {}), dict(checked.get('details') or {})
    if details.get('format') == 'Format is WAVEX, expected WAV':      # 24-bit WAV의 정상 머리글
        status['format'], details['format'] = 'PASS', '24-bit WAV'
    if status.get('truepeak') == 'WARN' and (checked.get('true_peak_db') or 0) <= -1:   # 일부러 -1 dB 바로 아래에 맞춘다
        status['truepeak'] = 'PASS'
    if status.get('clicks') in ('WARN', 'FAIL'):                      # 드럼 타격도 클릭으로 센다
        old, new = int(before.get('click_count') or 0), int(checked.get('click_count') or 0)
        status['clicks'] = 'WARN' if new > old*1.5+3 else 'PASS'
        details['clicks'] = f'원본 {old}개 → 완성본 {new}개'
    for english, korean in QC_KO:
        details = {k: v.replace(english, korean) if isinstance(v, str) else v for k, v in details.items()}
    verdict = next((v for v in ('FAIL', 'WARN') if v in status.values()), 'PASS')
    return {**checked, 'qc': status, 'details': details, 'verdict': verdict}


def render_bitwize(job_id, track, kind, options, work, cancel):
    """bitwize 분석(bitwize_analyze) 또는 다듬기·마스터링·마무리·검사(bitwize). 결과는 bitwize_candidate에만 둔다.
    실패하면 곡 레코드를 건드리지 않는다(예외는 execute가 작업 실패로 기록한다)."""
    genre, target, style_prompt = options['genre'], float(options['target']), options.get('style_prompt', '')
    source = store.path(track['source'])     # 정리본(Deshimmer)은 쓰지 않는다
    previous = track.get('bitwize_candidate') or {}
    analysis = None
    if kind == 'bitwize' and previous.get('genre') == genre and previous.get('source') == track['source']:
        analysis = previous.get('analysis')   # 같은 원본·같은 장르로 이미 분석했으면 다시 하지 않는다
    if analysis is None:
        progress(job_id, .05, '원본 분석 중')
        analysis = bitwize_engine.analyze(source, genre, work / 'analyze', cancel=cancel)
    candidate = dict(source=track['source'], genre=genre, target=target, style_prompt=style_prompt,
                     analysis=analysis, file=None, listen_original=None, report=None, qc=None, listen=None, job_id=job_id)
    if kind == 'bitwize':
        # 엔진 process()는 다듬기·마스터링을 한 번에 하므로 문구 하나만 보여 준다.
        progress(job_id, .15, '다듬기 · 마스터링 중 (bitwize)')
        mastered = bitwize_engine.process(source, genre, target, work / 'process', cancel=cancel)
        progress(job_id, .7, '최종 음량 맞춤')
        result = work / 'candidate.wav'
        report = match_loudness(mastered, result, target, codec=['-c:a', 'pcm_s24le'], cancel=cancel,
                                progress=lambda p: progress(job_id, .7 + p * .15))
        report.update(engine='bitwize', genre=genre, before={k: analysis.get(k) for k in ('lufs', 'true_peak_db')},
                      note='True Peak는 4배 오버샘플링 추정값입니다.')
        progress(job_id, .85, '같은 음량 청취본 만드는 중')
        original = work / 'candidate-original.wav'
        match_loudness(source, original, target, codec=['-c:a', 'pcm_s24le'], cancel=cancel,
                       progress=lambda p: progress(job_id, .85 + p * .07))
        progress(job_id, .92, '비교 구간 고르는 중')
        try:     # 구간 정보는 덤이다. 실패해도 작업은 계속한다.
            listen = bitwize_listen.listen_report(original, result)
        except Exception:
            traceback.print_exc()
            listen = None
        if cancel.is_set():
            raise media.Cancelled()
        progress(job_id, .94, '검사 중')
        checked = judge_qc(bitwize_engine.qc(result, genre, work / 'qc', cancel=cancel), analysis)
        progress(job_id, .98, '검사 완료')
        candidate.update(file=store.relative(result), listen_original=store.relative(original), report=report, qc=checked, listen=listen)
    if cancel.is_set():
        raise media.Cancelled()
    with store.LOCK:
        old = store.track(track['id']).get('bitwize_candidate')
        store.update(track['id'], bitwize_candidate=candidate, style_prompt=style_prompt)
    drop_candidate_folder(track['id'], old)
    # 엔진 중간 파일 폴더는 지운다(후보 결과·같은 음량 원본만 남긴다). 지우지 못해도 작업은 성공이다.
    for name in ('process', 'analyze', 'qc'):
        shutil.rmtree(work / name, ignore_errors=True)


def render_video(job_id, track, options, work, cancel):
    if not track.get('image'):
        raise ValueError('영상 배경 이미지를 등록해 주세요.')
    if not track.get('master'):
        raise ValueError('마스터링을 먼저 완료해 주세요.')
    cues = parse(track['srt']) if track.get('srt', '').strip() else []
    issues = validate(cues, track['analysis']['duration'])
    if issues:
        raise ValueError('\n'.join(issues[:4]))
    output = work/'music-video.mp4'
    cancel_file = work/'cancel.signal'
    payload = dict(root=str(store.DATA), cancel_file=str(cancel_file), audio=str(store.path(track['master'])),
                   image=str(store.path(track['image'])), output=str(output), cues=[asdict(c) for c in cues],
                   title=track['name'], duration=track['analysis']['duration'], **options)
    job_file = work/'video-job.json'
    job_file.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
    progress(job_id, .15, '커버 · 가사 · 오디오 비주얼라이저 영상 제작 중')
    done = threading.Event()
    def relay():
        while not done.wait(.1):
            if cancel.is_set():
                cancel_file.touch()
                return
    watcher = threading.Thread(target=relay, daemon=True)
    watcher.start()
    try:
        media.run([sys.executable, '-m', 'webstudio.video_worker', str(job_file)], cwd=store.ROOT)
    except Exception:
        if cancel.is_set():
            raise media.Cancelled()
        raise
    finally:
        done.set()
        watcher.join(1)
    if cancel.is_set():
        raise media.Cancelled()
    if not output.exists() or output.stat().st_size < 1000:
        raise RuntimeError('영상 파일을 검증하지 못했습니다.')
    add_output(track['id'], output, 'mp4', track.get('master_signature'))
    store.update(track['id'], video=store.relative(output))

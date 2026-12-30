"""곡별 작업 단계: 사운드 튜닝 → 마스터링 → 가사·자막 → 영상 설정 → (작업 완료).

앞 단계를 마쳐야 다음 단계가 열린다. 'stage'는 열린 마지막 단계의 번호(0~4)다.
stage 4('export')는 단계가 아니라 '영상 설정까지 완료' 상태이며, 이때부터 파일 제작 화면에서
파일(MP3·썸네일·영상)을 만들 수 있다.
stage 값이 없는 기존 곡은 마스터가 있으면 모든 단계를 연다(이미 작업을 마친 곡).
"""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from . import store

router = APIRouter()
STEPS = ('tune', 'master', 'lyrics', 'video', 'export')
NAMES = ('사운드 튜닝', '마스터링', '가사·자막', '영상 설정', '작업 완료')
LAST = len(STEPS) - 1


def stage_of(track) -> int:
    """지금 열려 있는 마지막 단계 번호."""
    if not track.get('analysis'):
        return 0
    if 'stage' in track and track['stage'] is not None:
        stage = int(track['stage'])
    else:
        stage = LAST if track.get('master') else 0
    if track.get('master'):
        stage = max(stage, STEPS.index('lyrics'))   # 마스터링을 마치면 가사·자막이 열린다
    else:
        stage = min(stage, STEPS.index('master'))   # 완성본이 없으면 마스터링 너머는 닫힌다
    return max(0, min(LAST, stage))


def require(track, step):
    """step 단계가 열려 있지 않으면 거부한다."""
    need = STEPS.index(step)
    if stage_of(track) < need:
        blocked = NAMES[stage_of(track)]
        raise ValueError(f'‘{blocked}’ 단계를 먼저 완료해 주세요. 작업은 순서대로 진행됩니다.')


class StageRequest(BaseModel):
    stage: int = Field(ge=1, le=LAST)
    skip_lyrics: bool = False


@router.post('/api/tracks/{track_id}/stage')
def advance(track_id: str, request: StageRequest):
    with store.LOCK:
        track = store.track(track_id)
        current = stage_of(track)
        if request.stage <= current:
            return track
        if request.stage != current + 1:
            raise ValueError(f'‘{NAMES[current]}’ 단계를 먼저 완료해 주세요.')
        if track.get('archived'):
            raise ValueError('보관된 곡입니다. 복원한 뒤 진행해 주세요.')
        target = STEPS[request.stage]
        if target == 'master' and not track.get('analysis'):
            raise ValueError('음원 분석이 끝난 뒤 진행해 주세요.')
        if target == 'lyrics' and not track.get('master'):
            raise ValueError('마스터링으로 완성본을 먼저 만들어 주세요.')
        values = {'stage': request.stage}
        if target == 'video':
            if not (track.get('srt') or '').strip():
                if not request.skip_lyrics:
                    raise ValueError('가사·자막을 저장하거나 ‘가사 없이 진행’을 선택해 주세요.')
                values['lyrics_skipped'] = True
        if target == 'export' and not track.get('published_at'):
            values['published_at'] = store.now()   # 홈페이지에 공개된 날(catalog)
        store.update(track_id, **values)
        return store.track(track_id)

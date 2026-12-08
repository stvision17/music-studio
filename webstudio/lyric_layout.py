"""Shared reference-inspired compositions, also read by the browser preview."""
import json
from pathlib import Path
from .video_units import pt_pct, px_pct

LAYOUT_VERSION = 'editorial-cover-and-large-lyrics-v1'
LAYOUTS = json.loads((Path(__file__).parent/'static'/'lyric-layouts.json').read_text(encoding='utf-8'))


# 화면 가림 피하기(예: Instagram 릴스): 세로 화면에서만 쓰고, 없는 조합은 기본 배치로 돌아간다.
VARIANTS = ('default', 'reels')
# 기본 배치로 돌아갈 때 쓰는 위치(예전 기본값). 기본 배치 JSON에는 이 칸이 없다.
PLACEMENT_DEFAULTS = {'subtitle_y': 19, 'visualizer_y': 92, 'visualizer_width': 70, 'visualizer_height': 100}
PLACEMENT_KEYS = tuple(PLACEMENT_DEFAULTS)


def layout(aspect, variant='default'):
    if variant and variant != 'default' and f'{aspect}-{variant}' in LAYOUTS:
        return LAYOUTS[f'{aspect}-{variant}']
    return LAYOUTS[aspect]


def placement(aspect, variant='default'):
    """화면 가림 배치를 바꿀 때 옮기는 위치(가사·제목·부제목·시각화)."""
    spec=layout(aspect, variant)
    # 커버는 배치의 자리·크기로 되돌린다(직접 옮긴 값이 다른 배치에 남지 않게)
    return dict(lyric_y=spec['lyric_y'], title_y=spec['title_y'], neighbors=spec['neighbors'],
                cover_scale=100, cover_x=None, cover_y=None,
                **{k: spec.get(k, v) for k, v in PLACEMENT_DEFAULTS.items()})


def lyric_preset(aspect, variant='default'):
    spec=layout(aspect, variant)
    extra={k: spec[k] for k in PLACEMENT_KEYS if k in spec}   # 기본 배치에는 없어 예전과 같다
    return dict(**extra, layout_version=2, lyric_auto_layout=True, lyric_y=spec['lyric_y'],
                font='hoonsGotic', font_size=pt_pct(48), lines=1, blur=10, darkness=.05, bold=False, outline=px_pct(1), shadow=px_pct(2), neighbors=spec['neighbors'], title_y=spec['title_y'],
                cover_scale=100, cover_x=None, cover_y=None, lyric_highlight=aspect=='16:9')

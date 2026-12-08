"""영상 글자·외곽선·그림자·시각화 굵기를 '화면 짧은 변 대비 %'로 다룬다.

예전 설정은 Full HD(짧은 변 1080) 기준 pt·px였다. 저장값에 size_unit='pct'가 없으면 예전 단위로 보고
읽을 때 바꾼다(저장된 원본은 사용자가 다시 저장할 때까지 그대로). 해상도가 바뀌어도 화면 대비 크기가 같다.
"""
BASE = 1080          # 예전 단위의 기준: FHD 짧은 변
PT_TO_PX = 4/3       # 데스크톱 렌더러와 같은 96/72
PT_FIELDS = ('font_size', 'title_size', 'subtitle_size')
PX_FIELDS = ('outline', 'shadow', 'visualizer_thickness', 'visualizer_shadow',
             'title_outline', 'title_shadow', 'subtitle_outline', 'subtitle_shadow')


def pt_pct(pt):
    return round(pt*PT_TO_PX/BASE*100, 6)


def px_pct(px):
    return round(px/BASE*100, 6)


def to_pct(values):
    """예전 단위 값을 %로. 이미 %(size_unit='pct')면 그대로 복사한다."""
    out = dict(values or {})
    if out.get('size_unit') == 'pct':
        return out
    for key in PT_FIELDS:
        if out.get(key) is not None:
            out[key] = pt_pct(out[key])
    for key in PX_FIELDS:
        if out.get(key) is not None:
            out[key] = px_pct(out[key])
    out['size_unit'] = 'pct'
    return out


def to_legacy(values):
    """% 값을 예전 단위로(영상 지문 비교용). 예전에 만든 영상이 '설정이 바뀜'으로 보이지 않게 한다."""
    out = dict(values or {})
    if out.pop('size_unit', None) != 'pct':
        return out
    for key in PT_FIELDS:
        if out.get(key) is not None:
            out[key] = round(out[key]/100*BASE/PT_TO_PX, 3)
    for key in PX_FIELDS:
        if out.get(key) is not None:
            out[key] = round(out[key]/100*BASE, 3)
    return out


def pixels(pct, width, height):
    """% → 이 화면의 픽셀."""
    return pct/100*min(width, height)

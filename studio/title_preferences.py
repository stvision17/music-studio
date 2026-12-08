"""Last title appearance per video format; song text never enters preferences."""
import math

TITLE_STYLE_FIELDS = (
    'font', 'font_size_pt', 'bold', 'color', 'x', 'y',
    'shadow_size', 'shadow_color', 'outline', 'outline_color',
)
LIMITS = {'font_size_pt': (1, 600), 'x': (0, 100), 'y': (0, 100),
          'shadow_size': (0, 30), 'outline': (0, 30)}


def title_styles(settings):
    return {part: {key: getattr(getattr(settings, part), key) for key in TITLE_STYLE_FIELDS}
            for part in ('title', 'subtitle')}


def apply_title_styles(settings, styles):
    changed = False
    for part in ('title', 'subtitle'):
        saved = styles.get(part)
        if not isinstance(saved, dict):
            continue
        target = getattr(settings, part)
        for key in TITLE_STYLE_FIELDS:
            if key not in saved:
                continue
            value = saved[key]
            if key in LIMITS:
                low, high = LIMITS[key]
                if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
                    continue
            elif not isinstance(value, type(getattr(target, key))):
                continue
            if getattr(target, key) != value:
                setattr(target, key, value)
                changed = True
    return changed

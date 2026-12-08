"""Caption appearance remembered independently for shorts and playlists."""
import math

from .captions import font_pixels, PT_TO_PX

CAPTION_FIELDS = (
    'font', 'font_size_pt', 'bold', 'color', 'shadow_enabled', 'shadow_size',
    'shadow_color', 'outline', 'outline_color', 'x', 'y', 'width', 'scale_x',
    'scale_y', 'lines', 'neighbors', 'neighbor_color', 'neighbor_size_offset',
    'neighbor_shadow_enabled', 'neighbor_shadow_color', 'neighbor_shadow_size',
)


def caption_style(settings, height):
    style = {key: getattr(settings, key) for key in CAPTION_FIELDS}
    style['font_size_pt'] = font_pixels(settings, height)/PT_TO_PX
    return style


def apply_caption_style(settings, style, height):
    """Copy appearance only. Keep equivalent legacy sizes/confirmations intact."""
    changed = False
    for key in CAPTION_FIELDS:
        if key not in style:
            continue
        value = style[key]
        current = getattr(settings, key)
        if key == 'font_size_pt':
            if not isinstance(value, (int, float)) or not math.isfinite(value) or not 1 <= value <= 600:
                continue
            if math.isclose(font_pixels(settings, height)/PT_TO_PX, value, abs_tol=1e-6):
                continue
        elif not isinstance(value, type(current)):
            # Dataclass defaults such as y=79 are ints, but Qt/JSON store 79.0.
            if not (type(current) in (int, float) and type(value) in (int, float)
                    and math.isfinite(value)):
                continue
        if current != value:
            setattr(settings, key, value)
            changed = True
    return changed

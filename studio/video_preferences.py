"""Format-specific options not covered by caption and title appearance."""
from dataclasses import fields
import math

from .caption_preferences import CAPTION_FIELDS
from .project import VideoSettings

# font_size is the legacy percentage; captions remember the effective point size.
VIDEO_FIELDS = tuple(f.name for f in fields(VideoSettings)
                     if f.name not in (*CAPTION_FIELDS, 'font_size', 'title', 'subtitle'))


def video_options(profile, preview_layout=True):
    return {**{key: getattr(profile.settings, key) for key in VIDEO_FIELDS},
            'show_subtitles': profile.show_subtitles, 'preview_layout': preview_layout}


def apply_video_options(profile, saved):
    changed = False
    for key in (*VIDEO_FIELDS, 'show_subtitles'):
        if key not in saved:
            continue
        target = profile if key == 'show_subtitles' else profile.settings
        value, current = saved[key], getattr(target, key)
        numeric = type(value) in (int, float) and math.isfinite(value)
        if key == 'visualizer_thickness':
            valid = value is None or (numeric and value >= 0)
        else:
            valid = type(value) is type(current) or (type(current) in (int, float) and numeric)
        if valid and current != value:
            setattr(target, key, value)
            changed = True
    return changed

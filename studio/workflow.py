"""Per-song completion checkpoints. Editing never destroys earlier work."""
import hashlib
import json
from dataclasses import asdict

from .project import ensure_profiles


def signature(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def subtitle_signature(track):
    return signature({'cues': [asdict(c) for c in track.cues], 'lyrics': track.lyrics,
                      'skip': track.subtitle_skipped, 'audio': track.master})


def subtitles_ready(track):
    return bool(track.subtitle_confirmed and track.subtitle_confirmed == subtitle_signature(track))


def progress_label(track):
    """Progress belongs to the song's checkpoints, never to the open GUI tab."""
    if track.master_confirmed and subtitles_ready(track):
        return '전체 완료'
    if track.master_confirmed:
        return '자막 작업중'
    return '마스터링 작업중' if track.master_started else '대기'


def video_signature(track, kind):
    profile = ensure_profiles(track)[kind]
    settings = asdict(profile.settings)
    if settings['font_size_pt'] is None:
        settings.pop('font_size_pt')  # Keep existing confirmations on upgrade.
    if settings['visualizer_thickness'] is None:
        settings.pop('visualizer_thickness')
    if settings['visualizer_width'] == 70:
        settings.pop('visualizer_width')
    if settings['visualizer_shadow_size'] == 0:
        settings.pop('visualizer_shadow_size')
        settings.pop('visualizer_shadow_color')
    for key in ('title', 'subtitle'):
        if not settings[key]['text'].strip():
            settings.pop(key)
    return signature({'image': profile.image, 'show': profile.show_subtitles,
                      'settings': settings, 'subtitles': subtitle_signature(track),
                      'master': track.master})


def video_ready(track, kind):
    profile = ensure_profiles(track)[kind]
    return bool(profile.confirmed and profile.confirmed == video_signature(track, kind))


def ready_for_export(project, track, kind):
    profile = ensure_profiles(track)[kind]
    return (track.duration > 0 and track.master_confirmed and subtitles_ready(track) and video_ready(track, kind)
            and bool(track.master) and project.path(track.master).is_file()
            and project.path(track.master).suffix.lower() == '.wav'
            and bool(profile.image) and project.path(profile.image).is_file()
            and (track.subtitle_skipped or
                 (bool(track.subtitle_output) and project.path(track.subtitle_output).is_file())))

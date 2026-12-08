"""SRT cues on the playlist's actual encoded clip/transition timeline."""
from .project import Cue
from .subtitles import validate


def check_playlist_cues(tracks):
    for track in tracks:
        if track.subtitle_skipped:
            continue
        issues = validate(track.cues, track.duration)
        if issues:
            raise ValueError(track.name+' 자막: '+'\n'.join(issues[:8]))


def merge_playlist_cues(chapters, tracks):
    result = []
    for chapter in chapters:
        track = tracks[chapter['track']]
        if track.subtitle_skipped:
            continue
        offset = chapter['start']
        for cue in track.cues:
            end = min(cue.end, track.duration)
            if cue.start < end:
                result.append(Cue(round(offset+cue.start, 3), round(offset+end, 3), cue.text))
    return sorted(result, key=lambda c: (c.start, c.end))

"""홈페이지에서 들려주는 가벼운 음원: 완성본마다 320 kbps MP3 사본을 하나 만들어 data/streams에 둔다.

앨범 커버는 넣지 않는다(커버가 든 MP3는 느린 통신에서 소리가 10초 넘게 늦게 난다). 내려받는 MP3와는 따로다.
곡 기록에는 적지 않고 완성본 파일로 찾는다. 완성본이 바뀌면 새로 만들고, 쓰지 않는 사본은 지운다.
"""
from __future__ import annotations

import hashlib
import traceback
from concurrent.futures import ThreadPoolExecutor

from studio import media
from . import store

POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix='streams')


def _target(track):
    """완성본에 맞는 사본의 위치. 완성본이 없으면 None."""
    try:
        master = store.path(track['master'])
        name = hashlib.sha1(f'{track["master"]}|{master.stat().st_mtime_ns}'.encode()).hexdigest()[:20]
    except (KeyError, TypeError, ValueError, OSError):
        return None
    return store.DATA/'streams'/(name+'.mp3')


def ready(track):
    """이 곡의 사본(다 만들어진 것만). 없으면 None."""
    target = _target(track)
    return target if target and target.is_file() else None


def refresh():
    """빠진 사본을 뒤에서 한 곡씩 만든다. 완성본이 바뀔 때와 서버를 켤 때 부른다."""
    POOL.submit(_fill)


def _fill():
    wanted = {}
    for track in store.snapshot()['tracks'].values():
        target = None if track.get('archived') else _target(track)
        if target:
            wanted[target] = store.path(track['master'])
    folder = store.DATA/'streams'
    folder.mkdir(exist_ok=True)
    for old in folder.iterdir():
        if old not in wanted:
            try:
                old.unlink()
            except OSError:      # 듣는 중인 파일은 다음에 지운다
                pass
    for target, master in wanted.items():
        if target.exists():
            continue
        part = target.with_suffix('.part')
        try:
            media.ffmpeg(['-threads', '1', '-i', str(master), '-vn', '-map_metadata', '-1', '-c:a', 'libmp3lame',
                          '-b:a', '320k', '-ar', '48000', '-f', 'mp3', str(part)])
            part.replace(target)
        except Exception:        # 한 곡이 실패해도 나머지는 만든다. 그 곡은 완성본을 그대로 들려준다
            traceback.print_exc()

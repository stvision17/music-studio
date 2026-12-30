from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import numpy as np

FLAGS = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0


class Cancelled(Exception):
    pass


def executable(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    candidates = [Path(__file__).resolve().parent.parent / 'bin' / f'{name}.exe',
                  Path.home() / '.vscode' / 'ffmpeg' / 'bin' / f'{name}.exe']
    for path in candidates:
        if path.exists():
            return str(path)
    raise RuntimeError(f'{name}을 찾을 수 없습니다. bin 폴더에 실행 파일을 넣거나 PATH를 설정하세요.')


def run(command, *, cancel=None, progress=None, duration=0, cwd=None, env=None) -> bytes:
    """Drain both pipes using communicate; polling also cancels quiet jobs."""
    with subprocess.Popen([str(x) for x in command], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          creationflags=FLAGS, cwd=cwd, env=env) as proc:
        while True:
            if cancel and cancel.is_set():
                proc.kill()
                proc.communicate()
                raise Cancelled('작업을 취소했습니다.')
            try:
                out, err = proc.communicate(timeout=0.15)
                break
            except subprocess.TimeoutExpired:
                continue
        if proc.returncode:
            raise RuntimeError(err.decode('utf-8', 'replace')[-5000:])
        return out


def ffmpeg(args, *, cancel=None, cwd=None):
    return run([executable('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y', *args], cancel=cancel, cwd=cwd)


def encode(args, duration, progress, cancel, cwd=None):
    """FFmpeg progress, with stderr on disk so neither pipe can deadlock."""
    with tempfile.TemporaryFile() as errors:
        command = [executable('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
                   '-progress', 'pipe:1', '-stats_period', '0.3', *map(str, args)]
        proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors, cwd=cwd, creationflags=FLAGS)
        def watch():
            while proc.poll() is None:
                if cancel.wait(.1):
                    if proc.poll() is None:
                        proc.kill()
                    break
        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        try:
            for line in iter(proc.stdout.readline, b''):
                text = line.decode('utf-8', 'replace').strip()
                if text.startswith('out_time_us='):
                    try:
                        progress(max(0., min(.999, int(text.split('=')[1]) / 1e6 / max(duration, .1))))
                    except ValueError:
                        pass
            code = proc.wait()
            if cancel.is_set():
                raise Cancelled('작업을 취소했습니다.')
            if code:
                errors.seek(0)
                raise RuntimeError(errors.read().decode('utf-8', 'replace')[-5000:])
            progress(1.0)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            proc.stdout.close()
            watcher.join(.3)


def probe(path: str | Path) -> dict:
    return json.loads(run([executable('ffprobe'), '-v', 'error', '-show_streams', '-show_format', '-of', 'json', path]))


def duration(path) -> float:
    return float(probe(path)['format']['duration'])


def decode(path, rate=48000, cancel=None) -> np.ndarray:
    # 통로(pipe)로 받으면 메모리가 모자랄 때 받는 쪽만 죽고 ffmpeg가 끝없이 기다린다. 파일로 받는다
    with tempfile.TemporaryDirectory(prefix='suno-decode-') as folder:
        raw = Path(folder)/'audio.f32'
        ffmpeg(['-i', str(path), '-vn', '-ac', '2', '-ar', str(rate), '-f', 'f32le', str(raw)], cancel=cancel)
        return np.fromfile(raw, dtype='<f4').reshape(-1, 2).T.copy()


def waveform(data: np.ndarray, points=1400):
    mono = np.max(np.abs(data), axis=0)
    chunks = np.array_split(mono, min(points, mono.size))
    return np.array([x.max() if x.size else 0 for x in chunks], dtype=np.float32)

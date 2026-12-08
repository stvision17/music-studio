"""bitwize 실행 엔진: 복사본 확인, 하위 프로세스(webstudio.bitwize_worker) 실행, 완성본 지문.

하위 프로세스는 HOME·USERPROFILE을 작업 폴더의 빈 home/으로 바꿔서 실행한다.
사용자 프로필의 ~/.bitwize-music/config.yaml(덮어쓰기 프리셋)이 결과를 바꾸지 않게 하기 위해서다.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

from studio import media
from webstudio import bitwize_genre

ROOT = Path(__file__).resolve().parents[1]
BITWIZE_VERSION = '0.104.1'
BITWIZE_ROOT: Path = bitwize_genre.BITWIZE_ROOT     # 테스트에서 바꿀 수 있도록 호출할 때마다 읽는다


def missing() -> str | None:
    """복사본이 없으면 사람이 읽을 이유를, 있으면 None."""
    need = Path(BITWIZE_ROOT) / 'tools' / 'mastering' / 'master_tracks.py'
    return None if need.is_file() else f'bitwize 마스터링 파일이 없습니다: {need}'


def signature(genre: str, target: float, source: str) -> str:
    # 원본 파일 해시 대신 원본 경로 문자열을 쓴다(계획 결정: 지금은 원본을 같은 경로에 바꿔 넣는 기능이 없다).
    # 나중에 원본 교체 기능을 만들면 이 지문도 바꿔야 한다(경로가 같으면 바뀐 원본을 최신으로 오인한다).
    raw = json.dumps(['bitwize', BITWIZE_VERSION, genre, round(float(target), 1), str(source)])
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]


def _interpreter() -> Path:
    interpreter = Path(sys.executable)
    if interpreter.name.lower() == 'pythonw.exe':
        interpreter = interpreter.with_name('python.exe')
    return interpreter


def _env(work: Path) -> dict:
    home = work / 'home'
    home.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env['HOME'] = env['USERPROFILE'] = str(home)
    env['PYTHONPATH'] = str(BITWIZE_ROOT) + os.pathsep + str(ROOT)
    env['PYTHONUTF8'] = '1'          # bitwize CLI 출력(곡 이름·진행 막대)이 cp949 파이프에서 깨지지 않게
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONDONTWRITEBYTECODE'] = '1'   # 복사본 안에 __pycache__를 만들지 않는다
    # mix_tracks의 numba JIT(cache=True)는 PYTHONDONTWRITEBYTECODE와 상관없이 모듈 옆 __pycache__에 쓴다.
    # 캐시를 복사본 밖(임시 폴더)으로 보내 복사본을 그대로 둔다. 작업마다 다시 컴파일하지 않도록 고정 위치를 쓴다.
    env['NUMBA_CACHE_DIR'] = str(Path(tempfile.gettempdir()) / 'suno-bitwize-numba' / BITWIZE_VERSION)
    return env


def _readable(source: Path, work: Path, cancel=None) -> Path:
    """bitwize는 soundfile로 읽는다. WAV가 아니면 서버 쪽에서 48 kHz 24-bit WAV로 바꿔 준다
    (하위 프로세스는 HOME이 바뀌어 ffmpeg 위치 찾기가 달라질 수 있다)."""
    if source.suffix.lower() == '.wav':
        return source
    converted = work / 'source.wav'
    media.ffmpeg(['-i', str(source), '-vn', '-ac', '2', '-ar', '48000', '-c:a', 'pcm_s24le', str(converted)],
                 cancel=cancel)
    return converted


def _run(action: str, source: Path, genre: str, work: Path, *, target: float | None = None, cancel=None) -> dict:
    reason = missing()
    if reason:
        raise RuntimeError(reason)
    work = Path(work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    source = Path(source).resolve()
    if not source.is_file():
        raise RuntimeError(f'원본 파일이 없습니다: {source}')
    source = _readable(source, work, cancel)
    result_path = work / 'result.json'
    result_path.unlink(missing_ok=True)
    job = work / 'job.json'
    job.write_text(json.dumps({'action': action, 'input': str(source), 'genre': genre,
                               'target': target, 'work': str(work)}, ensure_ascii=False), encoding='utf-8')
    try:
        media.run([_interpreter(), '-m', 'webstudio.bitwize_worker', job], cancel=cancel, cwd=ROOT, env=_env(work))
    except RuntimeError as error:
        # 하위 프로세스가 남긴 사람용 이유를 우선한다(stderr에는 bitwize 로그와 추적 정보가 섞인다).
        try:
            message = json.loads(result_path.read_text(encoding='utf-8')).get('error')
        except (OSError, ValueError):
            message = None
        if message:
            raise RuntimeError(message) from None
        tail = [line for line in str(error).splitlines() if line.strip()]
        raise RuntimeError(f'bitwize {action} 실패: {tail[-1] if tail else "하위 프로세스가 비정상 종료했습니다."}') from None
    try:
        result = json.loads(result_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raise RuntimeError(f'bitwize {action} 결과를 읽지 못했습니다.') from None
    if result.get('error'):
        raise RuntimeError(result['error'])
    return result


def analyze(source: Path, genre: str, work: Path, cancel=None) -> dict:
    """{'lufs','true_peak_db','issues','click_count','qc': {check: status},'details': {check: detail},'verdict'}"""
    return _run('analyze', source, genre, work, cancel=cancel)


def qc(path: Path, genre: str, work: Path, cancel=None) -> dict:
    """마스터 결과 검사. analyze와 같은 모양."""
    return _run('qc', path, genre, work, cancel=cancel)


def process(source: Path, genre: str, target: float, work: Path, cancel=None,
            progress=lambda p, msg: None) -> Path:
    """bitwize 다듬기 → 마스터링. 결과 WAV 경로(48 kHz 마무리 전)."""
    progress(0.05, 'bitwize 다듬기·마스터링')
    result = _run('process', source, genre, work, target=float(target), cancel=cancel)
    output = Path(result.get('output') or '')
    if not output.is_file():
        raise RuntimeError('bitwize 마스터링 결과 파일이 없습니다.')
    progress(1.0, 'bitwize 마스터링 완료')
    return output

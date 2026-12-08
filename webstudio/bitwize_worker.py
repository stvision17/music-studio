"""bitwize 하위 프로세스 본체: python -m webstudio.bitwize_worker <job.json>

job.json: {'action': 'analyze'|'process'|'qc', 'input', 'genre', 'target', 'work'}
결과는 work/result.json에 쓴다. 실패하면 {'error': 사람이 읽을 이유}를 쓰고 1로 끝난다.

bitwize 복사본(tools/mastering/bitwize/<버전>)은 고치지 않고 부르기만 한다.
PYTHONPATH에 복사본 버전 폴더가 있어야 `tools.*`를 가져올 수 있다(bitwize_engine이 맞춰 준다).
"""
from __future__ import annotations

import json
import math
import shutil
import sys
import traceback
from pathlib import Path

# bitwize 서버 핸들러(handlers/processing/mixing.py)와 같은 값. 그 파일은 복사하지 않았으므로 여기 둔다.
ANALYZER_DEFAULT_PEAK_RATIO = 15.0
NON_ISSUE_TAGS = {'none_detected', 'skipped_empty'}


def _num(value):
    """numpy 수 -> JSON에 쓸 수 있는 float. 무한·NaN은 None."""
    if value is None:
        return None
    value = float(value)
    return round(value, 2) if math.isfinite(value) else None


def _analyzer_thresholds() -> tuple[float, float]:
    """핸들러 `_resolve_analyzer_thresholds`와 같은 방식으로 (어두움, 거침) 기준을 읽는다."""
    from tools.mixing.mix_tracks import load_mix_presets
    from tools.shared.config import coerce_yaml_float
    analyzer = load_mix_presets().get('defaults', {}).get('analyzer', {}) or {}
    dark = coerce_yaml_float(analyzer.get('dark_high_mid_ratio', 0.10), default=0.10,
                             context='analyzer.dark_high_mid_ratio')
    harsh = coerce_yaml_float(analyzer.get('harsh_high_mid_ratio', 0.25), default=0.25,
                              context='analyzer.harsh_high_mid_ratio')
    return dark, harsh


def mix_issues(data, rate: int, genre: str) -> dict:
    """`analyze_mix_issues`가 쓰는 분석기(핸들러 `_build_analyzer`)의 전체 믹스 경로를 그대로 옮긴 것.

    클릭 기준은 다듬기 단계와 같은 `_get_full_mix_settings(genre)`에서 읽으므로
    (믹스 프리셋 → 장르 덮어쓰기 → 마스터링 프리셋 click_peak_ratio) 장르마다 다르다.
    """
    import numpy as np
    from scipy import signal as sig
    from tools.mixing.mix_tracks import _get_full_mix_settings, _refresh_mix_presets, _setting_float

    _refresh_mix_presets()
    dark_ratio, harsh_ratio = _analyzer_thresholds()
    issues: list[str] = []
    if len(data) == 0:
        return {'issues': ['empty_audio'], 'click_count': 0}

    abs_signal = np.sort(np.abs(data[:, 0]))
    quietest = abs_signal[:len(abs_signal) // 10]
    noise_floor = float(np.mean(quietest)) if quietest.size else None
    if noise_floor is not None and noise_floor > 0.005:
        issues.append('elevated_noise_floor')

    freqs, psd = sig.welch(data[:, 0], rate, nperseg=min(4096, len(data)))
    total = float(np.sum(psd))
    if total > 0:
        if float(np.sum(psd[(freqs >= 150) & (freqs <= 400)])) / total > 0.35:
            issues.append('muddy_low_mids')
        high_mid = float(np.sum(psd[(freqs >= 2000) & (freqs <= 5000)])) / total
        if high_mid > harsh_ratio:
            issues.append('harsh_highmids')
        elif high_mid < dark_ratio:
            issues.append('already_dark')

    click_count = 0
    mono = data[:, 0]
    window = max(int(rate * 0.01), 1)
    n = len(mono) // window
    if n > 0:
        windows = mono[:n * window].reshape(n, window)
        win_rms = np.sqrt(np.mean(windows ** 2, axis=1))
        win_peak = np.max(np.abs(windows), axis=1)
        ratios = np.zeros(n, dtype=np.float64)
        np.divide(win_peak, win_rms, out=ratios, where=win_rms > 1e-8)
        peak_ratio = _setting_float(_get_full_mix_settings(genre or None), 'click_peak_ratio',
                                    ANALYZER_DEFAULT_PEAK_RATIO)
        click_count = int(np.sum(ratios > peak_ratio))
        if click_count > 10:
            issues.append('clicks_detected')

    if total > 0 and float(np.sum(psd[freqs < 30])) / total > 0.15:
        issues.append('sub_rumble')
    return {'issues': [i for i in issues if i not in NON_ISSUE_TAGS], 'click_count': click_count}


def analyze(path: Path, genre: str) -> dict:
    """분석·검사 공통: 음량, 트루피크, 믹스 문제, 클릭 수, 장르 기준 QC."""
    import numpy as np
    import soundfile as sf
    from tools.mastering.analyze_tracks import analyze_track
    from tools.mastering.master_tracks import measure_true_peak
    from tools.mastering.qc_tracks import qc_track

    data, rate = sf.read(str(path))
    if data.size == 0:
        raise RuntimeError('음원에 샘플이 없습니다(0초 파일).')
    if data.ndim == 1:
        data = np.column_stack([data, data])
    metrics = analyze_track(path)
    tp = float(measure_true_peak(data, rate))
    mix = mix_issues(data, rate, genre)
    report = qc_track(path, genre=genre or None)
    return {'lufs': _num(metrics.get('lufs')),
            'true_peak_db': _num(20 * math.log10(tp)) if tp > 0 else None,
            'issues': mix['issues'],
            'click_count': int(mix['click_count']),
            'qc': {name: check.get('status') for name, check in report.get('checks', {}).items()},
            'details': {name: check.get('detail') for name, check in report.get('checks', {}).items()},
            'verdict': report.get('verdict')}


def _master_cli(folder: Path, genre: str, target: float) -> None:
    """`python tools/mastering/master_tracks.py <폴더> --genre G --target-lufs T --output-dir mastered`를
    이 프로세스 안에서 실행한다(취소 시 손자 프로세스가 남지 않도록)."""
    from tools.mastering import master_tracks
    argv = sys.argv
    sys.argv = ['master_tracks.py', str(folder), '--genre', genre, f'--target-lufs={float(target)}',
                '--output-dir', 'mastered']
    try:
        master_tracks.main()
    except SystemExit as stop:
        if stop.code:
            raise RuntimeError(f'bitwize 마스터링이 실패했습니다(종료 코드 {stop.code}).') from None
    finally:
        sys.argv = argv


def process(source: Path, genre: str, target: float, work: Path) -> Path:
    """입력 복사 → bitwize 다듬기(전체 믹스) → bitwize 마스터링. 결과 WAV 경로."""
    from tools.mixing.mix_tracks import mix_track_full

    inbox = work / 'in'
    if inbox.exists():
        shutil.rmtree(inbox)
    inbox.mkdir(parents=True)
    copied = inbox / 'input.wav'          # 이름은 ASCII로 고정: CLI 출력·경로 문제를 피한다
    shutil.copyfile(source, copied)

    # 다듬기: CLI(`mix_tracks --full-mix --genre`)는 다듬기 프리셋(73개)에 없는 장르를 출력 없이 건너뛴다.
    # 마스터링 장르는 407개이므로, MCP 핸들러(polish_audio)처럼 공개 함수 mix_track_full을 직접 부른다.
    # 이 함수는 모르는 장르에 기본값 + 마스터링 프리셋 클릭 기준을 쓴다.
    polished = inbox / 'polished'
    polished.mkdir()
    result = mix_track_full(copied, polished / 'input.wav', genre=genre or None)
    if not result or result.get('skipped') or not (polished / 'input.wav').is_file():
        raise RuntimeError('bitwize 다듬기 결과 파일이 만들어지지 않았습니다(빈 음원이거나 읽을 수 없는 파일).')

    _master_cli(polished, genre, target)
    mastered = polished / 'mastered' / 'input.wav'
    if not mastered.is_file():
        raise RuntimeError('bitwize 마스터링 결과 파일이 만들어지지 않았습니다(무음이거나 모르는 장르).')
    return mastered


def main(job_path: str) -> int:
    job = json.loads(Path(job_path).read_text(encoding='utf-8'))
    work = Path(job['work'])
    work.mkdir(parents=True, exist_ok=True)
    out = work / 'result.json'
    action = job.get('action')
    try:
        if action in ('analyze', 'qc'):
            result = analyze(Path(job['input']), job.get('genre') or '')
        elif action == 'process':
            result = {'output': str(process(Path(job['input']), job.get('genre') or '',
                                            float(job['target']), work))}
        else:
            raise RuntimeError(f'알 수 없는 bitwize 작업입니다: {action}')
    except Exception as error:
        traceback.print_exc(file=sys.stderr)
        reason = str(error).strip() or type(error).__name__
        out.write_text(json.dumps({'error': f'bitwize {action} 실패: {reason}'}, ensure_ascii=False),
                       encoding='utf-8')
        return 1
    out.write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
    return 0


if __name__ == '__main__':
    if len(sys.argv) != 2:
        print('사용법: python -m webstudio.bitwize_worker <job.json>', file=sys.stderr)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))

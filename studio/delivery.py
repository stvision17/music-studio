"""Final delivery gain: preserve dynamics, never limit to chase LUFS."""
import json

from .audio import measure
from .media import decode, ffmpeg
from .project import file_hash


def apply_delivery(path, report, mode='keep', *, cancel=None):
    if mode not in ('keep', 'streaming'): raise ValueError('알 수 없는 출력 음량 옵션입니다.')
    report = dict(report)
    report['delivery_mode'] = mode
    if mode == 'keep': return report
    before = measure(decode(path, cancel=cancel))
    target, ceiling = -14., -1.5
    wanted = target-before['lufs'] if before['lufs'] is not None else 0.
    # A small guard covers meter rounding and PCM quantization.
    gain = min(wanted, ceiling-.03-before['true_peak_db'])
    partial = path.with_name(path.stem+'.delivery.partial.wav')
    try:
        for _ in range(3):
            ffmpeg(['-i', str(path), '-af', f'volume={gain:.8f}dB',
                    '-c:a', 'pcm_s24le', str(partial)], cancel=cancel)
            after = measure(decode(partial, cancel=cancel))
            if after['true_peak_db'] <= ceiling: break
            gain -= after['true_peak_db']-ceiling+.03
        else:
            raise ValueError('출력 피크 검증 실패: 확정 파일을 저장하지 않았습니다.')
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)
    report['delivery'] = dict(target_lufs=target, ceiling_dbtp=ceiling,
        before=before, after=after, gain_db=round(gain, 6), dynamics_preserved=True,
        peak_limited=gain < wanted-.05, target_reached=after['lufs'] is not None and abs(after['lufs']-target)<.1)
    report['after'] = after
    report['output_sha256'] = file_hash(path)
    path.with_name(path.name+'.analysis.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return report

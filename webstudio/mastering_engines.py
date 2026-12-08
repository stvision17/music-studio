"""마스터링 엔진 B·C. A(기준곡처럼 · Matchering)는 studio.reference가 맡는다.

B · 자동: phaselimiter(AI Mastering 엔진, MIT)가 곡을 분석해 EQ·압축·리미터를 스스로 정한다.
C · 보컬 또렷하게: 무료 VST3 체인 — TDR Nova(탁함·치찰음 동적 EQ, 보컬 +1 dB) → TDR Kotelnikov(가벼운 압축) → LoudMax(리미터).
VST3는 서버 작업 스레드가 아니라 별도 프로세스에서 불러온다(플러그인이 서버를 멈추지 않도록).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(os.environ.get('SUNO_MASTERING_TOOLS', ROOT / 'tools' / 'mastering'))
PHASELIMITER = TOOLS / 'phaselimiter'
VST3 = TOOLS / 'vst3'
PLUGINS = {'nova': VST3 / 'nova' / 'TDR Nova.vst3', 'kotelnikov': VST3 / 'kotelnikov' / 'TDR Kotelnikov.vst3',
           'loudmax': VST3 / 'LoudMax' / 'LoudMax.vst3'}

# C 체인 기본값(Manners, Please로 맞춘 값: 탁함·치찰음은 평균 1~1.5 dB만 줄어든다)
CHAIN = dict(mud_hz=300.0, mud_q=1.0, mud_threshold=-18.0, mud_ratio=2.0,
             presence_hz=2800.0, presence_q=0.9, presence_db=1.0,
             ess_hz=6500.0, ess_q=2.0, ess_threshold=-14.0, ess_ratio=2.0,
             comp_threshold=-22.0, comp_ratio=1.8, comp_attack=12.0, comp_release_peak=120.0,
             comp_release_rms=250.0, comp_knee=4.0, ceiling=-1.0)


def missing(style):
    """엔진 파일이 없으면 사람이 읽을 이유를, 있으면 None."""
    need = [PHASELIMITER / 'bin' / 'phase_limiter.exe'] if style == 'auto' else list(PLUGINS.values()) if style == 'vocal' else []
    gone = [p for p in need if not p.exists()]
    return f'마스터링 엔진 파일이 없습니다: {gone[0]}' if gone else None


def phaselimiter(source: Path, output: Path, target: float, work: Path, cancel=None):
    """B · 자동 마스터링. 결과는 48 kHz 24-bit WAV, 목표 음량 근처(최종 보정은 호출한 쪽에서)."""
    from studio import media
    reason = missing('auto')
    if reason:
        raise RuntimeError(reason)
    tmp = work / 'phaselimiter-tmp'
    tmp.mkdir(parents=True, exist_ok=True)
    args = [PHASELIMITER / 'bin' / 'phase_limiter.exe', f'--input={Path(source).resolve()}', f'--output={Path(output).resolve()}',
            f'--ffmpeg={media.executable("ffmpeg")}', f'--tmp={tmp.resolve()}',
            f'--sound_quality2_cache={PHASELIMITER / "resource" / "sound_quality2_cache"}',
            f'--mastering5_mastering_reference_file={PHASELIMITER / "resource" / "mastering_reference.json"}',
            '--mastering=true', '--mastering_mode=mastering5', '--limiting_mode=phase',
            f'--reference={target}', '--reference_mode=loudness',
            '--mastering_matching_level=1', '--mastering_ms_matching_level=1', '--mastering5_mastering_level=1',
            '--erb_eval_func_weighting=true', '--ceiling_mode=true_peak', '--ceiling=-1',
            '--sample_rate=48000', '--bit_depth=24', '--worker_count=0']
    media.run(args, cancel=cancel, cwd=PHASELIMITER)
    if not Path(output).is_file():
        raise RuntimeError('자동 마스터링(phaselimiter) 결과 파일이 만들어지지 않았습니다.')


def vocal_chain(source: Path, output: Path, target: float, work: Path, cancel=None):
    """C · 보컬 또렷하게. 별도 프로세스에서 VST3 체인을 돌린다."""
    from studio import media
    reason = missing('vocal')
    if reason:
        raise RuntimeError(reason)
    job = work / 'vocal-chain.json'
    job.write_text(json.dumps({'source': str(source), 'output': str(output), 'target': target}), encoding='utf-8')
    media.run([sys.executable, '-m', 'webstudio.mastering_engines', str(job)], cancel=cancel, cwd=ROOT)
    if not Path(output).is_file():
        raise RuntimeError('보컬 또렷하게 체인의 결과 파일이 만들어지지 않았습니다.')


def _run_chain(source, output, target):
    import numpy as np
    from scipy.io import wavfile
    from pedalboard import Pedalboard, load_plugin
    from studio.audio import measure
    from studio.media import decode
    c = CHAIN
    nova = load_plugin(str(PLUGINS['nova']))
    nova.eq_auto_gain = False
    nova.hp_active = False
    nova.band_1_active = True; nova.band_1_type = 'Bell'; nova.band_1_frequency_hz = c['mud_hz']; nova.band_1_q = c['mud_q']
    nova.band_1_gain_db = 0.0; nova.band_1_dyn = 'On'; nova.band_1_threshold_db = c['mud_threshold']; nova.band_1_ratio = c['mud_ratio']
    nova.band_2_active = True; nova.band_2_type = 'Bell'; nova.band_2_frequency_hz = c['presence_hz']; nova.band_2_q = c['presence_q']
    nova.band_2_gain_db = c['presence_db']; nova.band_2_dyn = 'Off'
    nova.band_3_active = True; nova.band_3_type = 'Bell'; nova.band_3_frequency_hz = c['ess_hz']; nova.band_3_q = c['ess_q']
    nova.band_3_gain_db = 0.0; nova.band_3_dyn = 'On'; nova.band_3_threshold_db = c['ess_threshold']; nova.band_3_ratio = c['ess_ratio']
    nova.band_4_active = False
    comp = load_plugin(str(PLUGINS['kotelnikov']))
    comp.threshold_db = c['comp_threshold']; comp.ratio = c['comp_ratio']; comp.attack_ms = c['comp_attack']
    comp.release_peak_ms = c['comp_release_peak']; comp.release_rms_ms = c['comp_release_rms']
    comp.soft_knee_db = c['comp_knee']; comp.makeup_db = 0.0
    shaped = Pedalboard([nova, comp])(decode(source), 48000)
    # LoudMax 문턱을 찾아 목표 음량에 맞춘다(출력 상한 −1 dB, 샘플 사이 피크 감지)
    low, high, best = -24.0, 0.0, None
    for _ in range(12):
        mid = (low + high) / 2
        limiter = load_plugin(str(PLUGINS['loudmax']))
        limiter.thresh_db = mid; limiter.output_db = c['ceiling']; limiter.isp_detection = True
        result = limiter(shaped, 48000)
        lufs = measure(result, true_peak=False)['lufs']
        if best is None or abs(lufs - target) < abs(best[1] - target):
            best = (result, lufs)
        if lufs is None or abs(lufs - target) < .05:
            break
        if lufs < target:
            high = mid
        else:
            low = mid
    wavfile.write(output, 48000, best[0].T.astype(np.float32))


if __name__ == '__main__':
    job = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    _run_chain(job['source'], job['output'], float(job['target']))

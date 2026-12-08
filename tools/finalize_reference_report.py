from __future__ import annotations
import html
import json
import re
import sys
from pathlib import Path
from urllib.parse import quote
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.media import run, executable
from studio.project import Project
from tools.analyze_bandlab import PROJECT, ROOT


def main():
    project = Project.load(PROJECT)
    bandlab = json.loads((PROJECT/'analysis'/'bandlab_measurements.json').read_text(encoding='utf-8'))
    benchmark = json.loads((PROJECT/'analysis'/'matchering_benchmark.json').read_text(encoding='utf-8'))
    assert len(benchmark['tracks']) == 3
    assert all(len(t['results']) == 4 for t in benchmark['tracks'])
    measured = {}
    paths = [project.path(f['file']) for f in bandlab['files'].values()]
    paths += [project.path(r['output']) for t in benchmark['tracks'] for r in t['results'].values()]
    for path in paths:
        # Independent loudness/true-peak measurement; no file is processed or overwritten.
        import subprocess
        from studio.media import FLAGS
        result = subprocess.run([executable('ffmpeg'), '-hide_banner', '-nostdin', '-i', str(path),
                                 '-af', 'loudnorm=I=-14:TP=-1:LRA=11:print_format=json', '-f', 'null', '-'],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=FLAGS, check=True)
        text = result.stderr.decode('utf-8', 'replace')
        stats = json.loads(text[text.rfind('{'):text.rfind('}')+1])
        measured[project.relative(path)] = {k: float(stats[k]) for k in ('input_i', 'input_tp', 'input_lra')}
        if path.parent.name == 'masters':
            assert float(stats['input_tp']) <= -.9, (path, stats)
        print(path.stem, measured[project.relative(path)], flush=True)
    assert not project.verify_assets()
    (PROJECT/'analysis'/'ffmpeg_measurements.json').write_text(json.dumps(measured, ensure_ascii=False, indent=2), encoding='utf-8')
    rows = []
    for name, record in bandlab['files'].items():
        delta = record['lufs']-bandlab['files']['Original']['lufs']
        rows.append(f'<tr><td>{name}</td><td>{record["lufs"]:.2f}</td><td>{delta:+.2f}</td><td>{record["crest_db"]:.2f}</td></tr>')
    audio_sections, result_rows = [], []
    for index, track in enumerate(benchmark['tracks']):
        clips = []
        for label, path in track['audition']['files'].items():
            clips.append(f'<div class="clip"><strong>{html.escape(label.replace("_", " · "))}</strong><audio controls preload="none" src="{quote(path)}"></audio></div>')
        audio_sections.append(f'<section><h2>{html.escape(track["track"])}</h2><p>{track["audition"]["start_seconds"]}초부터 30초 · 모든 비교 파일 {track["audition"]["lufs"]} LUFS</p><div class="clips">'+''.join(clips)+'</div></section>')
        for name, item in track['results'].items():
            stats = measured[item['output']]
            result_rows.append(f'<tr><td>{html.escape(track["track"])}</td><td>{name}</td><td>{stats["input_i"]:.2f}</td><td>{stats["input_tp"]:.2f}</td><td><a href="{quote(item["output"])}">전체 WAV</a></td></tr>')
    document = '''<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>BandLab · Matchering 비교</title><style>
    :root{color-scheme:dark}body{font-family:'Malgun Gothic',sans-serif;background:#10131b;color:#e4e8f2;max-width:1100px;margin:40px auto;padding:0 24px;line-height:1.8}h1{color:#c6b5ff}h2{margin-top:0;font-size:21px}p{color:#b6bfd1}section{background:#181d29;border:1px solid #343d52;border-radius:14px;padding:24px;margin:24px 0}table{width:100%;border-collapse:collapse}td,th{border-bottom:1px solid #343d52;text-align:left;padding:9px}a{color:#c6b5ff}.clips{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:18px}.clip{background:#111621;border-radius:10px;padding:14px}audio{display:block;width:100%;margin-top:10px}img{width:100%;height:auto}.badge{color:#bca7ff}
    </style><h1>BandLab · Matchering 비교</h1><p class="badge">제공된 원본 + 기본 설정 마스터 4개 · 2026-10-20</p>
    <p>BandLab 결과를 기준으로 Matchering 2.0.6을 적용했습니다. 아래 비교 파일은 각 곡 안에서 음량을 맞췄습니다. 큰 소리에 끌리는 영향을 줄이고 음색·타격감·거친 소리 등을 확인하세요. 여러 플레이어를 동시에 재생하지 마세요. 프로그램에서는 같은 위치에서 A/B를 전환할 수 있습니다.</p>
    <section><h2>제공된 파일 측정</h2><table><tr><th>파일</th><th>LUFS</th><th>원본 대비 LU</th><th>피크/RMS 차이 dB</th></tr>''' + ''.join(rows) + '''</table><p>위 표는 48 kHz로 통일해 측정했습니다. 원본은 48 kHz / 16-bit, BandLab 결과는 44.1 kHz / 16-bit입니다. Fire의 길이는 원본보다 약 27 ms 길며 비교 구간은 약 1 ms 처리 지연을 보정했습니다.</p><img src="analysis/bandlab_comparison.png" alt="음량 보정 후 주파수별 변화와 실제 파일 음량"></section>''' + ''.join(audio_sections) + '''<section><h2>전체 길이 결과</h2><table><tr><th>곡</th><th>기준</th><th>LUFS</th><th>dBTP</th><th>파일</th></tr>''' + ''.join(result_rows) + '''</table><p>최종 파일은 FFmpeg loudnorm으로 독립 측정했습니다. 새 엔진은 피크 제한과 통합 음량 보정을 함께 검증합니다. 실제 생성 파일은 48 kHz / 24-bit WAV입니다.</p></section>
    <section><h2>검증 범위와 해석</h2><p>세 곡 × 네 기준 = 12개 전체 길이 WAV를 생성하고 길이·디코딩·유한 샘플·피크·원본 SHA-256을 확인했습니다. 01번 곡은 기준 생성에 사용된 곡이고, 03/05번은 별도의 적용 시험입니다. 다른 두 곡의 BandLab 결과는 없으므로 BandLab 재현 정확도를 평가한 것은 아닙니다.</p><p>대역별 스펙트럼 거리가 줄어드는 것은 기준 음색에 가까워졌다는 측정입니다. 음질 향상이나 선호도를 입증하지 않습니다. BandLab의 비선형 질감·구간별 압축을 동일하게 복원하지 않으며, 한 곡으로 만든 기준이 모든 장르에 적합하다고 보장하지 않습니다. 전체 곡을 사람처럼 청취해 품질 판정한 결과는 아닙니다.</p><p><a href="analysis/bandlab_measurements.json">원본 측정 JSON</a> · <a href="analysis/matchering_benchmark.json">새 엔진 검증 JSON</a> · <a href="analysis/ffmpeg_measurements.json">독립 측정 JSON</a> · <a href="https://github.com/sergree/matchering">Matchering 공식 소스</a></p></section></html>'''
    (PROJECT/'마스터링 비교.html').write_text(document, encoding='utf-8')
    print('REPORT COMPLETE', flush=True)


if __name__ == '__main__': main()

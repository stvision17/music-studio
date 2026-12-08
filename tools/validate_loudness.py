"""Rebuild three full songs against four references; preserve earlier comparisons."""
from __future__ import annotations

import html
import json
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.media import FLAGS, decode, executable
from studio.project import Project, Track, file_hash, safe_name
from studio.reference import ENGINE_VERSION, cache_key, export_reference, reference_library

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT/'Library'/'BandLab 마스터링 비교'
DEST = ROOT/'Library'/'BandLab 음량 개선 검증'


def independent_measure(path):
    process = subprocess.run(
        [executable('ffmpeg'), '-hide_banner', '-nostdin', '-i', str(path), '-af',
         'loudnorm=I=-14:TP=-1:LRA=11:print_format=json', '-f', 'null', '-'],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=FLAGS, check=True)
    text = process.stderr.decode('utf-8', 'replace')
    stats = json.loads(text[text.rfind('{'):text.rfind('}')+1])
    return {k: float(stats[k]) for k in ('input_i', 'input_tp', 'input_lra')}


def main():
    old = Project.load(OLD)
    project = Project.load(DEST) if (DEST/'project.json').is_file() else Project.create(DEST.parent, DEST.name)
    if not project.tracks:
        project.tracks = [Track(name=t.name, audio=project.import_file(old.path(t.audio)),
                               duration=t.duration, master_engine='reference') for t in old.tracks]
        project.save()
    refs = reference_library()
    for ref in refs:
        ref['local'] = project.import_file(ref['path'])
        ref['path'] = project.path(ref['local'])
    project.save()
    measured = {'engine': ENGINE_VERSION, 'references': {}, 'tracks': []}
    for ref in refs:
        measured['references'][ref['name']] = dict(path=ref['local'], **independent_measure(ref['path']))
    for index, track in enumerate(project.tracks):
        source = project.path(track.audio)
        source_data = decode(source)
        item = {'track': track.name, 'original': track.audio, 'results': {}}
        for ref in refs:
            name = ref['name']
            output = project.root/'masters'/f'{safe_name(track.name)}_{name}_Matchering_마스터링.wav'
            analysis = output.with_name(output.name+'.analysis.json')
            info = json.loads(analysis.read_text(encoding='utf-8')) if output.is_file() and analysis.is_file() else {}
            if info.get('engine') != ENGINE_VERSION or info.get('output_sha256') != file_hash(output):
                info = export_reference(source, ref['path'], output, project.root/'cache', label=name)
                project.record_output(output, 'master', info)
            result = independent_measure(output)
            assert decode(output).shape == source_data.shape
            error = result['input_i']-measured['references'][name]['input_i']
            assert abs(error) <= .15, (track.name, name, error)
            assert result['input_tp'] <= -1, (track.name, name, result)
            old_output = OLD/'masters'/f'{safe_name(track.name)}_{name}_Matchering_마스터링.wav'
            old_path = project.import_file(old_output) if index == 0 else ''
            item['results'][name] = dict(path=project.relative(output), old_path=old_path,
                                        error_lu=round(error, 2), **result)
            if name == 'Universal':
                track.master = project.relative(output)
                track.reference, track.reference_label = ref['local'], name
                track.reference_preview = project.relative(project.root/'cache'/f'reference-{cache_key(source, ref["path"])}.wav')
            print(f'{index+1}/3 {name}: {result}, error {error:+.2f} LU', flush=True)
            project.save()
        measured['tracks'].append(item)
        (project.root/'loudness_measurements.json').write_text(json.dumps(measured, ensure_ascii=False, indent=2), encoding='utf-8')
    measured['mp3'] = {}
    first = project.tracks[0]
    for ref in refs:
        output = project.root/'masters'/f'{safe_name(first.name)}_{ref["name"]}_Matchering_마스터링.mp3'
        info = export_reference(project.path(first.audio), ref['path'], output, project.root/'cache', label=ref['name'])
        project.record_output(output, 'master', info)
        result = independent_measure(output)
        error = result['input_i']-measured['references'][ref['name']]['input_i']
        assert abs(error) <= .15 and result['input_tp'] <= -1, (output, result, error)
        measured['mp3'][ref['name']] = dict(path=project.relative(output), error_lu=round(error, 2), **result)
        print('MP3', ref['name'], result, flush=True)
    project.save()
    assert not project.verify_assets()
    (project.root/'loudness_measurements.json').write_text(json.dumps(measured, ensure_ascii=False, indent=2), encoding='utf-8')
    write_report(project, measured)
    print('COMPLETE', project.root, flush=True)


def write_report(project, measured):
    rows, cards, comparison = [], [], {}
    for name, result in measured['tracks'][0]['results'].items():
        reference = measured['references'][name]
        old_stats = independent_measure(project.path(result['old_path']))
        rows.append(f'<tr><td>{name}</td><td>{reference["input_i"]:.2f}</td><td>{old_stats["input_i"]:.2f}</td>'
                    f'<td>{result["input_i"]:.2f}</td><td>{result["error_lu"]:+.2f}</td><td>{result["input_tp"]:.2f}</td></tr>')
        comparison[name] = {'original': measured['tracks'][0]['original'], 'bandlab': reference['path'],
                            'old': result['old_path'], 'new': result['path']}
    for track in measured['tracks']:
        links = ''.join(f'<li><a href="{quote(r["path"])}">{name} · {r["input_i"]:.2f} LUFS · 기준 대비 {r["error_lu"]:+.2f} LU</a></li>'
                        for name, r in track['results'].items())
        cards.append(f'<section><h2>{html.escape(track["track"])}</h2><ul>{links}</ul></section>')
    mp3 = ''.join(f'<li><a href="{quote(r["path"])}">{name} MP3 · {r["input_i"]:.2f} LUFS · {r["input_tp"]:.2f} dBTP</a></li>'
                  for name, r in measured['mp3'].items())
    document = '''<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>마스터링 음량 개선 비교</title><style>
:root{color-scheme:dark}body{font-family:'Malgun Gothic',sans-serif;background:#10131b;color:#e4e8f2;max-width:1060px;margin:40px auto;padding:0 24px;line-height:1.8}
h1{color:#c6b5ff}h2{font-size:21px}p{color:#bcc6da}section{background:#181d29;border:1px solid #343d52;border-radius:14px;padding:24px;margin:24px 0}
table{width:100%;border-collapse:collapse}td,th{border-bottom:1px solid #343d52;text-align:left;padding:9px}a{color:#c6b5ff}
button,select{font:inherit;padding:9px 18px;margin:5px;background:#252d42;color:#eee;border:1px solid #66718c;border-radius:8px;cursor:pointer}
button[aria-pressed=true]{background:#6c48b4;border-color:#bb9bff}audio{width:100%;margin-top:18px}.hint{font-size:14px}#now{color:#d2bfff}
</style><h1>마스터링 음량 개선 비교</h1><p>돌아온 바다 · 제공된 BandLab 기본 설정 결과와 비교 · 2026-10-20</p>
<section><h2>실제 저장 음량으로 듣기</h2>
<p>여기서는 비교용 볼륨 보정을 적용하지 않습니다. 각 파일의 실제 음량으로 재생합니다. 재생 중 아래 버튼을 바꾸면 같은 위치에서 이어집니다.</p>
<select id="style" aria-label="기준 프리셋"><option>Universal</option><option>Fire</option><option>Clarity</option><option>Tape</option></select>
<div id="sources"><button data-source="original">원본</button><button data-source="bandlab">BandLab</button><button data-source="old">수정 전</button><button data-source="new">수정 후</button></div>
<div id="now"></div><audio id="player" controls preload="metadata"></audio><button id="seek">45초 구간으로</button><p id="error" role="alert"></p>
<p class="hint">전체 곡을 그대로 재생합니다. 같은 통합 LUFS라도 개별 구간의 크기·압축감·질감은 다를 수 있습니다.</p></section>
<section><h2>전체 곡 음량 검증</h2><table><tr><th>기준</th><th>BandLab LUFS</th><th>수정 전 LUFS</th><th>수정 후 LUFS</th><th>차이 LU</th><th>새 dBTP</th></tr>''' + ''.join(rows) + '''</table>
<p>피크 때문에 전체 음량을 낮추던 처리를 제거하고, 4배 오버샘플링 리미터와 반복 음량 측정을 적용했습니다. WAV·MP3 저장 파일을 FFmpeg로 별도 측정했습니다. 기준 Universal의 +0.42 dBTP와 달리 새 출력은 -1 dBTP 이하를 유지합니다.</p></section>''' + ''.join(cards) + '''
<section><h2>MP3 저장 검증 · 돌아온 바다</h2><ul>''' + mp3 + '''</ul></section>
<section><h2>확인 범위</h2><p>세 곡 × 네 기준의 전체 WAV와 첫 곡의 MP3 네 개를 검사했습니다. 기준과의 통합 음량 차이, 피크, 원본 길이, 디코딩, 보관 원본의 SHA-256을 확인했습니다. 03/05번의 BandLab 출력은 제공되지 않았으므로, 두 곡은 기준 음량 적용 시험입니다.</p>
<p>통합 음량 일치는 BandLab과 동일한 마스터링 품질을 의미하지 않습니다. 구간별 압축과 질감에는 차이가 남습니다.</p>
<a href="loudness_measurements.json">독립 측정 JSON</a></section><script>
const files=DATA;
const player=document.querySelector('#player'),style=document.querySelector('#style'),status=document.querySelector('#now'),error=document.querySelector('#error');
let source='new',generation=0,pending=null;
function select(next=source){
 const position=pending?pending.position:(player.currentTime||0),playing=pending?pending.playing:!player.paused;
 source=next; const token=++generation;pending={position,playing};player.pause();
 player.src=files[style.value][source];player.load();
 document.querySelectorAll('[data-source]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.source===source)));
 status.textContent=style.value+' · '+document.querySelector('[data-source="'+source+'"]').textContent+' · 실제 파일 음량';
 error.textContent='';
 player.onloadedmetadata=()=>{if(token!==generation)return;player.currentTime=Math.min(position,Math.max(0,player.duration-.01));pending=null;if(playing)player.play().catch(()=>{error.textContent='재생 버튼을 눌러 주세요.';});};
}
document.querySelectorAll('[data-source]').forEach(b=>b.onclick=()=>select(b.dataset.source));
style.onchange=()=>select();
document.querySelector('#seek').onclick=()=>{if(pending)pending.position=45;else player.currentTime=Math.min(45,player.duration||45);};
player.onerror=()=>{pending=null;error.textContent='음원 파일을 열지 못했습니다. 비교 HTML과 프로젝트 폴더를 함께 보관하세요.';};
select();
</script></html>'''
    document = document.replace('const files=DATA;', 'const files='+json.dumps(comparison, ensure_ascii=False).replace('</', '<\\/')+';')
    (project.root/'음량 개선 비교.html').write_text(document, encoding='utf-8')


if __name__ == '__main__':
    main()

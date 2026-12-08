"""Full-song reference mastering plus equal-loudness audition files on three songs."""
from __future__ import annotations
import json
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from scipy.io import wavfile
from studio.media import decode, ffmpeg
from studio.project import Project, safe_name
from studio.reference import ENGINE_VERSION, reference_library, export_reference, cache_key
from studio.audio import measure
from tools.analyze_bandlab import PROJECT, profile, comparison


def main():
    project = Project.load(PROJECT)
    refs = reference_library()
    report_path = PROJECT/'analysis'/'matchering_benchmark.json'
    report = json.loads(report_path.read_text(encoding='utf-8')) if report_path.exists() else {'tracks': []}
    for index, track in enumerate(project.tracks):
        source = project.path(track.audio)
        original = decode(source)
        before, _, _, _ = profile(original)
        item = {'track': track.name, 'original': before, 'results': {}}
        clips = {'Original': original[:, (45 if index == 0 else 35)*48000:(75 if index == 0 else 65)*48000].copy()}
        for ref in refs:
            begin = time.monotonic()
            name = ref['name']
            output = PROJECT/'masters'/f'{safe_name(track.name)}_{name}_Matchering_마스터링.wav'
            analysis = output.with_name(output.name+'.analysis.json')
            if output.exists() and analysis.exists():
                info = json.loads(analysis.read_text(encoding='utf-8'))
            else:
                info = {}
            if info.get('engine') != ENGINE_VERSION:
                info = export_reference(source, ref['path'], output, PROJECT/'cache', label=name)
                project.record_output(output, 'master', info)
            data = decode(output)
            assert data.shape == original.shape and np.isfinite(data).all()
            metrics, _, _, _ = profile(data)
            assert metrics['true_peak_db'] <= -.95
            reference_data = decode(ref['path'])
            ref_metrics, _, _, _ = profile(reference_data)
            distance_before = np.sqrt(np.mean((np.array(before['bands_relative_db'])-ref_metrics['bands_relative_db'])**2))
            distance_after = np.sqrt(np.mean((np.array(metrics['bands_relative_db'])-ref_metrics['bands_relative_db'])**2))
            detail = {'output': project.relative(output), 'metrics': metrics,
                      'reference_band_distance_before_db': round(float(distance_before), 2),
                      'reference_band_distance_after_db': round(float(distance_after), 2),
                      'vs_original': comparison(original, data), 'seconds': round(time.monotonic()-begin, 1),
                      'loudness_error_lu': info['loudness_error_lu']}
            item['results'][name] = detail
            begin_frame = (45 if index == 0 else 35)*48000
            clips['Matchering_'+name] = data[:, begin_frame:begin_frame+30*48000].copy()
            if index == 0:
                # BandLab exports have ~1 ms delay; compensate it for the comparison excerpts.
                delay = comparison(original, reference_data)['delay_samples_48k']
                clips['BandLab_'+name] = reference_data[:, begin_frame+delay:begin_frame+delay+30*48000].copy()
            if name == 'Universal':
                track.master_engine, track.reference_label = 'reference', name
                track.reference = project.import_file(ref['path'])
                track.reference_preview = project.relative(PROJECT/'cache'/f'reference-{cache_key(source, ref["path"])}.wav')
                track.master = project.relative(output)
            print(f'{index+1}/3 {name}: {before["lufs"]} -> {metrics["lufs"]} LUFS; spectral distance {distance_before:.2f} -> {distance_after:.2f} dB; {detail["seconds"]} s', flush=True)
        # One shared loudness target per track, with one common peak margin.
        clip_stats = {name: measure(data) for name, data in clips.items()}
        target = min(-18., min(s['lufs'] for s in clip_stats.values()))
        max_peak = max(s['true_peak_db']+target-s['lufs'] for s in clip_stats.values())
        target += min(0., -1.1-max_peak)
        audition = PROJECT/'audition'/f'{index+1:02}'
        audition.mkdir(parents=True, exist_ok=True)
        item['audition'] = {'start_seconds': 45 if index == 0 else 35, 'duration': 30, 'lufs': round(target, 2), 'files': {}}
        for name, data in clips.items():
            data *= 10**((target-clip_stats[name]['lufs'])/20)
            path = audition/f'{name}.wav'
            wavfile.write(path, 48000, data.T)
            actual = measure(data)
            assert abs(actual['lufs']-target) < .03 and actual['true_peak_db'] <= -1
            item['audition']['files'][name] = project.relative(path)
        # Keep results after each completed song so a rerun can resume safely.
        report['tracks'] = [x for x in report['tracks'] if x['track'] != track.name]+[item]
        report['notes'] = ['Six-band distance measures reference spectral matching, not perceptual quality.',
                           '01 is the reference source; 03 and 05 are held-out songs with no BandLab target supplied.',
                           'All audition clips within a song have the same measured integrated LUFS.',
                           'Oversampled limiting calibrates integrated loudness to the reference while keeping true peak <= -1 dBTP.']
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        project.save()
    print('BENCHMARK COMPLETE', flush=True)


if __name__ == '__main__': main()

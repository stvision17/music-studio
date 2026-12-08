"""Full-song restoration/EQ/UI/export validation, isolated from the user's project."""
from __future__ import annotations
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import copy
import json
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
from PySide6.QtWidgets import QApplication, QMessageBox
from studio import app as ui
from studio.project import Project, Track, file_hash
from studio.finishing import prepare_cleanup
from studio.media import decode, run, executable
from studio.audio import measure

ROOT = Path(__file__).resolve().parents[1]


def main():
    source = Project.load(ROOT/'Library'/'BandLab 음량 개선 검증')
    active = Project.load(ROOT/'Library'/'내 음악 프로젝트')
    original_project_hash = file_hash(active.root/'project.json')
    if len(sys.argv) > 1:
        project = Project.load(Path(sys.argv[1]))
        if not project.name.startswith('마스터링 UI · 노이즈 · EQ 검증'):
            raise ValueError('Only this script’s validation project can be resumed')
    else:
        project = Project.create(ROOT/'Library', '마스터링 UI · 노이즈 · EQ 검증')
        track = Track(name=source.tracks[0].name, master_engine='reference',
                      audio=project.import_file(source.path(source.tracks[0].audio)))
        if active.tracks[0].image:
            track.image = project.import_file(active.path(active.tracks[0].image))
            track.cues = copy.deepcopy(active.tracks[0].cues)
        project.video = copy.deepcopy(active.video)
        project.tracks = [track]
        project.save()
    results = {'project': str(project.root), 'cleanup_samples': [], 'presets': {}}
    for source_track in source.tracks:
        local = project.path(project.import_file(source.path(source_track.audio)))
        print('RESTORE', local.name, flush=True)
        path, info = prepare_cleanup(local, 'gentle', project.root/'cache')
        original, clean = decode(local), decode(path)
        removed = decode(path.with_name(path.stem+'-removed.wav'))
        assert original.shape == clean.shape
        np.testing.assert_allclose(clean+removed, original, atol=6e-8)
        results['cleanup_samples'].append({'song': source_track.name, **info})
        print('RESTORED', info['before']['lufs'], info['after']['lufs'], info['removed_rms_db'], flush=True)
        del original, clean, removed
    project.save()
    app = QApplication.instance() or QApplication([])
    ui.MainWindow.save_config = lambda self: None
    QMessageBox.information = lambda *args: None
    failures = []
    ui.MainWindow.error = lambda self, message: failures.append(str(message))
    window = ui.MainWindow(project.root)
    last = None

    def settle():
        nonlocal last
        deadline = time.monotonic()+1800
        while time.monotonic() < deadline:
            app.processEvents()
            if not window.worker or not window.worker.isRunning():
                app.processEvents()
                if window.after_job_action or (window.worker and window.worker.isRunning()):
                    continue
                assert not failures, failures
                return
            percent = window.progress.value()//10*10
            if percent != last:
                print('PROGRESS', percent, flush=True)
                last = percent
            time.sleep(.03)
        raise RuntimeError('validation timeout')

    try:
        settle()
        window.cleanup_mode.setCurrentIndex(window.cleanup_mode.findData('gentle'))
        window.choose_source('cleaned', 'gentle')
        settle()
        window.eq_enabled.setChecked(True)
        window.eq_dials[0].setValue(2)
        window.eq_dials[2].setValue(-2)
        window.reference_analyze.click()
        settle()
        assert len(window.reference_buffers) == 4
        window.player.seek(45)
        for name in ('Universal', 'Fire', 'Clarity', 'Tape'):
            window.reference_option_buttons[name].click()
            rendered, info, path = window.reference_buffers[name]
            assert window.player.position == 45
            np.testing.assert_array_equal(window.player.processor(window.player.data[:, 2160000:2160512], 2160000),
                                          rendered[:, 2160000:2160512])
            assert abs(info['after']['lufs']-info['reference']['lufs']) <= .051
            assert info['after']['true_peak_db'] <= -1
            window.audio_format.setCurrentIndex(0)
            window.confirm_master()
            settle()
            window.save_master()
            settle()
            output = window.project.path(window.track.master)
            np.testing.assert_allclose(decode(output), rendered, atol=2e-7)
            results['presets'][name] = {'output': str(output), 'after': info['after'],
                                        'reference': info['reference'], 'eq_gains': info['eq_gains_db']}
            print('SAVED', name, flush=True)
        window.audio_format.setCurrentIndex(1)
        window.save_master()
        settle()
        results['mp3'] = window.project.outputs[-1]
        window.reference_option_buttons['Fire'].click()
        window.confirm_master()
        settle()
        window.tabs.setCurrentIndex(0)
        window.show()
        app.processEvents()
        window.grab().save(str(project.root/'마스터링 화면.png'))
        window.resize(1100, 780)
        app.processEvents()
        window.grab().save(str(project.root/'작은 화면.png'))
        window.resize(1420, 980)
        window.preview_cleanup()
        settle()
        dialog = window.repair_dialog
        dialog.choices[1][0].click()
        app.processEvents()
        dialog.grab().save(str(project.root/'노이즈 비교 화면.png'))
        dialog.accept()
        if window.track.image:
            window.only_selected.setChecked(True)
            window.render_video(True)
            settle()
            video = window.project.path(window.project.outputs[-1]['path'])
            run([executable('ffmpeg'), '-v', 'error', '-i', video, '-f', 'null', '-'])
            actual = measure(decode(video))
            expected = measure(window.reference_buffers['Fire'][0][:, :48000*8])
            assert abs(actual['lufs']-expected['lufs']) < .2
            results['video'] = {'path': str(video), 'actual': actual, 'expected': expected}
        window.set_project(Project.load(project.root))
        settle()
        assert len(window.reference_buffers) == 4
        assert window.track.cleanup_mode == 'gentle' and window.track.eq_gains == [1., 0., -1.]
        assert window.track.master_selection == 'Fire'
        assert not window.project.verify_assets()
        assert file_hash(active.root/'project.json') == original_project_hash
        results['verified'] = ['full songs: source preserved / same sample count / residual reconstruction',
                               'four mastered presets with EQ: loudness / true peak / selected cache playback',
                               'WAV export matches audition', 'MP3 export calibrated', '8 second video matches selected audio',
                               'reopen restores all settings and buffers', 'user project unchanged']
        (project.root/'검증.json').write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf-8')
        print('VALIDATED', project.root, flush=True)
    finally:
        if window.worker and window.worker.isRunning():
            window.worker.cancel.set()
            window.worker.wait(10000)
        window.close()


if __name__ == '__main__':
    main()

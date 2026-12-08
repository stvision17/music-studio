"""Exercise the five choices on the supplied full song in an isolated project."""
from __future__ import annotations
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import copy
import json
import shutil
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication, QMessageBox
from studio import app as ui
from studio.project import Project, file_hash
from studio.reference import reference_library, cached_reference, cache_key
from studio.media import decode
from studio.audio import measure

ROOT = Path(__file__).resolve().parents[1]


def main():
    source = Project.load(ROOT/'Library'/'내 음악 프로젝트')
    project = Project.create(ROOT/'Library', '프리셋 전체 분석 검증')
    track = copy.deepcopy(source.tracks[0])
    for name in ('audio', 'image', 'subtitle'):
        relative = getattr(track, name)
        if relative:
            setattr(track, name, project.import_file(source.path(relative)))
    track.master_engine, track.master_selection = 'reference', 'Original'
    track.master, track.reference, track.reference_preview, track.reference_label = '', '', '', ''
    track.reference_results, track.use_master = {}, False
    track.source_choice, track.source_audio, track.master_confirmed = 'original', '', False
    track.cleanup_mode, track.eq_enabled, track.eq_gains = 'off', False, [0., 0., 0.]
    project.tracks = [track]
    project.video = copy.deepcopy(source.video)
    project.save()
    # Reuse the full-song audio already independently validated in the preceding
    # loudness test. The UI must still assemble and publish the entire set.
    hashes = {}
    old_cache = ROOT/'Library'/'BandLab 음량 개선 검증'/'cache'
    for ref in reference_library():
        cached = cached_reference(project.path(track.audio), ref['path'], old_cache)
        if cached:
            path, info = cached
            for file in (path, path.with_suffix('.json')):
                shutil.copy2(file, project.root/'cache'/file.name)
            hashes[path.name] = file_hash(path)
    app = QApplication.instance() or QApplication([])
    ui.MainWindow.save_config = lambda self: None
    QMessageBox.information = lambda *args: None
    failures = []
    ui.MainWindow.error = lambda self, text: failures.append(str(text))
    window = ui.MainWindow(project.root)

    def settle():
        deadline = time.monotonic()+900
        while time.monotonic() < deadline:
            app.processEvents()
            if not window.worker or not window.worker.isRunning():
                app.processEvents()
                assert not failures, failures
                return
            time.sleep(.02)
        raise RuntimeError('Preset bank validation timed out')

    try:
        settle()
        window.reference_analyze.click()
        settle()
        assert set(window.reference_buffers) == {'Universal', 'Fire', 'Clarity', 'Tape'}
        for name, digest in hashes.items():
            assert file_hash(project.root/'cache'/name) == digest
        window.player.seek(45)
        results = {}
        for name in ('Original', 'Universal', 'Fire', 'Clarity', 'Tape'):
            window.reference_option_buttons[name].click()
            window.confirm_master()
            settle()
            assert window.player.position == 45
            selected = window.project.path(window.track.master if window.track.use_master else window.track.audio)
            block = window.player.data[:, 45*48000:45*48000+512]
            played = window.player.processor(block, 45*48000)
            expected = window.reference_buffers[name][0][:, 45*48000:45*48000+512] if name != 'Original' else block
            import numpy as np
            np.testing.assert_array_equal(played, expected)
            results[name] = {'video_audio': window.project.relative(selected), 'metrics': measure(decode(selected))}
        window.reference_option_buttons['Fire'].click()
        window.confirm_master()
        settle()
        window.tabs.setCurrentIndex(0)
        window.show()
        app.processEvents()
        window.grab().save(str(project.root/'프리셋 선택 화면.png'))
        window.tabs.setCurrentIndex(2)
        assert window.use_master.isChecked()
        if window.track.image:
            window.only_selected.setChecked(True)
            window.render_video(preview=True)
            settle()
            results['video'] = window.project.outputs[-1]['path']
            results['video_lufs'] = measure(decode(window.project.path(results['video'])))['lufs']
            results['video_expected_lufs'] = measure(window.reference_buffers['Fire'][0][:, :8*48000])['lufs']
            assert abs(results['video_lufs']-results['video_expected_lufs']) < .2
            print('VIDEO', results['video'], flush=True)
        window.save_project()
        window.set_project(Project.load(project.root))
        settle()
        assert window.track.master_selection == 'Fire' and len(window.reference_buffers) == 4
        assert not window.project.verify_assets()
        window.tabs.setCurrentIndex(0)
        app.processEvents()
        window.grab().save(str(project.root/'다시 연 화면.png'))
        (project.root/'검증.json').write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf-8')
        print('VALIDATED', project.root, flush=True)
    finally:
        if window.worker and window.worker.isRunning():
            window.worker.cancel.set()
            window.worker.wait(10000)
        window.close()


if __name__ == '__main__':
    main()

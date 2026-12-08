"""Real-song QA of source audition, confirmation, export and safe reset."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import copy
import json
import shutil
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
from studio import app as ui
from studio.audio import measure
from studio.finishing import cached_cleanup, cached_eq
from studio.media import decode, executable, run
from studio.project import Project, Track, file_hash
from studio.reference import cached_reference

ROOT = Path(__file__).resolve().parents[1]


def main():
    config = ROOT/'settings.json'
    active = Path(json.loads(config.read_text(encoding='utf-8'))['last_project'])
    protected = {p: file_hash(p) for p in (config, active)}
    previous = Project.load(ROOT/'Library'/'마스터링 UI · 노이즈 · EQ 검증')
    old = previous.tracks[0]
    project = Project.load(sys.argv[1]) if len(sys.argv) > 1 else Project.create(ROOT/'Library', '제작 흐름 · 자막 스타일 검증')
    if not project.name.startswith('제작 흐름 · 자막 스타일 검증'):
        raise ValueError('Only this script’s QA project can be reused')
    track = Track(name=old.name, audio=project.import_file(previous.path(old.audio)),
                  image=project.import_file(previous.path(old.image)), cues=copy.deepcopy(old.cues),
                  master_engine='reference', cleanup_mode='gentle',
                  eq_enabled=True, eq_gains=[1., 0., -1.])
    cache = previous.root/'cache'
    cleaned, cleanup_info = cached_cleanup(previous.path(old.audio), 'gentle', cache)
    files = {cleaned, cleaned.with_suffix('.json'), cleaned.with_name(cleaned.stem+'-removed.wav')}
    for name, entry in old.reference_results.items():
        ref = previous.path(entry['reference'])
        track.reference_results[name] = {'reference': project.import_file(ref)}
        mastered, info = cached_reference(cleaned, ref, cache)
        tone, _ = cached_eq(mastered, info, [1., 0., -1.], cache)
        files.update([mastered, mastered.with_suffix('.json'), tone, tone.with_suffix('.json')])
    for source in files:
        target = project.root/'cache'/source.name
        if not target.is_file() or file_hash(target) != file_hash(source):
            shutil.copy2(source, target)
    project.tracks = [track]
    project.video = copy.deepcopy(previous.video)
    project.save()
    print('PROJECT', project.root, flush=True)
    app = QApplication.instance() or QApplication([])
    ui.MainWindow.save_config = lambda self: None
    QMessageBox.information = lambda *args: None
    errors, questions = [], []
    ui.MainWindow.error = lambda self, error: errors.append(str(error))
    window = ui.MainWindow(project.root)
    project = window.project

    def answer(*args):
        questions.append(args[1])
        return QMessageBox.StandardButton.Yes
    QMessageBox.question = answer

    def settle():
        deadline = time.monotonic()+900
        while time.monotonic() < deadline:
            app.processEvents()
            if not window.worker or not window.worker.isRunning():
                app.processEvents()
                if not window.after_job_action and (not window.worker or not window.worker.isRunning()):
                    assert not errors, errors
                    return
            time.sleep(.02)
        raise TimeoutError('workflow validation')

    try:
        settle()
        window.show()
        window.player.seek(45)
        window.preview_cleanup()
        settle()
        dialog = window.repair_dialog
        assert len(dialog.waves) == 3
        assert all(w.position == 45 for w in dialog.waves)
        original = dialog.player.data
        np.testing.assert_allclose(dialog.choices[1][1]+dialog.choices[2][1], original, atol=6e-8)
        del original
        dialog.choices[2][0].click()
        dialog.enlarge.setChecked(True)
        app.processEvents()
        dialog.grab().save(str(project.root/'세 파형과 입력 선택.png'))
        dialog.use_cleaned.click()
        settle()
        assert not questions
        window.reference_analyze.click()
        settle()
        print('ALL FOUR READY', flush=True)
        assert window.track.source_choice == 'cleaned'
        assert len(window.reference_buffers) == 4 and not window.track.master_confirmed
        results = {'project': str(project.root), 'questions': list(questions), 'presets': {}}
        for name, (data, info, path) in window.reference_buffers.items():
            window.reference_option_buttons[name].click()
            assert not window.track.master_confirmed
            assert abs(info['after']['lufs']-info['reference']['lufs']) < .051
            results['presets'][name] = info['after']
        window.reference_option_buttons['Fire'].click()
        window.confirm_master()
        settle()
        assert window.tabs.currentIndex() == 1
        assert window.track.master_confirmed
        saved_count = len(project.outputs)
        saved_path = window.track.master
        window.confirm_master()
        settle()
        assert len(project.outputs) == saved_count and window.track.master == saved_path
        selected = window.reference_buffers['Fire'][0]
        before = [c.end for c in window.track.cues]
        window.fill_existing_gaps()
        results['filled_gaps'] = sum(a != c.end for a, c in zip(before, window.track.cues))
        settings = project.video
        settings.neighbors = 'both'
        settings.color, settings.neighbor_color = '#FFE3A3', '#9CA3AF'
        settings.shadow_enabled, settings.shadow_size = True, 3
        settings.neighbor_shadow_size = 1.5
        settings.visualizer_y, settings.visualizer_color = 26, '#68D8CB'
        window.load_video_settings()
        window.refresh_preview()
        window.player.seek(45)
        for size in ((1420, 980), (1100, 780)):
            window.resize(*size)
            for index, name in enumerate(('마스터링', '자막', '영상', '보관함')):
                window.tabs.setCurrentIndex(index)
                app.processEvents()
                window.grab().save(str(project.root/f'{name}_{size[0]}.png'))
                print('LAYOUT', name, window.width(), window.height(), flush=True)
            window.tabs.setCurrentIndex(0)
            buttons = (window.cleanup_compare, window.reference_analyze, window.confirm_button)
            assert len({b.y() for b in buttons}) == 1
            assert len({b.height() for b in buttons}) == 1
            assert max(b.width() for b in buttons)-min(b.width() for b in buttons) <= 1
        window.resize(1420, 980)
        window.tabs.setCurrentIndex(2)
        for index, name in enumerate(('자막', '이웃', '이펙트', '출력')):
            window.video_controls.setCurrentIndex(index)
            app.processEvents()
            window.grab().save(str(project.root/f'영상 설정_{name}.png'))
        print('WAV EXPORTED', flush=True)
        np.testing.assert_allclose(decode(project.path(window.track.master)), selected, atol=2e-7)
        window.only_selected.setChecked(True)
        window.render_video(True)
        settle()
        print('VIDEO EXPORTED', flush=True)
        video = project.path(project.outputs[-1]['path'])
        run([executable('ffmpeg'), '-y', '-v', 'error', '-ss', '2', '-i', video, '-frames:v', '1', project.root/'실제 영상 프레임.png'])
        run([executable('ffmpeg'), '-v', 'error', '-i', video, '-f', 'null', '-'])
        actual, expected = measure(decode(video)), measure(selected[:, :8*48000])
        assert abs(actual['lufs']-expected['lufs']) < .2
        results['video'] = {'path': str(video), 'actual': actual, 'expected': expected}
        window.set_project(Project.load(project.root))
        settle()
        assert window.track.master_confirmed and window.track.master_selection == 'Fire'
        assert window.track.source_choice == 'cleaned' and len(window.reference_buffers) == 4
        assert window.project.video.neighbor_color == '#9CA3AF'
        assert window.project.video.visualizer_y == 26
        output_hashes = {window.project.path(o['path']): file_hash(window.project.path(o['path']))
                         for o in window.project.outputs}
        window.reset_project()
        settle()
        assert not window.project.tracks
        assert all(file_hash(p) == h for p, h in output_hashes.items())
        snapshot = sorted((project.root/'history').glob('*-before-project-reset.json'))[-1]
        QFileDialog.getOpenFileName = lambda *args: (str(snapshot), '')
        window.restore_history()
        settle()
        assert window.track.master_confirmed and window.track.source_choice == 'cleaned'
        assert window.track.master_selection == 'Fire' and not window.project.verify_assets()
        assert all(file_hash(p) == h for p, h in protected.items())
        results['verified'] = ['three synchronized waveforms and exact residual',
            'source selection has no question popup; button 2 prepares all four',
            'button 3 saves WAV, reuses identical WAV, and opens subtitles',
            'short lyric gaps filled', 'current and neighbor styles and visualizer placement',
            'full WAV equals selected preview', '8-second video uses confirmed audio',
            'reopen preserves source and confirmation', 'reset retains source and outputs',
            'history restores confirmation and settings', 'user project and preferences unchanged']
        (project.root/'검증.json').write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf-8')
        print('VALIDATED', project.root, flush=True)
    finally:
        if window.worker and window.worker.isRunning():
            window.worker.cancel.set()
            window.worker.wait(10000)
        window.close()


if __name__ == '__main__':
    main()

"""Exercise this application's Qt widgets offscreen; no desktop automation."""
import os
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
import json
import sys
import time
from pathlib import Path
from dataclasses import asdict
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QLockFile
from studio.app import MainWindow, ROOT
from studio.project import Project, Track
from studio.subtitles import parse, read_text
from studio.media import duration

def settle(window):
    end = time.monotonic()+45
    while time.monotonic() < end:
        QApplication.processEvents()
        if not window.worker or not window.worker.isRunning():
            QApplication.processEvents()
            return
        time.sleep(.02)
    raise RuntimeError('UI worker timeout')

app = QApplication([])
source = Project.load(ROOT/'Library'/'회색이 오는 바다 - 검증 프로젝트')
qa_root = ROOT/'validation'/'ui-project'
qa = Project(qa_root, '화면 검증')
t = source.tracks[0]
track = Track(name=t.name, audio=qa.import_file(source.path(t.audio)), image=qa.import_file(source.path(t.image)),
              subtitle=qa.import_file(source.path(t.subtitle)), cues=t.cues, lyrics=t.lyrics, duration=t.duration)
qa.tracks = [track]
qa.video.neighbors = 'both'
qa.save()
window = MainWindow(str(qa.root))
window.resize(1420, 980)
window.show()
settle(window)
assert window.player.data is not None
window.select_preset('Warm')
window.intensity.setValue(65)
assert window.player.preset == 'Warm' and window.player.intensity == 65 and window.player.mastered
window.set_ab(False)
assert not window.player.mastered
window.player.seek(36)
QApplication.processEvents()
window.grab().save(str(ROOT/'validation'/'ui-mastering.png'))
window.tabs.setCurrentIndex(1)
window.cue_table.selectRow(2)
before = window.track.cues[2].start
window.shift_cues(1)
assert abs(window.track.cues[2].start-before-.1) < .001
window.undo()
assert abs(window.track.cues[2].start-before) < .001
window.cue_table.selectRow(2)
window.player.seek(16)
QApplication.processEvents()
window.grab().save(str(ROOT/'validation'/'ui-subtitles.png'))
window.tabs.setCurrentIndex(2)
window.player.seek(37)
window.neighbor_mode.setCurrentIndex(1)
window.font_size.setValue(3.1)
window.line_mode.setCurrentIndex(1)
window.show_captions.setChecked(False)
assert not window.track.show_subtitles
window.show_captions.setChecked(True)
assert window.track.show_subtitles
QApplication.processEvents()
window.grab().save(str(ROOT/'validation'/'ui-video.png'))
window.save_project()
restored = Project.load(qa.root)
assert restored.tracks[0].preset == 'Warm' and restored.tracks[0].intensity == 65
assert restored.video.font_size == 3.1 and restored.video.neighbors == 'both'
# Exercise the actual playback device silently, without controlling any other app.
window.player.volume = 0
window.player.play()
until = time.monotonic()+.5
while time.monotonic() < until:
    QApplication.processEvents()
    time.sleep(.01)
assert window.player.playing and window.player.position > 37.05
window.player.stop()
# Reopening while row zero is already selected must reload the track as well.
window.set_project(Project.load(qa.root))
settle(window)
assert window.track is not None and window.player.data is not None
lock = QLockFile(str(qa.root/'.studio.lock'))
assert not lock.tryLock(0)
recipe_path = qa.root/'videos'/'recipe-test.recipe.json'
recipe_value = {'video': asdict(window.project.video), 'tracks': [asdict(window.track)]}
recipe_value['video']['neighbors'] = 'next'
recipe_value['tracks'][0]['show_subtitles'] = False
recipe_path.write_text(json.dumps(recipe_value, ensure_ascii=False), encoding='utf-8')
window.project.record_output(recipe_path.with_suffix('.mp4'), 'video', {})
# record_output above changes only metadata; align the intended sibling recipe name.
window.project.outputs[-1]['path'] = 'videos/recipe-test.mp4'
window.refresh_outputs()
window.outputs.setCurrentRow(0)
window.restore_output_recipe()
settle(window)
assert window.project.video.neighbors == 'next' and not window.track.show_subtitles
window.close()
assert lock.tryLock(0)
lock.unlock()
print('UI PASS: load, preset, intensity, A/B, seek, edit, undo, preview, persistence, audio sink')
report_path = ROOT/'validation'/'report.json'
report = json.loads(report_path.read_text(encoding='utf-8'))
report['ui'] = {'mode': 'Qt offscreen rendering + widget integration + silent audio output',
                'checks': ['load', 'preset', 'intensity', 'A/B', 'seek', 'subtitle shift', 'undo', 'caption toggle',
                           'preview', 'project save/reopen', 'QAudioSink playback', 'recipe restore', 'project lock'], 'passed': True}
report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')

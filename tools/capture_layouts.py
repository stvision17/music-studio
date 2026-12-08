"""Refresh UI screenshots of the isolated, already rendered QA project."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog
from studio.app import MainWindow, ROOT
from studio.subtitles import parse, read_text

project = ROOT/'Library'/'제작 흐름 · 자막 스타일 검증'
MainWindow.save_config = lambda self: None
errors = []
MainWindow.error = lambda self, text: errors.append(str(text))
app = QApplication([])
window = MainWindow(project)
window.show()
deadline = time.monotonic()+120
while window.worker and window.worker.isRunning():
    app.processEvents()
    if time.monotonic() > deadline:
        raise TimeoutError('decode')
    time.sleep(.02)
app.processEvents()
assert not errors, errors
window.lyrics.setPlainText('\n'.join(c.text for c in window.track.cues))
if not any(o['kind'] == 'subtitle' for o in window.project.outputs):
    window.save_srt()
    restored = parse(read_text(window.project.path(window.project.outputs[-1]['path'])))
    assert [(c.start, c.end) for c in restored] == [(c.start, c.end) for c in window.track.cues]
window.player.seek(45)
for size in ((1420, 980), (1100, 780)):
    window.resize(*size)
    for index, name in enumerate(('마스터링', '자막', '영상', '보관함')):
        window.tabs.setCurrentIndex(index)
        app.processEvents()
        if index == 0:
            window.master_scroll.ensureWidgetVisible(window.reference_option_buttons['Fire'], 0, 16)
            app.processEvents()
        window.grab().save(str(project/f'{name}_{size[0]}.png'))
        assert window.size().width() == size[0] and window.size().height() == size[1]
window.resize(1420, 980)
window.tabs.setCurrentIndex(2)
for index, name in enumerate(('자막', '이웃', '이펙트', '출력')):
    window.video_controls.setCurrentIndex(index)
    app.processEvents()
    window.grab().save(str(project/f'영상 설정_{name}.png'))
def capture_subtitle_library():
    dialog = window.findChild(QDialog)
    dialog.grab().save(str(project/'작업한 자막 불러오기.png'))
    dialog.reject()
QTimer.singleShot(100, capture_subtitle_library)
window.choose_subtitle_version()
window.close()
print('LAYOUTS VERIFIED', flush=True)

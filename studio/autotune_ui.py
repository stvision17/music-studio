"""Self-contained stem preparation dialog; imports only a finished mix."""
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QFormLayout, QLineEdit,
    QFileDialog, QComboBox, QSlider, QProgressBar, QMessageBox, QWidget)

from . import autotune, media
from . import vocal_plugins
from .widgets import AudioPlayer


class AutotuneDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        from .app import button, label, row, spin
        self.setWindowTitle('오토튠용 음원 등록 · 보컬 + 반주')
        self.resize(780, 650)
        self.paths = ['', '']
        self.worker = None
        self.result = None
        self.output = None
        self.player = AudioPlayer(self)
        self.player.error.connect(self.error)
        layout = QVBoxLayout(self)
        layout.addWidget(label('보컬 보정 → 비교 듣기 → 합성 음원 등록', 'heading'))
        layout.addWidget(label('같은 곡의 보컬과 반주 WAV를 선택하세요. 앞부분의 무음은 유지됩니다.\n플러그인의 실제 보컬 보정 엔진을 사용합니다. 자연스럽게 설정도 엔진마다 결과가 다르므로 비교하세요.'))
        self.controls = QWidget()
        body = QVBoxLayout(self.controls)
        body.setContentsMargins(0, 0, 0, 0)
        self.name = QLineEdit()
        form = QFormLayout()
        form.addRow('곡 이름', self.name)
        self.engine = QComboBox()
        self.engine.addItem('원본 · 보정 없음', 'original')
        for value, title in vocal_plugins.NAMES.items():
            installed = vocal_plugins.find_plugin(value) is not None
            self.engine.addItem(title+('' if installed else ' · 설치 필요'), value)
        self.path_labels = []
        for index, title in enumerate(['보컬 WAV', '반주 WAV']):
            field = QLineEdit()
            field.setReadOnly(True)
            self.path_labels.append(field)
            form.addRow(title, row(field, button('파일 선택', lambda checked=False, i=index: self.choose(i))))
        self.key = QComboBox()
        self.key.addItems(['C', 'C♯', 'D', 'D♯', 'E', 'F', 'F♯', 'G', 'G♯', 'A', 'A♯', 'B'])
        self.scale = QComboBox()
        for title, value in [('반음계 · 키를 모를 때', 'chromatic'), ('장조', 'major'), ('단조', 'minor')]:
            self.scale.addItem(title, value)
        form.addRow('키 / 스케일', row(self.key, self.scale))
        self.strength = QComboBox()
        for title, value in [('자연스럽게', .65), ('강하게', .9), ('오토튠 효과', 1.), ('보정 없음 · 합성만', 0.)]:
            self.strength.addItem(title, value)
        form.addRow('보정 강도', self.strength)
        self.vocal_gain = spin(-24, 6, 0, .5)
        self.backing_gain = spin(-24, 6, 0, .5)
        self.vocal_gain.setSuffix(' dB'); self.backing_gain.setSuffix(' dB')
        form.addRow('보컬 / 반주 음량', row(self.vocal_gain, self.backing_gain))
        body.addLayout(form)
        self.process_button = button('두 엔진 한 번에 보정 · Graillon + MAutoPitch', self.process, True)
        body.addWidget(self.process_button)
        layout.addWidget(self.controls)
        layout.addLayout(row(label('비교 / 등록할 결과'), self.engine))
        self.engine.currentIndexChanged.connect(self.select_result)
        self.audition = QComboBox()
        self.audition.addItems(['반주와 함께', '보컬만'])
        self.audition.currentIndexChanged.connect(self.switch_audio)
        self.play_button = button('재생 / 일시정지', self.toggle_play)
        layout.addLayout(row(self.audition, self.play_button))
        self.seek = QSlider(Qt.Orientation.Horizontal)
        self.seek.setRange(0, 1000)
        self.seek.sliderReleased.connect(lambda: self.player.seek(self.seek.value()/1000*self.player.duration))
        self.player.positionChanged.connect(self.position_changed)
        layout.addWidget(self.seek)
        self.time_label = label('00:00 / 00:00')
        layout.addWidget(self.time_label)
        self.note = label('두 파일을 선택하고 보정을 실행하세요. 설정을 바꾸면 다시 보정해야 합니다.')
        layout.addWidget(self.note)
        self.progress = QProgressBar()
        layout.addWidget(self.progress)
        self.register_button = button('음원 등록 · 합성하여 기존 작업 시작', self.register, True)
        self.cancel_button = button('닫기', self.reject)
        layout.addLayout(row(self.register_button, self.cancel_button))
        for widget in [self.key, self.scale, self.strength]: widget.currentIndexChanged.connect(self.invalidate)
        for widget in [self.vocal_gain, self.backing_gain]: widget.valueChanged.connect(self.invalidate)
        self.name.textChanged.connect(self.update_buttons)
        self.update_buttons()

    def error(self, message):
        QMessageBox.warning(self, '오토튠', str(message))

    def choose(self, index):
        path, _ = QFileDialog.getOpenFileName(self, '보컬 WAV' if index == 0 else '반주 WAV',
                                             str(Path(self.paths[index]).parent) if self.paths[index] else '', 'WAV (*.wav)')
        if path: self.set_path(index, path)

    def set_path(self, index, path):
        self.paths[index] = str(path)
        self.path_labels[index].setText(str(path))
        if not self.name.text().strip(): self.name.setText(Path(path).parent.name.removesuffix(' Stems'))
        self.invalidate()

    def invalidate(self, *_):
        self.player.stop()
        self.player.data = None
        self.result = None
        self.results = {}
        self.note.setText('파일 또는 설정이 변경되었습니다. 보컬 보정을 실행하세요.')
        self.update_buttons()

    def update_buttons(self, *_):
        busy = self.worker is not None
        self.controls.setEnabled(not busy)
        self.key.setEnabled(not busy and self.scale.currentData() != 'chromatic')
        self.process_button.setEnabled(not busy and all(self.paths))
        self.register_button.setEnabled(not busy and self.result is not None and bool(self.name.text().strip()))
        self.play_button.setEnabled(not busy and self.result is not None)
        self.audition.setEnabled(not busy and self.result is not None)
        self.engine.setEnabled(not busy and self.result is not None)
        self.seek.setEnabled(not busy and self.result is not None)
        self.cancel_button.setText('작업 취소' if busy else '닫기')

    def run_job(self, fn, done):
        from .app import Worker
        self.player.stop()
        self.pending = None
        self.failure = None
        self.worker = Worker(fn, self)
        self.worker.progress.connect(self.progress.setValue)
        self.worker.result.connect(lambda value: setattr(self, 'pending', value))
        self.worker.failed.connect(lambda message: setattr(self, 'failure', message))
        def finished():
            worker = self.worker
            self.worker = None
            worker.deleteLater()
            if self.failure:
                self.note.setText(self.failure)
                self.error(self.failure)
            elif self.pending is not None:
                done(self.pending)
            self.update_buttons()
        self.worker.finished.connect(finished)
        self.progress.setValue(0)
        self.update_buttons()
        self.worker.start()

    def settings(self):
        return dict(key=self.key.currentIndex(), scale=self.scale.currentData(), strength=self.strength.currentData(),
                    vocal_db=self.vocal_gain.value(), backing_db=self.backing_gain.value(), engine=self.engine.currentData())

    def process(self):
        if self.worker or not all(self.paths): return
        if Path(self.paths[0]).resolve() == Path(self.paths[1]).resolve():
            self.error('보컬과 반주는 서로 다른 파일을 선택하세요.'); return
        self.result = None
        paths, settings = self.paths.copy(), self.settings()
        self.results = {}
        self.note.setText('보컬 음정을 분석하고 보정하는 중입니다. 파일 전체를 처리합니다.')
        def work(progress, cancel):
            vocal, backing = [media.decode(path, cancel=cancel) for path in paths]
            if not vocal.size or not backing.size: raise ValueError('비어 있는 음원입니다.')
            results = {}
            signals = {'original': (vocal, {'engine': 'original'})}
            for index, engine in enumerate(vocal_plugins.NAMES):
                corrected, report = vocal_plugins.process(vocal, engine, key=settings['key'],
                    scale=settings['scale'], strength=settings['strength'],
                    progress=lambda p, i=index: progress(.1+.4*(i+p)), cancel=cancel)
                signals[engine] = corrected, report
            # Common gain for all comparisons, never independently normalize
            # each engine. Pad vocals too so switching modes keeps the cursor.
            length = max(vocal.shape[1], backing.shape[1])
            for engine, (corrected, report) in signals.items():
                mixed, _ = autotune.mix(corrected, backing, settings['vocal_db'], settings['backing_db'], gain=1.)
                solo = np.pad(corrected, ((0, 0), (0, length-corrected.shape[1])))*10**(settings['vocal_db']/20)
                results[engine] = dict(corrected=corrected, after=mixed, solo=solo,
                    settings=dict(settings, engine=engine, plugin_report=report))
            gain = min(1., .94/max(max(float(np.max(abs(v[k]))), 1e-9)
                                  for v in results.values() for k in ('after', 'solo')))
            for value in results.values():
                value['after'] *= gain
                value['solo'] *= gain
                value['gain'] = gain
                value['settings']['comparison_gain'] = gain
                value['length_difference'] = abs(vocal.shape[1]-backing.shape[1])/autotune.RATE
            progress(1)
            return results
        def done(results):
            self.results = results
            self.select_result()
            self.note.setText('두 엔진 처리 완료 · 원본 / Graillon / MAutoPitch를 같은 위치에서 비교하세요.\n'
                '위에서 선택한 결과로 등록됩니다. 비교 게인은 공통이며 짧은 파일의 끝은 무음으로 채웁니다.')
        self.run_job(work, done)

    def select_result(self, *_):
        results = getattr(self, 'results', {})
        if self.worker or not results: return
        self.result = results[self.engine.currentData()]
        self.switch_audio()
        self.register_button.setText(f'음원 등록 · {self.engine.currentText()} 선택')
        self.update_buttons()

    def switch_audio(self, *_):
        if self.result is None: return
        position, playing = self.player.position, self.player.playing
        data = self.result['after' if self.audition.currentIndex() == 0 else 'solo']
        self.player.load(data, {'lufs': -18})
        self.player.seek(min(position, self.player.duration))
        if playing: self.player.play()

    def position_changed(self, seconds):
        if not self.seek.isSliderDown(): self.seek.setValue(round(1000*seconds/max(self.player.duration, .01)))
        duration = int(self.player.duration)
        self.time_label.setText(f'{int(seconds)//60:02}:{int(seconds)%60:02} / {duration//60:02}:{duration%60:02}')

    def toggle_play(self):
        if self.player.playing: self.player.stop()
        else: self.player.play()

    def register(self):
        if self.worker or self.result is None: return
        value, name, paths = self.result, self.name.text().strip(), self.paths.copy()
        if not name: return
        root = self.parent().project.root
        def work(progress, cancel):
            output = autotune.save_bundle(root, name, *paths, value['corrected'], value['after'], value['settings'], cancel)
            progress(1)
            return output
        def done(output):
            self.output = output
            self.player.stop()
            self.accept()
        self.run_job(work, done)

    def reject(self):
        if self.worker:
            self.worker.cancel.set()
            self.note.setText('현재 처리 구간이 끝나면 취소합니다.')
            return
        self.player.stop()
        super().reject()

    def closeEvent(self, event):
        if self.worker:
            self.reject(); event.ignore()
        else:
            self.player.stop(); event.accept()

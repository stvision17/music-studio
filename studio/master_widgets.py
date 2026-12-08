"""Scalable icons and focused mastering controls, with keyboard accessibility."""
from __future__ import annotations

from PySide6.QtCore import Qt, QRectF, QByteArray, QSize, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QFont, QPixmap, QIcon
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QPushButton, QDial, QDialog, QVBoxLayout, QHBoxLayout, QLabel, QSlider, QCheckBox

from .widgets import AudioPlayer, Waveform


PRESET_ART = {
    'External': ('#98d7b4', '외부파일', '매칭 마스터링',
                 '<path d="M5 14h15l4 5h19v20H5Z"/><path d="M27 8v19m-6-6 6 6 6-6"/>'),
    'Original': ('#a5b4cc', '원본', '효과 없는 원음',
                 '<path d="M8 22v4m7-12v20m7-26v32m7-24v16m7-20v24m7-14v4"/>'),
    'Universal': ('#ba96ff', 'Universal', '균형 잡힌 사운드',
                  '<circle cx="24" cy="24" r="17"/><ellipse cx="24" cy="24" rx="8" ry="17"/><path d="M7 24h34M10 15h28M10 33h28"/>'),
    'Fire': ('#ff846b', 'Fire', '힘 있고 밀도 있게',
             '<path d="M27 4c3 12-8 12-5 22 4-1 6-5 7-9 8 6 11 12 7 19-6 11-23 8-24-3-2-11 10-16 15-29Z"/><path d="M24 29c-8 9-4 14 2 13 7-2 4-8-2-13Z"/>'),
    'Clarity': ('#66c8ef', 'Clarity', '맑고 선명하게',
                '<path d="m6 18 9-10h18l9 10-18 23L6 18Zm0 0h36M15 8l9 33 9-33M15 8l9 10 9-10"/>'),
    'Tape': ('#ecc071', 'Tape', '따뜻하고 부드럽게',
             '<rect x="5" y="11" width="38" height="28" rx="5"/><rect x="10" y="16" width="28" height="12" rx="6"/><circle cx="16" cy="22" r="3"/><circle cx="32" cy="22" r="3"/><path d="m14 39 3-7h14l3 7M6 7h36"/>'),
}
GENERIC_ART = ('#98d7b4', 'Reference', '내 기준 음원',
               '<path d="M12 36V12l24-5v24M12 20l24-5"/><ellipse cx="8" cy="36" rx="5" ry="4"/><ellipse cx="32" cy="31" rx="5" ry="4"/>')


def art(name):
    return PRESET_ART.get(name, (GENERIC_ART[0], name, GENERIC_ART[2], GENERIC_ART[3]))


def renderer(name):
    color, _, _, paths = art(name)
    return QSvgRenderer(QByteArray(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48"><g fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{paths}</g></svg>'.encode()))


def preset_icon(name):
    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer(name).render(painter)
    painter.end()
    return QIcon(pixmap)


class PresetCard(QPushButton):
    def __init__(self, name, callback):
        super().__init__()
        self.name = name
        self.color, self.title, self.subtitle, _ = art(name)
        self.svg = renderer(name)
        self.ready = name == 'Original'
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumSize(110, 138)
        self.setAccessibleName(self.title)
        self.setToolTip(self.title+' · '+self.subtitle)
        self.clicked.connect(callback)

    def sizeHint(self):
        return QSize(155, 138)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        selected = self.isChecked()
        background = QColor('#211e35' if selected else '#171d29')
        border = QColor(self.color if selected or self.underMouse() else '#30384a')
        p.setBrush(background)
        p.setPen(QPen(border, 1.5 if selected else 1))
        p.drawRoundedRect(QRectF(1, 1, self.width()-2, self.height()-2), 13, 13)
        p.setOpacity(1 if self.isEnabled() else .55)
        self.svg.render(p, QRectF((self.width()-45)/2, 17, 45, 45))
        p.setPen(QColor('#f0edf9'))
        p.setFont(QFont('Malgun Gothic', 11, QFont.Weight.Bold))
        title = p.fontMetrics().elidedText(self.title, Qt.TextElideMode.ElideRight, self.width()-12)
        p.drawText(QRectF(6, 69, self.width()-12, 24), Qt.AlignmentFlag.AlignCenter, title)
        p.setFont(QFont('Malgun Gothic', 9))
        p.setPen(QColor('#a8b2c5'))
        p.drawText(QRectF(3, 94, self.width()-6, 19), Qt.AlignmentFlag.AlignCenter, self.subtitle)
        p.setPen(QColor(self.color if selected else '#748199'))
        status = ('WAV 불러오기' if self.name == 'External' and self.property('needsFile') else
                  '선택됨' if selected else ('바로 듣기' if self.ready else '클릭해 마스터링' if self.isEnabled() else '대기 중'))
        p.drawText(QRectF(3, 116, self.width()-6, 17), Qt.AlignmentFlag.AlignCenter, status)
        if self.hasFocus():
            p.setPen(QPen(QColor('#ffffff'), 1, Qt.PenStyle.DotLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(5, 5, self.width()-10, self.height()-10), 10, 10)


class EqDial(QDial):
    def __init__(self, name):
        super().__init__()
        self.setRange(-6, 6)  # half-dB steps
        self.setFixedSize(82, 82)
        self.setAccessibleName(name+' EQ, -3에서 +3 데시벨')
        self.setToolTip('드래그 또는 방향키로 0.5 dB씩 조절 · 두 번 클릭하면 0 dB')
        self.setNotchesVisible(True)
        self.setWrapping(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseDoubleClickEvent(self, event):
        self.setValue(0)
        event.accept()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(1 if self.isEnabled() else .35)
        rect = QRectF(9, 9, 64, 64)
        p.setPen(QPen(QColor('#3c455c'), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(rect, 225*16, -270*16)
        value = self.value()/2
        p.setPen(QPen(QColor('#bea2ff'), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(rect, 90*16, round(-value*45*16))
        p.setBrush(QColor('#232b3d'))
        p.setPen(QPen(QColor('#526079' if self.hasFocus() else '#343e53'), 1))
        p.drawEllipse(QRectF(16, 16, 50, 50))
        p.setPen(QColor('#eee7ff'))
        p.setFont(QFont('Malgun Gothic', 11, QFont.Weight.Bold))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, f'{value:+.1f}' if value else '0')


class RepairAudition(QDialog):
    """Three synchronized signals; listening is separate from choosing the input."""
    sourceChosen = Signal(str)

    def __init__(self, parent, original, cleaned, removed, before, after):
        super().__init__(parent)
        self.setWindowTitle('노이즈 정리 비교 · Deshimmer')
        self.resize(900, 650)
        self.setMinimumSize(700, 600)
        self.player = AudioPlayer(self)
        self.player.reference_mode = True
        self.player.load(original, before)
        self.player.volume = parent.player.volume
        self.player.error.connect(parent.error)
        self.player.loop = True
        layout = QVBoxLayout(self)
        title = QLabel('고역의 거친 소리를 줄이되, 음악은 남겨두세요.')
        title.setStyleSheet('font-size: 18px; font-weight: 700;')
        layout.addWidget(title)
        note = QLabel('파형을 클릭하면 세 신호가 같은 시간으로 이동합니다. 재생 버튼으로 소리를 비교하세요.\n제거된 성분에 보컬·심벌이 크게 들리면 강도를 낮추세요. 아래에서 마스터링에 사용할 음원을 선택합니다.')
        note.setWordWrap(True)
        layout.addWidget(note)
        self.choices = []
        self.waves = []
        for name, data, waveform_data in [('원본', None, original), ('정리본', cleaned, cleaned),
                                           ('제거된 성분', removed, removed)]:
            header = QHBoxLayout()
            button = QPushButton(name+' 듣기')
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, d=data: self.choose(d, after))
            self.choices.append((button, data))
            header.addWidget(button)
            if name == '제거된 성분':
                self.enlarge = QCheckBox('파형만 ×100 확대 (재생 음량 그대로)')
                self.enlarge.toggled.connect(self.enlarge_residual)
                header.addWidget(self.enlarge)
            else:
                stats = before if data is None else after
                header.addWidget(QLabel(f"{stats['lufs']} LUFS · 파형 1×"))
            header.addStretch()
            layout.addLayout(header)
            wave = Waveform()
            wave.cue_lane = False
            wave.setMinimumHeight(80)
            wave.setMaximumHeight(100)
            wave.set_audio(waveform_data)
            wave.setToolTip('클릭해서 공통 재생 위치 이동 · 세 파형은 같은 진폭 축입니다.')
            wave.seek.connect(self.player.seek)
            self.player.positionChanged.connect(wave.set_position)
            self.waves.append(wave)
            layout.addWidget(wave, 1)
        self.wave = self.waves[0]
        self.time = QLabel('')
        self.player.positionChanged.connect(lambda value: self.time.setText(
            f'{int(value)//60:02}:{int(value)%60:02} / {int(self.player.duration)//60:02}:{int(self.player.duration)%60:02} · 끝에서 반복'))
        play = QPushButton('▶ 재생')
        play.clicked.connect(self.player.toggle)
        self.player.stateChanged.connect(lambda active: play.setText('Ⅱ 일시 정지' if active else '▶ 재생'))
        controls = QHBoxLayout()
        controls.addWidget(play)
        controls.addWidget(self.time)
        controls.addWidget(QLabel('볼륨'))
        volume = QSlider(Qt.Orientation.Horizontal)
        volume.setRange(0, 100)
        volume.setValue(round(self.player.volume*100))
        volume.valueChanged.connect(lambda n: setattr(self.player, 'volume', n/100))
        controls.addWidget(volume)
        close = QPushButton('비교 닫기')
        close.clicked.connect(self.accept)
        controls.addWidget(close)
        layout.addLayout(controls)
        selection = QHBoxLayout()
        self.use_original = QPushButton('이 원본으로 진행')
        self.use_cleaned = QPushButton('이 정리본으로 진행')
        self.use_cleaned.setObjectName('primary')
        self.use_original.clicked.connect(lambda: self.commit('original'))
        self.use_cleaned.clicked.connect(lambda: self.commit('cleaned'))
        selection.addWidget(self.use_original)
        selection.addWidget(self.use_cleaned)
        layout.addLayout(selection)
        self.finished.connect(self.release_audio)
        self.choose(None, after)
        self.player.seek(min(parent.player.position, self.player.duration))

    def choose(self, data, stats):
        self.player.rendered = data
        self.player.rendered_metrics = stats
        self.player.mastered = data is not None
        self.player.configure()
        for button, value in self.choices:
            button.setChecked(value is data)
        for wave, (_, value) in zip(self.waves, self.choices):
            wave.setStyleSheet('border: 1px solid #b397f4;' if value is data else 'border: 1px solid #30384a;')

    def enlarge_residual(self, enabled):
        self.waves[2].display_gain = 100 if enabled else 1
        self.waves[2].update()

    def commit(self, choice):
        self.player.stop()
        self.accept()
        self.sourceChosen.emit(choice)

    def release_audio(self, *_):
        # A closed dialog may still be held by MainWindow. Release full-song
        # arrays before generating the four mastered versions.
        self.player.stop()
        self.player.data = self.player.rendered = None
        self.player.processor = self.player.previous_processing = None
        self.choices.clear()

from __future__ import annotations

import copy
import json
import math
import os
import sys
import threading
import traceback
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal, QTimer, QUrl, QLockFile, QSize
from PySide6.QtGui import QFont, QFontDatabase, QDesktopServices, QKeySequence, QShortcut, QColor
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QListWidget, QTabWidget, QFrame, QGroupBox, QSlider, QComboBox,
    QCheckBox, QFileDialog, QMessageBox, QLineEdit, QPlainTextEdit, QTableWidget,
    QTableWidgetItem, QHeaderView, QAbstractItemView, QSplitter, QDoubleSpinBox, QSpinBox,
    QProgressBar, QInputDialog, QFontComboBox, QColorDialog, QScrollArea, QFormLayout, QSizePolicy,
    QDialog, QStyledItemDelegate, QTabBar)

from .project import Project, Track, Cue, safe_name, unique_path, ensure_profiles, file_hash, track_from_record
from .production_ui import ProductionUI
from .library_ui import LibraryUI
from .title_ui import TitleUI
from .mastering_ui import MasteringUI, EXTERNAL
from .workflow import subtitles_ready, video_ready, progress_label
from .confirmation import confirm_wav
from .audio_retention import discard_alternatives
from .subtitle_library import subtitle_versions
from .audio import PRESETS, measure, export_master
from .reference import (reference_library, prepare_reference_set, export_reference, export_original,
                        cached_reference)
from .media import decode, Cancelled
from .subtitles import read_text, parse, seconds, timestamp, validate, write_srt, shift, align_lyrics, clamp_ends, layout_text, fill_short_gaps
from .video import render, canvas_size, output_size
from .captions import font_pixels, PT_TO_PX
from .caption_preferences import caption_style, apply_caption_style
from .video_preferences import video_options, apply_video_options
from .video_templates import VideoTemplatesUI, RecentSettingsCombo
from .playlist_groups_ui import PlaylistGroupsUI
from .widgets import AudioPlayer, Waveform, VideoCanvas
from .master_widgets import PresetCard, EqDial, RepairAudition, preset_icon
from .finishing import (CLEANUP_MODES, cached_cleanup, prepare_cleanup, cached_eq,
                        prepare_eq, normalized_eq)

ROOT = Path(__file__).resolve().parent.parent
AUDIO_FILTER = '음원 (*.wav *.mp3 *.flac *.m4a *.aac *.ogg);;모든 파일 (*)'
IMAGE_FILTER = '이미지 (*.png *.jpg *.jpeg *.webp *.bmp)'
STYLE = '''
QWidget { background: #10131b; color: #e4e8f2; font-family: "Malgun Gothic"; font-size: 12px; }
QMainWindow { background: #10131b; }
QLabel#brand { font-size: 24px; font-weight: 800; color: #c6b5ff; }
QLabel#heading { font-size: 22px; font-weight: 700; }
QLabel#muted { color: #919aaf; }
QLabel#metric { font-size: 19px; font-weight: 700; color: #bba6ff; }
QFrame#panel, QGroupBox { background: #181d29; border: 1px solid #2b3244; border-radius: 10px; }
QGroupBox { margin-top: 12px; padding: 15px 10px 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 14px; color: #b5bed2; }
QPushButton { background: #242b3b; border: 1px solid #394258; border-radius: 7px; padding: 8px 12px; }
QPushButton:hover { background: #333d53; border-color: #9580d9; }
QPushButton:pressed { background: #514370; }
QPushButton:checked { background: #342747; border: 1px solid #b297ff; color: #e5daff; }
QPushButton:disabled { color: #5f687c; background: #181d28; border-color: #242b3a; }
QPushButton#primary { background: #ac91f5; color: #161120; border: 0; font-weight: 700; }
QPushButton#primary:hover { background: #c1adff; }
QPushButton#preset { text-align: left; padding: 14px; font-size: 14px; }
QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox { background: #111621; border: 1px solid #343d52; border-radius: 5px; padding: 5px; selection-background-color: #6e559e; }
QComboBox QAbstractItemView { background: #202738; selection-background-color: #514170; }
QListWidget, QTableWidget { background: #151a25; alternate-background-color: #1a2130; border: 1px solid #2c3548; border-radius: 7px; outline: none; }
QListWidget::item { padding: 14px 8px; border-bottom: 1px solid #252d3e; }
QListWidget::item:selected { background: #302744; color: #e9dfff; border-left: 3px solid #b297ff; }
QTableWidget::item:selected { background: #3a3051; }
QHeaderView::section { background: #252d3f; color: #bfc8db; border: 0; padding: 7px; }
QTabWidget::pane { border: 0; }
QTabBar::tab { background: #10131b; color: #8e98b0; padding: 12px 20px; border-bottom: 2px solid #252c3c; }
QTabBar::tab:selected { color: #d6c6ff; border-bottom: 2px solid #b297ff; }
QTabBar::tab:disabled { color: #515a6d; border-bottom-color: #1e2430; }
QSlider::groove:horizontal { height: 5px; background: #343d51; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #a18ad9; }
QSlider::handle:horizontal { background: #dacbff; width: 12px; margin: -5px 0; border-radius: 6px; }
QProgressBar { background: #202738; border: 0; border-radius: 4px; text-align: center; }
QProgressBar::chunk { background: #947bc9; border-radius: 4px; }
QScrollArea { border: 0; }
QScrollBar:vertical { background: #151a25; width: 10px; }
QScrollBar::handle:vertical { background: #3b4560; min-height: 20px; border-radius: 5px; }
QSplitter::handle { background: #252d3f; }
QToolTip { background: #32394d; color: white; border: 1px solid #6e5d99; padding: 5px; }
QCheckBox::indicator { width: 15px; height: 15px; border: 1px solid #606d86; border-radius: 4px; background: #151a25; }
QCheckBox::indicator:checked { background: #b397f4; border: 2px solid #d1bcff; }
QFrame#finishPanel { background: #181d29; border: 1px solid #30384a; border-radius: 12px; }
QFrame#finishPanel QLabel, QFrame#finishPanel QCheckBox { background: transparent; border: none; }
QLabel#eyebrow { color: #baa3f5; font-size: 11px; font-weight: 700; }
QLabel#flow { background: #1e2635; color: #c3cedf; padding: 10px; border-radius: 8px; }
'''


def button(text, callback, primary=False):
    b = QPushButton(text)
    b.setMinimumHeight(36)
    b.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
    b.clicked.connect(callback)
    if primary:
        b.setObjectName('primary')
    return b


def row(*widgets):
    layout = QHBoxLayout()
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)
    for widget in widgets:
        layout.addWidget(widget, 1 if all(isinstance(w, QPushButton) for w in widgets) else 0)
    return layout


def label(text, kind='muted'):
    result = QLabel(text)
    result.setObjectName(kind)
    result.setWordWrap(True)
    return result


def spin(low, high, value, step=.1):
    widget = QDoubleSpinBox()
    widget.setRange(low, high)
    widget.setDecimals(2 if step < 1 else 0)
    widget.setSingleStep(step)
    widget.setValue(value)
    return widget


class Worker(QThread):
    progress = Signal(int)
    message = Signal(str)
    result = Signal(object)
    failed = Signal(str)

    def __init__(self, function, parent=None):
        super().__init__(parent)
        self.function = function
        self.cancel = threading.Event()

    def run(self):
        try:
            value = self.function(lambda p: self.progress.emit(round(p*100)), self.cancel)
            self.result.emit(value)
        except Cancelled:
            self.failed.emit('작업을 취소했습니다.')
        except Exception as exc:
            log = ROOT/'logs'
            log.mkdir(exist_ok=True)
            with (log/'errors.log').open('a', encoding='utf-8') as f:
                f.write(traceback.format_exc()+'\n')
            self.failed.emit(str(exc))


class CueDelegate(QStyledItemDelegate):
    """Commit the active cell before switching tracks, exporting or closing."""
    def __init__(self, parent):
        super().__init__(parent)
        self.editor = None

    def createEditor(self, parent, option, index):
        self.editor = super().createEditor(parent, option, index)
        return self.editor

    def destroyEditor(self, editor, index):
        if self.editor is editor:
            self.editor = None
        super().destroyEditor(editor, index)

    def flush(self):
        editor, self.editor = self.editor, None
        if editor is not None:
            self.commitData.emit(editor)
            self.closeEditor.emit(editor, QStyledItemDelegate.EndEditHint.NoHint)


class MainWindow(LibraryUI, ProductionUI, TitleUI, MasteringUI, VideoTemplatesUI, PlaylistGroupsUI, QMainWindow):
    def __init__(self, project_path=None, *, config_path=None):
        super().__init__()
        # Explicit registration also permits faithful offscreen QA on Windows.
        for filename in ('malgun.ttf', 'malgunbd.ttf', 'seguisym.ttf'):
            font_path = Path(os.environ.get('WINDIR', 'C:/Windows'))/'Fonts'/filename
            if font_path.exists():
                QFontDatabase.addApplicationFont(str(font_path))
        self.setWindowTitle('Music Stuio for hoons')
        self.resize(1420, 980)
        self.setMinimumSize(1100, 780)
        self.setAcceptDrops(True)
        self.config_path = Path(config_path) if config_path else ROOT/'settings.json'
        try:
            self.config = json.loads(self.config_path.read_text(encoding='utf-8'))
        except (FileNotFoundError, ValueError):
            self.config = {'library': str(ROOT/'Library')}
        self.project = None
        self.project_lock = None
        self.track = None
        self.worker = None
        self.batch_active = False
        self.batch_stop_requested = False
        self.batch_queue = []
        self.batch_failure = ''
        self.after_job_action = None
        self.pending_imports = []
        self.importing_paths = []
        self.job_track_ids = []
        self.syncing = False
        self.undo_states = {}
        self.reference_choices = reference_library()
        self.reference_buffers = {}
        self.player = AudioPlayer(self)
        self.player.error.connect(self.error)
        self.player.positionChanged.connect(self.on_position)
        self.player.stateChanged.connect(lambda playing: self.play_button.setText('Ⅱ  일시 정지' if playing else '▶  재생'))
        self.autosave = QTimer(self)
        self.autosave.setSingleShot(True)
        self.autosave.setInterval(500)
        self.autosave.timeout.connect(lambda: self.save_project(commit_editor=False))
        self.build()
        self.refresh_external_references()
        self.external_refresh_timer = QTimer(self)
        self.external_refresh_timer.setInterval(2000)
        self.external_refresh_timer.timeout.connect(self.refresh_external_references)
        self.external_refresh_timer.start()
        self.player.stateChanged.connect(lambda _: self.on_position(self.player.position))
        self.setStyleSheet(STYLE)
        QShortcut(QKeySequence('Ctrl+S'), self, self.save_project)
        QShortcut(QKeySequence('Ctrl+I'), self, lambda: self.mark_time(False))
        QShortcut(QKeySequence('Ctrl+O'), self, lambda: self.mark_time(True))
        path = project_path or self.config.get('last_project')
        if path:
            try:
                self.set_project(Project.load(path))
            except Exception as exc:
                raise RuntimeError(f'기존 작업 보관함을 열지 못했습니다: {exc}\n'
                                   '실행 중인 Music Stuio for hoons 창을 닫거나 보관함 경로를 확인하세요. 새 목록은 만들지 않았습니다.') from exc
        if self.project is None:
            self.set_project(Project.create(Path(self.config['library']), '내 음원 보관함'))

    def build(self):
        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(22, 15, 22, 12)
        self.brand = label('Music Stuio for hoons', 'brand')
        self.brand.setWordWrap(False)
        header = row(self.brand)
        header.addStretch()
        self.project_title = label('음악을 완성하는 작업실')
        header.addWidget(self.project_title)
        self.save_state = label('프로젝트 자동 저장')
        header.addWidget(self.save_state)
        header.addWidget(button('음원 설정 저장', self.save_project))
        outer.addLayout(header)
        body = QHBoxLayout()
        self.sidebar = QWidget()
        self.sidebar.setFixedWidth(256)
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(0, 0, 0, 0)
        side.setSpacing(8)
        side.addWidget(label('음원 목록 · 각각 독립된 작업', 'muted'))
        side.addWidget(button('기존 작업 보관함 열기', self.open_project))
        self.track_list = QListWidget()
        self.track_list.setMinimumWidth(230)
        self.track_list.setMaximumWidth(300)
        self.track_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.track_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.track_list.currentRowChanged.connect(self.select_track)
        self.track_list.itemClicked.connect(
            lambda item: self.navigate_track_stage() if not self.worker or not self.worker.isRunning() else None)
        side.addWidget(self.track_list, 1)
        side.addWidget(button('＋ 음원 등록', self.add_audio, True))
        side.addWidget(button('＋ 오토튠용 음원 등록', self.add_autotune_audio))
        self.import_queue_label = label('')
        side.addWidget(self.import_queue_label)
        self.batch_button = button('전체 일괄 마스터링', self.toggle_batch_mastering, True)
        self.batch_button.setToolTip('현재 목록의 마스터링 미완료 음원을 순서대로 처리합니다.\n노이즈 약하게 → Universal (EQ 끄기) → WAV 확정\n중지는 현재 음원의 확정까지 마친 뒤 적용됩니다.')
        side.addWidget(self.batch_button)
        self.batch_status = label('노이즈 약하게 → Universal → 확정', 'muted')
        side.addWidget(self.batch_status)
        self.reset_list_button = button('현재 목록 초기화', self.reset_project)
        self.reset_list_button.setToolTip('왼쪽 목록만 비웁니다. 음원 설정과 파일은 05 작업 이력에 보관됩니다.')
        side.addWidget(self.reset_list_button)
        side.addWidget(label('이어서 작업하거나 이력을 삭제하려면\n05 작업 이력을 이용하세요.', 'muted'))
        side.addWidget(label('음원·이미지·SRT 파일을 창에 끌어놓을 수 있습니다.\n원본은 관리 폴더에 복사됩니다.'))
        side.addWidget(button('관리 폴더 지정', self.choose_library))
        self.library_label = label('')
        self.library_label.setMaximumWidth(280)
        side.addWidget(self.library_label)
        body.addWidget(self.sidebar)
        body.setSpacing(16)
        self.content_panel = QWidget()
        content = QVBoxLayout(self.content_panel)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(8)
        self.track_title = label('음원을 추가해 시작하세요', 'heading')
        content.addWidget(self.track_title)
        self.track_info = label('WAV · MP3 · FLAC · M4A / 모든 작업은 내 PC에서')
        content.addWidget(self.track_info)
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet('QTabBar::tab { padding: 12px 10px; }')
        self.tabs.addTab(self.master_tab(), '01  마스터링')
        self.tabs.addTab(self.subtitle_tab(), '02  자막 제작')
        self.tabs.addTab(self.video_tab(), '03  영상 설정')
        self.tabs.addTab(self.production_tab(), '04 파일 제작')
        self.tabs.addTab(self.library_tab(), '05 작업 이력')
        for i in range(self.tabs.count()):
            self.tabs.widget(i).layout().setContentsMargins(0, 12, 0, 8)
            self.tabs.widget(i).layout().setSpacing(8)
        self.tabs.currentChanged.connect(self.page_changed)
        content.addWidget(self.tabs, 1)
        self.wave = Waveform()
        self.wave.seek.connect(self.player.seek)
        self.wave.cueSelected.connect(self.wave_selected)
        self.wave.cueEdited.connect(self.wave_edited)
        content.addWidget(self.wave)
        self.play_button = button('▶  재생', self.player.toggle, True)
        self.time_label = label('00:00 / 00:00')
        self.loop = QCheckBox('반복')
        self.loop.toggled.connect(lambda value: setattr(self.player, 'loop', value))
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(70)
        self.volume.setMaximumWidth(110)
        self.volume.valueChanged.connect(lambda n: setattr(self.player, 'volume', n/100))
        self.zoom = QComboBox()
        self.zoom.addItems(['파형 1×', '파형 2×', '파형 4×', '파형 8×'])
        self.zoom.currentIndexChanged.connect(self.change_zoom)
        transport = row(self.play_button, button('−5초', lambda: self.player.seek(self.player.position-5)),
                        button('+5초', lambda: self.player.seek(self.player.position+5)), self.time_label, self.loop,
                        button('선택 구간 반복', self.loop_selection), self.zoom, label('볼륨'), self.volume)
        self.transport_panel = QWidget()
        self.transport_panel.setLayout(transport)
        content.addWidget(self.transport_panel)
        body.addWidget(self.content_panel, 1)
        outer.addLayout(body, 1)
        self.status = label('준비')
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setMinimumWidth(340)
        self.progress.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.cancel_button = button('작업 취소', self.cancel_job)
        self.cancel_button.setMaximumWidth(120)
        self.cancel_button.setEnabled(False)
        status_row = QHBoxLayout()
        self.status.setMinimumWidth(0)
        status_row.addWidget(self.status, 2)
        status_row.addWidget(self.progress, 3)
        status_row.addWidget(self.cancel_button)
        outer.addLayout(status_row)

    def master_tab(self):
        page, layout = QWidget(), QVBoxLayout()
        page.setLayout(layout)
        layout.setContentsMargins(0, 12, 0, 8)
        layout.setSpacing(12)
        heading_title = label('MASTERING  /  나만의 사운드', 'eyebrow')
        heading_title.setWordWrap(False)
        heading = row(heading_title)
        heading.addStretch()
        self.master_engine = QComboBox()
        self.master_engine.addItem('기준 음원 마스터링 · Matchering', 'reference')
        self.master_engine.addItem('실시간 기본 보정 · EQ / 컴프레서', 'basic')
        self.master_engine.currentIndexChanged.connect(self.change_master_engine)
        self.master_engine.setMaximumWidth(330)
        heading.addWidget(self.master_engine)
        layout.addLayout(heading)
        self.metrics = label('음원을 분석하면 음량과 피크를 표시합니다.', 'metric')
        layout.addWidget(self.metrics)
        ab = QHBoxLayout()
        self.original = button('원본', lambda: self.set_ab(False))
        self.mastered = button('마스터링', lambda: self.set_ab(True))
        for b in (self.original, self.mastered):
            b.setCheckable(True)
        self.original.setChecked(True)
        self.match = QCheckBox('음량 맞춰 음색 비교')
        self.match.setToolTip('기준 음원 모드는 실제 원본/결과의 LUFS로 청취 음량을 맞춥니다. 기본 보정 모드는 추정 보정입니다. 저장에는 적용되지 않습니다.')
        self.match.toggled.connect(self.change_sound)
        ab.addWidget(self.original)
        ab.addWidget(self.mastered)
        ab.addWidget(self.match)
        ab.addStretch()
        layout.addLayout(ab)
        self.basic_panel = QWidget()
        basic = QVBoxLayout(self.basic_panel)
        basic.setContentsMargins(0, 0, 0, 0)
        grid = QGridLayout()
        self.preset_buttons = {}
        for i, preset in enumerate(PRESETS.values()):
            b = button(f'{i+1:02}  {preset.name}\n{preset.label}', lambda checked=False, name=preset.name: self.select_preset(name))
            b.setObjectName('preset')
            b.setCheckable(True)
            b.setMinimumHeight(77)
            b.setIcon(preset_icon(preset.name))
            b.setIconSize(QSize(36, 36))
            b.setToolTip(preset.description+'\n추천: '+preset.recommended)
            grid.addWidget(b, i//3, i%3)
            self.preset_buttons[preset.name] = b
        basic.addLayout(grid)
        self.preset_description = label(PRESETS['Universal'].description)
        basic.addWidget(self.preset_description)
        self.intensity = QSlider(Qt.Orientation.Horizontal)
        self.intensity.setRange(0, 100)
        self.intensity.setValue(50)
        self.intensity.valueChanged.connect(self.change_sound)
        self.intensity_label = label('강도 50 · 기본')
        basic.addLayout(row(self.intensity_label, self.intensity))
        basic.addWidget(label('0 = 효과 없음  ·  50 = 프리셋 기본  ·  100 = 강하게\n곡마다 정해진 EQ와 압축을 적용하는 간단한 실시간 보정입니다.'))
        basic.addWidget(label('현재는 기본 EQ 보정입니다. 제공된 BandLab 기준 파일은 이 모드에 적용되지 않습니다.'))
        self.reference_shortcut = button('기준 음원 마스터링으로 전환 · 분석', self.switch_to_reference, True)
        basic.addWidget(self.reference_shortcut)
        layout.addWidget(self.basic_panel)
        self.reference_panel = QWidget()
        ref = QVBoxLayout(self.reference_panel)
        ref.setContentsMargins(0, 0, 0, 0)
        ref.setSpacing(12)
        self.reference_combo = QComboBox()
        self.reference_combo.addItem('기준 음원을 선택하세요', '')
        for item in self.reference_choices:
            self.reference_combo.addItem(item['name']+' · 제공된 BandLab 결과', str(item['path']))
        self.reference_combo.currentIndexChanged.connect(self.choose_reference)
        self.reference_option_layout = QHBoxLayout()
        self.reference_option_layout.setSpacing(10)
        self.reference_option_buttons = {}
        for name in ['Original']+[item['name'] for item in self.reference_choices]+[EXTERNAL]:
            self.add_reference_option(name)
        ref.addLayout(self.reference_option_layout)
        self.workflow_status = label('① 노이즈 정리 · 입력 선택  →  ② 마스터링 비교  →  ③ 확정  →  자막 / 영상', 'flow')
        ref.addWidget(self.workflow_status)
        controls = QHBoxLayout()
        cleanup_panel = QFrame()
        cleanup_panel.setObjectName('finishPanel')
        cleanup = QVBoxLayout(cleanup_panel)
        cleanup.addWidget(label('01  SOURCE CARE', 'eyebrow'))
        cleanup.addWidget(label('Suno 노이즈 정리 · Deshimmer'))
        self.cleanup_mode = QComboBox()
        for key, text in CLEANUP_MODES.items():
            if key != 'off':
                self.cleanup_mode.addItem(text, key)
        cleanup.addWidget(self.cleanup_mode)
        self.source_status = label('현재 입력: 원본 · 비교 후 사용할 음원을 선택하세요.')
        cleanup.addWidget(self.source_status)
        self.cleanup_compare = button('1  노이즈 제거', self.preview_cleanup)
        cleanup.addWidget(label('하단 1번에서 세 파형을 비교하고 사용할 입력을 고르세요.'))
        cleanup.addWidget(button('노이즈 정리 없이 원본 사용', lambda: self.choose_source('original')))
        cleanup.addStretch()
        controls.addWidget(cleanup_panel, 1)
        eq_panel = QFrame()
        eq_panel.setObjectName('finishPanel')
        eq = QVBoxLayout(eq_panel)
        self.eq_enabled = QCheckBox('EQ · 내 취향으로 마무리')
        eq_header = row(self.eq_enabled, button('초기화', self.reset_eq))
        eq.addLayout(eq_header)
        dials = QHBoxLayout()
        self.eq_dials = []
        for title, hint in [('저음', '무게감 · 120 Hz'), ('중음', '보컬 · 1.8 kHz'), ('고음', '밝기 · 8 kHz')]:
            column = QVBoxLayout()
            name = label(title)
            name.setAlignment(Qt.AlignmentFlag.AlignCenter)
            column.addWidget(name)
            dial = EqDial(title)
            column.addWidget(dial, 0, Qt.AlignmentFlag.AlignHCenter)
            description = label(hint)
            description.setAlignment(Qt.AlignmentFlag.AlignCenter)
            column.addWidget(description)
            self.eq_dials.append(dial)
            dials.addLayout(column)
        eq.addLayout(dials)
        eq.addWidget(label('±3 dB · 선택한 프리셋에 실시간 EQ · 확정 시 최종 음량·피크 보정'))
        controls.addWidget(eq_panel, 1)
        ref.addLayout(controls)
        self.external_reference_combo = QComboBox()
        self.external_reference_combo.currentIndexChanged.connect(self.external_reference_changed)
        self.external_reference_combo.setMinimumWidth(120)
        self.external_reference_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.external_reference_combo.setMinimumContentsLength(12)
        ref.insertLayout(1, row(label('외부 기준 WAV'), self.external_reference_combo,
                          button('폴더 열기', self.open_external_reference_folder),
                          button('폴더 지정', self.choose_external_reference_folder)))
        self.processing_note = label('')
        ref.addWidget(self.processing_note)
        for dial in self.eq_dials:
            dial.valueChanged.connect(self.processing_changed)
        self.eq_enabled.toggled.connect(self.processing_changed)
        self.cleanup_mode.currentIndexChanged.connect(self.processing_changed)
        self.processing_changed()
        self.reference_status = label('프리셋 카드를 누르면 해당 결과만 마스터링합니다.')
        ref.addWidget(self.reference_status)
        self.reference_analyze = button('2  전체 마스터링', self.prepare_reference_preview)
        self.reference_details = QWidget()
        detail_row = QHBoxLayout(self.reference_details)
        detail_row.setContentsMargins(0, 0, 0, 0)
        detail_row.addWidget(self.reference_combo, 1)
        detail_row.addWidget(button('내 기준 음원 등록', self.import_reference))
        self.reference_details.setVisible(False)
        details_button = button('기준 음원 관리 ▾', lambda: self.reference_details.setVisible(not self.reference_details.isVisible()))
        details_button.setStyleSheet('border: 0; color: #8e9bb5; text-align: left; padding: 2px;')
        ref.addWidget(details_button)
        ref.addWidget(self.reference_details)
        layout.addWidget(self.reference_panel)
        self.basic_panel.setVisible(False)
        layout.addStretch()
        self.audio_format = QComboBox()
        self.audio_format.addItems(['WAV · 24-bit / 48 kHz', 'MP3 · 320 kbps / 48 kHz'])
        self.master_result = label('파일명: 원본명_프리셋명_마스터링.wav · 원본 별도 보관')
        self.delivery_mode = QComboBox()
        self.delivery_mode.addItem('기존 음량 유지', 'keep')
        self.delivery_mode.addItem('스트리밍 공통 · −14 LUFS / −1.5 dBTP', 'streaming')
        self.delivery_mode.currentIndexChanged.connect(self.delivery_changed)
        layout.addLayout(row(label('확정 WAV 출력 음량'), self.delivery_mode))
        layout.addWidget(label('확정할 때 적용 · 강약 보존 우선: 피크 여유가 부족하면 −14 LUFS보다 작게 저장합니다. 미리 듣기는 적용 전입니다.'))
        self.confirm_button = button('3  확정 · 자막으로', self.confirm_master, True)
        self.extra_export = QWidget()
        export_layout = QVBoxLayout(self.extra_export)
        export_layout.setContentsMargins(0, 0, 0, 0)
        export_layout.addLayout(row(self.audio_format, button('별도 파일 저장', self.save_master)))
        self.extra_export.setVisible(False)
        layout.addWidget(button('추가 WAV / MP3 내보내기 ▾', lambda: self.extra_export.setVisible(not self.extra_export.isVisible())))
        layout.addWidget(self.extra_export)
        scroll = QScrollArea()
        self.master_scroll = scroll
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)
        container = QWidget()
        content = QVBoxLayout(container)
        content.setContentsMargins(9, 0, 9, 0)
        content.addWidget(scroll, 1)
        content.addLayout(row(self.cleanup_compare, self.reference_analyze, self.confirm_button))
        content.addWidget(self.master_result)
        return container

    def processing_settings(self):
        mode = self.track.source_cleanup_mode if self.track and self.track.source_choice == 'cleaned' else 'off'
        return (mode, self.eq_enabled.isChecked(),
                [dial.value()/2 for dial in self.eq_dials])

    def processing_pending(self):
        if not self.track or self.track.master_engine != 'reference': return False
        mode, enabled, gains = self.processing_settings()
        return (mode, enabled, gains) != (self.track.cleanup_mode, self.track.eq_enabled, self.track.eq_gains)

    def processing_changed(self, *_):
        for dial in self.eq_dials:
            dial.setEnabled(self.eq_enabled.isChecked())
        pending = self.processing_pending()
        if pending and not self.syncing and self.track.master_selection != 'Original':
            self.invalidate_master()
        if self.track and not self.syncing:
            old = (self.track.eq_enabled if self.track.draft_eq_enabled is None else self.track.draft_eq_enabled,
                   self.track.eq_gains if self.track.draft_eq_gains is None else self.track.draft_eq_gains)
            if old != (self.eq_enabled.isChecked(), [dial.value()/2 for dial in self.eq_dials]):
                self.track.master_started = True
            self.track.draft_eq_enabled = self.eq_enabled.isChecked()
            self.track.draft_eq_gains = [dial.value()/2 for dial in self.eq_dials]
            self.changed()
        if not self.syncing:
            self.update_live_eq()
        if hasattr(self, 'reference_analyze'):
            self.reference_analyze.setText('2  전체 마스터링')
        if hasattr(self, 'confirm_button'):
            self.update_workflow()

    def update_live_eq(self):
        desired = normalized_eq(self.eq_enabled.isChecked(), [dial.value()/2 for dial in self.eq_dials])
        selected = self.track.master_selection if self.track else 'Original'
        entry = self.reference_buffers.get(selected)
        applied = entry[1].get('eq_gains_db', (0., 0., 0.)) if entry else (0., 0., 0.)
        self.player.set_equalizer(desired, applied)
        if selected == 'Original':
            message = ('원본·정리본은 EQ 없이 비교합니다. 프리셋 카드를 눌러 마스터링하면 EQ를 실시간으로 들을 수 있습니다.'
                       if not self.reference_buffers else '원본·정리본은 EQ 없이 비교합니다. 프리셋 카드를 선택하면 EQ가 실시간으로 반영됩니다.')
        elif self.player.live_eq_active:
            message = 'EQ 실시간 미리 듣기 중 · 「3 확정」에서 저장합니다. 최종 음량·피크 보정으로 저장본의 음량·질감이 조금 달라질 수 있습니다.'
        else:
            message = 'EQ를 조절하면 재생 중 바로 반영됩니다. 「3 확정」을 누르면 선택한 설정으로 WAV를 저장합니다.'
        self.processing_note.setText(message)
        self.processing_note.setStyleSheet('color: #edc27e;' if self.player.live_eq_active else 'color: #8e9bb5;')
        if hasattr(self, 'reference_status'):
            self.update_reference_status()

    def source_label(self):
        return '정리본' if self.track and self.track.source_choice == 'cleaned' else '원본'

    def source_path(self, track=None):
        track = track or self.track
        if track.source_choice == 'cleaned':
            if not track.source_audio or not self.project.path(track.source_audio).is_file():
                raise ValueError('정리본이 없습니다. 노이즈 비교에서 다시 선택하세요.')
            return self.project.path(track.source_audio)
        return self.project.path(track.audio)

    def invalidate_master(self):
        if self.track:
            self.track.master_started = True
            self.track.master_confirmed = False
            self.track.use_master = False
            self.track.subtitle_confirmed = ''
            self.update_stage_state()

    def update_workflow(self):
        if not self.track:
            self.confirm_button.setEnabled(False)
            self.confirm_button.setText('3  확정 · 자막으로')
            option = self.reference_option_buttons['Original']
            option.title, option.subtitle = '원본', '마스터링 없이 사용'
            option.setAccessibleName('원본')
            option.update()
            self.master_result.setText('음원을 등록해 시작하세요.')
            return
        track = self.track
        confirmed = track.master_confirmed and (track.master_selection == 'Original' or not self.processing_pending())
        choice = self.source_label() if track.master_selection == 'Original' else track.master_selection
        self.confirm_button.setText('3  확정 · 자막으로')
        self.confirm_button.setEnabled(self.player.data is not None)
        self.source_status.setText(f'현재 입력: {self.source_label()}'+
            (f' · {CLEANUP_MODES[track.source_cleanup_mode]}' if track.source_choice == 'cleaned' else ' · 노이즈 정리 없음'))
        option = self.reference_option_buttons['Original']
        option.title, option.subtitle = self.source_label(), '마스터링 없이 사용'
        option.setAccessibleName(self.source_label())
        option.setToolTip(self.source_label()+' · 선택한 입력 음원, 마스터링 없음')
        option.update()
        self.workflow_status.setText(f'① 입력: {self.source_label()}  →  ② 비교: {choice}  →  ③ '+
                                     ('확정 완료 · 자막 / 영상 사용 가능' if confirmed else '미확정'))
        self.master_result.setText(('확정 음원: ' if confirmed else '미리 듣기: ')+choice+
                                  (' · 자막·영상에 적용됩니다.' if confirmed else ' · 사용할 결과를 확정해 주세요.'))

    def delivery_changed(self, *_):
        if self.syncing or not self.track: return
        mode = self.delivery_mode.currentData()
        if self.track.delivery_mode == mode: return
        self.track.delivery_mode = mode
        # Confirmed buffers may already contain delivery gain. Regenerate from
        # the pre-delivery source instead of normalizing a previous final again.
        if self.track.confirmed_report:
            self.reference_buffers.clear()
        self.invalidate_master()
        self.changed()
        self.status.setText('출력 음량 변경 · 확정할 때 적용합니다.')

    def confirm_master(self):
        if not self.track or not self.available(): return
        track, project = self.track, self.project
        track.master_started = True
        self.update_stage_state()
        if (track.master_confirmed and (track.master_selection == 'Original' or not self.processing_pending()) and track.master
                and project.path(track.master).suffix.lower() == '.wav' and project.path(track.master).is_file()):
            if (track.confirmed_report.get('delivery_mode', 'keep') == track.delivery_mode
                    and track.confirmed_report.get('output_sha256') == file_hash(project.path(track.master))):
                self.player.stop()
                try:
                    cleanup = discard_alternatives(project, track)
                except Exception as exc:
                    self.error(f'확정 WAV는 보존했습니다. 후보 파일 정리 실패: {exc}')
                    return
                final = project.path(track.master)
                self.reference_buffers = {name: (data, metadata, final)
                    for name, (data, metadata, _) in self.reference_buffers.items() if name == track.master_selection}
                self.update_reference_status()
                self.refresh_outputs()
                self.tabs.setCurrentIndex(1)
                self.status.setText(f'기존 확정 WAV 재사용 · 후보 {cleanup["bytes"]/1024**2:.1f} MB 정리'
                                    +(' · 일부 정리 실패: '+cleanup['failures'][0] if cleanup['failures'] else ''))
                return
            self.invalidate_master()
            if track.master_selection != 'Original' and track.master_engine == 'reference':
                self.prepare_reference_preview(names=[track.master_selection], chosen=track.master_selection, after_ready=self.confirm_master)
                return
        if self.processing_pending() and track.master_selection != 'Original':
            self.prepare_reference_preview(names=[track.master_selection], chosen=track.master_selection, after_ready=self.confirm_master)
            return
        if track.source_choice == 'cleaned' and (not track.source_audio or not project.path(track.source_audio).is_file()):
            def source_ready(value):
                track.source_audio = project.relative(value[0])
                self.after_job_action = self.confirm_master
            self.job('선택했던 정리본을 다시 준비하는 중…',
                     lambda p, c: prepare_cleanup(project.path(track.audio), track.source_cleanup_mode,
                                                 project.root/'cache', progress=p, cancel=c), source_ready)
            return
        try:
            source, info = self.source_path(), None
            if track.master_engine == 'reference' and track.master_selection != 'Original':
                if track.master_selection not in self.reference_buffers:
                    self.prepare_reference_preview(names=[track.master_selection], chosen=track.master_selection, after_ready=self.confirm_master)
                    return
                _, info, source = self.reference_buffers[track.master_selection]
            if not source.is_file():
                raise ValueError('선택한 결과 파일이 없습니다. 다시 분석하세요.')
        except Exception as exc:
            self.error(exc)
            return
        self.player.stop()
        def done(result):
            path, report, reused = result
            report = copy.deepcopy(report)
            track.master, track.use_master = project.relative(path), True
            track.master_confirmed = True
            track.confirmed_report = report
            report['track'] = track.id
            report['selection'] = track.master_selection
            if info:
                track.reference_results[track.master_selection]['master'] = track.master
            if not reused:
                kind = 'master' if info else ('audio-cleaned' if track.source_choice == 'cleaned' else 'audio-original')
                project.record_output(path, kind, report)
            self.player.stop()
            try:
                cleanup = discard_alternatives(project, track)
            except Exception as exc:
                cleanup = {'bytes': 0, 'failures': [str(exc)]}
            self.reference_buffers = {
                name: (data, metadata, path) for name, (data, metadata, old_path) in self.reference_buffers.items()
                if name == track.master_selection}
            self.update_reference_status()
            self.save_project()
            self.update_workflow()
            self.refresh_tracks()
            self.refresh_outputs()
            self.refresh_preview()
            self.tabs.setCurrentIndex(1)
            self.status.setText(('기존 WAV 재사용' if reused else 'WAV 저장 완료')
                                +f' · 후보 {cleanup["bytes"]/1024**2:.1f} MB 정리 · 자막 제작으로 이동했습니다.'
                                +(' 일부 파일 정리 실패: '+cleanup['failures'][0] if cleanup['failures'] else ''))
            if report.get('delivery'):
                delivery = report['delivery']
                self.status.setText(self.status.text()+f' · 출력 {report["after"]["lufs"]} LUFS / {report["after"]["true_peak_db"]} dBTP'
                    +(' · 강약 보존을 위해 목표보다 낮게 저장' if delivery['peak_limited'] else ''))
        def work(p, c):
            if track.master_engine == 'basic':
                path = unique_path(project.root/'wav_mastering'/f'{safe_name(track.name)}_{track.preset}_마스터링.wav')
                report = export_master(project.path(track.audio), path, track.preset, track.intensity,
                    progress=lambda value: p(value*.65 if track.delivery_mode == 'streaming' else value), cancel=c)
                from .delivery import apply_delivery
                report = apply_delivery(path, report, track.delivery_mode, cancel=c)
                p(1)
                return path, report, False
            return confirm_wav(project, track, source, info, progress=p, cancel=c)
        self.job('확정 음원을 WAV로 저장·검증하는 중…',
                 work, done)

    def choose_source(self, choice, mode=None, path=None):
        if not self.track or not self.available(): return
        project, track = self.project, self.track
        mode = mode or self.cleanup_mode.currentData() or 'gentle'
        try:
            if choice == 'cleaned':
                cached = cached_cleanup(project.path(track.audio), mode, project.root/'cache')
                if not cached or (path is not None and Path(path) != cached[0]):
                    raise ValueError('선택한 정리본을 확인할 수 없습니다. 다시 비교해 주세요.')
                track.source_audio = project.relative(cached[0])
                track.source_cleanup_mode = mode
            else:
                track.source_audio = ''
            track.source_choice = choice
            track.master_selection = 'Original'
            self.invalidate_master()
            self.save_project()
            self.select_track(project.tracks.index(track))
        except Exception as exc:
            self.error(exc)

    def reset_eq(self):
        for dial in self.eq_dials:
            dial.setValue(0)
        self.eq_enabled.setChecked(False)
        self.processing_changed()

    def preview_cleanup(self):
        if not self.track or not self.available(): return
        self.track.master_started = True
        self.save_project()
        mode = self.cleanup_mode.currentData()
        project, track = self.project, self.track
        self.player.stop()
        def work(progress, cancel):
            path, info = prepare_cleanup(project.path(track.audio), mode, project.root/'cache',
                                         progress=lambda p: progress(p*.9), cancel=cancel)
            cleaned = decode(path, cancel=cancel)
            removed = decode(path.with_name(path.stem+'-removed.wav'), cancel=cancel)
            original = decode(project.path(track.audio), cancel=cancel)
            progress(1)
            return original, cleaned, removed, info, path
        def done(result):
            original, cleaned, removed, info, path = result
            dialog = RepairAudition(self, original, cleaned, removed, info['before'], info['after'])
            dialog.sourceChosen.connect(lambda choice: self.choose_source(choice, mode, path))
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            dialog.setWindowModality(Qt.WindowModality.WindowModal)
            self.repair_dialog = dialog
            dialog.show()
            self.status.setText('노이즈 정리 비교 준비 완료 · 사용할 원본 또는 정리본을 선택하세요.')
        self.job('Deshimmer로 원본을 정리하는 중… 원본 파일은 보존합니다.', work, done)

    def change_master_engine(self, *_):
        if self.syncing: return
        engine = self.master_engine.currentData()
        if self.track:
            self.invalidate_master()
            self.track.master_engine = engine
        self.player.reference_mode = engine == 'reference'
        self.basic_panel.setVisible(engine == 'basic')
        self.reference_panel.setVisible(engine == 'reference')
        self.reference_analyze.setVisible(engine == 'reference')
        self.confirm_button.setVisible(True)
        self.original.setVisible(engine != 'reference')
        self.mastered.setVisible(engine != 'reference')
        if engine == 'basic' and self.track:
            self.track.use_master = False
        if engine == 'reference' and self.track and not self.track.reference and self.reference_choices:
            self.reference_combo.setCurrentIndex(1)
        if engine == 'reference' and self.track:
            self.select_master_option(self.track.master_selection)
        self.update_reference_status()
        self.update_workflow()
        self.set_ab(False if engine == 'reference' and self.player.rendered is None else self.player.mastered)
        self.changed()
        if self.project:
            self.refresh_tracks()

    def update_reference_status(self):
        ready = self.player.rendered is not None
        reference = self.master_engine.currentData() == 'reference'
        self.mastered.setEnabled(not reference or ready)
        if not reference and self.player.metrics:
            stats = self.player.metrics
            self.metrics.setText(f"원본   {stats['lufs'] if stats['lufs'] is not None else '무음'} LUFS    ·    피크 {stats['true_peak_db']:.1f} dBTP (추정)")
        selected = self.track.master_selection if self.track else 'Original'
        for name, option in self.reference_option_buttons.items():
            option.setEnabled(self.track is not None and not (self.worker and self.worker.isRunning())
                and (name in ('Original', EXTERNAL) or self.reference_input(name) is not None
                or (name != EXTERNAL and name in self.reference_buffers)))
            if name == EXTERNAL:
                option.setProperty('needsFile', self.external_reference_path() is None)
            option.setChecked(name == selected)
            option.ready = name == 'Original' or name in self.reference_buffers
            option.update()
        count = len(self.reference_buffers)
        if ready:
            a, b = self.player.metrics, self.player.rendered_metrics
            if reference:
                prefix = f'{selected} · EQ 변경 전' if self.player.live_eq_active else selected
                self.metrics.setText(f"{prefix}   {b['lufs']} LUFS    ·    피크 {b['true_peak_db']:.1f} dBTP (추정)")
            target = b.get('target_lufs')
            target_text = f" · 기준 {target:.2f} LUFS · 차이 {b['lufs']-target:+.2f} LU" if target is not None else ''
            mode = '음색 비교 중: 청취 음량만 낮춰 맞춥니다. 저장 파일에는 적용되지 않습니다.' if self.match.isChecked() else '실제 출력 음량으로 재생합니다. 저장 WAV도 같은 음량입니다.'
            if self.player.live_eq_active:
                mode = 'EQ 실시간 미리 듣기 중 · 수치는 EQ 변경 전 저장본입니다. 확정 시 최종 음량·피크를 계산합니다.'
            self.reference_status.setText(f"{count}개 생성 완료 · 비교 중: {selected} · 확정 후 다음 단계 적용\n입력 {a['lufs']} → 결과 {b['lufs']} LUFS{target_text}\n피크 {b['true_peak_db']} dBTP · {mode}")
        else:
            if reference and self.player.metrics:
                a = self.player.metrics
                self.metrics.setText(f"{self.source_label()}   {a['lufs'] if a['lufs'] is not None else '무음'} LUFS    ·    피크 {a['true_peak_db']:.1f} dBTP (추정)")
            self.reference_status.setText(f'{count}개 생성 완료 · 비교 중: {self.source_label()}\n프리셋 카드를 누르면 해당 결과만 생성합니다. 원본·정리본은 마스터링 없이 확정할 수 있습니다.')

    def add_reference_option(self, name):
        if name in self.reference_option_buttons: return
        option = PresetCard(name, lambda checked=False, name=name: self.activate_master_option(name))
        self.reference_option_buttons[name] = option
        self.reference_option_layout.addWidget(option)

    def select_master_option(self, name, *, persist=True):
        if not self.track: return
        if name != 'Original' and name not in self.reference_buffers:
            name = 'Original'
        track = self.track
        if persist:
            track.master_started = True
        if name != track.master_selection:
            self.invalidate_master()
        track.master_selection = name
        if name == 'Original':
            self.player.rendered, self.player.rendered_metrics = None, {}
            self.player.eq_applied = (0., 0., 0.)
            self.set_ab(False)
        else:
            data, info, path = self.reference_buffers[name]
            # A confirmed WAV remains playable after temporary/reference files
            # have been cleaned up or a portable song bundle has been restored.
            entry = track.reference_results.get(name, {})
            track.reference, track.reference_label = entry.get('reference', track.reference), name
            track.reference_preview = self.project.relative(path)
            self.player.rendered = data
            self.player.rendered_metrics = dict(info['after'], target_lufs=info['reference']['lufs'])
            self.player.eq_applied = tuple(info.get('eq_gains_db', (0., 0., 0.)))
            index = next((i for i in range(1, self.reference_combo.count())
                          if self.reference_combo.itemText(i).split(' · ')[0] == name), -1)
            if index >= 0:
                self.reference_combo.blockSignals(True)
                self.reference_combo.setCurrentIndex(index)
                self.reference_combo.blockSignals(False)
            self.set_ab(True)
        self.update_live_eq()
        self.update_reference_status()
        self.update_workflow()
        self.refresh_preview()
        if persist:
            self.save_project()
            self.refresh_tracks()

    def use_reference_file(self, path, name):
        if not self.track or not self.available(): return
        try:
            self.track.reference = self.project.import_file(Path(path), folder='cache/references')
            self.track.reference_label = name
            self.add_reference_option(name)
            entry = self.track.reference_results.get(name, {})
            if entry.get('reference') != self.track.reference:
                self.track.reference_results[name] = {'reference': self.track.reference}
                self.reference_buffers.pop(name, None)
            self.track.reference_preview = ''
            self.select_master_option(name if name in self.reference_buffers else 'Original')
        except Exception as exc:
            self.error(exc)

    def choose_reference(self, index):
        if self.syncing or index < 1: return
        name = self.reference_combo.itemText(index).split(' · ')[0]
        if name in self.reference_buffers:
            self.select_master_option(name)
            return
        path = self.reference_combo.itemData(index)
        if path:
            self.use_reference_file(path, self.reference_combo.itemText(index).split(' · ')[0])

    def import_reference(self):
        if not self.track or not self.available(): return
        path, _ = QFileDialog.getOpenFileName(self, '원하는 음색의 기준 음원 선택', '', AUDIO_FILTER)
        if path:
            self.reference_combo.blockSignals(True)
            self.reference_combo.addItem(Path(path).stem+' · 내 기준', path)
            self.reference_combo.setCurrentIndex(self.reference_combo.count()-1)
            self.reference_combo.blockSignals(False)
            self.use_reference_file(path, Path(path).stem)

    def prepare_reference_preview(self, *, names=None, chosen=None, after_ready=None):
        if not self.track or not self.available(): return
        track, project = self.track, self.project
        track.master_started = True
        try:
            requested = names
            if requested is None:
                requested = list(dict.fromkeys([i['name'] for i in self.reference_choices]
                    +list(track.reference_results)+([track.reference_label] if track.reference_label else [])
                    +([EXTERNAL] if self.external_reference_path() else [])))
            references = {}
            for name in requested:
                saved_reference = track.reference_results.get(name, {}).get('reference')
                source = (project.path(saved_reference) if after_ready and saved_reference
                          and project.path(saved_reference).is_file() else self.reference_input(name))
                if source is None:
                    if names is not None:
                        raise ValueError(name+' 기준 WAV가 없습니다. 기준 파일을 확인하세요.')
                    continue
                reference = project.import_file(source, folder='cache/references')
                references[name] = project.path(reference)
            if not references:
                raise ValueError('먼저 기준 음원을 등록하세요.')
            for name, path in references.items():
                self.add_reference_option(name)
            if not self.save_project(): return
        except Exception as exc:
            self.error(exc)
            return
        chosen = chosen or track.master_selection
        cleanup_mode, eq_enabled, eq_gains = self.processing_settings()
        same_settings = (cleanup_mode, eq_enabled, eq_gains) == (track.cleanup_mode, track.eq_enabled, track.eq_gains)
        gains = normalized_eq(eq_enabled, eq_gains)
        def work(progress, cancel):
            source, cleanup_info = prepare_cleanup(project.path(track.audio), cleanup_mode, project.root/'cache',
                                                   progress=lambda p: progress(p*.18), cancel=cancel)
            results = prepare_reference_set(source, references, project.root/'cache',
                                            progress=lambda p: progress(.18+p*.62), cancel=cancel)
            buffers = {}
            for index, (name, (path, info)) in enumerate(results.items()):
                info = dict(info, cleanup=cleanup_info)
                path, info = prepare_eq(path, info, gains, project.root/'cache',
                    progress=lambda p, i=index: progress(.8+.19*(i+p)/len(results)), cancel=cancel)
                data = decode(path, cancel=cancel)
                if data.shape != self.player.data.shape:
                    raise ValueError(f'{name}: 생성 결과의 길이가 원본과 다릅니다.')
                buffers[name] = data, info, path
            progress(1)
            return buffers
        def done(buffers):
            self.invalidate_master()
            track.cleanup_mode, track.eq_enabled, track.eq_gains = cleanup_mode, eq_enabled, eq_gains
            if names is None or not same_settings:
                self.reference_buffers = buffers
            else:
                self.reference_buffers.update(buffers)
            for name, (_, _, path) in buffers.items():
                entry = track.reference_results.setdefault(name, {})
                entry['reference'] = project.relative(references[name])
                if entry.get('preview') != project.relative(path):
                    entry.pop('master', None)
                entry['preview'] = project.relative(path)
            self.select_master_option(chosen)
            self.processing_changed()
            self.master_scroll.ensureWidgetVisible(self.reference_option_buttons[chosen], 0, 16)
            self.status.setText(f'{len(buffers)}개 프리셋 생성 완료 · 비교한 뒤 사용할 결과를 확정하세요.')
            if after_ready:
                self.after_job_action = after_ready
        self.job((f'{chosen} 마스터링 중…' if names is not None else f'프리셋 {len(references)}개 전체 마스터링 중…')
                 +' 완료된 결과는 재사용합니다.', work, done)

    def switch_to_reference(self):
        if not self.track or not self.available(): return
        self.master_engine.setCurrentIndex(self.master_engine.findData('reference'))
        self.match.setChecked(False)
        self.prepare_reference_preview()

    def subtitle_tab(self):
        page, layout = QWidget(), QVBoxLayout()
        page.setLayout(layout)
        layout.addWidget(label('가사·타이밍은 편집 후 프로젝트에 자동 저장되고 영상 제작과 공유됩니다. SRT는 필요할 때만 내보내세요.'))
        tools = row(button('자막 불러오기', self.import_subtitles), button('가사 TXT 불러오기', self.import_lyrics),
                    button('SRT 내보내기', self.save_srt), button('되돌리기', self.undo),
                    button('현재 자막 공백 채우기', self.fill_existing_gaps))
        layout.addLayout(tools)
        split = QSplitter(Qt.Orientation.Horizontal)
        lyrics_panel, ly = QWidget(), QVBoxLayout()
        lyrics_panel.setLayout(ly)
        ly.setContentsMargins(0, 0, 8, 0)
        ly.addWidget(label('원본 가사 · 한 줄에 한 구절'))
        self.lyrics = QPlainTextEdit()
        self.lyrics.setMinimumHeight(65)
        self.lyrics.setPlaceholderText('[Verse] 같은 구간 표시는 생략됩니다.\n가사를 노래 순서대로 붙여넣으세요.')
        self.lyrics.textChanged.connect(self.lyrics_changed)
        ly.addWidget(self.lyrics, 1)
        self.model = QComboBox()
        self.model.addItems(['small · 균형 / 기본', 'base · 빠르게', 'medium · 정확도 우선'])
        self.model.setMinimumHeight(36)
        self.model.setToolTip('처음 선택한 모델은 다운로드합니다. 로컬 GPU/CPU에서 실행하며 결과는 듣고 보정하세요.')
        self.fill_gaps = QCheckBox('짧은 가사 공백 채우기')
        self.fill_gaps.setChecked(True)
        self.gap_seconds = spin(.1, 30, 3, .1)
        self.gap_seconds.setSuffix(' 초 미만')
        self.gap_seconds.setMinimumHeight(36)
        self.fill_gaps.toggled.connect(self.lyric_options_changed)
        self.gap_seconds.valueChanged.connect(self.lyric_options_changed)
        self.gap_seconds.setMaximumWidth(115)
        generation = row(self.model, self.fill_gaps, self.gap_seconds, button('가사 자동 배치', self.auto_align, True))
        layout.addLayout(generation)
        split.addWidget(lyrics_panel)
        self.cue_table = QTableWidget(0, 3)
        self.cue_delegate = CueDelegate(self.cue_table)
        self.cue_table.setItemDelegate(self.cue_delegate)
        self.cue_table.setHorizontalHeaderLabels(['시작', '종료', '가사 (두 번 클릭해 편집)'])
        self.cue_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.cue_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.cue_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.cue_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.cue_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.cue_table.setAlternatingRowColors(True)
        self.cue_table.itemChanged.connect(self.cue_changed)
        self.cue_table.cellClicked.connect(self.cue_clicked)
        self.cue_table.cellDoubleClicked.connect(self.cue_double_clicked)
        split.addWidget(self.cue_table)
        split.setSizes([270, 650])
        layout.addWidget(split, 1)
        self.subtitle_lines = QComboBox()
        self.subtitle_lines.addItems(['1줄로 표시', '2줄로 표시'])
        self.subtitle_lines.setCurrentIndex(1)
        self.subtitle_lines.setMaximumWidth(120)
        self.subtitle_lines.currentIndexChanged.connect(lambda index: self.line_mode.setCurrentIndex(index))
        self.subtitle_preview = label('재생하거나 자막을 선택하면 이곳에 표시됩니다.')
        self.subtitle_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.subtitle_preview.setMinimumHeight(48)
        self.subtitle_preview.setStyleSheet('font-size: 16px; color: #e8e0ff; background: #181d29; border-radius: 5px;')
        self.delta = spin(.01, 60, .1, .05)
        self.delta.setSuffix(' 초씩')
        self.delta.setMaximumWidth(100)
        self.all_cues = QCheckBox('전체 자막')
        preview_row = row(self.subtitle_lines, self.delta, self.all_cues, self.subtitle_preview)
        preview_row.setStretch(3, 1)
        layout.addLayout(preview_row)
        self.edge_buttons = {}
        edge_row = row(button('← 당기기', lambda: self.shift_cues(-1)),
                       button('밀기 →', lambda: self.shift_cues(1)))
        for edge, direction, text, tip in (
                ('start', -1, '← 앞 늘리기', '시작만 앞당깁니다. 종료는 그대로 유지합니다.'),
                ('start', 1, '앞 줄이기 →', '시작만 늦춥니다. 종료는 그대로 유지합니다.'),
                ('end', -1, '← 뒤 줄이기', '종료만 앞당깁니다. 시작은 그대로 유지합니다.'),
                ('end', 1, '뒤 늘리기 →', '종료만 늦춥니다. 시작은 그대로 유지합니다.')):
            control = button(text, lambda checked=False, e=edge, d=direction: self.resize_cues(d, edge=e))
            control.setToolTip(tip+' 위의 초 단위만큼 조절합니다.')
            self.edge_buttons[(edge, direction)] = control
            edge_row.addWidget(control, 1)
        layout.addLayout(edge_row)
        layout.addLayout(row(button('현재 = 시작', lambda: self.mark_time(False)), button('현재 = 종료', lambda: self.mark_time(True)),
                            button('＋ 자막', self.add_cue), button('선택 삭제', self.delete_cues), button('분할', self.split_cue), button('병합', self.merge_cues)))
        self.cue_status = label('파형의 자막 블록을 끌면 이동하고, 양 끝을 끌면 길이가 바뀝니다.')
        layout.addWidget(self.cue_status)
        self.skip_subtitles = QCheckBox('자막 없이 진행')
        self.skip_subtitles.toggled.connect(self.subtitle_skip_changed)
        layout.addLayout(row(self.skip_subtitles, button('자막 확정 · 영상 설정으로', self.confirm_subtitles, True)))
        return page

    def subtitle_skip_changed(self, checked):
        if self.track and not self.syncing:
            self.track.subtitle_skipped = checked
            self.changed()

    def lyric_options_changed(self, *_):
        self.gap_seconds.setEnabled(self.fill_gaps.isChecked())
        if self.track and not self.syncing:
            self.track.fill_lyric_gaps = self.fill_gaps.isChecked()
            self.track.lyric_gap_seconds = self.gap_seconds.value()
            self.changed()

    def fill_existing_gaps(self):
        if not self.track or not self.available(): return
        if not self.fill_gaps.isChecked():
            self.status.setText('짧은 가사 공백 채우기를 체크한 뒤 적용하세요.')
            return
        self.remember()
        self.save_project()
        self.project.snapshot('before-fill-lyric-gaps')
        count = fill_short_gaps(self.track.cues, self.gap_seconds.value())
        self.populate_cues()
        self.refresh_preview()
        self.save_project()
        self.status.setText(f'{count}개 공백을 앞 가사의 종료 시간을 늘려 채웠습니다. 되돌리기로 취소할 수 있습니다.')

    def position_control(self, spinbox, name):
        panel = QWidget()
        layout = row()
        panel.setLayout(layout)
        up = button('▲', lambda: spinbox.setValue(spinbox.value()-spinbox.singleStep()))
        down = button('▼', lambda: spinbox.setValue(spinbox.value()+spinbox.singleStep()))
        for control, text in ((up, '위로'), (down, '아래로')):
            control.setFixedWidth(38)
            control.setAutoRepeat(True)
            control.setToolTip(name+' '+text+' · 길게 누르면 계속 이동')
            control.setAccessibleName(name+' '+text)
        layout.addWidget(up)
        layout.addWidget(spinbox, 1)
        layout.addWidget(down)
        return panel

    def color_control(self, key):
        control = button('색상 선택', lambda: self.choose_color(key))
        self.color_buttons[key] = control
        return control

    def update_color_controls(self):
        if not self.project: return
        for key, control in self.color_buttons.items():
            target, field = self.video_color_target(key)
            value = getattr(target, field)
            control.setText('■  '+value.upper()+'  · 변경')
            control.setStyleSheet(f'text-align: left; border-left: 8px solid {value};')

    def video_tab(self):
        page, layout = QWidget(), QVBoxLayout()
        page.setLayout(layout)
        self.video_mode = QTabBar()
        self.video_mode.addTab('쇼츠 설정')
        self.video_mode.addTab('플레이리스트 설정')
        self.video_mode.currentChanged.connect(self.profile_changed)
        self.video_complete = label('음원별 쇼츠 / 플레이리스트 설정')
        layout.addLayout(row(self.video_mode, self.video_complete))
        layout.addLayout(row(button('이미지 등록', self.import_image),
                             button('작업한 자막 불러오기', self.choose_subtitle_version)))
        self.video_templates = RecentSettingsCombo()
        self.video_templates.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.video_templates.setMinimumContentsLength(20)
        self.video_templates.opening.connect(self.refresh_video_templates)
        self.video_templates.activated.connect(self.import_video_template)
        layout.addLayout(row(label('완료된 설정 가져오기'), self.video_templates))
        self.use_master = QCheckBox('선택한 마스터링 음원 사용')
        self.show_captions = QCheckBox('자막 표시')
        self.use_master.toggled.connect(self.video_track_changed)
        self.show_captions.toggled.connect(self.video_track_changed)
        layout.addLayout(row(self.use_master, self.show_captions))
        self.video_subtitle_status = label('자막 제작에서 편집한 내용을 자동으로 공유합니다.')
        layout.addWidget(self.video_subtitle_status)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.preview = VideoCanvas()
        preview_panel = QWidget()
        preview_layout = QVBoxLayout(preview_panel)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        self.preview_layout_toggle = QCheckBox('정지 중 빈 구간에 대표 자막 표시')
        self.preview_layout_toggle.setChecked(True)
        self.preview_layout_toggle.toggled.connect(lambda _: self.on_position(self.player.position))
        self.preview_layout_toggle.toggled.connect(self.remember_video_options)
        preview_layout.addWidget(self.preview_layout_toggle)
        preview_layout.addWidget(self.preview, 1)
        self.preview_seek = QSlider(Qt.Orientation.Horizontal)
        self.preview_seek.setToolTip('영상 미리보기 재생 위치')
        self.preview_seek.valueChanged.connect(lambda value: self.player.seek(value/1000))
        preview_layout.addWidget(self.preview_seek)
        self.preview_hint = label('')
        preview_layout.addWidget(self.preview_hint)
        split.addWidget(preview_panel)
        self.video_controls = QTabWidget()
        self.video_controls.setMinimumWidth(345)
        self.video_controls.setMaximumWidth(460)
        self.video_controls.setStyleSheet('QTabBar::tab { padding: 9px 12px; }')
        self.color_buttons = {}
        forms = []
        for title in ('자막', '이웃', '이펙트', '출력'):
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            controls = QWidget()
            form = QFormLayout(controls)
            form.setContentsMargins(12, 14, 12, 14)
            form.setHorizontalSpacing(12)
            form.setVerticalSpacing(10)
            form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            scroll.setWidget(controls)
            self.video_controls.addTab(scroll, title)
            forms.append(form)
        self.font_box = QFontComboBox()
        self.font_box.setCurrentFont(QFont('맑은 고딕'))
        self.font_size = spin(1, 600, 36, .5)
        self.font_size.setSuffix(' pt')
        self.font_size.setToolTip('최대 글자 크기 · 1pt = 96/72px · 실제 글자 폭을 측정하여 화면 폭 80% 안에서만 자동 축소합니다.')
        self.font_bold = QCheckBox('굵게')
        self.font_bold.setChecked(True)
        self.color_button = self.color_control('color')
        self.outline_button = self.color_control('outline_color')
        self.shadow_on = QCheckBox('그림자 표시')
        self.shadow_color_button = self.color_control('shadow_color')
        self.shadow_size = spin(0, 20, 2, .5)
        self.shadow_size.setSuffix(' px')
        self.shadow_size.setToolTip('0이면 그림자를 표시하지 않습니다.')
        self.neighbor_color_button = self.color_control('neighbor_color')
        self.neighbor_size = spin(0, 30, 3, .5)
        self.neighbor_size.setSuffix(' pt 작게')
        self.neighbor_size.setToolTip('현재 자막보다 작게 표시 · 출력 해상도에서 1pt = 96/72px')
        self.neighbor_shadow_on = QCheckBox('그림자 표시')
        self.neighbor_shadow_color_button = self.color_control('neighbor_shadow_color')
        self.neighbor_shadow_size = spin(0, 20, 2, .5)
        self.neighbor_shadow_size.setSuffix(' px')
        self.outline_size = spin(0, 12, 2.2, .2)
        self.outline_size.setSuffix(' px')
        self.outline_size.setToolTip('0이면 테두리를 표시하지 않습니다.')
        self.pos_x = spin(5, 95, 50, 1)
        self.pos_y = spin(5, 95, 79, 1)
        self.pos_y.setSuffix(' %')
        self.caption_height = self.position_control(self.pos_y, '자막 높이')
        self.text_width = spin(20, 98, 80, 1)
        self.scale_x = spin(50, 200, 100, 5)
        self.scale_y = spin(50, 200, 100, 5)
        self.line_mode = QComboBox()
        self.line_mode.addItems(['1줄', '2줄'])
        self.line_mode.setCurrentIndex(1)
        self.neighbor_mode = QComboBox()
        self.neighbor_mode.addItems(['현재 자막만', '앞 + 현재 + 뒤 자막', '현재 + 뒤 자막'])
        self.neighbor_mode.setToolTip('이웃 자막은 위로 이동하며 크기가 바뀝니다. 1.5초 이하의 짧은 공백은 연결하고 긴 간주는 비웁니다.')
        self.visualizer = QComboBox()
        self.visualizer.addItems(['이퀄라이저 막대', '파형', '없음'])
        self.viz_y = spin(5, 97, 91, 1)
        self.viz_y.setSuffix(' %')
        self.visualizer_height = self.position_control(self.viz_y, '이펙트 높이')
        self.viz_color = self.color_control('visualizer_color')
        self.viz_thickness = spin(0, 30, 0, .5)
        self.viz_thickness.setSuffix(' px')
        self.viz_thickness.setSpecialValueText('자동')
        self.viz_thickness.setToolTip('출력 영상 기준 선·막대 두께. 0은 이미지 폭에 맞춘 자동 두께입니다.')
        self.viz_width = spin(5, 100, 70, 1)
        self.viz_width.setSuffix(' %')
        self.viz_width.setToolTip('화면 가로 폭 기준 · 중앙 정렬 · 100%는 양 끝까지 표시')
        self.viz_shadow_size = spin(0, 30, 0, .5)
        self.viz_shadow_size.setSuffix(' px')
        self.viz_shadow_size.setSpecialValueText('없음')
        self.viz_shadow_size.setToolTip('출력 영상 기준 그림자 크기 · 오른쪽 아래로 드리웁니다. 0은 그림자를 끕니다.')
        self.viz_shadow_color = self.color_control('visualizer_shadow_color')
        self.transition = QComboBox()
        self.transition.addItems(['크로스페이드', '검정으로 전환', '바로 연결'])
        self.transition_time = spin(.1, 5, 1, .1)
        self.fps = QComboBox()
        self.fps.addItems(['30 fps', '24 fps', '60 fps'])
        self.encoder = QComboBox()
        self.encoder.addItems(['자동 (GPU 우선)', 'CPU', 'NVIDIA GPU'])
        self.canvas = QComboBox()
        for title, value in [('입력 이미지 크기', 'image'), ('쇼츠 1080 × 1920', '1080x1920'),
                             ('쇼츠 720 × 1280', '720x1280'), ('가로 1920 × 1080', '1920x1080'),
                             ('가로 1280 × 720', '1280x720')]:
            self.canvas.addItem(title, value)
        groups = [
            [('폰트 종류', self.font_box), ('폰트 크기', self.font_size), ('굵게', self.font_bold),
             ('자막 색상', self.color_button), ('그림자 두께', self.shadow_size),
             ('그림자 색상', self.shadow_color_button), ('테두리 두께', self.outline_size),
             ('테두리 색상', self.outline_button), ('세로 높이', self.caption_height), ('줄 수', self.line_mode)],
            [('표시 방식', self.neighbor_mode), ('자막 색상', self.neighbor_color_button), ('크기 차이', self.neighbor_size),
             ('그림자', self.neighbor_shadow_on), ('그림자 색상', self.neighbor_shadow_color_button),
             ('그림자 크기', self.neighbor_shadow_size)],
            [('재생 이펙트', self.visualizer), ('색상', self.viz_color), ('두께', self.viz_thickness),
             ('가로 넓이', self.viz_width), ('세로 높이', self.visualizer_height),
             ('그림자 두께', self.viz_shadow_size), ('그림자 색상', self.viz_shadow_color)],
            [('해상도', self.canvas), ('프레임', self.fps), ('인코더', self.encoder)]]
        for form, fields in zip(forms, groups):
            for text, widget in fields:
                caption = QLabel(text)
                caption.setMinimumWidth(88)
                widget.setMinimumHeight(36)
                form.addRow(caption, widget)
        forms[1].addRow(label('폰트·굵기·테두리·배치는 현재 자막을 따릅니다. 색상·크기 차이·그림자는 여기서 조절합니다.'))
        forms[2].addRow(label('가로는 항상 중앙입니다. ▲ 위로 / ▼ 아래로 이동하며 미리보기에서 바로 확인할 수 있습니다.'))
        self.video_controls.insertTab(3, self.title_controls_tab(), '제목')
        split.addWidget(self.video_controls)
        split.setSizes([650, 385])
        layout.addWidget(split, 1)
        self.video_info = label('영상 설정은 음원별로 보관합니다. 마지막 설정은 새 작업의 초기값으로만 사용합니다.')
        layout.addWidget(self.video_info)
        self.only_selected = QCheckBox('선택한 음원')  # Legacy callers; export now has its own workspace.
        self.only_selected.setChecked(True)
        layout.addLayout(row(button('현재 형식 설정 확정', self.confirm_video_settings, True),
                            button('완료 목록 · 파일 제작으로', lambda: self.tabs.setCurrentIndex(3))))
        for widget in (self.font_size, self.outline_size, self.pos_x, self.pos_y, self.text_width, self.scale_x, self.scale_y, self.viz_y, self.transition_time,
                       self.shadow_size, self.neighbor_size, self.neighbor_shadow_size, self.viz_thickness, self.viz_width,
                       self.viz_shadow_size):
            widget.valueChanged.connect(self.video_settings_changed)
        for widget in (self.line_mode, self.neighbor_mode, self.visualizer, self.transition, self.fps, self.encoder, self.canvas):
            widget.currentIndexChanged.connect(self.video_settings_changed)
        self.font_box.currentFontChanged.connect(self.video_settings_changed)
        self.font_bold.toggled.connect(self.video_settings_changed)
        self.shadow_on.toggled.connect(lambda on: None if self.syncing else self.shadow_size.setValue(2 if on else 0))
        self.neighbor_shadow_on.toggled.connect(self.video_settings_changed)
        return page

    def error(self, text):
        QMessageBox.warning(self, '확인해 주세요', str(text)[:4000])

    def available(self):
        if self.worker and self.worker.isRunning():
            self.status.setText('진행 중인 작업이 끝난 뒤 시도해 주세요.')
            return False
        return True

    def job(self, message, function, success, *, track_ids=None):
        if not self.available():
            return
        self.status.setText(message)
        self.job_track_ids = track_ids if track_ids is not None else ([self.track.id] if self.track else [])
        self.progress.setValue(round(100*self.batch_completed/self.batch_total) if self.batch_active else 0)
        self.cancel_button.setEnabled(True)
        self.track_list.setEnabled(False)
        self.tabs.setEnabled(False)
        worker = Worker(function, self)
        self.worker = worker
        worker.progress.connect(lambda value: self.progress.setValue(
            round((self.batch_completed+value/100)/self.batch_total*100) if self.batch_active else value)
            if self.worker is worker else None)
        worker.message.connect(lambda message: self.status.setText(message+
            (' · 현재 음원 확정 후 중지' if self.batch_active and self.batch_stop_requested else ''))
            if self.worker is worker else None)
        worker.result.connect(lambda result: success(result) if not worker.cancel.is_set() else None)
        worker.failed.connect(self.job_error)
        worker.finished.connect(lambda: self.job_done(worker))
        worker.start()
        self.update_batch_controls()
        self.refresh_tracks()

    def job_done(self, worker=None):
        if worker is not None and worker is not self.worker: return
        self.cancel_button.setEnabled(False)
        self.track_list.setEnabled(True)
        self.tabs.setEnabled(True)
        self.job_track_ids = []
        self.importing_paths = []
        self.refresh_tracks()
        self.refresh_outputs()
        self.update_stage_state()
        self.update_reference_status()
        self.update_batch_controls()
        action, self.after_job_action = self.after_job_action, None
        if action:
            action()
        if self.pending_imports and not self.batch_active and (not self.worker or not self.worker.isRunning()):
            pending, self.pending_imports = self.pending_imports, []
            self.import_queue_label.setText('')
            self.add_audio(pending)

    def job_error(self, text):
        self.status.setText(text[:160])
        if self.batch_active:
            self.batch_failure = text
            self.after_job_action = self.finish_batch_mastering
            return
        if '취소' not in text:
            self.error(text)

    def cancel_job(self):
        if self.batch_active:
            self.request_batch_stop()
            return
        if self.worker:
            self.worker.cancel.set()
            self.status.setText('취소 요청 중… 모델 처리 단위가 끝나면 중단합니다.')

    def when_idle(self, action, message):
        if self.batch_active:
            self.request_batch_stop()
            self.status.setText('일괄 중지를 예약했습니다. 현재 음원이 확정된 뒤 다시 실행해 주세요.')
            return
        if self.after_job_action:
            self.status.setText('요청한 작업을 처리하고 있습니다.')
            return
        if self.worker:
            self.worker.cancel.set()  # Also discard a result already queued for delivery.
        if self.worker and self.worker.isRunning():
            self.after_job_action = action
            self.status.setText(message)
        else:
            action()

    def reset_project(self):
        if not self.project: return
        project = self.project
        answer = QMessageBox.question(self, '작업 목록 초기화',
            f'왼쪽 작업 목록 {len(project.tracks)}개를 비울까요?\n'
            '음원별 설정·진행 상황·파일은 05 작업 이력에 그대로 보관합니다.\n'
            '같은 음원을 다시 등록하거나 이력에서 선택하면 이어서 작업할 수 있습니다.',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes: return
        def reset():
            if self.project is not project: return
            self.autosave.stop()
            self.player.stop()
            if not self.save_project(): return
            self.pending_imports.clear()
            self.importing_paths.clear()
            self.import_queue_label.setText('')
            project.reset_workspace()
            self.undo_states.clear()
            self.set_project(project)
            self.refresh_library(reload=True)
            self.status.setText('작업 목록 초기화 완료 · 음원별 설정과 파일은 05 작업 이력에서 이어서 사용할 수 있습니다.')
        self.when_idle(reset, '진행 중인 작업을 취소한 뒤 작업 목록을 비웁니다…')

    def save_config(self):
        temporary = self.config_path.with_suffix('.json.tmp')
        temporary.write_text(json.dumps(self.config, ensure_ascii=False, indent=2), encoding='utf-8')
        temporary.replace(self.config_path)

    def save_project(self, *, commit_editor=True):
        if self.project:
            try:
                if commit_editor:
                    self.cue_delegate.flush()
                self.project.save()
                self.autosave.stop()
                self.save_state.setText('음원 설정 자동 저장됨')
                self.update_stage_state()
                return True
            except Exception as exc:
                self.save_state.setText('저장 실패 · 다시 시도하세요')
                self.error(f'프로젝트 저장 실패: {exc}')
                return False
        return True

    def changed(self):
        if not self.syncing and self.project:
            self.save_state.setText('변경 내용 저장 중…')
            self.autosave.start()
            self.update_stage_state()

    def page_changed(self, index):
        if index < 3 and not self.stage_allowed(index):
            self.tabs.setCurrentIndex(self.allowed_stage() if self.track else 4)
            return
        if self.project:
            self.wave.setVisible(index < 2)
            self.transport_panel.setVisible(index < 3 and self.track is not None)
            self.wave.setMinimumHeight(90 if index == 1 else 125)
            self.save_project()
            self.refresh_preview()
            if index == 4:
                self.refresh_library(reload=True)

    def set_project(self, project, *, activate_id=None):
        if self.project is None or self.project.root != project.root:
            lock = QLockFile(str(project.root/'.studio.lock'))
            lock.setStaleLockTime(0)
            if not lock.tryLock(0):
                raise RuntimeError('다른 Music Stuio for hoons 창에서 이 프로젝트를 사용 중입니다. 그 창을 먼저 닫아 주세요.')
            if self.project_lock:
                self.project_lock.unlock()
            self.project_lock = lock
        self.player.stop()
        self.autosave.stop()
        self.project = project
        if activate_id:
            project.activate(activate_id)
            project.save()
        for track in project.all_tracks:
            ensure_profiles(track, project.video)
        self.track = None
        self.project_title.setText('음원별 작업 보관함')
        self.library_label.setText(str(Path(self.config['library'])))
        self.config['last_project'] = str(project.root/'project.json')
        self.save_config()
        self.load_video_settings()
        self.refresh_tracks()
        self.refresh_outputs()
        self.refresh_library(reload=True)
        self.refresh_production(restore=True)
        if project.tracks:
            self.track_list.blockSignals(True)
            self.track_list.setCurrentRow(0)
            self.track_list.blockSignals(False)
            index = next((i for i, t in enumerate(project.tracks) if t.id == activate_id), 0)
            self.select_track(index)
        else:
            self.clear_selection()

    def new_project(self):
        if not self.available(): return
        name, ok = QInputDialog.getText(self, '새 프로젝트', '프로젝트 이름')
        if ok and name.strip():
            if not self.save_project(): return
            self.set_project(Project.create(Path(self.config['library']), name.strip()))

    def open_project(self):
        if not self.available(): return
        path, _ = QFileDialog.getOpenFileName(self, '프로젝트 열기', self.config['library'], '프로젝트 (project.json)')
        if path:
            try:
                if not self.save_project(): return
                self.set_project(Project.load(path))
            except Exception as exc:
                self.error(exc)

    def choose_library(self):
        if not self.available(): return
        path = QFileDialog.getExistingDirectory(self, '새 프로젝트를 보관할 관리 폴더', self.config['library'])
        if path:
            self.config['library'] = path
            self.save_config()
            self.library_label.setText(path)
            self.status.setText('새 프로젝트는 지정한 폴더에 저장됩니다. 현재 프로젝트는 기존 위치에 유지됩니다.')

    def refresh_tracks(self):
        if not self.project: return
        self.update_batch_controls()
        index = self.track_list.currentRow()
        if self.track:
            index = next((i for i, t in enumerate(self.project.tracks) if t.id == self.track.id), index)
        self.track_list.blockSignals(True)
        self.track_list.clear()
        for i, track in enumerate(self.project.tracks):
            style = progress_label(track)
            if track.id in self.job_track_ids:
                style = '작업 진행중…\n'+style
            self.track_list.addItem(f'{track.name}\n{style}')
            self.track_list.item(i).setData(Qt.ItemDataRole.UserRole, track.id)
            self.track_list.item(i).setToolTip(f'{track.name}\n{style}')
        for path, state in [(p, '등록중…') for p in self.importing_paths] + [(p, '등록 대기') for p in self.pending_imports]:
            self.track_list.addItem(f'{Path(path).stem}\n{state}')
            item = self.track_list.item(self.track_list.count()-1)
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            item.setToolTip(str(path))
        self.track_list.setCurrentRow(min(index, len(self.project.tracks)-1))
        self.track_list.blockSignals(False)
        self.refresh_library()

    def add_autotune_audio(self):
        if not self.project or not self.available(): return
        from .autotune_ui import AutotuneDialog
        self.player.stop()
        dialog = AutotuneDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.output:
            self.add_audio([str(dialog.output)])
        dialog.deleteLater()

    def add_audio(self, paths=None):
        if not isinstance(paths, list):
            paths, _ = QFileDialog.getOpenFileNames(self, '음원 추가', '', AUDIO_FILTER)
        if not paths: return
        if self.worker and self.worker.isRunning():
            self.pending_imports.extend(paths)
            self.import_queue_label.setText(f'등록 대기 {len(self.pending_imports)}개 · 현재 작업 후 추가')
            self.refresh_tracks()
            return
        self.importing_paths = list(paths)
        project = self.project
        def load(progress, cancel):
            added = []
            from .media import duration
            for i, filename in enumerate(paths):
                if cancel.is_set(): raise Cancelled()
                source = Path(filename)
                audio = project.import_file(source)
                # Re-registering an archived song resumes the same independent record.
                existing = next((t for t in project.all_tracks + added if t.audio == audio), None)
                if existing:
                    if not any(t.id == existing.id for t in added):
                        added.append(existing)
                    progress((i+1)/len(paths))
                    continue
                track = Track(name=source.stem, audio=audio, registered_at=datetime.now().astimezone().isoformat(),
                              master_engine='reference' if self.reference_choices else 'basic')
                if self.reference_choices:
                    reference = self.reference_choices[0]
                    track.reference = project.import_file(reference['path'], folder='cache/references')
                    track.reference_label = reference['name']
                track.duration = duration(project.path(track.audio))
                for folder in (source.parent, source.parent.parent):
                    if not track.image:
                        for suffix in ('.png', '.jpg', '.webp', '.jpeg'):
                            if (folder/(source.stem+suffix)).is_file():
                                track.image = project.import_file(folder/(source.stem+suffix))
                                break
                    if not track.subtitle and (folder/(source.stem+'.srt')).is_file():
                        track.subtitle = project.import_file(folder/(source.stem+'.srt'))
                        track.cues = parse(read_text(project.path(track.subtitle)))
                        clamp_ends(track.cues, track.duration)
                        track.lyrics = '\n'.join(c.text for c in track.cues)
                added.append(track)
                ensure_profiles(track)
                if track.image:
                    track.video_profiles['playlist'].image = project.import_file(
                        project.path(track.image), folder='ply_img')
                progress((i+1)/len(paths))
            return added
        def loaded(added):
            for track in added:
                if any(t.id == track.id for t in project.all_tracks):
                    project.activate(track.id)
                else:
                    project.tracks.append(track)
            project.save()
            self.refresh_tracks()
            # Wait until the import worker has emitted finished before starting decode.
            self.status.setText(f'{len(added)}개 음원 등록 완료 · 기존 음원은 저장된 이력을 이어서 사용합니다.')
            if added:
                first = next(i for i, t in enumerate(project.tracks) if t.id == added[0].id)
                self.after_job_action = lambda: self.select_track(first)
        self.job('음원과 같은 이름의 이미지·자막을 가져오는 중…', load, loaded, track_ids=[])

    def clear_selection(self):
        self.track = None
        self.reference_buffers = {}
        self.player.stop()
        self.player.data = None
        self.player.rendered, self.player.rendered_metrics = None, {}
        self.player.metrics = {}
        self.player.processor = self.player.previous_processing = None
        self.player.processing_state = None
        self.player.position = 0
        self.wave.duration = 0
        self.wave.position = 0
        self.wave.peaks[:] = 0
        self.wave.cues = []
        self.wave.update()
        self.track_title.setText('음원을 추가해 시작하세요')
        self.track_info.setText('')
        self.time_label.setText('00:00 / 00:00')
        self.subtitle_preview.setText('재생하거나 자막을 선택하면 이곳에 표시됩니다.')
        self.cue_table.setRowCount(0)
        self.lyrics.blockSignals(True)
        self.lyrics.clear()
        self.lyrics.blockSignals(False)
        self.preview.set_image(None)
        self.preview.audio = None
        self.preview.cues = []
        self.use_master.setChecked(False)
        self.use_master.setEnabled(False)
        self.show_captions.setChecked(False)
        self.show_captions.setEnabled(False)
        self.video_subtitle_status.setText('음원을 추가하면 작업한 자막을 공유하거나 불러올 수 있습니다.')
        self.metrics.setText('음원을 등록하면 선택한 음량과 피크를 표시합니다.')
        self.source_status.setText('현재 입력: 없음')
        self.workflow_status.setText('① 노이즈 정리 · 입력 선택  →  ② 마스터링 비교  →  ③ 확정')
        self.update_reference_status()
        self.update_workflow()
        self.progress.setValue(0)
        self.status.setText('음원 등록으로 시작하세요.')
        self.update_stage_state()

    def select_track(self, index, *, after_load=None):
        if not self.project or index < 0 or index >= len(self.project.tracks):
            return
        if not self.available(): return
        self.cue_delegate.flush()
        if self.autosave.isActive() and not self.save_project(): return
        self.track = self.project.tracks[index]
        self.track_list.blockSignals(True)
        self.track_list.setCurrentRow(index)
        self.track_list.blockSignals(False)
        self.reference_buffers = {}
        self.player.stop()
        self.player.data = None
        self.player.rendered, self.player.rendered_metrics = None, {}
        track = self.track
        if track.master_confirmed and track.master and not track.confirmed_report:
            output = next((o for o in reversed(self.project.outputs) if o['path'] == track.master), None)
            if output:
                track.confirmed_report = copy.deepcopy(output.get('settings', {}))
                track.confirmed_report['selection'] = track.master_selection
        self.track_title.setText(track.name)
        self.track_info.setText(f'{track.duration/60:.1f}분  ·  원본 보관 완료  ·  음원 {index+1}/{len(self.project.tracks)}')
        self.syncing = True
        self.skip_subtitles.setChecked(track.subtitle_skipped)
        self.lyrics.setPlainText(track.lyrics)
        self.fill_gaps.setChecked(track.fill_lyric_gaps)
        self.gap_seconds.setValue(track.lyric_gap_seconds)
        self.intensity.setValue(track.intensity)
        self.delivery_mode.setCurrentIndex(self.delivery_mode.findData(track.delivery_mode))
        self.cleanup_mode.setCurrentIndex(self.cleanup_mode.findData(track.source_cleanup_mode))
        self.eq_enabled.setChecked(track.eq_enabled if track.draft_eq_enabled is None else track.draft_eq_enabled)
        for dial, gain in zip(self.eq_dials, track.eq_gains if track.draft_eq_gains is None else track.draft_eq_gains):
            dial.setValue(round(gain*2))
        self.master_engine.setCurrentIndex(self.master_engine.findData(track.master_engine))
        self.player.reference_mode = track.master_engine == 'reference'
        self.basic_panel.setVisible(track.master_engine == 'basic')
        self.reference_panel.setVisible(track.master_engine == 'reference')
        self.reference_analyze.setVisible(track.master_engine == 'reference')
        self.confirm_button.setVisible(True)
        self.original.setVisible(track.master_engine != 'reference')
        self.mastered.setVisible(track.master_engine != 'reference')
        for name in track.reference_results:
            self.add_reference_option(name)
        reference_index = next((i for i in range(1, self.reference_combo.count())
                                if self.reference_combo.itemText(i).split(' · ')[0] == track.reference_label), 0)
        if track.reference and not reference_index:
            self.reference_combo.addItem(track.reference_label+' · 내 기준', str(self.project.path(track.reference)))
            reference_index = self.reference_combo.count()-1
        self.reference_combo.setCurrentIndex(reference_index)
        self.syncing = False
        self.load_video_settings()
        self.processing_changed()
        self.set_ab(False)
        self.update_reference_status()
        self.select_preset(track.preset, save=False)
        self.populate_cues()
        self.refresh_preview()
        self.master_result.setText(f'저장본: {track.master}' if track.master else '파일명: 원본명_프리셋명_마스터링.wav')
        audio_path = self.project.path(track.audio)
        entries = copy.deepcopy(track.reference_results)
        if track.reference and track.reference_label not in entries:
            entries[track.reference_label] = {'reference': track.reference, 'preview': track.reference_preview}
        def load(progress, cancel):
            selected_mode = track.source_cleanup_mode if track.source_choice == 'cleaned' else 'off'
            cleanup = cached_cleanup(audio_path, selected_mode, self.project.root/'cache')
            saved = (track.master and self.project.path(track.master).is_file()
                     and track.confirmed_report.get('delivery_mode', 'keep') == track.delivery_mode
                     and (track.master_confirmed or track.confirmed_report.get('selection') == track.master_selection))
            if saved and track.confirmed_report.get('output_sha256'):
                saved = file_hash(self.project.path(track.master)) == track.confirmed_report['output_sha256']
            source_missing = cleanup is None and not saved and not track.confirmed_report
            data = decode(self.project.path(track.master) if saved and track.master_selection == 'Original'
                          else cleanup[0] if cleanup else audio_path, cancel=cancel)
            progress(.4)
            metrics = measure(data)
            buffers = {}
            if saved and track.master_selection != 'Original':
                final = self.project.path(track.master)
                info = track.confirmed_report
                if not info:
                    try:
                        info = json.loads(Path(str(final)+'.analysis.json').read_text(encoding='utf-8'))
                    except (OSError, ValueError):
                        info = {}
                rendered = decode(final, cancel=cancel)
                if 'after' not in info:
                    info['after'] = measure(rendered)
                info.setdefault('reference', {'lufs': info['after']['lufs']})
                buffers[track.master_selection] = rendered, info, final
            gains = normalized_eq(track.eq_enabled, track.eq_gains)
            for name, entry in entries.items():
                if name in buffers: continue
                if (not cleanup or selected_mode != track.cleanup_mode or
                    not entry.get('reference') or not self.project.path(entry['reference']).is_file()):
                    continue
                cached = cached_reference(cleanup[0], self.project.path(entry['reference']), self.project.root/'cache')
                if cached:
                    cached = cached_eq(cached[0], dict(cached[1], cleanup=cleanup[1]), gains, self.project.root/'cache')
                if cached:
                    path, info = cached
                    rendered = decode(path, cancel=cancel)
                    if rendered.shape == data.shape:
                        buffers[name] = rendered, info, path
                        if entry.get('preview') != self.project.relative(path):
                            entry.pop('master', None)
                        entry['preview'] = self.project.relative(path)
            progress(1)
            return data, metrics, buffers, cleanup, source_missing
        def loaded(value):
            data, metrics, buffers, cleanup, source_missing = value
            if source_missing:
                self.invalidate_master()
                track.source_choice, track.source_audio = 'original', ''
            elif track.source_choice == 'cleaned' and cleanup:
                track.source_audio = self.project.relative(cleanup[0])
            unavailable = track.master_selection if track.master_selection != 'Original' and track.master_selection not in buffers else ''
            track.duration = metrics['duration']
            self.player.load(data, metrics)
            self.reference_buffers = buffers
            track.reference_results = entries
            if unavailable:
                self.invalidate_master()
            if track.master_confirmed and track.master and not self.project.path(track.master).is_file():
                self.invalidate_master()
            if track.master_engine == 'reference' and track.master_confirmed and not track.master:
                self.invalidate_master()
            for name in entries:
                self.add_reference_option(name)
            if track.master_engine == 'reference':
                self.select_master_option(track.master_selection, persist=False)
            self.change_sound()
            self.processing_changed()
            self.update_reference_status()
            self.wave.set_audio(data)
            self.refresh_preview()
            self.metrics.setText(f"{metrics['lufs'] if metrics['lufs'] is not None else '무음'} LUFS     ·     피크 {metrics['true_peak_db']:.1f} dBTP (추정)     ·     48 kHz")
            self.update_reference_status()
            self.status.setText(f'준비 완료 · {len(buffers)}개 프리셋 사용 가능 · 원본과 결과를 선택하세요.' if track.master_engine == 'reference' else '준비 완료 · 재생하면서 기본 보정을 전환할 수 있습니다.')
            if unavailable and track.master_engine == 'reference':
                self.status.setText(f'{unavailable} 결과가 없어 원본을 선택했습니다. 해당 프리셋 카드를 눌러 다시 생성하세요.')
            if source_missing:
                self.status.setText('정리본이 없어 원본으로 돌아왔습니다. 노이즈 비교에서 다시 선택하고 확정하세요.')
            self.save_project()
            self.navigate_track_stage()
            if after_load:
                self.after_job_action = after_load
        self.job('음원과 파형을 분석하는 중…', load, loaded)

    def navigate_track_stage(self):
        if self.track:
            self.tabs.setCurrentIndex(2 if self.track.master_confirmed and subtitles_ready(self.track)
                                      else 1 if self.track.master_confirmed else 0)

    def move_track(self, step):
        if not self.available() or not self.track: return
        index = self.track_list.currentRow()
        target = index+step
        if 0 <= target < len(self.project.tracks):
            self.project.tracks[index], self.project.tracks[target] = self.project.tracks[target], self.project.tracks[index]
            self.refresh_tracks()
            self.track_list.blockSignals(True)
            self.track_list.setCurrentRow(target)
            self.track_list.blockSignals(False)
            self.save_project()

    def select_preset(self, name, save=True):
        if self.track:
            if save and name != self.track.preset:
                self.invalidate_master()
            self.track.preset = name
        for key, b in self.preset_buttons.items():
            b.setChecked(key == name)
        p = PRESETS[name]
        self.preset_description.setText(p.description+'  추천: '+p.recommended)
        self.player.preset = name
        if save:
            self.set_ab(True)
            self.changed()
            self.refresh_tracks()
        self.player.configure()

    def set_ab(self, mastered):
        if mastered and self.player.reference_mode and self.player.rendered is None:
            mastered = False
        self.player.mastered = mastered
        self.original.setChecked(not mastered)
        self.mastered.setChecked(mastered)
        self.player.configure()

    def change_sound(self, *_):
        if self.syncing: return
        intensity = self.intensity.value()
        self.intensity_label.setText(f'강도 {intensity}')
        if self.track:
            if self.track.master_engine == 'basic' and self.track.intensity != intensity:
                self.invalidate_master()
            self.track.intensity = intensity
        self.player.intensity = intensity
        self.player.match = self.match.isChecked()
        self.player.configure()
        self.update_reference_status()
        self.changed()

    def save_master(self):
        if not self.available() or not self.track: return
        if self.track.master_engine == 'reference' and not self.track.master_confirmed:
            self.status.setText('사용할 음원을 먼저 확정한 뒤 저장하세요.')
            return
        if self.processing_pending() and self.track.master_selection != 'Original':
            self.status.setText('「3 확정 · 자막으로」에서 선택한 프리셋에 변경한 EQ를 적용한 뒤 저장하세요.')
            self.tabs.setCurrentIndex(0)
            return
        track, project = self.track, self.project
        preset, intensity = track.preset, track.intensity
        reference_mode = track.master_engine == 'reference'
        original = reference_mode and track.master_selection == 'Original'
        if reference_mode and not original and track.master_selection not in self.reference_buffers:
            self.status.setText('프리셋 카드를 눌러 결과를 생성하고 확정하세요.')
            return
        if reference_mode:
            preset = ('Cleaned_Deshimmer-'+track.source_cleanup_mode if track.source_choice == 'cleaned' else 'Original') if original else track.master_selection+'_Matchering'
            if not original and track.cleanup_mode != 'off':
                preset += '_Deshimmer-'+track.cleanup_mode
            if not original and any(normalized_eq(track.eq_enabled, track.eq_gains)):
                preset += '_EQ'
        extension = '.mp3' if self.audio_format.currentIndex() else '.wav'
        suffix = '' if original else '_마스터링'
        path = unique_path(project.root/'wav_mastering'/f'{safe_name(track.name)}_{safe_name(preset)}{suffix}{extension}')
        self.player.stop()
        def work(progress, cancel):
            if original:
                source = project.path(track.master) if track.master_confirmed and track.master else self.source_path(track)
                report = export_original(source, path, progress=progress, cancel=cancel)
                if track.source_choice == 'cleaned':
                    report.update(engine='deshimmer-source', preset='Cleaned', cleanup_mode=track.source_cleanup_mode)
                    path.with_name(path.name+'.analysis.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
                return report
            if reference_mode:
                _, info, prepared = self.reference_buffers[track.master_selection]
                return export_reference(project.path(track.audio), project.path(track.reference), path, project.root/'cache',
                                        label=track.reference_label, progress=progress, cancel=cancel, prepared=(prepared, info))
            return export_master(self.source_path(track), path, preset, intensity, progress=progress, cancel=cancel)
        def done(report):
            # Additional MP3/WAV exports must not replace the confirmed workflow WAV.
            report['track'] = track.id
            if not original and not track.master_confirmed and path.suffix.lower() == '.wav':
                track.master = project.relative(path)
            if reference_mode and not original and not track.master_confirmed:
                track.reference_preview = project.relative(self.reference_buffers[track.master_selection][2])
                track.reference_results[track.master_selection]['master'] = project.relative(path)
                track.use_master = True
            kind = ('audio-cleaned' if track.source_choice == 'cleaned' else 'audio-original') if original else 'master'
            project.record_output(path, kind, report)
            self.master_result.setText(f"저장됨 · {path.name}\n{report['before']['lufs']} → {report['after']['lufs']} LUFS / {report['after']['true_peak_db']} dBTP")
            self.status.setText('선택한 음원 저장 완료 · '+(self.source_label() if original else preset))
            self.refresh_outputs()
            self.refresh_preview()
        self.job('마스터 음원을 처리하고 피크를 검증하는 중…', work, done)

    def remember(self):
        if not self.track: return
        states = self.undo_states.setdefault(self.track.id, [])
        states.append(copy.deepcopy(self.track.cues))
        del states[:-50]

    def undo(self):
        if not self.track: return
        states = self.undo_states.get(self.track.id, [])
        if states:
            state = states.pop()
            if isinstance(state, dict):
                for key, value in state.items():
                    setattr(self.track, key, value)
                self.lyrics.blockSignals(True)
                self.lyrics.setPlainText(self.track.lyrics)
                self.lyrics.blockSignals(False)
            else:
                self.track.cues = state
            self.populate_cues()
            self.refresh_tracks()
            self.refresh_preview()
            self.changed()

    def choose_subtitle_version(self):
        if not self.available() or not self.track: return
        if not self.save_project(): return
        dialog = QDialog(self)
        dialog.setWindowTitle('작업한 자막 불러오기')
        dialog.resize(820, 600)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label('현재 프로젝트와 이전 작업 기록에서 선택하세요.\n선택한 자막을 현재 음원에 복사합니다. 기존 편집은 되돌리기로 복원할 수 있습니다.'))
        listing = QListWidget()
        listing.setTextElideMode(Qt.TextElideMode.ElideRight)
        layout.addWidget(listing, 1)
        preview = QPlainTextEdit()
        preview.setReadOnly(True)
        layout.addWidget(preview, 1)
        versions = []
        use = button('선택한 자막 사용', dialog.accept, True)
        use.setEnabled(False)

        def populate(source):
            found = subtitle_versions(source)
            found.sort(key=lambda v: v.track_id != self.track.id)
            versions[:] = found
            listing.clear()
            for version in versions:
                listing.addItem(version.title)
                listing.item(listing.count()-1).setToolTip(version.title)
            if versions:
                listing.setCurrentRow(0)
            else:
                preview.setPlainText('보관된 자막이 없습니다. 다른 프로젝트나 SRT를 불러올 수 있습니다.')

        def selected(index):
            use.setEnabled(0 <= index < len(versions))
            if index < 0:
                preview.clear()
                return
            version = versions[index]
            preview.setPlainText('\n\n'.join(
                f'{timestamp(c.start)} → {timestamp(c.end)}\n{c.text}' for c in version.cues))

        def another_project():
            path, _ = QFileDialog.getOpenFileName(dialog, '자막을 가져올 프로젝트', self.config['library'],
                                                  '프로젝트 (project.json)')
            if path:
                try:
                    populate(path)
                except Exception as exc:
                    self.error(exc)

        listing.currentRowChanged.connect(selected)
        layout.addLayout(row(button('다른 프로젝트…', another_project), button('취소', dialog.reject), use))
        try:
            populate(self.project)
        except Exception as exc:
            dialog.deleteLater()
            self.error(exc)
            return
        chosen = None
        if dialog.exec() == QDialog.DialogCode.Accepted and listing.currentRow() >= 0:
            chosen = versions[listing.currentRow()]
        dialog.deleteLater()
        if chosen:
            self.apply_subtitle_version(chosen)

    def apply_subtitle_version(self, version):
        if not self.track or not self.available(): return
        if not self.save_project(): return
        self.project.snapshot('before-subtitle-reuse')
        self.remember()
        self.undo_states[self.track.id][-1] = {
            key: copy.deepcopy(getattr(self.track, key))
            for key in ('cues', 'lyrics', 'subtitle', 'show_subtitles')}
        self.track.cues = copy.deepcopy(version.cues)
        self.track.lyrics = version.lyrics
        # The embedded cues are the source of truth; no external file is needed.
        self.track.subtitle = ''
        self.track.show_subtitles = True
        self.syncing = True
        self.lyrics.setPlainText(self.track.lyrics)
        self.syncing = False
        self.populate_cues()
        self.refresh_tracks()
        self.refresh_preview()
        if self.save_project():
            self.status.setText(f'{len(self.track.cues)}개 자막을 불러와 영상 제작과 공유합니다. 타이밍은 음원에 맞게 확인하세요.')

    def import_subtitles(self, path=None):
        if not self.available() or not self.track: return
        if not isinstance(path, str):
            path, _ = QFileDialog.getOpenFileName(self, '자막 불러오기', '', '자막 (*.srt *.txt)')
        if not path: return
        try:
            cues = parse(read_text(path))
            self.remember()
            self.project.snapshot('import-subtitles')
            self.track.subtitle = self.project.import_file(path)
            self.track.cues = cues
            trimmed = clamp_ends(cues, self.track.duration)
            self.track.lyrics = '\n'.join(c.text for c in cues)
            self.track.show_subtitles = True
            self.syncing = True
            self.lyrics.setPlainText(self.track.lyrics)
            self.syncing = False
            self.populate_cues()
            self.refresh_tracks()
            self.refresh_preview()
            self.save_project()
            if trimmed:
                self.status.setText(f'음원 길이를 넘은 {trimmed}개 자막의 종료를 맞췄습니다. 주황색 행을 확인하세요.')
        except Exception as exc:
            self.error(exc)

    def import_lyrics(self):
        if not self.available() or not self.track: return
        path, _ = QFileDialog.getOpenFileName(self, '가사 텍스트 불러오기', '', '텍스트 (*.txt)')
        if path:
            try:
                relative = self.project.import_file(path)
                if relative not in self.track.files:
                    self.track.files.append(relative)
                self.lyrics.setPlainText(read_text(path))
            except Exception as exc:
                self.error(exc)

    def lyrics_changed(self):
        if self.track and not self.syncing:
            self.track.lyrics = self.lyrics.toPlainText()
            self.changed()

    def auto_align(self):
        if not self.available() or not self.track: return
        if self.track.master_engine == 'reference' and not self.track.master_confirmed:
            self.status.setText('마스터링 화면에서 사용할 음원을 먼저 확정하세요.')
            self.tabs.setCurrentIndex(0)
            return
        if not self.track.lyrics.strip():
            self.error('원본 가사를 입력하세요.')
            return
        track, project = self.track, self.project
        self.remember()
        project.snapshot('before-auto-align')
        self.player.stop()
        model = ['small', 'base', 'medium'][self.model.currentIndex()]
        fill_gaps, gap_seconds = self.fill_gaps.isChecked(), self.gap_seconds.value()
        def work(progress, cancel):
            cues, report = align_lyrics(project.path(track.master if track.use_master else track.audio), track.lyrics,
                                       ROOT/'models', model, progress=progress, cancel=cancel)
            report['filled_gaps'] = fill_short_gaps(cues, gap_seconds) if fill_gaps else 0
            return cues, report
        def done(value):
            cues, report = value
            track.cues = cues
            self.populate_cues()
            self.refresh_tracks()
            self.refresh_preview()
            self.save_project()
            self.status.setText(f"자동 배치 완료 · {len(cues)}개 / 짧은 공백 연결 {report['filled_gaps']}개 / 우선 확인 {report['review_count']}개 · {report['device']}")
        self.job(f'가사를 자동 정렬하는 중… {model} 모델 / 첫 실행은 다운로드가 필요합니다.', work, done)

    def populate_cues(self):
        cues = self.track.cues if self.track else []
        self.cue_table.blockSignals(True)
        self.cue_table.setRowCount(len(cues))
        for i, cue in enumerate(cues):
            for j, value in enumerate([timestamp(cue.start), timestamp(cue.end), cue.text.replace('\n', ' ↵ ')]):
                item = QTableWidgetItem(value)
                if cue.review:
                    item.setForeground(QColor('#f2bf78'))
                    item.setToolTip('자동 배치가 불확실한 구간입니다. 듣고 시간을 확인하세요.')
                self.cue_table.setItem(i, j, item)
        self.cue_table.blockSignals(False)
        self.wave.cues = cues
        self.wave.update()
        self.preview.cues = cues
        self.preview.update()
        issues = validate(cues, self.track.duration if self.track else 0)
        self.cue_status.setText(('⚠ '+ ' / '.join(issues[:2])) if issues else f'{len(cues)}개 자막 · Ctrl+I 시작 / Ctrl+O 종료 · 가사는 ↵로 줄을 나눌 수 있습니다.')

    def cue_changed(self, item):
        if not self.track or self.syncing: return
        i, j = item.row(), item.column()
        old = copy.deepcopy(self.track.cues)
        try:
            cue = self.track.cues[i]
            if j == 0: cue.start = seconds(item.text())
            elif j == 1: cue.end = seconds(item.text())
            else: cue.text = item.text().replace(' ↵ ', '\n').replace('↵', '\n')
            if not math.isfinite(cue.start) or not math.isfinite(cue.end) or cue.start < 0 or cue.end <= cue.start:
                raise ValueError('종료는 시작보다 뒤여야 합니다.')
            cue.review = False
            self.undo_states.setdefault(self.track.id, []).append(old)
            self.populate_cues()
            self.changed()
        except (ValueError, OverflowError) as exc:
            self.track.cues = old
            self.populate_cues()
            self.error(exc)

    def cue_clicked(self, i, j):
        if self.track and i < len(self.track.cues):
            self.wave.selected = i
            self.wave.update()
            self.player.seek(self.track.cues[i].start)

    def cue_double_clicked(self, i, j):
        if j != 2 or not self.track: return
        text, ok = QInputDialog.getMultiLineText(self, '자막 문구', '줄바꿈은 Enter로 입력합니다.', self.track.cues[i].text)
        if ok:
            self.remember()
            self.track.cues[i].text = text.strip()
            self.populate_cues()
            self.changed()

    def wave_selected(self, index):
        self.remember()
        self.cue_table.selectRow(index)

    def wave_edited(self, index, start, end):
        if self.track and index < len(self.track.cues):
            self.track.cues[index].start, self.track.cues[index].end = start, end
            self.track.cues[index].review = False
            self.populate_cues()
            self.cue_table.selectRow(index)
            self.changed()

    def selected_cues(self):
        if not self.track: return []
        if self.all_cues.isChecked(): return list(range(len(self.track.cues)))
        return sorted({item.row() for item in self.cue_table.selectedItems()})

    def shift_cues(self, direction):
        if not self.track: return
        self.remember()
        shift(self.track.cues, self.selected_cues(), self.delta.value()*direction, self.track.duration)
        self.populate_cues()
        self.changed()

    def resize_cues(self, direction, *, edge='end'):
        if not self.track: return
        self.cue_delegate.flush()
        indices = self.selected_cues()
        if not indices: return
        self.remember()
        for i in indices:
            c = self.track.cues[i]
            offset = self.delta.value()*direction
            if edge == 'start':
                c.start = round(max(0, min(c.end-.05, c.start+offset)), 3)
            else:
                c.end = round(max(c.start+.05, min(self.track.duration, c.end+offset)), 3)
            c.review = False
        self.populate_cues()
        for i in indices:
            for j in range(self.cue_table.columnCount()):
                self.cue_table.item(i, j).setSelected(True)
        self.changed()

    def mark_time(self, end):
        if not self.track: return
        indices = self.selected_cues()
        if not indices: return
        self.remember()
        c = self.track.cues[indices[0]]
        if end: c.end = min(self.track.duration, max(c.start+.05, self.player.position))
        else: c.start = max(0, min(c.end-.05, self.player.position))
        c.review = False
        self.populate_cues()
        self.changed()

    def add_cue(self):
        if not self.track: return
        self.remember()
        start = min(self.player.position, max(0, self.track.duration-.1))
        self.track.cues.append(Cue(start, min(self.track.duration, start+3), '새 자막'))
        self.track.cues.sort(key=lambda c: c.start)
        self.populate_cues()
        self.refresh_preview()
        self.changed()

    def delete_cues(self):
        if not self.track: return
        self.remember()
        indices = set(self.selected_cues())
        self.track.cues = [c for i, c in enumerate(self.track.cues) if i not in indices]
        self.populate_cues()
        self.refresh_preview()
        self.changed()

    def split_cue(self):
        if not self.track: return
        indices = self.selected_cues()
        if not indices: return
        i = indices[0]
        c = self.track.cues[i]
        at = self.player.position
        if not c.start+.05 < at < c.end-.05: at = (c.start+c.end)/2
        self.remember()
        parts = c.text.splitlines()
        if len(parts) == 1:
            words = c.text.split()
            mid = max(1, len(words)//2)
            parts = [' '.join(words[:mid]), ' '.join(words[mid:]) or '가사 입력']
        self.track.cues[i:i+1] = [Cue(c.start, at, parts[0]), Cue(at, c.end, '\n'.join(parts[1:]))]
        self.populate_cues()
        self.changed()

    def merge_cues(self):
        if not self.track: return
        indices = self.selected_cues()
        if len(indices) < 2 or indices != list(range(indices[0], indices[-1]+1)):
            self.error('연속된 자막을 두 개 이상 선택하세요.')
            return
        self.remember()
        selected = self.track.cues[indices[0]:indices[-1]+1]
        self.track.cues[indices[0]:indices[-1]+1] = [Cue(selected[0].start, selected[-1].end, '\n'.join(c.text for c in selected))]
        self.populate_cues()
        self.changed()

    def save_srt(self):
        self.cue_delegate.flush()
        if not self.track or not self.track.cues: return
        issues = validate(self.track.cues, self.track.duration)
        if issues:
            self.error('\n'.join(issues[:12]))
            return
        path = unique_path(self.project.root/'sub'/f'{safe_name(self.track.name)}_자막.srt')
        try:
            write_srt(self.track.cues, path, self.active_video_settings().lines)
            self.project.record_output(path, 'subtitle', {'lines': self.active_video_settings().lines, 'track': self.track.id})
            self.status.setText(f'SRT 저장 완료 · {path.name}')
            self.refresh_outputs()
        except Exception as exc:
            self.error(exc)

    def import_image(self, path=None):
        if not self.available() or not self.track: return
        if not isinstance(path, str):
            saved = self.config.get('last_image_folder')
            folder = Path(saved) if isinstance(saved, str) and saved else ROOT
            if not folder.is_dir():
                folder = ROOT
            path, _ = QFileDialog.getOpenFileName(self, '이미지 등록', str(folder), IMAGE_FILTER)
        if path:
            try:
                canvas_size(Path(path))
                self.active_profile().image = self.project.import_file(
                    path, folder='ply_img' if self.profile_kind() == 'playlist' else 'short_img')
                self.config['last_image_folder'] = str(Path(path).resolve().parent)
                self.save_config()
                self.load_video_settings()
                self.save_project()
                self.refresh_preview()
            except Exception as exc:
                self.error(exc)

    def caption_output_height(self):
        s, profile = self.active_video_settings(), self.active_profile()
        try:
            return output_size(self.project.path(profile.image), s)[1]
        except (OSError, ValueError, AttributeError):
            return int(s.canvas.split('x')[1]) if 'x' in s.canvas else 1080

    def remember_caption_style(self):
        if not self.track:
            return
        styles = self.config.setdefault('caption_styles', {})
        style = caption_style(self.active_video_settings(), self.caption_output_height())
        self.remember_video_options()
        if styles.get(self.profile_kind()) != style:
            styles[self.profile_kind()] = style
            try:
                self.save_config()
            except OSError as exc:
                self.error(f'마지막 자막 설정을 저장하지 못했습니다: {exc}')

    def remember_video_options(self, *_):
        if self.syncing or not self.track: return
        self.active_profile().preview_layout = self.preview_layout_toggle.isChecked()
        options = self.config.setdefault('video_options', {})
        value = video_options(self.active_profile(), self.preview_layout_toggle.isChecked())
        if options.get(self.profile_kind()) != value:
            options[self.profile_kind()] = value
            try:
                self.save_config()
            except OSError as exc:
                self.error(f'마지막 영상 설정을 저장하지 못했습니다: {exc}')

    def load_video_settings(self):
        s = self.active_video_settings()
        applied = False
        profile = self.active_profile()
        initialize = bool(profile and not profile.settings_initialized and not profile.confirmed)
        saved_options = self.config.get('video_options', {}).get(self.profile_kind(), {})
        if not isinstance(saved_options, dict):
            saved_options = {}
        if initialize:
            if isinstance(saved_options, dict) and saved_options:
                applied = apply_video_options(self.active_profile(), saved_options)
            else:
                self.remember_video_options()
        height = self.caption_output_height()
        if initialize:
            styles = self.config.setdefault('caption_styles', {})
            saved = styles.get(self.profile_kind())
            if isinstance(saved, dict):
                applied = apply_caption_style(s, saved, height) or applied
            else:
                # First use after upgrade starts from the song's existing style.
                self.remember_caption_style()
        if initialize:
            applied = self.apply_remembered_title_styles() or applied
            profile.preview_layout = saved_options.get('preview_layout', True)
        if profile and not profile.settings_initialized:
            profile.settings_initialized = True
            applied = True
        self.syncing = True
        self.preview_layout_toggle.setChecked(profile.preview_layout if profile else True)
        self.font_box.setCurrentFont(QFont(s.font))
        for widget, value in [(self.font_size, font_pixels(s, height)/PT_TO_PX), (self.outline_size, s.outline), (self.pos_x, s.x), (self.pos_y, s.y),
            (self.text_width, s.width), (self.scale_x, s.scale_x), (self.scale_y, s.scale_y), (self.viz_y, s.visualizer_y), (self.transition_time, s.transition_seconds)]:
            widget.setValue(value)
        self.font_bold.setChecked(s.bold)
        self.shadow_on.setChecked(s.shadow_enabled)
        self.shadow_size.setValue(s.shadow_size if s.shadow_enabled else 0)
        self.neighbor_size.setValue(s.neighbor_size_offset)
        self.neighbor_shadow_on.setChecked(s.neighbor_shadow_enabled)
        self.neighbor_shadow_size.setValue(s.neighbor_shadow_size)
        self.line_mode.setCurrentIndex(s.lines-1)
        self.subtitle_lines.setCurrentIndex(s.lines-1)
        self.neighbor_mode.setCurrentIndex(['current', 'both', 'next'].index(s.neighbors))
        self.visualizer.setCurrentIndex(['bars', 'wave', 'none'].index(s.visualizer))
        self.viz_thickness.setValue(s.visualizer_thickness or 0)
        self.viz_width.setValue(s.visualizer_width)
        self.viz_shadow_size.setValue(s.visualizer_shadow_size)
        self.load_title_settings()
        self.transition.setCurrentIndex(['fade', 'black', 'cut'].index(s.transition))
        self.fps.setCurrentIndex([30, 24, 60].index(s.fps))
        self.encoder.setCurrentIndex(['auto', 'cpu', 'gpu'].index(s.encoder))
        index = self.canvas.findData(s.canvas)
        if index < 0:
            self.canvas.addItem(s.canvas, s.canvas)
            index = self.canvas.count()-1
        self.canvas.setCurrentIndex(index)
        self.syncing = False
        self.update_color_controls()
        self.update_video_controls()
        self.refresh_video_templates()
        if applied:
            self.changed()

    def update_video_controls(self):
        self.shadow_color_button.setEnabled(self.shadow_size.value() > 0)
        neighbors = self.neighbor_mode.currentIndex() != 0
        for widget in (self.neighbor_color_button, self.neighbor_size, self.neighbor_shadow_on):
            widget.setEnabled(neighbors)
        for widget in (self.neighbor_shadow_color_button, self.neighbor_shadow_size):
            widget.setEnabled(neighbors and self.neighbor_shadow_on.isChecked())
        for widget in (self.viz_color, self.visualizer_height, self.viz_thickness, self.viz_width, self.viz_shadow_size):
            widget.setEnabled(self.visualizer.currentIndex() != 2)
        self.viz_shadow_color.setEnabled(self.visualizer.currentIndex() != 2 and self.viz_shadow_size.value() > 0)

    def video_settings_changed(self, *_):
        if self.syncing or not self.project or not self.track: return
        s = self.active_video_settings()
        s.font = self.font_box.currentFont().family()
        s.font_size_pt, s.outline = self.font_size.value(), self.outline_size.value()
        s.x, s.y, s.width = self.pos_x.value(), self.pos_y.value(), self.text_width.value()
        s.scale_x, s.scale_y = int(self.scale_x.value()), int(self.scale_y.value())
        s.bold = self.font_bold.isChecked()
        s.shadow_enabled, s.shadow_size = self.shadow_size.value() > 0, self.shadow_size.value()
        s.neighbor_size_offset = self.neighbor_size.value()
        s.neighbor_shadow_enabled = self.neighbor_shadow_on.isChecked()
        s.neighbor_shadow_size = self.neighbor_shadow_size.value()
        s.lines = self.line_mode.currentIndex()+1
        self.subtitle_lines.blockSignals(True)
        self.subtitle_lines.setCurrentIndex(s.lines-1)
        self.subtitle_lines.blockSignals(False)
        s.neighbors = ['current', 'both', 'next'][self.neighbor_mode.currentIndex()]
        s.visualizer = ['bars', 'wave', 'none'][self.visualizer.currentIndex()]
        s.visualizer_y = self.viz_y.value()
        s.visualizer_thickness = self.viz_thickness.value() or None
        s.visualizer_width = self.viz_width.value()
        s.visualizer_shadow_size = self.viz_shadow_size.value()
        s.transition = ['fade', 'black', 'cut'][self.transition.currentIndex()]
        s.transition_seconds = self.transition_time.value()
        s.fps = [30, 24, 60][self.fps.currentIndex()]
        s.encoder = ['auto', 'cpu', 'gpu'][self.encoder.currentIndex()]
        s.canvas = self.canvas.currentData()
        self.remember_caption_style()
        self.update_video_controls()
        self.refresh_preview()
        self.on_position(self.player.position)
        self.changed()

    def choose_color(self, key):
        if not self.project: return
        target, field = self.video_color_target(key)
        color = QColorDialog.getColor(QColor(getattr(target, field)), self)
        if color.isValid():
            setattr(target, field, color.name())
            if key.startswith(('title.', 'subtitle.')):
                self.remember_title_styles()
            else:
                self.remember_caption_style()
            self.update_color_controls()
            self.refresh_preview()
            self.changed()

    def video_track_changed(self):
        if not self.track or self.syncing: return
        if self.track.master_engine != 'reference':
            self.track.use_master = self.use_master.isChecked()
        self.active_profile().show_subtitles = self.show_captions.isChecked()
        self.remember_video_options()
        self.refresh_preview()
        self.changed()

    def refresh_preview(self):
        if not self.project or not self.track: return
        profile = self.active_profile()
        self.syncing = True
        reference = self.track.master_engine == 'reference'
        self.use_master.setEnabled(False)
        self.use_master.setText('마스터링 화면에서 확정한 음원 사용')
        self.use_master.setToolTip('음원 변경은 마스터링 화면에서 선택 후 확정하세요.' if reference else '')
        self.use_master.setChecked(self.track.master_confirmed if reference else self.track.use_master and bool(self.track.master))
        self.show_captions.setEnabled(bool(self.track.cues) and not self.track.subtitle_skipped)
        self.show_captions.setChecked(profile.show_subtitles and bool(self.track.cues) and not self.track.subtitle_skipped)
        self.video_subtitle_status.setText(
            f'프로젝트 자막 {len(self.track.cues)}개 공유 중 · 자막 제작의 수정 내용이 바로 반영됩니다.'
            + ('' if self.show_captions.isChecked() else ' (현재 자막 표시 꺼짐)')
            if self.track.cues else '현재 음원에 자막이 없습니다. 작업한 자막을 가져오거나 자막 제작 화면에서 SRT를 불러오세요.')
        self.syncing = False
        self.preview.settings = profile.settings
        self.preview.audio = (None if reference and not self.track.master_confirmed else
                              self.player.rendered if self.track.use_master and self.player.rendered is not None else self.player.data)
        self.preview.cues = self.track.cues
        self.preview.show_subtitles = self.show_captions.isChecked()
        self.preview.set_image(self.project.path(profile.image) if profile.image else None)
        if profile.image:
            try:
                w, h = output_size(self.project.path(profile.image), profile.settings)
                self.preview.output_size = (w, h)
                self.video_info.setText(f'출력 {w} × {h} · H.264 / AAC · 이미지 비율 유지\n설정 확정 후 파일 제작에서 출력하세요. 플레이리스트는 목록 첫 곡의 해상도·프레임에 맞춥니다.')
            except Exception:
                self.video_info.setText('이미지 파일을 확인하세요.')
        else:
            self.video_info.setText('이 형식에 사용할 이미지를 등록하세요.')
        self.on_position(self.player.position)

    def render_video(self, preview=False):
        # Older callers are routed to the completed-song export workspace.
        self.tabs.setCurrentIndex(3)
        self.status.setText('음원별 설정을 확정한 뒤 파일 제작에서 출력할 대상을 선택하세요.')

    def change_zoom(self, index):
        self.wave.zoom = 2**index
        self.wave.start = max(0, min(self.wave.duration-self.wave.duration/self.wave.zoom, self.player.position))
        self.wave.update()

    def loop_selection(self):
        indices = self.selected_cues()
        if self.track and indices:
            self.player.loop_start = min(self.track.cues[i].start for i in indices)
            self.player.loop_end = max(self.track.cues[i].end for i in indices)
        else:
            self.player.loop_start, self.player.loop_end = 0, self.player.duration
        self.loop.setChecked(True)
        self.player.seek(self.player.loop_start)

    def on_position(self, position):
        def fmt(sec): return f'{int(sec)//60:02}:{int(sec)%60:02}'
        self.time_label.setText(f'{fmt(position)} / {fmt(self.player.duration)}')
        self.wave.set_position(position)
        self.preview.position = position
        self.preview.playing = self.player.playing
        self.preview.layout_preview = self.preview_layout_toggle.isChecked()
        self.preview_seek.blockSignals(True)
        self.preview_seek.setRange(0, round(self.player.duration*1000))
        if not self.preview_seek.isSliderDown():
            self.preview_seek.setValue(round(position*1000))
        self.preview_seek.blockSignals(False)
        sample = self.preview.show_subtitles and self.preview.caption_position() != position
        self.preview_hint.setText('대표 자막으로 배치 확인 중 · 실제 영상에서는 이 구간에 자막이 없습니다.' if sample
                                  else '실제 재생 위치 · 아래 슬라이더로 자막 구간을 확인하세요.')
        self.preview.update()
        if self.track:
            active = next((c for c in self.track.cues if c.start <= position < c.end), None)
            self.subtitle_preview.setText(layout_text(active.text, self.active_video_settings().lines) if active else '♪  간주 / 자막 없는 구간')

    def refresh_outputs(self):
        self.outputs.clear()
        if self.project:
            for output in reversed(self.project.outputs):
                self.outputs.addItem(f"{output['kind']}  ·  {output['path']}")

    def open_output(self, item):
        index = self.outputs.row(item)
        output = list(reversed(self.project.outputs))[index]
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.project.path(output['path']))))

    def open_project_folder(self):
        if self.project:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.project.root)))

    def restore_output_recipe(self):
        if not self.available(): return
        index = self.outputs.currentRow()
        if index < 0: return
        record = list(reversed(self.project.outputs))[index]
        recipe = self.project.path(record['path']).with_suffix('.recipe.json')
        if not recipe.exists():
            self.error('영상 제작 설정은 MP4 결과를 선택해야 복원할 수 있습니다.')
            return
        try:
            value = json.loads(recipe.read_text(encoding='utf-8'))
            tracks = [track_from_record(t) for t in value['tracks']]
            for track in tracks:
                for relative in (track.audio, track.image, track.subtitle, track.master):
                    if relative: self.project.path(relative)
            from .project import VideoSettings
            settings = VideoSettings(**value['video'])
            self.project.snapshot('before-recipe-restore')
            self.project.replace_active_tracks(tracks)
            self.project.video = settings
            self.project.save()
            self.set_project(self.project)
        except Exception as exc:
            self.error(exc)

    def verify_project(self):
        if not self.available(): return
        project = self.project
        self.job('보관한 원본의 SHA-256 해시를 확인하는 중…', lambda p, c: project.verify_assets(),
                 lambda issues: QMessageBox.information(self, '원본 검증', '\n'.join(issues) if issues else '모든 원본 복사본이 등록 당시와 일치합니다.'))

    def restore_history(self):
        if not self.available(): return
        path, _ = QFileDialog.getOpenFileName(self, '복원할 편집 기록', str(self.project.root/'history'), '기록 (*.json)')
        if path:
            try:
                value = json.loads(Path(path).read_text(encoding='utf-8'))
                self.project.snapshot('before-restore')
                self.project.replace_active_tracks([track_from_record(t) for t in value['tracks']])
                from .project import VideoSettings
                self.project.video = VideoSettings(**value['video'])
                self.project.save()
                self.set_project(self.project)
            except Exception as exc:
                self.error(exc)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls(): event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        audio = [p for p in paths if Path(p).suffix.lower() in {'.wav', '.mp3', '.flac', '.m4a', '.aac', '.ogg'}]
        if audio:
            self.add_audio(audio)
        elif paths:
            ext = Path(paths[0]).suffix.lower()
            if ext in {'.srt', '.txt'}: self.import_subtitles(paths[0])
            elif ext in {'.png', '.jpg', '.jpeg', '.webp', '.bmp'}: self.import_image(paths[0])

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space and not isinstance(QApplication.focusWidget(), (QLineEdit, QPlainTextEdit)):
            self.player.toggle()
            event.accept()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        if self.batch_active:
            self.request_batch_stop()
            self.status.setText('일괄 중지 예약됨 · 현재 음원의 WAV 확정이 끝난 뒤 창을 닫아 주세요.')
            event.ignore()
            return
        if self.worker and self.worker.isRunning():
            self.cancel_job()
            self.status.setText('작업 취소 중입니다. 끝난 뒤 창을 닫아 주세요.')
            event.ignore()
            return
        self.player.stop()
        if not self.save_project():
            event.ignore()
            return
        if self.project_lock:
            self.project_lock.unlock()
        event.accept()


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--project')
    args = parser.parse_args()
    app = QApplication(sys.argv)
    app.setApplicationName('Music Stuio for hoons')
    app.setFont(QFont('맑은 고딕', 10))
    try:
        window = MainWindow(args.project)
    except Exception as exc:
        QMessageBox.critical(None, '작업 보관함 열기 실패', str(exc))
        sys.exit(1)
    window.show()
    sys.exit(app.exec())

"""Shared title appearance controls with independent song text."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QWidget, QVBoxLayout, QTabWidget, QScrollArea, QFormLayout, QPlainTextEdit, QFontComboBox, QCheckBox

from .title_preferences import title_styles, apply_title_styles


class TitleUI:
    def title_controls_tab(self):
        from .app import spin, label, row, button
        panel = QTabWidget()
        self.title_editors = {}
        for key, caption, size, y in (('title', '제목', 48, 12), ('subtitle', '소제목', 24, 19)):
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            body = QWidget()
            form = QFormLayout(body)
            form.setContentsMargins(12, 14, 12, 14)
            form.setVerticalSpacing(10)
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            controls = {'text': QPlainTextEdit(), 'font': QFontComboBox(),
                        'font_size_pt': spin(1, 600, size, .5), 'bold': QCheckBox('굵게'),
                        'x': spin(0, 100, 50, 1), 'y': spin(0, 100, y, 1),
                        'shadow_size': spin(0, 30, 2, .5), 'outline': spin(0, 30, 2, .5)}
            self.title_editors[key] = controls
            controls['text'].setFixedHeight(72)
            controls['text'].setPlaceholderText(caption+' 입력 · 비우면 숨김 · Enter로 줄바꿈')
            controls['font_size_pt'].setSuffix(' pt')
            controls['shadow_size'].setSuffix(' px')
            controls['outline'].setSuffix(' px')
            for field in ('x', 'y'): controls[field].setSuffix(' %')
            horizontal = QWidget()
            hl = row()
            horizontal.setLayout(hl)
            for text, direction in (('◀', -1), ('▶', 1)):
                arrow = button(text, lambda checked=False, box=controls['x'], d=direction: box.setValue(box.value()+d))
                arrow.setFixedWidth(38)
                arrow.setAutoRepeat(True)
                arrow.setToolTip(caption+(' 왼쪽으로' if direction < 0 else ' 오른쪽으로'))
                hl.addWidget(arrow)
                if direction < 0: hl.addWidget(controls['x'], 1)
            fields = [('텍스트', controls['text']), ('폰트 종류', controls['font']),
                      ('폰트 크기', controls['font_size_pt']), ('굵게', controls['bold']),
                      ('글자 색상', self.color_control(key+'.color')), ('좌우 위치', horizontal),
                      ('상하 위치', self.position_control(controls['y'], caption)),
                      ('그림자 두께', controls['shadow_size']), ('그림자 색상', self.color_control(key+'.shadow_color')),
                      ('테두리 두께', controls['outline']), ('테두리 색상', self.color_control(key+'.outline_color'))]
            for name, widget in fields:
                widget.setMinimumHeight(36)
                form.addRow(name, widget)
            form.addRow(label('마지막 스타일은 새 작업의 초기값입니다. 이미 설정한 음원의 스타일·텍스트는 개별 보관합니다. 위치는 글자 중심 기준이며 두께 0은 효과를 끕니다.'))
            scroll.setWidget(body)
            panel.addTab(scroll, caption)
            controls['text'].textChanged.connect(self.title_settings_changed)
            controls['font'].currentFontChanged.connect(self.title_settings_changed)
            controls['bold'].toggled.connect(self.title_settings_changed)
            for field in ('font_size_pt', 'x', 'y', 'shadow_size', 'outline'):
                controls[field].valueChanged.connect(self.title_settings_changed)
        return panel

    def remember_title_styles(self):
        if not self.track:
            return
        styles = self.config.setdefault('title_styles', {})
        current = title_styles(self.active_video_settings())
        if styles.get(self.profile_kind()) != current:
            styles[self.profile_kind()] = current
            try:
                self.save_config()
            except OSError as exc:
                self.error(f'마지막 제목 설정을 저장하지 못했습니다: {exc}')

    def apply_remembered_title_styles(self):
        if not self.track:
            return False
        saved = self.config.setdefault('title_styles', {}).get(self.profile_kind())
        if isinstance(saved, dict):
            return apply_title_styles(self.active_video_settings(), saved)
        # On first use, seed the format from the existing song without changing it.
        self.remember_title_styles()
        return False

    def load_title_settings(self):
        for key, controls in self.title_editors.items():
            style = getattr(self.active_video_settings(), key)
            controls['text'].setPlainText(style.text)
            controls['font'].setCurrentFont(QFont(style.font))
            controls['bold'].setChecked(style.bold)
            for field in ('font_size_pt', 'x', 'y', 'shadow_size', 'outline'):
                controls[field].setValue(getattr(style, field))

    def title_settings_changed(self, *_):
        if self.syncing or not self.project or not self.track: return
        for key, controls in self.title_editors.items():
            style = getattr(self.active_video_settings(), key)
            style.text = controls['text'].toPlainText()
            style.font = controls['font'].currentFont().family()
            style.bold = controls['bold'].isChecked()
            for field in ('font_size_pt', 'x', 'y', 'shadow_size', 'outline'):
                setattr(style, field, controls[field].value())
        self.remember_title_styles()
        self.refresh_preview()
        self.changed()

    def video_color_target(self, key):
        if '.' in key:
            part, field = key.split('.', 1)
            return getattr(self.active_video_settings(), part), field
        return self.active_video_settings(), key

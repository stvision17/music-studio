"""Explicitly copy a completed song's video settings without touching its content."""
import copy
from datetime import datetime

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox

from .track_library import scan_library
from .workflow import video_ready


class RecentSettingsCombo(QComboBox):
    opening = Signal()

    def showPopup(self):
        self.opening.emit()
        super().showPopup()


def recent_profiles(entries, kind, exclude=None):
    def stamp(entry):
        profile = entry.track.video_profiles[kind]
        for value in (profile.confirmed_at, entry.track.registered_at, entry.project.created):
            try:
                return datetime.fromisoformat(value).timestamp()
            except (TypeError, ValueError):
                pass
        return 0
    ready = [e for e in entries if e.key != exclude and video_ready(e.track, kind)]
    return sorted(ready, key=lambda e: (stamp(e), e.track.name, e.key), reverse=True)[:5]


class VideoTemplatesUI:
    def refresh_video_templates(self):
        if not self.project or not hasattr(self, 'video_templates'): return
        kind = self.profile_kind()
        entries, errors = scan_library(self.config['library'], self.project)
        exclude = (str(self.project.root), self.track.id) if self.track else None
        self.video_template_entries = recent_profiles(entries, kind, exclude)
        combo = self.video_templates
        combo.blockSignals(True)
        combo.clear()
        name = '쇼츠' if kind == 'shorts' else '플레이리스트'
        combo.addItem(f'최근 확정한 {name} 설정 선택 (최대 5개)' if self.video_template_entries
                      else f'가져올 수 있는 {name} 완료 설정이 없습니다')
        for entry in self.video_template_entries:
            profile = entry.track.video_profiles[kind]
            date = (profile.confirmed_at or entry.track.registered_at or entry.project.created)[:10]
            combo.addItem(f'{date} · {entry.track.name} · {entry.project.name}')
        combo.setToolTip('선택하면 제목·소제목 문구와 이미지를 유지하고 나머지 설정을 복사합니다.'
                         + ('\n일부 보관함 읽기 실패: '+' / '.join(errors) if errors else ''))
        combo.blockSignals(False)

    def import_video_template(self, index):
        if not self.track or not self.available() or index <= 0: return
        entries = getattr(self, 'video_template_entries', [])
        if index > len(entries): return
        entry = entries[index-1]
        kind = self.profile_kind()
        if not video_ready(entry.track, kind):
            self.refresh_video_templates()
            return
        target, source = self.active_profile(), entry.track.video_profiles[kind]
        texts = target.settings.title.text, target.settings.subtitle.text
        target.settings = copy.deepcopy(source.settings)
        target.settings.title.text, target.settings.subtitle.text = texts
        target.show_subtitles, target.preview_layout = source.show_subtitles, source.preview_layout
        target.settings_initialized = True
        target.confirmed, target.confirmed_at = '', ''
        self.load_video_settings()
        self.remember_caption_style()
        self.remember_title_styles()
        self.refresh_preview()
        self.on_position(self.player.position)
        if self.save_project():
            self.status.setText(f'{entry.track.name}의 설정을 가져왔습니다. 이미지와 제목 문구는 유지했습니다. 확인 후 설정을 확정하세요.')

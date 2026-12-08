"""Named playlist library and immutable export versions."""
import copy

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QTableWidget, QTableWidgetItem,
                              QHeaderView, QAbstractItemView, QListWidget, QInputDialog)
from .playlist_groups import save_group


class PlaylistGroupsUI:
    def playlist_groups_tab(self):
        from .app import row, button, label
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(label('이름별 플레이리스트 보관함 · 목록과 제작 결과를 함께 보관합니다.'))
        self.playlist_groups_table = QTableWidget(0, 5)
        table = self.playlist_groups_table
        table.setHorizontalHeaderLabels(['플레이리스트 이름', '생성 날짜', '최근 저장', '구성', '제작 상태'])
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in range(1, 5):
            table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        table.itemSelectionChanged.connect(self.playlist_group_selected)
        table.itemDoubleClicked.connect(lambda *_: self.load_playlist_group())
        layout.addWidget(table, 2)
        layout.addLayout(row(button('선택 목록 불러오기', self.load_playlist_group),
                             button('새 빈 목록', self.new_playlist_group)))
        layout.addWidget(label('선택한 그룹의 제작 결과 · 같은 그룹을 다시 제작해도 이전 MP4·SRT는 보존됩니다.'))
        self.playlist_group_outputs = QListWidget()
        self.playlist_group_outputs.itemDoubleClicked.connect(lambda *_: self.open_playlist_group_output())
        layout.addWidget(self.playlist_group_outputs, 1)
        layout.addLayout(row(button('영상 열기', self.open_playlist_group_output),
                             button('통합 SRT 열기', lambda: self.open_playlist_group_output(subtitle=True)),
                             button('이 제작본의 목록 불러오기', self.load_playlist_output_options)))
        return page

    def selected_playlist_group(self):
        row = self.playlist_groups_table.currentRow()
        item = self.playlist_groups_table.item(row, 0)
        key = item.data(Qt.ItemDataRole.UserRole) if item else None
        return next((g for g in self.project.playlist_groups if g['id'] == key), None) if self.project else None

    def refresh_playlist_groups(self):
        if not self.project or not hasattr(self, 'playlist_groups_table'): return
        selected = self.selected_playlist_group()
        key = selected['id'] if selected else self.project.playlist_group_id
        table = self.playlist_groups_table
        table.blockSignals(True)
        groups = sorted(self.project.playlist_groups, key=lambda g: g['created'], reverse=True)
        table.setRowCount(len(groups))
        for row, group in enumerate(groups):
            results = group['outputs']
            status = ('제작 완료' if results[-1]['options'] == group['options'] else '구성 변경 · 이전 제작 있음') if results else '목록 저장'
            options = group['options']
            values = (group['name'], group['created'][:16].replace('T', ' '), group['updated'][:16].replace('T', ' '),
                      f'{len(options["tracks"])}곡 × {options["loops"]}회', status+f' · {len(results)}개')
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                if col == 0: item.setData(Qt.ItemDataRole.UserRole, group['id'])
                table.setItem(row, col, item)
            if group['id'] == key: table.selectRow(row)
        table.blockSignals(False)
        self.playlist_group_selected()

    def playlist_group_selected(self):
        self.playlist_group_outputs.clear()
        group = self.selected_playlist_group()
        if not group: return
        for output in reversed(group['outputs']):
            path = self.project.path(output['path'])
            self.playlist_group_outputs.addItem(output['created'][:16].replace('T', ' ')+' · '+path.name+
                                               ('' if path.is_file() else ' · 파일 없음'))
            self.playlist_group_outputs.item(self.playlist_group_outputs.count()-1).setData(Qt.ItemDataRole.UserRole, output)

    def save_playlist_group(self, *, new=False, name=None):
        if not self.project or not self.available(): return None
        options = copy.deepcopy(self.project.playlist)
        if name is not None: options['name'] = name
        try:
            group = save_group(self.project, options, self.project.playlist_group_id, new=new)
            self.project.playlist_group_id = group['id']
            self.project.playlist = copy.deepcopy(group['options'])
            if not self.save_project(): return None
            self.refresh_production(restore=True)
            self.status.setText(f'플레이리스트 목록 저장 완료 · {group["name"]}')
            return group
        except (ValueError, OSError) as exc:
            self.error(exc)
            return None

    def save_playlist_group_as(self):
        if not self.project or not self.available(): return
        name, ok = QInputDialog.getText(self, '새 플레이리스트로 저장', '새 이름', text=self.project.playlist['name']+' 복사')
        if ok: self.save_playlist_group(new=True, name=name)

    def load_playlist_group(self):
        if not self.project or not self.available(): return
        group = self.selected_playlist_group()
        if group: self.load_playlist_options(group['options'], group['id'])

    def load_playlist_options(self, options, group_id):
        self.project.snapshot('before-playlist-load')
        self.project.playlist = copy.deepcopy(options)
        self.project.playlist_group_id = group_id
        self.refresh_production(restore=True)
        self.production_tabs.setCurrentIndex(1)
        self.save_project()
        self.status.setText('목록을 불러왔습니다. 곡을 추가·제거한 뒤 「목록 저장」 또는 「다른 이름으로 저장」하세요.')

    def new_playlist_group(self):
        if not self.project or not self.available(): return
        self.load_playlist_options({'name': '새 플레이리스트', 'tracks': [], 'loops': 1, 'fade_seconds': 1.}, '')

    def load_playlist_output_options(self):
        if not self.project or not self.available(): return
        item = self.playlist_group_outputs.currentItem()
        group = self.selected_playlist_group()
        if item and group:
            self.load_playlist_options(item.data(Qt.ItemDataRole.UserRole)['options'], group['id'])

    def open_playlist_group_output(self, *, subtitle=False):
        item = self.playlist_group_outputs.currentItem()
        if not item: return
        path = self.project.path(item.data(Qt.ItemDataRole.UserRole)['path'])
        if subtitle: path = path.with_suffix('.srt')
        if not path.is_file():
            self.error('파일이 없습니다: '+str(path))
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

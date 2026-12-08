"""The fifth page owns saved song history; the sidebar is just an editing list."""
from collections import defaultdict

from PySide6.QtCore import Qt, QLockFile
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QListWidget, QTabWidget, QMessageBox)

from .project import Project, MEDIA_FOLDERS
from .track_library import LibraryEntry, scan_library, bundle_files, deletion_plan, delete_bundles
from .workflow import progress_label, subtitles_ready


class LibraryUI:
    def library_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        title = QLabel('음원별 작업 이력')
        title.setObjectName('heading')
        layout.addWidget(title)
        layout.addWidget(QLabel('관리 폴더에 저장된 모든 음원 · 자막 확정까지 전체 완료 · 영상은 여러 번 제작할 수 있습니다.'))
        bar = QHBoxLayout()
        self.library_search = QLineEdit()
        self.library_search.setPlaceholderText('음원 이름 또는 보관함 검색')
        self.library_search.textChanged.connect(lambda: self.refresh_library())
        bar.addWidget(self.library_search, 1)
        refresh = QPushButton('새로고침')
        refresh.clicked.connect(lambda: self.refresh_library(reload=True))
        bar.addWidget(refresh)
        layout.addLayout(bar)
        self.history_table = QTableWidget(0, 5)
        self.history_table.setHorizontalHeaderLabels(['음원', '진행 상황', '자막', '작업 목록', '보관함'])
        self.history_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.history_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.history_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.history_table.verticalHeader().hide()
        self.history_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for i in range(1, 5):
            self.history_table.horizontalHeader().setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        self.history_table.itemSelectionChanged.connect(self.library_selection_changed)
        self.history_table.itemDoubleClicked.connect(lambda *_: self.resume_library_track())
        layout.addWidget(self.history_table, 3)
        self.library_summary = QLabel('')
        self.library_summary.setWordWrap(True)
        layout.addWidget(self.library_summary)
        actions = QHBoxLayout()
        self.resume_history_button = QPushButton('선택 음원 이어서 작업')
        self.resume_history_button.clicked.connect(self.resume_library_track)
        actions.addWidget(self.resume_history_button)
        folder = QPushButton('선택 음원 보관함 열기')
        folder.clicked.connect(self.open_library_folder)
        actions.addWidget(folder)
        actions.addStretch()
        self.delete_history_button = QPushButton('선택 음원 · 작업 이력 삭제')
        self.delete_history_button.setStyleSheet(
            'QPushButton { color: #ffb3b3; } QPushButton:disabled { color: #5c6576; }')
        self.delete_history_button.clicked.connect(self.delete_library_tracks)
        actions.addWidget(self.delete_history_button)
        layout.addLayout(actions)
        details = QTabWidget()
        self.bundle_list = QListWidget()
        self.bundle_list.itemDoubleClicked.connect(self.open_bundle_file)
        details.addTab(self.bundle_list, '선택 음원의 파일 묶음')
        self.outputs = QListWidget()
        self.outputs.itemDoubleClicked.connect(self.open_output)
        details.addTab(self.outputs, '현재 보관함의 제작 결과')
        layout.addWidget(details, 2)
        more = QHBoxLayout()
        for text, callback in (('원본 무결성 확인', self.verify_project),
                               ('기록에서 복원', self.restore_history),
                               ('선택한 영상의 제작 설정 복원', self.restore_output_recipe)):
            button = QPushButton(text)
            button.clicked.connect(callback)
            more.addWidget(button)
        layout.addLayout(more)
        layout.addWidget(QLabel('왼쪽 목록 초기화는 이력을 보존합니다. 이력 삭제는 확인 후 전용 파일도 지우며, 다른 음원과 공유한 파일은 유지합니다.'))
        self.library_entries = []
        self.library_errors = []
        return page

    def selected_library_entries(self):
        keys = {self.history_table.item(index.row(), 0).data(Qt.ItemDataRole.UserRole)
                for index in self.history_table.selectionModel().selectedRows()}
        return [entry for entry in self.library_entries if entry.key in keys]

    def refresh_library(self, *, reload=False):
        if not self.project or not hasattr(self, 'history_table'):
            return
        keys = {entry.key for entry in self.selected_library_entries()}
        if reload:
            self.library_entries, self.library_errors = scan_library(self.config['library'], self.project)
        else:
            self.library_entries = [e for e in self.library_entries if e.project.root != self.project.root]
            self.library_entries.extend(LibraryEntry(self.project, t) for t in self.project.all_tracks)
        entries = sorted(self.library_entries, key=lambda e: (e.track.name.casefold(), str(e.project.root), e.track.id))
        query = self.library_search.text().strip().casefold()
        visible = [e for e in entries if query in (e.track.name+' '+e.project.name).casefold()]
        table = self.history_table
        table.blockSignals(True)
        table.setRowCount(len(visible))
        for row, entry in enumerate(visible):
            track, project = entry.track, entry.project
            active = any(t.id == track.id for t in project.tracks)
            values = (track.name, progress_label(track),
                      '사용 안 함' if track.subtitle_skipped and subtitles_ready(track) else f'{len(track.cues)}개',
                      '등록됨' if active else '보관중', project.name)
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(str(project.root) if col == 4 else f'{track.name}\n{value}')
                if col == 0:
                    item.setData(Qt.ItemDataRole.UserRole, entry.key)
                if col == 1:
                    item.setForeground(QColor('#92dbad' if value == '전체 완료' else '#e8c88c'))
                table.setItem(row, col, item)
            if entry.key in keys:
                for col in range(5):
                    table.item(row, col).setSelected(True)
        table.blockSignals(False)
        complete = sum(progress_label(e.track) == '전체 완료' for e in entries)
        self.library_summary.setText(
            f'전체 {len(entries)}곡 · 전체 완료 {complete}곡 · 검색 결과 {len(visible)}곡'
            + (' · 읽기 실패: '+' / '.join(self.library_errors) if self.library_errors else ''))
        self.library_selection_changed()

    def library_selection_changed(self):
        selected = self.selected_library_entries()
        self.resume_history_button.setEnabled(len(selected) == 1)
        self.delete_history_button.setEnabled(bool(selected))
        self.bundle_list.clear()
        if len(selected) != 1:
            self.bundle_list.addItem('음원 하나를 선택하면 원본·마스터링·자막·영상 파일 묶음을 확인할 수 있습니다.')
            return
        entry = selected[0]
        def order(path):
            folder = path.relative_to(entry.project.root).parts[0]
            return (MEDIA_FOLDERS.index(folder) if folder in MEDIA_FOLDERS else len(MEDIA_FOLDERS), str(path))
        for path in sorted(bundle_files(entry.project, [entry.track.id], include_snapshots=False), key=order):
            if not path.is_file():
                continue
            self.bundle_list.addItem(f'{entry.project.relative(path)} · {path.stat().st_size/1024**2:.1f} MB')
            item = self.bundle_list.item(self.bundle_list.count()-1)
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            item.setToolTip(str(path))

    def open_library_folder(self):
        entries = self.selected_library_entries()
        if entries:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(entries[0].project.root)))

    def open_bundle_file(self, item):
        path = item.data(Qt.ItemDataRole.UserRole)
        if path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def resume_library_track(self):
        if not self.available():
            return
        entries = self.selected_library_entries()
        if len(entries) != 1 or not self.save_project():
            return
        entry = entries[0]
        try:
            if entry.project.root != self.project.root:
                self.set_project(Project.load(entry.project.root), activate_id=entry.track.id)
            else:
                self.project.activate(entry.track.id)
                self.project.save()
                self.refresh_tracks()
                self.select_track(next(i for i, t in enumerate(self.project.tracks) if t.id == entry.track.id))
            self.tabs.setCurrentIndex(2 if subtitles_ready(entry.track) and entry.track.master_confirmed
                                      else 1 if entry.track.master_confirmed else 0)
            self.refresh_library()
        except Exception as exc:
            self.error(exc)

    def delete_library_tracks(self):
        if not self.available():
            return
        entries = self.selected_library_entries()
        if not entries or not self.save_project():
            return
        groups = defaultdict(set)
        for entry in entries:
            groups[entry.project.root].add(entry.track.id)
        locks, projects = [], []
        try:
            for root, ids in groups.items():
                if root == self.project.root:
                    project = self.project
                else:
                    lock = QLockFile(str(root/'.studio.lock'))
                    lock.setStaleLockTime(0)
                    if not lock.tryLock(0):
                        raise RuntimeError(f'다른 창에서 사용 중인 보관함입니다: {root.name}')
                    locks.append(lock)
                    project = Project.load(root)
                projects.append((project, ids, deletion_plan(project, ids)))
            count = sum(len(plan['files']) for _, _, plan in projects)
            size = sum(plan['bytes'] for _, _, plan in projects)
            names = '\n'.join('• '+e.track.name for e in entries[:8])
            answer = QMessageBox.question(self, '음원 작업 이력 삭제',
                f'{names}\n\n선택한 {len(entries)}곡의 설정·자막·이력을 삭제할까요?\n'
                f'이 음원만 사용하는 보관 파일 {count}개 ({size/1024**2:.1f} MB)도 삭제됩니다.\n'
                '다운로드 폴더의 원본과 다른 음원이 공유하는 파일은 유지합니다.\n'
                '삭제 후 같은 음원을 등록하면 새 작업으로 시작합니다. 이 작업은 되돌릴 수 없습니다.',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
            self.autosave.stop()
            self.player.stop()
            selected_id = self.track.id if self.track else None
            failures, deleted, total = [], 0, 0
            for project, ids, _ in projects:
                if project is self.project and selected_id in ids:
                    self.clear_selection()
                report = delete_bundles(project, ids)
                failures.extend(report['failures'])
                deleted += report['deleted']
                total += report['bytes']
                for track_id in ids:
                    self.undo_states.pop(track_id, None)
            self.refresh_tracks()
            self.refresh_outputs()
            self.refresh_production(restore=True)
            self.update_stage_state()
            self.refresh_library(reload=True)
            self.status.setText(f'{len(entries)}곡 작업 이력 삭제 · 파일 {deleted}개 / {total/1024**2:.1f} MB 정리')
            if self.track is None and self.project.tracks:
                self.select_track(0)
            if failures:
                self.error('이력 삭제는 반영했습니다. 일부 파일 정리에 실패했습니다:\n'+'\n'.join(failures[:12]))
        except Exception as exc:
            self.refresh_library(reload=True)
            self.error(exc)
        finally:
            for lock in locks:
                lock.unlock()

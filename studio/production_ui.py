"""Song-specific checkpoints and the separate export workspace."""
from __future__ import annotations

import copy
from datetime import datetime

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QTabWidget, QListWidget,
    QListWidgetItem, QAbstractItemView, QSpinBox, QLineEdit, QSplitter, QComboBox)

from .project import ensure_profiles, safe_name, unique_path
from .subtitles import validate, write_srt
from .workflow import subtitle_signature, subtitles_ready, video_signature, video_ready, ready_for_export
from .production import export_shorts, export_playlist


class ProductionUI:
    def allowed_stage(self):
        return (2 if self.track and self.track.master_confirmed and subtitles_ready(self.track)
                else 1 if self.track and self.track.master_confirmed else 0)

    def stage_allowed(self, index):
        return index >= 3 or bool(self.track and index <= self.allowed_stage())

    def update_stage_access(self):
        current = self.tabs.currentIndex()
        self.tabs.blockSignals(True)
        for index in range(5):
            self.tabs.setTabEnabled(index, self.stage_allowed(index))
            self.tabs.setTabToolTip(index, '' if self.stage_allowed(index) else
                '왼쪽에서 음원을 선택하세요.' if not self.track else
                '마스터링을 먼저 확정하세요.' if index == 1 else '마스터링과 자막을 먼저 확정하세요.')
        target = current if self.stage_allowed(current) else self.allowed_stage() if self.track else 4
        self.tabs.setCurrentIndex(target)
        self.tabs.blockSignals(False)
        if current != target:
            self.page_changed(target)

    def profile_kind(self):
        return 'playlist' if self.video_mode.currentIndex() else 'shorts'

    def active_profile(self):
        return ensure_profiles(self.track)[self.profile_kind()] if self.track else None

    def active_video_settings(self):
        profile = self.active_profile()
        return profile.settings if profile else self.project.video

    def profile_changed(self, *_):
        if self.syncing or not self.project: return
        self.load_video_settings()
        self.refresh_preview()
        self.update_stage_state()

    def update_stage_state(self):
        if not hasattr(self, 'production_tabs'): return
        self.update_stage_access()
        track = self.track
        stages = [bool(track and track.master_confirmed),
                  bool(track and subtitles_ready(track)),
                  bool(track and video_ready(track, self.profile_kind()))]
        started = [bool(track and (track.master_started or track.master_confirmed)),
                   bool(track and track.master_confirmed),
                   bool(track and track.master_confirmed and subtitles_ready(track))]
        for i, (name, complete) in enumerate(zip(('마스터링', '자막 제작', '영상 설정'), stages)):
            self.tabs.setTabText(i, f'{i+1:02} {name} · '+('완료' if complete else '수정중' if started[i] else '대기'))
        if track:
            profile = self.active_profile()
            self.video_complete.setText(
                f'{"쇼츠" if self.profile_kind() == "shorts" else "플레이리스트"} 설정 · '
                + ('완료' if stages[2] else '수정중') + ' · 음원별 설정 보관 · 마지막 설정은 새 작업의 초기값으로 사용합니다.')
        else:
            self.video_complete.setText('음원을 등록해 영상 설정을 시작하세요.')
        self.refresh_tracks()
        self.refresh_production()

    def confirm_subtitles(self):
        if not self.track or not self.available(): return
        self.cue_delegate.flush()
        track = self.track
        if not track.master_confirmed:
            self.status.setText('먼저 마스터링 화면에서 음원을 확정하세요.')
            self.tabs.setCurrentIndex(0)
            return
        track.subtitle_skipped = self.skip_subtitles.isChecked()
        if not track.subtitle_skipped:
            issues = validate(track.cues, track.duration)
            if not track.cues: issues.insert(0, '자막을 만들거나 「자막 없이 진행」을 선택하세요.')
            if issues:
                self.error('\n'.join(issues[:8]))
                return
            try:
                signature = subtitle_signature(track)
                if track.subtitle_confirmed != signature or not track.subtitle_output or not self.project.path(track.subtitle_output).is_file():
                    path = unique_path(self.project.root/'sub'/f'{safe_name(track.name)}_확정.srt')
                    write_srt(track.cues, path)  # Keep authored line breaks; video layout is independent.
                    track.subtitle_output = self.project.relative(path)
                    self.project.record_output(path, 'subtitle', {'track': track.id, 'confirmed': True})
            except Exception as exc:
                self.error(exc)
                return
        track.subtitle_confirmed = subtitle_signature(track)
        if not self.save_project(): return
        self.tabs.setCurrentIndex(2)
        self.status.setText('자막 없이 진행하도록 확정했습니다.' if track.subtitle_skipped else '확정 자막을 SRT로 저장하고 영상 설정으로 이동했습니다.')
        self.update_stage_state()
        self.refresh_tracks()

    def confirm_video_settings(self):
        if not self.track or not self.available(): return
        track, profile = self.track, self.active_profile()
        if not track.master_confirmed or not subtitles_ready(track):
            self.status.setText('마스터링과 자막 단계를 먼저 확정하세요. 자막이 필요 없으면 자막 없이 확정할 수 있습니다.')
            return
        if not profile.image or not self.project.path(profile.image).is_file():
            self.error('현재 영상 형식에 사용할 이미지를 등록하세요.')
            return
        if profile.show_subtitles and not track.subtitle_skipped:
            issues = validate(track.cues, track.duration)
            if issues:
                self.error('\n'.join(issues[:8]))
                return
        profile.confirmed = video_signature(track, self.profile_kind())
        profile.confirmed_at = datetime.now().astimezone().isoformat()
        if self.save_project():
            self.update_stage_state()
            self.refresh_tracks()
            self.status.setText('음원별 영상 설정 저장 완료 · 파일 제작에서 쇼츠 또는 플레이리스트를 출력하세요.')

    def production_tab(self):
        from .app import label, button, row, spin
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(label('완료한 음원으로 파일 제작', 'heading'))
        layout.addWidget(label('자막까지 완료한 모든 음원입니다. 제작 후에도 계속 사용할 수 있습니다. 설정 확인이 필요한 음원은 두 번 클릭해 수정하세요.'))
        self.production_sort = QComboBox()
        for title, value in [('등록 날짜 · 최신순', 'newest'), ('등록 날짜 · 오래된순', 'oldest'),
                             ('이름 · 오름차순', 'name'), ('이름 · 내림차순', 'name_desc')]:
            self.production_sort.addItem(title, value)
        layout.addLayout(row(label('음원 정렬'), self.production_sort))
        self.production_sort.currentIndexChanged.connect(lambda _: self.refresh_production())
        self.production_tabs = QTabWidget()
        layout.addWidget(self.production_tabs, 1)
        shorts = QWidget()
        sl = QVBoxLayout(shorts)
        self.short_ready = QListWidget()
        self.short_ready.itemDoubleClicked.connect(lambda item: self.edit_production_track(item, 'shorts'))
        sl.addWidget(self.short_ready, 1)
        sl.addWidget(label('체크한 음원을 각각 MP4로 저장합니다. 다시 제작하면 해당 음원의 기존 쇼츠 파일을 덮어씁니다.'))
        sl.addLayout(row(button('전체 선택', lambda: self.check_all_shorts(True)),
                         button('선택 해제', lambda: self.check_all_shorts(False)),
                         button('선택 쇼츠 개별 제작', self.start_shorts, True)))
        self.short_folder_button = button('쇼츠 저장 폴더 열기', lambda: self.open_output_folder('shorts'))
        sl.addWidget(self.short_folder_button)
        self.production_tabs.addTab(shorts, '쇼츠 · 개별 파일')
        playlist = QWidget()
        pl = QVBoxLayout(playlist)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.playlist_available = QListWidget()
        self.playlist_available.itemDoubleClicked.connect(lambda item: self.edit_production_track(item, 'playlist'))
        self.playlist_available.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.playlist_available.setToolTip('플레이리스트 설정을 완료한 음원')
        self.playlist_order = QListWidget()
        self.playlist_order.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.playlist_order.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        split.addWidget(self.playlist_available)
        split.addWidget(self.playlist_order)
        pl.addWidget(label('왼쪽: 완료한 음원  →  오른쪽: 만들 목록 · 드래그 또는 ▲ / ▼로 순서 변경'))
        pl.addWidget(split, 1)
        pl.addLayout(row(button('선택 음원 추가 →', self.append_playlist),
                         button('▲ 위로', lambda: self.move_playlist(-1)),
                         button('▼ 아래로', lambda: self.move_playlist(1)),
                         button('목록에서 제거', self.remove_playlist)))
        self.playlist_name = QLineEdit('내 플레이리스트')
        self.playlist_loops = QSpinBox()
        self.playlist_loops.setRange(1, 100)
        self.playlist_loops.setSuffix(' 회 반복')
        self.playlist_fade = spin(0, 10, 1, .1)
        self.playlist_fade.setSuffix(' 초씩')
        pl.addLayout(row(label('플레이리스트 이름'), self.playlist_name, self.playlist_loops,
                         label('페이드아웃·인'), self.playlist_fade))
        pl.addLayout(row(button('목록 저장', lambda: self.save_playlist_group()),
                         button('다른 이름으로 저장', self.save_playlist_group_as),
                         button('플레이리스트 보관함', lambda: self.production_tabs.setCurrentIndex(2))))
        pl.addWidget(label('저장 이름: 입력한 이름_월일_시분.mp4 · 같은 분에 다시 제작해도 새 파일로 저장합니다.'))
        self.playlist_summary = label('')
        pl.addWidget(self.playlist_summary)
        pl.addWidget(button('구성한 플레이리스트를 MP4 1개로 제작', self.start_playlist, True))
        self.playlist_folder_button = button('플레이리스트 저장 폴더 열기', lambda: self.open_output_folder('playlist'))
        pl.addWidget(self.playlist_folder_button)
        self.production_tabs.addTab(playlist, '플레이리스트 · 합친 파일')
        self.production_tabs.addTab(self.playlist_groups_tab(), '플레이리스트 보관함')
        self._production_sync = False
        self.playlist_order.model().rowsMoved.connect(self.playlist_changed)
        self.playlist_name.textChanged.connect(self.playlist_changed)
        self.playlist_loops.valueChanged.connect(self.playlist_changed)
        self.playlist_fade.valueChanged.connect(self.playlist_changed)
        return page

    def check_all_shorts(self, checked):
        for i in range(self.short_ready.count()):
            self.short_ready.item(i).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def edit_production_track(self, item, kind):
        if not self.available(): return
        track = self.project.activate(item.data(Qt.ItemDataRole.UserRole))
        self.refresh_tracks()
        def loaded():
            self.video_mode.setCurrentIndex(0 if kind == 'shorts' else 1)
            self.tabs.setCurrentIndex(2)
        self.select_track(self.project.tracks.index(track), after_load=loaded)

    def registration_time(self, track):
        value = track.registered_at or self.project.assets.get(track.audio, {}).get('imported_at')
        if value:
            try: return datetime.fromisoformat(value).timestamp()
            except (TypeError, ValueError): pass
        try:
            stat = self.project.path(track.audio).stat()
            return getattr(stat, 'st_birthtime', stat.st_mtime)
        except (OSError, ValueError):
            return datetime.fromisoformat(self.project.created).timestamp()

    def sorted_completed_tracks(self):
        tracks = [t for t in self.project.all_tracks if t.master_confirmed and subtitles_ready(t)]
        mode = self.production_sort.currentData()
        if mode in ('name', 'name_desc'):
            return sorted(tracks, key=lambda t: (t.name.casefold(), self.registration_time(t)), reverse=mode == 'name_desc')
        return sorted(tracks, key=lambda t: self.registration_time(t), reverse=mode != 'oldest')

    def refresh_production(self, *, restore=False):
        if not self.project or not hasattr(self, 'short_ready'): return
        checked = {self.short_ready.item(i).data(Qt.ItemDataRole.UserRole)
                   for i in range(self.short_ready.count())
                   if self.short_ready.item(i).checkState() == Qt.CheckState.Checked}
        available_selected = {i.data(Qt.ItemDataRole.UserRole) for i in self.playlist_available.selectedItems()}
        self._production_sync = True
        self.short_ready.clear()
        self.playlist_available.clear()
        for track in self.sorted_completed_tracks():
            for kind, listing in (('shorts', self.short_ready), ('playlist', self.playlist_available)):
                if track.master_confirmed and subtitles_ready(track):
                    status = '제작 가능' if ready_for_export(self.project, track, kind) else '영상 설정 확인 필요'
                    date = datetime.fromtimestamp(self.registration_time(track)).strftime('%Y-%m-%d')
                    item = QListWidgetItem(f'{track.name} · {track.duration/60:.1f}분 · {status}\n등록 {date}')
                    item.setData(Qt.ItemDataRole.UserRole, track.id)
                    listing.addItem(item)
                    if kind == 'shorts':
                        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                        item.setCheckState(Qt.CheckState.Checked if track.id in checked else Qt.CheckState.Unchecked)
                    else:
                        item.setSelected(track.id in available_selected)
        desired = self.project.playlist['tracks']
        existing = [self.playlist_order.item(i).data(Qt.ItemDataRole.UserRole)
                    for i in range(self.playlist_order.count())]
        rebuild = existing != desired
        selected_row = self.playlist_order.currentRow()
        if rebuild:
            self.playlist_order.clear()
        tracks = {t.id: t for t in self.project.all_tracks}
        for index, track_id in enumerate(desired):
            track = tracks.get(track_id)
            text = track.name if track else '삭제된 음원'
            if not track or not ready_for_export(self.project, track, 'playlist'):
                text += ' · 설정 확인 필요'
            if rebuild:
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, track_id)
                self.playlist_order.addItem(item)
            else:
                item = self.playlist_order.item(index)
            item.setText(f'{index+1:02}  {text}')
        if rebuild:
            self.playlist_order.setCurrentRow(selected_row)
        if restore:
            self.playlist_name.setText(self.project.playlist['name'])
            self.playlist_loops.setValue(self.project.playlist['loops'])
            self.playlist_fade.setValue(self.project.playlist['fade_seconds'])
        self._production_sync = False
        self.update_playlist_summary()
        self.refresh_playlist_groups()

    def playlist_changed(self, *_):
        if self._production_sync or not self.project: return
        self.project.playlist = {
            'tracks': [self.playlist_order.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.playlist_order.count())],
            'loops': self.playlist_loops.value(), 'fade_seconds': self.playlist_fade.value(),
            'name': self.playlist_name.text().strip() or '플레이리스트'}
        self.update_playlist_summary()
        self.changed()

    def append_playlist(self):
        for item in self.playlist_available.selectedItems():
            added = QListWidgetItem(item.text())
            added.setData(Qt.ItemDataRole.UserRole, item.data(Qt.ItemDataRole.UserRole))
            self.playlist_order.addItem(added)
        self.playlist_changed()

    def move_playlist(self, direction):
        index = self.playlist_order.currentRow()
        other = index+direction
        if index >= 0 and 0 <= other < self.playlist_order.count():
            item = self.playlist_order.takeItem(index)
            self.playlist_order.insertItem(other, item)
            self.playlist_order.setCurrentRow(other)
            self.playlist_changed()

    def remove_playlist(self):
        for item in self.playlist_order.selectedItems():
            self.playlist_order.takeItem(self.playlist_order.row(item))
        self.playlist_changed()

    def update_playlist_summary(self):
        tracks = {t.id: t for t in self.project.all_tracks}
        ids = self.project.playlist['tracks']
        loops, fade = self.project.playlist['loops'], self.project.playlist['fade_seconds']
        if ids and ids[0] in tracks:
            fps = ensure_profiles(tracks[ids[0]])['playlist'].settings.fps
            fade = round(fade*fps)/fps
        count = len(ids)*loops
        total = sum(tracks[t].duration for t in ids if t in tracks)*loops+max(0, count-1)*2*fade
        self.playlist_summary.setText(
            f'{len(ids)}곡 × {loops}회 = {count}곡 · 예상 {int(total)//60}분 {total%60:.1f}초\n'
            f'곡 사이에 페이드아웃 {fade:g}초 + 페이드인 {fade:g}초가 추가됩니다. 전환은 무음, 곡 시작·끝은 음량도 페이드합니다.')

    def start_shorts(self):
        if not self.available(): return
        ids = [self.short_ready.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.short_ready.count())
               if self.short_ready.item(i).checkState() == Qt.CheckState.Checked]
        tracks = [copy.deepcopy(t) for t in self.project.all_tracks if t.id in ids]
        if not tracks:
            self.status.setText('제작할 쇼츠 음원을 체크하세요.')
            return
        if any(not ready_for_export(self.project, t, 'shorts') for t in tracks):
            self.error('영상 설정 확인이 필요한 음원이 있습니다. 목록을 두 번 클릭해 설정을 확정하세요.')
            return
        if not self.save_project(): return
        project = self.project
        self.job('선택한 쇼츠를 개별 MP4로 제작하는 중…',
                 lambda p, c: export_shorts(project, tracks, progress=p, cancel=c),
                 lambda results: self.production_done(f'쇼츠 {len(results)}개 저장 완료'), track_ids=ids)

    def start_playlist(self):
        if not self.available(): return
        options = copy.deepcopy(self.project.playlist)
        tracks = {t.id: t for t in self.project.all_tracks}
        if not options['tracks'] or any(t not in tracks or not ready_for_export(self.project, tracks[t], 'playlist') for t in options['tracks']):
            self.error('완료된 음원으로 플레이리스트를 구성하세요. 설정 확인이 필요한 항목은 다시 확정하세요.')
            return
        selected = [copy.deepcopy(tracks[t]) for t in options['tracks']]
        group = self.save_playlist_group()
        if not group: return
        project = self.project
        self.job('순서와 반복 횟수에 맞춰 플레이리스트를 제작하는 중…',
                 lambda p, c: export_playlist(project, selected, loops=options['loops'],
                     fade_seconds=options['fade_seconds'], name=options['name'], group_id=group['id'], progress=p, cancel=c),
                 lambda result: self.production_done(f'플레이리스트 MP4 + 통합 SRT 저장 완료 · {result[0].name}'),
                 track_ids=options['tracks'])

    def production_done(self, message):
        self.refresh_outputs()
        self.status.setText(message+' · 아래 「저장 폴더 열기」에서 바로 확인하세요.')

    def open_output_folder(self, kind):
        if not self.project:
            return
        folder = self.project.root/('short_mov' if kind == 'shorts' else 'ply_mov')
        if folder.is_dir() and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            self.error(f'저장 폴더를 열 수 없습니다: {folder}')

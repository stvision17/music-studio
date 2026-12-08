"""Sequential mastering and the user-managed external reference folder."""
import copy
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog

from .audio_retention import discard_alternatives
from .mastering_jobs import prepare_default_master

EXTERNAL = 'External'


class MasteringUI:
    def external_reference_folder(self):
        return Path(self.config.get('external_mastering_folder', self.config_path.parent/'wav_reference'))

    def external_reference_path(self):
        if not hasattr(self, 'external_reference_combo'):
            return None
        value = self.external_reference_combo.currentData()
        path = Path(value) if value else None
        return path if path and path.is_file() and path.suffix.lower() == '.wav' else None

    def refresh_external_references(self):
        folder = self.external_reference_folder()
        try:
            files = sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == '.wav'),
                           key=lambda p: p.name.casefold()) if folder.is_dir() else []
        except OSError:
            files = []
        paths = [str(p) for p in files]
        current = [self.external_reference_combo.itemData(i) for i in range(self.external_reference_combo.count())]
        if current != (paths or ['']):
            selected = self.external_reference_combo.currentData() or self.config.get('external_mastering_file', '')
            self.external_reference_combo.blockSignals(True)
            self.external_reference_combo.clear()
            for path in files:
                self.external_reference_combo.addItem(path.name, str(path))
            if not files:
                self.external_reference_combo.addItem('외부파일 카드를 눌러 WAV 불러오기', '')
            index = self.external_reference_combo.findData(selected)
            self.external_reference_combo.setCurrentIndex(max(0, index))
            self.external_reference_combo.blockSignals(False)
        self.external_reference_combo.setEnabled(bool(files))
        self.external_reference_combo.setToolTip(str(folder)+'\n이 음원의 음량·음색을 기준으로 현재 곡을 매칭합니다.')
        option = self.reference_option_buttons.get(EXTERNAL)
        if option:
            option.setEnabled(self.track is not None and not (self.worker and self.worker.isRunning()))
            option.setProperty('needsFile', self.external_reference_path() is None)
            option.setToolTip('선택한 WAV를 기준으로 현재 곡을 매칭합니다.\n선택된 파일이 없으면 파일 선택 창을 엽니다.\n'+str(folder))
            option.update()

    def external_reference_changed(self, *_):
        path = self.external_reference_path()
        if path:
            self.config['external_mastering_file'] = str(path)
            self.save_config()
        # Existing audition stays intact until the user presses the card.
        self.update_reference_status()

    def choose_external_reference_folder(self):
        if not self.available(): return
        folder = QFileDialog.getExistingDirectory(self, '외부 마스터링 기준 WAV 폴더', str(self.external_reference_folder()))
        if folder:
            self.config['external_mastering_folder'] = folder
            self.config.pop('external_mastering_file', None)
            self.save_config()
            self.refresh_external_references()

    def open_external_reference_folder(self):
        folder = self.external_reference_folder()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        except OSError as exc:
            self.error(exc)

    def reference_input(self, name):
        if name == EXTERNAL:
            return self.external_reference_path()
        item = next((item for item in self.reference_choices if item['name'] == name and Path(item['path']).is_file()), None)
        if item:
            return Path(item['path'])
        if self.track:
            relative = self.track.reference_results.get(name, {}).get('reference')
            if not relative and self.track.reference_label == name:
                relative = self.track.reference
            if relative and self.project.path(relative).is_file():
                return self.project.path(relative)
        return None

    def activate_master_option(self, name):
        if not self.track or not self.available(): return
        reference_changed = False
        if name == EXTERNAL:
            source = self.external_reference_path()
            if source is None:
                folder = self.external_reference_folder()
                path, _ = QFileDialog.getOpenFileName(self, '외부 마스터링 기준 WAV 불러오기',
                    str(folder if folder.is_dir() else Path(__file__).resolve().parents[1]), 'WAV 음원 (*.wav)')
                if not path:
                    self.update_reference_status()
                    return
                source = Path(path).resolve()
                if not source.is_file() or source.suffix.lower() != '.wav':
                    self.error('사용할 수 있는 WAV 파일을 선택하세요.')
                    self.update_reference_status()
                    return
                self.config['external_mastering_folder'] = str(source.parent)
                self.config['external_mastering_file'] = str(source)
                self.refresh_external_references()
                self.external_reference_combo.setCurrentIndex(self.external_reference_combo.findData(str(source)))
            # Import by content, including an externally replaced file of the same name.
            try:
                reference = self.project.import_file(source, folder='cache/references')
            except (OSError, ValueError) as exc:
                self.error(exc)
                return
            self.config['external_mastering_file'] = str(source)
            self.save_config()
            reference_changed = self.track.reference_results.get(name, {}).get('reference') != reference
        if name == 'Original' or (name in self.reference_buffers and not reference_changed):
            self.select_master_option(name)
        else:
            self.prepare_reference_preview(names=[name], chosen=name)

    def toggle_batch_mastering(self):
        if self.batch_active:
            self.request_batch_stop()
        else:
            self.start_batch_mastering()

    def update_batch_controls(self):
        if not hasattr(self, 'batch_button'): return
        if self.batch_active:
            self.batch_button.setText('중지 예약됨' if self.batch_stop_requested else '일괄 중지 · 현재 음원 확정 후')
            self.batch_button.setEnabled(not self.batch_stop_requested)
        else:
            self.batch_button.setText('전체 일괄 마스터링')
            self.batch_button.setEnabled(bool(self.project and any(not t.master_confirmed for t in self.project.tracks))
                and not (self.worker and self.worker.isRunning()))
        self.reset_list_button.setEnabled(not self.batch_active)

    def request_batch_stop(self):
        if not self.batch_active: return
        self.batch_stop_requested = True
        self.update_batch_controls()
        self.cancel_button.setEnabled(False)
        self.batch_status.setText('중지 예약 · 현재 음원 확정 후 종료')
        self.status.setText('중지 예약됨 · 현재 음원의 노이즈 정리, 마스터링, WAV 확정까지 마친 뒤 종료합니다.')

    def start_batch_mastering(self):
        if not self.project or not self.available(): return
        queue = [t.id for t in self.project.tracks if not t.master_confirmed]
        if not queue:
            self.status.setText('현재 목록의 모든 음원이 마스터링 완료 상태입니다.')
            return
        reference = next((Path(i['path']) for i in self.reference_choices
                          if i['name'] == 'Universal' and Path(i['path']).is_file()), None)
        if reference is None:
            self.error('Universal 기준 WAV가 없습니다. 기준 음원 파일을 복구한 뒤 일괄 마스터링을 실행하세요.')
            return
        if not self.save_project(): return
        try:
            self.batch_reference = self.project.import_file(reference, folder='cache/references')
            self.project.save()
        except Exception as exc:
            self.error(exc)
            return
        self.player.stop()
        self.batch_active, self.batch_stop_requested = True, False
        self.batch_queue = queue
        self.batch_total, self.batch_completed = len(queue), 0
        self.batch_failure = ''
        self.next_batch_track()

    def next_batch_track(self):
        if self.batch_stop_requested or not self.batch_queue or self.batch_failure:
            self.finish_batch_mastering()
            return
        track_id = self.batch_queue.pop(0)
        track = next((t for t in self.project.tracks if t.id == track_id), None)
        if track is None or track.master_confirmed:
            self.next_batch_track()
            return
        project = self.project
        track.master_started = True
        if not self.save_project():
            self.batch_failure = '진행 상태를 저장하지 못했습니다.'
            self.finish_batch_mastering()
            return
        prefix = f'일괄 {self.batch_completed+1}/{self.batch_total} · {track.name}'
        self.batch_status.setText(f'{self.batch_completed}/{self.batch_total} 완료 · 순서대로 진행 중')
        snapshot = copy.deepcopy(track)
        def work(progress, cancel):
            return prepare_default_master(project, snapshot, self.batch_reference, progress=progress,
                message=lambda stage: self.worker.message.emit(prefix+' · '+stage), cancel=cancel)
        def done(value):
            prepared, path, report, reused = value
            try:
                for field in ('master_engine', 'master_selection', 'reference_label', 'reference', 'source_choice',
                              'source_cleanup_mode', 'cleanup_mode', 'eq_enabled', 'draft_eq_enabled', 'eq_gains',
                              'draft_eq_gains', 'source_audio', 'reference_results'):
                    setattr(track, field, copy.deepcopy(getattr(prepared, field)))
                track.master, track.use_master, track.master_confirmed = project.relative(path), True, True
                track.subtitle_confirmed = ''
                report = dict(report, track=track.id, selection='Universal')
                track.confirmed_report = copy.deepcopy(report)
                track.duration = report['after']['duration']
                if not reused:
                    project.record_output(path, 'master', report)
                # Save completion before deleting any alternatives.
                project.save()
                cleanup = discard_alternatives(project, track)
                if cleanup['failures']:
                    self.batch_failure = 'WAV 확정 완료, 후보 파일 정리 실패: '+cleanup['failures'][0]
                self.batch_completed += 1
                self.batch_status.setText(f'{self.batch_completed}/{self.batch_total} 완료')
            except Exception as exc:
                self.batch_failure = str(exc)
            self.after_job_action = self.next_batch_track
        self.job(prefix+' · 준비', work, done, track_ids=[track.id])
        self.cancel_button.setText('일괄 중지')
        self.update_batch_controls()

    def finish_batch_mastering(self):
        failure = self.batch_failure
        stopped = self.batch_stop_requested
        summary = f'일괄 마스터링 {"중지" if stopped else "오류로 종료" if failure else "완료"} · {self.batch_completed}/{self.batch_total}개 확정'
        self.batch_active = False
        self.batch_queue = []
        self.batch_status.setText(summary)
        self.cancel_button.setText('작업 취소')
        self.update_batch_controls()
        def finished():
            self.progress.setValue(round(100*self.batch_completed/self.batch_total))
            self.status.setText(summary+(' · '+failure if failure else ' · 자막은 원본 가사를 입력해 작업하세요.'))
            if failure:
                self.error(f'일괄 처리를 멈췄습니다. 이미 확정한 음원은 보존됩니다.\n{failure}')
        if self.track and self.track in self.project.tracks:
            self.select_track(self.project.tracks.index(self.track), after_load=finished)
        else:
            finished()

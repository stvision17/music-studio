"""Exercise the real GUI flow and FFmpeg with two user-supplied songs, in isolation."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import json
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication
from studio import app as ui, media
from studio.project import Project, Cue, file_hash
from studio.subtitles import parse, read_text
from studio.workflow import ready_for_export

ROOT = Path(__file__).resolve().parents[1]
source_dir = Path(os.environ.get('SUNO_VALIDATE_ALBUM') or sys.exit('SUNO_VALIDATE_ALBUM 환경 변수에 앨범 폴더(곡별 .srt·.png, 음원\\*.wav)를 지정하세요.'))
playlist_image = Path(os.environ.get('SUNO_VALIDATE_PLAYLIST_IMAGE') or sys.exit('SUNO_VALIDATE_PLAYLIST_IMAGE 환경 변수에 플레이리스트 이미지 파일을 지정하세요.'))
config = json.loads((ROOT/'settings.json').read_text(encoding='utf-8'))
protected = [ROOT/'settings.json', Path(config['last_project'])]
before = {str(p): file_hash(p) for p in protected if p.exists()}
project = Project.create(ROOT/'validation', '음원별 제작 실제 검증')
inputs = project.root/'inputs'
inputs.mkdir()
examples = []
for number, title in (('03', '기분 탓이 아니야'), ('05', '살아라, 살아남아라')):
    name = f'회색이 오는 바다 ({number}. {title})'
    cues = parse(read_text(source_dir/f'{name}.srt'))
    start = max(0, cues[0].start-.5)
    audio = inputs/f'{name}.wav'
    media.ffmpeg(['-ss', str(start), '-i', str(source_dir/'음원'/f'{name}.wav'),
                  '-t', '8', '-c:a', 'pcm_s24le', str(audio)])
    shortened = [Cue(round(max(0, c.start-start), 3), round(min(8, c.end-start), 3), c.text)
                 for c in cues if c.end > start and c.start < start+8]
    examples.append((audio, source_dir/f'{name}.png', shortened))

ui.MainWindow.save_config = lambda self: None
ui.reference_library = lambda: []  # Original confirmation, no paid service or model required.
failures = []
ui.MainWindow.error = lambda self, value: failures.append(str(value))
app = QApplication([])
window = ui.MainWindow(project.root, config_path=project.root/'validation-settings.json')
window.config['library'] = str(project.root.parent)
window.show()

def settle():
    end = time.monotonic()+240
    while time.monotonic() < end:
        app.processEvents()
        if not window.worker or not window.worker.isRunning():
            app.processEvents()
            if not window.after_job_action and (not window.worker or not window.worker.isRunning()):
                assert not failures, failures
                return
        time.sleep(.02)
    raise TimeoutError('GUI worker')

window.add_audio([str(e[0]) for e in examples])
settle()
for index, (_, image, cues) in enumerate(examples):
    window.select_track(index)
    settle()
    window.master_engine.setCurrentIndex(window.master_engine.findData('reference'))
    window.confirm_master()
    settle()
    assert window.tabs.currentIndex() == 1
    window.track.cues = cues
    window.lyrics.setPlainText('\n'.join(c.text for c in cues))
    window.populate_cues()
    window.confirm_subtitles()
    assert window.project.path(window.track.subtitle_output).is_file()
    assert Path(window.track.audio).parts[0] == 'wav_origin'
    assert Path(window.track.master).parts[0] == 'wav_mastering'
    assert Path(window.track.subtitle_output).parts[0] == 'sub'
    for mode, picture, resolution in ((0, image, '720x1280'), (1, playlist_image, '1280x720')):
        window.video_mode.setCurrentIndex(mode)
        window.import_image(str(picture))
        assert Path(window.active_profile().image).parts[0] == ('short_img' if mode == 0 else 'ply_img')
        window.canvas.setCurrentIndex(window.canvas.findData(resolution))
        window.neighbor_mode.setCurrentIndex(1)
        window.pos_y.setValue(70 if mode == 0 else 72)
        window.viz_y.setValue(91 if mode == 0 else 22)
        if '--titles' in sys.argv:
            window.viz_width.setValue(100 if mode == 0 else 35)
            window.viz_thickness.setValue(5)
            title = window.title_editors['title']
            title['text'].setPlainText('Music Stuio for hoons')
            title['font_size_pt'].setValue(28 if mode == 0 else 38)
            title['y'].setValue(7 if mode == 0 else 12)
            title['shadow_size'].setValue(4)
            subtitle = window.title_editors['subtitle']
            subtitle['text'].setPlainText('나의 음악 · '+('쇼츠' if mode == 0 else '플레이리스트'))
            subtitle['font_size_pt'].setValue(19)
            subtitle['y'].setValue(12 if mode == 0 else 21)
        if '--effect-shadow' in sys.argv:
            window.viz_shadow_size.setValue(8)
            window.visualizer.setCurrentIndex(1 if index == 1 and mode == 0 else 0)
            window.active_video_settings().visualizer_color = '#FFE165'
            window.active_video_settings().visualizer_shadow_color = '#101018'
            if mode == 1:
                window.viz_y.setValue(32)
            window.update_color_controls()
            window.refresh_preview()
        window.confirm_video_settings()
    assert all(ready_for_export(window.project, window.track, k) for k in ('shorts', 'playlist'))

window.tabs.setCurrentIndex(3)
window.check_all_shorts(True)
window.start_shorts()
settle()
window.production_tabs.setCurrentIndex(1)
window.playlist_available.selectAll()
window.append_playlist()
window.playlist_order.setCurrentRow(1)
window.move_playlist(-1)
window.playlist_loops.setValue(2)
window.playlist_fade.setValue(.5)
window.playlist_name.setText('두 곡 · 2회 반복 · 실제 검증')
window.start_playlist()
settle()
outputs = [o for o in window.project.outputs if o['kind'] in ('shorts', 'playlist')]
assert [o['kind'] for o in outputs] == ['shorts', 'shorts', 'playlist']
expected = [8, 8, 35]
report = []
for output, length in zip(outputs, expected):
    path = window.project.path(output['path'])
    assert path.parent.name == ('short_mov' if output['kind'] == 'shorts' else 'ply_mov')
    info = media.probe(path)
    video = next(s for s in info['streams'] if s['codec_type'] == 'video')
    actual = media.duration(path)
    assert abs(actual-length) < .15, (path, actual, length)
    media.ffmpeg(['-i', str(path), '-f', 'null', '-'])
    frame = project.root/f'{path.stem}.png'
    media.ffmpeg(['-ss', '2', '-i', str(path), '-frames:v', '1', '-update', '1', str(frame)])
    report.append({'path': str(path), 'seconds': actual, 'canvas': [video['width'], video['height']]})
if '--titles' in sys.argv:
    short_paths = [o['path'] for o in outputs if o['kind'] == 'shorts']
    window.start_shorts()
    settle()
    assert [o['path'] for o in window.project.outputs if o['kind'] == 'shorts'] == short_paths
    previous_playlist = window.project.path(outputs[-1]['path'])
    previous_hash = file_hash(previous_playlist)
    window.start_playlist()
    settle()
    assert file_hash(previous_playlist) == previous_hash
    assert window.project.outputs[-1]['path'] != outputs[-1]['path']
window.save_project()
saved_root = window.project.root
window.set_project(Project.load(saved_root))
settle()
assert all(ready_for_export(window.project, t, k) for t in window.project.tracks for k in ('shorts', 'playlist'))
assert window.project.playlist['loops'] == 2 and len(window.project.playlist['tracks']) == 2
for size in ((1420, 980), (1100, 780)):
    window.resize(*size)
    for index, name in enumerate(('마스터링', '자막', '영상 설정', '파일 제작', '작업 이력')):
        window.tabs.setCurrentIndex(index)
        if index == 2 and '--titles' in sys.argv:
            window.video_controls.setCurrentIndex(3)
        if index == 4:
            window.history_table.selectRow(0)
        app.processEvents()
        window.grab().save(str(project.root/f'{name}_{size[0]}.png'))
        assert window.width() == size[0] and window.height() == size[1]
        if index == 2 and '--effect-shadow' in sys.argv:
            window.video_controls.setCurrentIndex(2)
            app.processEvents()
            window.grab().save(str(project.root/f'이펙트 그림자_{size[0]}.png'))
window.close()
assert before == {str(p): file_hash(p) for p in protected if p.exists()}
(project.root/'검증.json').write_text(json.dumps({'outputs': report, 'user_files_unchanged': True,
    'reopened_status': 'all complete', 'playlist_order': window.project.playlist}, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'root': str(saved_root), 'outputs': report}, ensure_ascii=True), flush=True)

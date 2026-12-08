from __future__ import annotations

import numpy as np
from pathlib import Path
from PySide6.QtCore import Qt, QObject, Signal, QTimer, QRectF, QPointF, QSize
from PySide6.QtGui import QColor, QPainter, QPen, QFont, QPixmap, QImage, QPainterPath, QLinearGradient
from PySide6.QtWidgets import QWidget
from PySide6.QtMultimedia import QAudioSink, QAudioFormat, QMediaDevices

from .audio import make_board, gain_for
from .reference import comparison_gains
from .media import waveform
from .captions import caption_timeline, highlight_box, highlight_boxes


def highlight_qcolor(s):
    # 현재 구절 음영(기본은 예전과 같은 검정 56%)
    color = QColor(getattr(s, 'caption_highlight_color', '#000000') or '#000000')
    color.setAlpha(round(255*min(1., max(0., float(getattr(s, 'caption_highlight_opacity', .56))))))
    return color
from .finishing import audition_eq, normalized_eq
from .visuals import srgb_image, visualizer_layers
from .titles import title_layer
from .text_geometry import text_path


class AudioPlayer(QObject):
    positionChanged = Signal(float)
    stateChanged = Signal(bool)
    error = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.data = None
        self.rate = 48000
        self.position = 0.
        self.playing = False
        self.mastered = False
        self.preset = 'Universal'
        self.intensity = 50
        self.metrics = {}
        self.match = False
        self.volume = .7
        self.loop = False
        self.loop_start = 0.
        self.loop_end = 0.
        self.sink = None
        self.board = None
        self.processing_state = None
        self.previous_processing = None
        self.processor = None
        self.reference_mode = False
        self.rendered = None
        self.rendered_metrics = {}
        self.eq_desired = (0., 0., 0.)
        self.eq_applied = (0., 0., 0.)
        self.live_eq_active = False
        self.fade_at = 0
        self.timer = QTimer(self)
        self.timer.setInterval(10)
        self.timer.timeout.connect(self.tick)
        self.write_position = 0
        self.origin = 0.

    def load(self, data, metrics):
        self.stop()
        self.data, self.metrics = data, metrics
        self.rendered, self.rendered_metrics = None, {}
        self.processing_state = None
        self.position = 0
        self.loop_start, self.loop_end = 0, self.duration
        self.configure()
        self.positionChanged.emit(0)

    @property
    def duration(self):
        return self.data.shape[1]/self.rate if self.data is not None else 0.

    def configure(self):
        if self.metrics:
            eq_active = self.reference_mode and self.mastered and self.rendered is not None
            eq_state = (self.eq_desired, self.eq_applied) if eq_active else None
            state = (self.mastered, self.preset, self.intensity, self.match, self.metrics.get('lufs'),
                     self.reference_mode, id(self.rendered), eq_state)
            if state == self.processing_state:
                return
            if self.playing and self.processor:
                self.previous_processing = self.processor
                self.fade_at = 0
            elif not self.playing:
                self.previous_processing = None
            if self.reference_mode:
                ga, gb = comparison_gains(self.metrics, self.rendered_metrics) if self.match else (1., 1.)
                rendered = self.rendered if self.mastered else None
                self.processor = (lambda data, at: rendered[:, at:at+data.shape[1]]*gb) if rendered is not None else (lambda data, at: data*ga)
                self.board = None
                live = audition_eq(*eq_state) if eq_active else None
                self.live_eq_active = live is not None
                if live:
                    # Prime filters near the playback cursor; slider changes don't seek.
                    at = self.write_position if self.playing else int(self.position*self.rate)
                    at = min(at, rendered.shape[1])
                    if at > 0:
                        live(rendered[:, max(0, at-4096):at]*gb, self.rate, reset=False)
                    base = self.processor
                    rate = self.rate
                    self.processor = lambda data, at: live(base(data, at), rate, reset=False)
            else:
                self.live_eq_active = False
                self.board = make_board(self.preset, self.intensity, self.metrics, match_loudness=self.match)
                board = self.board
                gain = 10**(min(0, gain_for(self.preset, self.intensity, self.metrics))/20) if self.match else 1.
                self.processor = (lambda data, at: board(data, self.rate, reset=False)) if self.mastered else (lambda data, at: data*gain)
            self.processing_state = state

    def set_equalizer(self, desired, applied=(0., 0., 0.)):
        self.eq_desired = normalized_eq(True, desired)
        self.eq_applied = normalized_eq(True, applied)
        self.configure()

    def play(self):
        if self.data is None or self.playing:
            return
        if self.position >= self.duration-.02:
            self.position = self.loop_start if self.loop else 0
        device = QMediaDevices.defaultAudioOutput()
        if device.isNull():
            self.error.emit('오디오 출력 장치를 찾을 수 없습니다.')
            return
        fmt = QAudioFormat()
        fmt.setSampleRate(self.rate)
        fmt.setChannelCount(2)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Float)
        if not device.isFormatSupported(fmt):
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if not device.isFormatSupported(fmt):
            self.error.emit('48 kHz 스테레오 재생을 지원하는 출력 장치가 필요합니다.')
            return
        self.float_output = fmt.sampleFormat() == QAudioFormat.SampleFormat.Float
        self.frame_bytes = 8 if self.float_output else 4
        self.sink = QAudioSink(device, fmt, self)
        self.sink.setBufferSize(int(self.rate*.09)*self.frame_bytes)
        self.io = self.sink.start()
        if self.io is None:
            self.error.emit('오디오 재생을 시작하지 못했습니다.')
            self.sink.deleteLater()
            self.sink = None
            return
        self.origin = self.position
        self.write_position = int(self.position*self.rate)
        self.pending = b''
        self.processing_state = None
        self.configure()
        self.playing = True
        self.timer.start()
        self.stateChanged.emit(True)

    def stop(self):
        self.timer.stop()
        if self.sink:
            self.sink.stop()
            self.sink.deleteLater()
            self.sink = None
        self.playing = False
        self.stateChanged.emit(False)

    def toggle(self):
        self.stop() if self.playing else self.play()

    def seek(self, seconds):
        playing = self.playing
        self.stop()
        self.position = max(0, min(seconds, self.duration))
        self.positionChanged.emit(self.position)
        if playing:
            self.play()

    def tick(self):
        if not self.sink or self.data is None:
            return
        try:
            self.position = min(self.duration, self.origin+self.sink.processedUSecs()/1e6)
            end = self.loop_end if self.loop and self.loop_end > self.loop_start else self.duration
            if self.position >= end-.01:
                if self.loop:
                    self.seek(self.loop_start)
                else:
                    self.stop()
                self.positionChanged.emit(self.position)
                return
            available = self.sink.bytesFree()
            if self.pending:
                written = self.io.write(self.pending[:available])
                self.pending = self.pending[max(0, written):]
                available = self.sink.bytesFree()
            if not self.pending and available >= 256*self.frame_bytes:
                frames = min(4096, available//self.frame_bytes, self.data.shape[1]-self.write_position)
                if frames > 0:
                    block = self.data[:, self.write_position:self.write_position+frames]
                    source = block
                    if self.processor:
                        block = self.processor(block, self.write_position)
                    if self.previous_processing:
                        old = self.previous_processing(source, self.write_position)
                        mix = np.minimum(1, (np.arange(frames)+self.fade_at)/960)[None, :]
                        block = old*(1-mix)+block*mix
                        self.fade_at += frames
                        if self.fade_at >= 960:
                            self.previous_processing = None
                    block = np.clip(block*self.volume, -1, 1)
                    raw = (block.T.astype('<f4').tobytes() if self.float_output else
                           (block.T*32767).astype('<i2').tobytes())
                    written = self.io.write(raw)
                    self.pending = raw[max(0, written):]
                    self.write_position += frames
            self.positionChanged.emit(self.position)
        except Exception as exc:
            self.stop()
            self.error.emit(str(exc))


class Waveform(QWidget):
    seek = Signal(float)
    cueSelected = Signal(int)
    cueEdited = Signal(int, float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(125)
        self.setMouseTracking(True)
        self.peaks = np.zeros(100)
        self.duration = 0
        self.position = 0
        self.cues = []
        self.selected = -1
        self.zoom = 1
        self.start = 0
        self.drag = None
        self.display_gain = 1.
        self.cue_lane = True
        self.setToolTip('위쪽 파형: 재생 위치 이동 / 아래쪽 자막: 선택·드래그 이동 / 양 끝: 길이 조절')

    def set_audio(self, data):
        self.peaks = waveform(data)
        self.duration = data.shape[1]/48000
        self.start = 0
        self.update()

    def set_position(self, value):
        self.position = value
        span = self.duration/self.zoom if self.duration else 1
        if value < self.start or value > self.start+span:
            self.start = max(0, min(self.duration-span, value-span*.15))
        self.update()

    def time_at(self, x):
        return max(0, min(self.duration, self.start+x/max(1, self.width())*self.duration/self.zoom))

    def x_at(self, sec):
        return (sec-self.start)/max(.001, self.duration/self.zoom)*self.width()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor('#151923'))
        w, h = self.width(), self.height()
        center = (h-40 if self.cue_lane else h)/2
        for x in range(0, w, 3):
            sec = self.time_at(x)
            idx = min(len(self.peaks)-1, int(sec/max(.001, self.duration)*len(self.peaks)))
            amplitude = min(1., float(self.peaks[idx])*self.display_gain)*max(4, center-8)
            p.setPen(QPen(QColor('#b4a2ff' if sec <= self.position else '#62548d'), 2))
            p.drawLine(QPointF(x, center-amplitude), QPointF(x, center+amplitude))
        p.setFont(QFont('맑은 고딕', 8))
        for i, cue in enumerate(self.cues):
            x1, x2 = self.x_at(cue.start), self.x_at(cue.end)
            if x2 < 0 or x1 > w:
                continue
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor('#8870da' if i == self.selected else '#323b51'))
            p.drawRoundedRect(QRectF(x1, h-33, max(3, x2-x1-1), 25), 3, 3)
            p.setPen(QColor('#ffffff'))
            if x2-x1 > 20:
                p.drawText(QRectF(x1+3, h-33, x2-x1-5, 25), Qt.AlignmentFlag.AlignVCenter, str(i+1))
        x = self.x_at(self.position)
        p.setPen(QPen(QColor('#e2d7ff'), 2))
        p.drawLine(QPointF(x, 0), QPointF(x, h))

    def mousePressEvent(self, event):
        sec = self.time_at(event.position().x())
        if event.position().y() >= self.height()-38:
            for i, cue in enumerate(self.cues):
                if cue.start <= sec <= cue.end:
                    self.selected = i
                    self.cueSelected.emit(i)
                    left, right = self.x_at(cue.start), self.x_at(cue.end)
                    mode = 'start' if abs(event.position().x()-left) < 6 else 'end' if abs(event.position().x()-right) < 6 else 'move'
                    self.drag = (i, mode, sec, cue.start, cue.end)
                    self.update()
                    return
        self.seek.emit(sec)

    def mouseMoveEvent(self, event):
        if self.drag:
            i, mode, initial, start, end = self.drag
            delta = self.time_at(event.position().x())-initial
            if mode == 'move':
                delta = max(-start, min(delta, self.duration-end))
                a, b = start+delta, end+delta
            elif mode == 'start':
                a, b = max(0, min(start+delta, end-.05)), end
            else:
                a, b = start, min(self.duration, max(start+.05, end+delta))
            self.cueEdited.emit(i, round(a, 3), round(b, 3))

    def mouseReleaseEvent(self, event):
        self.drag = None


class VideoCanvas(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(300, 290)
        self.pixmap = QPixmap()
        self.settings = None
        self.cues = []
        self.position = 0
        self.audio = None
        self.show_subtitles = True
        self.output_size = None
        self.layout_preview = False
        self.playing = False

    def caption_position(self):
        """Use an actual lyric as a placement sample only in paused edit mode."""
        if self.layout_preview and not self.playing and self.cues:
            active = any(c.start <= self.position < c.end for c in self.cues)
            if not active:
                cue = min(self.cues, key=lambda c: abs(c.start-self.position))
                return cue.start + min(.2, (cue.end-cue.start)/2)
        return self.position

    def set_image(self, path):
        path = Path(path) if path else None
        if path and not path.is_file():
            path = None
        key = (str(path), path.stat().st_mtime_ns) if path else None
        if key == getattr(self, '_image_key', None):
            return
        self._image_key = key
        if path:
            image = srgb_image(path)
            pixels = image.tobytes()
            self.pixmap = QPixmap.fromImage(QImage(pixels, image.width, image.height,
                                                   image.width*3, QImage.Format.Format_RGB888).copy())
        else:
            self.pixmap = QPixmap()
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor('#090c12'))
        if self.pixmap.isNull():
            p.setPen(QColor('#8890a3'))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, '이미지를 등록하면 영상 구도를 확인할 수 있습니다')
            return
        canvas = QSize(*self.output_size) if self.output_size else self.pixmap.size()
        scaled = canvas.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        rect = QRectF((self.width()-scaled.width())/2, (self.height()-scaled.height())/2, scaled.width(), scaled.height())
        fit = self.pixmap.size().scaled(scaled, Qt.AspectRatioMode.KeepAspectRatio)
        image_rect = QRectF(rect.center().x()-fit.width()/2, rect.center().y()-fit.height()/2, fit.width(), fit.height())
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawPixmap(image_rect, self.pixmap, QRectF(self.pixmap.rect()))
        s = self.settings
        if s is None:
            return
        # Same geometry, frame time, color and stacking order as the renderer.
        ratio = rect.height()/canvas.height()
        p.save()
        p.setClipRect(rect)
        p.translate(rect.left(), rect.top())
        p.scale(ratio, ratio)
        p.setPen(Qt.PenStyle.NoPen)
        for color, paths in visualizer_layers(self.audio, self.position, s, canvas.width(), canvas.height()):
            p.setBrush(QColor(color))
            for points in paths:
                path = QPainterPath()
                path.moveTo(QPointF(*points[0]))
                for point in points[1:]:
                    path.lineTo(QPointF(*point))
                path.closeSubpath()
                p.drawPath(path)
        p.restore()
        if self.show_subtitles:
            timeline = caption_timeline(self.cues, s, canvas.width(), canvas.height())
            ratio = rect.height()/canvas.height()
            p.save()
            if s.neighbors in ('both', 'next', 'stack') or getattr(s,'caption_region',None):
                left, top, right, bottom = timeline.clip
                p.setClipRect(QRectF(rect.left()+left*ratio, rect.top()+top*ratio,
                                    (right-left)*ratio, (bottom-top)*ratio))
            active_rows=timeline.at(self.caption_position())
            for box in highlight_boxes(active_rows,s,timeline,canvas.height()):
                left,top,right,bottom=box
                p.fillRect(QRectF(rect.left()+left*ratio,rect.top()+top*ratio,(right-left)*ratio,(bottom-top)*ratio),highlight_qcolor(s))
            for item in active_rows:
                if item.opacity <= 0:
                    continue
                p.save()
                p.translate(rect.left()+timeline.x*ratio, rect.top()+item.y*ratio)
                p.scale(ratio, ratio)
                p.scale(s.scale_x*item.scale/100, s.scale_y*item.scale/100)
                alpha = round(item.opacity)
                path = text_path(item.text, s.font, s.bold, item.size)
                if item.shadow > 0:
                    p.save()
                    p.translate(item.shadow/max(.01, s.scale_x*item.scale/100),
                                item.shadow/max(.01, s.scale_y*item.scale/100))
                    shade = QColor(*[round(v) for v in item.shadow_color])
                    shade.setAlpha(alpha)
                    p.setPen(QPen(shade, s.outline*2) if s.outline else Qt.PenStyle.NoPen)
                    p.setBrush(shade)
                    p.drawPath(path)
                    p.restore()
                outline = QColor(s.outline_color)
                outline.setAlpha(alpha)
                color = QColor(*[round(v) for v in item.color])
                color.setAlpha(alpha)
                if s.outline:
                    p.strokePath(path, QPen(outline, s.outline*2))
                p.fillPath(path, color)
                p.restore()
            p.restore()
        overlay = title_layer(s, canvas.width(), canvas.height())
        if overlay is not None:
            p.drawImage(rect, overlay)

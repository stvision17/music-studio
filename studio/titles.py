"""A shared static RGBA layer gives preview and export identical title pixels."""
from dataclasses import astuple
from functools import lru_cache

from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QImage, QPainter, QPainterPath, QFont, QFontMetricsF, QColor, QPen
from PySide6.QtWidgets import QApplication

from .project import TitleSettings
from .captions import PT_TO_PX
from .text_geometry import font_family

_app = None


def title_layer(settings, width, height):
    if not any(t.text.strip() for t in (settings.title, settings.subtitle)):
        return None
    return _layer(astuple(settings.title), astuple(settings.subtitle), width, height)


def title_pil(settings, width, height):
    from PIL import Image
    layer = title_layer(settings, width, height)
    if layer is None: return None
    rgba = layer.convertToFormat(QImage.Format.Format_RGBA8888)
    return Image.frombytes('RGBA', (width, height), bytes(rgba.constBits()))


@lru_cache(maxsize=4)
def _layer(title, subtitle, width, height):
    global _app
    if QApplication.instance() is None:
        _app = QApplication([])  # Also support the headless render CLI.
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    for values in (title, subtitle):
        style = TitleSettings(*values)
        if not style.text.strip():
            continue
        font = QFont(font_family(style.font))
        font.setPixelSize(max(1, round(style.font_size_pt*PT_TO_PX)))
        font.setBold(style.bold)
        font.setItalic(style.italic)
        metrics = QFontMetricsF(font)
        path = QPainterPath()
        lines = style.text.splitlines()
        for index, line in enumerate(lines):
            path.addText(QPointF(-metrics.horizontalAdvance(line)/2, index*metrics.lineSpacing()), font, line)
        bounds = path.boundingRect()
        painter.save()
        painter.translate(width*style.x/100, height*style.y/100-bounds.center().y())
        if style.band:   # 글자 줄 음영: 화면 가로 전체 띠
            pad = font.pixelSize()*.25
            shade = QColor(style.band_color)
            shade.setAlpha(round(255*min(1., max(0., style.band_opacity))))
            painter.fillRect(QRectF(-width*style.x/100, bounds.top()-pad, width, bounds.height()+2*pad), shade)
        if style.shadow_size > 0:
            painter.save()
            painter.translate(style.shadow_size, style.shadow_size)
            shade = QColor(style.shadow_color)
            painter.setPen(QPen(shade, style.outline*2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                Qt.PenJoinStyle.RoundJoin) if style.outline else Qt.PenStyle.NoPen)
            painter.setBrush(shade)
            painter.drawPath(path)
            painter.restore()
        if style.outline > 0:
            painter.strokePath(path, QPen(QColor(style.outline_color), style.outline*2,
                                         Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.fillPath(path, QColor(style.color))
        painter.restore()
    painter.end()
    return image

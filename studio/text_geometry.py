"""Measured glyph outlines shared by the preview and ASS vector captions.

ASS font sizes use a different vertical metric from Qt's pixel/em size. Sending
the shaped outlines avoids shrinking the same font a second time on export.
"""
import os
from functools import lru_cache
from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase, QFontMetricsF, QPainterPath, QTransform
from PySide6.QtWidgets import QApplication

_app = None


@lru_cache(maxsize=64)
def font_family(family):
    global _app
    if QApplication.instance() is None:
        _app = QApplication([])
    # Offscreen Qt has no native Windows font discovery. Register the same fonts
    # that the desktop uses, including the selected family when it is available.
    aliases = {'맑은 고딕': 'Malgun Gothic', '맑은 고딕 Semilight': 'Malgun Gothic Semilight'}
    resolved = aliases.get(family, family)
    if QApplication.platformName() == 'offscreen' and os.name == 'nt':
        import winreg
        directory = Path(os.environ.get('WINDIR', 'C:/Windows'))/'Fonts'
        # Yu Gothic: 맑은 고딕에 없는 일본 한자와 장음(ー). 굵은 글씨용도 함께 넣어야 한자만 가늘어지지 않는다
        for filename in ('malgun.ttf', 'malgunbd.ttf', 'YuGothM.ttc', 'YuGothB.ttc', 'seguisym.ttf'):
            if (directory/filename).exists():
                QFontDatabase.addApplicationFont(str(directory/filename))
        if resolved not in QFontDatabase.families():
            registered_families = []
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(hive, r'SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts') as key:
                        for index in range(winreg.QueryInfoKey(key)[1]):
                            name, filename, _ = winreg.EnumValue(key, index)
                            if any(name.casefold().startswith(f.casefold()+' ') for f in (family, resolved)):
                                path = Path(filename)
                                if not path.is_absolute():
                                    path = directory/path
                                if path.is_file():
                                    identifier = QFontDatabase.addApplicationFont(str(path))
                                    registered_families.extend(QFontDatabase.applicationFontFamilies(identifier))
                except OSError:
                    pass
            if resolved not in QFontDatabase.families() and registered_families:
                resolved = registered_families[0]
    return resolved


@lru_cache(maxsize=1024)
def _unit_path(text, family, bold):
    font = QFont(font_family(family))
    font.setPixelSize(1000)
    font.setBold(bold)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    metrics = QFontMetricsF(font)
    path = QPainterPath()
    for index, line in enumerate(text.splitlines()):
        path.addText(-metrics.horizontalAdvance(line)/2, index*metrics.lineSpacing(), font, line)
    center = path.boundingRect().center()
    path.translate(-center.x(), -center.y())
    return QTransform.fromScale(.001, .001).map(path)


def text_width(text, family, bold):
    return _unit_path(text, family, bold).boundingRect().width()


@lru_cache(maxsize=512)
def text_path(text, family, bold, size):
    return QTransform.fromScale(size, size).map(_unit_path(text, family, bold))


def fitted_lines(text, lines, available_em, family, bold):
    original = [line.strip() for line in text.splitlines() if line.strip()]
    flat = ' '.join(original)
    if lines == 1:
        return flat
    if len(original) == 2:
        return '\n'.join(original)
    if text_width(flat, family, bold) <= available_em:
        return flat
    candidates = [i for i, ch in enumerate(flat) if ch.isspace()]
    if not candidates:
        candidates = range(1, len(flat))
    if not candidates:
        return flat
    def cost(i):
        widths = [text_width(part.strip(), family, bold) for part in (flat[:i], flat[i:])]
        return max(widths), abs(widths[0]-widths[1])
    cut = min(candidates, key=cost)
    return flat[:cut].rstrip()+'\n'+flat[cut:].lstrip()


@lru_cache(maxsize=512)
def ass_drawing(text, family, bold, size):
    path = text_path(text, family, bold, size)
    commands = []
    index = 0
    while index < path.elementCount():
        element = path.elementAt(index)
        if element.isMoveTo():
            commands.append(f'm {element.x:.3f} {element.y:.3f}')
        elif element.isLineTo():
            commands.append(f'l {element.x:.3f} {element.y:.3f}')
        elif element.isCurveTo():
            control, end = path.elementAt(index+1), path.elementAt(index+2)
            commands.append(f'b {element.x:.3f} {element.y:.3f} {control.x:.3f} {control.y:.3f} {end.x:.3f} {end.y:.3f}')
            index += 2
        index += 1
    return ' '.join(commands)

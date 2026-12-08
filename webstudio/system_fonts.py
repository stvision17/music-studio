"""이 PC에 설치된 글꼴.

- 이름 목록: 서버를 켤 때 Windows '설치된 글꼴 모음'(System.Drawing.InstalledFontCollection) 이름을 읽는다.
  예전 고정 목록(static/fonts.json)도 이 방식으로 만든 것이라 이름이 그대로 맞는다. 글꼴을 새로 설치하면 서버만 다시 켜면 된다.
- 글꼴 파일: 다른 기기(휴대폰·다른 PC)의 미리보기용. 레지스트리에 등록된 .ttf/.otf 파일의 이름표(name 표)로 찾는다.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
from pathlib import Path

NAME_OK = re.compile(r'^[^,\r\n"\\<>;{}]{1,120}$')     # VideoProfile의 FontName 규칙과 같다
_SCRIPT = ('[Console]::OutputEncoding=[Text.Encoding]::UTF8; Add-Type -AssemblyName System.Drawing; '
           '@((New-Object System.Drawing.Text.InstalledFontCollection).Families | ForEach-Object { $_.Name }) | ConvertTo-Json -Compress')


def installed_families(timeout=30):
    """설치된 글꼴 이름(한국어 Windows는 한국어 이름). 읽지 못하면 빈 목록."""
    if os.name != 'nt':
        return []
    try:
        done = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', _SCRIPT],
                              capture_output=True, timeout=timeout,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        names = json.loads(done.stdout.decode('utf-8-sig').strip() or '[]')
    except Exception:
        return []
    if isinstance(names, str):
        names = [names]
    return [n for n in names if isinstance(n, str) and NAME_OK.match(n)]


def _registered_files():
    import winreg
    fonts = Path(os.environ.get('WINDIR', 'C:/Windows'))/'Fonts'
    files = set()
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, r'SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts') as key:
                for index in range(winreg.QueryInfoKey(key)[1]):
                    _, filename, _ = winreg.EnumValue(key, index)
                    path = Path(filename) if Path(filename).is_absolute() else fonts/filename
                    if path.suffix.lower() in ('.ttf', '.otf') and path.is_file():
                        files.add(path)
        except OSError:
            continue
    return files


_lock = threading.Lock()
_index: dict[str, list] | None = None


def _build_index():
    from fontTools.ttLib import TTFont
    index: dict[str, list] = {}
    for path in _registered_files():
        try:
            font = TTFont(str(path), lazy=True, fontNumber=0)
            names = font['name'].names
            weight = font['OS/2'].usWeightClass if 'OS/2' in font else 400
            italic = bool(font['OS/2'].fsSelection & 1) if 'OS/2' in font else False
        except Exception:
            continue
        families = {r.toUnicode().strip() for r in names if r.nameID in (1, 16)}
        # 굵기 400·바로 선 글자에 가까울수록 앞(같은 이름에 여러 파일이 있을 때)
        score = (italic, abs(weight-400))
        for family in families:
            if family:
                index.setdefault(family.casefold(), []).append((score, str(path)))
    return {k: [p for _, p in sorted(v)] for k, v in index.items()}


def font_path(name):
    """글꼴 이름에 맞는 파일 경로(.ttf/.otf). 없으면 None. 처음 부를 때 한 번 훑어 둔다."""
    global _index
    if os.name != 'nt':
        return None
    with _lock:
        if _index is None:
            try:
                _index = _build_index()
            except Exception:
                _index = {}
    found = _index.get(name.casefold())
    return found[0] if found else None

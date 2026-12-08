"""Keep Qt font rendering isolated from server and audio worker threads."""
import json
import os
import sys
import threading
from pathlib import Path

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtWidgets import QApplication
from studio.project import Cue, Project, Track, VideoSettings
from studio.video import render


def main():
    gui = QApplication([])
    job = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    cancel = threading.Event()
    def watch():
        while not cancel.wait(.1):
            if Path(job['cancel_file']).exists():
                cancel.set()
    threading.Thread(target=watch, daemon=True).start()
    project = Project(Path(job['root']))
    settings = VideoSettings(canvas=job['canvas'], encoder='cpu', visualizer=job['visualizer'],
                             font_size_pt=32 if job['canvas'] != '1080x1920' else 40)
    settings.title.text = job['title']
    settings.title.font_size_pt = 38
    track = Track(name=job['title'], audio=job['audio'], image=job['image'], duration=job['duration'],
                  cues=[Cue(**c) for c in job['cues']])
    render(project, [track], Path(job['output']), settings, preview_seconds=60 if job.get('short') else 0, cancel=cancel)


if __name__ == '__main__':
    main()

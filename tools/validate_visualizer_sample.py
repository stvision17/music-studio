"""Render an isolated, four-second sample; never mutate the music library."""
import json
import os
import threading
import uuid
from pathlib import Path

os.environ['QT_QPA_PLATFORM']='offscreen'
from PySide6.QtWidgets import QApplication
from studio import media
from studio.project import Project
from studio.video import render
from webstudio.render_worker import prepare
from webstudio.video_profiles import profile

root=Path(__file__).resolve().parents[1]
data=Path(os.environ['STUDIO_HOME'])/'data'      # 배포된 작업실 폴더
state=json.loads((data/'workspace.json').read_text(encoding='utf-8'))
track=next(t for t in state['tracks'].values() if t['name']=='오늘의 시작')
out=root/'validation'/'visualizer-sample'
out.mkdir(exist_ok=True)
audio=out/'excerpt.wav'
media.ffmpeg(['-y','-ss','20','-i',str(data/track['master']),'-t','4','-ac','2','-ar','48000',str(audio)])
item=dict(id='sample',name=track['name'],audio=str(audio),duration=4,srt='',
          cover=str(data/(track.get('album_cover') or track['image'])),
          lyric_background=None,legacy_settings=track.get('legacy_video_settings',{}).get('lyric',{}))
options=profile(track,'lyric').model_dump()
options.update(visualizer='columns',resolution='hd',aspect='16:9',captions=False,background='mirror')
gui=QApplication([])
project=Project(out/('project-'+uuid.uuid4().hex[:8]),name='Visualizer validation')
song,settings=prepare(project,item,'lyric',options,False,0,threading.Event())
report=render(project,[song],out/'columns.mp4',settings)
media.ffmpeg(['-y','-ss','2','-i',str(out/'columns.mp4'),'-frames:v','1',str(out/'columns.jpg')])
print(json.dumps(report,ensure_ascii=False))

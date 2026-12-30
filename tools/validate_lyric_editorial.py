"""Real music samples for both adaptive lyric layouts; source library is read-only."""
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
from webstudio.lyric_layout import lyric_preset

root=Path(__file__).resolve().parents[1]
data=Path(os.environ['STUDIO_HOME'])/'data'      # 배포된 작업실 폴더
state=json.loads((data/'workspace.json').read_text(encoding='utf-8'))
track=next(t for t in state['tracks'].values() if t['name']=='오늘의 시작')
out=root/'validation'/'lyric-editorial'
out.mkdir(exist_ok=True)
gui=QApplication([])
for aspect,name in [('16:9','landscape'),('9:16','portrait')]:
    item=dict(id=name,name=track['name'],audio=str(data/track['master']),duration=track['analysis']['duration'],
              srt=track['srt'],cover=str(data/(track.get('album_cover') or track['image'])),
              lyric_background=None,legacy_settings=track.get('legacy_video_settings',{}).get('lyric',{}))
    options=profile(track,'lyric').model_dump()
    options.update(lyric_preset(aspect))
    options.update(resolution='hd',aspect=aspect,background='mirror',visualizer='columns',visualizer_shadow=6)
    project=Project(out/('project-'+uuid.uuid4().hex[:8]),name='Lyric layout validation')
    song,settings=prepare(project,item,'lyric',options,False,0,threading.Event())
    report=render(project,[song],out/(name+'.mp4'),settings,preview_seconds=4,preview_start=26)
    media.ffmpeg(['-y','-ss','1.5','-i',str(out/(name+'.mp4')),'-frames:v','1',str(out/(name+'.jpg'))])
    (out/(name+'.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(name,report['width'],report['height'],report['duration'])

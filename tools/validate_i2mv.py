"""Six-second i2MV example using copies/excerpts; never edits the music library."""
import json
import os
import threading
import uuid
from pathlib import Path

os.environ['QT_QPA_PLATFORM']='offscreen'
from PySide6.QtWidgets import QApplication
from studio import media
from studio.project import Project, Cue
from studio.subtitles import parse, write_srt
from studio.video import render
from webstudio.render_worker import prepare
from webstudio.video_profiles import defaults

root=Path(__file__).resolve().parents[1]
data=Path(os.environ['STUDIO_HOME'])/'data'      # 배포된 작업실 폴더
state=json.loads((data/'workspace.json').read_text(encoding='utf-8-sig'))
track=next(t for t in state['tracks'].values() if t['name']=='오늘의 시작')
cover=lambda t:next((t[k] for k in ('album_cover','image','playlist_image') if t.get(k)),None)
other=next(t for t in state['tracks'].values() if t['id']!=track['id'] and cover(t))
out=root/'validation'/'i2mv';out.mkdir(exist_ok=True)
audio=out/'excerpt.wav'
media.ffmpeg(['-y','-ss','26','-i',str(data/track['master']),'-t','6','-c:a','pcm_s24le',str(audio)])
cues=[Cue(max(0,c.start-26),min(6,c.end-26),c.text) for c in parse(track['srt']) if c.end>26 and c.start<32]
srt=out/'excerpt.srt';write_srt(cues,srt,lines=None)
frame={'zoom':1,'x':50,'y':50}
scenes=[dict(image=str(data/cover(t)),frame=i*90,frames=90,start=frame,
             end={'zoom':1.7,'x':70,'y':35},effect='zoom') for i,t in enumerate([track,other])]
item=dict(id='sample',name=track['name'],audio=str(audio),duration=6,srt=srt.read_text(encoding='utf-8-sig'),
          scenes=scenes,scene_fade=.6)
p={**defaults('i2mv'),'resolution':'hd','title':track['name'],'title_y':8,'subtitle':'i2MV · 장면 전환 테스트',
   'subtitle_y':16,'visualizer':'columns','visualizer_thickness':7,'visualizer_shadow':6}
gui=QApplication([]);project=Project(out/('project-'+uuid.uuid4().hex[:8]),name='i2MV validation')
song,settings=prepare(project,item,'i2mv',p,False,0,threading.Event())
report=render(project,[song],out/'i2mv-demo.mp4',settings)
media.ffmpeg(['-y','-ss','4.5','-i',str(out/'i2mv-demo.mp4'),'-frames:v','1',str(out/'i2mv-demo.jpg')])
metadata=media.probe(out/'i2mv-demo.mp4')
assert abs(float(metadata['format']['duration'])-6)<.08
assert {s['codec_type'] for s in metadata['streams']}=={'audio','video'}
(out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print(out/'i2mv-demo.mp4')

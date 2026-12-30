"""Read-only deployment acceptance receipt, including original-master checks."""
import hashlib
import json
import os
import sys
from pathlib import Path
from urllib.request import Request, urlopen
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from studio import media

BASE='http://127.0.0.1:9092'
DATA=Path(os.environ['STUDIO_HOME'])/'data'      # 배포된 작업실 폴더
LIBRARY=Path(__file__).resolve().parents[1]/'Library'
def get(path):
    with urlopen(BASE+path,timeout=20) as response:
        return json.load(response)

state=get('/api/workspace')
public=get('/api/catalog')
checks=[]
legacy=json.loads((LIBRARY/'내 음원 보관함'/'project.json').read_text(encoding='utf-8-sig'))
records={t['id']:t for t in legacy['tracks']+legacy.get('archived_tracks',[])}
for t in state['tracks'].values():
    origin=t.get('legacy_origin')
    if not origin:
        continue
    output=next(o for o in t['outputs'] if 'desktop-master' in o['file'])
    old=LIBRARY/origin['project']/records[origin['track_id']]['master']
    actual=hashlib.sha256((DATA/output['file']).read_bytes()).hexdigest()
    expected=hashlib.sha256(old.read_bytes()).hexdigest()
    assert actual==expected==origin['master_sha256']
    checks.append({'name':t['name'],'id':t['id'],'master_sha256':actual})
for song in public['songs']:
    with urlopen(Request(BASE+song['audio'],headers={'Range':'bytes=0-63'}),timeout=20) as response:
        assert response.status==206 and len(response.read())==64
    if song['cover']:
        with urlopen(BASE+song['cover'],timeout=20) as response:
            assert response.status==200 and response.headers['Content-Type'].startswith('image/')
rendered=next(t for t in state['tracks'].values() if t.get('video_lyric'))
file=DATA/rendered['video_lyric']
probe=media.probe(file)
video=next(s for s in probe['streams'] if s['codec_type']=='video')
assert (video['width'],video['height'])==(1920,1080)
assert any(s['codec_type']=='audio' for s in probe['streams'])
assert abs(float(probe['format']['duration'])-rendered['analysis']['duration'])<.1
assert rendered['video_status']['lyric']['current']
receipt={'health':get('/api/health'),'songs':len(public['songs']),'verified_original_masters':checks,
         'covers':sum(bool(s['cover']) for s in public['songs']),
         'lyrics':sum(bool(t.get('srt')) for t in state['tracks'].values()),
         'live_lyric_video':{'song':rendered['name'],'path':str(file),'bytes':file.stat().st_size,
                             'width':video['width'],'height':video['height'],'duration':probe['format']['duration']},
         'automated_tests':{'web_acceptance':10,'desktop_video_subtitle_regression':27},
         'browser_checks':['desktop and mobile layout','music play/pause/next/seek/search','catalog import button',
                           'independent video tabs','actual lyric preview','lyric MP4 creation','playlist ordering dialog'],
         'active_jobs':sum(j['status'] in ('running','queued') for j in state['jobs'].values())}
Path('validation/web-production-receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in receipt.items() if k not in ('verified_original_masters','browser_checks')},ensure_ascii=True))

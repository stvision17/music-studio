"""MP3를 만들 때 곡 제목·아티스트(hoons)를 넣고, 앨범 커버가 있으면 앨범 아트로 넣는다."""
import json
import subprocess

from PIL import Image

from studio import media
from webstudio import store
from test_webstudio import client, audio_bytes, wait, open_steps


def make_mp3(c, cover):
    r = c.post('/api/tracks', files={'file': ('봄날.wav', audio_bytes(), 'audio/wav')}, data={'mastered': '1'})
    t = r.json()
    job = next(j for j in c.get('/api/workspace').json()['jobs'].values() if j['track_id'] == t['id'])
    assert wait(c, job['id'])['status'] == 'done'
    if cover:
        file = store.DATA/'tracks'/t['id']/'album_cover.png'
        Image.new('RGB', (1600, 1600), (200, 40, 90)).save(file)
        with store.LOCK:
            store.update(t['id'], album_cover=store.relative(file))
    open_steps(c, t['id'])
    r = c.post(f"/api/tracks/{t['id']}/jobs", json={'kind': 'mp3'})
    assert wait(c, r.json()['id'])['status'] == 'done'
    track = c.get('/api/workspace').json()['tracks'][t['id']]
    out = subprocess.run([media.executable('ffprobe'), '-v', 'error', '-show_format', '-show_streams',
                          '-of', 'json', str(store.path(track['mp3']))], capture_output=True, text=True, encoding='utf-8')
    assert out.returncode == 0 and out.stdout.strip(), (track.get("mp3"), out.stderr)
    return json.loads(out.stdout)


def test_mp3_has_title_artist_and_cover(client):
    info = make_mp3(client, cover=True)
    tags = {k.lower(): v for k, v in info['format']['tags'].items()}
    assert tags['title'] == '봄날' and tags['artist'] == 'hoons'
    pictures = [s for s in info['streams'] if s['codec_type'] == 'video']
    assert len(pictures) == 1 and pictures[0]['disposition']['attached_pic'] == 1
    assert pictures[0]['codec_name'] == 'mjpeg' and max(pictures[0]['width'], pictures[0]['height']) <= 1400


def test_mp3_without_cover_still_tagged(client):
    info = make_mp3(client, cover=False)
    tags = {k.lower(): v for k, v in info['format']['tags'].items()}
    assert tags['title'] == '봄날' and tags['artist'] == 'hoons'
    assert not [s for s in info['streams'] if s['codec_type'] == 'video']

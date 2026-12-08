"""Web API and real audio/video pipeline acceptance tests; isolated data only."""
import io
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from scipy.io import wavfile

from webstudio import store, jobs
from webstudio.dsp import Tune, filters, signature
from webstudio.server import app
from studio.media import decode


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    monkeypatch.setattr(store, 'DB', tmp_path/'workspace.json')
    monkeypatch.setattr(store, 'STATE', {'tracks': {}, 'jobs': {}})
    monkeypatch.setattr(store, 'LEGACY', tmp_path/'legacy')
    with TestClient(app, headers={'X-Studio-Request': '1'}) as c:
        yield c
    for event in list(jobs.CANCEL.values()):
        event.set()
    for _ in range(100):
        if not jobs.CANCEL:
            break
        time.sleep(.1)


def audio_bytes(rate=48000, length=3):
    t=np.arange(rate*length)/rate
    wave=(.18*np.sin(2*np.pi*220*t)+.08*np.sin(2*np.pi*1000*t)+.05*np.sin(2*np.pi*5000*t))
    wave*=.6+.4*np.sin(np.pi*t/length)**2
    buffer=io.BytesIO()
    wavfile.write(buffer, rate, np.stack([wave, wave*.92], axis=1).astype('float32'))
    return buffer.getvalue()


def wait(c, job_id, limit=90):
    end=time.monotonic()+limit
    while time.monotonic()<end:
        result=c.get('/api/workspace').json()['jobs'][job_id]
        if result['status'] not in ('queued','running'):
            return result
        time.sleep(.1)
    pytest.fail('Timed out waiting for '+job_id)


def upload(c, rate=48000):
    response=c.post('/api/tracks', files={'file': ('봄날.wav',audio_bytes(rate),'audio/wav')})
    assert response.status_code==200, response.text
    track=response.json()
    task=next(j for j in c.get('/api/workspace').json()['jobs'].values() if j['track_id']==track['id'])
    assert wait(c,task['id'])['status']=='done'
    return c.get('/api/workspace').json()['tracks'][track['id']]


def run(c, track, kind, **options):
    response=c.post(f"/api/tracks/{track['id']}/jobs",json={'kind':kind,**options})
    assert response.status_code==200,response.text
    result=wait(c,response.json()['id'])
    assert result['status']=='done',result
    if kind=='master':
        open_steps(c, track['id'])
    return c.get('/api/workspace').json()['tracks'][track['id']]


def open_steps(c, track_id):
    """화면의 '다음' 버튼처럼 가사·자막(가사 없이) → 영상 설정 → 파일 제작 단계를 순서대로 연다."""
    for stage in (3, 4):
        r=c.post(f'/api/tracks/{track_id}/stage',json={'stage':stage,'skip_lyrics':True})
        assert r.status_code==200,r.text


def test_boundary_validation(client):
    assert client.get('/api/health').json()['ok']
    assert client.get('/').status_code==200
    assert client.post('/api/tracks',headers={'X-Studio-Request':'0'}).status_code==403
    assert client.post('/api/tracks',headers={'Origin':'https://evil.example'}).status_code==403
    assert client.get('/api/workspace',headers={'Host':'evil.example'}).status_code==400
    assert client.post('/api/tracks',files={'file':('x.exe',b'fake')}).status_code==400
    assert client.post('/api/legacy/import',json={'keys':['../../settings.json']}).json()['created']==[]
    with pytest.raises(ValueError):
        store.path('../secret')
    assert not store.STATE['tracks']


def test_audio_end_to_end_and_range(client):
    track=upload(client,22050)
    assert len(track['analysis']['waveform'])==700
    tuning=Tune(highpass=100,bass=-2,mud=-1,notch_hz=1000,notch_db=-6,width=85,compression=20,fade_out=.2)
    track=run(client,track,'preview',settings=tuning.model_dump())
    assert track['preview_signature']==signature(tuning.model_dump())
    assert track['settings']==tuning.model_dump()
    response=client.get(f"/api/tracks/{track['id']}/media/preview",headers={'Range':'bytes=0-255'})
    assert response.status_code==206 and len(response.content)==256
    original=decode(store.path(track['source']))
    preview=decode(store.path(track['preview']))
    assert original.shape==preview.shape
    assert not np.allclose(original,preview)
    track=run(client,track,'master')
    assert abs(track['master_report']['after']['lufs']+14)<=.05
    assert track['master_report']['after']['true_peak_db']<=-1
    wav=client.get(f"/api/tracks/{track['id']}/media/master?download=true")
    assert wav.status_code==200 and 'attachment' in wav.headers['content-disposition']
    track=run(client,track,'mp3')
    assert track['mp3'] and len(track['outputs'])==2
    mp3stats=track['outputs'][-1]['report']['after']
    assert abs(mp3stats['lufs']+14)<=.05 and mp3stats['true_peak_db']<=-1
    bad=client.patch(f"/api/tracks/{track['id']}",json={'settings':{'highpass':99999}})
    assert bad.status_code==422
    assert client.patch(f"/api/tracks/{track['id']}",json={'srt':'not srt'}).status_code==400
    store.update(track['id'],video='old.mp4')
    track=run(client,track,'master')
    assert track['video'] is None and track['mp3'] is None
    assert len(track['outputs'])==3


def test_cover_video_without_subtitles(client):
    track=run(client,upload(client),'master')
    image=io.BytesIO();Image.new('RGB',(640,360),(30,55,40)).save(image,format='PNG')
    response=client.post(f"/api/tracks/{track['id']}/asset",data={'kind':'image'},files={'file':('cover.png',image.getvalue(),'image/png')})
    assert response.status_code==200,response.text
    track=run(client,track,'video',canvas='1280x720',visualizer='none',short=True)
    assert store.path(track['video']).stat().st_size>1000
    response=client.get(f"/api/tracks/{track['id']}/media/video",headers={'Range':'bytes=0-1023'})
    assert response.status_code==206


def test_cancelled_analysis_can_retry(client,monkeypatch):
    original=jobs.analyze
    gate=threading.Event()
    def blocked(source,cancel):
        gate.set()
        while not cancel.wait(.02):
            pass
        from studio.media import Cancelled
        raise Cancelled()
    monkeypatch.setattr(jobs,'analyze',blocked)
    track=client.post('/api/tracks',files={'file':('cancel.wav',audio_bytes(),'audio/wav')}).json()
    assert gate.wait(5)
    job_id=next(iter(store.STATE['jobs']))
    client.post(f'/api/jobs/{job_id}/cancel')
    assert wait(client,job_id)['status']=='cancelled'
    assert store.track(track['id'])['status']=='error'
    monkeypatch.setattr(jobs,'analyze',original)
    track=run(client,track,'analyze')
    assert track['status']=='ready'


def test_notch_reduces_target_band(client):
    track=upload(client)
    settings=Tune(highpass=0,lowpass=22000,notch_hz=1000,notch_db=-12,notch_q=8)
    track=run(client,track,'preview',settings=settings.model_dump())
    before=decode(store.path(track['source']))[0,4800:-4800]
    after=decode(store.path(track['preview']))[0,4800:-4800]
    f=np.fft.rfftfreq(len(before),1/48000)
    band=(f>980)&(f<1020)
    ratio=np.linalg.norm(np.fft.rfft(after)[band])/np.linalg.norm(np.fft.rfft(before)[band])
    assert ratio<.3


def test_reference_cleanup_and_subtitle_video(client):
    track=upload(client)
    response=client.post(f"/api/tracks/{track['id']}/asset",data={'kind':'reference_file'},
                         files={'file':('reference.wav',audio_bytes(),'audio/wav')})
    assert response.status_code==200,response.text
    tuning=Tune(style='reference',reference='custom',cleanup='gentle',source='cleaned')   # 정리 이력 없이 정리본을 고르면 정리부터 한다
    track=run(client,track,'master',settings=tuning.model_dump())
    assert track['residual'] and store.path(track['residual']).is_file()
    assert abs(track['master_report']['after']['lufs']+14)<=.05
    srt='1\n00:00:00,100 --> 00:00:02,800\n음악을 완성하는 시간'
    assert client.patch(f"/api/tracks/{track['id']}",json={'srt':srt}).status_code==200
    image=io.BytesIO();Image.new('RGB',(360,640),(35,60,45)).save(image,format='PNG')
    assert client.post(f"/api/tracks/{track['id']}/asset",data={'kind':'image'},
                       files={'file':('image.png',image.getvalue(),'image/png')}).status_code==200
    track=run(client,track,'video',canvas='1280x720',visualizer='bars',short=True)
    assert store.path(track['video']).is_file()
    assert client.patch(f"/api/tracks/{track['id']}",json={'srt':''}).status_code==200
    assert store.track(track['id'])['video'] is None
    assert client.post(f"/api/tracks/{track['id']}/asset",data={'kind':'reference_file'},
                       files={'file':('reference2.wav',audio_bytes(),'audio/wav')}).status_code==200
    assert store.track(track['id'])['master_signature'] is None

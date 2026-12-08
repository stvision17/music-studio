"""Frequency mapping and geometry regressions for music visualization."""
import numpy as np
import pytest
from studio.project import VideoSettings
from studio.visuals import RATE, WINDOW, BINS, spectrum_levels, visualizer_paths
from webstudio.video_profiles import VideoProfile, provenance, from_legacy


def tone(hz=80, gain=.2):
    t = np.arange(RATE)/RATE
    channel = gain*np.sin(2*np.pi*hz*t)
    return np.stack([channel, channel])


def test_unique_bands_and_frequency_position():
    assert np.all(np.diff(BINS)>0)
    assert abs(BINS[0]*RATE/WINDOW-20)<RATE/WINDOW
    assert abs(BINS[-1]*RATE/WINDOW-20000)<RATE/WINDOW
    peaks=[]
    for hz in [40, 80, 440, 2000, 8000, 16000]:
        values=spectrum_levels(tone(hz), .5, 30)
        np.testing.assert_allclose(values, values[::-1])
        peaks.append(np.argmax(values[24:]))
    assert all(a<b for a,b in zip(peaks,peaks[1:]))


def test_stereo_phase_silence_dynamics_and_repeatable_seek():
    signal=tone()
    expected=spectrum_levels(signal,.5,30)
    np.testing.assert_allclose(spectrum_levels(signal*np.array([[1],[-1]]),.5,30),expected)
    assert spectrum_levels(signal*.1,.5,30).max()<expected.max()
    assert np.all(spectrum_levels(np.zeros_like(signal),.5,30)==0)
    assert np.all(spectrum_levels(np.ones_like(signal)*.3,0,30)==0)
    spectrum_levels(signal,.7,30)
    np.testing.assert_array_equal(expected,spectrum_levels(signal,.5,30))


@pytest.mark.parametrize('mode',['bars','columns'])
@pytest.mark.parametrize('size',[(1920,1080),(1080,1920)])
@pytest.mark.parametrize('y',[5,50,97])
def test_mirrored_geometry_within_canvas(mode,size,y):
    w,h=size
    paths=np.asarray(visualizer_paths(tone(),.5,VideoSettings(visualizer=mode,visualizer_y=y),w,h))
    assert paths.shape==(48,4,2)
    assert paths[:,:,0].min()>=w*.15 and paths[:,:,0].max()<=w*.85
    assert paths[:,:,1].min()>=0 and paths[:,:,1].max()<=h
    heights=paths[:,2,1]-paths[:,0,1]
    np.testing.assert_allclose(heights,heights[::-1])
    if mode=='columns':
        np.testing.assert_allclose(paths[:,2,1],h*y/100)
        assert np.all(paths[:,1,0]-paths[:,0,0]>w*.7/48*.7)


def test_chart_profile_and_provenance():
    p=VideoProfile(visualizer='columns').model_dump()
    assert from_legacy({'settings':{'visualizer':'columns'}},'lyric')['visualizer']=='columns'
    track={'name':'test','video_profiles':{'lyric':p}}
    assert provenance(track,'lyric')!=provenance(track,'lyric',{**p,'visualizer':'bars'})


def test_analysis_retains_opposite_phase_spectrum(tmp_path):
    from scipy.io import wavfile
    from webstudio.dsp import analyze
    stereo=tone(440)
    normal,opposite=tmp_path/'normal.wav',tmp_path/'opposite.wav'
    wavfile.write(normal,RATE,stereo.T.astype('float32'))
    wavfile.write(opposite,RATE,(stereo*np.array([[1],[-1]])).T.astype('float32'))
    np.testing.assert_allclose(analyze(normal)['spectrum'],analyze(opposite)['spectrum'])

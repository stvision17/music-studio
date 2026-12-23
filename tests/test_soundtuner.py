"""사운드 튜너: 미리듣기·완성본이 Bitwize 원래 경로와 같은 소리인지."""
import numpy as np
import pytest
import soundfile as sf

from soundtuner import engine

RATE = 48000


@pytest.fixture(scope='module')
def song():
    """조용한 앞부분 + 큰 뒷부분, 저음·보컬 대역·고음이 섞인 14초."""
    t = np.arange(14 * RATE) / RATE
    rng = np.random.default_rng(1)
    beat = np.exp(-(t % .5) * 9)
    x = .3 * np.sin(2 * np.pi * 90 * t) * beat + .12 * np.sin(2 * np.pi * 900 * t) + .05 * rng.standard_normal(len(t)) * beat
    x *= np.where(t < 6, .25, 1)
    return np.column_stack([x, .8 * x + .02 * rng.standard_normal(len(t))]) * .9


def db(x):
    return 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-12)


@pytest.mark.parametrize('genre', ['pop', 'lo-fi'])
def test_untouched_preset_matches_bitwize_polish(song, genre, tmp_path):
    sf.write(tmp_path / 'in.wav', song, RATE, subtype='DOUBLE')
    engine.X.mix_track_full(tmp_path / 'in.wav', tmp_path / 'out.wav', genre=genre)
    expected = sf.read(tmp_path / 'out.wav')[0]
    values = engine.preset(genre)
    mine = engine.polish(song, RATE, engine.resolve(genre, values['values'], values['off'])[0])
    assert np.max(np.abs(np.clip(mine, -1, 1) - expected)) < 2 / 32768   # Bitwize는 16비트로 저장한다


def test_full_render_hits_target_and_ceiling(song):
    out = engine.process(song, RATE, 'pop', {'m.target_lufs': -16, 'm.ceiling': -1.5}, [])
    assert engine.loudness(out, RATE) == pytest.approx(-16, abs=1)
    assert engine.peak_db(out, RATE) <= -1.4


def test_quiet_section_preview_is_as_loud_as_in_the_full_song(song):
    full = engine.process(song, RATE, 'pop', {}, [])
    for start in (1, 8):   # 조용한 구간, 큰 구간
        at, before, out = engine.preview(song, RATE, engine.loudness(song, RATE), 'pop', {}, [], start, 4)
        same = full[int(at * RATE):int(at * RATE) + len(out)]
        assert len(before) == len(out) and db(out) == pytest.approx(db(same), abs=1.5)


def test_step_off_is_neutral_and_curve_follows_eq(song):
    flat = engine.eq_curve(RATE, 'pop', {}, ['low', 'mud', 'presence', 'harsh', 'high'])
    assert max(map(abs, flat[10:])) < .1
    mud = engine.eq_curve(RATE, 'pop', {'p.mud_cut_db': -6, 'p.mud_freq': 300}, ['low', 'presence', 'harsh', 'high'])
    assert min(mud) == pytest.approx(-6, abs=.2) and 270 < engine.bands()[int(np.argmin(mud))] < 330


def test_every_genre_and_bad_values():
    for genre in engine.MASTER:
        engine.preset(genre)
    assert engine.resolve('pop', {'p.mud_cut_db': -99, 'x.y': 1}, [])[0]['mud_cut_db'] == -8
    with pytest.raises(ValueError):
        engine.resolve('pop', {'p.mud_cut_db': float('nan')}, [])

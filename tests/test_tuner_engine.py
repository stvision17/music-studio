"""사운드 튜너: 미리듣기·완성본이 Bitwize 원래 경로와 같은 소리인지."""
import subprocess

import numpy as np
import pytest
import soundfile as sf

from studio import media
from webstudio import tuner_engine as engine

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


def section(song, tmp_path, genre, values, off, start, length):
    path = tmp_path / 'song.wav'
    sf.write(path, song, RATE, subtype='FLOAT')
    piece, lead, rate, at = engine.section(path, start, length)
    return at, *engine.preview(piece, lead, rate, engine.loudness(song, RATE), genre, values, off)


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
    out = engine.process(song, RATE, 'pop', {'m.target_lufs': -16, 'm.ceiling': -1.5}, [])[0]
    assert engine.loudness(out, RATE) == pytest.approx(-16, abs=1)
    assert engine.peak_db(out, RATE) <= -1.4


def test_quiet_section_preview_is_as_loud_as_in_the_full_song(song, tmp_path):
    full = engine.process(song, RATE, 'pop', {}, [])[0]
    for start in (1, 8):   # 조용한 구간, 큰 구간
        at, before, out, _, _ = section(song, tmp_path, 'pop', {}, [], start, 4)
        same = full[int(at * RATE):int(at * RATE) + len(out)]
        assert len(before) == len(out) and db(out) == pytest.approx(db(same), abs=1.5)


def test_step_off_is_neutral_and_curve_follows_eq(song):
    flat = engine.eq_curve(RATE, 'pop', {}, ['low', 'mud', 'presence', 'harsh', 'high'])
    assert max(map(abs, flat[10:])) < .1
    mud = engine.eq_curve(RATE, 'pop', {'p.mud_cut_db': -6, 'p.mud_freq': 300}, ['low', 'presence', 'harsh', 'high'])
    assert min(mud) == pytest.approx(-6, abs=.2) and 270 < engine.bands()[int(np.argmin(mud))] < 330


def level_at(x, freq):
    part = np.abs(np.fft.rfft(x[:, 0] * np.hanning(len(x))))
    at = np.fft.rfftfreq(len(x), 1 / RATE)
    return 20 * np.log10(np.sqrt(np.mean(part[(at > freq * .97) & (at < freq * 1.03)] ** 2)))


def test_soften_cuts_only_what_sticks_out_while_it_sticks_out():
    t = np.arange(40 * RATE) / RATE
    rng = np.random.default_rng(2)
    x = .05 * rng.standard_normal((len(t), 2)) + (.1 * np.sin(2 * np.pi * 300 * t))[:, None]
    x += (.05 * np.sin(2 * np.pi * 3200 * t) * ((t > 10) & (t < 20)))[:, None]   # 10~20초에만 찌르는 음
    ring, calm = slice(12 * RATE, 18 * RATE), slice(24 * RATE, 30 * RATE)
    change = lambda y, part, freq: level_at(y[part], freq) - level_at(x[part], freq)
    half, full = engine.soften(x, RATE, .3), engine.soften(x, RATE, 1)
    assert engine.soften(x, RATE, 0) is x
    assert change(full, ring, 3200) == pytest.approx(-4, abs=.3) and -3.9 < change(half, ring, 3200) < -1.5
    assert change(half, calm, 3200) > -.7 and abs(change(full, ring, 300)) < .05
    # 나눠 처리한 이음매(16초)에서도 한 번에 처리한 것과 같다
    hop = 512
    shifted = engine.soften(x[hop * 400:], RATE, 1)
    assert np.max(np.abs(shifted[hop * 50:-hop * 50] - full[hop * 450:-hop * 50])) < 1e-9


def test_soften_is_off_by_default_and_preview_carries_what_was_cut(song, tmp_path):
    assert 'soft' in engine.preset('pop')['off'] and engine.resolve('pop', {}, ['soft'])[0]['soften'] == 0
    assert not section(song, tmp_path, 'pop', {}, ['soft'], 8, 4)[3].any()
    out, cut = section(song, tmp_path, 'pop', {'p.soften': 100}, [], 8, 4)[2:4]
    assert len(cut) == len(out) and -60 < db(cut) < db(out) - 6


def test_every_genre_and_bad_values():
    for genre in engine.MASTER:
        engine.preset(genre)
    assert engine.resolve('pop', {'p.mud_cut_db': -99, 'x.y': 1}, [])[0]['mud_cut_db'] == -8
    with pytest.raises(ValueError):
        engine.resolve('pop', {'p.mud_cut_db': float('nan')}, [])


def ebur(path):
    """ffmpeg이 잰 값(독립 기준)."""
    import re
    said = subprocess.run([media.executable('ffmpeg'), '-nostats', '-i', str(path), '-af', 'ebur128=peak=true:framelog=verbose', '-f', 'null', '-'],
                          capture_output=True, text=True, errors='ignore').stderr
    return {k: float(v) for k, v in re.findall(r'(I|LRA|Peak):\s+(-?[\d.]+)', said[said.rfind('Summary'):])}


def test_metering_agrees_with_ffmpeg(tmp_path):
    t = np.arange(40 * RATE) / RATE
    x = np.random.default_rng(3).standard_normal((len(t), 2)) * np.where((t // 8) % 2 == 0, .02, .12)[:, None]
    sf.write(tmp_path / 'a.wav', x, RATE, subtype='FLOAT')
    mine, theirs = engine.measure(x, RATE), ebur(tmp_path / 'a.wav')
    assert mine['lufs'] == pytest.approx(theirs['I'], abs=.15) and mine['peak'] == pytest.approx(theirs['Peak'], abs=.3)
    assert mine['lra'] == pytest.approx(theirs['LRA'], abs=.6) and mine['short'] > mine['lufs']
    assert mine['plr'] == pytest.approx(mine['peak'] - mine['lufs'])


def test_phase_and_mono_loss():
    x = np.random.default_rng(4).standard_normal(4 * RATE) * .1
    y = np.random.default_rng(5).standard_normal(4 * RATE) * .1
    same, flipped, apart = (engine.stereo(np.column_stack(p), RATE) for p in ((x, x), (x, -x), (x, y)))
    assert same['phase'] == 1 and same['low_phase'] == 1 and same['mono'] == 0
    assert flipped['phase'] == -1 and flipped['mono'] < -40
    assert abs(apart['phase']) < .05 and apart['mono'] == pytest.approx(-3, abs=.2)
    assert engine.stereo(np.zeros((RATE, 2)), RATE) == dict(phase=None, low_phase=None, mono=None)


def failed(x):
    return {c['id'] for c in engine.health(x, RATE, engine.measure(x, RATE)) if not c['ok']}


def test_health_finds_each_planted_fault_and_nothing_in_a_clean_song(song):
    clean = song * np.minimum(1, np.minimum(np.arange(len(song)), np.arange(len(song))[::-1]) / 2400)[:, None] * .8
    t = np.arange(len(song)) / RATE
    assert failed(clean) == set()
    assert failed(clean + .01) == {'dc', 'edge'}
    assert failed(np.clip(clean * 6, -1, 1)) >= {'clip', 'peak'}
    assert 'hum' in failed(clean * .5 + (.01 * np.sin(2 * np.pi * 60 * t) + .004 * np.sin(2 * np.pi * 120 * t))[:, None])
    low = .2 * np.sin(2 * np.pi * 70 * t) * np.sin(np.pi * t / t[-1])
    assert 'low' in failed(clean * .3 + np.column_stack([low, -low]))
    fix = next(c for c in engine.health(clean + .01, RATE, engine.measure(clean + .01, RATE)) if c['id'] == 'dc')
    assert set(fix['values']) <= set(engine.FIELDS) and fix['step'] in {s['id'] for s in engine.STEPS}


def test_match_moves_eq_toward_the_reference():
    noise = np.random.default_rng(6).standard_normal((20 * RATE, 2))
    spec = np.fft.rfft(noise, axis=0)
    spec[1:] /= np.sqrt(np.arange(1, len(spec)))[:, None]
    pink = np.fft.irfft(spec, axis=0)
    pink *= .1 / np.abs(pink).std() / 3
    off = ['low', 'mud', 'presence', 'harsh', 'high', 'soft', 'comp', 'band', 'deess']
    wanted = engine.X.apply_eq(engine.X.apply_high_shelf(pink, RATE, freq=8000, gain_db=-4), RATE, freq=250, gain_db=-4, q=1.0)
    mine, target = engine.spectrum(pink, RATE), engine.spectrum(wanted, RATE)
    values, left = engine.match(mine, target, RATE, 'pop', {}, off, 1)
    assert values['p.high_tame_db'] < -1.5 and values['p.mud_cut_db'] < -1
    assert not {'low', 'mud', 'presence', 'harsh', 'high'} & set(left) and 'comp' in left
    curve = np.array(engine.eq_curve(RATE, 'pop', values, left))
    use = (engine.bands() > 60) & (engine.bands() < 14000)
    gap = lambda d: np.std(np.array(target)[use] - np.array(mine)[use] - d)
    assert gap(curve[use]) < gap(0) * .75
    assert all(abs(v) <= 1 for v in engine.match(mine, mine, RATE, 'pop', {}, off, 1)[0].values())   # 같은 곡이면 거의 그대로


def test_playback_never_boosts_past_the_peak_room():
    row = lambda lufs, peak: {p['name']: p for p in engine.playback(dict(lufs=lufs, peak=peak))}
    loud, quiet = row(-9, -1), row(-20, -5)
    assert loud['Spotify 보통']['gain'] == -5 and loud['YouTube']['gain'] == -5
    assert quiet['Spotify 보통']['gain'] == 4 and quiet['Spotify 보통']['peak'] == -1   # Spotify 도움말의 예와 같다
    assert quiet['Spotify 크게']['limited'] and quiet['YouTube']['gain'] == 0
    assert engine.playback(dict(lufs=None, peak=-90)) == []


def test_bass_note_is_not_hum_and_flipped_bass_offers_no_false_fix():
    t = np.arange(12 * RATE) / RATE
    bed = np.random.default_rng(8).standard_normal((len(t), 2)) * .002
    tone = lambda f, a: (a * np.sin(2 * np.pi * f * t))[:, None]
    assert engine.hum(bed + tone(49, .1) + tone(98, .05) + tone(147, .03), RATE) < 12
    assert engine.hum(bed + tone(50, .02) + tone(100, .01), RATE) > 12
    low = tone(70, .1)[:, 0]
    row = lambda x: next(c for c in engine.health(x, RATE, engine.measure(x, RATE)) if c['id'] == 'low')
    late = .1 * np.sin(2 * np.pi * 70 * t - np.pi / 2)
    assert not row(bed + np.column_stack([low, -low]))['values']
    side = bed + np.column_stack([low, late])
    assert row(side)['values'] and engine.stereo(engine.process(side, RATE, 'pop', {'m.stereo_bass_mono_freq': 120.0}, [])[0], RATE)['low_phase'] >= .5


def test_section_reads_the_same_samples_as_the_whole_file(song, tmp_path):
    sf.write(tmp_path / 'a.wav', song, RATE, subtype='FLOAT')
    for start, begin in ((0, 0), (5.5, 5.5), (99, 10)):   # 끝을 넘으면 마지막 4초
        piece, lead, rate, at = engine.section(tmp_path / 'a.wav', start, 4)
        first = int(begin * RATE)
        assert at == begin and lead == min(first, RATE) and np.allclose(piece[lead:], song[first:first + 4 * RATE], atol=1e-6)


@pytest.mark.parametrize('make, said', [
    (lambda: (np.full((901 * 44100, 1), .1), 44100), '15분'), (lambda: (np.full((44100, 2), .1), 22050), 'kHz'),
    (lambda: (np.full((96000, 6), .1), RATE), '스테레오'), (lambda: (np.full((460 * 192000, 1), .1), 192000), '너무 큽니다'),
    (lambda: (np.where(np.arange(RATE * 2)[:, None] == 9, np.nan, .1), RATE), '깨진 값')])
def test_read_refuses_what_it_cannot_tune(make, said, tmp_path):
    data, rate = make()
    sf.write(tmp_path / 'x.wav', data.astype('float32'), rate, subtype='FLOAT' if '깨진' in said else 'PCM_16')
    with pytest.raises(ValueError, match=said):
        engine.read(tmp_path / 'x.wav')


def pressed(data, values=(), off=('low', 'mud', 'presence', 'harsh', 'soft', 'high', 'deess', 'band', 'stereo')):
    """{(단계, 이름): 기준과 크기}. 앞 1초는 자리 잡는 시간."""
    limits = engine.preview(data, RATE, RATE, engine.loudness(data, RATE), 'pop', dict(values), list(off))[3]
    return {(x['step'], x['name']): x for x in limits}


def test_threshold_is_compared_with_what_the_compressor_really_gets():
    t = np.arange(9 * RATE) / RATE
    tone = np.sin(2 * np.pi * 1000 * t) * np.where((t > 1) & (t < 3), .5, .05)   # 앞 1초를 뺀 8초 가운데 2초만 크다
    x = np.column_stack([tone, tone])
    first = pressed(x, {'p.compress_threshold_db': -15, 'p.compress_ratio': 3})['comp', '1차']
    assert first['threshold'] == -15 and 24 <= first['over'] <= 28   # 2초 + 릴리즈 꼬리
    assert -9 < first['loud'] < -6 and first['quiet'] == pytest.approx(first['loud'] - 20, abs=1)
    assert first['cut'] == pytest.approx((first['loud'] + 15) * 2 / 3, abs=1)
    assert len(first['when']) == 120 and min(first['when'][1:29]) > 4 and max(first['when'][35:]) == 0   # 처음 2초(30칸)만 눌린다
    # 기준이 가장 큰 순간보다 높으면 한 번도 누르지 않는다
    idle = pressed(x, {'p.compress_threshold_db': 0, 'm.compress_threshold': 0})
    assert idle['comp', '1차']['over'] == idle['comp', '2차']['over'] == 0 == idle['comp', '1차']['cut']
    # EQ 뒤에서 받으므로 그 자리를 올리면 컴프가 받는 소리도 커진다
    boosted = pressed(x, {'p.presence_boost_db': 6, 'p.presence_freq': 1500}, [s for s in ('low', 'mud', 'harsh', 'soft', 'high', 'deess', 'band', 'stereo')])
    assert boosted['comp', '1차']['loud'] > first['loud'] + 1


def test_only_working_steps_report_a_threshold_and_bitwize_is_left_as_it_was(song):
    originals = engine.X.gentle_compress, engine.M.gentle_compress, engine.M.apply_multiband_compress, engine.M.apply_deesser
    piece = song[7 * RATE:12 * RATE]
    off = ['soft']
    names = pressed(piece, {'m.multiband_mid_ratio': 1}, off)
    assert set(names) == {('comp', '1차'), ('band', '저음'), ('band', '고음'), ('deess', '치찰음')}   # 대역별은 2차 대신 작동한다
    assert (names['band', '저음']['low'], names['band', '저음']['high'], names['band', '고음']['low']) == (20, 200, 5000)
    assert names['band', '저음']['loud'] > names['band', '고음']['loud'] + 6 and names['deess', '치찰음']['low'] > 4000
    assert set(pressed(piece, (), ['comp', 'soft', 'deess', 'band'])) == set()
    assert originals == (engine.X.gentle_compress, engine.M.gentle_compress, engine.M.apply_multiband_compress, engine.M.apply_deesser)


def test_watching_does_not_change_the_sound(song):
    piece, values, off = song[7 * RATE:12 * RATE], {'m.compress_mix': .5}, ['soft']
    lufs = engine.loudness(song, RATE)
    plain = engine.process(piece, RATE, 'pop', values, off, target_shift=engine.loudness(piece, RATE) - lufs)[0]
    assert np.max(np.abs(engine.preview(piece, 0, RATE, lufs, 'pop', values, off)[1] - plain)) < 3 / 32768   # 내보낼 때 섞는 아주 작은 잡음뿐


def test_widening_is_not_drawn_as_a_cut():
    rng = np.random.default_rng(3)
    mid, side = rng.normal(0, .05, (2, 6 * RATE))
    pair = lambda width: np.column_stack([mid + width * side, mid - width * side])
    assert np.max(np.abs(np.subtract(engine.spectrum(pair(1.2), RATE), engine.spectrum(pair(.7), RATE)))) < .4


def stem_files(folder, seconds=6):
    """악기 여섯 갈래: 같은 악기 파일 둘, 거의 빈 스템 하나, 다른 것보다 짧은 스템 하나."""
    t, rng = np.arange(seconds * RATE) / RATE, np.random.default_rng(3)
    beat = np.exp(-(t % .5) * 18)
    made = {'vocals': .4 * np.sin(2 * np.pi * 330 * t) * (1 + .4 * np.sin(2 * np.pi * 1.3 * t)), 'drums': .7 * beat * rng.standard_normal(len(t)) * .5,
            'bass': .5 * np.sin(2 * np.pi * 70 * t), 'guitar': 1e-4 * np.sin(2 * np.pi * 500 * t), 'other': .3 * np.sin(2 * np.pi * 3000 * t) * beat}
    files = []
    for kind, x in [*made.items(), ('other', made['vocals'][:-4000] * .5)]:
        path = folder / f'{len(files)}-{kind}.wav'
        sf.write(path, np.column_stack([x, x * .8]), RATE, subtype='PCM_24')
        files.append((kind, str(path)))
    return files


def test_stem_mix_equals_bitwize(tmp_path):
    files = stem_files(tmp_path)
    notes = engine.stem_notes(files, 'rock')
    assert notes['silent'] == ['guitar'] and notes['recs'] and notes['peak'] > .95
    paths = {}
    for kind, path in files:
        paths.setdefault(kind, []).append(path)
    engine.X.mix_track_stems(paths, tmp_path / 'want.wav', genre='rock', analyzer_recs={k: {'recommendations': v, 'issues': []} for k, v in notes['recs'].items()})
    want = sf.read(tmp_path / 'want.wav')[0]
    ours = engine.stem_mix(engine.stem_parts(engine.read, files, 'rock', notes), 'rock', {}, notes)[0]
    assert len(ours) == len(want) and np.max(np.abs(ours - want)) < 2 / 32768   # 저쪽은 16비트로 저장한다
    louder = engine.stem_mix(engine.stem_parts(engine.read, files, 'rock', notes), 'rock', {'s.bass': 6, 's.vocals': -12, 's.drums': -12, 's.other': -12}, notes)[0]
    assert np.argmax(np.abs(np.fft.rfft(louder[:, 0]))) * RATE / len(louder) == pytest.approx(70, abs=1)
    noise = np.random.default_rng(5).standard_normal((RATE, 2))
    assert engine.alike(noise, noise) == 1 and engine.alike(np.roll(noise, 2400, axis=0), noise) < .1 and engine.alike(noise * 0, noise) is None
    with pytest.raises(ValueError):
        engine.stem_notes([('기타', files[0][1])], 'rock')


def test_stem_mode_does_not_polish_twice():
    p, m = engine.resolve('pop', {}, [], stems=True)
    x = np.random.default_rng(1).standard_normal((RATE, 2)) * .1
    assert np.allclose(engine.polish(x, RATE, p, stems=True), x, atol=1e-9)
    assert not np.allclose(engine.polish(x, RATE, engine.resolve('pop', {}, [])[0]), x, atol=1e-3)


def test_album_marks_only_the_song_that_differs(tmp_path):
    songs = []
    for k, gain in enumerate((.2, .2, .05)):
        t = np.arange(8 * RATE) / RATE
        x = gain * (np.sin(2 * np.pi * 110 * t) + .5 * np.sin(2 * np.pi * 1500 * t)) * (1 + .3 * np.sin(2 * np.pi * .7 * t))
        sf.write(tmp_path / f'{k}.wav', np.column_stack([x, x]), RATE, subtype='PCM_24')
        songs.append(engine.signature(tmp_path / f'{k}.wav'))
    found = engine.album(songs, 0)
    assert found['anchor'] == 0 and [r['target'] is None for r in found['rows']] == [True, True, False]
    assert found['rows'][2]['target'] == pytest.approx(songs[0]['lufs'], abs=.01) and found['rows'][2]['d_lufs'] == pytest.approx(-12, abs=.2)
    assert found['rows'][2]['tilt'] == 0   # 작기만 하고 음색은 같다
    assert engine.album(songs)['anchor'] in (0, 1, 2)
    with pytest.raises(ValueError):
        engine.album(songs[:1])


def test_tilt_moves_low_and_high_apart():
    curve = np.array(engine.eq_curve(RATE, 'pop', {'m.tilt_db': .5}, [])) - np.array(engine.eq_curve(RATE, 'pop', {}, []))
    assert curve[20] < -.3 and curve[-10] > .3

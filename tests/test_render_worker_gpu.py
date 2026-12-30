"""그래픽카드 인코딩이 도중에 실패하면 작업 전체를 CPU로 다시 만든다(여러 곡은 그대로 이어 붙이므로 섞이면 깨진다)."""
import json
import os
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import numpy as np
import pytest
from PIL import Image
from PySide6.QtWidgets import QApplication
from scipy.io import wavfile

from studio import media, video
from webstudio import render_worker
from webstudio.video_profiles import VideoProfile, defaults

GPU, CPU = 'h264_nvenc', 'libx264'


@pytest.fixture
def job(tmp_path, monkeypatch):
    items = []
    for i, color in enumerate(('#803020', '#204080')):
        image, audio = tmp_path/f'{i}.png', tmp_path/f'{i}.wav'
        Image.new('RGB', (640, 360), color).save(image)
        wavfile.write(audio, 48000, (.2*np.sin(np.arange(48000)*.05)).astype(np.float32))
        profile = VideoProfile(**{**defaults('lyric_wide'), 'captions': False, 'resolution': 'hd'}).model_dump()
        items.append(dict(id=f'song{i}', name=f'곡 {i}', audio=str(audio), duration=1., srt='', profile=profile, cover=str(image),
                          background_image=str(image), lyric_background=None, legacy_settings={}, signature='s'))
    output = tmp_path/'out'/'lyric_wide.mp4'
    output.parent.mkdir()
    payload = dict(items=items, profile='lyric_wide', output=str(output), cancel_file=str(tmp_path/'cancel'),
                   progress_file=str(tmp_path/'progress.txt'), preview=False, playlist=True, loops=1, fade_seconds=.2, name='합치기')
    request = tmp_path/'job.json'
    request.write_text(json.dumps(payload), encoding='utf-8')
    monkeypatch.setattr(render_worker, 'QApplication', lambda args: QApplication.instance() or QApplication(args))
    monkeypatch.setattr(sys, 'argv', ['render_worker', str(request)])
    monkeypatch.setattr(video, 'nvenc_available', lambda: True)
    used, real = [], media.encode

    def encode(args, *rest, **options):
        """그래픽카드가 없는 PC에서도 도는 흉내: 첫 곡은 되고 그다음부터 실패한다."""
        args = [str(a) for a in args]
        codec = next((c for c in (GPU, CPU) if c in args), None)
        if codec:
            used.append(codec)
        if codec == GPU:
            if used.count(GPU) > 1:
                raise RuntimeError('OpenEncodeSessionEx failed: out of memory (10)')
            at = args.index(GPU)
            args[at:args.index('-color_range')] = [CPU, '-preset', 'ultrafast']
        return real(args, *rest, **options)
    monkeypatch.setattr(media, 'encode', encode)
    return output, used


def test_gpu_failure_midway_remakes_every_song_on_the_cpu(job):
    output, used = job
    render_worker.main()
    assert used == [GPU, GPU, CPU, CPU, CPU]   # 첫 곡 성공 · 둘째 곡 실패 → 두 곡과 전환 화면을 모두 CPU로
    assert media.duration(output) == pytest.approx(2.4, abs=.15)
    media.ffmpeg(['-xerror', '-i', str(output), '-f', 'null', '-'])   # 처음부터 끝까지 오류 없이 풀린다


def test_cancel_during_gpu_encoding_is_not_retried(job, monkeypatch):
    output, used = job

    def cancelled(args, *rest, **options):
        used.append(GPU)
        raise media.Cancelled()
    monkeypatch.setattr(media, 'encode', cancelled)
    with pytest.raises(media.Cancelled):
        render_worker.main()
    assert used == [GPU] and not output.exists()


def test_failure_on_the_cpu_is_reported_as_before(job, monkeypatch):
    output, used = job
    monkeypatch.setattr(video, 'nvenc_available', lambda: False)

    def broken(args, *rest, **options):
        used.append(CPU)
        raise RuntimeError('디스크가 가득 찼습니다')
    monkeypatch.setattr(media, 'encode', broken)
    with pytest.raises(RuntimeError, match='디스크'):
        render_worker.main()
    assert used == [CPU]


@pytest.mark.parametrize('free,usable', [(b'9000\r\n', True), (b'1500\r\n', False), (b'[N/A]\r\n', False), (b'', False), (None, False)])
def test_card_is_used_only_with_room_to_spare_and_a_picture_it_accepts(monkeypatch, free, usable):
    """AI 작업이 메모리를 채웠거나 그래픽카드가 없으면 CPU. 64x64로 물으면 요즘 그래픽카드도 거절해 늘 CPU로 만들었다."""
    asked = []

    def run(command, **options):
        if free is None:
            raise FileNotFoundError('nvidia-smi')
        return free
    monkeypatch.setattr(media, 'run', run)
    monkeypatch.setattr(media, 'ffmpeg', lambda args, **k: asked.append(' '.join(args)))
    video.nvenc_available.cache_clear()
    try:
        assert video.nvenc_available() is usable
        assert all('s=256x256' in a for a in asked) and bool(asked) is usable
    finally:
        video.nvenc_available.cache_clear()


def test_preview_picture_stays_on_the_cpu(tmp_path):
    image, audio = tmp_path/'i.png', tmp_path/'a.wav'
    Image.new('RGB', (64, 64)).save(image)
    wavfile.write(audio, 48000, np.zeros(48000, np.float32))
    item = dict(id='s', name='곡', audio=str(audio), duration=1., srt='', cover=str(image), background_image=str(image),
                lyric_background=None, legacy_settings={})
    options = {**defaults('lyric'), 'captions': False}
    app = QApplication.instance() or QApplication([])
    chosen = [render_worker.prepare(render_worker.Project(tmp_path/name), item, 'lyric', options, preview, 0, None)[1].encoder
              for name, preview in (('a', True), ('b', False))]
    assert chosen == ['cpu', 'auto']

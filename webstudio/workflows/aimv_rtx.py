"""AI 영상 SR 2단계: 1080p 다듬은 클립(1920x1088, 24fps)을 NVIDIA RTX Video Super Resolution으로 4K로 올리고
30fps로 맞춰 정확히 --frames 프레임만 남긴다. 작업실의 파이썬(nvidia-vfx, CUDA PyTorch)으로 이 PC에서 실행한다.

사용: aimv_rtx.py INPUT OUTPUT --size 3840x2160 --frames N --fps 30 --ffmpeg PATH
모드 HIGHBITRATE_ULTRA: 깨끗한 원본용, 새 디테일을 지어내지 않아 변형이 거의 없다.
"""
import argparse
import subprocess
import time

import av
import nvvfx
import torch

p = argparse.ArgumentParser()
p.add_argument('input')
p.add_argument('output')
p.add_argument('--size', default='3840x2160')
p.add_argument('--frames', type=int, required=True)
p.add_argument('--fps', type=int, default=30)
p.add_argument('--ffmpeg', default='ffmpeg')
p.add_argument('--quality', default='HIGHBITRATE_ULTRA')
a = p.parse_args()
W, H = (int(x) for x in a.size.split('x'))
# 1920x1088(LTX는 32의 배수) → 16:9로 가운데를 잘라 1920x1080 (세로 영상은 1088x1920 → 1080x1920)
CROP = (1080, 1920) if W > H else (1920, 1080)

t0 = time.time()
with av.open(a.input) as src:
    fps = src.streams.video[0].average_rate
    vf = f'fps={a.fps},trim=end_frame={a.frames},setpts=PTS-STARTPTS,setsar=1,format=yuv420p'
    enc = subprocess.Popen([a.ffmpeg, '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}',
                            '-r', str(fps), '-i', '-', '-vf', vf, '-frames:v', str(a.frames), '-an',
                            '-c:v', 'libx264', '-preset', 'medium', '-crf', '16', '-r', str(a.fps),
                            '-video_track_timescale', '30000', '-movflags', '+faststart', a.output], stdin=subprocess.PIPE)
    n = 0
    with torch.cuda.device(0), nvvfx.VideoSuperRes(quality=nvvfx.QualityLevel[a.quality], strength=1.0, device=0,
                                                   image_encoding=nvvfx.ImageEncoding.RGB8) as fx:
        fx.output_width, fx.output_height = W, H
        fx.load()
        for frame in src.decode(video=0):
            rgb = torch.from_numpy(frame.to_ndarray(format='rgb24'))
            h, w = rgb.shape[:2]
            ch, cw = min(h, CROP[0]), min(w, CROP[1])
            top, left = (h-ch)//2, (w-cw)//2
            x = rgb[top:top+ch, left:left+cw].cuda().float().div_(255).movedim(-1, 0).contiguous()
            out = torch.from_dlpack(fx.run(x).image).clone()
            try:
                enc.stdin.write(out.clamp(0, 1).mul(255).round().to(torch.uint8).movedim(0, -1).cpu().numpy().tobytes())
            except (BrokenPipeError, OSError):
                break   # ffmpeg가 필요한 프레임을 다 받고 먼저 끝남(정상)
            n += 1
    try:
        enc.stdin.close()
    except (BrokenPipeError, OSError):
        pass
    if enc.wait():
        raise SystemExit('ffmpeg 인코딩 실패')
print(f'{n} frames -> {a.output} in {time.time()-t0:.1f}s')

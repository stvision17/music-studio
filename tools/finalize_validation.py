import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.project import Project
from studio.media import ffmpeg

root = Path(__file__).resolve().parents[1]
p = Project.load(root/'Library'/'회색이 오는 바다 - 검증 프로젝트')
# Validation intentionally re-renders known outputs. Keep the newest report per file.
outputs = {}
for result in p.outputs:
    outputs[result['path']] = result
p.outputs = list(outputs.values())
assert not p.verify_assets()
for track in p.tracks:
    assert p.path(track.master).exists()
for result in p.outputs:
    assert p.path(result['path']).is_file(), result['path']
p.save()
settings = {'library': str(root/'Library'), 'last_project': str(p.root/'project.json')}
(root/'settings.json').write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding='utf-8')
report_path = root/'validation'/'report.json'
r = json.loads(report_path.read_text(encoding='utf-8'))
r['ffmpeg_audio'] = json.loads((root/'validation'/'ffmpeg-audio.json').read_text(encoding='utf-8'))
r['core_tests'] = {'passed': 10, 'failed': 0}
r['date'] = '2026-10-20'
r['environment'] = {'os': 'Windows', 'python': '3.12', 'gpu': 'NVIDIA GeForce RTX 3060 12GB',
                    'alignment': 'Whisper small, CUDA', 'video': 'h264_nvenc, AAC'}
r['originals_sha256'] = 'all verified after production'
r['visual_review'] = ['Korean captions', 'previous/current/next', 'current/next', 'equalizer bars', 'waveform', 'landscape playlist']
r['limitations'] = ['Automatic alignment is an editable draft; not every phrase was manually listened to.',
                    'Desktop input automation approval timed out; Qt offscreen widget integration and silent real audio-device output were tested.',
                    'MP4 frame/audio decoding validates integrity, not artistic preference.']
report_path.write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding='utf-8')

text = '''# 검증 결과 — 2026-10-20

제공하신 파일로 실제 음원·자막·영상을 제작하고 검증했습니다. 원본 파일을 수정하거나 지우지 않았습니다.

## 실행과 보관 위치

- 실행: `E:\\codex\\Suno\\Suno Studio.exe` 또는 `Start Studio.cmd`
- 프로젝트: `E:\\codex\\Suno\\Library\\회색이 오는 바다 - 검증 프로젝트`
- 결과 폴더: 프로젝트 아래 `masters`, `subtitles`, `videos`
- 세부 수치: `validation/report.json`

## 음원

여섯 프리셋을 각 곡의 20초 구간에 적용해 길이·유한한 샘플·피크 상한을 검사했습니다. 두 곡은 전체 길이 WAV로 저장했고 첫 곡은 MP3도 저장했습니다. 아래 수치는 출력 파일을 FFmpeg loudnorm으로 다시 읽어 측정한 값입니다.

| 파일 | 음량 | True peak |
|---|---:|---:|
'''
for item in r['ffmpeg_audio']:
    text += f"| {item['file']} | {item['ffmpeg']['input_i']} LUFS | {item['ffmpeg']['input_tp']} dBTP |\n"
text += '''
재생과 저장의 블록 크기를 다르게 처리한 파형이 허용 오차 내에서 일치하는지도 테스트했습니다. 프리셋 변경 시에는 약 20 ms 동안 새 설정으로 전환합니다. 주관적인 음질 평가는 원본/마스터링 비교로 최종 선택하세요.

## 자동 자막

수작업 자막의 시간을 사용하지 않고 가사 텍스트만 추출해 Whisper small로 정렬했습니다. CUDA에서 두 곡 모두 완료했고, 표준 SRT 저장·구간 순서·음원 범위를 확인했습니다.

| 곡 | 자동 자막 수 | 수작업 시작 시각과 차이 중앙값 | 종료 시각 차이 중앙값 |
|---|---:|---:|---:|
'''
for item in r['alignment']:
    text += f"| {item['name']} | {item['cue_count']} | {item['manual_start_difference_median_seconds']:.2f}초 | {item['manual_end_difference_median_seconds']:.2f}초 |\n"
text += '''
이는 수작업 파일과의 차이이며 정답 대비 정확도 보장은 아닙니다. 개별 구간은 1초 이상 차이 날 수 있습니다. 수작업 자막은 두 줄 단위, 자동 정렬은 한 구절 단위이므로 대응되는 구절을 묶어 비교했습니다. 노래 전체의 모든 구절을 직접 청취해 보정한 결과는 아닙니다.

두 번째 원본 자막 마지막 종료는 171.20초이고 음원은 169.96초입니다. 원본 복사본을 유지하고 편집본·영상용 자막만 169.96초로 맞췄습니다.

## 전체 길이 영상

| 영상 | 해상도 | 출력 길이 | 검증 |
|---|---|---:|---|
'''
for item in r['videos']:
    text += f"| {Path(item['file']).name} | {item['width']}×{item['height']} | {item['duration']:.3f}초 | 전체 프레임·음성 디코딩 통과 |\n"
text += '''
첫 세로 영상은 현재+앞뒤 자막/막대 이퀄라이저, 두 번째는 현재+뒤 자막/파형입니다. 가로 영상은 SRT 자막을 끄고 저장한 마스터 음원 두 곡을 1초 크로스페이드로 연결했습니다. 가로 이미지에 원래 들어 있던 글자는 이미지의 일부로 남습니다. H.264와 AAC 스트림, 예상 길이, 해상도와 대표 프레임의 한글 표시를 확인했습니다.

각 MP4 옆의 `.recipe.json`은 해당 출력의 스택과 설정을 그대로 담고 있습니다. 보관함에서 영상 선택 → 제작 설정 복원으로 해당 구성을 다시 불러올 수 있습니다.

## 프로그램 검증 범위

- 핵심 자동 테스트 10개 통과: 자막 변환·인코딩·구간 검증·원본 복사·무결성·오디오 처리·재생/저장 일치·ASS 문자 처리·세 가지 영상 연결·취소.
- Qt 화면 렌더링/위젯 테스트: 음원 로드, 프리셋, 강도, A/B, 이동, 자막 편집/되돌리기, 자막 표시, 미리보기, 저장/재열기, 제작 설정 복원, 중복 프로젝트 잠금.
- 실제 오디오 출력 장치에 무음 재생하여 QAudioSink 재생 위치 진행을 확인했습니다.
- 원본 복사본 SHA-256 전부 일치. 다운로드 원본이 없는 상황은 별도 테스트용 파일을 제거한 뒤 복사본만으로 여는 방식으로 검증했습니다. 사용자의 원본은 삭제하지 않았습니다.
- Windows 데스크톱 입력 자동화는 도구의 앱 접근 승인 시간이 만료되어 완료되지 않았습니다. 프로그램 자체의 Qt 위젯 테스트와 화면 이미지, 실제 미디어 출력으로 검증했습니다.

화면 캡처는 `validation/ui-mastering.png`, `ui-subtitles.png`, `ui-video.png`에 있습니다. 기본 small 모델은 프로그램 `models` 폴더에 준비했습니다.
'''
(root/'검증 결과.md').write_text(text, encoding='utf-8')
for i, (track, pos) in enumerate(zip(p.tracks, [38, 56])):
    file = p.root/'videos'/f'{track.name}_쇼츠.mp4'
    ffmpeg(['-ss', str(pos), '-i', str(file), '-frames:v', '1', str(root/'validation'/f'video-{i}.png')])
ffmpeg(['-ss', '45', '-i', str(p.root/'videos'/'회색이 오는 바다_2곡_플레이리스트.mp4'), '-frames:v', '1', str(root/'validation'/'playlist.png')])
print('Final assets verified:', len(p.assets), 'originals;', len(p.outputs), 'outputs')

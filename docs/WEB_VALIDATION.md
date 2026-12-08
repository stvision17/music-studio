# 웹 버전 검증 기록

검증일: 2026-11-16 (한국 시간)

- `tests/test_webstudio.py` + 기존 `test_lyrics_options.py`, `test_subtitle_workflow.py`: **14 passed**.
- 실제 FFmpeg 처리: 업로드·분석, 22.05 kHz 입력, 컷/EQ/공진/압축/스테레오/페이드, 48 kHz 미리듣기, WAV 24-bit, MP3 320 kbps.
- WAV/MP3 재디코딩 후 목표 LUFS ±0.05 및 True Peak ≤ −1 dBTP 확인.
- 1 kHz 공진 컷이 대상 대역을 실제로 10 dB 이상 감쇠하는지 검사.
- 실제 Deshimmer gentle 처리, 제거 성분 생성, 사용자 기준곡 Matchering 처리.
- 자막 없는 커버 영상, 한국어 SRT와 오디오 막대 시각화를 포함한 영상 제작 및 HTTP Range 재생 응답.
- 잘못된 파일 형식·호스트·출처·설정·경로 차단, 분석 취소 후 재시도, 기존 출력 버전 보존.
- Chrome 실제 운영 UI: 기존 보관함 가져오기 → 자동 추천 → 튜닝본 생성 → 마스터링 → MP3 생성 → 브라우저 재생·A/B 전환.
- 실음원 `Rendering Me (Japanese Ver.)`: 원본 −16.07 LUFS / −4.80 dBTP, WAV 완성본 −14.00 LUFS / −2.42 dBTP. 음원 길이 143.84초 유지.
- 390 px 모바일 폭에서 문서 가로 넘침 없음. 데스크톱 UI, 브라우저 콘솔 오류 없음 확인.
- ServerTray 상태: 한자 9091 / 습작 9090 / Suno 9092 모두 실행 중·자동 실행 켜짐. 기존 두 서버 worker PID 유지.
- Suno 중지·시작 및 배포 후 상태 재로드 확인. 기존 Windows 로그인 자동 시작 작업(ServerTray) 유지.

자동 가사 배치는 기존 로컬 Whisper/stable-ts 엔진을 연결했습니다. 전체 실제 곡의 정렬 품질을 이번 웹 검증에서 청취·교정하지는 않았습니다. 사용자별 장치·외부 네트워크 접근은 별도 확인이 필요합니다. 기존 프로젝트 가져오기는 활성 원본과 가사이며 모든 데스크톱 편집 이력을 자동 이관하지 않습니다.
# 2026-11-16 · hoon's music lab 2.0 추가 검증

- `tests/test_web_production.py` + `tests/test_webstudio.py`: **10 passed**. 실제 FFmpeg 출력으로 Deshimmer 단독 정리, 미러/고정 리릭 배경, 세로 FHD와 가로 HD, 쇼츠 구간, 반복 플레이리스트, 프로필 독립성, 저장 결과 유효성, 중복 없는 가져오기 및 동시 편집 보존을 검증했습니다.
- 기존 제작/영상/플레이리스트 자막/가사 설정/자막 워크플로 회귀 테스트: **27 passed**.
- 최종 미리보기와 완성 영상의 동일 시점 프레임을 픽셀 비교했습니다. 이전·다음 가사 문맥을 유지합니다.
- 실서버에서 기존 완성곡 **20곡**을 등록했습니다(19 신규 + 기존 1 보완). 데스크톱 마스터 원본과 복사본의 SHA-256 20개가 일치합니다. 커버 17곡, SRT 18곡. 없는 커버는 h 표시를 사용합니다.
- 홈페이지 20곡 모두 HTTP Range 오디오 재생 응답과 등록 커버 응답을 확인했습니다. Chrome에서 재생/일시정지/다음 곡/탐색/검색, 390px 모바일 레이아웃, 영상 설정 탭, 실제 미리보기, 파일 제작, 플레이리스트 순서 변경을 확인했습니다.
- 실제 곡 **오늘의 시작** 리릭 비디오를 끝까지 출력했습니다: 1920×1080, 137.566667초, 오디오 포함, 9,361,989 bytes. 작업실의 해당 곡 → 파일 제작 또는 작업 이력에서 다운로드할 수 있습니다.
- 배포 health `2.0.0`, 최종 활성 작업 0. 배포 폴더 운영 및 기존 ServerTray 등록 유지. 업데이트 전 코드·workspace JSON 백업: `backups\hoons-v2-20261116-102023`.
- 기계 판독 검증 기록: `validation/web-production-receipt.json`. 재검증: `.venv\Scripts\python.exe tools\validate_live_music.py`.
- 화면: `validation/hoons-music-home.jpg`, `validation/hoons-home-mobile.jpg`, `validation/hoons-lyric-studio.jpg`.


## 2026-11-16 · i2MV 및 이미지 편집

- `test_i2mv`, `test_lyric_editorial`, `test_web_production`, `test_video_parity`, `test_caption_width`, `test_titles_and_exports`, `test_visualizer_bands`: **72 passed**. 임시 데이터에서 실제 FFmpeg/HTTP 경로 사용.
- i2MV: 구간 비움의 이전 이미지 유지, 오래된 가사 revision 거부, 다른 곡 이미지 참조 거부, 정확한 장면 길이·페이드 색상·오디오 포함 MP4·Range 206 확인.
- 가로→세로 및 세로→가로 6배 줌의 시작/끝 영역을 실제 MP4 픽셀과 비교. FFmpeg zoompan 상한 초과 방지를 위해 이동 crop 후 줌 처리, RGB→BT.709 명시 변환.
- 커버: 원본 보존·새 파일 저장, 편집 도중 원본 교체 시 오래된 crop 요청 거부.
- 기존 20곡 × 4종 프로필 80개 검증. 기존 사용자 설치 폰트 보존, 서버 설치 폰트 목록 제공.
- Chrome: 홈페이지 다음 앨범 이동, 크롭 비율/확대/위치와 적용 이미지, i2MV의 36개 가사 슬롯, 제목/부제목 편집 및 시각화 두께/그림자 즉시 반영 확인. 파일 선택 자동화는 브라우저 확장의 로컬 파일 접근 권한 제한으로 완료하지 못했으며, 실제 이미지 업로드 및 출력은 격리 API 테스트로 확인.
- 기존 음원·곡의 커버를 변경하지 않는 6초 실음원 예제: `validation/i2mv/i2mv-demo.mp4`. 재현: `.venv\Scripts\python.exe -m tools.validate_i2mv`.
- 화면 기록: `validation/i2mv/cover-framing.png`, `validation/i2mv/style-controls.png`, `validation/i2mv/studio.png`.

## 2026-11-16 · i2MV 줌 떨림 수정

- 원인: 기존 crop/zoompan의 정수 픽셀 위치·영역 크기 양자화. 느린 줌/이동에서 입력 좌표가 계단식으로 바뀌며 확대 출력에서 떨림 발생. FFmpeg 공식 구현에서도 x/y/w/h가 int이며 원본 프레임 영역을 잘라 스케일합니다: https://ffmpeg.org/doxygen/trunk/vf__zoompan_8c_source.html
- 수정: Pillow resize의 float box + LANCZOS로 시작/끝 영역을 소수점 단위로 보간해 원본에서 각 프레임을 직접 샘플링. 중간 정수 crop/자동 정수 축소 단계 없이 RGB24 프레임을 FFmpeg로 스트리밍. 정지 장면은 동일 샘플러로 한 프레임만 생성하여 반복합니다. 브라우저의 선형 영역 보간과 시작/끝 경계는 유지합니다.
- 실제 H.264 90프레임의 흑백 표식 중심을 추적: 최대 프레임 간 이동 오차 줌 **2.673 → 0.120 px**, 팬 **7.832 → 0.141 px**. 진단 파일 `validation/zoom-smoothness/before.json`, `after.json` 및 각 MP4.
- `test_zoom_smoothness`, `test_i2mv`, `test_lyric_editorial`, `test_web_production`, `test_video_parity`, `test_caption_width`, `test_titles_and_exports`, `test_visualizer_bands`: **76 passed**. 정지/단일 프레임/첫·끝 영역/비율 역전 6배 확대/페이드·오디오 길이/중도 취소/인코더 오류를 포함.
- `motion_version=2`를 제작 서명에 반영하여 이전 엔진으로 만든 영상을 새 결과로 오인하지 않도록 했습니다.
- 실제 사용자 설정의 오늘의 시작을 전체 재제작: 1920×1080, 30 fps, 137.566667초, 오디오 포함. 설정 SHA-256 및 이전 MP4 SHA-256 보존 확인. 새 작업 fae353caccfa4eccb2fe5282f51540f5, 다운로드 Range 206 확인. 6초 클립 `validation/zoom-smoothness/corrected-zoom.mp4`, 배포/검증 기록 `validation/zoom-smoothness/release.json`.

## 2026-11-16 · 전체 원본 → 최종 영역 줌 인 정정

- 줌 인 시작은 전체 원본을 담는 contain viewport로 고정. 비율이 다른 경우 검정 여백을 포함하며 영상비율의 시작 viewport에서 지정한 최종 crop box로 크기를 줄여 확대합니다. 원본 리사이즈 없이 정수 padding만 한 번 추가하고 이전 부동소수점 LANCZOS 샘플러를 유지합니다.
- 최종 영역은 Scene framing_version=2로 통일하고 API GET/PUT/렌더/브라우저 미리보기가 같은 값을 사용합니다. 구형 start 확대와 같은 배율의 중앙 end가 자동 생성된 패턴은 편집한 start 위치를 최종으로 승계하며 원래 start/end를 legacy_framing에 보존합니다. 원본 작업 데이터는 보존하고 새 요청만 정규화합니다.
- 줌 인에서 시작 화면 조정 제거. 최종 영역 버튼, 전체 원본 0% / 최종 영역 100% 미리보기로 변경. 효과 없음의 정지 구도는 유지. 커버 없이 첫 이미지가 늦게 등록된 경우 앞 구간은 전체 이미지로 정지하여 줌 재시작을 방지합니다.
- `test_zoom_from_full` 포함 영상 회귀 **80 passed**. 실제 세로↔가로 영상의 첫 프레임 전체 원본·검정 여백과 마지막 최종 영역, 기존 박스 승계의 멱등성·명시 end 보존, 부드러운 중간 확대, 취소·길이·오디오 검증.
- Chrome: 실제 5번 장면에서 전체 원본 미리보기와 2.32배 / 가로71.9% / 세로39.2% 최종 박스, 100% 최종영역 확인. 화면 `validation/zoom-target/preview-start.png`, `preview-end.png`, `target-editor.png`.

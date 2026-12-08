# bitwize 팝업 안에서 듣기 — 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** bitwize 팝업 안에서 파형·전체 재생·원본/결과 전환, 서버가 고른 3초 구간 3곳의 원본→결과 비교 재생, 9대역 막대를 제공한다.

**Architecture:**
- 서버는 `bitwize` 작업 끝에 `webstudio/bitwize_listen.py`의 `listen_report()`로 구간과 대역 값을 계산해 `bitwize_candidate.listen`에 넣는다.
- 화면은 `static/bitwize.js`의 순수 함수로 플레이어 HTML을 만든다. `static/bitwize_player.js`가 팝업 안의 `<audio>` 두 개를 다룬다.
- 뒤 화면 플레이어의 bitwize 모드는 없앤다.

**Tech Stack:** numpy·scipy·soundfile(서버 `.venv`, 설치됨), FastAPI, 순수 JS 모듈, pytest, node.

**Spec:** `docs/superpowers/specs/2026-11-25-bitwize-mastering-design.md` 8절. 앞 절(5.x)은 맥락으로 읽는다.

## Global Constraints

- **사본과 테스트**
  - 개발과 테스트는 소스 사본(저장소)에서만 한다. 배포 사본은 마지막에 컨트롤러가 동기화한다.
  - git은 없다.
  - 테스트 실행: `cd /e/codex/Suno && .venv/Scripts/python.exe -m pytest <대상> -q -p no:cacheprovider`
- **바꾸지 않는 것**
  - 새 pip 패키지를 설치하지 않는다. 복사해 둔 bitwize 폴더(`tools/mastering/bitwize/0.104.1`)는 고치지 않는다.
  - 파일마다 원래 줄 끝을 유지한다. jobs.py, server.py, app.js, bitwize.js는 CRLF다.
- **구간 고르기 값**
  - 창 3초, 이동 1초
  - 대역 9개: (20,60) (60,120) (120,250) (250,500) (500,1000) (1000,2000) (2000,4000) (4000,8000) (8000,16000) Hz
  - 3곳, 서로 6초 이상 떨어져 있을 것
  - 원본 RMS가 곡 평균보다 20 dB 이상 작은 창은 제외한다.
- **화면 문구**
  - "듣기"
  - "구간 비교 (원본 3초 → 결과 3초)"
  - "세 구간 이어서 듣기"
  - 구간 이름표: "변화가 가장 큰 곳 · <대역> <±dB>"
  - "구간 정보는 다시 만들면 생깁니다"
  - 전환 이름: "원본(같은 음량)", "결과"
- **실데이터 보호:** 확인할 때 실제 곡에서 "통과"를 누르지 않는다.

## Review Focus

1. **팝업 다시 그리기:** 1.5초마다 새로 그려도 재생 중인 소리가 끊기면 안 된다. 플레이어 블록은 후보 `job_id`가 같으면 그대로 둔다. → Task 2 node 테스트 `player block key`, 브라우저 확인
2. **닫기·다시 하기·취소·통과·분석:** 팝업 오디오가 멈추고 `src`가 비어야 한다. 소리가 남거나 파일 잠금이 남으면 안 된다. → Task 2 `stopPopupAudio` 호출 지점, 브라우저 확인
3. **짧은 곡(10초 미만)이나 대부분 무음인 곡:** 구간이 0~2개여도 오류 없이 있는 만큼만 보여야 한다. → Task 1 `test_listen_report_short_and_silent`
4. **`listen`이 없는 이전 후보:** 플레이어만 나오고 안내 문구가 보여야 한다. → Task 2 node 테스트
5. **구간 재생 중 사용자가 다른 버튼을 누를 때**(전체 재생, 다른 구간): 이전 순서는 취소되고 새 것만 재생되어야 한다. → Task 2 `bitwize_player.js`의 순서 토큰, 브라우저 확인

---

### Task 1: 서버 — 구간과 대역 계산

**Files:**
- Create: `webstudio/bitwize_listen.py`
- Modify: `webstudio/jobs.py` (`render_bitwize`에서 후보를 만든 뒤)
- Test: `tests/test_bitwize.py`

**Interfaces:**
- Produces:
  - `BANDS: list[tuple[int,int]]`
  - `listen_report(original: Path, result: Path) -> dict`
  - 반환 모양:
    - `{'bands': [[lo,hi],...]}`
    - `'whole': {'original': [dB×9], 'result': [dB×9]}`
    - `'passages': [{'start': float, 'band': [lo,hi], 'delta': float, 'original': [dB×9], 'result': [dB×9]}]`: 0~3개, `|delta|`가 큰 순서
  - dB는 해당 창 RMS 기준의 대역 RMS를 소수 1자리로 반올림한 값이다.
  - 곡 레코드: `bitwize_candidate.listen`(위 dict 또는 None)

- [ ] **Step 1: 실패하는 테스트 쓰기**
```python
def test_listen_report_finds_boosted_region(tmp_path):
    # 48 kHz 30초 노이즈+톤. 결과는 14~17초 구간만 4–8 kHz를 +6 dB 올린 것
    r = listen_report(orig_wav, result_wav)
    p = r['passages']
    assert 1 <= len(p) <= 3 and abs(p[0]['start'] - 14) <= 1 and p[0]['band'] == [4000, 8000] and p[0]['delta'] > 3
    assert all(abs(a['start'] - b['start']) >= 6 for a in p for b in p if a is not b)
    assert len(r['whole']['original']) == 9 == len(r['bands'])

def test_listen_report_short_and_silent(tmp_path):
    # 2초 파일 → passages == [] ; 30초 중 25초 무음 → 무음 창은 고르지 않음
    ...

def test_bitwize_job_stores_listen(client, song, fake_engine):
    # bitwize 작업 후 bitwize_candidate['listen']['passages'] 키가 있다(가짜 엔진이라 변화 0 → 빈 목록도 허용)
    ...
```

- [ ] **Step 2: 실행해서 실패 확인** — 기대: `ImportError`

- [ ] **Step 3: `bitwize_listen.py` 구현**
  - mono = (L+R)/2. soundfile로 읽고, 길이는 두 파일 중 짧은 쪽에 맞춘다.
  - 대역 필터는 scipy `butter(4, …, 'band', output='sos')` + `sosfilt`로 파일당 한 번만 걸고, 창마다 RMS를 구한다.
  - 창 점수는 `max_b |result_b − original_b|`이고, 그 대역과 부호 있는 차이를 `band`, `delta`로 둔다.
  - 점수가 큰 순서대로 고르되, 이미 고른 것과 6초 안이면 건너뛴다.
  - 원본 창 RMS가 곡 전체 RMS보다 20 dB 이상 작으면 제외한다.
  - 파일 길이가 3초 미만이면 `passages=[]`이다.

- [ ] **Step 4: `jobs.render_bitwize`에 연결**
  - `candidate-original.wav`와 `candidate.wav`를 만든 뒤, qc 전에 `progress(job_id,.92,'비교 구간 고르는 중')`과 함께 `listen_report`를 부른다.
  - 결과는 `candidate['listen']`에 넣는다.
  - 예외가 나면 `listen=None`으로 두고 작업은 계속한다. 구간 정보는 덤이기 때문이다.
  - `bitwize_analyze` 작업에서는 `listen=None`이다.

- [ ] **Step 5: 실행해서 통과 확인** — `tests/test_bitwize.py`

---

### Task 2: 화면 — 팝업 안 플레이어

**Files:**
- Create: `webstudio/static/bitwize_player.js`
- Modify:
  - `webstudio/static/bitwize.js` (`bitwizeDialog`에 플레이어 블록 `data-bw="player"`, 대역 막대 `data-bw="bands"`)
  - `webstudio/static/app.js` (액션 연결, 다시 그릴 때 player 블록 예외, 멈춤 호출)
  - `webstudio/static/player.js` (bitwize 모드 제거)
  - `webstudio/static/studio.css`
- Test: `tests/js/bitwize_dialog.test.mjs`

**Interfaces:**
- Consumes:
  - `bitwize_candidate.listen` (Task 1)
  - `t.analysis.waveform` (원본 파형 배열, 0~1)
  - media URL `/api/tracks/{id}/media/bitwize_original`, `/media/bitwize_candidate`
  - `V.media(track, kind)` 또는 player.js의 URL 규칙
- Produces:
  - `bitwize.js`: `playerBlock(t) -> string`. `data-bw="player"`이고 `data-player-key="<candidate.job_id>"` 속성이 붙는다. 파형 `<canvas data-bw-wave>`, `▶/Ⅱ`, 시간, 원본·결과 전환, 구간 목록, "세 구간 이어서 듣기"를 담는다.
  - `bitwize.js`: `bandBars(listen, which) -> string`. `which`는 `'whole'` 또는 구간 번호이고, `data-bw="bands"`다.
  - `bitwize_player.js`:
    - `attach(root, {originalUrl, resultUrl, duration})`
    - `toggle()`, `seek(sec)`, `use('original'|'result')`
    - `playPassage(start)`: 원본 3초 → 결과 3초
    - `playPassages(starts)`: 연속 재생
    - `stop()`: pause, `src=''`, `load()`
    - `onTick(cb)`: 화면 갱신
  - 순서 재생에는 토큰을 둔다. 새 명령이 오면 이전 순서를 취소한다.

- [ ] **Step 1: node 테스트 확장 (`tests/js/bitwize_dialog.test.mjs`)**
  - 후보에 `listen`(구간 3개)이 있으면:
    - `playerBlock`에 `data-player-key`가 후보 `job_id`와 같게 붙는다.
    - 구간 이름표 3개가 "변화가 가장 큰 곳 · 4–8 kHz +6.0 dB" 형식이다.
    - "세 구간 이어서 듣기"가 있다.
  - `listen`이 없으면 "구간 정보는 다시 만들면 생깁니다"가 나오고, 플레이어(▶)는 있다.
  - `bandBars(listen,'whole')`에 막대 18개가 있다(원본 9 + 결과 9).
  - 문구 안의 값이 escape된다.
- [ ] **Step 2: 실행해서 실패 확인** — `node tests/js/bitwize_dialog.test.mjs`
- [ ] **Step 3: `bitwize.js`·`bitwize_player.js` 구현**
  - **전환:** 두 `<audio>` 중 하나만 소리를 낸다. 전환할 때 다른 쪽을 같은 `currentTime`으로 맞추고 play/pause를 넘긴다.
  - **구간 재생:** 시작 전에 두 오디오를 `start`로 맞춘다(`seeked`를 기다림). 원본을 재생하고 `setInterval(…,50)`으로 `currentTime >= start+3`을 확인한 뒤 결과로 넘긴다.
  - 파형은 canvas에 그리고, 클릭한 x 위치를 비율로 바꿔 `seek`한다. 구간 위치는 파형 위에 번호를 표시한다.
- [ ] **Step 4: `app.js` 연결**
  - **다시 그리기:** `refreshBitwizeDialog`의 부분 갱신에서, `data-bw="player"` 블록은 새 블록의 `data-player-key`가 같으면 바꾸지 않는다. 예외 처리 방식은 `style` 블록과 같다.
  - **멈춤:** `stop()`을 다음 지점에서 부른다.
    - 팝업 `close` 이벤트(Esc 포함)
    - `bitwize-run`, `bitwize-analyze`, `bitwize-discard`, `bitwize-accept` 전
    - 플레이어 key가 바뀔 때
  - 팝업 재생이 시작되면 뒤 화면 `$('audio').pause()`를 부른다.
  - 기존 `bitwize-listen` 액션과 `releaseBitwizePlayer`는 팝업 플레이어용으로 바꾸거나 없앤다.
- [ ] **Step 5: `player.js` 정리** — `MODE_NAMES`, applyGain, `mediaFile`에서 `bitwize_original`·`bitwize_candidate`를 뺀다. 다른 모드는 그대로 둔다.
- [ ] **Step 6: 확인**
  - `node --check`(바꾼 JS 전부), `node tests/js/bitwize_dialog.test.mjs`
  - `.venv/Scripts/python.exe -m pytest tests/test_bitwize.py tests/test_web_production.py tests/test_webstudio.py -q -p no:cacheprovider`

---

### Task 3 (컨트롤러): 배포와 브라우저 확인

- [ ] 전체 테스트를 돌린다(백그라운드).
- [ ] 바꾸기 전 배포 파일을 `backups\before-bitwize-listen-20261125`에 백업한다.
- [ ] 진행 중인 작업이 없는지 확인한다 → 서버 파일을 복사하고 재시작한다 → health를 본다 → 정적 파일을 복사하고 `app.js`·`studio.css`의 `?v=`를 올린다.
- [ ] "01. A Seat by the Window"로 새 후보를 만들고 다음을 확인한다. 통과는 누르지 않는다.
  - 파형 클릭으로 이동
  - 원본/결과 전환 시 위치 유지
  - 구간 1개 재생(6초)과 세 구간 연속 재생
  - 재생 중 다시 그려도 소리가 끊기지 않음
  - Esc로 닫으면 소리가 멈춤
  - 대역 막대가 전체/구간으로 바뀜
  - 좁은 화면, 콘솔 오류 0
- [ ] 확인용으로 만든 후보는 "취소"로 지운다.

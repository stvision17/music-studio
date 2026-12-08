# bitwize로 한 번에 완성 — 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 사운드 튜닝 화면의 팝업에서 스타일 문구 → 장르 → bitwize 다듬기·마스터링 → 청취 → 통과까지 처리하고, 통과하면 그 결과를 곡의 완성본으로 확정한다.

**Architecture:**
- bitwize-music 0.104.1의 `tools/`(mastering·mixing·shared)를 고치지 않고 프로젝트에 복사한다.
- 서버는 이를 별도 프로세스(`webstudio.bitwize_worker`)로 실행한다.
- 작업 큐에 `bitwize_analyze`와 `bitwize` 종류를 추가한다. 결과는 곡의 `bitwize_candidate`에만 저장하고, 수락 API가 이를 `master`로 옮긴다.

**Tech Stack:** FastAPI + pydantic(`webstudio/`), 순수 JS 모듈(`webstudio/static/`), pytest, ffmpeg, bitwize 스크립트(numpy, scipy, pyloudnorm, soundfile, yaml).

**Spec:** `docs/superpowers/specs/2026-11-25-bitwize-mastering-design.md` (구현 전에 함께 읽는다)

## Global Constraints

- **사본과 테스트**
  - 소스 사본(저장소)과 배포 사본 두 사본은 같아야 한다.
  - 테스트와 개발은 codex 쪽에서 하고, 끝난 파일을 배포 사본에 복사한다.
  - git 저장소가 아니다. 커밋 대신 각 작업 끝에 "두 사본 동기화"를 한다.
  - 테스트 실행: `cd /e/codex/Suno && .venv/Scripts/python.exe -m pytest <대상> -q -p no:cacheprovider`
  - 전체 실행은 약 8분 걸린다. 백그라운드로 돌리고 결과는 파일로 받는다.
- **설치와 연결**
  - 유료 기능과 외부 연결은 쓰지 않는다. Claude CLI도 쓰지 않는다.
  - 설치는 프로젝트 범위에서만 한다. 새 pip 패키지는 설치하지 않는다(`noisereduce`는 설치하지 않는다).
- **bitwize 복사본**
  - 위치: `tools/mastering/bitwize/0.104.1/`
  - 버전 상수: `BITWIZE_VERSION = '0.104.1'`
  - 복사 원본: bitwize-music 플러그인 0.104.1 설치 폴더
  - 복사본 안의 파일은 고치지 않는다.
- **하위 프로세스 환경:** `HOME`과 `USERPROFILE`을 작업 폴더의 `home/`(빈 폴더)으로 지정하고, `PYTHONPATH`를 복사본 버전 폴더로 지정한다.
- **완성본 형식:** 48 kHz / 24-bit WAV(`pcm_s24le`). 기존 `studio.loudness.match_loudness`로 마무리한다.
- **화면 문구:** 버튼 "bitwize로 한 번에 완성", 팝업 제목 "bitwize로 한 번에 완성", 수락 버튼 "통과 · 완성본으로 저장", 그 외 "다시 하기", "취소", "분석", "튜닝 및 마스터링".
- **배포 순서:** 서버를 재시작한 다음 `?v=`를 올린다. 모델에 `extra='forbid'`가 걸려 있어서, 순서가 반대면 새 칸을 옛 서버가 거절한다.
  - 재시작 전에는 `/api/workspace`의 jobs에 진행 중인 작업이 없는지 확인한다.
- **실데이터 보호:** 확인 작업 중에 실제 곡에서 "통과"를 누르지 않는다. 통과는 사용자가 직접 누른다.
- **스펙과 달라진 점 하나:** bitwize 완성본 지문의 "원본 파일 해시"는 `track['source']` 경로 문자열로 대신한다. 화면을 그릴 때마다 27 MB 파일을 해시하지 않기 위해서다. 원본을 다시 올리면 경로가 바뀌므로 ↻ 동작은 같다.

## Review Focus

1. **팝업을 연 채로 다른 곡을 선택한 경우:** 팝업은 그 곡이 아니라 팝업을 연 곡의 후보만 보여 줘야 한다. 수락 요청에도 그 곡의 id가 가야 한다. → Task 5 브라우저 확인 항목
2. **후보를 만든 뒤 원본이 교체된 경우:** 수락하면 다른 원본의 결과가 완성본이 된다. 수락할 때 `candidate.source != track.source`이면 거절해야 한다. → Task 4 `test_accept_rejects_stale_source`
3. **스타일 문구가 비었거나 장르가 하나도 안 걸리는 경우:** `pop`과 "찾지 못함" 표시가 나와야 하고, 작업은 정상으로 돌아야 한다. → Task 1 `test_pick_genre_empty_falls_back_to_pop`
4. **bitwize 스크립트가 실패한 경우**(손상된 WAV, 0초 파일 등): 작업은 실패로 끝나고, 사람이 읽을 수 있는 오류를 보여 주고, 기존 후보와 완성본은 그대로여야 한다. → Task 3 `test_failed_job_keeps_previous_candidate`
5. **후보가 있는 상태에서 우리 방식으로 다시 완성한 경우:** 후보는 사라지고, 화면에는 일반 완성본으로 보여야 한다. → Task 3 `test_regular_master_clears_candidate_and_engine`

---

## 파일 구조

| 파일 | 역할 |
|---|---|
| `tools/mastering/bitwize/0.104.1/` (생성) | bitwize `tools/{mastering,mixing,shared}` + `tools/__init__.py` + `LICENSE` + `SOURCE.txt`. `venv`와 `__pycache__`는 제외한다. |
| `webstudio/bitwize_genre.py` (생성) | 스타일 문구 → 장르 (순수 함수) |
| `webstudio/bitwize_engine.py` (생성) | `missing()`, 하위 프로세스 실행, 지문 |
| `webstudio/bitwize_worker.py` (생성) | 하위 프로세스 본체: 분석 / 다듬기 / 마스터링 / 검사 |
| `webstudio/jobs.py` (수정) | `bitwize_analyze`·`bitwize` 실행, 후보 저장, 일반 마스터 완료 시 후보 정리 |
| `webstudio/server.py` (수정) | `JobRequest` 확장, 수락·취소 API, 장르 목록 API |
| `webstudio/dsp.py` (수정) | `signature()`가 bitwize 완성본을 구분 |
| `webstudio/static/bitwize.js` (생성) | 팝업 HTML (순수 함수) |
| `webstudio/static/app.js`, `views.js`, `studio.css`, `index.html` (수정) | 버튼, 팝업 연결, 마스터링 단계 표시, 버전 |
| `tests/test_bitwize.py` (생성, codex) | 이 기능의 테스트 전부 |

---

### Task 1: bitwize 복사본과 장르 고르기

**Files:**
- Create: `tools/mastering/bitwize/0.104.1/**`, `webstudio/bitwize_genre.py`
- Test: `tests/test_bitwize.py`

**Interfaces:**
- Produces:
  - `BITWIZE_ROOT: Path` (`ROOT/'tools'/'mastering'/'bitwize'/'0.104.1'`, 환경변수 `SUNO_MASTERING_TOOLS`를 따른다)
  - `genres() -> list[str]`: `genre-presets.yaml`의 `genres:` 키, 파일 순서 그대로
  - `pick_genre(style: str) -> dict`: 결과는 `{'genre': str, 'found': list[str], 'fallback': bool}`
  - `click_ratio(genre) -> float`: 프리셋 값이 없으면 6.0

- [ ] **Step 1: 복사본 만들기**
  - 원본 `0.104.1/tools/`에서 `mastering/`, `mixing/`, `shared/`, `__init__.py`를 복사한다. `venv/`와 `__pycache__/`는 뺀다.
  - `0.104.1/LICENSE`를 복사한다.
  - `SOURCE.txt`에 "bitwize-music 0.104.1, CC0, 수정 없음, 복사일 2026-11-25"를 적는다.
  - 확인: `diff -rq <원본>/tools/mastering <복사본>/tools/mastering`에서 `__pycache__` 말고는 차이가 없어야 한다.

- [ ] **Step 2: 실패하는 테스트 쓰기**
```python
from webstudio.bitwize_genre import pick_genre, genres

def test_pick_genre_manners_style_prefers_trap():
    style = 'K-pop trap-pop, glossy modern production ... heavy 808 bass, snappy claps'
    r = pick_genre(style)
    assert r['genre'] == 'trap' and {'k-pop', 'trap', 'pop'} <= set(r['found']) and not r['fallback']

def test_pick_genre_longest_name_wins():
    assert pick_genre('smooth trap-soul ballad')['genre'] == 'trap-soul'

def test_pick_genre_normalizes_spelling():
    assert pick_genre('KPOP dance')['genre'] == 'k-pop' == pick_genre('k pop dance')['genre']

def test_pick_genre_broad_genre_loses():
    assert pick_genre('pop, city-pop groove')['genre'] == 'city-pop'

def test_pick_genre_empty_falls_back_to_pop():
    assert pick_genre('') == {'genre': 'pop', 'found': [], 'fallback': True}
    assert pick_genre('warm strings, slow tempo')['fallback'] is True

def test_genre_list_matches_vendored_presets():
    assert len(genres()) >= 400 and 'trap' in genres()
```

- [ ] **Step 3: 실행해서 실패 확인**
  - 실행: `.venv/Scripts/python.exe -m pytest tests/test_bitwize.py -q -p no:cacheprovider`
  - 기대: `ModuleNotFoundError: webstudio.bitwize_genre`

- [ ] **Step 4: `webstudio/bitwize_genre.py` 구현**
  - **정규화:** 소문자로 바꾸고 `[-_\s]`를 지운다. 장르 이름도 같은 방식으로 정규화해 비교한다.
  - **경계:** 정규화 전 문구에서 단어 경계(앞뒤가 영숫자가 아님)로 찾는다. 그래야 "pop"이 "popular"에 걸리지 않는다.
  - **고르기 규칙** (스펙 5.5):
    1. 걸린 이름이 다른 걸린 이름을 포함하면 짧은 쪽을 버린다.
    2. `BROAD = {'pop','rock','electronic','hip-hop','hiphop','rnb','jazz','folk','metal','punk','country'}`는 다른 장르가 남아 있으면 버린다.
    3. 남은 것 중 `click_ratio`가 가장 높은 장르를 고른다. 같으면 문구에서 먼저 나온 것.
  - `found`는 문구에 나온 순서로, 버린 것까지 모두 담는다.
  - yaml은 한 번만 읽는다(`functools.cache`).

- [ ] **Step 5: 실행해서 통과 확인** (같은 명령, 6개 통과)

- [ ] **Step 6: 두 사본 동기화** — 복사본 폴더, `bitwize_genre.py`, `tests/test_bitwize.py`

---

### Task 2: 실행 엔진과 하위 프로세스

**Files:**
- Create: `webstudio/bitwize_engine.py`, `webstudio/bitwize_worker.py`
- Test: `tests/test_bitwize.py`

**Interfaces:**
- Consumes: `BITWIZE_ROOT` (Task 1)
- Produces:
  - `BITWIZE_VERSION = '0.104.1'`
  - `missing() -> str | None`: 복사본의 `tools/mastering/master_tracks.py`가 없으면 `'bitwize 마스터링 파일이 없습니다: <경로>'`
  - `analyze(source: Path, genre: str, work: Path, cancel=None) -> dict`: `{'lufs','true_peak_db','issues': list[str],'click_count': int,'qc': {check: status}, 'verdict': str}`
  - `process(source: Path, genre: str, target: float, work: Path, cancel=None, progress=lambda p, msg: None) -> Path`: bitwize 마스터 WAV 경로. 아직 48k 마무리 전이다.
  - `qc(path: Path, genre: str, work: Path, cancel=None) -> dict`: `analyze`와 같은 모양
  - `signature(genre: str, target: float, source: str) -> str`: `sha256(json [ 'bitwize', BITWIZE_VERSION, genre, round(target,1), source ])[:16]`

- [ ] **Step 1: 실패하는 테스트 쓰기**
  - fixture `tone(tmp_path)`: 48 kHz 스테레오 6초, 220 Hz 사인 + 2 kHz 사인 + 2초 지점 클릭 하나, -18 dBFS
```python
def test_missing_reports_path(monkeypatch, tmp_path):
    monkeypatch.setattr(bitwize_engine, 'BITWIZE_ROOT', tmp_path/'none')
    assert 'master_tracks.py' in bitwize_engine.missing()

def test_process_masters_to_target_and_ignores_user_profile(tone, tmp_path, monkeypatch):
    profile = tmp_path/'fakehome'/'.bitwize-music'; profile.mkdir(parents=True)
    (profile/'config.yaml').write_text('this: [is broken yaml')     # 읽히면 실패해야 한다
    monkeypatch.setenv('USERPROFILE', str(tmp_path/'fakehome')); monkeypatch.setenv('HOME', str(tmp_path/'fakehome'))
    out = bitwize_engine.process(tone, 'trap', -14., tmp_path/'work')
    assert out.is_file() and abs(measure(decode(out))['lufs'] + 14) < 1.0

def test_analyze_uses_genre_thresholds(tone, tmp_path):
    a = bitwize_engine.analyze(tone, 'trap', tmp_path/'w1')
    assert set(a) >= {'lufs','true_peak_db','issues','click_count','qc','verdict'}

def test_signature_changes_with_genre_target_source():
    s = bitwize_engine.signature('trap', -14, 'a.wav')
    assert s != bitwize_engine.signature('k-pop', -14, 'a.wav') != bitwize_engine.signature('trap', -14, 'b.wav')
    assert s != bitwize_engine.signature('trap', -12, 'a.wav')
```

- [ ] **Step 2: 실행해서 실패 확인** — 기대: `ImportError: bitwize_engine`

- [ ] **Step 3: `bitwize_worker.py` 구현**
  - 실행 형태: `python -m webstudio.bitwize_worker <job.json>`
  - job.json: `{'action': 'analyze'|'process'|'qc', 'input', 'genre', 'target', 'work'}`. 결과는 `work/result.json`에 쓴다.
  - **analyze / qc:** 서버 핸들러를 거치지 않는다. `tools.mixing.mix_tracks`의 분석기(`analyze_mix_issues`가 쓰는 핵심 함수), `tools.mastering.analyze_tracks.analyze_track`, `tools.mastering.qc_tracks.qc_track(genre=)`를 직접 부른다.
  - **process:**
    1. 입력을 `work/in/`에 복사한다.
    2. `python -m tools.mixing.mix_tracks work/in --full-mix --genre G --output-dir <work/polished>`를 실행한다.
    3. 다듬은 WAV 하나를 `python tools/mastering/master_tracks.py <폴더> --genre G --target-lufs T --output-dir <work/mastered>`로 마스터링한다.
    4. `result.json`에 `{'output': 경로}`를 쓴다.
  - 0.104.1 CLI가 위 인자를 받지 않으면, 같은 모듈의 공개 함수를 부르는 방식으로 바꿔도 된다. 단, 복사본은 고치지 않는다.

- [ ] **Step 4: `bitwize_engine.py` 구현**
  - `studio.media.run([sys.executable, '-m', 'webstudio.bitwize_worker', job], cancel=cancel, cwd=ROOT, env=...)`으로 실행한다. 지금 Deshimmer가 `studio.repair_worker`를 부르는 방식과 같다. `media.run`이 `env`를 받지 않으면 `env` 인자를 추가한다.
  - env는 `os.environ`을 복사한 뒤 다음을 바꾼다.
    - `HOME`, `USERPROFILE`: `work/'home'` (만든다)
    - `PYTHONPATH`: `BITWIZE_ROOT` + `os.pathsep` + `ROOT`
  - `pythonw.exe`이면 `python.exe`로 바꾼다(`finishing.py`와 같다).
  - 시작할 때 `missing()`이 값을 돌려주면 `RuntimeError(이유)`를 낸다.

- [ ] **Step 5: 실행해서 통과 확인** (4개 통과. `process`는 수십 초 걸릴 수 있다)

- [ ] **Step 6: 두 사본 동기화**

---

### Task 3: 작업 큐 — 분석, 처리, 후보

**Files:**
- Modify: `webstudio/jobs.py` (`execute`의 kind 분기, `render_audio` 끝부분)
- Modify: `webstudio/server.py:275-302` (`JobRequest`, `start_job`)
- Test: `tests/test_bitwize.py`

**Interfaces:**
- Consumes: `bitwize_engine.analyze/process/qc/signature`, `pick_genre`, `studio.loudness.match_loudness`
- Produces (곡 레코드 칸):
  - `style_prompt: str`
  - `bitwize_candidate: {'source': str, 'genre': str, 'target': float, 'style_prompt': str, 'analysis': dict|None, 'file': str|None, 'listen_original': str|None, 'report': dict|None, 'qc': dict|None, 'job_id': str}`
- `JobRequest`에 추가하는 칸:
  - `kind`에 `'bitwize_analyze'`, `'bitwize'`를 추가한다.
  - `genre: str | None = Field(None, max_length=40)` (복사본 `genres()`에 없으면 400)
  - `target: float | None = Field(None, ge=-24, le=-9)` (없으면 장르 프리셋의 `target_lufs`, 그것도 없으면 -14)
  - `style_prompt: str = Field('', max_length=2000)`

- [ ] **Step 1: 실패하는 테스트 쓰기**
  - `client` fixture는 `test_webstudio`에서 가져온다. `bitwize_engine.analyze`, `process`, `qc`는 monkeypatch로 빠른 가짜로 바꾼다. 가짜 `process`는 입력을 그대로 복사해 돌려준다.
  - 곡은 기존 테스트 방식대로 짧은 WAV를 올려 만든다.
```python
def test_bitwize_job_writes_candidate_not_master(client, song, fake_engine):
    before = store.track(song)['master']
    job = client.post(f'/api/tracks/{song}/jobs', json={'kind':'bitwize','genre':'trap','style_prompt':'K-pop trap'}).json()
    wait(client, job['id'])
    t = store.track(song)
    assert t['master'] == before and t['style_prompt'] == 'K-pop trap'
    c = t['bitwize_candidate']
    assert c['genre'] == 'trap' and c['target'] == -14.0 and c['source'] == t['source']
    assert store.path(c['file']).is_file() and store.path(c['listen_original']).is_file()
    assert c['report']['after']['sample_rate'] == 48000 and c['qc']['verdict']

def test_bitwize_analyze_only_fills_analysis(client, song, fake_engine): ...
    # c['analysis'] 있음, c['file'] is None

def test_unknown_genre_rejected(client, song):
    assert client.post(f'/api/tracks/{song}/jobs', json={'kind':'bitwize','genre':'nope'}).status_code == 400

def test_new_candidate_deletes_previous_candidate_folder(client, song, fake_engine): ...
    # 두 번 실행 → 첫 후보의 renders/<job> 폴더 없음

def test_failed_job_keeps_previous_candidate(client, song, fake_engine, monkeypatch): ...
    # 두 번째 process가 RuntimeError → job status 'failed', bitwize_candidate는 첫 결과 그대로

def test_regular_master_clears_candidate_and_engine(client, song, fake_engine): ...
    # bitwize 후보 → 일반 'master' 작업 → bitwize_candidate is None, master_engine is None
```

- [ ] **Step 2: 실행해서 실패 확인** — 기대: `kind` 검증에서 422

- [ ] **Step 3: 구현**
  - **`start_job`:** `bitwize*` 종류는 `genre`, `target`, `style_prompt`만 옵션으로 넘긴다. 장르 검증은 `start_job`에서 한다(`ValueError` → 400; 기존 오류 처리 경로를 따른다).
  - **`execute`:** 기존 `elif` 사슬에 `kind in ('bitwize_analyze','bitwize')` 분기를 추가하고, 본문은 새 함수 `render_bitwize(job_id, track, kind, options, work, cancel)`에 둔다.
    - 원본은 `store.path(track['source'])`다. 정리본은 쓰지 않는다.
    - `bitwize` 처리 순서와 진행률:
      1. 분석이 없으면 분석 (0.05)
      2. `process` (0.15~0.7)
      3. `match_loudness(process결과, work/'candidate.wav', target, codec=['-c:a','pcm_s24le'])` (0.7~0.85)
      4. `match_loudness(원본, work/'candidate-original.wav', target, codec=['-c:a','pcm_s24le'])` (0.85~0.92)
      5. `qc(candidate.wav)` (0.92~0.98)
    - 진행 문구 예: '원본 분석 중', '다듬는 중 (bitwize polish)', '마스터링 중 (bitwize)', '최종 음량 맞춤', '같은 음량 청취본 만드는 중', '검사 중'
    - 성공하면 `bitwize_candidate`를 통째로 바꾼다. 그 다음 이전 후보의 `renders/<job_id>`를 지운다. 단, 그 경로가 현재 `master`의 폴더이면 지우지 않는다.
    - 실패하면 곡 레코드를 건드리지 않는다.
  - **`render_audio` 끝의 `store.update(...)`:** `master_engine=None`, `bitwize_settings=None`, `bitwize_candidate=None`을 추가한다. 이전 후보 폴더도 같은 규칙으로 지운다.

- [ ] **Step 4: 실행해서 통과 확인** — `tests/test_bitwize.py`와 `tests/test_webstudio.py`

- [ ] **Step 5: 두 사본 동기화**

---

### Task 4: 수락·취소 API와 ↻ 판단

**Files:**
- Modify: `webstudio/server.py` (새 경로 3개), `webstudio/dsp.py:64-73` (`signature`)
- Test: `tests/test_bitwize.py`

**Interfaces:**
- Consumes: `bitwize_candidate` (Task 3), `bitwize_engine.signature`, `jobs.add_output`
- Produces:
  - `POST /api/tracks/{track_id}/bitwize/accept` → `{'track': 곡}`
  - `POST /api/tracks/{track_id}/bitwize/discard` → `{'track': 곡}`
  - `GET /api/bitwize/genres` → `{'genres': [...], 'missing': str|None}`
  - `POST /api/bitwize/pick-genre` `{'style': str}` → `pick_genre` 결과
  - 곡 레코드 칸: `master_engine: 'bitwize' | None`, `bitwize_settings: {'genre','target','style_prompt'} | None`

- [ ] **Step 1: 실패하는 테스트 쓰기**
```python
def test_accept_promotes_candidate(client, song_with_candidate):
    t0 = store.track(song_with_candidate); c = t0['bitwize_candidate']
    t = client.post(f'/api/tracks/{song_with_candidate}/bitwize/accept').json()['track']
    assert t['master'] == c['file'] and t['master_engine'] == 'bitwize' and t['bitwize_candidate'] is None
    assert t['master_signature'] == bitwize_engine.signature(c['genre'], c['target'], t['source'])
    assert t['mp3'] is None and t['video'] is None and flow.stage_of(t) >= flow.STEPS.index('lyrics')
    assert any(o['file'] == c['file'] and o['kind'] == 'wav' for o in t['outputs'])

def test_bitwize_master_not_stale_after_slider_change(client, song_with_candidate):
    client.post(f'/api/tracks/{song_with_candidate}/bitwize/accept')
    # 튜닝 슬라이더 저장(기존 설정 저장 API로 bass=+3)
    w = client.get('/api/workspace').json()['tracks'][song_with_candidate]
    assert w['settings_signature'] == w['master_signature']

def test_accept_rejects_stale_source(client, song_with_candidate):
    store.update(song_with_candidate, source='tracks/x/other.wav')
    assert client.post(f'/api/tracks/{song_with_candidate}/bitwize/accept').status_code == 400

def test_accept_blocked_while_track_job_running(client, song_with_candidate, monkeypatch): ...
    # 이 곡의 'mp3' 작업을 queued 상태로 STATE에 넣고 → 400, 메시지에 '진행 중'

def test_accept_without_candidate_rejected(client, song): ...
def test_discard_removes_candidate_and_folder(client, song_with_candidate): ...
def test_pick_genre_endpoint(client):
    assert client.post('/api/bitwize/pick-genre', json={'style':'K-pop trap-pop'}).json()['genre'] == 'trap'
```

- [ ] **Step 2: 실행해서 실패 확인** — 기대: 404

- [ ] **Step 3: 구현**
  - **accept:** `store.LOCK` 안에서 처리한다.
    - 후보와 `file`이 없으면 400 "먼저 bitwize로 결과를 만들어 주세요."
    - `c['source'] != track['source']`이면 400 "원본이 바뀌었습니다. 다시 만들어 주세요."
    - 이 곡의 진행 중 작업이 있으면 400 "이 곡의 작업이 진행 중입니다. 끝난 뒤 통과해 주세요."
    - 통과하면 `master_report`에 `c['report']`와 `engine='bitwize'`, `genre`, `qc`를 합쳐 넣는다.
    - `report.json`은 후보 폴더에 쓴다.
    - `add_output(track_id, file, 'wav', sig, report)` 후 `store.update(master=..., master_signature=sig, master_report=..., report_file=..., master_engine='bitwize', bitwize_settings={genre,target,style_prompt}, bitwize_candidate=None, mp3=None, video=None)`
  - **dsp.signature:** `track`이 있고 `track.get('master_engine') == 'bitwize'`이며 `bitwize_settings`가 있으면 `bitwize_engine.signature(genre, target, track['source'])`를 돌려준다.
  - **discard:** 후보 폴더를 지우고(현재 `master` 폴더는 제외) `bitwize_candidate=None`으로 한다. 진행 중인 bitwize 작업이 있으면 400.

- [ ] **Step 4: 실행해서 통과 확인** — `tests/test_bitwize.py`, `tests/test_webstudio.py`, `tests/test_flow.py`

- [ ] **Step 5: 두 사본 동기화**

---

### Task 5: 화면 — 버튼, 팝업, 마스터링 단계 표시

**Files:**
- Create: `webstudio/static/bitwize.js`
- Modify:
  - `webstudio/static/views.js` (`tuneView`의 step-actions, `masterView` 상단)
  - `webstudio/static/app.js` (액션, 팝업 갱신, `STEP_JOB`, 작업 이름표)
  - `webstudio/static/studio.css`
  - `webstudio/index.html` (`?v=`는 Task 6에서 올린다)

**Interfaces:**
- Consumes: Task 3·4의 API, `bitwize_candidate`, `master_engine`, `bitwize_settings`
- Produces:
  - `bitwizeDialog(t, {genres, missing, picked, job}) -> string` (`bitwize.js`, 순수 함수)
  - `app.js` 액션: `bitwize-open`, `bitwize-pick`(문구 입력 후 0.4초 뒤 장르 추천 요청), `bitwize-analyze`, `bitwize-run`, `bitwize-accept`, `bitwize-discard`, `bitwize-listen`(original|candidate)

- [ ] **Step 1: 버튼**
  - `tuneView` 오른쪽 작업 칸에서 "✧ 자동 튜닝 적용" 위에 `<button class="btn wide" data-action="bitwize-open">bitwize로 한 번에 완성</button>`을 둔다.

- [ ] **Step 2: 팝업 (`bitwizeDialog`)**
  - 배치는 스펙 5.6 그림대로 한다.
    - 스타일 `textarea`(값 `t.style_prompt`)
    - 장르 `select`(전체 장르, 선택값은 추천 또는 후보 장르)와 "문구에서 찾음: …"
      - `fallback`이면 "찾지 못해 pop으로 했습니다"를 표시한다.
    - 목표 음량 표시("장르 기본")
    - 분석 결과 한 줄: 클릭 수, 문제, LUFS, 최고치
    - 진행 막대: 이 곡의 `bitwize*` 작업 진행률과 문구
    - 청취 버튼 두 개: "원본(같은 음량)", "결과"
    - 검사 결과: verdict와 실패·경고 항목의 detail
  - 버튼 상태:
    - "통과 · 완성본으로 저장": `candidate.file`이 있을 때만
    - "다시 하기": `bitwize-run`
    - "취소": discard 후 닫기, 후보가 없으면 그냥 닫기
  - 안내 문구 "bitwize는 원본을 씁니다. Deshimmer 정리본과 튜닝 슬라이더는 적용되지 않습니다."를 넣는다.
  - `missing`이면 모든 실행 버튼을 비활성화하고 그 이유를 표시한다.
  - 작업이 진행 중이면 장르 `select`와 실행 버튼을 잠근다.

- [ ] **Step 3: 연결 (`app.js`)**
  - 팝업은 `openAiDialog`처럼 연 곡의 id를 `bitwizeTrackId`에 기억한다.
    - 작업 상태를 새로 받을 때마다 팝업이 열려 있으면, **그 id의 곡**으로 다시 그린다(Review Focus 1).
    - 다시 그릴 때 사용자가 입력 중인 문구는 유지한다.
  - 청취는 기존 플레이어의 소스 전환 방식을 따른다. `candidate.listen_original`과 `candidate.file`을 미디어 URL로 넘긴다.
  - **수락:** 이미 `t.master`가 있으면 먼저 확인 창을 띄운다. 문구는 "지금 완성본을 bitwize 결과로 바꿉니다. 이 완성본으로 만든 MP3·영상은 '다시 만들기 권장'이 됩니다." 버튼은 "바꾸기"와 "그만두기"다.
    - 확인 후 accept를 보내고, 성공하면 팝업을 닫고 가사·자막 단계로 이동한다(`data-step="lyrics"` 동작과 같다).
  - `STEP_JOB`과 작업 이름표에 `bitwize:'bitwize 완성'`, `bitwize_analyze:'bitwize 분석'`을 추가한다.

- [ ] **Step 4: 마스터링 단계 표시**
  - `masterView` 맨 위에, `t.master_engine==='bitwize'`이면 `<p class="notice">bitwize(${genre})로 완성됨 · 아래 방식으로 다시 완성하면 일반 완성본으로 바뀝니다.</p>`를 넣는다.

- [ ] **Step 5: 브라우저 확인 (codex 사본 서버 또는 재시작한 배포 서버, agent-browser)**
  - 테스트 곡에서 팝업 열기 → Manners 스타일 문구 붙여 넣기 → 장르가 `trap`으로 나오는지 → 분석 → 튜닝 및 마스터링 → 진행 막대 → 두 청취 버튼 재생 → 검사 결과 표시
  - **"통과"는 누르지 않고 "취소"로 정리한다.**
  - 진행 중에 팝업을 닫았다 열기, 새로 고침 뒤 열기: 진행 상황이 이어서 보여야 한다.
  - 팝업을 연 채로 사이드바에서 다른 곡 선택: 팝업 내용이 바뀌지 않아야 한다.
  - 콘솔 오류가 0개인지, 9:16 좁은 화면에서 팝업이 넘치지 않는지 본다.

- [ ] **Step 6: 두 사본 동기화**

---

### Task 6: 배포와 마무리 확인

**Files:**
- Modify: `webstudio/index.html` (`app.js?v=76`, `studio.css?v=34`)
- Modify: `UI_리디자인_계획.md` (12절 "bitwize로 한 번에 완성" 요약, 두 사본)

- [ ] **Step 1: 전체 테스트** — codex에서 전체 실행(백그라운드, 파일 출력). 기대: 실패 0개.
- [ ] **Step 2: 백업** — 바꾸기 전 배포 파일을 `backups\before-bitwize-20261125`에 복사한다.
- [ ] **Step 3: 두 사본 동기화** — 바뀐 파일과 복사본 폴더 전체. `diff -rq`로 차이가 0인지 확인한다(`__pycache__` 제외).
- [ ] **Step 4: 서버 재시작**
  1. `/api/workspace`의 jobs에 queued·running 작업이 없는지 확인한다.
  2. `webstudio.server` 프로세스를 종료한다.
  3. ServerTray `--serve suno` 프로세스가 없으면 시작한다.
  4. `curl http://127.0.0.1:9092/api/health`가 `ok`인지 본다.
- [ ] **Step 5: 버전 올리기** — 그다음 `?v=`를 올린다.
- [ ] **Step 6: 실데이터 확인**
  - "Manners, Please"로 후보를 만들어 기존 bitwize 채팅 결과(`mastering/manners-please/mastered/Manners, Please_48k16.wav`)와 비교한다.
  - 통과 기준은 LUFS ±0.3과 True Peak ≤ -1.0 dBTP다.
  - 대역 비율은 기록만 하고 판정하지 않는다. 채팅 결과는 다듬기 없이 k-pop으로 만들었고, 이번 것은 다듬기를 거친 trap이라 다를 수 있다.
  - 검사 결과에서 클릭이 0개인지도 확인한다(trap 기준).
  - "통과"는 누르지 않는다. 비교가 끝나면 후보를 "취소"로 지울지 사용자에게 묻는다.

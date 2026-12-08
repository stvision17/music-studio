# 폰 모양 리릭 플레이어 Implementation Plan

> 실행: 이 세션에서 직접(사용자 "진행해줘"). Steps use checkbox (`- [ ]`) syntax.

**Goal:** 홈페이지에서 커버 위에 SRT 타이밍대로 가사를 그리는 폰 모양 리릭 화면을 기본 플레이어로 만든다.

**Architecture:** 서버는 `/api/catalog` 곡마다 `cues`를 더한다. 홈페이지는 하단 플레이어·패널을 없애고 폰 틀(컴퓨터: 오른쪽 고정, 폰: 전체 화면) 안에 커버·제목·현재 가사·진행 바·버튼을 둔다.

**Tech Stack:** FastAPI, 순수 HTML/CSS/ES module.

**Spec:** `docs/superpowers/specs/2026-12-08-phone-lyric-player-design.md`

## Global Constraints
- 9:16 배치: 커버 가운데 (50%, 36%) 폭 74%, 제목 y 8%, 가사 y 75%, 글자 약 5.9% 폭, 글꼴 `Studio Sans`.
- 900px 이하 = 폰 화면. 페이지 스크롤 없음.
- 음량 UI·가사/대기열 패널 제거, 키보드 단축키 유지.
- 정적 파일 바꾸면 `?v=` 올림(ui-4).

## Review Focus
- 자막 없는 곡: cues `[]` → 가사 줄 비움, 커버·제목만.
- 가사 사이 빈 구간: 줄을 비운다(이전 가사 남기지 않음).
- 곡 전환·탐색(seek) 직후 가사가 즉시 맞게 바뀜.
- 커버 없는 곡: 기존 fallback 그대로.
- 긴 가사 줄: 폰 폭 안에서 줄바꿈.

---

### Task 1: 공개 목록에 가사 타이밍
**Files:** Modify `webstudio/catalog.py:17-31`, Test `tests/test_library_ops.py`
- [ ] 실패 시험 `test_catalog_exposes_lyric_cues`: srt 있는 곡 → `cues == [[1.0, 2.5, '첫 줄'], ...]`, srt 빈 곡 → `[]`
- [ ] `public_catalog()`에 `cues=[[c.start,c.end,c.text] for c in parse(srt)]` (srt 공백이면 `[]`)
- [ ] 시험 통과 확인

### Task 2: 홈페이지 폰 리릭 화면
**Files:** Modify `webstudio/static/index.html`, `home.js`, `home.css`
- [ ] index.html: 왼쪽 `.page`(헤더·main·footer) + 오른쪽 `.phone`(배경·커버·제목·가사·진행 바·⏮⏯⏭·audio). 하단 player·panel·음량 삭제.
- [ ] home.js: 패널·음량 코드 삭제, `cueAt(t)`로 `audio.currentTime`의 가사 표시(재생 중 rAF, seek/곡 전환 때 즉시).
- [ ] home.css: >900px 2열 고정 높이(왼쪽만 스크롤), ≤900px 폰 전체 화면·왼쪽 숨김.
- [ ] 브라우저로 컴퓨터·모바일(375×812) 확인, 콘솔 오류 없음.

### Task 3: 시험·배포·커밋
- [ ] 전체 시험 통과, 배포 절차(작업 없음 확인 → 복사 → 재시작 → 폴더 diff), 커밋·푸시(설계·계획 문서 포함).

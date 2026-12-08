// 세로(9:16) 화면 겹쳐 보기: Instagram 릴스 · YouTube Shorts 앱 화면을 미리보기 위에만 그린다.
// 보기 전용이다. 영상 설정·저장값·영상 지문(provenance)과 무관하고, '릴스 배치'(lyric_layout)와도 서로 읽지 않는다.
// 켜고 끈 상태는 브라우저에 기억하고, 바꾸면 'screen-overlay' 이벤트로 열린 미리보기들이 다시 그린다.
import { layoutOf } from './lyric-layout.js';
import { drawPhoneBase } from './phone-frame.js';
import { drawReelsOverlay } from './reels-overlay.js';
import { drawShortsOverlay, SHORTS_ZONES } from './shorts-overlay.js';

export const OVERLAYS = {
  instagram: { label: 'Instagram 릴스', name: '릴스', draw: drawReelsOverlay, zones: () => layoutOf('9:16', 'reels').zones || [] },
  shorts: { label: 'YouTube Shorts', name: '쇼츠', draw: drawShortsOverlay, zones: () => SHORTS_ZONES },
};
// 화면을 꽉 채우는 이미지 종류(배경·장면). 앨범 커버는 화면 안의 일부라 겹쳐 보지 않는다
const FULL_FRAME = ['shorts_image', 'playlist_image', 'lyric_background', 'i2mv_scene'];
export const fullFrame = kind => FULL_FRAME.includes(kind);
const STORE = 'screenOverlay:';
function remembered(key, fallback) {
  try {
    const value = localStorage.getItem(STORE + key);
    if (value) return value === 'on';
    if (key === 'instagram') { const old = localStorage.getItem('reelsOverlay'); if (old) return old !== 'off'; }
  } catch {}
  return fallback;
}
const state = { instagram: remembered('instagram', true), shorts: remembered('shorts', false) };
export const overlayOn = key => !!state[key];
export const activeOverlays = () => Object.keys(OVERLAYS).filter(key => state[key]);

export function setOverlay(key, on) {
  if (!(key in OVERLAYS)) return;
  state[key] = !!on;
  try { localStorage.setItem(STORE + key, state[key] ? 'on' : 'off'); } catch {}
  document.querySelectorAll(`[data-overlay="${key}"]`).forEach(box => { box.checked = state[key]; });
  syncDom();
  window.dispatchEvent(new CustomEvent('screen-overlay', { detail: { ...state } }));
}

// 두 체크박스(미리보기 카드·이미지 조정 창·크게 보기 창에서 같은 상태를 공유)
export function overlayChecks(hint = true) {
  return `<div class="overlay-checks"><span class="hint">앱 화면 겹쳐 보기</span>${Object.entries(OVERLAYS).map(([key, o]) =>
    `<label class="hint row"><input type="checkbox" data-overlay="${key}" ${state[key] ? 'checked' : ''}>${o.label}</label>`).join('')}</div>`
    + (hint ? '<p class="hint overlay-hint">미리보기에만 보이고 영상에는 들어가지 않습니다. 쇼츠 화면은 대략값입니다.</p>' : '');
}

// 캔버스(미리보기·이미지 조정 창)에 켜 둔 앱 화면을 그린다
export function drawOverlays(ctx, w, h, opts = {}) {
  const on = activeOverlays();
  if (!on.length) return;
  drawPhoneBase(ctx, w, h);
  for (const key of on) OVERLAYS[key].draw(ctx, w, h, opts);
}

// boxes: [{name, box:[왼쪽, 위, 오른쪽, 아래] (화면 %)}] → 켜 둔 앱 화면마다 겹치는 요소 안내
export function overlayNotes(boxes) {
  const notes = [];
  for (const key of activeOverlays()) {
    const zones = OVERLAYS[key].zones();
    const hit = boxes.filter(({ box }) => zones.some(z => box[0] < z.box[2] && box[2] > z.box[0] && box[1] < z.box[3] && box[3] > z.box[1])).map(b => b.name);
    if (hit.length) notes.push(`${[...new Set(hit)].join('·')}이(가) ${OVERLAYS[key].name} 버튼·설명과 겹칠 수 있습니다.`);
  }
  return notes;
}

// 목록·썸네일·크게 보기처럼 캔버스가 아닌 9:16 그림: 겹쳐 그린 투명 이미지를 CSS 변수로 깔고 루트 클래스로 켠다
function syncDom() {
  const root = document.documentElement, on = activeOverlays();
  root.classList.toggle('screen-overlay-on', on.length > 0);
  if (!on.length) return;
  try {
    const canvas = document.createElement('canvas'); canvas.width = 720; canvas.height = 1280;
    drawOverlays(canvas.getContext('2d'), 720, 1280);
    root.style.setProperty('--screen-overlay', `url("${canvas.toDataURL('image/png')}")`);
  } catch { root.classList.remove('screen-overlay-on'); }
}

document.addEventListener('input', event => {
  const key = event.target?.dataset?.overlay;
  if (key) setOverlay(key, event.target.checked);
});
syncDom();

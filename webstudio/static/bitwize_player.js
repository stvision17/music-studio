// bitwize 팝업 안의 플레이어: <audio> 두 개(원본(같은 음량)·결과)를 같은 위치로 맞춰 하나만 소리 낸다.
// 블록 HTML은 bitwize.js의 playerBlock()이 만든다. 이 모듈은 그 블록에 붙어(attach) 재생과 화면 갱신만 한다.
import {time} from './views.js';

const SEG = 3;   // 구간 비교: 원본 3초 → 결과 3초
let root = null, audio = {original: null, result: null}, urls = {}, which = 'result';
let duration = 0, wave = [], starts = [], onPlay = () => {}, locked = false, volume = () => 1, resize = null;
let token = 0, playing = null;   // playing: 순서 재생 중인 {index, kind} (화면 강조용)
const ticks = new Set();
const listeners = [];

const live = () => audio[which];
const other = kind => kind === 'original' ? 'result' : 'original';
const total = () => duration || live()?.duration || 0;
// 토큰만 바꾼다. 돌고 있는 until() 타이머는 50ms 안에 토큰이 바뀐 것을 보고 스스로 끝낸다(자기 타이머만 지운다).
function cancel() { token++; playing = null; }
function on(el, type, fn) { el.addEventListener(type, fn); listeners.push([el, type, fn]); }

// 화면 갱신(재생 버튼·시간·전환·구간 강조·파형 진행). onTick으로 다른 갱신도 붙일 수 있다.
export function onTick(cb) { ticks.add(cb); return () => ticks.delete(cb); }
function tick() {
  const a = live(), state = {which, time: a?.currentTime || 0, duration: total(), paused: !a || a.paused, playing};
  for (const cb of ticks) { try { cb(state); } catch {} }
}
function render(s) {
  if (!root) return;
  const play = root.querySelector('[data-bw-play]');
  if (play) { play.textContent = s.paused ? '▶' : 'Ⅱ'; play.setAttribute('aria-label', s.paused ? '재생' : '일시 정지'); }
  const t = root.querySelector('[data-bw-time]');
  if (t) t.textContent = `${time(s.time)} / ${time(s.duration)}`;
  root.querySelectorAll('[data-bw-kind]').forEach(b => { const on = b.dataset.bwKind === s.which; b.classList.toggle('active', on); b.setAttribute('aria-pressed', String(on)); });
  root.querySelectorAll('.bw-passage[data-bw-index]').forEach(b => {
    const on = !!s.playing && String(s.playing.index) === b.dataset.bwIndex;
    b.classList.toggle('active', on); b.dataset.phase = on ? s.playing.kind : '';
  });
  drawWave(s);
}
function drawWave(s) {
  const canvas = root?.querySelector('[data-bw-wave]');
  if (!canvas) return;
  const r = canvas.getBoundingClientRect(), dpr = globalThis.devicePixelRatio || 1;
  if (!r.width || !r.height) return;
  const w = Math.round(r.width * dpr), h = Math.round(r.height * dpr);
  if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  const ctx = canvas.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, r.width, r.height);
  const d = s.duration, fraction = d ? s.time / d : 0, n = Math.max(1, Math.floor(r.width / 3));
  // 구간 위치: 3초 폭의 띠와 번호
  starts.forEach((start, i) => {
    if (!d) return;
    const x = start / d * r.width, width = Math.max(3, SEG / d * r.width), hot = playing && playing.index === i;
    ctx.fillStyle = hot ? '#f0b36c40' : '#f0b36c1f'; ctx.fillRect(x, 0, width, r.height);
    ctx.fillStyle = '#f0b36c'; ctx.font = '600 10px Segoe UI, sans-serif'; ctx.fillText(String(i + 1), x + 2, 10);
  });
  for (let i = 0; i < n; i++) {
    const value = wave.length ? Number(wave[Math.min(wave.length - 1, Math.floor(i / n * wave.length))]) || 0 : 0;
    const height = Math.max(2, Math.sqrt(Math.max(0, value)) * r.height * .8);
    ctx.fillStyle = i / n < fraction ? '#f0b36c' : '#505661';
    ctx.fillRect(i * 3, (r.height - height) / 2, 1.5, height);
  }
}

// 파일을 놓은 뒤(stop)·잠금이 풀린 뒤 다시 누르면 src를 다시 넣는다. 메타데이터가 올 때까지 기다린다.
// 불러오기 오류면 load()를 한 번 더 해 보고, 그래도 안 되면 블록에 "음원을 불러오지 못했습니다"를 띄운다.
function notice(show) { const n = root?.querySelector('[data-bw-notice]'); if (n) n.hidden = !show; }
function ready(a, my, retried = false) {
  if (!a || locked) return Promise.resolve(false);
  const kind = a.dataset.bwAudio;
  if (!a.getAttribute('src') && urls[kind]) { a.preload = 'metadata'; a.src = urls[kind]; a.load(); }
  else if (a.error) {
    if (retried) { notice(true); return Promise.resolve(false); }
    a.load(); retried = true;
  }
  if (a.readyState >= 1 && !a.error) { notice(false); return Promise.resolve(my === token); }
  return new Promise(res => {
    let done = false;
    const cleanup = () => { done = true; clearInterval(poll); clearTimeout(wait); a.removeEventListener('loadedmetadata', yes); a.removeEventListener('error', no); };
    const finish = ok => { if (done) return; cleanup(); if (ok) notice(false); else if (my === token) notice(true); res(ok && my === token); };
    const yes = () => finish(true);
    const no = () => {
      if (done) return;
      if (retried || my !== token) return finish(false);
      cleanup(); a.load(); ready(a, my, true).then(res);   // 한 번 더
    };
    a.addEventListener('loadedmetadata', yes); a.addEventListener('error', no);
    const poll = setInterval(() => { if (my !== token) { cleanup(); res(false); } }, 100);
    const wait = setTimeout(() => finish(a.readyState >= 1 && !a.error), 8000);
  });
}
// 위치를 맞추고 seeked를 기다린다(이미 그 자리면 바로). 취소되면 false.
function seekTo(a, sec, my) {
  return ready(a, my).then(ok => {
    if (!ok || my !== token) return false;
    const target = Math.max(0, Math.min(sec, (a.duration || sec) - 0.05));
    if (Math.abs(a.currentTime - target) < 0.01) return true;
    return new Promise(res => {
      let done = false;
      const finish = () => { if (done) return; done = true; a.removeEventListener('seeked', finish); res(my === token); };
      a.addEventListener('seeked', finish);
      a.currentTime = target;
      setTimeout(finish, 1500);
    });
  });
}
// 음량: 스튜디오 #volume 슬라이더 값(0~1). app.js가 volume 함수로 넘기고, 슬라이더를 움직이면 applyVolume()을 부른다.
const level = () => { let v = 1; try { v = Number(volume()); } catch {} return Number.isFinite(v) ? Math.max(0, Math.min(1, v)) : 1; };
export function applyVolume() { const v = level(); for (const a of Object.values(audio)) if (a) a.volume = v; }
async function start(a) {
  if (locked || !a) return false;
  try { onPlay(); } catch {}
  a.volume = level();
  try { await a.play(); return true; } catch { tick(); return false; }
}

// root: playerBlock()의 요소. originalUrl·resultUrl을 주지 않으면 블록 안 <audio>의 src를 쓴다.
// duration: 곡 길이(초), waveform: 원본 파형(0~1), passages: 구간 시작 시각 배열, onPlay: 재생 시작 때 부를 함수(뒤 화면 플레이어 멈춤)
export function attach(el, {originalUrl, resultUrl, duration: d = 0, waveform = [], passages = [], onPlay: cb, locked: lk = false, volume: vol} = {}) {
  stop(); detach();
  root = el || null;
  if (!root) return;
  audio = {original: root.querySelector('[data-bw-audio="original"]'), result: root.querySelector('[data-bw-audio="result"]')};
  const url = kind => audio[kind]?.dataset.src || audio[kind]?.getAttribute('src') || '';
  urls = {original: originalUrl || url('original'), result: resultUrl || url('result')};
  locked = !!lk;
  // 잠겨 있지 않으면 src를 넣는다(preload=metadata라 길이만 받는다). 잠겨 있으면 후보 파일을 열지 않는다.
  for (const kind of ['original', 'result']) { const a = audio[kind]; if (a && urls[kind] && !locked && !a.getAttribute('src')) { a.preload = 'metadata'; a.src = urls[kind]; } }
  which = 'result'; duration = Number(d) || 0; wave = Array.isArray(waveform) ? waveform : []; starts = passages.map(Number).filter(Number.isFinite);
  onPlay = typeof cb === 'function' ? cb : () => {};
  volume = typeof vol === 'function' ? vol : () => 1;
  ticks.add(render);
  for (const a of Object.values(audio)) if (a) {
    for (const type of ['play', 'pause', 'timeupdate', 'loadedmetadata', 'ended', 'seeked']) on(a, type, tick);
    on(a, 'loadedmetadata', () => notice(false));   // 다시 불러오기에 성공하면 안내를 지운다
  }
  const canvas = root.querySelector('[data-bw-wave]');
  // 팝업 크기가 바뀌면(처음 열릴 때 포함) 파형을 다시 그린다
  if (canvas && typeof globalThis.ResizeObserver === 'function') { resize = new globalThis.ResizeObserver(() => tick()); resize.observe(canvas); }
  if (canvas) on(canvas, 'click', e => { const r = canvas.getBoundingClientRect(); if (r.width && total()) seek(Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * total()); });
  if (locked) applyLock();
  tick();
}
function detach() {
  for (const [el, type, fn] of listeners.splice(0)) el.removeEventListener(type, fn);
  if (resize) { resize.disconnect(); resize = null; }
  ticks.delete(render);
}
export const attachedTo = () => root;

// 재생/일시 정지. 구간 순서 재생 중이면 멈추고 순서를 버린다.
export async function toggle() {
  const a = live(); if (!a || locked) return;
  const sequence = !!playing;
  cancel();
  if (!a.paused || sequence) { audio.original?.pause(); audio.result?.pause(); tick(); return; }
  const my = token;
  if (!await ready(a, my)) { tick(); return; }
  await start(a); tick();
}
// 위치 이동. 두 오디오를 함께 맞춘다. 재생 중이면 그 자리에서 계속.
export async function seek(sec) {
  const a = live(); if (!a || locked) return;
  // 구간 순서 재생 중이었으면 순서를 버리고 그 자리에서 보통 재생으로 이어 간다
  const resume = !a.paused || !!playing;
  cancel(); audio.original?.pause(); audio.result?.pause();
  const my = token;
  await Promise.all([seekTo(audio.original, sec, my), seekTo(audio.result, sec, my)]);
  if (my !== token) return;
  if (resume) await start(live());
  tick();
}
// 원본(같은 음량)·결과 전환. 재생 위치와 재생 상태를 넘긴다.
export async function use(kind) {
  if (locked || !['original', 'result'].includes(kind) || !audio[kind]) return;
  if (kind === which && !playing) return;
  const from = live(), to = audio[kind], pos = from?.currentTime || 0, resume = (from && !from.paused) || !!playing;
  cancel();
  audio.original?.pause(); audio.result?.pause();
  which = kind; tick();
  const my = token;
  if (!await seekTo(to, pos, my)) return;
  if (resume) await start(to);
  tick();
}
// 한 구간: 원본 3초 → 결과 3초
export const playPassage = (startSec, index = starts.indexOf(Number(startSec))) => playPassages([startSec], [index]);
// 여러 구간을 이어서. 새 명령(재생·이동·전환·다른 구간·멈춤)이 오면 토큰이 바뀌어 이 순서는 멈춘다.
export async function playPassages(list, indexes) {
  if (locked) return;
  cancel();
  const my = token, items = (list || []).map(Number).filter(Number.isFinite);
  audio.original?.pause(); audio.result?.pause();
  for (let n = 0; n < items.length; n++) {
    const s = items[n], index = indexes?.[n] ?? starts.indexOf(s), end = Math.min(s + SEG, total() || s + SEG);
    // 시작 전에 두 오디오를 그 위치로 미리 맞춘다
    const ok = await Promise.all([seekTo(audio.original, s, my), seekTo(audio.result, s, my)]);
    if (my !== token || !ok.every(Boolean)) return finish(my);
    for (const kind of ['original', 'result']) {
      if (my !== token) return finish(my);
      which = kind; playing = {index, kind}; tick();
      if (kind === 'result') await seekTo(audio.result, s, my);
      if (my !== token || !await start(audio[kind]) || my !== token) return finish(my);
      if (!await until(audio[kind], end, my)) return finish(my);   // 취소(새 명령)·오류면 끝. 새 순서의 소리는 건드리지 않는다
      audio[kind].pause();
    }
  }
  finish(my);
}
function finish(my) { if (my === token) playing = null; tick(); }
// timeupdate는 1초에 4번 정도라 3초 경계를 50ms 타이머로 지킨다. 끝났거나 멈췄으면 그 구간을 끝낸다.
// 오류면 false. 시계 보호: 구간 길이 + 2초가 지나면 끝낸다. 자기 타이머만 지운다(새 순서의 타이머는 두고).
function until(a, end, my) {
  return new Promise(res => {
    const deadline = Date.now() + (SEG + 2) * 1000;
    const id = setInterval(() => {
      // 끝나기 전에 밖에서 멈췄으면(다른 곳에서 pause) 순서를 취소한다. 다음 단계로 넘기지 않는다.
      const early = a.paused && !a.ended && a.currentTime < end - 0.1;
      const over = my !== token || a.error || a.currentTime >= end || a.ended || a.paused || Date.now() > deadline;
      if (!over) { tick(); return; }
      clearInterval(id);
      res(my === token && !a.error && !early);
    }, 50);
  });
}
// 멈추고 파일을 놓는다(src를 비우고 load). 닫기·다시 하기·분석·취소·통과·후보가 바뀔 때 부른다.
// src='' 대신 removeAttribute: 빈 src는 페이지 주소를 다시 요청하고 error를 낸다.
export function stop() {
  cancel();
  for (const a of Object.values(audio)) {
    if (!a) continue;
    try { a.pause(); a.removeAttribute('src'); a.load(); } catch {}
  }
  tick();
}
// 작업 중에는 잠근다(서버가 이 후보 파일을 지울 수 있다). 멈추고 src를 비우고 preload=none: 후보 폴더를 Windows가 지울 수 있게.
export function lock(on) {
  on = !!on;
  if (on === locked) return;
  locked = on; applyLock();
}
function applyLock() {
  if (locked) stop();
  for (const a of Object.values(audio)) if (a) a.preload = locked ? 'none' : 'metadata';   // 풀리면 다음 재생 때 src를 다시 넣는다
  root?.querySelectorAll('button').forEach(b => { b.disabled = locked; });
  const canvas = root?.querySelector('[data-bw-wave]');
  if (canvas) canvas.style.pointerEvents = locked ? 'none' : '';
  tick();
}

// node tests/js/bitwize_player.test.mjs — bitwize 팝업 플레이어(bitwize_player.js)를 가짜 <audio>로 확인
// 가짜 오디오는 50ms마다 0.5초씩 나아간다(10배속). 3초 구간은 약 300ms.
import assert from 'node:assert/strict';
import * as BWP from '../../webstudio/static/bitwize_player.js';

const log = [];
const failLoads = {original: 0, result: 0};
class FakeAudio extends EventTarget {
  constructor(kind, src, withSrc = true) {
    super();
    this.dataset = {bwAudio: kind, src}; this.attrs = withSrc ? {src} : {};
    this._t = 0; this.paused = true; this.ended = false; this.error = null; this.readyState = 0; this.duration = NaN;
    this.preload = 'metadata'; this.volume = 1; this.timer = null;
    if (withSrc) this.load();
  }
  getAttribute(n) { return this.attrs[n] ?? null; }
  removeAttribute(n) { delete this.attrs[n]; }
  set src(v) { this.attrs.src = v; }
  get src() { return this.attrs.src || ''; }
  load() {
    this.pause(); this.readyState = 0; this.error = null; this._t = 0;
    const k = this.dataset.bwAudio; log.push(`load ${k}`);
    if (!this.attrs.src) return;
    setTimeout(() => {
      if (!this.attrs.src) return;
      if (failLoads[k] > 0) { failLoads[k]--; this.error = {code: 2}; this.dispatchEvent(new Event('error')); return; }
      this.readyState = 1; this.duration = 60; this.dispatchEvent(new Event('loadedmetadata'));
    }, 20);
  }
  get currentTime() { return this._t; }
  set currentTime(v) { this._t = v; setTimeout(() => this.dispatchEvent(new Event('seeked')), 10); }
  async play() {
    if (!this.attrs.src || this.readyState < 1) throw new Error('no src');
    this.paused = false; log.push(`play ${this.dataset.bwAudio}@${this._t.toFixed(2)}`);
    clearInterval(this.timer); this.timer = setInterval(() => { this._t += 0.5; }, 50);
    this.dispatchEvent(new Event('play'));
  }
  pause() {
    if (!this.paused) log.push(`pause ${this.dataset.bwAudio}@${this._t.toFixed(2)}`);
    this.paused = true; clearInterval(this.timer);
  }
}
let notice;
function mk(withSrc = true) {
  const o = new FakeAudio('original', '/o', withSrc), r = new FakeAudio('result', '/r', withSrc);
  notice = {hidden: true};
  const root = {querySelector: s => s.includes('"original"') ? o : s.includes('"result"') ? r : s.includes('notice') ? notice : null, querySelectorAll: () => []};
  return {o, r, root};
}
const wait = ms => new Promise(res => setTimeout(res, ms));
const take = () => log.splice(0).filter(l => !l.startsWith('load'));
const at = l => Number(l.split('@')[1]);

// 1. 한 구간: 원본 3초 → 결과 3초, 둘 다 같은 시작점, 경계(3초)를 지킨다
let {o, r, root} = mk();
BWP.attach(root, {duration: 60, passages: [10, 30]});
await wait(60); log.length = 0;
await BWP.playPassage(10, 0);
let l = take();
assert.deepEqual(l.map(x => x.split('@')[0]), ['play original', 'pause original', 'play result', 'pause result'], l.join(' | '));
assert.equal(at(l[0]), 10); assert.equal(at(l[2]), 10);
for (const x of [l[1], l[3]]) assert.ok(at(x) >= 13 && at(x) <= 13.6, `boundary ${x}`);

// 2. 순서 토큰: 이어서 듣기 중에 다른 구간을 누르면 이전 순서는 멈추고 새 것만
const p1 = BWP.playPassages([10, 30], [0, 1]); await wait(150);
const p2 = BWP.playPassage(30, 1); await Promise.all([p1, p2]);
l = take();
const from = l.findIndex(x => x.startsWith('play') && at(x) === 30);
assert.ok(from >= 0, l.join(' | '));
assert.ok(l.slice(from).filter(x => x.startsWith('play')).every(x => at(x) === 30), `old sequence leaked: ${l.join(' | ')}`);
assert.deepEqual(l.slice(from).map(x => x.split('@')[0]), ['play original', 'pause original', 'play result', 'pause result']);

// 3. 순서 재생 중 ▶/Ⅱ: 멈추고 순서를 버린다(뒤에 다시 재생되지 않는다)
const p3 = BWP.playPassage(10, 0); await wait(150); await BWP.toggle(); await p3; await wait(200);
l = take();
assert.ok(o.paused && r.paused, 'both paused after toggle');
assert.ok(!l.some(x => x.startsWith('play result')), `no result after toggle: ${l.join(' | ')}`);

// 4. 밖에서 멈춤(끝나기 전 pause): 순서를 취소하고 결과로 넘어가지 않는다
const p4 = BWP.playPassage(10, 0); await wait(120); o.pause(); await p4; await wait(200);
l = take();
assert.ok(!l.some(x => x.startsWith('play result')), `external pause must not advance: ${l.join(' | ')}`);
assert.ok(o.paused && r.paused);

// 5. 잠금: 순서 재생 중에 잠그면 멈추고 src를 비우고 preload=none. 잠긴 동안 ▶는 아무것도 안 한다. 풀면 다시 src를 넣고 재생
const p5 = BWP.playPassage(10, 0); await wait(150); BWP.lock(true); await p5; await wait(100);
assert.equal(o.getAttribute('src'), null); assert.equal(r.getAttribute('src'), null);
assert.equal(o.preload, 'none'); assert.equal(r.preload, 'none');
take();
await BWP.toggle(); await wait(50);
assert.ok(o.paused && r.paused && r.getAttribute('src') === null, 'toggle while locked does nothing');
BWP.lock(false); assert.equal(r.preload, 'metadata');
await BWP.toggle(); await wait(60);
// 잠글 때 원본 단계였으므로 원본이 이어서 재생된다
assert.equal(o.getAttribute('src'), '/o'); assert.ok(!o.paused, 'plays after unlock');
await BWP.toggle(); await BWP.use('result'); take();

// 6. 전환(use)은 재생 위치를 지킨다
await BWP.seek(20); await BWP.toggle(); await wait(200); await BWP.use('original'); await wait(60);
l = take();
const pr = l.find(x => x.startsWith('pause result')), po = l.find(x => x.startsWith('play original'));
assert.ok(pr && po, l.join(' | '));
assert.ok(Math.abs(at(po) - at(pr)) < 0.01, `position kept: ${l.join(' | ')}`);
assert.ok(!o.paused && r.paused);
BWP.stop();
assert.equal(o.getAttribute('src'), null); assert.ok(o.paused && r.paused);

// 7. 순서 재생 중 이동(seek): 둘 다 멈추고, 그 자리에서 보통 재생으로 이어 간다(결과 단계로 넘어가지 않는다)
({o, r, root} = mk());
BWP.attach(root, {duration: 60, passages: [10]}); await wait(60); log.length = 0;
const p7 = BWP.playPassage(10, 0); await wait(150); await BWP.seek(40); await p7; await wait(150);
l = take();
assert.ok(l.some(x => x.startsWith('play original') && at(x) === 40), l.join(' | '));
assert.ok(!l.some(x => x.startsWith('play result') && at(x) === 10), `sequence should not advance: ${l.join(' | ')}`);
assert.ok(!o.paused && r.paused, 'continues as normal playback');
BWP.stop(); take();

// 8. 불러오기 실패 한 번: load()를 한 번 더 해서 재생, 안내는 숨김
({o, r, root} = mk());
BWP.attach(root, {duration: 60}); await wait(60); BWP.stop(); log.length = 0;
failLoads.result = 1; await BWP.toggle(); await wait(60);
assert.ok(log.filter(x => x === 'load result').length >= 2, log.join(' | '));
assert.ok(!r.paused, 'plays after retry'); assert.equal(notice.hidden, true);
await BWP.toggle();
// 두 번 실패: 오래 기다리지 않고 "음원을 불러오지 못했습니다" 안내
BWP.stop(); failLoads.result = 2; log.length = 0;
const t0 = Date.now(); await BWP.toggle();
assert.ok(Date.now() - t0 < 1000, 'fails fast'); assert.equal(notice.hidden, false); assert.ok(r.paused);
// 다음에 불러오기에 성공하면(loadedmetadata) 안내를 지운다
failLoads.result = 0; await BWP.toggle(); await wait(60);
assert.equal(notice.hidden, true); assert.ok(!r.paused);
BWP.stop(); take();

// 9. 잠긴 채로 열기: src 없음, preload=none. 풀고 ▶를 누르면 src를 넣고 재생
({o, r, root} = mk(false));
BWP.attach(root, {duration: 60, passages: [10], locked: true});
assert.equal(o.getAttribute('src'), null); assert.equal(r.getAttribute('src'), null); assert.equal(o.preload, 'none');
BWP.lock(false); assert.equal(o.preload, 'metadata');
await BWP.toggle(); await wait(60);
assert.equal(r.getAttribute('src'), '/r'); assert.ok(!r.paused);
BWP.stop(); take();

// 10. 음량: 스튜디오 #volume 값(0~1로 자름). 슬라이더를 움직이면 applyVolume
let vol = '0.3';
({o, r, root} = mk());
BWP.attach(root, {duration: 60, volume: () => vol}); await wait(60);
await BWP.toggle(); await wait(30);
assert.equal(r.volume, 0.3);
vol = '0.7'; BWP.applyVolume(); assert.equal(r.volume, 0.7); assert.equal(o.volume, 0.7);
vol = '1.7'; BWP.applyVolume(); assert.equal(r.volume, 1);
vol = '-1'; BWP.applyVolume(); assert.equal(r.volume, 0);
vol = 'x'; BWP.applyVolume(); assert.equal(r.volume, 1);
BWP.stop(); BWP.attach(null);

console.log('bitwize_player: all assertions passed');

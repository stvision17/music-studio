import {STUDY} from './study.js';

const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'})[c]);
let spec, song = null, genre = 'pop', base = null, tune = null, step = 'low', view = null;
let start = 0, which = 'after', ctx = null, nodes = null, t0 = 0, playing = false, busy = false, dirty = false, timer, opening = 0;

function say(text, error = false) { $('status').textContent = text; $('status').classList.toggle('error', error); }
async function api(path, options) {
  let r;
  try { r = await fetch('/api/' + path, options); } catch { throw Error('튜너가 꺼져 있습니다. start.bat을 다시 실행하세요.'); }
  if (!r.ok) throw Error((await r.json().catch(() => ({}))).detail || `오류 ${r.status}`);
  return r;
}
const post = (path, body) => api(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
const body = () => ({song: song.id, genre, values: tune.values, off: tune.off, start, length: +$('length').value});
const saveKey = s => `tuner:${s.name}:${s.duration}`;   // 작업실 원본은 이름이 모두 original.wav라 길이도 넣는다
const copy = x => structuredClone(x);
const edited = () => tune && JSON.stringify([tune.values, [...tune.off].sort()]) !== JSON.stringify([base.values, [...base.off].sort()]);

// ── 곡·장르 ──
async function setGenre(name, saved) {
  base = await (await api('preset?genre=' + encodeURIComponent(name))).json();
  genre = name; $('genre').value = name;
  tune = saved ? {values: {...base.values, ...saved.values}, off: saved.off} : copy(base);
  draw();
}
async function openFile(file) {
  if (!file) return;
  const my = ++opening;
  stop(); song = null; view = null; $('play').disabled = $('render').disabled = true;
  $('name').textContent = file.name; say('곡을 읽고 진단하는 중…'); drawWave(); drawGraph(); meters();
  try {
    const opened = await (await api(`open?name=${encodeURIComponent(file.name)}&genre=${encodeURIComponent(genre)}`, {method: 'POST', body: file})).json();
    if (my !== opening) return;
    let saved = null;
    try { saved = JSON.parse(localStorage.getItem(saveKey(opened))); } catch {}
    if (saved && spec.genres.includes(saved.genre)) await setGenre(saved.genre, saved); else await setGenre(genre);
    drawPanel(); song = opened; $('name').textContent = song.name;
    start = Math.max(0, Math.min(song.duration * .4, song.duration - +$('length').value));
    $('render').disabled = false; draw(); refresh(0);
  } catch (e) { if (my === opening) say(e.message, true); }
}

// ── 미리듣기: 한 번에 하나만 만들고, 그 사이 바뀌면 끝난 뒤 한 번 더 ──
function refresh(wait = 200) {
  if (!song) return;
  localStorage.setItem(saveKey(song), JSON.stringify({genre, ...tune}));
  clearTimeout(timer); timer = setTimeout(run, wait);
}
async function run() {
  if (busy) { dirty = true; return; }
  busy = true; dirty = false; say('소리를 만드는 중…');
  const id = song?.id;
  try {
    const buffer = await (await post('preview', body())).arrayBuffer();
    if (song?.id !== id) return;
    const size = new DataView(buffer).getUint32(0, true), info = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, size)));
    const moved = !view || view.start !== info.start || view.frames !== info.frames;
    view = info;
    load(new Float32Array(buffer, 4 + size), info, moved);
    $('play').disabled = false; say(''); meters(); drawGraph(); drawWave();
  } catch (e) { say(e.message, true); }
  finally { busy = false; if (dirty && song) run(); }
}

// ── 재생: 원본·튜닝을 같은 시각에 돌리고 볼륨만 바꾼다 ──
function load(pcm, info, moved) {
  ctx ??= new AudioContext();
  if (!playing) ctx.suspend();
  const now = ctx.currentTime, length = info.frames / info.rate, offset = moved || !nodes ? 0 : (now - t0) % length;
  release(now);
  t0 = now - offset; nodes = {};
  ['before', 'after'].forEach((kind, k) => {
    const b = ctx.createBuffer(2, info.frames, info.rate);
    for (let c = 0; c < 2; c++) { const out = b.getChannelData(c), at = k * info.frames * 2 + c; for (let i = 0; i < info.frames; i++) out[i] = pcm[at + i * 2]; }
    const source = ctx.createBufferSource(), gain = ctx.createGain();
    source.buffer = b; source.loop = true; gain.gain.value = 0;
    source.connect(gain).connect(ctx.destination); source.start(now, offset);
    nodes[kind] = {source, gain};
  });
  mix();
}
function release(now) {
  if (nodes) for (const n of Object.values(nodes)) { n.gain.gain.setTargetAtTime(0, now, .01); n.source.stop(now + .08); }
}
function mix() {
  document.querySelectorAll('[data-ab]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.ab === which)));
  if (!nodes || !view) return;
  const a = view.before.lufs, b = view.after.lufs, quiet = Math.min(a, b);   // 큰 쪽을 작은 쪽에 맞춘다(찌그러짐 없음)
  for (const kind of ['before', 'after']) {
    const level = $('match').checked && a != null && b != null ? 10 ** ((quiet - view[kind].lufs) / 20) : 1;
    nodes[kind].gain.gain.setTargetAtTime(kind === which ? level : 0, ctx.currentTime, .01);
  }
}
function setPlaying(on) {
  if (!nodes) return;
  playing = on; on ? ctx.resume() : ctx.suspend();
  $('play').textContent = on ? 'Ⅱ' : '▶'; $('play').setAttribute('aria-label', on ? '일시 정지' : '재생');
  if (on) requestAnimationFrame(tick);
}
function stop() { if (nodes) { setPlaying(false); release(ctx.currentTime); nodes = null; } }
function tick() { if (playing) { drawWave(); requestAnimationFrame(tick); } }

// ── 화면 ──
function draw() {
  if (!tune) return;
  $('steps').innerHTML = spec.steps.map(s => {
    const off = tune.off.includes(s.id), changed = s.fields.some(f => tune.values[f.key] !== base.values[f.key]) || off !== base.off.includes(s.id);
    return `<div class="step ${s.id === step ? 'on' : ''} ${off ? 'bypass' : ''}"><button data-step="${s.id}" ${s.id === step ? 'aria-current="true"' : ''}>${s.name}${changed ? ' <span class="edited" title="기본값에서 바뀜">●</span>' : ''}</button>${s.fixed ? '' : `<input type="checkbox" data-switch="${s.id}" ${off ? '' : 'checked'} aria-label="${s.name} 켜기">`}</div>`;
  }).join('');
  $('issues').innerHTML = !song ? '' : song.issues.length ? `진단 ${song.issues.map(i => `<b>${i.name}</b>`).join('')}` : '진단: 눈에 띄는 문제 없음';
  $('fix').hidden = !song?.issues.some(i => i.step);
}
function drawPanel() {
  const s = spec.steps.find(x => x.id === step);
  const field = f => `<div class="field"><label for="${f.key}">${f.label}</label><input id="${f.key}" type="number" data-key="${f.key}" min="${f.min}" max="${f.max}" step="${f.step}" value="${tune.values[f.key]}"><span>${f.unit}</span><input type="range" data-key="${f.key}" min="${f.min}" max="${f.max}" step="${f.step}" value="${tune.values[f.key]}" aria-label="${f.label}"></div>`;
  const more = s.fields.filter(f => f.adv);
  $('panel').innerHTML = `<div class="panel-head"><h2>${s.name}</h2><button class="btn" data-study>공부</button><button class="btn" data-reset>기본값</button></div>${s.fields.filter(f => !f.adv).map(field).join('')}${more.length ? `<details><summary>자세히</summary>${more.map(field).join('')}</details>` : ''}`;
}
function meters() {
  const n = v => v == null ? '–' : v.toFixed(1);
  $('meters').tBodies[0].innerHTML = view ? [['원본', view.before], ['튜닝', view.after]].map(([k, v]) => `<tr><th>${k}</th><td>${n(v.lufs)} LUFS</td><td>${n(v.peak)} dB</td></tr>`).join('') : '';
}
function surface(id) {
  const c = $(id), r = c.getBoundingClientRect(), d = devicePixelRatio || 1, g = c.getContext('2d');
  c.width = r.width * d; c.height = r.height * d; g.scale(d, d); g.font = '12px "Segoe UI", sans-serif';
  return [g, r.width, r.height];
}
function drawWave() {
  const [g, w, h] = surface('wave');
  if (!song) return;
  const p = song.waveform, x = s => s / song.duration * w;
  g.fillStyle = '#e7b45a30'; g.fillRect(x(start), 0, Math.max(3, x(+$('length').value)), h);
  for (let i = 0; i < w; i += 3) {
    const at = i / w * song.duration, v = p[Math.floor(i / w * p.length)] || 0, H = Math.max(2, v * h * .9);
    g.fillStyle = at >= start && at <= start + +$('length').value ? '#e7b45a' : '#5b6270'; g.fillRect(i, (h - H) / 2, 2, H);
  }
  if (nodes && view) { g.fillStyle = '#fff'; g.fillRect(x(view.start + (ctx.currentTime - t0) % (view.frames / view.rate)), 0, 1.5, h); }
  const m = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
  $('wave').setAttribute('aria-valuemin', 0); $('wave').setAttribute('aria-valuemax', Math.round(song.duration)); $('wave').setAttribute('aria-valuenow', Math.round(start)); $('wave').setAttribute('aria-valuetext', m(start));
}
function drawGraph() {
  const [g, w, h] = surface('graph'), L = 34, B = 20, H = h - B, x = f => L + Math.log(f / 20) / Math.log(1000) * (w - L);
  g.fillStyle = '#b8b2a5'; g.strokeStyle = '#343a45'; g.lineWidth = 1;
  for (const f of [50, 100, 200, 500, 1000, 2000, 5000, 10000]) { g.beginPath(); g.moveTo(x(f), 0); g.lineTo(x(f), H); g.stroke(); g.textAlign = 'center'; g.fillText(f < 1000 ? f : f / 1000 + 'k', x(f), h - 4); }
  // EQ는 가운데가 0dB, 위아래 12dB
  const y = v => H / 2 - v / 12 * (H / 2);
  g.textAlign = 'left';
  for (const v of [-6, 0, 6]) { g.strokeStyle = v ? '#343a45' : '#5b6270'; g.beginPath(); g.moveTo(L, y(v)); g.lineTo(w, y(v)); g.stroke(); g.fillText((v > 0 ? '+' : '') + v, 4, y(v) + 4); }
  if (!view) return;
  const N = view.curve.length, X = i => x(20 * 1000 ** (i / (N - 1))), top = Math.max(...view.before.spectrum, ...view.after.spectrum) + 4;
  g.save(); g.beginPath(); g.rect(L, 0, w - L, H); g.clip();
  const line = (values, color, Y, width) => { g.strokeStyle = color; g.lineWidth = width; g.beginPath(); values.forEach((v, i) => g.lineTo(X(i), Y(v))); g.stroke(); };
  const S = v => (top - v) / 70 * H;
  line(view.before.spectrum, '#969ca8', S, 1.5); line(view.after.spectrum, '#e7b45a', S, 2); line(view.curve, '#7fa6d6', y, 2);
  g.restore();
}

// ── 조작 ──
function move(to) { if (!song) return; start = Math.max(0, Math.min(to, song.duration - +$('length').value)); drawWave(); refresh(); }
$('open').onclick = () => $('file').click();
$('file').onchange = e => { openFile(e.target.files[0]); e.target.value = ''; };
addEventListener('dragover', e => { e.preventDefault(); document.body.classList.add('drop'); });
addEventListener('dragleave', e => { if (!e.relatedTarget) document.body.classList.remove('drop'); });
addEventListener('drop', e => { e.preventDefault(); document.body.classList.remove('drop'); openFile(e.dataTransfer.files[0]); });
$('genre').onfocus = e => { e.target.value = ''; };   // 비워야 전체 목록이 나온다
$('genre').onblur = () => { $('genre').value = genre; };
$('genre').onchange = async e => {
  const name = e.target.value.trim().toLowerCase();
  if (!spec.genres.includes(name)) return say('목록에 있는 장르를 고르세요.', true);
  if (name === genre || edited() && !confirm('바꾼 값이 새 장르의 기본값으로 돌아갑니다. 계속할까요?')) return;
  try { await setGenre(name); drawPanel(); refresh(0); } catch (x) { say(x.message, true); }
};
$('wave').onclick = e => { const r = e.target.getBoundingClientRect(); move((e.clientX - r.left) / r.width * song?.duration - +$('length').value / 2); };
$('wave').onkeydown = e => { const d = {ArrowLeft: -5, ArrowRight: 5}[e.key]; if (d) { e.preventDefault(); move(start + d); } };
$('length').onchange = () => move(start);
$('play').onclick = () => setPlaying(!playing);
$('match').onchange = mix;
document.querySelectorAll('[data-ab]').forEach(b => b.onclick = () => { which = b.dataset.ab; mix(); });
$('steps').onclick = e => { const b = e.target.closest('[data-step]'); if (b) { step = b.dataset.step; draw(); drawPanel(); $('steps').querySelector(`[data-step="${step}"]`).focus(); } };
$('steps').onchange = e => {
  const id = e.target.dataset.switch;
  tune.off = e.target.checked ? tune.off.filter(x => x !== id) : [...tune.off, id];
  draw(); $('steps').querySelector(`[data-switch="${id}"]`).focus(); refresh(0);
};
$('panel').addEventListener('input', e => {
  const key = e.target.dataset.key, v = e.target.valueAsNumber;
  if (!key || !Number.isFinite(v)) return;
  tune.values[key] = Math.min(+e.target.max, Math.max(+e.target.min, v));
  $('panel').querySelectorAll(`[data-key="${key}"]`).forEach(x => { if (x !== e.target) x.value = tune.values[key]; });
  if (tune.off.includes(step)) tune.off = tune.off.filter(x => x !== step);   // 만지면 켠다
  draw(); refresh();
});
$('panel').addEventListener('change', e => { if (e.target.dataset.key) e.target.value = tune.values[e.target.dataset.key]; });
$('panel').onclick = e => {
  if (e.target.closest('[data-reset]')) {
    for (const f of spec.steps.find(s => s.id === step).fields) tune.values[f.key] = base.values[f.key];
    tune.off = tune.off.filter(x => x !== step).concat(base.off.includes(step) ? [step] : []);
    draw(); drawPanel(); refresh(0);
  } else if (e.target.closest('[data-study]')) {
    const [what, listen, practice, care] = STUDY[step];
    $('study').innerHTML = `<h2>${spec.steps.find(s => s.id === step).name}</h2><p>${what}</p><h3>들어 볼 것</h3><p>${listen}</p><h3>해 보기</h3><p>${practice}</p><h3>조심할 것</h3><p>${care}</p><form method="dialog"><button class="btn primary">닫기</button></form>`;
    $('study').showModal();
  }
};
$('fix').onclick = () => {
  for (const i of song.issues) { Object.assign(tune.values, i.values); tune.off = tune.off.filter(x => x !== i.step); }
  step = song.issues.find(i => i.step).step; draw(); drawPanel(); refresh(0);
};
$('render').onclick = async () => {
  const b = $('render'), from = Date.now(), label = b.textContent;
  b.disabled = true;
  const clock = setInterval(() => { b.textContent = `만드는 중 ${Math.round((Date.now() - from) / 1000)}초`; }, 500);
  try {
    const r = await (await post('render', body())).json();
    say(''); $('status').innerHTML = `${r.lufs.toFixed(1)} LUFS · 피크 ${r.peak.toFixed(1)} dB${r.issues.length ? ' · 남은 진단: ' + r.issues.join(', ') : ''} <a href="/api/output/${encodeURIComponent(r.file)}" download title="${esc(r.path)}">${esc(r.file)}</a>`;
  } catch (e) { say(e.message, true); }
  finally { clearInterval(clock); b.textContent = label; b.disabled = !song; }
};
addEventListener('keydown', e => {
  if ($('study').open || e.target.matches('input:not([type=range],[type=checkbox]), select')) return;
  if (e.code === 'Space' && !e.target.matches('button, input')) { e.preventDefault(); setPlaying(!playing); }
  if (e.code === 'KeyS' && !e.ctrlKey) { which = which === 'after' ? 'before' : 'after'; mix(); }
});
new ResizeObserver(() => { drawWave(); drawGraph(); }).observe(document.body);

try {
  spec = await (await api('spec')).json();
  $('genres').innerHTML = spec.genres.map(g => `<option value="${esc(g)}">`).join('');
  await setGenre('pop'); drawPanel(); say('');
} catch (e) { say(e.message, true); }

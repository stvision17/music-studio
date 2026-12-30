// 사운드 튜너 화면: 원본을 들으며 Bitwize 값을 만지고 완성본으로 만든다. 계산은 서버의 /api/tuner가 한다.
import {esc} from './views.js?v=153';
import {STUDY} from './tuner-study.js?v=153';

const TOOLS = {stems: '스템별 다듬기', check: '측정·검사', match: '기준곡', album: '여러 곡 음량', stream: '재생 예측'};
const NEW = ['stems', 'album'];   // 서버가 아직 모르면 숨긴다
const PLAY = 'M8 5v14l11-7z', PAUSE = 'M7 5h4v14H7zM13 5h4v14h-4z';
const num = (v, d = 1, sign = false) => v == null ? '–' : (sign && v > 0 ? '+' : '') + v.toFixed(d);
const MARKUP = `<div class="tuner">
  <canvas id="tn-wave" tabindex="0" role="slider" aria-label="들을 구간"></canvas>
  <div class="tn-head"><div class="tn-diag"><span id="tn-issues"></span><button id="tn-fix" class="btn small" hidden>진단대로 맞추기</button></div>
    <label>장르 <input id="tn-genre" type="text" list="tn-genres" autocomplete="off"></label><datalist id="tn-genres"></datalist>
    <button id="tn-render" class="btn primary" data-action="tuner-render" data-problem="1" disabled>완성본 만들기</button></div>
  <div class="tn-main">
    <nav id="tn-steps" aria-label="튜닝 단계"></nav>
    <section class="tn-graph"><div class="tn-graph-head"><label title="EQ와 작동 기준을 곡의 선 위에 겹쳐 봅니다"><input id="tn-over" type="checkbox"> 겹쳐 보기</label>
      <div class="tn-legend"><span class="o">원본</span><span class="t">튜닝</span><span class="c" title="음량을 맞춰 견줬을 때 원본보다 작아진 높이">줄어든 곳</span><span class="b" title="음량을 맞춰 견줬을 때 원본보다 커진 높이">커진 곳</span><span class="r" hidden>기준곡</span><span class="e">EQ</span></div></div>
      <canvas id="tn-graph" role="img" aria-label="원본과 튜닝의 주파수 비교"></canvas><canvas id="tn-when" role="img" hidden></canvas></section>
    <section id="tn-panel" aria-label="단계 조절"></section>
  </div>
  <div class="tn-foot">
    <button id="tn-play" disabled aria-label="재생"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="${PLAY}"/></svg></button>
    <div class="tn-ab" role="group" aria-label="비교"><button data-tn-ab="before" aria-pressed="false">원본</button><button data-tn-ab="after" aria-pressed="true">튜닝</button><button data-tn-ab="cut" aria-pressed="false" disabled>깎인 소리</button></div>
    <label><input id="tn-match" type="checkbox" checked> 음량 맞춰 비교</label>
    <label>구간 <select id="tn-length"><option value="8">8초</option><option value="12" selected>12초</option><option value="20">20초</option></select></label>
    <label>듣기 <select id="tn-room"><option value="stereo">스테레오</option><option value="mono">한 스피커</option><option value="side">좌우 차이만</option><option value="phone">휴대폰 느낌</option><option value="aac">블루투스(AAC)</option></select></label>
    <table id="tn-meters"><thead><tr><th></th><th>음량</th><th>피크</th><th title="좌우가 닮은 정도. 1이면 같고, 0보다 작으면 서로 지웁니다">위상</th><th title="한 스피커로 합칠 때 줄어드는 크기">모노</th></tr></thead><tbody></tbody></table>
    <span id="tn-status" role="status" aria-live="polite"></span>
  </div>
  <input id="tn-refFile" type="file" accept="audio/*,.wav,.mp3,.flac,.m4a" hidden><input id="tn-stemFile" type="file" multiple accept="audio/*,.wav,.mp3,.flac,.m4a" hidden>
</div>`;

// hooks: ask(제목, 줄들, 단추), openDialog(html), startJob(종류, 내용, 곡), openTrack(곡), library() → {references, tracks, tools: 서버가 새 도구를 아는지}
export function createTuner({ask, openDialog, startJob, openTrack, library}) {
let root = null, track = null, spec = null, song = null, genre = 'pop', base = null, tune = null, step = 'low', view = null;
let refer = null, done = null, doneFor = '', loadingDone = '', sent = '', failed = false;   // 기준곡, 지금 완성본의 측정값과 그 파일
let start = 0, which = 'after', ctx = null, nodes = null, t0 = 0, playing = false, busy = false, dirty = false, timer, opening = 0;
let coded = false;   // 지금 미리듣기가 AAC를 거친 소리인지
let picked = new Set(), anchor = '', compared = null, comparing = false, leveling = null;   // 여러 곡: 고른 곡, 기준, 결과, 재는 중, 맞추려고 여는 곡
const $ = id => root.querySelector('#tn-' + id);
const shown = () => !!root?.isConnected;

function say(text, error = false) { if (shown()) { $('status').textContent = text; $('status').classList.toggle('error', error); } }
async function api(path, options = {}) {
  let r;
  try { r = await fetch('/api/tuner/' + path, {...options, headers: {'X-Studio-Request': '1', ...options.headers}}); } catch { throw Error('서버에 연결하지 못했습니다.'); }
  if (!r.ok) { const d = (await r.json().catch(() => ({}))).detail; throw Error(typeof d === 'string' ? d : '요청을 처리하지 못했습니다.'); }
  return r;
}
const get = async path => (await api(path)).json();
const post = (path, body) => api(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
const stemmed = () => !!Object.keys(tune?.stems || {}).length;
const settings = () => ({genre, values: tune.values, off: tune.off, ...(stemmed() && {stems: tune.stems})});
const saveKey = () => `tuner:${song.id}:${song.source}`;
const mark = s => JSON.stringify(s || null);
const keep = () => { try { localStorage.setItem(saveKey(), JSON.stringify({...settings(), made: mark(song.saved)})); } catch {} };
const plain = s => JSON.stringify([Object.entries(s.values).sort(), [...s.off].sort(), Object.entries(s.stems || {}).sort()]);
const same = (a, b) => plain(a) === plain(b);
// 지금 완성본이 이 화면의 값으로 만든 것인지(튜너로 만든 완성본만 견준다)
const outdated = () => { const made = track?.master_engine === 'tuner' && track.tuner_settings; return made && !made.follow && tune && !(made.genre === genre && same({...made, values: {...base.values, ...made.values}}, tune)); };   // 그때 없던 값은 기본값으로 만든 것이다

const mine = v => Object.fromEntries(Object.entries(v).filter(([k]) => k[0] === 'm' || k === 'p.soften'));   // 스템을 켜고 꺼도 그대로 두는 값
const usable = (list, kinds = {}) => Object.fromEntries((list || []).filter(s => s.fits).map(s => [s.id, kinds[s.id] || s.kind]));

// ── 곡·장르 ──
async function setGenre(name, saved, stems = saved?.stems || {}) {
  const next = await get(`preset?genre=${encodeURIComponent(name)}${Object.keys(stems).length ? '&stems=true' : ''}`);
  if (!shown()) return;
  base = next; genre = name; $('genre').value = name;
  tune = {...(saved ? {values: {...base.values, ...saved.values}, off: [...saved.off]} : structuredClone(base)), stems};
  draw();
}
async function open(t) {
  const my = ++opening; if (leveling?.id !== t.id) leveling = null;
  stop(); track = t; song = view = done = null; doneFor = sent = ''; failed = false; allow(false); $('play').disabled = true;
  say('곡을 읽고 진단하는 중…'); drawWave(); drawGraph(); meters(); if (tune) { draw(); drawPanel(); }
  try {
    await new Promise(r => setTimeout(r, 250));   // 목록을 훑고 지나가는 곡은 서버에 재 달라고 하지 않는다
    if (my !== opening || !shown()) return;
    if (!spec?.stems) spec = await get('spec');
    if (my !== opening || !shown()) return;
    $('genres').innerHTML = spec.genres.map(g => `<option value="${esc(g)}">`).join('');
    const opened = await get('tracks/' + t.id);
    if (my !== opening || !shown()) return;
    let saved = null;
    try { saved = JSON.parse(localStorage.getItem(`tuner:${opened.id}:${opened.source}`)); } catch {}
    if (saved?.made !== mark(opened.saved)) saved = opened.saved;   // 다른 기기에서 새로 완성했으면 여기 남은 옛 값 대신 그 값
    // 다른 기기에서 스템을 더하거나 뺐으면 지금 있는 스템으로 맞춘다. 하나도 없으면 원본으로 돌아가고 마스터링 값만 남긴다
    if (Object.keys(saved?.stems || {}).length) { const stems = usable(opened.stems, saved.stems); saved = {...saved, stems, ...(!Object.keys(stems).length && {values: mine(saved.values)})}; }
    await setGenre(saved && spec.genres.includes(saved.genre) ? saved.genre : opened.genre, saved);
    if (my !== opening || !shown()) return;
    song = opened; start = Math.max(0, Math.min(song.duration * .4, song.duration - +$('length').value));
    for (const s of song.stems || []) s.kind = tune.stems[s.id] || s.kind;
    allow(true); draw(); drawPanel(); refresh(0);
    if (leveling?.id === t.id) level(leveling);
  } catch (e) { if (my === opening) { failed = true; say(`${e.message} ‘사운드 튜너’를 다시 누르면 다시 엽니다.`, true); } }
}
// 진행 중인 작업이 끝날 때까지는 작업실이 단추를 잠근다(data-problem은 '곡을 못 연 상태')
function allow(on) { const b = $('render'); if (on) delete b.dataset.problem; else b.dataset.problem = '1'; if (!b.dataset.busyDisabled) b.disabled = !on; }

// ── 미리듣기: 한 번에 하나만 만들고, 그 사이 바뀌면 끝난 뒤 한 번 더 ──
function refresh(wait = 250) {
  if (!song) return;
  keep();
  clearTimeout(timer); timer = setTimeout(run, wait);
  if (step === 'check' || step === 'stream') drawPanel();
}
async function run() {
  if (busy) { dirty = true; return; }
  if (!song || !shown()) return;
  busy = true; dirty = false; say('소리를 만드는 중…');
  const id = song.id;
  try {
    const buffer = await (await post(`tracks/${id}/preview`, {...settings(), start, length: +$('length').value, ...($('room').value === 'aac' && {aac: true})})).arrayBuffer();
    if (song?.id !== id || !shown()) return;
    const size = new DataView(buffer).getUint32(0, true), info = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, size)));
    const moved = !view || view.start !== info.start || view.frames !== info.frames;
    view = info;
    load(new Int16Array(buffer, 4 + size), info, moved);
    $('play').disabled = false; say(info.fit != null && info.fit < .75 ? '스템을 합친 소리가 원본과 다릅니다. 빠진 스템이 있거나 시작 위치가 어긋났는지 확인하세요.' : ''); meters(); drawGraph(); drawWave();
  } catch (e) { say(e.message, true); if (stemmed()) await resync(id).catch(() => {}); }
  finally { busy = false; if (dirty && song) run(); }
}

// 다른 탭·기기에서 스템을 바꿨으면 목록을 새로 받아 다시 만든다
async function resync(id) {
  const now = (await get('tracks/' + id)).stems || [];
  if (song?.id !== id || !shown() || JSON.stringify(now.map(s => [s.id, s.fits])) === JSON.stringify(song.stems.map(s => [s.id, s.fits]))) return;
  for (const s of now) s.kind = tune.stems[s.id] || s.kind;
  song.stems = now; await useStems(now.some(s => s.fits), true);
}

// ── 듣기 환경: 귀로 확인할 때만 쓰고 완성본에는 들어가지 않는다 ──
let rooms = null;
function room() {
  if (rooms) return rooms.input;
  const input = ctx.createGain(), node = (type, set) => { const n = ctx.createBiquadFilter(); n.type = type; for (const k in set) n[k].value = set[k]; return n; };
  const one = () => { const g = ctx.createGain(); g.channelCount = 1; g.channelCountMode = 'explicit'; g.channelInterpretation = 'speakers'; return g; };   // 좌우를 반씩 더해 하나로
  const chain = (...n) => { n.reduce((a, b) => a.connect(b), input); const out = ctx.createGain(); out.gain.value = 0; n.at(-1).connect(out).connect(ctx.destination); return out; };
  const split = ctx.createChannelSplitter(2), left = ctx.createGain(), right = ctx.createGain(), side = ctx.createGain();
  left.gain.value = .5; right.gain.value = -.5; input.connect(split); split.connect(left, 0); split.connect(right, 1); left.connect(side); right.connect(side); side.gain.value = 0; side.connect(ctx.destination);
  rooms = {input, outs: {stereo: chain(ctx.createGain()), mono: chain(one()), side,
    // 작은 스피커 흉내: 낮은 소리가 거의 없고 2~4kHz가 도드라진다. 실제 기기를 잰 값은 아니다
    phone: chain(one(), node('highpass', {frequency: 380}), node('highpass', {frequency: 380}), node('peaking', {frequency: 2800, gain: 4, Q: .8}), node('lowpass', {frequency: 11000}))}};
  hear();
  return input;
}
function hear() { if (rooms) for (const [k, out] of Object.entries(rooms.outs)) out.gain.setTargetAtTime(k === ($('room').value === 'aac' ? 'stereo' : $('room').value) ? 1 : 0, ctx.currentTime, .01); }

// ── 재생: 원본·튜닝·깎인 소리를 같은 시각에 돌리고 볼륨만 바꾼다 ──
function load(pcm, info, moved) {
  ctx ??= new AudioContext();
  if (!playing) ctx.suspend();
  const now = ctx.currentTime, length = info.frames / info.rate, offset = moved || !nodes ? 0 : (now - t0) % length;
  release(now);
  t0 = now - offset; nodes = {};
  ['before', 'after', 'cut'].slice(0, info.sounds).forEach((kind, k) => {
    const b = ctx.createBuffer(2, info.frames, info.rate);
    for (let c = 0; c < 2; c++) { const out = b.getChannelData(c), at = k * info.frames * 2 + c; for (let i = 0; i < info.frames; i++) out[i] = pcm[at + i * 2] / 32767; }
    const source = ctx.createBufferSource(), gain = ctx.createGain();
    source.buffer = b; source.loop = true; gain.gain.value = 0;
    source.connect(gain).connect(room()); source.start(now, offset);
    nodes[kind] = {source, gain};
  });
  mix();
}
function release(now) {
  if (nodes) for (const n of Object.values(nodes)) {
    if (playing) { n.gain.gain.setTargetAtTime(0, now, .01); n.source.stop(now + .08); }
    else { n.source.disconnect(); n.gain.disconnect(); n.source.buffer = null; }   // 멈춘 동안에는 예약한 정지가 오지 않아 소리가 메모리에 쌓인다
  }
}
function mix() {
  const none = !tune || tune.off.includes('soft') || !tune.values['p.soften'];
  if (none && which === 'cut') which = 'after';
  root.querySelector('[data-tn-ab=cut]').disabled = none;
  root.querySelectorAll('[data-tn-ab]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.tnAb === which)));
  if (!nodes || !view) return;
  const a = view.before.lufs, b = view.after.lufs, quiet = Math.min(a, b);   // 큰 쪽을 작은 쪽에 맞춘다(찌그러짐 없음)
  for (const kind in nodes) {   // 깎인 소리는 튜닝과 같은 비율이라야 크기를 견줄 수 있다
    const level = $('match').checked && a != null && b != null ? 10 ** ((quiet - (kind === 'before' ? a : b)) / 20) : 1;
    nodes[kind].gain.gain.setTargetAtTime(kind === which ? level : 0, ctx.currentTime, .01);
  }
}
function setPlaying(on) {
  if (!nodes) return;
  playing = on; on ? ctx.resume() : ctx.suspend();
  if (!shown()) return;
  $('play').querySelector('path').setAttribute('d', on ? PAUSE : PLAY); $('play').setAttribute('aria-label', on ? '일시 정지' : '재생');
  if (on) requestAnimationFrame(tick);
}
function stop() { clearTimeout(timer); if (nodes) { setPlaying(false); release(ctx.currentTime); nodes = null; } }
function tick() { if (playing && shown()) { drawWave(); if (!$('when').hidden) drawWhen(); requestAnimationFrame(tick); } }

// ── 화면 ──
// 울림 자르기는 권장값보다 높아도 해결된 것이다(두 진단이 서로 다른 값을 권한다)
const fixed = i => i.step && !tune.off.includes(i.step) && Object.entries(i.values).every(([k, v]) => k === 'p.highpass_cutoff' ? tune.values[k] >= v : tune.values[k] === v);
function draw() {
  if (!tune || !spec) return;
  mix();
  const row = (id, name, cls, rest = '') => `<div class="tn-step ${id === step ? 'on' : ''} ${cls}"><button data-tn-step="${id}" ${id === step ? 'aria-current="true"' : ''}>${name}</button>${rest}</div>`;
  $('steps').innerHTML = spec.steps.map(s => {
    const off = tune.off.includes(s.id), changed = s.fields.some(f => tune.values[f.key] !== base.values[f.key]) || off !== base.off.includes(s.id);
    return row(s.id, s.name + (changed ? ' <span class="edited" title="기본값에서 바뀜">●</span>' : ''), off ? 'bypass' : '', s.fixed ? '' : `<input type="checkbox" data-tn-switch="${s.id}" ${off ? '' : 'checked'} aria-label="${s.name} 켜기">`);
  }).join('') + `<div class="tn-tools">${Object.entries(TOOLS).filter(([id]) => library().tools || !NEW.includes(id)).map(([id, name]) => row(id, name, '')).join('')}</div>`;
  // 진단은 원본 기준이라 그대로 두고, 값을 맞춘 진단은 흐리게 하며 무엇을 어떻게 맞췄는지 옆에 적는다
  const issues = song?.issues || [];
  const how = i => Object.keys(i.values).map(k => { const f = spec.steps.flatMap(s => s.fields).find(f => f.key === k); return `${f.label} ${tune.values[k]}${f.unit}`; }).join(', ');
  $('issues').innerHTML = !song ? '' : stemmed() ? '진단: 스템마다 재서 자동으로 맞춥니다' : issues.length ? `진단 ${issues.map(i => fixed(i) ? `<b class="done">${i.name} ✓</b> ${how(i)}` : `<b>${i.name}</b>`).join('')}` : '진단: 눈에 띄는 문제 없음';
  $('fix').hidden = stemmed() || !issues.some(i => i.step && !fixed(i));
}
// 지금 완성본은 '측정·검사'나 '재생 예측'을 볼 때 한 번만 잰다
async function loadDone() {
  const file = track?.master || '';
  if (!file || doneFor === file || loadingDone === file) return;
  loadingDone = file;
  try { const m = await get(`tracks/${track.id}/master`); if (track?.master === file) { done = m; doneFor = file; } }
  catch (e) { if (track?.master === file) { doneFor = file; done = null; say(e.message, true); } }
  finally { loadingDone = ''; if (shown() && song && (step === 'check' || step === 'stream')) drawPanel(); }
}
const wait = () => track?.master && doneFor !== track.master ? '<p>지금 완성본을 재는 중…</p>' : '';
const old = () => outdated() ? '<p>값을 바꿨습니다. 완성본에 넣으려면 ‘완성본 만들기’를 누르세요.</p>' : '';
const PANELS = {
  stems() {
    const list = song?.stems || [], add = `<button class="btn wide" data-tn-stems ${song ? '' : 'disabled'}>스템 파일 넣기</button>`;
    if (!list.length) return `<p>보컬·드럼·베이스처럼 나눠 받은 파일을 넣으면 악기마다 따로 다듬어 합칩니다.</p>${add}`;
    const used = list.filter(s => s.fits), kinds = [...new Set(used.map(s => s.kind))];
    return `<label class="tn-pick"><input id="tn-stemUse" type="checkbox" ${stemmed() ? 'checked' : ''} ${used.length ? '' : 'disabled'}> 스템으로 만들기</label>
      <ul class="tn-files">${list.map(s => `<li><span title="${esc(s.name)}">${esc(s.name)}</span>${s.fits ? `<select data-tn-kind="${s.id}" aria-label="${esc(s.name)} 악기">${Object.entries(spec.stems || {}).map(([k, n]) => `<option value="${k}" ${k === s.kind ? 'selected' : ''}>${n}</option>`).join('')}</select>` : '<em>음원이 바뀜</em>'}<button data-tn-unstem="${s.id}" aria-label="${esc(s.name)} 빼기" title="빼기"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg></button></li>`).join('')}</ul>
      ${stemmed() ? kinds.map(k => field({key: 's.' + k, label: spec.stems[k] + ' 크기', min: -12, max: 12, step: .5, unit: 'dB'})).join('') : ''}${add}`;
  },
  album() {
    const all = library().tracks, name = id => esc(all.find(t => t.id === id)?.name || '');
    for (const id of picked) if (!all.some(t => t.id === id)) picked.delete(id);
    if (compared) return `<table class="tn-album"><thead><tr><th>곡</th><th>음량</th><th>차이</th><th></th></tr></thead><tbody>${compared.rows.map(r => `<tr><td title="${name(r.id)}">${name(r.id)}${r.tilt ? `<small>${[['저음', r.d_low], ['보컬', r.d_vocal]].filter(([, v]) => Math.abs(v) > 2).map(([n, v]) => `${n} ${num(v, 1, true)}dB`).join(' ')}</small>` : ''}</td><td>${num(r.lufs)}</td><td class="big">${r.id === compared.anchor ? '기준' : num(r.d_lufs, 1, true)}</td><td>${r.target == null ? '' : `<button class="btn small" data-tn-level="${r.id}">맞추기</button>`}</td></tr>`).join('')}</tbody></table>
      <p>‘맞추기’는 그 곡을 열고 목표 음량${compared.rows.some(r => r.tilt) ? '과 전체 기울기를' : '을'} 기준곡에 맞춥니다. 들어 보고 완성본을 만드세요.</p><div class="tn-next"><button class="btn" data-tn-repick>다시 고르기</button><button class="btn" data-tn-compare ${comparing ? 'disabled' : ''}>다시 견주기</button></div>`;
    return `<div class="tn-next"><button class="btn small" data-tn-all="1">모두 고르기</button><button class="btn small" data-tn-all="">모두 빼기</button></div>
      <ul class="tn-files songs">${all.map(t => `<li><label><input type="checkbox" data-tn-song="${t.id}" ${picked.has(t.id) ? 'checked' : ''}><span title="${esc(t.name)}">${esc(t.name)}</span></label></li>`).join('') || '<li>완성본이 있는 곡이 없습니다.</li>'}</ul>
      <label class="tn-pick">기준 <select id="tn-anchor"><option value="">자동</option>${all.filter(t => picked.has(t.id)).map(t => `<option value="${t.id}" ${t.id === anchor ? 'selected' : ''}>${esc(t.name)}</option>`).join('')}</select></label>
      <button class="btn primary wide" data-tn-compare ${picked.size > 1 && !comparing ? '' : 'disabled'}>완성본 음량 견주기</button>`;
  },
  check() {
    if (!song) return '<p>곡을 열면 측정합니다.</p>';
    loadDone();
    const a = song.measure, b = done?.measure, rows = [['평균 음량', 'lufs', 'LUFS'], ['가장 큰 3초', 'short', 'LUFS'], ['크기 변화', 'lra', 'LU'], ['최고 피크', 'peak', 'dB'], ['피크와 평균의 차', 'plr', 'dB'], ['위상', 'phase', '', 2], ['저음 위상', 'low_phase', '', 2], ['모노로 합치면', 'mono', 'dB']];
    const checks = done?.checks || song.checks, bad = checks.filter(c => !c.ok).length;
    return `<table><thead><tr><th></th><th>원본</th><th>완성본</th></tr></thead><tbody>${rows.map(([name, key, unit, d]) => `<tr><td>${name} <small>${unit}</small></td><td>${num(a[key], d)}</td><td class="big">${b ? num(b[key], d) : '–'}</td></tr>`).join('')}</tbody></table>
      ${wait()}${old()}${track.master ? '<div class="tn-next"><button class="btn" data-download="master">↓ WAV</button><button class="btn primary" data-step="lyrics">다음 · 가사·자막</button></div>' : '<p>완성본을 만들면 옆에 함께 나옵니다.</p>'}
      <h3>${done ? '완성본' : '원본'} 검사 · ${bad ? `살펴볼 것 ${bad}개` : '문제 없음'}</h3><ul class="tn-checks">${checks.map(c => `<li><b class="${c.ok ? 'ok' : 'bad'}">${c.ok ? '✓' : '!'}</b><span>${c.name}</span><span>${c.value}</span>${c.ok ? '' : `<small>${c.advice}</small>`}</li>`).join('')}</ul>`;
  },
  match() {
    const {references, tracks} = library(), option = (kind, id, name) => `<option value="${kind}:${esc(id)}" ${refer?.follow === `${kind}:${id}` ? 'selected' : ''}>${esc(name)}</option>`;
    const pick = `<label class="tn-pick">기준곡 <select id="tn-pick"><option value="">${refer?.file ? esc(refer.name) : '고르기'}</option><optgroup label="내장 기준곡">${references.map(r => option('library', r, r)).join('')}</optgroup><optgroup label="작업실 완성본">${tracks.filter(t => t.id !== track?.id).map(t => option('track', t.id, t.name)).join('')}</optgroup></select></label><button class="btn wide" data-tn-file>파일에서 고르기</button>`;
    if (!refer) return `<p>닮고 싶은 곡을 고르면 그래프에 초록 선으로 겹쳐 보이고, EQ를 그 방향으로 맞출 수 있습니다.</p>${pick}`;
    const a = song?.measure, b = refer.measure;
    return `${pick}<table><thead><tr><th></th><th>내 곡</th><th>기준곡</th></tr></thead><tbody>${[['평균 음량', 'lufs'], ['크기 변화', 'lra'], ['피크와 평균의 차', 'plr'], ['위상', 'phase', 2]].map(([n, k, d]) => `<tr><td>${n}</td><td>${num(a?.[k], d)}</td><td>${num(b[k], d)}</td></tr>`).join('')}</tbody></table>
      <div class="tn-field"><label for="tn-amount">따라가는 정도</label><input id="tn-amount" type="number" min="0" max="100" step="5" value="60"><span>%</span></div>
      <button class="btn primary wide" data-tn-match ${song ? '' : 'disabled'}>톤 맞추기</button><p>EQ 값만 기준곡 쪽으로 옮깁니다.</p>
      ${library().tools ? `<h3>통째로 따라가기</h3><p>왼쪽 단계 값 대신 음색·음량을 기준곡에 그대로 맞춥니다.</p><button class="btn wide" data-action="tuner-follow" ${song ? '' : 'disabled'}>기준곡처럼 완성본 만들기</button>` : ''}`;
  },
  stream() {
    loadDone();
    const list = done?.playback || song?.playback;
    if (!list) return '<p>곡을 열면 계산합니다.</p>';
    return `${wait()}${old()}<p>${done ? '완성본' : '원본'}을 올렸을 때 서비스가 음량을 맞추느라 바꾸는 크기입니다.</p><table><thead><tr><th></th><th>기준</th><th>바뀜</th><th>피크</th></tr></thead><tbody>${list.map(p => `<tr><td>${p.name}${p.official ? '' : ' *'}</td><td>${p.target}</td><td class="big">${num(p.gain, 1, true)}</td><td>${num(p.peak)}${p.limited ? ' 눌림' : ''}</td></tr>`).join('')}</tbody></table><p>* 회사가 발표하지 않은 알려진 값입니다. 작은 곡을 키워 주는지도 자료마다 달라 줄이는 경우만 계산합니다.</p>`;
  },
};
const field = f => `<div class="tn-field"><label for="tn-${f.key}">${f.label}</label><input id="tn-${f.key}" type="number" data-tn-key="${f.key}" min="${f.min}" max="${f.max}" step="${f.step}" value="${tune.values[f.key]}"><span>${f.unit}</span><input type="range" data-tn-key="${f.key}" min="${f.min}" max="${f.max}" step="${f.step}" value="${tune.values[f.key]}" aria-label="${f.label}"></div>`;
function drawPanel() {
  if (!spec || !tune) return;
  if (TOOLS[step]) { $('panel').innerHTML = `<div class="tn-panel-head"><h2>${TOOLS[step]}</h2><button class="btn small" data-tn-study>공부</button></div>${PANELS[step]()}`; return; }
  const s = spec.steps.find(x => x.id === step);
  const more = s.fields.filter(f => f.adv);
  $('panel').innerHTML = `<div class="tn-panel-head"><h2>${s.name}</h2><button class="btn small" data-tn-study>공부</button><button class="btn small" data-tn-reset>기본값</button></div>${s.fields.filter(f => !f.adv).map(field).join('')}${more.length ? `<details><summary>자세히</summary>${more.map(field).join('')}</details>` : ''}`;
}
function meters() {
  const n = v => v == null ? '–' : v.toFixed(1);
  $('meters').tBodies[0].innerHTML = view ? [['원본', view.before], ['튜닝', view.after]].map(([k, v]) => `<tr><th>${k}</th><td>${n(v.lufs)} LUFS</td><td>${n(v.peak)} dB</td><td>${num(v.phase, 2)}</td><td>${n(v.mono)} dB</td></tr>`).join('') : '';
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
const PRESS = ['comp', 'band', 'deess'];   // 기준(Threshold)을 넘을 때만 누르는 단계
const pressing = () => PRESS.includes(step) && view?.limits ? view.limits.filter(v => v.step === step) : [];
const amount = v => v.over ? `${v.over}%` : v.when.some(db => db >= .1) ? '1% 미만' : '';   // 아주 짧게 눌린 것도 띠에 보이므로 글자도 맞춘다
const minus = v => String(v).replace('-', '−');
function drawGraph() {
  drawWhen();   // 시간 띠가 나오면 그래프 칸이 줄어드므로 먼저 그린다
  const [g, w, h] = surface('graph'), L = 34, B = 20, H = h - B, x = f => L + Math.log(f / 20) / Math.log(1000) * (w - L);
  g.fillStyle = '#b8b2a5'; g.strokeStyle = '#343a45'; g.lineWidth = 1;
  for (const f of [50, 100, 200, 500, 1000, 2000, 5000, 10000]) { g.beginPath(); g.moveTo(x(f), 0); g.lineTo(x(f), H); g.stroke(); g.textAlign = 'center'; g.fillText(f < 1000 ? f : f / 1000 + 'k', x(f), h - 4); }
  // 따로 볼 때 EQ는 가운데가 0dB, 위아래 12dB. 겹쳐 볼 때는 곡의 선과 같은 눈금(세로 70dB)을 쓴다
  const y = v => H / 2 - v / 12 * (H / 2), over = $('over').checked;
  g.textAlign = 'left';
  if (over) for (let v = 10; v < 70; v += 10) { g.beginPath(); g.moveTo(L, v / 70 * H); g.lineTo(w, v / 70 * H); g.stroke(); }
  if (over) g.fillText('한 칸 10dB', L + 6, H - 6);
  else for (const v of [-6, 0, 6]) { g.strokeStyle = v ? '#343a45' : '#5b6270'; g.beginPath(); g.moveTo(L, y(v)); g.lineTo(w, y(v)); g.stroke(); g.fillText((v > 0 ? '+' : '') + v, 4, y(v) + 4); }
  if (!view) return;
  const N = view.curve.length, hz = i => 20 * 1000 ** (i / (N - 1)), X = i => x(hz(i)), top = Math.max(...view.before.spectrum, ...view.after.spectrum, ...(refer?.spectrum || [])) + 4;
  g.save(); g.beginPath(); g.rect(L, 0, w - L, H); g.clip();
  // 꺾이는 모서리만 둥글린다(그릴 때만. 측정값과 톤 맞추기는 그대로): 이웃과 살짝 섞고 점 사이 가운데를 곡선으로 잇는다
  const round = values => values.map((v, i) => (values[Math.max(0, i - 1)] + 2 * v + values[Math.min(N - 1, i + 1)]) / 4);
  const line = (values, color, Y, width) => {
    const v = round(values);
    g.strokeStyle = color; g.lineWidth = width; g.beginPath(); g.moveTo(X(0), Y(v[0]));
    for (let i = 1; i < N - 1; i++) g.quadraticCurveTo(X(i), Y(v[i]), (X(i) + X(i + 1)) / 2, (Y(v[i]) + Y(v[i + 1])) / 2);
    g.lineTo(X(N - 1), Y(v[N - 1])); g.stroke();
  };
  const S = v => (top - v) / 70 * H, before = round(view.before.spectrum), after = round(view.after.spectrum);
  // 원본과 튜닝 사이를 칠한다: 작아진 곳은 붉게, 커진 곳은 노랗게
  const between = (edge, color) => { g.beginPath(); before.forEach((v, i) => g.lineTo(X(i), S(v))); for (let i = N - 1; i >= 0; i--) g.lineTo(X(i), S(edge(before[i], after[i]))); g.closePath(); g.fillStyle = color; g.fill(); };
  between(Math.min, '#e8877b80'); between(Math.max, '#e7b45a4d');
  if (over) drawLimits(g, x, S, w, L, H);
  if (refer) line(refer.spectrum, '#8fc79a', S, 1.5);
  line(view.before.spectrum, '#969ca8', S, 1.5); line(view.after.spectrum, '#e7b45a', S, 2);
  if (!over) line(view.curve, '#7fa6d6', y, 2);
  else {
    // EQ가 0dB인 자리를 원본의 큰 흐름(위아래 1옥타브 평균, 점선)에 맞춘다
    const s = view.before.spectrum, last = N - 1, out = i => i < 0 ? 2 * s[0] - s[-i] : i > last ? 2 * s[last] - s[2 * last - i] : s[i];   // 양 끝에서도 기울기를 잇는다
    const flow = s.map((_, i) => { let sum = 0; for (let k = -12; k <= 12; k++) sum += out(i + k); return sum / 25; });
    g.setLineDash([3, 4]); line(flow, '#7fa6d6', S, 1); g.setLineDash([]); line(flow.map((v, i) => v + view.curve[i]), '#7fa6d6', S, 2);
  }
  // 많이 달라진 자리 셋에 크기를 적는다
  const change = round(after.map((v, i) => v - before[i])), spots = [];
  const size = i => hz(i) > 28 && hz(i) < 16000 ? Math.abs(change[i]) : 0;   // 울림 자르기처럼 끝으로 갈수록 커지는 변화는 끝에 적는다
  for (let i = 1; i < N - 1; i++) if (size(i) >= .8 && size(i) >= size(i - 1) && size(i) > size(i + 1)) spots.push([i, change[i]]);
  const chosen = [];
  for (const spot of spots.sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]))) if (chosen.length < 3 && chosen.every(c => Math.abs(X(c[0]) - X(spot[0])) > 64)) chosen.push(spot);
  g.textAlign = 'center';
  for (const [i, v] of chosen) {
    const text = (v > 0 ? '+' : '−') + Math.abs(v).toFixed(1) + 'dB', at = Math.min(w - 26, Math.max(L + 26, X(i))), Y = Math.min(H - 8, Math.max(14, S(after[i]) + (v < 0 ? 20 : -12)));
    g.fillStyle = '#22262dcc'; g.fillRect(at - 25, Y - 12, 50, 16); g.fillStyle = v < 0 ? '#ffb3a8' : '#f3cd86'; g.fillText(text, at, Y);
  }
  g.restore();
}
// 겹쳐 볼 때 고른 단계의 작동 기준. 기준은 주파수가 아니라 그 순간의 크기와 견주므로, 그 단계가 받은 소리의 크기 범위(상자)를
// 튜닝 선의 가장 솟은 곳에 맞춰 놓고 기준선을 긋는다. 상자와 기준선 사이의 간격은 실제 dB다
function drawLimits(g, x, S, w, L, H) {
  const list = pressing();
  list.forEach((v, k) => {
    const a = x(v.low) + 3, b = Math.min(w, x(v.high)) - 3, first = step === 'comp' && !k;   // 1차·2차는 둘 다 전체를 누르므로 이름만 왼쪽·오른쪽 끝에 나눠 적는다
    const peak = Math.max(...view.after.spectrum.filter((_, i, s) => { const f = 20 * 1000 ** (i / (s.length - 1)); return f >= v.low && f <= v.high; }));
    const loud = step === 'comp' ? Math.max(...list.map(u => u.loud)) : v.loud;   // 1차·2차는 같은 자리에 그리므로 한 자로 맞춰야 두 기준선의 간격도 실제 dB다
    const at = db => S(peak + db - loud), hit = at(v.threshold), Y = Math.min(H - 2, Math.max(2, hit));   // 기준이 그래프 밖이면 가장자리에 점선으로
    g.fillStyle = '#ece7dc1a'; g.fillRect(a, at(v.loud), b - a, at(v.quiet) - at(v.loud));
    g.strokeStyle = '#e8877b'; g.lineWidth = 2; g.setLineDash(Y === hit ? [] : [6, 5]); g.beginPath(); g.moveTo(a, Y); g.lineTo(b, Y); g.stroke(); g.setLineDash([]);
    const text = b - a > 110 ? `${v.name} 기준 ${minus(v.threshold)}dB` : v.name;
    g.fillStyle = '#ffb3a8'; g.textAlign = first ? 'left' : 'right'; g.fillText(text, first ? a + 4 : b - 4, Y < 18 ? Y + 14 : Y - 5); g.textAlign = 'left';
  });
}
// 언제 눌리나: 듣는 구간의 파형 위에, 눌린 순간을 눌린 만큼 위에서 아래로 붉게 덮는다
function drawWhen() {
  const list = pressing(), box = $('when'), off = PRESS.includes(step) && view?.limits && !list.length;
  box.hidden = !list.length && !off;
  if (box.hidden) return;
  box.style.height = Math.max(1, list.length) * 34 + 'px';
  const [g, w] = surface('when');
  g.fillStyle = '#b8b2a5';
  if (off) { g.fillText('지금 작동하지 않는 단계입니다', 34, 21); return; }
  const wide = w > 480, L = wide ? 124 : 46, R = w - (wide ? 124 : 84), most = Math.max(3, ...list.flatMap(v => v.when));
  const p = song?.waveform || [], from = view.start / (song?.duration || 1) * p.length, count = view.frames / view.rate / (song?.duration || 1) * p.length;
  list.forEach((v, k) => {
    const y = k * 34 + 4, H = 26, step = (R - L) / v.when.length;
    g.fillStyle = '#1b1e24'; g.fillRect(L, y, R - L, H);
    g.fillStyle = '#5b6270'; for (let x = 0; x < R - L; x += 3) { const a = Math.max(1, (p[Math.floor(from + x / (R - L) * count)] || 0) * H * .9); g.fillRect(L + x, y + (H - a) / 2, 2, a); }
    g.fillStyle = '#e8877bcc'; v.when.forEach((db, i) => { if (db >= .1) g.fillRect(L + i * step, y, step + .5, Math.max(2, db / most * H)); });
    g.fillStyle = '#ece7dc'; g.textAlign = 'left'; g.fillText(wide ? `${v.name} 기준 ${minus(v.threshold)}dB` : v.name, 4, y + 17);
    g.textAlign = 'right'; g.fillText(!amount(v) ? '누르지 않음' : v.over ? `${amount(v)}${wide ? ' 동안 평균' : ''} −${v.cut}dB` : amount(v), w - 4, y + 17);
  });
  if (nodes) { g.fillStyle = '#fff'; g.fillRect(L + (ctx.currentTime - t0) % (view.frames / view.rate) / (view.frames / view.rate) * (R - L), 0, 1.5, list.length * 34); }
  box.setAttribute('aria-label', `눌리는 순간. ${list.map(v => `${v.name}: ${amount(v) ? `${amount(v)} 동안 평균 ${v.cut}dB 줄임` : '누르지 않음'}`).join(', ')}`);
}

// ── 조작 ──
function move(to) { if (!song) return; start = Math.max(0, Math.min(to, song.duration - +$('length').value)); drawWave(); refresh(); }
// 스템을 켜고 끈다. 켜면 악기마다 다듬으므로 전체 EQ 값은 0에서, 끄면 장르 기본값에서 다시 시작한다. 마스터링 값은 그대로 둔다
async function useStems(on, sure = false) {
  const id = song.id, old = tune, stems = on ? usable(song.stems) : {};
  if (on && stemmed()) { tune.stems = stems; draw(); drawPanel(); refresh(0); return; }
  const edited = JSON.stringify({...old.values, ...mine(base.values)}) !== JSON.stringify({...base.values, ...mine(base.values)});
  if (!sure && edited && !await ask(on ? '스템별로 다듬을까요?' : '원본으로 돌아갈까요?', ['직접 바꾼 EQ 값이 기본값으로 돌아갑니다. 음량·컴프레서 값은 그대로입니다.'], '바꾸기')) return drawPanel();
  if (song?.id !== id || !shown()) return;
  await setGenre(genre, null, stems);
  if (song?.id !== id || !shown()) return;
  Object.assign(tune.values, mine(old.values)); tune.off = [...old.off];
  draw(); drawPanel(); refresh(0);
}
async function addStems(files) {
  const id = song.id, name = track.name, here = () => song?.id === id && shown(), failures = []; let added = 0;
  for (const [k, file] of files.entries()) {   // 다른 곡으로 옮겨도 나머지를 마저 넣는다
    if (here()) say(`스템 넣는 중 ${k + 1}/${files.length} · ${file.name}`);
    const form = new FormData(); form.append('file', file);
    try {
      const list = await (await api(`tracks/${id}/stems`, {method: 'POST', body: form})).json();
      if (!here()) continue;
      for (const s of list) s.kind = song.stems.find(x => x.id === s.id)?.kind || s.kind;   // 여기서 고친 악기는 그대로
      song.stems = list; added++;
    } catch (x) { failures.push(`${file.name}: ${x.message}`); }
  }
  if (here()) { say(''); if (step === 'stems') drawPanel(); if (added) await useStems(true); }
  if (failures.length) openDialog(`<h2>넣지 못한 스템 · ${esc(name)}</h2>${failures.map(f => `<p>${esc(f)}</p>`).join('')}`);
}
async function compare() {
  comparing = true; drawPanel();
  try {
    const ids = [...picked];
    for (const [k, id] of ids.entries()) { say(`완성본 재는 중 ${k + 1}/${ids.length}`); await get(`tracks/${id}/signature`); if (!shown()) return; }
    const found = await (await post('album', {tracks: ids, anchor: picked.has(anchor) ? anchor : null})).json();
    if (!shown()) return;
    // 완성본에 이미 든 기울기에 더해야 하므로 만들 때 값을 적어 둔다
    for (const r of found.rows) { const t = library().tracks.find(t => t.id === r.id), s = t?.master_engine === 'tuner' && t.tuner_settings; r.made = s && !s.follow && !s.off.includes('high') && s.values['m.tilt_db'] || 0; }
    compared = found; say('');
  } catch (x) { say(x.message, true); }
  finally { comparing = false; if (shown() && step === 'album') drawPanel(); }
}
function level(to) {
  leveling = null;
  // 밖에서 마스터링을 끝낸 음원은 이미 다듬은 소리다. 음량(과 기울기)만 바꾸고 다른 단계는 거치지 않는다
  if (track.premastered && track.master_engine === 'external') tune.off = spec.steps.filter(s => !s.fixed).map(s => s.id);
  tune.values['m.target_lufs'] = to.target;
  if (to.tilt) {
    if (tune.off.includes('high')) for (const f of spec.steps.find(s => s.id === 'high').fields) if (f.neutral != null) tune.values[f.key] = f.neutral;   // 꺼 둔 고음 값은 되살리지 않는다
    tune.off = tune.off.filter(x => x !== 'high'); tune.values['m.tilt_db'] = Math.round(Math.max(-.5, Math.min(.5, to.made + to.tilt)) * 100) / 100;
  }
  step = spec.steps.find(s => s.fields.some(f => f.key === 'm.target_lufs')).id; draw(); drawPanel(); drawGraph(); refresh(0);
}
async function make(extra, title, lines, sure) {
  if (!song) return;
  const id = song.id, body = structuredClone(settings());
  if (sure && !await ask(title, [...lines, '지금 완성본 파일은 지우지 않습니다.'], '새로 만들기')) return;
  if (extra.file) {
    const form = new FormData(); form.append('kind', 'tuner_reference'); form.append('file', extra.file);
    say('기준곡을 올리는 중…'); extra = {follow: 'file:' + (await (await api(`../tracks/${id}/asset`, {method: 'POST', body: form})).json()).file}; say('');
  }
  await startJob('tuner', {tuner: {...body, ...extra}}, id); sent = mark({...body, ...extra});
}
async function choose(ask, from) {
  say('기준곡을 재는 중…');
  try { const r = await (await ask()).json(); if (!shown()) return; refer = {...r, ...from}; say(''); root.querySelector('.tn-legend .r').hidden = false; drawGraph(); if (step === 'match') drawPanel(); }
  catch (x) { say(x.message, true); if (shown() && step === 'match') drawPanel(); }
}
function bind() {
  root.querySelector('.tn-legend .r').hidden = !refer;
  $('genre').onfocus = e => { e.target.value = ''; };   // 비워야 전체 목록이 나온다
  $('genre').onblur = () => { $('genre').value = genre; };
  $('genre').onchange = async e => {
    const name = e.target.value.trim().toLowerCase();
    if (!spec?.genres.includes(name)) return say('목록에 있는 장르를 고르세요.', true);
    if (!song || name === genre) return;
    const id = song.id;
    if (!same(tune, base) && !await ask('장르를 바꿀까요?', ['바꾼 값이 새 장르의 기본값으로 돌아갑니다.'], '바꾸기')) return;
    try { if (song?.id === id) { await setGenre(name, null, tune.stems); drawPanel(); refresh(0); } } catch (x) { say(x.message, true); }
  };
  $('wave').onclick = e => { const r = e.target.getBoundingClientRect(); move((e.clientX - r.left) / r.width * song?.duration - +$('length').value / 2); };
  $('wave').onkeydown = e => { const d = {ArrowLeft: -5, ArrowRight: 5}[e.key]; if (d) { e.preventDefault(); move(start + d); } };
  $('length').onchange = () => move(start);
  $('play').onclick = () => setPlaying(!playing);
  $('match').onchange = mix;
  $('room').querySelector('[value=aac]').hidden = !library().tools;
  $('room').onchange = () => { hear(); if (($('room').value === 'aac') !== coded) { coded = !coded; refresh(0); } }; coded = false; hear();
  $('over').checked = localStorage.getItem('tuner-overlay') === '1';
  $('over').onchange = () => { try { localStorage.setItem('tuner-overlay', $('over').checked ? '1' : ''); } catch {} drawGraph(); };
  root.querySelectorAll('[data-tn-ab]').forEach(b => b.onclick = () => { which = b.dataset.tnAb; mix(); });
  $('steps').onclick = e => { const b = e.target.closest('[data-tn-step]'); if (b) { step = b.dataset.tnStep; draw(); drawPanel(); drawGraph(); $('steps').querySelector(`[data-tn-step="${step}"]`).focus(); } };
  $('steps').onchange = e => {
    const id = e.target.dataset.tnSwitch;
    tune.off = e.target.checked ? tune.off.filter(x => x !== id) : [...tune.off, id];
    draw(); $('steps').querySelector(`[data-tn-switch="${id}"]`).focus(); refresh(0);
  };
  $('panel').addEventListener('input', e => {
    if (e.target.dataset.tnSong) { picked[e.target.checked ? 'add' : 'delete'](e.target.dataset.tnSong); const at = $('panel').querySelector('.songs').scrollTop; drawPanel(); $('panel').querySelector('.songs').scrollTop = at; $('panel').querySelector(`[data-tn-song="${e.target.dataset.tnSong}"]`).focus(); return; }
    const key = e.target.dataset.tnKey, v = e.target.valueAsNumber;
    if (!key || !Number.isFinite(v)) return;
    tune.values[key] = Math.min(+e.target.max, Math.max(+e.target.min, v));
    $('panel').querySelectorAll(`[data-tn-key="${key}"]`).forEach(x => { if (x !== e.target) x.value = tune.values[key]; });
    if (tune.off.includes(step)) tune.off = tune.off.filter(x => x !== step);   // 만지면 켠다
    draw(); refresh();
  });
  $('panel').addEventListener('change', e => {
    if (e.target.dataset.tnKey) e.target.value = tune.values[e.target.dataset.tnKey];
    if (e.target.id === 'tn-pick' && e.target.value) { const from = e.target.value, [kind, ...id] = from.split(':'); choose(() => api(`reference?kind=${kind}&id=${encodeURIComponent(id.join(':'))}`), {follow: from}); }
    if (e.target.id === 'tn-anchor') anchor = e.target.value;
    if (e.target.id === 'tn-stemUse') useStems(e.target.checked).catch(x => { say(x.message, true); drawPanel(); }).then(() => shown() && $('stemUse')?.focus());
    if (e.target.dataset.tnKind) { song.stems.find(s => s.id === e.target.dataset.tnKind).kind = e.target.value; if (stemmed()) { useStems(true); $('panel').querySelector(`[data-tn-kind="${e.target.dataset.tnKind}"]`)?.focus(); } }
  });
  $('panel').onclick = async e => {
    const out = e.target.closest('[data-tn-unstem]')?.dataset.tnUnstem, to = e.target.closest('[data-tn-level]')?.dataset.tnLevel;
    if (e.target.closest('[data-tn-file]')) $('refFile').click();
    else if (e.target.closest('[data-tn-stems]')) $('stemFile').click();
    else if (out) {
      const id = song.id;
      if (!await ask('이 스템을 뺄까요?', [`‘${song.stems.find(s => s.id === out).name}’ 파일을 작업실에서 지웁니다. 원본 음원과 완성본은 그대로입니다.`], '빼기')) return;
      try {
        const list = await (await api(`tracks/${id}/stems/${out}`, {method: 'DELETE'})).json();
        if (song?.id !== id || !shown()) return;
        song.stems = song.stems.filter(s => list.some(x => x.id === s.id));
        if (stemmed()) await useStems(song.stems.some(s => s.fits), true); else drawPanel();
      } catch (x) { say(x.message, true); }
    } else if (e.target.closest('[data-tn-all]')) { picked = new Set(e.target.closest('[data-tn-all]').dataset.tnAll ? library().tracks.map(t => t.id) : []); drawPanel(); }
    else if (e.target.closest('[data-tn-repick]')) { compared = null; drawPanel(); }
    else if (e.target.closest('[data-tn-compare]')) compare();
    else if (to) {
      leveling = compared.rows.find(r => r.id === to);
      if (song?.id === to) level(leveling); else openTrack(to).catch(x => { leveling = null; say(x.message, true); });
    }
    else if (e.target.closest('[data-tn-match]')) {
      const id = song.id;
      try {
        const m = await (await post(`tracks/${id}/match`, {...settings(), spectrum: refer.spectrum, amount: Math.min(100, Math.max(0, $('amount').valueAsNumber || 0)) / 100})).json();
        if (song?.id === id && shown()) { Object.assign(tune.values, m.values); tune.off = m.off; draw(); refresh(0); }
      } catch (x) { say(x.message, true); }
    } else if (e.target.closest('[data-tn-reset]')) {
      for (const f of spec.steps.find(s => s.id === step).fields) tune.values[f.key] = base.values[f.key];
      tune.off = tune.off.filter(x => x !== step).concat(base.off.includes(step) ? [step] : []);
      draw(); drawPanel(); refresh(0);
    } else if (e.target.closest('[data-tn-study]')) {
      const [what, listen, practice, care] = STUDY[step];
      openDialog(`<div class="tn-study"><h2>${TOOLS[step] || spec.steps.find(s => s.id === step).name}</h2><p>${what}</p><h3>들어 볼 것</h3><p>${listen}</p><h3>해 보기</h3><p>${practice}</p><h3>조심할 것</h3><p>${care}</p></div>`);
    }
  };
  $('fix').onclick = () => {
    for (const i of song.issues) if (i.step && !fixed(i)) { Object.assign(tune.values, i.values); tune.off = tune.off.filter(x => x !== i.step); }
    step = song.issues.find(i => i.step).step; draw(); drawPanel(); drawGraph(); refresh(0);
  };
  $('refFile').onchange = e => {
    const file = e.target.files[0]; e.target.value = '';
    if (!file) return;
    const form = new FormData(); form.append('file', file);
    choose(() => api('reference', {method: 'POST', body: form}), {file});
  };
  $('stemFile').onchange = e => { const files = [...e.target.files]; e.target.value = ''; if (files.length && song) addStems(files); };
}
addEventListener('keydown', e => {
  if (!shown() || document.querySelector('dialog[open]') || e.ctrlKey || e.altKey || e.metaKey || e.target.matches('input:not([type=range],[type=checkbox]), select, textarea')) return;
  if (e.code === 'Space' && !e.target.matches('button, input, a, summary')) { e.preventDefault(); setPlaying(!playing); }
  if (e.code === 'KeyS') { which = which === 'after' ? 'before' : 'after'; mix(); }
});
const watch = new ResizeObserver(() => { if (shown()) { drawWave(); drawGraph(); } });

return {
  // 같은 곡이면 화면을 새로 만들지 않는다(만지던 값·재생이 끊기지 않게). 완성본이 바뀐 것만 반영한다
  show(container, t) {
    if (shown() && track?.id === t.id && track.source === t.source) {
      const changed = track.master !== t.master; track = t;
      if (!song) { if (failed) open(t); return; }   // 여는 중이면 기다린다
      if (library().tools && !song.stems) return open(t);   // 서버가 그 사이 새 기능을 갖고 다시 켜졌다
      // 여기서 보낸 값으로 완성됐을 때만 '지금 값이 최신'이다(취소하거나 다른 기기에서 만든 것은 아니다)
      if (changed && sent && sent === mark(t.tuner_settings)) { sent = ''; song.saved = t.tuner_settings; keep(); step = 'check'; draw(); drawGraph(); }
      if (changed || step === 'check') drawPanel();
      return;
    }
    if (!shown()) { watch.disconnect(); container.innerHTML = MARKUP; root = container.firstElementChild; bind(); watch.observe(root); }
    open(t);
  },
  leave() { if (root) { opening++; stop(); song = null; watch.disconnect(); root = null; } },
  render: () => make({}, '완성본을 바꿀까요?', ['지금 완성본이 이 화면의 값으로 새로 만든 소리로 바뀝니다. MP3와 영상은 다시 만들어야 새 소리가 들어갑니다.'],
    track?.master && (track.master_engine !== 'tuner' || track.tuner_settings?.follow || JSON.stringify(Object.entries(track.tuner_settings?.stems || {}).sort()) !== JSON.stringify(Object.entries(tune?.stems || {}).sort()) || mark(track.tuner_settings) !== mark(song?.saved))),
  follow: () => make(refer.file ? {file: refer.file} : {follow: refer.follow}, '기준곡처럼 바꿀까요?', [`지금 완성본이 ‘${refer.name}’의 음색과 음량을 따라 새로 만든 소리로 바뀝니다. MP3와 영상은 다시 만들어야 새 소리가 들어갑니다.`], track?.master),
};
}

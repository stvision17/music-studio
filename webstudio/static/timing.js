import {esc,playIcon} from './views.js?v=151';
import {playAudio} from './player.js?v=151';

const stamp = '\\d{1,3}:\\d{2}:\\d{2}[,.]\\d{1,3}';
const timingLine = new RegExp(`^\\s*(${stamp})\\s*(?:-->|,)\\s*(${stamp})\\s*$`);
const toMs = text => Math.round(text.replace(',', '.').split(':').reduce((n, part) => n * 60 + Number(part), 0) * 1000);
const clock = (ms, precise = false) => {
  const second = Math.floor(ms / 1000);
  const pad = (n, width = 2) => String(n).padStart(width, '0');
  return `${pad(Math.floor(second / 60))}:${pad(second % 60)}${precise ? '.' + pad(ms % 1000, 3) : ''}`;
};
const srtTime = ms => `${String(Math.floor(ms / 3600000)).padStart(2, '0')}:${clock(ms % 3600000, true).replace('.', ',')}`;
let nextId = 0;

export function readSrt(value) {
  const cues = [];
  const lines = value.replace(/\r/g, '').replace(/^\uFEFF+/, '').split('\n');
  for (const [index, line] of lines.entries()) {
    const match = line.match(timingLine);
    if (match) cues.push({id: ++nextId, start: toMs(match[1]), end: toMs(match[2]), text: ''});
    else if (line.trim() && cues.length && !(/^\d+$/.test(line.trim()) && timingLine.test(lines[index + 1] || ''))) {
      const cue = cues.at(-1);
      cue.text += (cue.text ? '\n' : '') + line.trim();
    }
  }
  if (!cues.length && value.trim()) throw new Error('SRT 시간 정보를 읽지 못했습니다. 형식을 확인해 주세요.');
  return cues;
}

export const writeSrt = cues => cues.map((cue, index) =>
  `${index + 1}\n${srtTime(cue.start)} --> ${srtTime(cue.end)}\n${cue.text.trim()}\n`
).join('\n');

export function cueProblems(cues, duration) {
  return cues.map((cue, i) => {
    if (!Number.isFinite(cue.start) || !Number.isFinite(cue.end) || cue.start < 0 || cue.end <= cue.start) return '종료 시간은 시작보다 뒤여야 합니다.';
    if (cue.end > duration + 50) return '음원 길이를 넘었습니다.';
    if (!cue.text.trim()) return '가사를 입력해 주세요.';
    if (i && cues[i - 1].end > cue.start + 1) return '앞 자막과 시간이 겹칩니다.';
    return '';
  });
}

export function mountTiming(track, {persist, notify, saveClip}) {
  const root = document.querySelector('#timingEditor');
  const audio = document.querySelector('#audio');
  const get = name => root.querySelector(`[data-timing-${name}]`);
  const scroller = get('scroll'), rail = get('rail'), list = get('list'), raw = root.querySelector('#srt'), lyrics = root.querySelector('#lyrics');
  const startField = root.querySelector('[data-timing-edge="start"]'), endField = root.querySelector('[data-timing-edge="end"]');
  const play = root.querySelector('[data-timing="play"]');
  const controller = new AbortController();
  const listen = (node, event, fn) => node.addEventListener(event, fn, {signal: controller.signal});
  const duration = Math.max(1, Math.round(track.analysis.duration * 1000));
  const percent = ms => Math.min(100, Math.max(0, ms / duration * 100));
  const position = () => Math.min(duration, Math.round(audio.currentTime * 1000));
  const initialRate = audio.playbackRate;
  let cues = [], selected = null, active = null, undo = [], drag = null, audition = null, textEdit = null;
  let base = {lyrics: '', srt: '', ids: []}, tableSrt = '', parseError = '', saveError = '', busy = false, timer, saving, animation;
  const cue = () => cues.find(item => item.id === selected);
  // 하이라이트: 시작·끝으로 태그한 구절(id). 저장값은 세로형 영상에서 잘라 낼 구간(clip_start·clip_duration, 초)
  let clip = track.video_profiles?.lyric_short?.clip_start != null ? {...track.video_profiles.lyric_short} : null, tags = null;
  const sung = () => cues.filter(item => item.text.trim());
  function clipOf(a, b) {   // 시작 가사 0.3초 앞 ~ 끝 가사 1.5초 뒤(다음 가사 시작 전까지)
    const list = sung(), next = list[list.indexOf(b) + 1];
    const start = Math.floor(Math.max(0, a.start / 1000 - .3) * 10) / 10;
    const end = Math.min(duration / 1000, Math.max(b.end / 1000, Math.min(b.end / 1000 + 1.5, next ? next.start / 1000 : Infinity)));
    return {clip_start: start, clip_duration: Math.floor((end - start) * 10) / 10};
  }
  function findTags() {     // 저장된 구간 → 태그한 구절(production.js clipLines와 같은 규칙)
    if (!clip) return null;
    const list = sung(), end = clip.clip_start + clip.clip_duration;
    const a = list.find(item => item.start / 1000 >= (clip.clip_start > 0 ? clip.clip_start + .29 : 0));
    const b = a && list.filter(item => item.start >= a.start && item.end / 1000 <= end + .15).pop();
    return b ? {a: a.id, b: b.id} : null;
  }
  async function tag(edge) {
    const item = cue();
    if (!item?.text.trim()) throw new Error('가사가 있는 구절을 골라 주세요.');
    const order = id => cues.findIndex(x => x.id === id);
    let {a, b} = tags || {a: item.id, b: item.id};
    if (edge === 'start') { a = item.id; if (order(b) < order(a)) b = a; }
    else { b = item.id; if (order(a) > order(b)) a = b; }
    await putClip({a, b});
  }
  async function putClip(next) {
    const value = clipOf(cues.find(x => x.id === next.a), cues.find(x => x.id === next.b));
    tags = next;
    if (clip?.clip_start !== value.clip_start || clip?.clip_duration !== value.clip_duration) { await saveClip(track.id, value); clip = value; }
    paintRows(false);
  }
  function paintClip() {
    const box = get('highlight');
    const n = Math.round(clip?.clip_duration || 0), length = n >= 60 ? `${Math.floor(n / 60)}분 ${n % 60}초` : `${n}초`;
    box.textContent = tags && clip ? `${length} · ${clock(clip.clip_start * 1000)}~${clock((clip.clip_start + clip.clip_duration) * 1000)}` : '구간 없음';
    box.classList.toggle('on', Boolean(tags));
  }
  const dirty = () => tableSrt !== base.srt || lyrics.value !== base.lyrics || raw.value !== tableSrt;
  const issues = () => cueProblems(cues, duration);
  function status() {
    const problems = issues();
    const invalid = problems.findIndex(Boolean);
    const message = busy ? '가사 자동 배치 중입니다.' : saveError || parseError ||
      (invalid >= 0 ? `${invalid + 1}번 · ${problems[invalid]}` : raw.value !== tableSrt ? '붙여넣은 SRT를 표에 적용해 주세요.' :
        saving ? '저장 중…' : dirty() ? '저장 대기 중…' : cues.length ? '가사와 자막이 저장되었습니다.' : '곡을 들으며 구절을 추가하거나 가사를 자동 배치하세요.');
    get('status').textContent = message;
    get('status').classList.toggle('timing-warning', Boolean(saveError || parseError || invalid >= 0));
  }

  function paintRows(fillFields = true) {
    const invalid = issues();
    if (!tags || !(cues.some(x => x.id === tags.a) && cues.some(x => x.id === tags.b))) tags = findTags();   // SRT를 새로 읽으면 구절 id가 바뀐다
    const from = tags ? cues.findIndex(x => x.id === tags.a) : -1, to = tags ? cues.findIndex(x => x.id === tags.b) : -2;
    list.innerHTML = cues.map((item, i) => `<button type="button" class="timing-row ${invalid[i] ? 'invalid' : ''} ${i >= from && i <= to ? 'in-highlight' : ''}" data-cue-row="${item.id}" aria-label="${i + 1}번 구절 ${esc(item.text.replace(/\n/g, ' '))}" title="${esc(invalid[i])}">
      <strong>${i + 1}</strong><span>${i === from ? '<em class="hl-tag">시작</em>' : ''}${i === to ? '<em class="hl-tag">끝</em>' : ''}${esc(item.text || '가사 입력')}</span><small class="mono">${clock(item.start, true)} – ${clock(item.end, true)}</small>
    </button>`).join('') || '<p class="hint timing-empty">저장된 자막이 없습니다.</p>';
    get('blocks').innerHTML = cues.map((item, i) => `<div class="timing-block ${invalid[i] ? 'invalid' : ''}" data-cue-block="${item.id}" style="left:${percent(item.start)}%;width:${Math.max(0, percent(item.end) - percent(item.start))}%">
      <i data-drag-edge="start"></i><span title="${esc(item.text)}">${i + 1} · ${esc(item.text)}</span><i data-drag-edge="end"></i>
    </div>`).join('');
    get('count').textContent = `${cues.length}개`;
    paintClip();
    active = undefined;
    paintSelection(fillFields);
    paintPosition();
  }

  function paintSelection(fillFields = true) {
    const item = cue();
    get('selected').textContent = item ? `${cues.indexOf(item) + 1}번 구절` : '구절 선택';
    get('fields').disabled = !item;
    root.querySelectorAll('[data-needs-cue]').forEach(button => button.disabled = !item);
    root.querySelector('[data-timing="undo"]').disabled = !undo.length;
    if (fillFields) {
      textEdit = null;
      get('text').value = item?.text || '';
      startField.value = item ? (item.start / 1000).toFixed(3) : '';
      endField.value = item ? (item.end / 1000).toFixed(3) : '';
    }
    root.querySelectorAll('[data-cue-row],[data-cue-block]').forEach(node => {
      const isSelected = Number(node.dataset.cueRow || node.dataset.cueBlock) === selected;
      node.classList.toggle('selected', isSelected);
      if (node.dataset.cueRow) node.setAttribute('aria-pressed', String(isSelected));
    });
  }

  function adopt(record) {
    const srt = record.srt || '';
    if (srt !== base.srt || !base.ids.length) {
      try { cues = readSrt(srt); parseError = ''; }
      catch (error) { cues = []; if (!parseError) root.querySelector('[data-sub="lyrics:srt"]')?.click(); parseError = error.message; }
      undo = [];
      selected = cues.find(item => item.start <= position() && position() < item.end)?.id || cues[0]?.id || null;
    }
    base = {srt, lyrics: record.lyrics || '', ids: cues.map(item => item.id)};
    lyrics.value = base.lyrics;
    raw.value = tableSrt = base.srt;
    saveError = '';
    paintRows();
    status();
  }

  function schedule() {
    saveError = '';
    clearTimeout(timer);
    status();
    if (!busy && !parseError && raw.value === tableSrt && !issues().some(Boolean)) {
      timer = setTimeout(() => save().catch(() => {}), 650);
    }
  }

  function remember() {
    if (undo.length >= 60) undo.shift();
    undo.push({cues: cues.map(item => ({...item})), selected, srt: tableSrt});
  }

  function changed(fillFields = true) {
    raw.value = tableSrt = writeSrt(cues);
    parseError = '';
    paintRows(fillFields);
    schedule();
  }

  // SRT 파일 올리기: 읽어서 붙여넣기 칸에 넣고 표에 적용한다(형식 검사·자동 저장은 붙여넣기와 같다)
  async function loadSrtFile(file) {
    if (file.size > 2_000_000) throw new Error('SRT 파일이 너무 큽니다(2MB 이하).');
    const text = await file.text();
    const next = readSrt(text);
    if (!next.length) throw new Error('SRT 파일에 자막이 없습니다.');
    if (cues.length && !confirm(`지금 자막 ${cues.length}구절을 ‘${file.name}’의 ${next.length}구절로 바꿀까요? ‘↶ 되돌리기’로 돌아갈 수 있습니다.`)) return;
    raw.value = text;
    parseError = '';
    applyRaw();
    // 가사 칸이 비어 있으면 자막 글로 채운다(이미 적어 둔 가사는 건드리지 않는다)
    if (lyrics && !lyrics.value.trim()) { lyrics.value = next.map(item => item.text).join('\n'); schedule(); }
    notify(`‘${file.name}’에서 자막 ${next.length}구절을 불러왔습니다. 들으면서 확인해 주세요.`);
  }

  function applyRaw() {
    if (raw.value === tableSrt && !parseError) return;
    const pasted = readSrt(raw.value);
    const exact = new Map(cues.map(item => [writeSrt([item]), item.id]));
    for (const item of pasted) item.id = exact.get(writeSrt([item])) || item.id;
    remember();
    cues = pasted;
    selected = cue()?.id || cues[0]?.id || null;
    changed();
  }

  async function save({explicit = false} = {}) {
    clearTimeout(timer);
    try {
      while (saving) await saving;
      if (busy) {
        if (dirty()) throw new Error('가사 자동 배치가 끝난 뒤 저장해 주세요.');
        return;
      }
      if (!dirty()) return;
      if (explicit) applyRaw();
      const errors = issues();
      const invalid = errors.findIndex(Boolean);
      if (invalid >= 0) throw new Error(`${invalid + 1}번 · ${errors[invalid]}`);
      if (!dirty() || raw.value !== tableSrt) return;
      if (tableSrt.length > 100000) throw new Error('SRT는 100,000자까지 저장할 수 있습니다.');
      const snapshot = {lyrics: lyrics.value, srt: tableSrt, ids: cues.map(item => item.id)};
      const values = {};
      if (snapshot.lyrics !== base.lyrics) values.lyrics = snapshot.lyrics;
      if (snapshot.srt !== base.srt) {
        const indices = new Map(base.ids.map((id, index) => [id, index]));
        values.srt = snapshot.srt;
        values.expected_srt = base.srt;
        values.cue_origins = snapshot.ids.map(id => indices.get(id) ?? null);
      }
      const request = persist(track.id, values).then(() => { base = snapshot; saveError = ''; })
        .then(() => tags && putClip(tags));   // 타이밍을 고치면 태그한 구절 기준으로 하이라이트 시간도 맞춘다
      saving = request;
      status();
      try { await request; }
      finally { if (saving === request) saving = null; }
    } catch (error) {
      saveError = error.message;
      throw error;
    } finally { status(); }
  }

  function seek(ms) { audio.currentTime = Math.min(audio.duration || duration / 1000, Math.max(0, ms / 1000)); }
  function scrollToTime(ms) { scroller.scrollLeft = (rail.clientWidth * percent(ms) / 100) - scroller.clientWidth / 2; }
  function select(id, move = true) {
    selected = id;
    audition = null;
    paintSelection();
    if (move) { seek(cue().start); scrollToTime(cue().start); }
  }

  function paintPosition() {
    const ms = position();
    get('clock').textContent = clock(ms, true);
    get('head').style.left = `${percent(ms)}%`;
    playIcon(play, audio.paused, [' 재생', ' 일시 정지']);
    const now = cues.find(item => item.start <= ms && ms < item.end);
    if (active !== (now?.id || null)) {
      root.querySelectorAll('.timing-row.playing,.timing-block.playing').forEach(node => node.classList.remove('playing'));
      active = now?.id || null;
      get('live').textContent = now?.text || '간주 · 자막 없는 구간';
      if (now) {
        const row = list.querySelector(`[data-cue-row="${now.id}"]`);
        row?.classList.add('playing');
        get('blocks').querySelector(`[data-cue-block="${now.id}"]`)?.classList.add('playing');
        if (!audio.paused && row && !list.matches(':focus-within, :hover')) {
          if (row.offsetTop < list.scrollTop || row.offsetTop + row.offsetHeight > list.scrollTop + list.clientHeight) {
            list.scrollTop = row.offsetTop - list.clientHeight / 3;
          }
        }
      }
    }
    if (!audio.paused && !drag) {
      const head = rail.clientWidth * percent(ms) / 100;
      if (head < scroller.scrollLeft || head > scroller.scrollLeft + scroller.clientWidth - 2) {
        scroller.scrollLeft = head - scroller.clientWidth * .12;
      }
    }
  }

  function tick() {
    if (audition && !audio.paused && !audio.seeking && position() >= audition.end) {
      if (get('loop').checked) seek(audition.start);
      else { audio.pause(); seek(audition.end); audition = null; }
    }
    paintPosition();
    if (!audio.paused) animation = requestAnimationFrame(tick);
  }
  function startTick() { cancelAnimationFrame(animation); tick(); }
  function setEdge(item, edge, ms) {
    if (get('link').checked) {
      const index = cues.indexOf(item);
      const neighbor = cues[index + (edge === 'start' ? -1 : 1)];
      const otherEdge = edge === 'start' ? 'end' : 'start';
      if (neighbor && Math.abs(neighbor[otherEdge] - item[edge]) <= 1 && 
          (edge === 'start' ? ms > neighbor.start : ms < neighbor.end)) {
        neighbor[otherEdge] = ms;
      }
    }
    item[edge] = ms;
  }
  function editEdge(edge, ms, fromPlayback = false) {
    const item = cue();
    if (!item || busy || raw.value !== tableSrt) return;
    if (!Number.isFinite(ms) || ms < 0 || ms > duration + 50 ||
        (edge === 'start' && ms >= item.end) || (edge === 'end' && ms <= item.start)) {
      paintSelection();
      throw new Error(edge === 'start' ? '시작은 종료보다 앞이어야 합니다.' : '종료는 시작 뒤, 음원 길이 안에 있어야 합니다.');
    }
    if (item[edge] === ms) return;
    remember();
    setEdge(item, edge, ms);
    changed();
    if (fromPlayback && audition?.id === item.id) audition = null;
  }

  function shift(direction) {
    const group = get('all').checked ? cues : [cue()];
    const delta = direction * Number(get('delta').value);
    const min = Math.min(...group.map(item => item.start)), max = Math.max(...group.map(item => item.end));
    const offset = delta < 0 ? Math.max(-min, delta) : Math.min(Math.max(0, duration - max), delta);
    if (!offset) return;
    remember();
    for (const item of group) { item.start += offset; item.end += offset; }
    changed();
  }

  function nudgeEdge(edge, direction) {
    const item = cue();
    if (!item) return;
    const ms = item[edge] + direction * Number(get('delta').value);
    editEdge(edge, edge === 'start' ? Math.max(0, Math.min(item.end - 1, ms)) : Math.max(item.start + 1, Math.min(duration, ms)));
  }

  const togglePlay = async () => {
    if (audio.paused) await playAudio();
    else audio.pause();
  };
  const actions = {
    play: togglePlay, 'hl-start': () => tag('start'), 'hl-end': () => tag('end'), locate: () => scrollToTime(position()),
    start: () => editEdge('start', position(), true), end: () => editEdge('end', position(), true),
    'start-earlier': () => nudgeEdge('start', -1), 'start-later': () => nudgeEdge('start', 1),
    'end-earlier': () => nudgeEdge('end', -1), 'end-later': () => nudgeEdge('end', 1),
    earlier: () => shift(-1), later: () => shift(1),
    audition: async () => {
      const item = cue();
      if (!item || !item.text.trim() || item.end > duration + 50) throw new Error('구절의 타이밍과 가사를 먼저 확인해 주세요.');
      if (!audio.paused && audition?.id === item.id) { audio.pause(); audition = null; return; }
      audition = {...item};
      seek(item.start);
      scrollToTime(item.start);
      await playAudio();
    },
    add: () => {
      const ms = position();
      const preceding = cues.find(item => item.start <= ms && ms < item.end);
      if (preceding || ms >= duration) throw new Error('자막이 없는 구간에 재생 위치를 놓고 추가해 주세요.');
      const following = cues.find(item => item.start > ms);
      remember();
      const item = {id: ++nextId, start: ms, end: Math.min(duration, ms + 2500, following?.start ?? duration), text: ''};
      cues.splice(following ? cues.indexOf(following) : cues.length, 0, item);
      selected = item.id;
      changed();
      get('text').focus();
    },
    remove: () => {
      const index = cues.indexOf(cue());
      remember();
      cues.splice(index, 1);
      selected = cues[Math.min(index, cues.length - 1)]?.id || null;
      audition = null;
      changed();
    },
    undo: () => {
      const previous = undo.pop();
      if (!previous) return;
      ({cues, selected, srt: tableSrt} = previous);
      raw.value = tableSrt;
      parseError = '';
      audition = null;
      paintRows();
      schedule();
    },
    'apply-srt': applyRaw,
    'upload-srt': () => { get('file').value = ''; get('file').click(); },
    'reset-srt': () => { raw.value = tableSrt; schedule(); },
  };

  function safe(fn) { Promise.resolve().then(fn).catch(error => { saveError = error.message; status(); notify(error.message); }); }
  listen(root, 'click', event => {
    const button = event.target.closest('button');
    if (!button || button.matches(':disabled')) return;
    if (button.dataset.cueRow) {
      select(Number(button.dataset.cueRow));
      if (event.detail > 0) button.blur();   // 마우스·손가락으로 골랐으면 스페이스가 재생이 되게
    }
    const action = button.dataset.timing;
    if (!action) return;
    if (!['play', 'locate', 'audition', 'apply-srt', 'reset-srt', 'upload-srt'].includes(action) && raw.value !== tableSrt) {
      notify('붙여넣은 SRT를 먼저 적용하거나 표의 내용으로 복원해 주세요.');
      return;
    }
    safe(actions[action]);
  });
  listen(root, 'input', event => {
    if (event.target === raw || event.target === lyrics) schedule();
    if (event.target === get('text') && !event.isComposing) editText();
  });
  listen(get('text'), 'compositionend', editText);
  listen(get('text'), 'blur', () => { textEdit = null; });
  function editText() {
    const item = cue(), value = get('text').value;
    if (!item || busy || raw.value !== tableSrt || value === item.text) return;
    if (textEdit !== item.id) { remember(); textEdit = item.id; }
    item.text = value;
    changed(false);
  }
  listen(root, 'change', event => {
    const target = event.target;
    if (target === get('file') && target.files[0]) safe(() => loadSrtFile(target.files[0]));
    if (target.dataset.timingEdge) safe(() => editEdge(target.dataset.timingEdge, Math.round(target.valueAsNumber * 1000)));
    if (target === get('rate')) audio.playbackRate = Number(target.value);
    if (target === get('zoom')) {
      rail.style.width = `${Number(target.value) * 100}%`;
      drawRuler();
      scrollToTime(position());
    }
  });
  listen(document, 'keydown', event => {
    if (event.isComposing || event.repeat || document.querySelector('dialog[open]') || event.altKey || event.metaKey) return;
    const key = { KeyI: 'i', KeyO: 'o' }[event.code] || event.key.toLowerCase();   // 한글 입력 상태에서도 I·O
    const typing = event.target.closest('input,textarea,select,[contenteditable]');
    if (!busy && (event.ctrlKey || !typing) && (key === 'i' || key === 'o')) {
      event.preventDefault();
      if (raw.value !== tableSrt) notify('붙여넣은 SRT를 먼저 적용해 주세요.');
      else safe(key === 'i' ? actions.start : actions.end);
    } else if (key === ' ' && !typing && !event.target.closest('button,a,summary')) {
      event.preventDefault(); safe(togglePlay);
    }
  });

  listen(rail, 'pointerdown', event => {
    if (event.button !== 0 || busy) return;
    const block = event.target.closest('[data-cue-block]');
    if (!block) {
      const rect = rail.getBoundingClientRect();
      audition = null;
      seek((event.clientX - rect.left) / rect.width * duration);
      paintPosition();
      return;
    }
    if (raw.value !== tableSrt) return;
    event.preventDefault();
    select(Number(block.dataset.cueBlock), false);
    const item = cue();
    drag = {pointer: event.pointerId, x: event.clientX, start: item.start, end: item.end, block,
      edge: event.target.dataset.dragEdge, width: rail.getBoundingClientRect().width, moved: false};
    rail.setPointerCapture(event.pointerId);
  });
  listen(rail, 'pointermove', event => {
    if (!drag || drag.pointer !== event.pointerId) return;
    if (!drag.moved && Math.abs(event.clientX - drag.x) < 3) return;
    drag.moved = true;
    const delta = Math.round((event.clientX - drag.x) / drag.width * duration);
    const {start, end, edge} = drag;
    const offset = Math.max(-start, Math.min(duration - end, delta));
    drag.nextStart = edge === 'end' ? start : edge === 'start' ? Math.max(0, Math.min(end - 1, start + delta)) : start + offset;
    drag.nextEnd = edge === 'start' ? end : edge === 'end' ? Math.min(duration, Math.max(start + 1, end + delta)) : end + offset;
    drag.block.style.left = `${percent(drag.nextStart)}%`;
    drag.block.style.width = `${percent(drag.nextEnd) - percent(drag.nextStart)}%`;
    startField.value = (drag.nextStart / 1000).toFixed(3);
    endField.value = (drag.nextEnd / 1000).toFixed(3);
  });
  function endDrag(event) {
    if (!drag || drag.pointer !== event.pointerId) return;
    const gesture = drag;
    drag = null;
    if (event.type !== 'pointerup' || busy) { paintRows(); return; }
    if (!gesture.moved) { seek(cue().start); return; }
    remember();
    if (gesture.edge) setEdge(cue(), gesture.edge, gesture.edge === 'start' ? gesture.nextStart : gesture.nextEnd);
    else Object.assign(cue(), {start: gesture.nextStart, end: gesture.nextEnd});
    changed();
  }
  listen(rail, 'pointerup', endDrag);
  listen(rail, 'pointercancel', endDrag);
  listen(rail, 'lostpointercapture', endDrag);
  listen(audio, 'play', startTick);
  listen(audio, 'pause', () => { cancelAnimationFrame(animation); paintPosition(); });
  listen(audio, 'timeupdate', paintPosition);
  listen(audio, 'seeked', paintPosition);
  listen(audio, 'ended', () => {
    if (audition && get('loop').checked) { seek(audition.start); safe(playAudio); }
    else { audition = null; paintPosition(); }
  });
  listen(window, 'beforeunload', event => {
    const pendingNumber = cue() && [startField, endField].some(field => field === document.activeElement &&
      Math.round(field.valueAsNumber * 1000) !== cue()[field.dataset.timingEdge]);
    if (saving || dirty() || get('text').value !== (cue()?.text || '') || pendingNumber) {
      event.preventDefault(); event.returnValue = '';
    }
  });

  function drawRuler() {
    const target = duration * 85 / Math.max(1, rail.clientWidth);
    const interval = [500, 1000, 2000, 5000, 10000, 15000, 30000, 60000, 120000].find(step => step >= target) ?? 180000;
    let labels = '';
    for (let ms = 0; ms < duration; ms += interval) {
      if (duration - ms < interval * .55 && ms) break;
      labels += `<span style="left:${percent(ms)}%">${clock(ms, interval < 1000)}</span>`;
    }
    get('ruler').innerHTML = labels;
  }
  const samples = track.analysis.waveform || [];
  get('wave').innerHTML = `<path d="${samples.map((sample, i) => {
    const x = (i + .5) / samples.length * 1200, size = Math.max(1, Math.sqrt(Math.max(0, sample)) * 43);
    return `M${x.toFixed(2)} ${(50 - size).toFixed(1)}v${(size * 2).toFixed(1)}`;
  }).join(' ')}"/>`;
  get('duration').textContent = `/ ${clock(duration)}`;
  const resize = new ResizeObserver(drawRuler);
  resize.observe(scroller);
  adopt(track);
  if (!audio.paused) startTick();
  return {
    id: track.id,
    async flush() {
      const field = document.activeElement;
      if (field === startField || field === endField) {
        editEdge(field.dataset.timingEdge, Math.round(field.valueAsNumber * 1000));
      }
      editText();
      do { await save({explicit: true}); } while (dirty() && !busy);
    },
    sync(record, isBusy) {
      busy = isBusy;
      get('tools').disabled = busy;
      root.querySelector('[data-action="save-text"]').disabled = busy;
      const editing = root.contains(document.activeElement) && document.activeElement.matches('textarea,input[type="number"]');
      if (!busy && !editing && !drag && !dirty() && !saving && ((record.srt || '') !== base.srt || (record.lyrics || '') !== base.lyrics)) adopt(record);
      status();
    },
    destroy() {
      clearTimeout(timer);
      cancelAnimationFrame(animation);
      controller.abort();
      resize.disconnect();
      if (audition) audio.pause();
      audio.playbackRate = initialRate;
    },
  };
}

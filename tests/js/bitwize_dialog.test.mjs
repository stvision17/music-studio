// node tests/js/bitwize_dialog.test.mjs — bitwize 팝업 HTML(순수 함수) 확인
import assert from 'node:assert/strict';
import {bitwizeDialog, targetState, playerBlock, bandBars, bandLabel, signedDb} from '../../webstudio/static/bitwize.js';

const genres = ['pop', 'k-pop', 'trap', 'rock'];
const targets = {pop: -14, 'k-pop': -11, trap: -12, rock: -14};
const base = {id: 't1', name: '곡', style_prompt: 'K-pop trap-pop, heavy 808 bass', source: 'tracks/t1/source.wav'};
const analysis = {lufs: -16.04, true_peak_db: -2.83, issues: ['already_dark'], click_count: 0, qc: {format: 'PASS'}, verdict: 'PASS'};
const withFile = {...base, bitwize_candidate: {source: base.source, genre: 'trap', target: -14, style_prompt: base.style_prompt, analysis,
  file: 'tracks/t1/renders/j1/candidate.wav', listen_original: 'tracks/t1/renders/j1/candidate-original.wav',
  report: {after: {lufs: -14, true_peak_db: -1}}, qc: {lufs: -14.02, true_peak_db: -1.01, issues: [], click_count: 0,
    qc: {format: 'WARN', truepeak: 'PASS', clicks: 'FAIL'}, details: {format: 'PCM_16 44100Hz 2ch WAV', truepeak: 'True peak -1.0 dBTP', clicks: '12 transient spike(s) detected'}, verdict: 'FAIL'}, job_id: 'j1'}};
const has = (html, text) => assert.ok(html.includes(text), `missing: ${text}`);
const lacks = (html, text) => assert.ok(!html.includes(text), `unexpected: ${text}`);
const button = (html, action) => (html.match(new RegExp(`<button[^>]*data-action="${action}"[^>]*>`, 'g')) || []);
const disabled = (html, action) => button(html, action).length > 0 && button(html, action).every(b => / disabled/.test(b));

// 1. 후보 없음: 통과 버튼 없음, 실행 버튼 켜짐, 문구·안내 그대로
let html = bitwizeDialog(base, {genres, missing: null, picked: {genre: 'trap', found: ['k-pop', 'trap'], fallback: false}, job: null});
has(html, 'bitwize로 한 번에 완성');
has(html, 'bitwize는 원본을 씁니다. Deshimmer 정리본과 튜닝 슬라이더는 적용되지 않습니다.');
has(html, 'K-pop trap-pop, heavy 808 bass');
has(html, '문구에서 찾음: k-pop, trap');
has(html, '<option value="trap" selected>');
has(html, '장르 기본');
lacks(html, '통과 · 완성본으로 저장');
has(html, '>취소</button>');
assert.ok(!disabled(html, 'bitwize-analyze') && !disabled(html, 'bitwize-run'), 'run buttons should be enabled');
lacks(html, 'data-bw-audio');   // 후보가 없으면 팝업 플레이어도 없다(빈 블록만)
has(html, 'data-bw="player" data-player-key=""');
has(html, '<div class="bw-bands" data-bw="bands"></div>');

// 2. 결과 파일 있음: 통과·다시 하기, 팝업 플레이어(원본·결과 전환), 검사 결과(실패·경고 항목)
html = bitwizeDialog(withFile, {genres, targets: {...targets, trap: -14}, missing: null, picked: null, job: null});
has(html, '통과 · 완성본으로 저장');
has(html, '다시 하기');
has(html, '원본(같은 음량)');
has(html, '>결과</button>');
assert.ok(!disabled(html, 'bitwize-accept'));
lacks(html, 'bitwize-listen');   // 뒤 화면 플레이어로 보내던 버튼은 없앴다
has(html, '<option value="trap" selected>');          // 후보 장르
has(html, 'value="-14"');
has(html, 'LUFS <small class="hint">(장르 기본)</small>');
has(html, '클릭 0 · 어두운 편 · 최고치 -2.8 dB · -16.0 LUFS');
has(html, '검사: 실패');
has(html, '-14.0 LUFS · -1.0 dBTP');
has(html, '<b>경고</b> 파일 형식 · PCM_16 44100Hz 2ch WAV');
has(html, '<b>실패</b> 클릭 · 12 transient spike(s) detected');
lacks(html, 'True peak -1.0 dBTP');   // PASS 항목의 detail은 넣지 않는다
lacks(html, '최고치(True Peak)');  // PASS 항목은 줄에 넣지 않는다
assert.ok(button(html, 'bitwize-accept')[0].includes('data-id="t1"'));
lacks(html, 'data-listen-stop');   // 뒤 화면 플레이어용 속성(전역 클릭 처리기가 뒤 화면 오디오로 보낸다)은 팝업에 쓰지 않는다
has(html, 'data-player-key="j1"');
has(html, 'data-bw-play aria-label="재생"><svg'); assert.ok(!/[▶Ⅱ■]/.test(html));
has(html, '구간 정보는 다시 만들면 생깁니다');   // listen이 없는 이전 후보
lacks(html, '구간 비교 (원본 3초 → 결과 3초)');

// 3. 엔진 없음: 실행 버튼 모두 꺼짐 + 이유
html = bitwizeDialog(withFile, {genres, missing: 'bitwize 마스터링 파일이 없습니다: X', picked: null, job: null});
has(html, 'bitwize 마스터링 파일이 없습니다: X');
for (const a of ['bitwize-analyze', 'bitwize-run', 'bitwize-accept']) assert.ok(disabled(html, a), `${a} should be disabled`);
assert.ok(!disabled(html, 'bitwize-discard'), '취소 stays enabled');

// 4. 작업 진행 중: 장르 select와 실행 버튼 잠금, 진행 막대와 문구
html = bitwizeDialog(withFile, {genres, missing: null, picked: null, job: {id: 'j2', kind: 'bitwize', status: 'running', progress: 0.42, message: '다듬기 · 마스터링 중 (bitwize)'}});
assert.ok(/<select[^>]*data-bitwize-genre[^>]* disabled/.test(html), 'genre select locked');
for (const a of ['bitwize-analyze', 'bitwize-run', 'bitwize-accept']) assert.ok(disabled(html, a), `${a} locked while running`);
has(html, '<progress max="1" value="0.42">');
has(html, '다듬기 · 마스터링 중 (bitwize) · 42%');
has(html, 'data-cancel="j2"');

// 5. 장르를 못 찾음: pop + 안내
html = bitwizeDialog({...base, style_prompt: ''}, {genres, missing: null, picked: {genre: 'pop', found: [], fallback: true}, job: null});
has(html, '찾지 못해 pop으로 했습니다');
has(html, '<option value="pop" selected>');

// 6. 입력 중인 문구·고른 장르가 곡의 값보다 우선, 실패한 작업 메시지와 이스케이프
html = bitwizeDialog(base, {genres, missing: null, picked: null, style: '<b>새 문구</b>', genre: 'rock',
  job: {id: 'j3', kind: 'bitwize', status: 'failed', progress: 1, message: 'bitwize qc 실패: <bad>'}});
has(html, '&lt;b&gt;새 문구&lt;/b&gt;');
has(html, '<option value="rock" selected>');
has(html, 'bitwize qc 실패: &lt;bad&gt;');
lacks(html, '<bad>');

// 7. 장르 목록을 불러오는 중이면 실행하지 않는다
html = bitwizeDialog(base, {genres: null, missing: null, picked: null, job: null});
assert.ok(disabled(html, 'bitwize-run'));

// 8. 요청 오류는 팝업 안에 보인다
html = bitwizeDialog(withFile, {genres, missing: null, picked: null, job: null, error: '원본이 바뀌었습니다. 다시 만들어 주세요.'});
has(html, '<p class="notice warning">원본이 바뀌었습니다. 다시 만들어 주세요.</p>');
lacks(bitwizeDialog(withFile, {genres}), '원본이 바뀌었습니다');

// 9. 목표 음량 칸: -24 ~ -9, 0.5 단위, 기본값은 장르 프리셋. 같으면 '장르 기본', 다르면 기본값을 함께 보여 준다
const field = h => (h.match(/<input[^>]*data-bitwize-target[^>]*>/) || [''])[0];
html = bitwizeDialog(base, {genres, targets, picked: {genre: 'trap', found: ['trap'], fallback: false}});
for (const a of ['type="number"', 'min="-24"', 'max="-9"', 'step="0.5"', 'value="-12"', 'placeholder="-12"']) assert.ok(field(html).includes(a), a);
assert.ok(field(html).startsWith('<input id="bitwizeTarget"'), 'id first for focus restore');
has(html, '(장르 기본)');
html = bitwizeDialog(base, {genres, targets, picked: {genre: 'trap', found: ['trap'], fallback: false}, target: '-10.5'});
assert.ok(field(html).includes('value="-10.5"'));
has(html, '(장르 기본 -12.0)');
lacks(html, '(장르 기본)');
// 빈 칸이면 장르 기본(요청에서 생략)
html = bitwizeDialog(base, {genres, targets, genre: 'trap', target: ''});
assert.ok(field(html).includes('value=""') && field(html).includes('placeholder="-12"'));
has(html, '(장르 기본)');
assert.equal(targetState(base, 'trap', {targets, target: ''}).send, undefined);
assert.equal(targetState(base, 'trap', {targets, target: 'abc'}).send, undefined);
assert.equal(targetState(base, 'trap', {targets, target: '-10.5'}).send, -10.5);
assert.equal(targetState(base, 'trap', {targets}).send, -12);
// 다른 장르를 고르면 그 장르 기본값
html = bitwizeDialog(base, {genres, targets, genre: 'k-pop'});
assert.ok(field(html).includes('value="-11"'));
// 같은 장르 후보가 직접 정한 목표로 만들어졌으면 그 값을 보여 준다(다시 하기에 그대로), 장르를 바꾸면 기본값
const custom = {...withFile, bitwize_candidate: {...withFile.bitwize_candidate, target: -10}};
html = bitwizeDialog(custom, {genres, targets});
assert.ok(field(html).includes('value="-10"'));
has(html, '(장르 기본 -12.0)');
assert.ok(field(bitwizeDialog(custom, {genres, targets, genre: 'rock'})).includes('value="-14"'));
// 통과한 뒤 다시 열면 완성본에 쓴 장르·목표
const accepted = {...base, bitwize_settings: {genre: 'rock', target: -12.5, style_prompt: 'x'}};
html = bitwizeDialog(accepted, {genres, targets});
has(html, '<option value="rock" selected>');
assert.ok(field(html).includes('value="-12.5"'));
// 장르 목록(기본값)을 불러오는 중: 칸은 꺼지고, 알 수 없는 기본값 대신 빈 칸
html = bitwizeDialog(base, {genres: null});
assert.ok(/ disabled/.test(field(html)) && field(html).includes('value=""'));
// 작업 중에는 잠긴다
assert.ok(/ disabled/.test(field(bitwizeDialog(withFile, {genres, targets, job: {id: 'j9', kind: 'bitwize', status: 'running', progress: 0}}))));

// 10. 팝업 안에서 듣기: 플레이어 블록(열쇠 = 후보 job_id), 구간 비교, 9대역 막대
const bands = [[20, 60], [60, 120], [120, 250], [250, 500], [500, 1000], [1000, 2000], [2000, 4000], [4000, 8000], [8000, 16000]];
const row = base => bands.map((_, i) => base - i * 2);
const listen = {bands, whole: {original: row(-20), result: row(-19)},
  passages: [{start: 42, band: [4000, 8000], delta: 6, original: row(-22), result: [...row(-22).slice(0, 7), -28, -36]},
    {start: 80.5, band: [60, 120], delta: -2.8, original: row(-18), result: row(-18.5)},
    {start: 12, band: [1000, 2000], delta: 1.94, original: row(-25), result: row(-24)}]};
const listened = {...withFile, analysis: {duration: 192, waveform: [0, .5, 1]}, bitwize_candidate: {...withFile.bitwize_candidate, listen}};
const block = playerBlock(listened);
assert.ok(/^<div class="bw-player" data-bw="player" data-player-key="j1">/.test(block), 'player block key');
has(block, '<h3 class="bw-sub">듣기</h3>');
has(block, '0:00 / 3:12');
has(block, '<canvas class="bw-wave" data-bw-wave');
has(block, 'data-action="bwp-toggle"');
has(block, '>원본(같은 음량)</button>');
has(block, '>결과</button>');
assert.equal((block.match(/<audio [^>]*preload="metadata"/g) || []).length, 2, 'two audio elements with preload=metadata');
has(block, 'src="/api/tracks/t1/media/bitwize_original?download=false&amp;v=');
has(block, 'src="/api/tracks/t1/media/bitwize_candidate?download=false&amp;v=');
has(block, '구간 비교 (원본 3초 → 결과 3초)');
has(block, '세 구간 이어서 듣기');
lacks(block, '구간 정보는 다시 만들면 생깁니다');
has(block, '변화가 가장 큰 곳 · 4–8 kHz +6.0 dB');
has(block, '변화가 가장 큰 곳 · 60–120 Hz -2.8 dB');
has(block, '변화가 가장 큰 곳 · 1–2 kHz +1.9 dB');
assert.equal((block.match(/data-action="bwp-passage"/g) || []).length, 3);
has(block, '0:42');
has(block, '1:20');
// 팝업 전체에도 같은 블록이 들어 있다(app.js가 열쇠로 비교)
html = bitwizeDialog(listened, {genres, targets});
has(html, block);
// 대역 이름과 부호
assert.deepEqual(bands.map(bandLabel), ['20–60 Hz', '60–120 Hz', '120–250 Hz', '250–500 Hz', '500–1000 Hz', '1–2 kHz', '2–4 kHz', '4–8 kHz', '8–16 kHz']);
assert.equal(signedDb(1.94), '+1.9 dB'); assert.equal(signedDb(-2.83), '-2.8 dB'); assert.equal(signedDb(0), '0.0 dB');
// 9대역 막대: 원본 9 + 결과 9, 보여 주는 값의 최소~최대로 높이를 맞춘다
const bars = h => h.match(/class="bw-bar [^"]*"/g) || [];
let bb = bandBars(listen, 'whole');
assert.ok(bb.startsWith('<div class="bw-bands" data-bw="bands">'));
assert.equal(bars(bb).length, 18);
assert.equal(bars(bb).filter(b => b.includes('orig')).length, 9);
assert.equal(bars(bb).filter(b => b.includes('res')).length, 9);
has(bb, '곡 전체');
has(bb, 'style="height:100%"');   // 최대(결과 20–60 = -19)
has(bb, 'style="height:8%"');     // 최소(원본 8–16k = -36)
has(bb, 'title="20–60 Hz · 결과 -19.0 dBFS"');
lacks(bb, 'bwp-band');   // 곡 전체일 때는 '곡 전체 보기' 버튼이 없다
// 구간을 고르면 그 구간 값, 바뀐 대역 강조, 곡 전체로 돌아가는 버튼
bb = bandBars(listen, 0);
assert.equal(bars(bb).length, 18);
has(bb, '구간 1 (0:42) · 변화가 가장 큰 곳 · 4–8 kHz +6.0 dB');
has(bb, 'title="8–16 kHz · 결과 -36.0 dBFS"');
assert.equal((bb.match(/class="bw-band hot"/g) || []).length, 1);
has(bb, 'data-action="bwp-band" data-bw-index="whole"');
has(bitwizeDialog(listened, {genres, band: 1}), '구간 2 (1:20)');
// 없는 구간 번호는 곡 전체
has(bandBars(listen, 7), '곡 전체');
// 값이 모두 같아도 0으로 나누지 않는다
const flat = {bands, whole: {original: bands.map(() => -20), result: bands.map(() => -20)}, passages: []};
assert.equal(bars(bandBars(flat)).filter(b => b).length, 18);
has(bandBars(flat), 'style="height:50%"');
lacks(bandBars(flat), 'NaN');
// 구간이 0~2개: 있는 만큼만. 0개면 안내, 1개면 이어서 듣기 버튼 없음
const one = {...listened, bitwize_candidate: {...listened.bitwize_candidate, listen: {...listen, passages: listen.passages.slice(0, 1)}}};
assert.equal((playerBlock(one).match(/data-action="bwp-passage"/g) || []).length, 1);
lacks(playerBlock(one), '이어서 듣기');
const none = {...listened, bitwize_candidate: {...listened.bitwize_candidate, listen: {...listen, passages: []}}};
lacks(playerBlock(none), 'bwp-passage');
lacks(playerBlock(none), '구간 정보는 다시 만들면 생깁니다');
assert.equal(bars(bandBars(none.bitwize_candidate.listen)).length, 18);
// listen이 없는 이전 후보: 플레이어(▶)와 안내, 대역 막대는 비움
const old = playerBlock(withFile);
has(old, 'data-bw-play aria-label="재생"><svg'); has(old, 'data-player-key="j1"'); has(old, '구간 정보는 다시 만들면 생깁니다');
has(bitwizeDialog(withFile, {genres}), '<div class="bw-bands" data-bw="bands"></div>');
// 분석만 한 후보(파일 없음): 플레이어 없음
const analyzed = {...base, bitwize_candidate: {source: base.source, genre: 'trap', analysis, file: null, listen: null, job_id: 'ja'}};
assert.equal(playerBlock(analyzed), '<div class="bw-player" data-bw="player" data-player-key=""></div>');
// escape: 열쇠와 대역 값
const evil = {...listened, bitwize_candidate: {...listened.bitwize_candidate, job_id: 'j"<x>', listen: {...listen, passages: [{...listen.passages[0], band: ['<b>', 8000]}]}}};
const eb = playerBlock(evil);
has(eb, 'data-player-key="j&quot;&lt;x&gt;"');
lacks(eb, '<x>');
lacks(eb, '<b>');
lacks(bandBars(evil.bitwize_candidate.listen, 0), '<b>');

// 11. bitwize 작업 중(잠금): <audio>가 후보 파일을 가리키지 않는다(src 없음, preload="none"). 주소는 data-src에만 둔다.
const audios = h => h.match(/<audio [^>]*>/g) || [];
const lockedBlock = playerBlock(listened, {locked: true});
assert.equal(audios(lockedBlock).length, 2);
for (const a of audios(lockedBlock)) {
  assert.ok(!/\ssrc=/.test(a), `no src while locked: ${a}`);
  assert.ok(a.includes('preload="none"'), 'preload none while locked');
  assert.ok(/data-src="\/api\/tracks\/t1\/media\/bitwize_(original|candidate)\?/.test(a), 'url kept in data-src');
}
has(lockedBlock, 'data-player-key="j1"');   // 열쇠는 같다(잠금이 풀리면 같은 블록을 다시 쓴다)
html = bitwizeDialog(listened, {genres, job: {id: 'j7', kind: 'bitwize', status: 'running', progress: 0.3}});
for (const a of audios(html)) { assert.ok(!/\ssrc=/.test(a)); assert.ok(a.includes('preload="none"')); }
for (const a of audios(bitwizeDialog(listened, {genres}))) { assert.ok(/\ssrc="/.test(a)); assert.ok(a.includes('preload="metadata"')); }
has(block, 'data-bw-notice hidden>음원을 불러오지 못했습니다</p>');
// 12. 구간 0개 안내 문구, master 작업 중 잠금(playerLocked)도 src 없음
has(playerBlock(none), '0.5 dB 넘게 바뀐 곳이 없습니다 (곡이 짧거나 조용한 경우도 포함).');
for (const a of audios(bitwizeDialog(listened, {genres, playerLocked: true}))) { assert.ok(!/\ssrc=/.test(a)); assert.ok(a.includes('preload="none"')); }
for (const a of audios(bitwizeDialog(listened, {genres, playerLocked: false}))) assert.ok(/\ssrc="/.test(a));
console.log('bitwize_dialog: all assertions passed');

// 재생 표시는 그림이고, 상태가 바뀔 때만 다시 그린다
{
  const {playIcon, icon} = await import('../../webstudio/static/views.js');
  let writes = 0, html = '';
  const b = {dataset: {}, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }, set innerHTML(v) { writes++; html = v; }};
  playIcon(b, false, [' 재생', ' 일시 정지']); playIcon(b, false, [' 재생', ' 일시 정지']);
  assert.equal(writes, 1); assert.equal(html, icon('pause') + ' 일시 정지'); assert.equal(b.attrs['aria-label'], '일시 정지');
  playIcon(b, true, [' 재생', ' 일시 정지']);
  assert.equal(writes, 2); assert.equal(html, icon('play') + ' 재생'); assert.equal(b.attrs['aria-label'], '재생');
}

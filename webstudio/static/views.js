export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export const time = s => `${Math.floor((s||0)/60)}:${String(Math.floor((s||0)%60)).padStart(2,'0')}`;
// bitwize 후보의 두 청취본은 곡 레코드의 bitwize_candidate 안에 있다
export const mediaFile = (t, kind) => kind==='bitwize_candidate'?t?.bitwize_candidate?.file:kind==='bitwize_original'?t?.bitwize_candidate?.listen_original:t?.[kind];
export const media = (t, kind, download=false) => `/api/tracks/${t.id}/media/${kind}?download=${download}&v=${encodeURIComponent((kind==='source'?t.audition_source:null)||mediaFile(t,kind)||'')}`;
export const defaults = {highpass:25,lowpass:20000,bass:0,mud:0,mid:0,presence:0,harsh:0,air:0,notch_hz:1000,notch_db:0,notch_q:4,compression:0,width:100,fade_in:0,fade_out:0,cleanup:'off',source:'auto',target:-14,style:'vocal',reference:'Universal'};
const format = (v, unit) => `${Number(v).toLocaleString('en-US',{maximumFractionDigits:1})}${unit}`;
function slider(key, title, description, min, max, step, unit, settings) {
  return `<div class="control"><div class="control-label"><label for="${key}" title="${esc(description)}">${title}</label><output id="out-${key}">${format(settings[key],unit)}</output></div><input id="${key}" data-setting="${key}" data-unit="${unit}" type="range" min="${min}" max="${max}" step="${step}" value="${settings[key]}"><small>${description}</small></div>`;
}
// 작업 단계 (서버 webstudio/flow.py와 같은 규칙). stage = 열린 마지막 단계 번호.
// stage 4는 단계가 아니라 '영상 설정까지 완료' 상태. 이후 파일은 '파일 제작' 화면에서 곡을 골라 만든다.
export const STEPS=['tune','master','lyrics','video'];
export const STEP_NAMES=['사운드 튜닝','마스터링','가사·자막','영상 설정'];
export const DONE=4;
export const isDone=t=>flowStage(t)>=DONE;
export const lastStep=t=>STEPS[Math.min(flowStage(t),STEPS.length-1)];
export function flowStage(t) {
  if(!t?.analysis)return 0;
  let s=t.stage!=null?Number(t.stage):(t.master?4:0);
  s=t.master?Math.max(s,2):Math.min(s,1);
  return Math.max(0,Math.min(4,s));
}
export function shell(t, step) {
  const m=t.analysis,stage=flowStage(t);
  return `<div class="track-hero"><div class="cover-art">${t.image?`<img src="${media(t,'image')}" alt="음원 커버">`:''}</div><div><div class="row"><h2>${esc(t.name)}</h2><button data-action="rename" class="text-link" aria-label="음원 이름 변경">✎</button></div><div class="track-meta"><span>${m?time(m.duration):'분석 중'}</span><span>48 kHz 스테레오</span><span>${t.master?'마스터링 완료':'작업 중'}</span><span>원본은 그대로 보관합니다</span>${(t.suno?.song_url||'').startsWith('https://suno.com/')?`<a class="text-link" href="${esc(t.suno.song_url)}" target="_blank" rel="noopener noreferrer">Suno 원곡 ↗</a><button data-action="suno-link" class="text-link">링크 바꾸기</button>`:'<button data-action="suno-link" class="text-link">Suno 링크 연결</button>'}</div></div><div class="hero-meter">${meter(t,true)}<small>${(p=>p.done?'완성했습니다':`다음 할 일: ${p.next}`)(progressOf(t))}</small></div></div>
  <nav class="steps" aria-label="음악 완성 단계">${STEPS.map((key,i)=>{const locked=i>stage,done=i<stage&&step!==key;return `<button class="step ${step===key?'active':''} ${locked?'locked':''} ${done?'done':''}" data-step="${key}" ${locked?`aria-disabled="true" title="‘${STEP_NAMES[stage]}’ 단계를 마치면 열립니다"`:''}><b>${locked?'🔒':done?'✓':i+1}</b>${STEP_NAMES[i]}</button>`;}).join('')}${stage>=DONE?'<button class="step finish" data-view="files"><b>✓</b>파일 만들기</button>':''}</nav>`;
}
export function empty() {
  return `<div class="welcome"><div><h1>음원 한 곡으로 시작하세요</h1><p>소리 정리, 마스터링, 가사 자막, 영상까지 이 작업실에서 이어서 합니다.</p></div></div>
  <section class="empty-state" id="dropzone"><div class="empty-icon">≋</div><h2>음악을 이곳에 놓아주세요</h2><p>음원을 분석하고, 어울리는 튜닝을 제안합니다.<br>원본은 그대로 보관하고 완성본은 따로 저장합니다.</p><button class="btn primary" data-action="upload">＋ 첫 음원 가져오기</button><button class="btn ghost" data-action="legacy">기존 보관함 불러오기</button><div class="hint spaced">WAV, MP3, FLAC, M4A, OGG, AAC, AIFF 파일 · 최대 512 MB, 15분</div></section>
  <div class="empty-flow"><div class="card"><b>먼저</b><h3>소리를 더 깨끗하게</h3><p>주파수 분석과 쉬운 EQ로 탁함과 날카로움을 정돈하세요.</p></div><div class="card"><b>그다음</b><h3>한 번에 균형 있게</h3><p>원하는 느낌을 고르면 음량과 피크를 자동으로 맞춥니다.</p></div><div class="card"><b>마지막으로</b><h3>음악에서 영상까지</h3><p>고음질 음원, 가사 자막, 커버 영상을 한곳에서 완성하세요.</p></div></div>`;
}
export function listen(t, mode) {
  // 원본·튜닝본·완성본을 같은 자리에서 바꿔 듣고, 평균·최대 음량을 한 표로 본다
  const levels=[['source','원본',t.analysis],['preview','튜닝본',t.preview_metrics],['master','완성본',t.master_report?.after]];
  return `<section class="card listen-card"><div class="section-title"><h3>들어보고 결정하세요</h3><div class="listen-transport"><button class="btn small" data-listen-play aria-label="재생">▶</button><button class="btn small" data-listen-stop aria-label="정지">■</button></div></div><div class="listen-tabs">${levels.map(([k,label])=>`<button class="listen-tab ${mode===k?'active':''}" data-listen="${k}" ${!t[k]?'disabled':''}>${label}</button>`).join('')}</div><table class="listen-levels"><thead><tr><th></th><th>평균 LUFS</th><th>최대 dBTP</th></tr></thead><tbody>${levels.map(([k,label,m])=>`<tr class="${mode===k?'on':''}"><th>${label}</th><td>${m?.lufs??'—'}</td><td>${m?.true_peak_db??'—'}</td></tr>`).join('')}</tbody></table><canvas class="waveform" id="waveform" aria-label="파형. 클릭하여 재생 위치 변경"></canvas><div class="wave-ticks"><span>0:00</span><span>${time(t.analysis?.duration)}</span></div>${t.residual?'<button class="text-link spaced" data-listen="residual">제거된 노이즈 성분 듣기</button>':''}${t.analysis?.clipped_samples?'<p class="notice warning spaced">원본에 0 dBFS 이상 샘플이 있습니다.</p>':''}</section>`;
}
const MODE_KO={gentle:'약하게',normal:'보통',strong:'강하게'};
// 튜닝할 소리: 고른 값이 없으면(auto) 정리한 적이 있을 때 마지막 정리본, 없으면 원본
export const tuneSourceOf=(t,s)=>s.source==='original'||(s.source!=='cleaned'&&!t.cleaned)?'original':'cleaned';
function tuneSource(t,s){const use=tuneSourceOf(t,s),last=t.cleaned?MODE_KO[t.cleanup_rendered_mode]||'':'';
  return `<div class="tune-source"><div><b>튜닝할 소리</b><small>${t.cleaned?`정리본이 있으면 기본으로 마지막 정리본(${last})을 씁니다.`:'아직 정리본이 없어 원본을 씁니다. 위에서 정리본을 만들면 기본으로 정리본을 씁니다.'}</small></div><div class="cleanup-modes"><button data-tune-source="original" class="${use==='original'?'active':''}">원본</button><button data-tune-source="cleaned" class="${use==='cleaned'?'active':''}" ${t.cleaned?'':'disabled title="Deshimmer 정리본을 먼저 만들어 주세요"'}>정리본${last?` · ${last}`:''}</button></div></div>`;}
// 튜닝이 마스터링 방식에 따라 결과에 남는 정도
const ENGINE_NOTE={vocal:'마스터링 ‘보컬 또렷하게’가 탁함 정리, 보컬 +1 dB, 압축을 대신 합니다. 여기서는 나머지 대역만 맞추고 소리 밀도는 0으로 두세요.',auto:'마스터링 ‘자동’이 압축과 음색 균형을 스스로 잡습니다. EQ는 방향만 조금 남고, 소리 밀도는 0으로 두는 것을 권장합니다.',reference:'마스터링 ‘기준곡처럼’은 음색을 기준곡에 다시 맞추므로 여기 EQ는 결과에 거의 남지 않습니다. 저역 컷·스테레오 폭·페이드는 그대로 남습니다.'};
// 자동 튜닝 결과: EQ 바로 위에 이유만 짧게(버튼은 오른쪽 고정 패널)
const autoTuneNote=t=>(t.reasons||[]).length?`<details class="card auto-tune-note"><summary>자동 튜닝 이유 ${t.reasons.length}개</summary><ul class="recommendations">${t.reasons.slice(0,9).map(r=>`<li>${esc(r)}</li>`).join('')}</ul><button class="text-link" data-action="reset">EQ 초기화</button></details>`:'';
export function tuneView(t,s,mode) {
  return `<div class="studio-grid"><div>${tuneSource(t,s)}${autoTuneNote(t)}<section class="card"><div class="section-title"><div><h2>사운드 밸런스</h2><small>필요한 소리는 남기고, 불필요한 대역은 가볍게.</small></div><div class="legend"><span><i class="spectrum"></i>${tuneSourceOf(t,s)==='cleaned'&&t.cleaned_analysis?.file===t.cleaned?'정리본':'원본'} 분포</span><span><i></i>EQ 응답</span></div></div><div class="graph-wrap"><canvas id="spectrum" aria-label="원본 주파수 분포와 필터 응답 그래프"></canvas></div><div class="frequency-labels"><span>20 Hz</span><span>100</span><span>500</span><span>1k</span><span>5k</span><span>20k Hz</span></div><div class="divider"></div><div class="tone-grid">
  ${slider('bass','저음의 무게','100 Hz · 베이스의 깊이',-6,6,.5,' dB',s)}${slider('mud','탁한 느낌','320 Hz · 뭉친 소리 정리',-6,6,.5,' dB',s)}${slider('mid','소리의 중심','1 kHz · 악기의 몸통',-6,6,.5,' dB',s)}${slider('presence','보컬 선명도','2.6 kHz · 가사 전달력',-6,6,.5,' dB',s)}${slider('harsh','날카로운 느낌','4.8 kHz · 자극적인 소리',-6,6,.5,' dB',s)}${slider('air','공기감','10 kHz · 고음의 반짝임',-6,6,.5,' dB',s)}</div>
  <details class="advanced"><summary>세밀하게 조절하기 <span class="hint">컷 필터 · 공진 · 다이내믹</span></summary><div class="advanced-grid">
  ${slider('highpass','저역 컷','아래쪽 주파수를 줄입니다. 0은 끄기.',0,300,5,' Hz',s)}${slider('lowpass','고역 컷','위쪽 주파수를 줄입니다. 22k는 끄기.',4000,22000,250,' Hz',s)}${slider('notch_hz','공진 컷 위치','유난히 튀는 한 대역의 중심',40,16000,10,' Hz',s)}${slider('notch_db','공진 컷 강도','0 dB면 끄기. 과도한 컷은 피하세요.',-12,0,.5,' dB',s)}${slider('notch_q','공진 컷 폭','숫자가 높을수록 좁은 대역만 처리',.5,12,.5,' Q',s)}${slider('compression','소리 밀도','큰 소리와 작은 소리의 차이를 정돈',0,100,5,'%',s)}${slider('width','스테레오 폭','0% 모노 · 100% 원래 공간감',0,130,5,'%',s)}${slider('fade_in','시작 페이드','음악이 부드럽게 시작되도록',0,10,.1,'초',s)}${slider('fade_out','끝 페이드','음악이 부드럽게 사라지도록',0,15,.1,'초',s)}</div></details>
  ${ENGINE_NOTE[s.style]?`<p class="notice spaced">${ENGINE_NOTE[s.style]}</p>`:''}<div class="signal-chain"><span>${tuneSourceOf(t,s)==='cleaned'?'정리본':'원본'}</span><i>→</i><span>컷 · EQ</span><i>→</i><span>밀도 · 공간</span><i>→</i><span>마스터링</span></div></section>
  </div>
  <aside class="right-column"><div class="step-dock"><section class="card step-actions"><div class="step-job" data-step-job></div><button class="btn wide" data-action="bitwize-open">bitwize로 한 번에 완성</button><button class="btn wide" data-action="recommend" title="튜닝할 소리를 기준곡(${esc(s.reference==='custom'?'내 기준 음원':s.reference||'Universal')})과 비교해 EQ를 추천합니다">✧ 자동 튜닝 적용</button><button class="btn wide" data-action="preview">튜닝본 만들기</button><button class="btn primary wide" data-step="master" data-advance="1">다음 · 마스터링</button></section>${listen(t,mode)}</div></aside></div>`;
}
// 내장 기준곡 카드의 아이콘과 설명(기존 Studio에서 쓰던 BandLab 마스터링 결과)
const REF_CARDS={Universal:['○','범용 장르'],Fire:['▲','강렬한 장르'],Clarity:['◇','보컬 중심'],Tape:['▭','따뜻한 감성']};
export function masterView(t,s,mode,refs) {
  const styles=[['vocal','◆','보컬 또렷하게 <span class="algo">(TDR 플러그인 체인)</span>','탁함·치찰음을 정리하고 보컬을 조금 앞으로. 원곡 음색과 숨결은 그대로'],['auto','◎','자동 <span class="algo">(phaselimiter)</span>','곡을 분석해 균형·압축·음량을 스스로 맞춤. 가장 자연스러운 소리']];
  // 기준곡처럼(Matchering): 기준곡마다 카드 하나. 내장 기준(기존 Studio의 BandLab 결과) + 내 기준 음원
  const refCards=[...refs.map(name=>[name,...(REF_CARDS[name]||['♪','등록된 기준곡'])]),['custom','＋',t.reference_file?'직접 등록':'눌러서 올리기']];
  const refOn=r=>s.style==='reference'&&(s.reference===r||(r!=='custom'&&s.reference!=='custom'&&!refs.includes(s.reference)&&r===refs[0]));
  return `<div class="studio-grid"><div>${t.master_engine==='bitwize'?`<p class="notice">bitwize(${esc(t.bitwize_settings?.genre||t.master_report?.genre||'')})로 완성됨 · 아래 방식으로 다시 완성하면 일반 완성본으로 바뀝니다.</p>`:''}${t.master_engine==='external'?`<p class="notice">오토튠·마스터링을 마친 음원을 그대로 완성본으로 쓰고 있습니다 · 아래 방식으로 다시 완성하면 그 결과로 바뀝니다.</p>`:''}<section class="card"><div class="section-title"><div><h2>어떤 느낌으로 완성할까요?</h2><small>사운드 튜닝을 먼저 적용한 뒤 고른 방식으로 마무리합니다.</small></div></div><div class="style-grid">${styles.map(([v,icon,label,desc])=>`<button data-style="${v}" class="style-card ${s.style===v?'selected':''}"><div class="style-icon">${icon}</div><strong>${label}</strong><small>${desc}</small></button>`).join('')}</div>
  <div class="ref-head"><strong>기준곡처럼 <span class="algo">(Matchering)</span></strong><small>고른 기준곡의 음색·밀도를 그대로 따라 합니다. 가장 촘촘하고 꽉 찬 소리.</small></div>
  <div class="ref-grid">${refCards.map(([r,icon,desc])=>r==='custom'&&!t.reference_file?`<button class="style-card ref-card" data-action="reference-upload"><div class="style-icon">${icon}</div><strong>내 기준 음원 <span class="algo">(${desc})</span></strong></button>`:`<button class="style-card ref-card ${refOn(r)?'selected':''}" data-ref-pick="${esc(r)}"><div class="style-icon">${icon}</div><strong>${r==='custom'?'내 기준 음원':esc(r)} <span class="algo">(${desc})</span></strong></button>`).join('')}</div>
  ${t.reference_file?'<button class="text-link spaced" data-action="reference-upload">내 기준 음원 바꾸기</button>':''}</section>
  <section class="card"><div class="section-title"><div><h2>듣기 좋은 음량으로</h2><small>피크는 자동으로 보호하고, 목표 음량은 용도에 맞춥니다.</small></div></div><div class="target-options">${[[-14,'균형 · 기본'],[-16,'여유롭게'],[-12,'더 밀도 있게'],[-18,'다이내믹 보존']].map(([v,l])=>`<button data-target="${v}" class="${s.target===v?'selected':''}">${l} <b>${v}</b></button>`).join('')}</div>${slider('target','목표 평균 음량','LUFS가 높을수록 더 크게 들립니다. 곡에 따라 압축감이 달라집니다.',-24,-9,.5,' LUFS',s)}<div class="notice">WAV 24-bit / 48 kHz · True Peak −1 dBTP 이하 · 저장 후 실제 파일 재검사</div></section>
  </div><aside class="right-column"><div class="step-dock"><section class="card step-actions"><div class="step-job" data-step-job></div><button class="btn wide ${t.master?'':'primary'}" data-action="master">✧ ${t.master?'이 설정으로 다시 완성':'이 설정으로 음악 완성'}</button>${t.master?'<button class="btn primary wide" data-step="lyrics" data-advance="1">다음 · 가사·자막</button>':''}<button class="text-link" data-step="tune">← 튜닝으로</button></section>${listen(t,mode)}</div></aside></div>`;
}
function result(t) {
  const a=t.master_report?.after||{};
  return `<section class="result-hero"><h2>✓ 음악이 완성되었습니다.</h2><p class="hint">저장된 완성본을 직접 분석한 결과입니다.</p><div class="result-stats"><div><strong>${a.lufs??'—'}</strong><small>LUFS · 평균 음량</small></div><div><strong>${a.true_peak_db??'—'}</strong><small>dBTP · 추정 최대 피크</small></div><div><strong>24<span class="hint"> bit</span></strong><small>48 kHz · Stereo</small></div></div></section>`;
}
export function exportView(t,mode,capabilities) {
  return `<div class="studio-grid"><div>${t.master?result(t):'<div class="notice warning">마스터링을 먼저 완료하면 음원과 영상을 내보낼 수 있습니다.</div>'}<div class="export-grid"><section class="card export-card"><div class="format">WAV<span class="hint"> / LOSSLESS</span></div><h3>원음 그대로, 고음질 보관</h3><p class="hint">24-bit · 48 kHz · 무손실 마스터</p><button class="btn primary wide" data-download="master" ${!t.master?'disabled':''}>↓ WAV 다운로드</button></section><section class="card export-card"><div class="format">MP3<span class="hint"> / EVERYWHERE</span></div><h3>어디서나 가볍게 듣기</h3><p class="hint">320 kbps · 인코딩 후 피크 재검사</p><button class="btn wide" ${t.mp3?'data-download="mp3"':'data-action="mp3"'} ${!t.master?'disabled':''}>${t.mp3?'↓ MP3 다운로드':'MP3 만들기'}</button></section></div>
  <section class="card spaced"><div class="section-title"><div><h2>가사와 자막</h2><small>가사를 입력해 자동 배치하거나, 작업한 SRT를 붙여 넣으세요.</small></div><span class="pill">선택</span></div><div class="label-row"><label for="lyrics">원본 가사</label><button class="text-link" data-action="save-text">가사 · 자막 저장</button></div><textarea id="lyrics" placeholder="한 줄에 한 구절씩 입력하세요.">${esc(t.lyrics)}</textarea><label class="select-field spaced">가사 언어<select id="language"><option value="auto">자동 선택 · 가사 문자 기준</option><option value="ko">한국어</option><option value="ja">일본어</option><option value="en">영어</option></select></label><div class="row spread spaced"><small>자동 배치 후에는 직접 타이밍을 확인하세요.</small><button class="btn small" data-action="align" ${!capabilities.alignment?'disabled':''}>✧ 가사 자동 배치</button></div>${!capabilities.alignment?'<div class="hint">자동 배치 모델이 설치되어 있지 않습니다. SRT 직접 편집을 사용할 수 있습니다.</div>':''}<details class="advanced" ${t.srt?'open':''}><summary>자막 타이밍 편집 · SRT</summary><textarea class="spaced mono" id="srt" placeholder="1&#10;00:00:01,000 --> 00:00:04,000&#10;첫 번째 가사">${esc(t.srt)}</textarea><div class="row spread spaced"><button class="text-link" data-action="save-text">변경 저장</button><button class="btn small" data-download="srt">↓ SRT 다운로드</button></div></details></section>
  <section class="card"><div class="section-title"><div><h2>커버 음악 영상</h2><small>이미지에 완성된 음악과 자막, 움직이는 파형을 더하세요.</small></div></div><div class="video-cover">${t.image?`<img src="${media(t,'image')}" alt="영상 배경 이미지">`:'<button class="text-link" data-action="image-upload">＋ 배경 이미지 등록</button>'}</div><div class="row spread"><button class="text-link" data-action="image-upload">${t.image?'이미지 변경':'이미지 선택'}</button><small>JPG · PNG · WebP</small></div><div class="video-controls spaced"><label class="select-field">화면 비율<select id="canvas"><option value="1920x1080">가로 · 1920 × 1080</option><option value="1080x1920">세로 · 1080 × 1920</option><option value="1280x720">가로 · 1280 × 720</option></select></label><label class="select-field">오디오 시각화<select id="visualizer"><option value="bars">움직이는 막대</option><option value="wave">파형</option><option value="none">사용 안 함</option></select></label></div><label class="hint row spaced"><input id="short" type="checkbox">첫 60초로 짧게 만들기</label><div class="row spread spaced"><button class="btn" data-action="video" ${!t.master||!t.image?'disabled':''}>영상 제작</button>${t.video?'<button class="btn primary" data-download="video">↓ MP4 다운로드</button>':''}</div></section></div><aside class="right-column">${listen(t,mode)}<section class="card"><h3>완성본 기록</h3><p class="hint spaced">내보낸 파일과 적용한 설정을 보관합니다. 이후 수정해도 이전 결과는 덮어쓰지 않습니다.</p><button class="text-link spaced" data-view="history">모든 결과 보기</button>${t.report_file?'<div><button class="text-link spaced" data-download="report_file">분석 보고서 다운로드</button></div>':''}</section></aside></div>`;
}
export const bytes = n => n==null ? '—' : n>=1e9 ? (n/1e9).toFixed(2)+' GB' : n>=1e6 ? Math.round(n/1e6)+' MB' : Math.max(0,Math.round(n/1e3))+' KB';
// 곡 기록(완성본 목록 제외)이 지금 가리키는 파일. 이 파일을 쓰는 결과물은 지울 수 없다.
export function filesInUse(t) {
  const found=new Set();
  const walk=v=>{if(Array.isArray(v))v.forEach(walk);else if(v&&typeof v==='object')Object.values(v).forEach(walk);else if(typeof v==='string'&&v.startsWith('tracks/'))found.add(v);};
  for(const [k,v] of Object.entries(t))if(k!=='outputs')walk(v);
  return found;
}
export function libraryView(tracks, archived=[], storage=null) {
  const size=id=>bytes(storage?.tracks?.[id]?.bytes);
  const spare=storage?.reclaimable_bytes||0;
  return `<div class="welcome"><div><h1>음원 보관함</h1><p>${tracks.length}개의 음악, 각자의 이야기를 완성해 보세요.</p></div><div class="row"><button class="btn primary" data-action="import-completed">완성곡 가져오기</button><button class="btn" data-action="legacy">원본 가져오기</button></div></div>
  <section class="card storage-card"><div class="section-title"><div><h2>저장 공간</h2><small>${storage?`전체 ${bytes(storage.total_bytes)} · 정리할 수 있는 용량 ${bytes(spare)}`:'계산 중…'}</small></div><button class="btn small" data-action="storage-cleanup" ${!spare?'disabled':''}>용량 정리</button></div><p class="hint">원본·완성본·MP3·확정한 이미지와 영상은 남기고, 중간 파일·예전 결과·후보를 지웁니다.</p></section>
  <section class="card"><div class="section-title"><label class="hint row"><input id="selectAll" type="checkbox">전체 선택</label><button class="btn primary small" data-action="batch">선택 음원 자동 완성</button></div><table class="table"><thead><tr><th></th><th>트랙</th><th>길이</th><th>상태</th><th>크기</th><th></th></tr></thead><tbody>${tracks.map(t=>`<tr><td><input type="checkbox" data-select-track="${t.id}" aria-label="${esc(t.name)} 선택" ${!t.analysis?'disabled':''}></td><td><button class="title" data-track="${t.id}">${esc(t.name)}</button><small>${new Date(t.created).toLocaleDateString('ko-KR')}</small></td><td>${time(t.analysis?.duration)}</td><td><span class="pill">${t.master?'완성':t.analysis?'준비됨':t.status==='error'?'오류':'분석 중'}</span></td><td class="muted">${size(t.id)}</td><td><div class="row-actions"><button class="text-link" data-track="${t.id}">열기</button><button class="text-link quiet-link" data-action="archive" data-id="${t.id}" aria-label="${esc(t.name)} 보관">보관</button></div></td></tr>`).join('')}</tbody></table>${!tracks.length?'<p class="hint spaced">아직 등록한 음악이 없습니다. 음원 추가로 시작하세요.</p>':''}</section>
  ${archived.length?`<section class="card"><div class="section-title"><div><h2>보관된 곡 <span class="hint">${archived.length}</span></h2><small>작업실 목록과 홈페이지에서 숨겨져 있고 파일은 그대로 있습니다. 복원하면 원래대로 돌아옵니다.</small></div></div><table class="table"><thead><tr><th>트랙</th><th>보관한 날짜</th><th>크기</th><th></th></tr></thead><tbody>${archived.map(t=>`<tr><td><span class="title">${esc(t.name)}</span></td><td>${new Date(t.archived).toLocaleDateString('ko-KR')}</td><td class="muted">${size(t.id)}</td><td><div class="row-actions"><button class="text-link" data-action="restore" data-id="${t.id}">복원</button><button class="text-link danger-link" data-action="purge" data-id="${t.id}">영구 삭제</button></div></td></tr>`).join('')}</tbody></table></section>`:''}
  <p class="hint spaced">선택 음원 자동 완성은 각 곡의 분석 추천을 적용하고 기본 균형 스타일 · −14 LUFS로 순서대로 마스터링합니다.</p>`;
}
export function historyView(tracks,jobs) {
  const outputs=tracks.flatMap(t=>{const used=filesInUse(t);return (t.outputs||[]).map(o=>({...o,track:t,inUse:used.has(o.file)}));}).sort((a,b)=>b.created.localeCompare(a.created));
  return `<div class="welcome"><div><h1>작업 이력</h1><p>만들었던 소리와 결과를 다시 찾아보세요.</p></div></div><section class="card"><h2>내보낸 파일 <span class="hint">${outputs.length}</span></h2><table class="table"><thead><tr><th>음원</th><th>형식</th><th>만든 날짜</th><th></th></tr></thead><tbody>${outputs.map(o=>`<tr><td><button class="title" data-track="${o.track.id}">${esc(o.report?.combined_playlist ? o.report.name+' · 여러 곡 플레이리스트' : o.track.name)}</button><small>${o.report?.profile ? (({shorts:'쇼츠',playlist:'플레이리스트',lyric:'리릭 비디오',i2mv:'i2MV',thumbnail:'썸네일 1280×720'})[o.report.profile]||o.report.profile)+' · ' : ''}${o.report?.after?.lufs?o.report.after.lufs+' LUFS':''}</small></td><td><span class="pill">${o.kind.toUpperCase()}</span></td><td>${new Date(o.created).toLocaleString('ko-KR')}</td><td><div class="row-actions"><a class="text-link" href="/api/tracks/${o.track.id}/media/output?output=${o.id}&download=true">다운로드 ↓</a>${o.inUse?'<span class="hint" title="현재 작업실에서 쓰는 완성본입니다">사용 중</span>':`<button class="text-link danger-link" data-action="delete-output" data-id="${o.track.id}" data-output="${o.id}">삭제</button>`}</div></td></tr>`).join('')}</tbody></table>${!outputs.length?'<p class="hint spaced">완성한 파일이 여기에 기록됩니다.</p>':''}</section><section class="card"><h2>최근 작업</h2>${jobs.slice(-20).reverse().map(j=>`<div class="job spaced ${j.status==='failed'?'failed':''}"><div class="info"><strong>${esc(j.name)} <span class="muted">· ${esc(j.kind)}</span></strong><small>${esc(j.message)}</small></div><span class="hint">${esc(j.status)}</span></div>`).join('')||'<p class="hint spaced">아직 작업 이력이 없습니다.</p>'}</section>`;
}

// ---------- 진행률: 레벨 미터 (튜닝 · 마스터링 · 가사 · 영상 설정 · 파일) ----------
export const FILE_KINDS=[['mp3','MP3'],['thumbnail','썸네일'],['shorts','쇼츠'],['playlist','플레이리스트'],['lyric','리릭'],['i2mv','i2MV']];
const METER_NAMES=['사운드 튜닝','마스터링','가사·자막','영상 설정','파일 제작'];
export function fileState(t,kind){
  if(kind==='mp3')return t.mp3?'made':'none';
  if(kind==='thumbnail')return !t.thumbnail?'none':t.thumbnail_current===false?'changed':'made';
  if(!t['video_'+kind])return 'none';
  const s=t.video_status?.[kind];return s&&!s.current&&!s.imported?'changed':'made';
}
export function progressOf(t){
  const stage=flowStage(t),files=FILE_KINDS.filter(([k])=>fileState(t,k)!=='none').length,stale=!!(t.master&&t.settings_signature&&t.master_signature!==t.settings_signature);
  const cells=[0,1,2,3].map(i=>i<stage?(i===1&&stale?'stale':'on'):i===stage?'now':'');
  cells.push(stage>=DONE?(files?'on':'now'):'');
  const next=stage<DONE?STEP_NAMES[stage]:files?'':'파일 제작';
  return {stage,files,stale,cells,next,done:stage>=DONE&&files>0};
}
export function meter(t,big=false){
  const p=progressOf(t);
  return `<span class="meter ${big?'big':''}" role="img" aria-label="진행: ${p.done?'완성':`다음 ${p.next}`}">${p.cells.map((c,i)=>`<i class="${c}" title="${METER_NAMES[i]}${c==='on'?' 완료':c==='now'?' 차례':c==='stale'?' · 설정이 바뀜':''}"></i>`).join('')}</span>`;
}

// ---------- 대시보드: 모든 곡의 진행과 지금 돌아가는 작업 ----------
export const JOB_NAMES={analyze:'음원 분석',master:'마스터링',preview:'미리 듣기',cleanup:'노이즈 정리',align:'가사 자동 배치',mp3:'MP3 저장',video:'영상 제작',video_export:'영상 제작',video_preview:'영상 미리보기',playlist_video:'플레이리스트 영상',ai_image:'AI 이미지',ai_prompt:'AI 프롬프트',i2mv_plan:'씬 구성 추천',i2mv_cut:'컷 그리기',i2mv_auto:'컷 자동 그리기',i2mv_draft:'돌려보기 인코딩',aimv_gen:'AI 영상 생성',aimv_sr:'AI 영상 SR',aimv_prompt:'AI 영상 프롬프트',aimv_prepare:'AI 영상 준비',bitwize:'bitwize 완성',bitwize_analyze:'bitwize 분석',suno_timing:'Suno 가사 타이밍 맞추기'};
export function dashboardView(tracks,jobs){
  const live=jobs.filter(j=>['running','queued'].includes(j.status)).sort((a,b)=>(a.created||'').localeCompare(b.created||''));
  const done=tracks.filter(t=>progressOf(t).done).length,video=tracks.filter(t=>flowStage(t)>=DONE).length;
  const cover=t=>{const k=['album_cover','image','shorts_image','playlist_image'].find(k=>t[k]);return k?`<img src="${media(t,k)}" alt="" loading="lazy">`:'♪';};
  const rows=tracks.map(t=>{const p=progressOf(t);
    return `<tr><td><button class="cell" data-track="${t.id}"><span class="dash-name"><span class="cover">${cover(t)}</span><span><strong>${esc(t.name)}</strong><small>${t.analysis?time(t.analysis.duration):'분석 중'}</small></span></span></button></td>
    <td><button class="cell" data-track="${t.id}" tabindex="-1">${meter(t)}</button></td>
    ${FILE_KINDS.map(([k,l])=>{const s=fileState(t,k);return `<td class="c hide-m"><span class="cell"><i class="file-dot ${s==='none'?'':s}" title="${l} ${s==='made'?'만듦':s==='changed'?'설정이 바뀜 · 다시 만들기 권장':'아직 없음'}"></i></span></td>`;}).join('')}
    <td><button class="cell" data-track="${t.id}" tabindex="-1"><span class="dash-next ${p.done?'done':''}">${p.done?'완성':`다음: ${p.next}`}</span></button></td></tr>`;}).join('');
  return `<div class="dash-head"><div><h1>작업 현황</h1><p>${tracks.length?`${tracks.length}곡 가운데 ${video}곡이 영상 설정까지 끝났고, ${done}곡은 파일까지 만들었습니다.`:'아직 등록한 곡이 없습니다.'}</p></div></div>
  <section class="dash-live" aria-label="돌아가는 작업">${live.map(j=>`<button class="dash-job" data-track="${j.track_id}"><span><strong>${esc(JOB_NAMES[j.kind]||'작업')} · ${esc(j.name||'')}</strong><small>${esc(j.message||'')}</small></span><span class="bar"><span style="width:${Math.round((j.progress||0)*100)}%"></span></span><span class="dash-num">${j.status==='queued'?'대기':Math.round((j.progress||0)*100)+'%'}</span></button>`).join('')}</section>
  ${tracks.length?`<section class="card dash-table-wrap"><table class="dash-table"><thead><tr><th>곡</th><th>진행</th>${FILE_KINDS.map(([,l])=>`<th class="c hide-m">${l}</th>`).join('')}<th>다음 할 일</th></tr></thead><tbody>${rows}</tbody></table></section>
  <div class="dash-legend"><span>${meter({analysis:{},stage:2,master:'x'})} 진행 칸은 왼쪽부터 튜닝, 마스터링, 가사, 영상 설정, 파일 순서</span><span><i class="file-dot made"></i> 만든 파일</span><span><i class="file-dot changed"></i> 설정이 바뀌어 다시 만들기 권장</span><span><i class="file-dot"></i> 아직 없음</span><span>곡을 누르면 그 곡의 다음 단계로 바로 갑니다.</span></div>`
  :`<section class="card dash-empty"><p>음원을 추가하면 여기에서 곡마다 어디까지 했는지 한눈에 볼 수 있습니다.</p></section>`}`;
}

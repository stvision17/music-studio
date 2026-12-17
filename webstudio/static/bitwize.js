// bitwize로 한 번에 완성: 팝업 HTML(순수 함수). 곡의 작업 상태와 bitwize_candidate만 보고 그린다.
import {esc,media,time} from './views.js?v=123';
export const ISSUE_KO={muddy_low_mids:'저중역이 탁함',harsh_highmids:'고중역이 날카로움',already_dark:'어두운 편',elevated_noise_floor:'잡음 바닥이 높음',clicks_detected:'클릭 있음',sub_rumble:'초저역 울림',empty_audio:'소리 없음'};
export const CHECK_KO={format:'파일 형식',mono:'모노 호환',phase:'위상',clipping:'클리핑',truepeak:'최고치(True Peak)',clicks:'클릭',silence:'앞뒤 무음',spectral:'주파수 균형'};
export const VERDICT_KO={PASS:'통과',WARN:'경고',FAIL:'실패'};
const num=(v,d=1)=>Number.isFinite(Number(v))&&v!==null?Number(v).toFixed(d):'—';
// 분석 결과 한 줄: 클릭 수 · 문제 · 최고치 · LUFS
export function analysisLine(a){
  if(!a)return '';
  const issues=(a.issues||[]).filter(i=>i!=='clicks_detected').map(i=>ISSUE_KO[i]||i);
  return [`클릭 ${a.click_count??0}`,...(issues.length?issues:['문제 없음']),`최고치 ${num(a.true_peak_db)} dB`,`${num(a.lufs)} LUFS`].map(esc).join(' · ');
}
// 검사 결과: verdict 한 줄 + 경고·실패 항목과 그 이유(qc.details[항목], 없으면 항목 이름만)
export function qcRows(qc){
  if(!qc)return '';
  const names=new Set([...Object.keys(qc.qc||{}),...Object.keys(qc.checks||{})]);
  const status=n=>{const c=qc.checks?.[n],v=qc.qc?.[n];return String((c&&typeof c==='object'?c.status:null)||(v&&typeof v==='object'?v.status:v)||'').toUpperCase();};
  const detail=n=>{const c=qc.checks?.[n],v=qc.qc?.[n];return qc.details?.[n]||(c&&typeof c==='object'&&c.detail)||(v&&typeof v==='object'&&v.detail)||'';};
  const bad=[...names].filter(n=>['WARN','FAIL'].includes(status(n)));
  const verdict=String(qc.verdict||'').toUpperCase();
  const head=`<p class="bw-qc-head ${esc(verdict.toLowerCase())}"><b>검사: ${esc(VERDICT_KO[verdict]||qc.verdict||'—')}</b> · ${num(qc.lufs)} LUFS · ${num(qc.true_peak_db)} dBTP</p>`;
  return head+(bad.length?`<ul class="bw-qc-list">${bad.map(n=>`<li class="${esc(status(n).toLowerCase())}"><b>${esc(VERDICT_KO[status(n)])}</b> ${esc(CHECK_KO[n]||n)}${detail(n)?` · ${esc(detail(n))}`:''}</li>`).join('')}</ul>`:'')+(verdict&&verdict!=='PASS'?'<p class="hint">경고·실패여도 들어 보고 괜찮으면 통과시킬 수 있습니다. 예: 24-bit 형식 경고는 소리와 무관합니다.</p>':'');
}
// t: 팝업을 연 곡. genres: 전체 장르(null이면 불러오는 중). missing: 엔진이 없을 때 이유.
// picked: 스타일 문구에서 고른 결과 {genre,found,fallback}. job: 이 곡의 bitwize 작업(진행 중 또는 마지막 실패).
// busy: 이 곡의 다른 작업이 진행 중. style·genre: 사용자가 입력 중인 문구와 고른 장르.
// 팝업에 보이는 장르(고른 장르 > 문구 추천 > 후보 장르 > 완성본 장르 > pop). 실행할 때도 같은 규칙으로 목표 음량을 정한다.
export function chosenGenre(t,{genre,picked}={}){return genre||picked?.genre||t.bitwize_candidate?.genre||t.bitwize_settings?.genre||'pop';}
// 목표 음량 칸. target: 사용자가 입력한 글(undefined면 아직 안 건드림). targets: 장르별 기본값(null이면 불러오는 중).
// 보이는 값: 입력한 글 > 같은 장르 후보(없으면 완성본)의 목표 > 장르 기본. send: 요청에 넣을 값(빈 칸·잘못된 값이면 undefined = 장르 기본).
export function targetState(t,chosen,{targets=null,target}={}){
  const raw=targets?.[chosen],def=raw!=null&&Number.isFinite(Number(raw))?Number(raw):null;
  const prev=t.bitwize_candidate||t.bitwize_settings||null;
  const prevTarget=prev&&prev.genre===chosen&&prev.target!=null&&Number.isFinite(Number(prev.target))?Number(prev.target):null;
  const value=target!=null?String(target):prevTarget!=null?String(prevTarget):def!=null?String(def):'';
  const n=value.trim()===''?NaN:Number(value),send=Number.isFinite(n)?n:undefined;
  return {value,def,send,isDefault:send===undefined||(def!=null&&Math.abs(send-def)<0.05)};
}
// error: 팝업 안에 보여 줄 마지막 요청 오류(알림 토스트는 팝업 배경에 가려진다).
// band: 대역 막대에 보여 줄 것('whole' 또는 구간 번호). playerLocked: 플레이어 잠금(bitwize·master 작업 중, 없으면 bitwize 작업 진행 여부).
export function bitwizeDialog(t,{genres=null,missing=null,picked=null,job=null,busy=false,style,genre,error=null,targets=null,target,band='whole',playerLocked}={}){
  const c=t.bitwize_candidate||null;
  const text=style??t.style_prompt??c?.style_prompt??t.bitwize_settings?.style_prompt??'';
  const chosen=chosenGenre(t,{genre,picked});
  const active=!!job&&['running','queued'].includes(job.status),failed=!!job&&['failed','interrupted'].includes(job.status);
  const locked=active||busy,loading=genres==null,blocked=!!missing||loading;
  const off=locked||blocked?' disabled':'';
  const list=loading?[chosen]:genres.includes(chosen)?genres:[chosen,...genres];
  const found=picked?(picked.fallback||!(picked.found||[]).length?'<span class="bw-found warning-text">찾지 못해 pop으로 했습니다</span>':`<span class="bw-found">문구에서 찾음: ${esc(picked.found.join(', '))}</span>`)+((picked.excluded||[]).length?`<span class="bw-found">제외 표시라 장르로 보지 않음: ${esc(picked.excluded.join(', '))}</span>`:''):'';
  const ts=targetState(t,chosen,{targets,target});
  const targetNote=ts.isDefault?'장르 기본':ts.def!=null?`장르 기본 ${num(ts.def)}`:'';
  const analysis=c?.analysis?`<p class="bw-analysis">${analysisLine(c.analysis)}${c.genre!==chosen?` <small class="hint">(${esc(c.genre)} 기준)</small>`:''}</p>`:'';
  const progress=active?`<div class="bw-progress"><progress max="1" value="${Number(job.progress)||0}"></progress><small>${esc(job.status==='queued'?'대기 중':job.message||'처리 중')} · ${Math.round((Number(job.progress)||0)*100)}%</small><button class="text-link" data-cancel="${esc(job.id)}">작업 취소</button></div>`:failed?`<p class="notice warning bw-failed">${esc(job.message||'bitwize 작업이 실패했습니다.')}</p>`:'';
  const hasFile=!!c?.file,id=esc(t.id);
  // 칸마다 data-bw 열쇠를 둔다. 다시 그릴 때 바뀐 칸만 바꾸고, 문구 칸(입력 중인 글·한글 조합)은 건드리지 않는다.
  return `<div class="bitwize-dialog" data-bitwize-track="${id}"><h2 data-bw="title">bitwize로 한 번에 완성</h2>
<p class="hint" data-bw="note">bitwize는 원본을 씁니다. Deshimmer 정리본과 튜닝 슬라이더는 적용되지 않습니다.</p>
<div data-bw="missing">${missing?`<p class="notice warning">${esc(missing)}</p>`:''}</div>
<div data-bw="error">${error?`<p class="notice warning">${esc(error)}</p>`:''}</div>
<div class="bw-row" data-bw="style"><label for="bitwizeStyle">스타일</label><textarea id="bitwizeStyle" data-bitwize-style rows="3" maxlength="2000" placeholder="Suno 스타일 문구를 붙여 넣으세요. 예: K-pop trap-pop, heavy 808 bass">${esc(text)}</textarea></div>
<div class="bw-row" data-bw="genre"><label for="bitwizeGenre">장르</label><div class="bw-genre"><select id="bitwizeGenre" data-bitwize-genre${locked||loading?' disabled':''}>${list.map(g=>`<option value="${esc(g)}"${g===chosen?' selected':''}>${esc(g)}</option>`).join('')}</select>${found}</div></div>
<div class="bw-row" data-bw="target"><label for="bitwizeTarget">목표 음량</label><span class="bw-target"><input id="bitwizeTarget" data-bitwize-target type="number" min="-24" max="-9" step="0.5" inputmode="decimal" value="${esc(ts.value)}" placeholder="${ts.def==null?'':esc(String(ts.def))}"${off}> LUFS${targetNote?` <small class="hint">(${esc(targetNote)})</small>`:''}</span></div>
<div class="bw-step" data-bw="analyze"><button class="btn small" data-action="bitwize-analyze" data-id="${id}"${off}>분석</button>${analysis}</div>
<div class="bw-step" data-bw="run"><button class="btn small" data-action="bitwize-run" data-id="${id}"${off}>튜닝 및 마스터링</button>${progress}</div>
${playerBlock(t,{locked:playerLocked??active})}
${hasFile?bandBars(c.listen,band):bandBars(null)}
<div class="bw-qc" data-bw="qc">${hasFile?qcRows(c.qc):''}</div>
<div class="dialog-actions bw-actions" data-bw="actions">${hasFile?`<button class="btn primary" data-action="bitwize-accept" data-id="${id}"${off}>통과 · 완성본으로 저장</button><button class="btn" data-action="bitwize-run" data-id="${id}"${off}>다시 하기</button>`:''}<button class="btn ghost" data-action="bitwize-discard" data-id="${id}">취소</button></div></div>`;
}
// ---------- 팝업 안에서 듣기: 플레이어 블록과 9대역 막대 ----------
// 대역 이름: 1 kHz 미만은 Hz, 그 위는 kHz. 예: "20–60 Hz", "500–1000 Hz", "4–8 kHz"
export function bandLabel(band){
  const [lo,hi]=(band||[]).map(Number);
  if(!Number.isFinite(lo)||!Number.isFinite(hi))return '—';
  return lo>=1000?`${lo/1000}–${hi/1000} kHz`:`${lo}–${hi} Hz`;
}
const bandShort=band=>{const k=v=>Number(v)>=1000?`${Number(v)/1000}k`:String(v);return `${k(band?.[0])}–${k(band?.[1])}`;};
// 부호와 소수 한 자리: "+1.9 dB", "-2.8 dB"
export function signedDb(v){const n=Number(v);if(!Number.isFinite(n))return '—';const s=n.toFixed(1);return `${n>0&&s!=='0.0'?'+':''}${s} dB`;}
export const passageLabel=p=>`변화가 가장 큰 곳 · ${bandLabel(p?.band)} ${signedDb(p?.delta)}`;
// 구간 거르기(시작 시각이 숫자인 것만). app.js의 구간 액션도 같은 함수를 쓴다(번호가 어긋나지 않게).
export const passagesOf=listen=>Array.isArray(listen?.passages)?listen.passages.filter(p=>Number.isFinite(Number(p?.start))):[];
// 플레이어 블록. 후보 job_id가 열쇠다. 다시 그릴 때 열쇠가 같으면 app.js가 이 블록을 바꾸지 않는다(재생이 끊기지 않게).
// locked: 이 곡의 bitwize 작업 중. <audio>에 src를 넣지 않고 preload=none(서버가 이전 후보 폴더를 지울 수 있게). 주소는 data-src에 둔다.
export function playerBlock(t,{locked=false}={}){
  const c=t?.bitwize_candidate||null;
  if(!c?.file)return '<div class="bw-player" data-bw="player" data-player-key=""></div>';
  const key=String(c.job_id||c.file),passages=passagesOf(c.listen),dur=Number(t.analysis?.duration)||0;
  const count=passages.length,many=['','','두','세'][count]||String(count);
  const list=!c.listen?'<p class="hint bw-no-listen">구간 정보는 다시 만들면 생깁니다</p>'
    :count?`<div class="bw-passages-head"><h4>구간 비교 (원본 3초 → 결과 3초)</h4>${count>1?`<button class="btn small" data-action="bwp-passages">${esc(many)} 구간 이어서 듣기</button>`:''}</div><ol class="bw-passages">${passages.map((p,i)=>`<li><button class="bw-passage" data-action="bwp-passage" data-bw-index="${i}"><b class="bw-pnum">${i+1}</b><span>${esc(passageLabel(p))}</span><small>${esc(time(Number(p.start)))}</small></button></li>`).join('')}</ol>`
    :'<p class="hint">0.5 dB 넘게 바뀐 곳이 없습니다 (곡이 짧거나 조용한 경우도 포함).</p>';
  return `<div class="bw-player" data-bw="player" data-player-key="${esc(key)}"><h3 class="bw-sub">듣기</h3>
<div class="bw-transport"><button class="btn small bw-play" data-action="bwp-toggle" data-bw-play aria-label="재생">▶</button><span class="bw-time" data-bw-time>0:00 / ${esc(time(dur))}</span><span class="bw-switch" role="group" aria-label="듣는 소리"><button class="btn small" data-action="bwp-use" data-bw-kind="original" aria-pressed="false">원본(같은 음량)</button><button class="btn small active" data-action="bwp-use" data-bw-kind="result" aria-pressed="true">결과</button></span></div>
<canvas class="bw-wave" data-bw-wave aria-label="파형. 클릭하면 그 위치로 이동합니다"></canvas>
${['original','result'].map(k=>{const u=esc(media(t,k==='original'?'bitwize_original':'bitwize_candidate'));return `<audio data-bw-audio="${k}" data-src="${u}" preload="${locked?'none':'metadata'}"${locked?'':` src="${u}"`}></audio>`;}).join('')}<p class="notice warning bw-notice" data-bw-notice hidden>음원을 불러오지 못했습니다</p>
${list}</div>`;
}
// 9대역 막대(원본·결과 나란히). which: 'whole' 또는 구간 번호. 막대 높이는 보여 주는 값들의 최소~최대로 맞춘다(절대 dBFS라 차이가 보이게).
export function bandBars(listen,which='whole'){
  const passages=passagesOf(listen),bands=Array.isArray(listen?.bands)?listen.bands:[];
  const i=which==='whole'||which==null?-1:Number(which),p=Number.isInteger(i)&&i>=0&&i<passages.length?passages[i]:null;
  const set=p||listen?.whole;
  if(!listen||!bands.length||!set)return '<div class="bw-bands" data-bw="bands"></div>';
  const vals=k=>bands.map((_,j)=>Number(set[k]?.[j]));
  const orig=vals('original'),res=vals('result'),all=[...orig,...res].filter(Number.isFinite);
  const lo=all.length?Math.min(...all):0,hi=all.length?Math.max(...all):0;
  const height=v=>!Number.isFinite(v)?0:hi-lo<1e-9?50:Math.round(8+(v-lo)/(hi-lo)*92);
  const db=v=>Number.isFinite(v)?`${v.toFixed(1)} dBFS`:'—';
  const bar=(cls,name,v,band)=>`<i class="bw-bar ${cls}" style="height:${height(v)}%" title="${esc(`${bandLabel(band)} · ${name} ${db(v)}`)}"></i>`;
  const title=p?`구간 ${i+1} (${time(Number(p.start))}) · ${passageLabel(p)}`:'곡 전체';
  return `<div class="bw-bands" data-bw="bands"><div class="bw-bands-head"><h4>주파수 대역 · ${esc(title)}</h4><span class="bw-legend"><i class="orig"></i>원본(같은 음량) <i class="res"></i>결과</span>${p?'<button class="text-link" data-action="bwp-band" data-bw-index="whole">곡 전체 보기</button>':''}</div>
<div class="bw-bars">${bands.map((band,j)=>`<div class="bw-band${p&&j===bands.findIndex(b=>String(b)===String(p.band))?' hot':''}"><div class="bw-pair">${bar('orig','원본',orig[j],band)}${bar('res','결과',res[j],band)}</div><small>${esc(bandShort(band))}</small></div>`).join('')}</div></div>`;
}

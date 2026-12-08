// 음원 등록 창: WAV 파일 선택 또는 Suno 링크로 등록. 이미 등록한 곡에 Suno 링크(정보)만 걸 수도 있다.
// Suno 링크는 서버가 Claude CLI(Suno MCP)로 곡 정보를 읽고, WAV 다운로드에 다운로드 가능 횟수를 써야 하면 여기서 승인을 받은 뒤에만 받는다.
export function createSunoImport({api,openDialog,notify,esc,onTrack,onLinked,pickFile,tracks=()=>[]}){
  let clip=null,credits=null,existing=null,busy=false,link='',target=null;   // target: 링크만 걸 곡(곡 화면에서 열었을 때)
  const $=id=>document.getElementById(id);
  const time=s=>s?`${Math.floor(s/60)}:${String(Math.round(s%60)).padStart(2,'0')}`:'';
  const creditLine=()=>credits?`<p class="hint suno-credits">다운로드 가능 횟수 <strong>${credits.download??'?'}회</strong>${credits.credits!=null?` · 크레딧 ${Number(credits.credits).toLocaleString('ko-KR')}`:''}${credits.plan?` · ${esc(credits.plan)}`:''}</p>`:'';
  const status=(text,kind='')=>{const el=$('sunoStatus');if(el){el.textContent=text;el.className=`hint suno-status ${kind}`;}};
  const lock=on=>{busy=on;document.querySelectorAll('#dialog [data-suno]').forEach(b=>{if(b.dataset.suno!=='close')b.disabled=on;});};
  const linkField=()=>`<label class="select-field">Suno 곡 링크<input id="sunoLink" type="url" placeholder="https://suno.com/song/…" value="${esc(link)}" autocomplete="off"></label>
      <div class="row spaced"><button class="btn primary" data-suno="lookup">Suno에서 곡 정보 가져오기</button></div>
      <p id="sunoStatus" class="hint suno-status" role="status"></p>`;
  const live=()=>tracks().filter(t=>!t.archived);
  const timingNote=t=>({suno:' 가사 타이밍도 넣었습니다.',suno_diff:' 가사 타이밍도 넣었습니다. 올린 음원 길이가 Suno 원곡과 달라서 어긋날 수 있으니 가사 단계에서 확인해 주세요.',kept:' 이미 맞춘 가사 타이밍은 그대로 두었습니다.',kept_scenes:' 씬 구성이 자막 줄에 맞춰져 있어 가사 타이밍은 바꾸지 않았습니다.'})[t.suno?.timing]||'';

  // opts.target: 곡 화면의 'Suno 링크 연결'에서 연 경우 그 곡 id
  function start(opts={}){
    target=opts.target||null;
    if(target){
      const t=live().find(x=>x.id===target);
      if(t?.suno?.song_url&&!link)link=t.suno.song_url;
      openDialog(`<h2>Suno 링크 연결</h2><p class="hint"><strong>${esc(t?.name||'')}</strong>에 Suno 곡 정보(가사·스타일·제외 스타일·모델)를 붙입니다. 음원은 그대로 두고, 다운로드 가능 횟수도 쓰지 않습니다.</p>${linkField()}`);
    }else{
      openDialog(`<h2>음원 등록</h2><p class="hint">WAV 파일을 올리거나, Suno 곡 링크를 넣으면 가사·스타일까지 함께 가져옵니다. 이미 등록한 곡에 링크만 걸 수도 있습니다.</p>
      <div class="suno-choice"><button class="btn" data-suno="file">＋ 오디오 파일 선택</button><span class="hint">WAV, MP3, FLAC 등 · 최대 512 MB, 15분</span></div>
      <label class="check"><input type="checkbox" id="upMastered"> 오토튠·마스터링까지 끝낸 음원 (튜닝·마스터링 없이 그대로 완성본으로 쓰고 가사·자막 단계로 갑니다)</label>
      <div class="divider"></div>${linkField()}`);
    }
    setTimeout(()=>$('sunoLink')?.focus(),50);
  }

  // 이미 등록한 곡에 붙이기: 곡 고르기 + 가사·스타일 덮어쓰기 여부
  function linkBlock(){
    const list=live().sort((a,b)=>a.name.localeCompare(b.name,'ko'));
    const norm=x=>(x||'').toLowerCase().replace(/[^0-9a-z가-힣]/g,'');
    const pick=target||existing?.id||list.find(t=>norm(t.name)===norm(clip.title))?.id||'';
    const fixed=target&&list.find(t=>t.id===target);
    const choose=fixed?`<p class="hint">연결할 곡: <strong>${esc(fixed.name)}</strong>${fixed.suno?.id&&fixed.suno.id!==clip.id?' · 지금 걸린 다른 Suno 링크를 바꿉니다':''}</p>`
      :`<label class="select-field">이미 등록한 곡에 링크만 걸기<select id="sunoTarget"><option value="">곡을 고르세요</option>${list.map(t=>`<option value="${esc(t.id)}"${t.id===pick?' selected':''}>${esc(t.name)}${t.suno?.id?' · Suno 연결됨':''}</option>`).join('')}</select></label>`;
    return `<div class="suno-link-box">${choose}
      <label class="check"><input type="checkbox" id="sunoOverwrite"> 이미 쓴 가사·스타일·가사 타이밍도 Suno 것으로 바꾸기</label>
      <div class="row"><button class="btn${target?' primary':''}" data-suno="link">이 곡에 Suno 정보 붙이기</button>${target?'<button class="btn ghost" data-suno="back">다른 링크</button>':''}</div>
      <p class="hint">음원은 바꾸지 않고 다운로드 가능 횟수도 쓰지 않습니다. 체크하지 않으면 비어 있는 가사·스타일·타이밍만 채웁니다.</p></div>`;
  }

  function card(){
    const lines=(clip.lyrics||'').split('\n');
    const actions=target?linkBlock():`${creditLine()}
      <div id="sunoConfirm"></div>
      <div class="row spaced"><button class="btn primary" data-suno="import">WAV 가져와서 등록</button><button class="btn" data-suno="own">정보만 쓰고 음원은 직접 올리기</button><button class="btn ghost" data-suno="back">다른 링크</button></div>
      <p class="hint">직접 올리기는 다운로드 가능 횟수를 쓰지 않습니다. 고른 파일로 곡을 등록하고 위 가사·스타일 정보를 함께 저장합니다.</p>
      <label class="check"><input type="checkbox" id="sunoMastered"> 오토튠·마스터링까지 끝낸 음원 (튜닝·마스터링 없이 그대로 완성본으로 쓰고 가사·자막 단계로 갑니다)</label>
      <input id="sunoFile" type="file" accept="audio/*,.wav,.mp3,.flac,.m4a,.aiff" hidden>
      <div class="divider"></div>${linkBlock()}`;
    openDialog(`<h2>${target?'Suno 링크 연결':'Suno 곡 등록'}</h2>
      <div class="suno-card">${clip.cover?`<img src="${esc(clip.cover)}" alt="커버">`:''}<div>
        ${target?`<p><strong>${esc(clip.title)}</strong></p>`:`<label class="select-field">곡 이름<input id="sunoName" maxlength="150" value="${esc(clip.title)}"></label>`}
        <p class="hint">${[time(clip.duration),clip.model,clip.visibility==='private'?'비공개 곡':''].filter(Boolean).map(esc).join(' · ')}</p>
        ${existing&&existing.id!==target?`<p class="notice">이미 이 링크가 걸린 곡이 있습니다: <strong>${esc(existing.name)}</strong>.${target?'':' 그래도 새로 등록할 수 있습니다.'}</p>`:''}
      </div></div>
      ${clip.style?`<h3 class="style-sub">스타일</h3><p class="suno-text">${esc(clip.style)}</p>`:''}
      ${clip.negative_style?`<h3 class="style-sub">제외 스타일</h3><p class="suno-text">${esc(clip.negative_style)}</p>`:''}
      <h3 class="style-sub">가사 ${clip.lyrics?`<small class="hint">${lines.length}줄 · 지문 포함 그대로 저장</small>`:''}</h3>
      <pre class="suno-lyrics">${clip.lyrics?esc(clip.lyrics):'가사가 없습니다.'}</pre>
      <p class="hint suno-timing">${clip.timing_lines?`가사 타이밍 <strong>${clip.timing_lines}줄</strong> · Suno 정렬 결과를 그대로 저장합니다(음성인식 없음). 직접 올린 음원이 원곡과 길이가 다르면 가사 단계에서 확인해 주세요.`:clip.timing==='processing'?'Suno가 아직 가사 타이밍을 만드는 중입니다(최대 10분). 나중에 링크를 다시 걸면 받아집니다.':clip.timing==='error'||clip.timing==='none'?'Suno 가사 타이밍을 읽지 못했습니다. 가사 단계의 자동 배치를 쓰세요.':'Suno 가사 타이밍이 없습니다. 가사 단계의 자동 배치를 쓰세요.'}</p>
      ${actions}
      <p id="sunoStatus" class="hint suno-status" role="status"></p>`);
  }

  // 이미 등록한 곡에 정보만 붙인다
  async function linkTrack(){
    const id=target||$('sunoTarget')?.value;
    if(!id){status('정보를 붙일 곡을 골라 주세요.','error');return;}
    lock(true);status('정보를 붙이는 중');
    try{
      const {track}=await api('/suno/attach',{method:'POST',body:JSON.stringify({id:clip.id,track:id,source:'linked',overwrite:!!$('sunoOverwrite')?.checked})});
      $('dialog').close();notify(`${track.name} · Suno 링크와 곡 정보를 붙였습니다.${timingNote(track)}`);await (onLinked||onTrack)(track);
    }catch(e){status(e.message,'error');}
    finally{lock(false);}
  }

  // 작업 시작 → 1초마다 상태 확인
  async function task(path,body,label){
    lock(true);const began=Date.now();
    const tick=setInterval(()=>status(`${label} · ${Math.round((Date.now()-began)/1000)}초`),1000);status(label);
    try{
      const {task:id}=await api(path,{method:'POST',body:JSON.stringify(body)});
      for(;;){await new Promise(r=>setTimeout(r,1000));const t=await api(`/suno/tasks/${id}`);
        if(t.status==='done')return t.result;if(t.status==='failed')throw new Error(t.error);}
    }finally{clearInterval(tick);lock(false);}
  }

  async function lookup(){
    link=($('sunoLink')?.value||'').trim();if(!link){status('Suno 곡 링크를 넣어 주세요.','error');return;}
    try{const r=await task('/suno/lookup',{link},'Suno에서 곡 정보를 읽는 중 (보통 10~30초)');clip=r.clip;credits=r.credits;existing=r.existing;card();}
    catch(e){status(e.message,'error');}
  }

  async function bring(confirm){
    const name=($('sunoName')?.value||'').trim()||clip.title;
    try{
      const r=await task('/suno/import',{id:clip.id,confirm,name},confirm?'다운로드 가능 횟수 1회를 써서 WAV를 받는 중':'WAV를 받을 수 있는지 확인하고 받는 중 (30초~1분)');
      if(r.credits)credits=r.credits;
      if(r.need_confirm){
        const left=credits?.download;
        $('sunoConfirm').innerHTML=`<div class="notice suno-ask"><p>이 곡을 WAV로 받으려면 <strong>다운로드 가능 횟수 1회</strong>를 씁니다.${left!=null?` 남은 횟수 ${left}회 → ${left-1}회`:''}</p><div class="row"><button class="btn primary" data-suno="confirm">1회 써서 받기</button><button class="btn ghost" data-suno="cancel">받지 않기</button></div></div>`;
        status('승인하시면 받습니다.');return;
      }
      if(r.processing){status('Suno가 WAV 파일을 준비하고 있습니다. 잠시 뒤 다시 눌러 주세요.','error');return;}
      $('dialog').close();notify(`${r.track.name} · Suno에서 가져와 등록했습니다. 소리 분석을 시작합니다.`);await onTrack(r.track);
    }catch(e){status(e.message,'error');}
  }

  // 음원은 직접 올리고, 가져온 정보만 그 곡에 붙인다
  async function own(file){
    const name=($('sunoName')?.value||'').trim()||clip.title;
    lock(true);status(`${file.name} · 올리는 중`);
    try{
      const form=new FormData();form.append('file',file);if($('sunoMastered')?.checked)form.append('mastered','1');
      const t=await api('/tracks',{method:'POST',body:form});
      let {track}=await api('/suno/attach',{method:'POST',body:JSON.stringify({id:clip.id,track:t.id})});
      if(name&&name!==track.name)track=await api(`/tracks/${t.id}`,{method:'PATCH',body:JSON.stringify({name})});
      $('dialog').close();notify(`${track.name} · 올린 음원에 Suno 정보를 붙여 등록했습니다. 소리 분석을 시작합니다.${timingNote(track)}`);await onTrack(track);
    }catch(e){status(e.message,'error');}
    finally{lock(false);}
  }
  document.addEventListener('change',e=>{if(e.target.id==='sunoFile'&&e.target.files?.[0]){const f=e.target.files[0];e.target.value='';own(f);}});

  document.addEventListener('click',e=>{
    const b=e.target.closest?.('#dialog [data-suno]');if(!b||b.disabled||busy)return;
    const act=b.dataset.suno;
    if(act==='file'){const m=!!$('upMastered')?.checked;$('dialog').close();pickFile(m);}
    else if(act==='lookup')lookup();
    else if(act==='back')start({target});
    else if(act==='import')bring(false);
    else if(act==='own')$('sunoFile')?.click();
    else if(act==='link')linkTrack();
    else if(act==='confirm')bring(true);
    else if(act==='cancel'){$('sunoConfirm').innerHTML='';status('받지 않았습니다. 다운로드 가능 횟수는 그대로입니다.');}
  });
  document.addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.id==='sunoLink'&&!busy){e.preventDefault();lookup();}});
  return {open:start};
}

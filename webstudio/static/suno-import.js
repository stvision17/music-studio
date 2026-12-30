// 음원 등록 창: 새 곡 등록만 한다. 완성 음원 · 원본 · Suno에서 WAV 받기 중 하나를 누르면 끝까지 간다(중간 확인 화면 없음).
// 이미 등록한 곡에 Suno 정보를 붙이는 창은 곡 이름 옆 'Suno 연결'에서만 연다.
// Suno 링크는 서버가 Claude CLI(Suno MCP)로 곡 정보를 읽는다. 다운로드 가능 횟수를 써야 할 때만 여기서 승인을 받는다.
export function createSunoImport({api,openDialog,notify,esc,onTrack,onLinked,upload,saveFirst,tracks=()=>[]}){
  let busy=false,link='',target=null,held=null,mastered=false,found=null;   // target: 정보만 붙일 곡, held: 끌어다 놓은 파일
  const $=id=>document.getElementById(id);
  const status=(text,kind='')=>{const el=$('sunoStatus');if(el){el.textContent=text;el.className=`hint suno-status ${kind}`;}};
  const lock=on=>{busy=on;document.querySelectorAll('#dialog [data-suno]').forEach(b=>{b.disabled=on;});};
  const linkField=label=>`<label class="select-field">${label}<input id="sunoLink" type="url" placeholder="https://suno.com/song/…" value="${esc(link)}" autocomplete="off"></label>`;
  const statusLine='<div id="sunoConfirm"></div><p id="sunoStatus" class="hint suno-status" role="status"></p>';
  const timingNote=t=>({suno:' 가사 타이밍도 넣었습니다.',suno_diff:' 가사 타이밍도 넣었습니다. 음원 길이가 Suno 원곡과 달라서 어긋날 수 있으니 확인해 주세요.',kept:' 이미 맞춘 가사 타이밍은 그대로 두었습니다.',kept_scenes:' 씬 구성이 자막 줄에 맞춰져 있어 가사 타이밍은 바꾸지 않았습니다.',processing:' Suno가 가사 타이밍을 만드는 중입니다(최대 10분). 나중에 ‘Suno 연결’을 다시 하면 들어갑니다.'})[t.suno?.timing]||'';

  // opts.target: 정보만 붙일 곡 id, opts.files: 끌어다 놓은 파일
  function start(opts={}){
    link='';found=null;target=opts.target||null;held=opts.files?.length?opts.files:null;   // 앞 곡의 링크·조회 결과가 다음 곡에 붙지 않게 버린다
    if(target){
      const t=tracks().find(x=>x.id===target);link=t?.suno?.song_url||'';
      openDialog(`<h2>Suno 연결</h2><p class="hint"><strong>${esc(t?.name||'')}</strong>에 가사·스타일·가사 타이밍을 붙입니다. 음원은 그대로 둡니다.</p>${linkField('Suno 곡 링크')}
      <div class="suno-choice"><button class="btn primary" data-suno="connect">연결</button><label class="check"><input type="checkbox" id="sunoOverwrite"> 이미 쓴 가사·스타일·타이밍도 바꾸기</label></div>${statusLine}`);
    }else{
      openDialog(`<h2>음원 등록</h2>${held?`<p class="hint"><strong>${esc(held.map(f=>f.name).join(', '))}</strong></p>`:''}
      ${linkField('Suno 곡 링크 (선택 · 가사와 타이밍까지 함께 등록)')}
      <div class="suno-choice"><button class="btn primary" data-suno="mastered" title="마스터링까지 끝낸 파일입니다. 바로 가사·자막으로 갑니다">완성 음원 올리기</button><button class="btn" data-suno="raw" title="이 작업실에서 튜닝·마스터링할 파일입니다">원본 올리기</button>${held?'':'<button class="btn" data-suno="import" title="파일 없이 위 링크의 곡을 Suno에서 WAV로 받습니다">링크로 WAV 받기</button>'}</div>
      <input id="sunoFile" type="file" accept="audio/*,.wav,.mp3,.flac,.m4a,.aiff" multiple hidden>${statusLine}`);
    }
    setTimeout(()=>$('sunoLink')?.focus(),50);
  }

  // 작업 시작 → 1초마다 상태 확인
  async function finish(id){for(;;){await new Promise(r=>setTimeout(r,1000));const t=await api(`/suno/tasks/${id}`);if(t.status==='done')return t.result;if(t.status==='failed')throw new Error(t.error);}}
  async function waiting(label,work){
    lock(true);const began=Date.now();
    const tick=setInterval(()=>status(`${label()} · ${Math.round((Date.now()-began)/1000)}초`),1000);status(label());
    try{return await work();}finally{clearInterval(tick);lock(false);}
  }
  const READING='Suno에서 곡 정보를 읽는 중 (보통 10~30초)';

  // 같은 링크는 한 번만 조회한다(실패하면 다음에 다시). started: 링크를 받아들였는지, info: 곡 정보
  function find(url){
    if(found?.url!==url){
      const started=api('/suno/lookup',{method:'POST',body:JSON.stringify({link:url})}),info=started.then(r=>finish(r.task)),one=found={url,started,info};
      info.catch(()=>{if(found===one)found=null;});
    }
    return found;
  }
  const needLink=()=>{link=($('sunoLink')?.value||'').trim();if(!link)status('Suno 곡 링크를 넣어 주세요.','error');return !!link;};

  // 기다리는 동안 창을 닫았으면 보던 화면을 바꾸지 않는다(곡은 목록에 저절로 나타난다)
  async function arrive(box,track,isMastered){
    if(!$('dialog').open||!box?.isConnected)return;
    $('dialog').close();await onTrack(track,isMastered);
  }
  const fail=e=>{status(e.message,'error');if(!$('dialog').open)notify(e.message);};

  // 완성 음원·원본 버튼: 링크가 있으면 파일을 고르는 동안 조회를 시작해 둔다
  function choose(isMastered){
    mastered=isMastered;link=($('sunoLink')?.value||'').trim();
    if(link)find(link);
    if(held)send(held);else $('sunoFile').click();
  }

  async function send(files){
    const box=$('sunoStatus');
    if(!link){$('dialog').close();try{await upload(files,mastered);}catch(e){notify(e.message);}return;}
    if(files.length>1){status('Suno 링크를 넣었을 때는 파일을 하나만 고를 수 있습니다.','error');return;}
    let track=null;
    try{
      await waiting(()=>track?READING:`${files[0].name} · 올리는 중`,async()=>{
        await saveFirst();
        const {started,info}=find(link);await started;   // 잘못된 링크면 곡을 만들기 전에 멈춘다
        const form=new FormData();form.append('file',files[0]);if(mastered)form.append('mastered','1');
        track=await api('/tracks',{method:'POST',body:form});
        const {clip:song,existing:twin}=await info;
        track=(await api('/suno/attach',{method:'POST',body:JSON.stringify({id:song.id,track:track.id})})).track;
        const name=(song.title||'').trim().slice(0,150);
        if(name&&name!==track.name)track=await api(`/tracks/${track.id}`,{method:'PATCH',body:JSON.stringify({name})});
        notify(`${track.name} · 등록했습니다.${timingNote(track)}${twin?` 같은 링크의 곡이 이미 있습니다: ${twin.name}`:''}`);
      });
    }catch(e){
      if(!track){fail(e);return;}
      // 음원은 이미 등록됐다. 다시 올리면 같은 곡이 둘이 되므로 창을 닫고 정보만 나중에 붙이게 한다
      notify(`${track.name} · 음원은 등록했지만 Suno 정보를 다 붙이지 못했습니다(${e.message}). 곡 이름 옆 ‘Suno 연결’에서 다시 붙여 주세요.`);
    }
    await arrive(box,track,mastered);
  }

  // 링크만으로 WAV 받기. 멈추는 곳은 두 가지뿐: 같은 곡이 이미 있을 때, 다운로드 가능 횟수를 써야 할 때
  const askInline=(text,act,label)=>{$('sunoConfirm').innerHTML=`<div class="notice suno-ask"><p>${text}</p><div class="row"><button class="btn primary" data-suno="${act}">${label}</button><button class="btn ghost" data-suno="cancel">받지 않기</button></div></div>`;status('');};
  async function bring({confirm=false,twice=false}={}){
    if(!needLink())return;
    const box=$('sunoStatus');$('sunoConfirm').innerHTML='';
    let step=READING;
    try{
      const r=await waiting(()=>step,async()=>{
        await saveFirst();
        const {clip:song,existing}=await find(link).info;
        if(existing&&!twice&&!confirm)return {existing};
        step=confirm?'다운로드 가능 횟수 1회를 써서 WAV를 받는 중':'WAV를 받는 중 (30초~1분)';
        return finish((await api('/suno/import',{method:'POST',body:JSON.stringify({id:song.id,confirm,name:song.title})})).task);
      });
      if(!box.isConnected||!$('dialog').open){if(!r.track)notify('WAV를 받지 않았습니다. 음원 등록에서 다시 해 주세요.');else notify(`${r.track.name} · Suno에서 받아 등록했습니다.`);return;}
      if(r.existing){askInline(`같은 링크로 등록한 곡이 있습니다: <strong>${esc(r.existing.name)}</strong>`,'twice','새 곡으로 또 받기');return;}
      if(r.need_confirm){const left=r.credits?.download;askInline(`WAV로 받으려면 <strong>다운로드 가능 횟수 1회</strong>를 씁니다.${left!=null?` 남은 횟수 ${left}회 → ${left-1}회`:''}`,'confirm','1회 써서 받기');return;}
      if(r.processing){status('Suno가 WAV 파일을 준비하고 있습니다. 잠시 뒤 다시 눌러 주세요.','error');return;}
      notify(`${r.track.name} · Suno에서 받아 등록했습니다.`);await arrive(box,r.track);
    }catch(e){fail(e);}
  }

  // 이미 등록한 곡에 정보만 붙인다
  async function connect(){
    if(!needLink())return;
    const box=$('sunoStatus'),id=target,overwrite=!!$('sunoOverwrite').checked;
    try{
      const track=await waiting(()=>READING,async()=>{await saveFirst();const {clip:song}=await find(link).info;if(!$('dialog').open||!box.isConnected)return null;return (await api('/suno/attach',{method:'POST',body:JSON.stringify({id:song.id,track:id,source:'linked',overwrite})})).track;});
      if(!track){notify('연결하지 않았습니다.');return;}
      notify(`${track.name} · Suno 정보를 붙였습니다.${timingNote(track)}`);
      if($('dialog').open&&box.isConnected)$('dialog').close();
      await (onLinked||onTrack)(track);
    }catch(e){fail(e);}
  }

  document.addEventListener('change',e=>{if(e.target.id==='sunoFile'&&e.target.files.length){const files=[...e.target.files];e.target.value='';send(files);}});
  document.addEventListener('click',e=>{
    const b=e.target.closest?.('#dialog [data-suno]');if(!b||b.disabled||busy)return;
    ({mastered:()=>choose(true),raw:()=>choose(false),import:()=>bring(),twice:()=>bring({twice:true}),confirm:()=>bring({confirm:true}),connect,
      cancel:()=>{$('sunoConfirm').innerHTML='';status('받지 않았습니다. 다운로드 가능 횟수는 그대로입니다.');}})[b.dataset.suno]?.();
  });
  document.addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.id==='sunoLink'){e.preventDefault();if(target&&!busy)connect();}});
  return {open:opts=>{if(busy)notify('앞의 등록 작업이 끝난 뒤 다시 해 주세요.');else start(opts);}};
}

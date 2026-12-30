import {esc} from './views.js?v=151';
import {counted} from './writes.js?v=151';
import {drawOverlays,overlayChecks,fullFrame} from './screen-overlay.js?v=151';
export function framingBox(image,ratio,frame){const sw=Math.min(image.width,image.height*ratio)/frame.zoom,sh=sw/ratio;return [(image.width-sw)*frame.x/100,(image.height-sh)*frame.y/100,sw,sh];}
export function fullImageBox(image,ratio){const sw=Math.max(image.width,image.height*ratio),sh=sw/ratio;return [(image.width-sw)/2,(image.height-sh)/2,sw,sh];}
export function openFraming({src,title='이미지 비율과 위치 조정',ratio='original',frame={zoom:1,x:50,y:50},otherFrame=null,fullStart=false,chooseRatio=true,overlay=false}){
  return new Promise(resolve=>{
    const dialog=document.createElement('dialog');dialog.className='framing-dialog';
    const values={...frame};let selected=ratio,picture=null,drag=null;
    dialog.innerHTML=`<div class="framing-heading"><div><small>IMAGE FRAMING</small><h2>${esc(title)}</h2></div><button type="button" data-frame-close aria-label="이미지 조정 닫기">×</button></div><p>테두리 안쪽이 실제 화면입니다. 이미지를 드래그하거나 확대·위치를 조절하세요.${fullStart?' 전체 원본에서 시작해 초록 테두리 영역으로 확대됩니다. 파란 테두리는 전체 원본입니다.':otherFrame?' 파란 테두리는 시작 화면, 초록 테두리는 마지막 화면입니다.':''}</p><div class="framing-canvases"><div><span>원본과 화면 영역</span><canvas data-frame-source aria-label="원본 이미지의 크롭 영역"></canvas></div><div><span>적용 미리보기</span><canvas data-frame-preview aria-label="이미지 조정 미리보기"></canvas></div></div><div class="framing-controls">${chooseRatio?`<label>이미지 비율<select data-frame-ratio>${['original','1:1','16:9','9:16','9:11','4:3','3:4','6:4','4:6'].map(r=>`<option ${r===ratio?'selected':''} value="${r}">${r==='original'?'원본 비율':r}</option>`).join('')}</select></label>`:''}${[['zoom','확대 · 배',1,6,.01],['x','가로 위치 · %',0,100,.1],['y','세로 위치 · %',0,100,.1]].map(([key,name,min,max,step])=>`<label>${name}<input data-frame="${key}" type="range" min="${min}" max="${max}" step="${step}" value="${values[key]}"><output data-value="${key}">${values[key]}</output></label>`).join('')}</div>${overlay?`<div data-frame-overlay hidden>${overlayChecks(false)}</div>`:''}<p data-frame-status role="status">이미지 불러오는 중…</p><div class="framing-actions"><button type="button" data-frame-reset>전체로 복원</button><button type="button" data-frame-close>취소</button><button type="button" data-frame-apply disabled>적용</button></div>`;
    document.body.append(dialog);dialog.showModal();
    const source=dialog.querySelector('[data-frame-source]'),preview=dialog.querySelector('[data-frame-preview]');
    source.width=680;source.height=400;
    const numericRatio=()=>selected==='original'?picture.width/picture.height:selected.split(':').map(Number).reduce((a,b)=>a/b);
    const fit=()=>{const scale=Math.min(source.width/picture.width,source.height/picture.height);return {scale,left:(source.width-picture.width*scale)/2,top:(source.height-picture.height*scale)/2};};
    function draw(){if(!picture||!dialog.isConnected)return;const r=numericRatio(),box=framingBox(picture,r,values),ctx=source.getContext('2d'),f=fit();ctx.fillStyle='#090d13';ctx.fillRect(0,0,source.width,source.height);ctx.globalAlpha=.45;ctx.drawImage(picture,f.left,f.top,picture.width*f.scale,picture.height*f.scale);ctx.globalAlpha=1;const [x,y,w,h]=box;ctx.drawImage(picture,x,y,w,h,f.left+x*f.scale,f.top+y*f.scale,w*f.scale,h*f.scale);if(otherFrame||fullStart){const b=fullStart?[0,0,picture.width,picture.height]:framingBox(picture,r,otherFrame);ctx.strokeStyle='#69aaff';ctx.lineWidth=2;ctx.setLineDash([7,5]);ctx.strokeRect(f.left+b[0]*f.scale,f.top+b[1]*f.scale,b[2]*f.scale,b[3]*f.scale);ctx.setLineDash([]);}ctx.strokeStyle='#f0b36c';ctx.lineWidth=3;ctx.strokeRect(f.left+x*f.scale,f.top+y*f.scale,w*f.scale,h*f.scale);preview.width=r>=1?640:Math.round(360*r);preview.height=r>=1?Math.round(640/r):360;const pctx=preview.getContext('2d');pctx.drawImage(picture,x,y,w,h,0,0,preview.width,preview.height);
      // 9:16으로 화면을 꽉 채우는 이미지면 켜 둔 앱 화면(릴스·쇼츠)을 겹쳐 보인다(미리보기 전용)
      const portrait=overlay&&Math.abs(r-9/16)<.01,holder=dialog.querySelector('[data-frame-overlay]');if(holder)holder.hidden=!portrait;if(portrait)drawOverlays(pctx,preview.width,preview.height);dialog.querySelectorAll('[data-frame]').forEach(input=>{input.value=values[input.dataset.frame];dialog.querySelector(`[data-value="${input.dataset.frame}"]`).textContent=Number(values[input.dataset.frame]).toFixed(input.dataset.frame==='zoom'?2:1);});}
    const redraw=()=>draw();window.addEventListener('screen-overlay',redraw);
    const close=result=>{window.removeEventListener('screen-overlay',redraw);dialog.close();dialog.remove();resolve(result);};
    dialog.addEventListener('cancel',event=>{event.preventDefault();close(null);});
    dialog.addEventListener('click',event=>{if(event.target.closest('[data-frame-close]'))close(null);if(event.target.closest('[data-frame-apply]'))close({ratio:selected,...values});if(event.target.closest('[data-frame-reset]')){Object.assign(values,{zoom:1,x:50,y:50});draw();}});
    dialog.addEventListener('input',event=>{if(event.target.dataset.frame){values[event.target.dataset.frame]=Number(event.target.value);draw();}if(event.target.matches('[data-frame-ratio]')){selected=event.target.value;draw();}});
    source.addEventListener('pointerdown',event=>{if(!picture)return;source.setPointerCapture(event.pointerId);drag={x:event.clientX,y:event.clientY,frame:{...values}};});
    source.addEventListener('pointermove',event=>{if(!drag||!picture)return;const f=fit(),b=framingBox(picture,numericRatio(),values),screen=source.getBoundingClientRect(),scale=f.scale*screen.width/source.width;values.x=Math.max(0,Math.min(100,drag.frame.x+(event.clientX-drag.x)/Math.max(1,(picture.width-b[2])*scale)*100));values.y=Math.max(0,Math.min(100,drag.frame.y+(event.clientY-drag.y)/Math.max(1,(picture.height-b[3])*scale)*100));draw();});
    source.addEventListener('pointerup',()=>drag=null);source.addEventListener('pointercancel',()=>drag=null);
    const img=new Image();img.onload=()=>{picture=img;draw();if(dialog.isConnected){dialog.querySelector('[data-frame-apply]').disabled=false;dialog.querySelector('[data-frame-status]').textContent='원본 이미지는 보존됩니다.';}};img.onerror=()=>{if(dialog.isConnected)dialog.querySelector('[data-frame-status]').textContent='이미지를 불러오지 못했습니다.';};img.src=src;
  });
}

export async function editCover(trackId,kind,ratio='original'){
  const infoResponse=await fetch(`/api/tracks/${trackId}/image-frame/${kind}`);
  if(!infoResponse.ok)throw new Error('이미지 정보를 불러오지 못했습니다.');
  const info=await infoResponse.json(),saved=info.crop;
  const result=await openFraming({src:`/api/tracks/${trackId}/image-original/${kind}?v=${info.source_version}`,ratio:saved.ratio||ratio,frame:{zoom:saved.zoom,x:saved.x,y:saved.y},overlay:fullFrame(kind)});
  if(!result)return false;
  const options={method:'POST',headers:{'Content-Type':'application/json','X-Studio-Request':'1'},body:JSON.stringify({kind,source_version:info.source_version,...result})};
  const response=await counted(options,()=>fetch(`/api/tracks/${trackId}/image-crop`,options));
  if(!response.ok){const error=await response.json();throw new Error(error.detail||'이미지 조정을 저장하지 못했습니다.');}return true;
}

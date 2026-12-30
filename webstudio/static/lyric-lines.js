// 가사 줄 나누기: 완성 영상(studio/text_geometry.fitted_lines · captions.py)과 같은 규칙.
// 1줄이면 이어 붙이고, 두 줄로 적은 가사는 그대로, 나머지는 띄어쓰기에서 고르게 둘로 나눈다. 한 구절은 많아야 두 줄이다.
// em(text): 글자 크기가 1일 때의 폭, room: 글자 크기 단위로 잰 가사 칸의 폭
export function splitLines(text,maxLines,room,em){
  const written=String(text).split('\n').map(s=>s.trim()).filter(Boolean),flat=written.join(' ');
  if(maxLines===1)return [flat];
  if(written.length===2)return written;
  if(em(flat)<=room)return [flat];
  const chars=Array.from(flat),spaces=chars.flatMap((c,i)=>/\s/.test(c)?[i]:[]),cuts=spaces.length?spaces:chars.slice(1).map((_,i)=>i+1);
  let best=null;
  for(const i of cuts){
    const lines=[chars.slice(0,i).join('').trim(),chars.slice(i).join('').trim()],[a,b]=lines.map(em),widest=Math.max(a,b),gap=Math.abs(a-b);
    if(!best||widest<best.widest||(widest===best.widest&&gap<best.gap))best={lines,widest,gap};
  }
  return best?best.lines:[flat];
}
// 폭을 넘는 구절만 글자를 줄인다
export const fitSize=(lines,size,width,em)=>Math.min(size,width/Math.max(.01,...lines.map(em)));

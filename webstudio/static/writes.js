// 저장 요청이 시작될 때와 끝날 때마다 n이 오른다. 조회하는 사이에 바뀌었으면 그 조회의 답은 옛 상태일 수 있다(app.js poll)
export const writes={n:0};
export async function counted(options,run){
  const write=(options?.method||'GET')!=='GET';if(write)writes.n++;
  try{return await run();}finally{if(write)writes.n++;}
}

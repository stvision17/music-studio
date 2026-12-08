// 휴대폰 화면 캡처 좌표(너비 923, 영상이 보이는 높이 0~1800)를 캔버스 좌표로 바꾼다.
// 세로로 긴 휴대폰(약 19.5:9)에서 9:16 영상은 높이를 꽉 채우고 좌우가 조금 잘려 보인다.
export const SHOT_W = 923, SHOT_H = 1800;

export function phone(ctx, w, h) {
  const s = h / SHOT_H, ox = (w - SHOT_W * s) / 2;
  const X = x => ox + x * s, Y = y => y * s, S = v => v * s;
  const font = (size, weight = 600) => `${weight} ${S(size)}px "Segoe UI", "맑은 고딕", sans-serif`;
  const text = (value, x, y, size, weight, align = 'left') => { ctx.font = font(size, weight); ctx.textAlign = align; ctx.textBaseline = 'middle'; ctx.fillText(value, X(x), Y(y)); };
  const clip = (value, width, size, weight = 600) => {
    ctx.save(); ctx.font = font(size, weight);
    let out = value;
    while (out.length > 1 && ctx.measureText(out).width > S(width)) out = out.slice(0, -1);
    ctx.restore();
    return out === value ? value : out.trimEnd() + '…';
  };
  const line = width => { ctx.lineWidth = S(width); };
  const white = () => {
    ctx.fillStyle = '#fff'; ctx.strokeStyle = '#fff'; ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    ctx.shadowColor = 'rgba(0,0,0,.55)'; ctx.shadowBlur = S(8);
  };
  return { s, ox, X, Y, S, font, text, clip, line, white };
}

// 두 앱 화면에 공통인 부분: 잘려 보일 수 있는 좌우 가장자리, 아래쪽 그늘, 상태 표시줄
export function drawPhoneBase(ctx, w, h) {
  const { ox, X, Y, S, text, line, white } = phone(ctx, w, h);
  ctx.save();
  if (ox > 0) {
    ctx.fillStyle = 'rgba(0,0,0,.38)'; ctx.fillRect(0, 0, ox, h); ctx.fillRect(w - ox, 0, ox, h);
    ctx.strokeStyle = 'rgba(255,255,255,.35)'; ctx.setLineDash([S(10), S(8)]); ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(ox + .5, 0); ctx.lineTo(ox + .5, h); ctx.moveTo(w - ox - .5, 0); ctx.lineTo(w - ox - .5, h); ctx.stroke();
    ctx.setLineDash([]);
  }
  const shade = ctx.createLinearGradient(0, Y(1450), 0, h); shade.addColorStop(0, 'rgba(0,0,0,0)'); shade.addColorStop(1, 'rgba(0,0,0,.45)');
  ctx.fillStyle = shade; ctx.fillRect(0, Y(1450), w, h - Y(1450));
  white();
  text('11:43', 115, 68, 40, 700);
  for (let i = 0; i < 4; i++) ctx.fillRect(X(662 + i * 12), Y(80 - 8 - i * 6), S(8), S(8 + i * 6));
  line(5); ctx.beginPath(); ctx.arc(X(742), Y(84), S(22), -Math.PI * .78, -Math.PI * .22); ctx.stroke();
  ctx.beginPath(); ctx.arc(X(742), Y(84), S(11), -Math.PI * .78, -Math.PI * .22); ctx.stroke();
  ctx.beginPath(); ctx.roundRect(X(781), Y(54), S(58), S(30), S(9)); ctx.fill();
  ctx.restore();
}

// YouTube Shorts 화면 겹쳐 보기: 미리보기에만 그리고 영상에는 넣지 않는다.
// 실제 화면 캡처 없이 일반적인 Shorts 배치(오른쪽 버튼 열, 왼쪽 아래 채널·제목·음악)를 대략 옮긴 값이다.
// 휴대폰 화면 캡처를 받으면 아래 좌표와 SHORTS_ZONES를 다시 맞춘다. 아래 탐색 막대는 영상 밖이라 그리지 않는다.
import { phone, SHOT_W } from './phone-frame.js?v=123';

// 가려지는 자리(영상 화면 %, 왼쪽·위·오른쪽·아래)
export const SHORTS_ZONES = [
  { box: [0, 0, 100, 12], label: '상단 아이콘' },
  { box: [0, 84, 100, 100], label: '채널 · 제목 · 음악' },
  { box: [82, 46, 100, 100], label: '좋아요 · 댓글 · 공유 · 리믹스' },
];

export function drawShortsOverlay(ctx, w, h, { song = '곡 제목', artist = "hoon's music studio" } = {}) {
  const { X, Y, S, text, clip, line, white } = phone(ctx, w, h);
  ctx.save(); white();
  // 위: 검색 · 더보기
  line(5); ctx.beginPath(); ctx.arc(X(770), Y(186), S(20), 0, Math.PI * 2); ctx.moveTo(X(785), Y(201)); ctx.lineTo(X(803), Y(219)); ctx.stroke();
  for (const dy of [-18, 0, 18]) { ctx.beginPath(); ctx.arc(X(872), Y(196 + dy), S(5), 0, Math.PI * 2); ctx.fill(); }

  const cx = 851; line(5);
  // 좋아요(엄지 위) · 싫어요(엄지 아래)
  const thumb = (y, down) => {
    ctx.save(); ctx.translate(X(cx), Y(y)); if (down) ctx.scale(1, -1);
    ctx.beginPath(); ctx.roundRect(S(-30), S(-4), S(14), S(34), S(3));
    ctx.moveTo(S(-10), S(-4)); ctx.lineTo(S(0), S(-12)); ctx.lineTo(S(6), S(-32)); ctx.quadraticCurveTo(S(16), S(-34), S(14), S(-18)); ctx.lineTo(S(12), S(-6));
    ctx.lineTo(S(28), S(-6)); ctx.quadraticCurveTo(S(34), S(-4), S(32), S(4)); ctx.lineTo(S(26), S(26)); ctx.quadraticCurveTo(S(24), S(30), S(18), S(30)); ctx.lineTo(S(-10), S(30)); ctx.closePath();
    ctx.stroke(); ctx.restore();
  };
  thumb(880, false); text('1.2만', cx, 950, 32, 700, 'center');
  thumb(1058, true); text('싫어요', cx, 1128, 30, 700, 'center');
  // 댓글
  ctx.beginPath(); ctx.roundRect(X(cx - 30), Y(1210), S(60), S(46), S(10)); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(X(cx + 12), Y(1256)); ctx.lineTo(X(cx + 22), Y(1272)); ctx.lineTo(X(cx + 24), Y(1256)); ctx.stroke();
  text('128', cx, 1310, 32, 700, 'center');
  // 공유(구부러진 화살표)
  ctx.beginPath(); ctx.moveTo(X(cx + 30), Y(1400)); ctx.lineTo(X(cx + 4), Y(1376)); ctx.lineTo(X(cx + 4), Y(1390));
  ctx.quadraticCurveTo(X(cx - 30), Y(1392), X(cx - 30), Y(1428)); ctx.quadraticCurveTo(X(cx - 16), Y(1408), X(cx + 4), Y(1410)); ctx.lineTo(X(cx + 4), Y(1424)); ctx.closePath(); ctx.stroke();
  text('공유', cx, 1476, 30, 700, 'center');
  // 리믹스(둥근 화살표 두 개)
  ctx.beginPath(); ctx.arc(X(cx), Y(1568), S(24), Math.PI * 1.1, Math.PI * 1.9); ctx.stroke();
  ctx.beginPath(); ctx.arc(X(cx), Y(1568), S(24), Math.PI * .1, Math.PI * .9); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(X(cx + 12), Y(1538)); ctx.lineTo(X(cx + 22), Y(1552)); ctx.lineTo(X(cx + 6), Y(1556)); ctx.stroke();
  text('리믹스', cx, 1622, 30, 700, 'center');
  // 사운드 썸네일
  ctx.save(); ctx.fillStyle = 'rgba(255,255,255,.3)'; ctx.beginPath(); ctx.roundRect(X(cx - 32), Y(1690), S(64), S(64), S(12)); ctx.fill(); line(4); ctx.stroke(); ctx.restore();

  // 채널 · 구독 · 제목 · 음악
  ctx.save(); ctx.fillStyle = 'rgba(255,255,255,.28)'; ctx.beginPath(); ctx.arc(X(72), Y(1580), S(34), 0, Math.PI * 2); ctx.fill();
  ctx.lineWidth = S(3); ctx.stroke(); ctx.restore();
  text('@hoons_music', 120, 1580, 36, 700);
  ctx.save(); ctx.shadowBlur = 0; ctx.beginPath(); ctx.roundRect(X(432), Y(1550), S(112), S(60), S(30)); ctx.fill();
  ctx.fillStyle = '#0f0f0f'; text('구독', 488, 1581, 32, 700, 'center'); ctx.restore();
  text(clip(`${song} #Shorts`, 640, 36, 600), 40, 1658, 36, 600);
  ctx.globalAlpha = .85; text(`♫ ${clip(song + ' · ' + artist, 600, 32)}`, 40, 1722, 32, 600); ctx.globalAlpha = 1;
  // 재생 진행 막대
  ctx.shadowBlur = 0; ctx.fillStyle = 'rgba(255,255,255,.3)'; ctx.fillRect(X(0), Y(1795), S(SHOT_W), S(5));
  ctx.fillStyle = '#ff0033'; ctx.fillRect(X(0), Y(1795), S(323), S(5));
  ctx.restore();
}

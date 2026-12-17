// Instagram 릴스 화면 겹쳐 보기: 미리보기에만 그리고 영상에는 넣지 않는다.
// 위치는 사용자가 보낸 휴대폰 릴스 화면 캡처 기준(phone-frame.js 좌표). 맨 아래 댓글 입력칸은 영상 밖이라 그리지 않는다.
// 좌우 가장자리·상태 표시줄은 drawPhoneBase가 한 번만 그린다.
import { phone, SHOT_W } from './phone-frame.js?v=141';

export function drawReelsOverlay(ctx, w, h, { song = '곡 제목', artist = "hoon's music studio" } = {}) {
  const { X, Y, S, text, clip, line, white } = phone(ctx, w, h);
  ctx.save(); white();
  // 뒤로 · 만들기
  line(5); ctx.beginPath(); ctx.moveTo(X(100), Y(175)); ctx.lineTo(X(78), Y(197)); ctx.lineTo(X(100), Y(219)); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(X(846), Y(197)); ctx.lineTo(X(890), Y(197)); ctx.moveTo(X(868), Y(175)); ctx.lineTo(X(868), Y(219)); ctx.stroke();

  // 오른쪽 버튼 열: 좋아요 · 댓글 · 리포스트 · 보내기 · 저장 · 더보기
  const cx = 851; line(5);
  ctx.beginPath(); const hy = 853;
  ctx.moveTo(X(cx), Y(hy + 25));
  ctx.bezierCurveTo(X(cx - 40), Y(hy - 2), X(cx - 30), Y(hy - 30), X(cx), Y(hy - 12));
  ctx.bezierCurveTo(X(cx + 30), Y(hy - 30), X(cx + 40), Y(hy - 2), X(cx), Y(hy + 25)); ctx.stroke();
  text('1.2만', cx, 925, 32, 700, 'center');
  ctx.beginPath(); ctx.arc(X(cx), Y(1024), S(26), Math.PI * .65, Math.PI * .45 + Math.PI * 2); ctx.lineTo(X(cx + 28), Y(1050)); ctx.closePath(); ctx.stroke();
  text('128', cx, 1095, 32, 700, 'center');
  ctx.beginPath(); ctx.moveTo(X(cx - 24), Y(1205)); ctx.lineTo(X(cx - 24), Y(1192)); ctx.quadraticCurveTo(X(cx - 24), Y(1180), X(cx - 10), Y(1180)); ctx.lineTo(X(cx + 22), Y(1180));
  ctx.moveTo(X(cx + 12), Y(1168)); ctx.lineTo(X(cx + 24), Y(1180)); ctx.lineTo(X(cx + 12), Y(1192));
  ctx.moveTo(X(cx + 24), Y(1195)); ctx.lineTo(X(cx + 24), Y(1208)); ctx.quadraticCurveTo(X(cx + 24), Y(1220), X(cx + 10), Y(1220)); ctx.lineTo(X(cx - 22), Y(1220));
  ctx.moveTo(X(cx - 12), Y(1208)); ctx.lineTo(X(cx - 24), Y(1220)); ctx.lineTo(X(cx - 12), Y(1232)); ctx.stroke();
  text('320', cx, 1278, 32, 700, 'center');
  ctx.beginPath(); ctx.moveTo(X(cx - 26), Y(1357)); ctx.lineTo(X(cx + 28), Y(1357)); ctx.lineTo(X(cx + 2), Y(1405)); ctx.closePath();
  ctx.moveTo(X(cx - 26), Y(1357)); ctx.lineTo(X(cx - 2), Y(1380)); ctx.lineTo(X(cx + 28), Y(1357)); ctx.stroke();
  text('2.4만', cx, 1448, 32, 700, 'center');
  ctx.beginPath(); ctx.moveTo(X(cx - 22), Y(1530)); ctx.lineTo(X(cx + 22), Y(1530)); ctx.lineTo(X(cx + 22), Y(1580)); ctx.lineTo(X(cx), Y(1562)); ctx.lineTo(X(cx - 22), Y(1580)); ctx.closePath(); ctx.stroke();
  text('5천', cx, 1623, 32, 700, 'center');
  ctx.beginPath(); ctx.moveTo(X(cx - 22), Y(1712)); ctx.lineTo(X(cx + 22), Y(1712)); ctx.moveTo(X(cx - 22), Y(1732)); ctx.lineTo(X(cx + 12), Y(1732)); ctx.stroke();

  // 계정 · 음악 · 설명
  ctx.save(); ctx.fillStyle = 'rgba(255,255,255,.28)'; ctx.beginPath(); ctx.arc(X(80), Y(1630), S(42), 0, Math.PI * 2); ctx.fill();
  ctx.lineWidth = S(3); ctx.stroke(); ctx.restore();
  text('hoons_music', 142, 1600, 44, 700);
  line(3); ctx.beginPath(); ctx.roundRect(X(502), Y(1595), S(156), S(72), S(16)); ctx.stroke();
  text('팔로우', 580, 1631, 38, 700, 'center');
  ctx.globalAlpha = .85; text(`♫ ${clip(artist + ' · ' + song, 320, 34)}`, 142, 1660, 34, 600); ctx.globalAlpha = 1;
  text('설명 문구가 여기에 한 줄로 보입니다 ...', 38, 1725, 38, 500);
  // 재생 진행 막대
  ctx.shadowBlur = 0; ctx.fillStyle = 'rgba(255,255,255,.3)'; ctx.fillRect(X(0), Y(1797), S(SHOT_W), S(4));
  ctx.fillStyle = '#fff'; ctx.fillRect(X(0), Y(1797), S(323), S(4));
  ctx.restore();
}

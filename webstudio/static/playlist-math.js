// 여러 곡 합치기의 길이 계산(서버 studio/production.py export_playlist와 같은 규칙)
// 곡 사이 전환 하나는 '페이드×2' 길이의 별도 구간이고, 페이드는 30fps 프레임 단위로 반올림된다. 0이면 전환 없음.
export const FPS = 30;
export const fadeOf = fade => Math.round(Math.max(0, Number(fade) || 0) * FPS) / FPS;
export function playlistTotal(durations, loops = 1, fade = 1) {
  const n = durations.length, f = fadeOf(fade), k = Math.max(1, Number(loops) || 1);
  if (!n) return 0;
  return durations.reduce((a, b) => a + b, 0) * k + (f ? 2 * f * (n * k - 1) : 0);
}
// 첫 반복에서 각 곡이 시작하는 시각
export function playlistStarts(durations, fade = 1) {
  const f = fadeOf(fade); let at = 0;
  return durations.map(d => { const s = at; at += d + (f ? 2 * f : 0); return s; });
}
// 1시간이 넘으면 시:분:초
export const longTime = v => { const s = Math.round(v || 0), h = s / 3600 | 0, m = (s % 3600) / 60 | 0, ss = s % 60; return h ? `${h}:${String(m).padStart(2, '0')}:${String(ss).padStart(2, '0')}` : `${m}:${String(ss).padStart(2, '0')}`; };

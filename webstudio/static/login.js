// 작업실 로그인: 외부망에서만 비밀번호를 묻는다. 이 PC·내부망에서는 비밀번호를 처음 설정하거나 바꾼다.
const card = document.getElementById('loginCard');
// 로그인 뒤 돌아갈 곳은 이 사이트 안으로만('/\evil.com'처럼 브라우저가 다른 사이트로 읽는 주소를 막는다)
const target = (() => {
  try {
    const url = new URL(new URLSearchParams(location.search).get('next') || '/studio', location.origin);
    // 전체 주소로 이동한다. 경로만 쓰면 '//evil.com' 같은 경로가 다른 사이트 주소로 읽힌다.
    return url.origin === location.origin ? url.href : '/studio';
  } catch { return '/studio'; }
})();

async function post(path, body) {
  const response = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Studio-Request': '1'}, body: JSON.stringify(body)});
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '요청을 처리하지 못했습니다.');
  return data;
}
const field = (id, label, auto) => `<label class="select-field spaced">${label}<input type="password" id="${id}" autocomplete="${auto}" required minlength="1"></label>`;
function form(title, intro, fields, button, remember, onSubmit) {
  card.innerHTML = `<h2>${title}</h2><p class="hint spaced">${intro}</p><form id="authForm">${fields}${remember ? '<label class="hint row spaced"><input type="checkbox" id="remember" checked> 이 기기에서 30일 동안 로그인 유지</label>' : ''}<p class="login-error" id="authError" role="alert"></p><button class="btn primary wide spaced" type="submit">${button}</button></form>`;
  document.getElementById('authForm').onsubmit = async event => {
    event.preventDefault();
    const error = document.getElementById('authError');
    error.textContent = '';
    try { await onSubmit(); } catch (e) { error.textContent = e.message; }
  };
  card.querySelector('input')?.focus();
}
const value = id => document.getElementById(id).value;
const remember = () => document.getElementById('remember')?.checked ?? true;

const status = await fetch('/api/auth/status', {cache: 'no-store'}).then(r => r.json());
if (status.local && !status.enabled) {
  form('외부 접속 비밀번호 설정', '이 PC·내부망에서는 비밀번호 없이 작업실을 씁니다. 밖에서 포트포워드로 접속할 때만 이 비밀번호를 묻습니다. 8자 이상으로 정해 주세요.',
    field('pw1', '새 비밀번호', 'new-password') + field('pw2', '새 비밀번호 확인', 'new-password'), '비밀번호 설정', false, async () => {
      if (value('pw1') !== value('pw2')) throw new Error('두 비밀번호가 다릅니다.');
      await post('/api/auth/setup', {password: value('pw1'), remember: true});
      card.innerHTML = '<h2>설정했습니다</h2><p class="hint spaced">이제 외부에서 작업실에 들어갈 때 이 비밀번호를 입력합니다.</p><a class="btn primary wide spaced" href="/studio">작업실로 →</a>';
    });
} else if (status.local) {
  form('외부 접속 비밀번호 변경', '이 PC·내부망에서는 비밀번호 없이 작업실을 씁니다. 바꾸면 다른 기기의 외부 로그인은 모두 풀립니다.',
    field('current', '현재 비밀번호', 'current-password') + field('pw1', '새 비밀번호', 'new-password') + field('pw2', '새 비밀번호 확인', 'new-password'), '비밀번호 변경', false, async () => {
      if (value('pw1') !== value('pw2')) throw new Error('두 비밀번호가 다릅니다.');
      await post('/api/auth/password', {current: value('current'), password: value('pw1')});
      card.innerHTML = '<h2>변경했습니다</h2><a class="btn primary wide spaced" href="/studio">작업실로 →</a>';
    });
  card.insertAdjacentHTML('beforeend', '<a class="text-link spaced" href="/studio">비밀번호 바꾸지 않고 작업실로 →</a>');
} else if (!status.enabled) {
  card.innerHTML = '<h2>외부 접속이 아직 설정되지 않았습니다</h2><p class="hint spaced">작업실 PC(또는 같은 내부망)에서 이 주소의 /login 화면을 열어 외부 접속 비밀번호를 먼저 설정해 주세요.</p>';
} else if (status.authed) {
  location.replace(target);
} else {
  form('작업실 로그인', '외부망에서 접속하셨습니다. 작업실 비밀번호를 입력해 주세요.', field('pw', '비밀번호', 'current-password'), '로그인', true, async () => {
    await post('/api/auth/login', {password: value('pw'), remember: remember()});
    location.replace(target);
  });
}

// 手机登录页：只有密码一栏。密码对了，后端发一个 30 天有效的凭证。
const form = document.getElementById('form'), box = document.getElementById('password'), say = document.getElementById('say'), go = document.getElementById('go');
form.addEventListener('submit', async e => {
  e.preventDefault();
  go.disabled = true; say.textContent = '';
  try {
    const r = await fetch('/api/login', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Words': '1' }, body: JSON.stringify({ password: box.value }) });
    if (r.ok) return location.reload();
    say.textContent = (await r.json()).error || '没有成功，请再试一次';
    box.select();
  } catch { say.textContent = '连不上电脑。请确认电脑上的程序开着，手机和电脑在同一 Wi-Fi。'; }
  go.disabled = false;
});

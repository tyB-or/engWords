// 页面切换、快捷键、查词，以及学习页在流程之外的样子（自由查看 + 筛词）。
import { h, show, onShow, get, post, act, toast, key, knownToast, wordLink } from './dom.js';
import { stage, info, duo, combos, actions, turning, speak, setLibrary } from './word.js';
import { refreshToday } from './today.js';
import { prefs } from './sound.js';
import * as flow from './flow.js';
import { tablePage } from './table.js';
import { progressPage } from './progress.js';
import { settingsPage } from './settings.js';
import { closePeek } from './peek.js';

const store = { get: k => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* 无痕模式 */ } } };
let seq = 0, current = null;

const routes = {
  learn: () => wordPage(null), word: wordPage, study: () => flow.open(), screen: screenPage,
  table: (_, live) => tablePage(practice, live), progress: (part, live) => progressPage(practice, part, live, picked), settings: (_, live) => settingsPage(refreshPrefs, live),
};
const TAB = { word: 'learn' };

async function refreshPrefs() {
  const home = await get('home');
  Object.assign(prefs, home.settings);
  refreshToday(home);
}

const practice = act(async words => flow.begin((await post('practice', { words })).session));

const picked = async words => flow.begin((await post('pick', { words })).session);       // “自选”选好了

// 每条浏览记录记一个序号和离开时滚到哪里：打开新页面回到顶部，返回时回到原处
history.scrollRestoration = 'manual';
const scrolls = new Map();
let entry = null;
function arrive() {
  if (entry !== null) scrolls.set(entry, scrollY);
  const known = history.state && history.state.n;
  if (Number.isInteger(known)) entry = known;
  else { entry = entry === null ? 0 : entry + 1; scrolls.delete(entry); history.replaceState({ n: entry }, ''); }
  return scrolls.get(entry) || 0;
}

async function route() {
  const mine = ++seq;
  const top = arrive();
  const [, name = 'learn', arg] = (location.hash || '#/learn').split('/');
  const page = routes[name] || routes.learn;
  flow.leave();
  closePeek();
  current = null;
  if (routes[name] && name !== 'learn' && name !== 'word') { trail = []; seen = null; }
  document.querySelectorAll('#nav a').forEach(a => a.toggleAttribute('aria-current', a.dataset.tab === (TAB[name] || name)));
  store.set('last', location.hash);
  onShow(() => {
    document.body.dataset.page = ['learn', 'word', 'study'].includes(name) || !routes[name] ? 'card' : name;
    document.body.classList.toggle('studying', name === 'study');
    if (name !== 'study') document.body.classList.remove('drilling');
  });
  try {
    if (name !== 'study' && name !== 'word') await flow.drop();
    if (mine !== seq) return;
    await page(arg ? decodeURIComponent(arg) : undefined, () => mine === seq);
    if (mine === seq && name !== 'study') scrollTo(0, top);
    if (mine === seq && page !== wordPage && page !== routes.learn) refreshToday();
  }
  catch (e) { if (mine === seq) show(h('section', { class: 'panel' }, h('h2', null, '没有打开'), h('p', null, e.message), h('button', { class: 'btn', onclick: () => route() }, '再试一次'))); }
}
addEventListener('hashchange', route);

/* ---------- 学习页：不在流程中 ---------- */

let trail = [];             // 一路看过来的词，“上一个”先退回这里
let seen = null;            // 上一次显示的词条，离开单词卡片就清空
let focusOn = null, moving = false;

async function wordPage(word) {
  const mine = seq;
  const home = await get('home');
  const wanted = word || store.get('word') || home.first;
  let w;
  try { w = await get('word', { w: wanted }); }
  catch (e) { if (word || e.status !== 404) throw e; w = await get('word', { w: home.first }); }
  if (mine !== seq) return;
  store.set('word', w.word);
  if (seen && seen.word !== w.word) {
    if (trail[trail.length - 1] === w.word) trail.pop();
    else if (moving !== 'back') trail.push(seen.word);
  }
  const old = seen && seen.word !== w.word ? seen.slots.map(slotId) : [];
  const same = w.slots.some(s => s.part && old.includes(slotId(s)));     // 完全是另一个词时不标
  current = seen = w;
  refreshToday(home);
  const reload = () => wordPage(w.word);
  // 翻看和换部件只换这一页的内容，不另记一步，也不动页面位置
  const go = act(async (to, dir) => {
    if (moving) return;
    moving = dir < 0 ? 'back' : 'on';
    const b = document.activeElement;
    focusOn = b && b.closest('#main') ? b.dataset.spin ? `[data-spin="${b.dataset.spin}"]` : b.closest('.turn') ? `[data-key="${b.dataset.key}"]` : null : null;
    seq++;
    store.set('word', to);
    if (word) { history.replaceState(history.state, '', '#/word/' + encodeURIComponent(to)); store.set('last', location.hash); }
    try { await wordPage(word ? to : null); } finally { moving = false; }
  });
  const st = stage(w, {
    tools: actions(w, reload, () => { if (current && current.word === w.word) return reload(); refreshToday(); }),
    turn: w.turn && turning(w, trail[trail.length - 1], go),
    fresh: same && (s => !old.includes(slotId(s))),
    onGo: to => go(to, 1),
    onTag: act(async (slot, tag) => side.lay(await combos(w, slot, tag))),
    onKin: () => side.toKin(),
  });
  const side = info(w, st);
  show(duo([st.el, side.below], side.el));
  if (focusOn) { const b = document.querySelector('#main ' + focusOn); if (b) b.focus({ preventScroll: true }); focusOn = null; }
}
const slotId = s => s.part || '无' + s.kind;

/* ---------- 筛词 ---------- */

const saved = (k, none) => { try { return JSON.parse(store.get(k)) || none; } catch { return none; } };
let lastScreen = null;      // 刚提交的一屏，用来撤销

const undoScreen = () => lastScreen && h('button', { class: 'text', onclick: act(async () => {
  const { known, unknown } = lastScreen;
  await post('screen-undo', { words: [...known, ...unknown] });
  lastScreen = null;
  store.set('quiz', 'null'); store.set('unknown', JSON.stringify(unknown));
  toast('已撤销上一屏');
  await screenPage();
}) }, '撤销上一屏');

async function screenPage() {
  const mine = seq, quiz = saved('quiz', null);
  if (quiz && quiz.list && quiz.i < quiz.list.length) return void spot(quiz.list, quiz.i, quiz.wrong);   // 上次抽查没做完
  const p = await get('screen');
  if (mine !== seq) return;
  if (!p.words.length) {
    return void show(h('section', { class: 'panel' }, h('h2', null, '筛词'), h('p', null, '词库里的词都筛过或学过了。'), h('div', { class: 'row' }, h('a', { class: 'btn main', href: '#/learn' }, '去学习'), undoScreen())), sieved(p));
  }
  const unknown = new Set(saved('unknown', []).filter(w => p.words.includes(w)));
  const done = p.total - p.left;
  const go = h('button', { class: 'btn main', 'aria-keyshortcuts': 'Enter' }), sure = h('p', { class: 'say', role: 'status' });
  let asked = false;
  const label = () => {
    asked = false; sure.textContent = '';
    go.replaceChildren(unknown.size ? `其余 ${p.words.length - unknown.size} 个认识，下一屏` : `${p.words.length} 个全认识，下一屏`, key('回车'));
  };
  label();
  const cells = p.words.map(w => h('button', { class: 'pick', lang: 'en', 'aria-pressed': String(unknown.has(w)), onclick: e => {
    if (unknown.has(w)) unknown.delete(w); else unknown.add(w);
    e.currentTarget.setAttribute('aria-pressed', String(unknown.has(w)));
    store.set('unknown', JSON.stringify([...unknown]));
    label();
  } }, w));
  go.onclick = act(async () => {
    if (!unknown.size && !asked) {
      asked = true;
      sure.textContent = `一个都没点。这 ${p.words.length} 个词都会记为认识，不再安排学习。`;
      go.replaceChildren(`确定，${p.words.length} 个全认识`, key('回车'));
      return;
    }
    go.disabled = true;
    try {
      const sent = { known: p.words.filter(w => !unknown.has(w)), unknown: [...unknown] };
      const { quiz } = await post('screen', sent);
      lastScreen = sent;
      store.set('unknown', '[]');
      store.set('quiz', JSON.stringify({ list: quiz, i: 0, wrong: 0 }));
      if (mine !== seq) return;
      if (quiz.length) spot(quiz, 0, 0); else await screenPage();
      scrollTo(0, 0);
    } finally { go.disabled = false; }
  });
  show(h('section', { class: 'panel' }, h('div', { class: 'row between' }, h('h2', null, '筛词'), h('span', { class: 'muted num' }, `已处理 ${done} / ${p.total}`)),
    h('p', null, '点出', h('b', null, '不认识'), '的单词，其余记为认识，不再安排学习。可以随时停下，下次接着筛。'),
    h('div', { class: 'picks', onkeydown: e => walk(e, cells) }, cells), h('p', { class: 'muted small keyhint' }, key('↑ ↓ ← →'), ' 移动　', key('空格'), ' 标为不认识　', key('回车'), ' 下一屏'), sure, h('div', { class: 'row' }, go, h('a', { class: 'btn', href: '#/learn' }, '先到这里'), undoScreen())), sieved(p));
  cells[0].focus({ preventScroll: true });
}

// 方向键在格子里移动
function walk(e, cells) {
  const at = cells.indexOf(e.target), top = cells[0].offsetTop, cols = cells.findIndex(x => x.offsetTop > top);
  const to = { ArrowLeft: at - 1, ArrowRight: at + 1, ArrowUp: at - cols, ArrowDown: at + cols, Home: 0, End: cells.length - 1 }[e.key];
  if (at < 0 || to === undefined || e.metaKey || e.ctrlKey || e.altKey) return;
  e.preventDefault();
  if (cells[to]) { cells[to].focus(); cells[to].scrollIntoView({ block: 'nearest' }); }
}

function sieved(p) {
  return p.known.length > 0 && h('details', { class: 'panel' }, h('summary', null, `筛掉的词（${p.known.length}）`),
    h('ul', { class: 'plain' }, p.known.map(x => h('li', null, wordLink(x.word), h('span', { class: 'muted' }, ' ' + x.zh + ' '),
      h('button', { class: 'text', onclick: act(async e => { const li = e.currentTarget.closest('li'); await post('known', { word: x.word, on: false }); li.remove(); toast(`${x.word} 已加回来`); }) }, '加回来')))));
}

function spot(quiz, i, wrong) {
  if (i >= quiz.length) {
    toast(wrong ? `抽查 ${quiz.length} 个，${wrong} 个选错，已放回待学` : `抽查 ${quiz.length} 个，全部选对`);
    return screenPage();
  }
  const q = quiz[i];
  const note = h('p', { class: 'say', role: 'status' });
  const next = h('button', { class: 'btn main', hidden: true, onclick: () => spot(quiz, i + 1, wrong) }, '继续', key('回车'));
  const options = q.choices.map((c, n) => h('button', { class: 'btn', 'data-n': n + 1, onclick: act(async e => {
    const b = e.currentTarget;
    options.forEach(x => { x.disabled = true; });
    let r;
    try { r = await post('screen-answer', { word: q.word, choice: c }); }
    catch (err) { options.forEach(x => { x.disabled = false; }); throw err; }
    if (!r.ok) wrong++;
    store.set('quiz', JSON.stringify({ list: quiz, i: i + 1, wrong }));
    b.classList.add(r.ok ? 'right' : 'miss');
    note.textContent = r.ok ? '✓ 选对了' : `✗ 应为“${r.right}”，已放回待学`;
    next.hidden = false; next.focus();
  }) }, c, key(n + 1)));
  show(h('section', { class: 'panel' }, h('div', { class: 'row between' }, h('h2', null, '抽查一下'), h('span', { class: 'muted num' }, `${i + 1} / ${quiz.length}`)),
    h('div', { class: 'word' }, h('span', { class: 'w', lang: 'en' }, q.word), h('span', { class: 'pos' }, q.pos)), h('div', { class: 'options' }, options), note,
    h('div', { class: 'row' }, next, h('button', { class: 'text', onclick: act(async () => { store.set('quiz', 'null'); await screenPage(); }) }, '不抽查了'), undoScreen())));
}

/* ---------- 查词和快捷键 ---------- */

const find = document.getElementById('find'), found = document.getElementById('found');
let looking = 0, spotAt = 0;
const pointAt = i => { const all = [...found.querySelectorAll('a')]; if (!all.length) return; spotAt = (i + all.length) % all.length; all.forEach((x, n) => { x.classList.toggle('at', n === spotAt); x.setAttribute('aria-selected', String(n === spotAt)); }); find.setAttribute('aria-activedescendant', all[spotAt].id); };
const hide = () => { found.hidden = true; find.setAttribute('aria-expanded', 'false'); find.removeAttribute('aria-activedescendant'); };
find.addEventListener('input', act(async () => {
  const n = ++looking, q = find.value.trim();
  const hits = q ? await get('search', { q }) : [];
  if (n !== looking) return;
  if (!q) return hide();
  found.hidden = false; find.setAttribute('aria-expanded', 'true');
  found.replaceChildren(...(hits.length ? [...hits.map((x, i) => h('a', { href: '#/word/' + encodeURIComponent(x.word), id: 'hit' + i, role: 'option', onmousemove: () => { if (spotAt !== i) pointAt(i); } },
    h('b', { lang: 'en' }, x.word), h('span', null, h('i', { lang: 'en' }, x.pos), ' ' + x.zh))), h('div', { class: 'foot' }, key('↑'), key('↓'), ' 选择　', key('回车'), ' 打开　', key('Esc'), ' 关闭')] : [h('div', { class: 'muted none' }, '词库里没有')]));
  pointAt(0);
}));
const closeFind = () => { looking++; hide(); find.value = ''; };
found.addEventListener('mousedown', e => e.preventDefault());
found.addEventListener('click', e => { if (e.target.closest('a')) { closeFind(); find.blur(); } });
find.addEventListener('blur', () => setTimeout(hide, 150));
find.addEventListener('focus', () => { if (find.value.trim()) find.dispatchEvent(new Event('input')); });
find.addEventListener('keydown', e => {
  if (e.isComposing) return;
  if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && !found.hidden) { e.preventDefault(); pointAt(spotAt + (e.key === 'ArrowDown' ? 1 : -1)); }
  if (e.key === 'Enter' && !found.hidden) { const a = found.querySelectorAll('a')[spotAt]; if (a) { location.hash = a.getAttribute('href'); closeFind(); find.blur(); } }
  if (e.key === 'Escape') { closeFind(); find.blur(); }
});
// 单词卡片上的按键，和界面上标的一致。中文输入法下按物理键认
document.addEventListener('keydown', e => {
  if (flow.inFlow()) return;
  if (current && e.ctrlKey && e.key.toLowerCase() === 'p') { e.preventDefault(); speak(current.word); return; }
  if (e.ctrlKey || e.metaKey || e.altKey || e.target.closest('input, textarea, [role=combobox]')) return;
  if (e.key === '/' || e.code === 'Slash' && !e.shiftKey) { if (find.offsetParent) { e.preventDefault(); find.focus(); } return; }
  // 顶栏的“继续学习”，每个页面都能用。光标停在别的按钮上时，回车是按那个按钮；停在当前页的导航上不算
  if (document.body.dataset.page === 'screen') {
    const n = /^[1-9]$/.test(e.key) && document.querySelector(`#main .options [data-n="${e.key}"]`), next = document.querySelector('#main .btn.main:not([hidden])'), on = e.target.closest('a, button, summary');
    if (n) { e.preventDefault(); if (!e.repeat) n.click(); }
    else if (e.key === 'Enter' && next && (!on || on.matches('.pick, #nav [aria-current]'))) { e.preventDefault(); if (!e.repeat) next.click(); }
    return;
  }
  if (e.key === 'Enter') {
    const pick = document.querySelector('#main .picked.choose .main');           // 正在选词：回车是开始学选好的
    if (pick) { if (!e.target.closest('a, button, summary')) { e.preventDefault(); if (!e.repeat) pick.click(); } return; }
    const go = document.querySelector('#today .main'), on = e.target.closest('a, button, summary');
    if (!e.repeat && location.hash !== '#/study' && go && go.offsetParent && (!on || on.matches('#nav [aria-current]'))) { e.preventDefault(); flow.carry(); location.hash = '#/study'; }
    return;
  }
  if (!current) return;
  const hit = sel => { const b = document.querySelector('#main ' + sel); if (!b) return false; e.preventDefault(); b.click(); return true; };
  const digit = /^Digit([1-9])$/.exec(e.code);
  if (digit) { if (!e.repeat && !hit(`[data-spin="${digit[1]}${e.shiftKey ? '-' : '+'}"]`) && current.slots[digit[1] - 1]) toast('这个部件没有别的可换'); return; }
  if (e.key === 'Escape') { hit('[data-close]'); return; }
  if (e.shiftKey) return;
  const k = /^[a-z]$/i.test(e.key) ? e.key.toLowerCase() : e.code.replace('Key', '').toLowerCase();
  if (k === 'p') { if (!e.repeat) speak(current.word); }
  else if (/^[jksmd]$/.test(k) && !(e.repeat && k !== 'j' && k !== 'k')) hit(`[data-key="${k}"]`);
});

/* ---------- 启动 ---------- */
(async () => {
  try {
    await refreshPrefs();
    const t = await get('table');
    setLibrary(Object.keys(t.zh));
  } catch (e) { toast(e.message, 6000); }
  const last = store.get('last');
  if (!location.hash && last && last !== '#/learn') location.replace(last);   // 触发 hashchange
  else route();
})();

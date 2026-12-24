// 学习页：开始页、跟写、拼写、听写、默写、辨义和今日总结。题目和进度都由后端保存，这里只负责显示和收集答案。
import { h, svg, show, get, post, act, toast, key, dropdown, ApiError } from './dom.js';
import { speak, cells, isLetter, marked, slipText } from './word.js';
import { studyCard, details } from './card.js';
import { refreshToday, clock, setStage } from './today.js';
import { prefs, play, stop } from './sound.js';
import { typeSound, wrongSound, rightSound, soundRows } from './fx.js';

const MODES = [['smart', '智能学习'], ['review', '只复习'], ['shuffle', '随机复习'], ['free', '自由练习']];
const OTHER = { practice: '只练这些', repeat: '重练本轮' };
const STEP = { follow: '跟写', spell: '拼写', dictate: '听写', recall: '默写', check: '辨义' };
const ASK = { follow: '照着写一遍', spell: '回想着写出单词', dictate: '听发音，写出单词', recall: '看意思和搭配，写出单词', check: '看搭配，想词性和意思' };
const PART = { prefix: '前缀', root: '词根', base: '基词', suffix: '后缀' };
let ses = null, keys = null, began = 0;
let card = null;                         // 现在这一题的单词
const slipped = {};                      // 这一题写错过的字母，跳过再回来也算
let peeking = Promise.resolve();         // “看过提示”要先记下，再交答案

let straight = false;                    // 下次打开学习页时，不经过开始页，直接接着学

export const inFlow = () => !!keys && !keys.idle;
export function leave() {
  if (inFlow() && location.hash.startsWith('#/word/')) straight = true;       // 看完那个单词回来，接着学
  keys = null; card = null; fxOpen = false; stop();
}
// 顶栏的“继续学习”：直接开始
document.addEventListener('click', e => {
  if (!e.target.closest('#today a.main')) return;
  straight = true;
  if (location.hash === '#/study') { e.preventDefault(); act(open)(); }
}, true);

// “只练这些”从哪一页开始，结束就回到哪一页
const from = {
  get: () => { try { return sessionStorage.getItem('from') || '#/progress'; } catch { return '#/progress'; } },
  set: x => { try { if (/^#\/(table|progress|study)(\/|$)/.test(x)) sessionStorage.setItem('from', x); } catch { /* 无痕模式 */ } },
};

// 去了别的页面：“只练这些”就此结束，其余进度都留着（看单词再回来不算离开）
export async function drop() {
  await post('leave-practice');
}

/* ---------- 按键 ---------- */

// 鼠标点按钮时不抢走输入位置
document.addEventListener('mousedown', e => { if (keys && e.target.closest('#main button:not([role=combobox])')) e.preventDefault(); });

const favorite = act(async () => {
  const w = card;
  if (!w) return;
  const on = !w.fav;
  await post('favorite', { word: w.word, on });
  w.fav = on;
  if (w === card) document.querySelectorAll('#main [data-key=fav]').forEach(b => b.setAttribute('aria-pressed', String(on)));
});

document.addEventListener('keydown', e => {
  if (!keys || e.target.closest('#find, [role=combobox]')) return;
  if (e.isComposing || e.keyCode === 229) return void (keys.ime && keys.ime());
  if (e.ctrlKey && e.key.toLowerCase() === 'p') { e.preventDefault(); if (!e.repeat && keys.sound) keys.sound(); return; }
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === 'Escape') { e.preventDefault(); if (!e.repeat && keys.peek) keys.peek(true); return; }
  if (keys.peeking && keys.peeking()) return void e.preventDefault();       // 看提示时别的键都不起作用
  const name = { ' ': 'space', Enter: 'enter', Tab: 'tab', Backspace: 'back', 1: 'one', 2: 'two', 3: 'three' }[e.key];
  if ((name === 'space' || name === 'enter') && e.target.closest('a, button, summary')) return;
  if (name === 'tab' && e.shiftKey) return;
  if (name === 'back' && !keys.back) return void (keys.other && keys.other());       // 作答时是普通删除
  if (name) {
    e.preventDefault();             // 单词里没有空格和数字，不会误伤输入
    if (e.repeat) return;
    if (name === 'enter') (keys.enter || favorite)(); else if (keys[name]) keys[name]();
  } else if (keys.detail && (e.key.toLowerCase() === 'd' || e.code === 'KeyD')) { if (!e.repeat) keys.detail(); }
  else if (keys.star && (e.key.toLowerCase() === 's' || e.code === 'KeyS')) { if (!e.repeat) favorite(); }
  else if (e.key.length === 1 && keys.other) keys.other();
});
const letGo = () => { if (keys && keys.peek) keys.peek(false); };
document.addEventListener('keyup', e => { if (e.key === 'Escape') letGo(); });
for (const type of ['blur', 'pointerup', 'pointercancel']) addEventListener(type, letGo);
document.addEventListener('visibilitychange', letGo);

/* ---------- 进入、离开 ---------- */

// 退出回到开始页，进度都留着；“只练这些”回到来的那一页
const exit = act(async () => {
  const to = ses && ses.mode === 'practice' ? from.get() : '#/study';
  await drop();
  if (to === '#/study') return void await open();
  leave();
  location.hash = to;
});

export async function open() {
  const go = straight;
  leave();
  straight = false;
  const home = await get('home');
  ses = home.session || (await post('start')).session;
  if (location.hash !== '#/study') return;
  if (ses && !go) lobby(home.overview); else await render();
}

// 接着做题，不经过开始页
const resume = () => { straight = true; return open(); };

// 一轮做完，不停下来：今天还有没学的就接着学，都学完了才显示今日总结
async function onward() {
  keys = null;
  if (ses.mode === 'practice') { toast('练完了'); return exit(); }
  const was = ses.mode;
  ses = (await post('start')).session;
  if (ses && !['smart', 'review'].includes(was)) toast('练完了，接着学今天的单词');
  await render();
}

export async function begin(session) {
  from.set(location.hash);
  ses = session;
  if (location.hash === '#/study') await render(); else { straight = true; location.hash = '#/study'; }
}

// 换一种练习，或者再来一轮
const start = act(async (mode, more) => {
  let next;
  try { next = (await post('start', { mode, ...more })).session; }
  catch (e) { await render(); throw e; }
  if (!next && mode === 'review') { toast('没有到期的单词'); return void await render(); }
  ses = next;
  await render();
});

// 选练习模式。开始页上选好了再开始，今日总结上选了就开始
const modes = (set = x => start(x)) => {
  const now = ses ? ses.mode : 'smart';
  return h('div', { class: 'modes' }, dropdown('练习模式', now, () => OTHER[now] ? [[now, OTHER[now]], ...MODES] : MODES, set));
};

// 开始页：今天要学多少，做到哪一段了
function lobby(o) {
  let mode = ses.mode;
  const going = ses.answered > 0, go = act(() => mode === ses.mode ? render() : start(mode));
  keys = { idle: true, space: go, enter: go };
  const left = (name, n, done, note) => h('div', { class: 'left-n' }, h('b', { class: 'num' }, n), h('span', null, name), h('span', { class: 'muted small' }, note || (done ? `今天已完成 ${done} 个` : '今天还没开始')));
  const daily = ['smart', 'review', 'repeat'].includes(ses.mode);
  undress();
  show(h('section', { class: 'panel lobby' }, h('h2', null, daily ? '今天的学习' : '还有一轮没做完'),
    h('div', { class: 'lefts' }, daily ? [left('新词', o.new_left, o.new_done + o.relearned), left('复习', o.review_left, o.reviewed)] : left('单词', ses.new + ses.review, 0, OTHER[ses.mode] || MODES.find(x => x[0] === ses.mode)[1])),
    track(), h('div', { class: 'row' }, h('button', { class: 'btn main big', onclick: go }, going ? '继续学习' : '开始学习', key('空格')), h('span', { class: 'muted' }, '练习模式'), modes(x => { mode = x; }))));
  scrollTo(0, 0);
}
const undress = () => { document.body.classList.remove('drilling'); setStage(null); };

const PIC = {
  star: 'm12 3.4 2.6 5.4 5.9.8-4.3 4.1 1 5.9-5.2-2.8-5.2 2.8 1-5.9-4.3-4.1 5.9-.8z', tune: 'M4 7.5h8M18 7.5h2M4 16.5h2M12 16.5h8M12 7.5a3 3 0 1 0 6 0 3 3 0 1 0-6 0M6 16.5a3 3 0 1 0 6 0 3 3 0 1 0-6 0',
  skip: 'M5 5.5v13l9-6.5zM18 5.5v13', detail: 'M5 6h14M5 12h14M5 18h8', exit: 'M14 4H6v16h8M10 12h10M16.5 8.5 20 12l-3.5 3.5',
};
const pic = d => svg('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true' }, svg('path', { d }));
const tool = (name, d, title, onclick, props, k) => h('button', { class: 'fx-btn ' + name + (k ? ' keyed' : ''), title, 'aria-label': title, onclick, ...props }, pic(d), k && key(k));

// 音效设置的小窗口。打开后可以接着写，边写边试；点别处收起
let fxOpen = false;
function soundBox() {
  const pop = h('div', { class: 'fx-pop sets', role: 'group', 'aria-label': '音效设置', hidden: !fxOpen });
  const btn = h('button', { class: 'fx-btn', title: '音效设置', 'aria-label': '音效设置', 'aria-expanded': String(fxOpen), onclick: () => turn(!fxOpen) }, pic(PIC.tune));
  const turn = on => { fxOpen = on; pop.hidden = !on; btn.setAttribute('aria-expanded', String(on)); };
  const save = act(async changes => {
    try { Object.assign(prefs, (await post('settings', { changes })).values); } finally { draw(); }
    if (keys && keys.other) keys.other();
  });
  const draw = () => pop.replaceChildren(h('h2', null, '音效设置'), ...Object.values(soundRows(prefs, save)).map(([name, control, note]) =>
    h('div', { class: 'set' }, h('div', null, h('b', null, name), note && h('p', { class: 'muted small' }, note)), h('div', { class: 'row' }, control))));
  draw();
  const box = h('div', { class: 'fx' }, btn, pop);
  box.close = () => turn(false);
  return box;
}
document.addEventListener('pointerdown', e => { if (fxOpen && !e.target.closest('.fx')) document.querySelectorAll('.fx').forEach(x => x.close()); });

// 读单词；设置里打开了的话，接着读搭配：这一题练的那一条，没有就读第一条
let reading = false;
async function aloud(w, { word = prefs.autoplay, times = 1 } = {}) {
  const mine = ses;
  if (word && ['blocked', 'stopped'].includes(await speak(w.word, times))) return;
  const mineOf = s => s.coll[(w.drill || {})[s.id]];
  const c = prefs.coll_play && [...w.senses.map(mineOf), ...w.senses.flatMap(s => s.coll)].find(x => x && x.heard !== false);
  if (!c) return;
  if (word) await new Promise(r => setTimeout(r, 500));
  if (mine !== ses || card !== w || location.hash !== '#/study') return;
  reading = true;
  await play(c.en);
}

// 进度：每个环节一条，已经闭环的单词占多少；下面的数字是眼前这一批的进度、错误、单词数
const NAME = { learn: '新学', dictate: '听写', recall: '默写', check: '辨义', review: '复习', follow: '跟写' };
// 只练这些、随机复习、自由练习都算练习的时间
const stageOf = name => ['smart', 'review', 'repeat'].includes(ses.mode) ? name : 'practice';
const track = (rows = ses.track) => h('div', { class: 'track' }, rows.map(p => {
  const name = p.name === 'review' && ses.mode === 'practice' ? '练习' : NAME[p.name];
  return h('div', { class: 'seg-bar' + (p.now ? ' now' : p.done >= 1 && p.of ? ' over' : ''), title: `${name}：写对 ${p.ok}，写错 ${p.bad}，共 ${p.of} 个单词` },
    h('div', { class: 'meter', role: 'progressbar', 'aria-label': name, 'aria-valuemin': 0, 'aria-valuemax': 100, 'aria-valuenow': Math.floor(p.done * 100) }, h('i', { style: { width: p.done * 100 + '%' } })),
    h('div', { class: 'seg-text' }, h('span', { class: 'seg-name' }, h('span', null, name), clock(stageOf(p.name), `今天在“${name}”用的时间`)), h('b', { class: 'num' }, `${p.ok} / `, h('span', { class: p.bad > 0 && 'late' }, p.bad), ` / ${p.of}`)));
}));
// 答完马上更新进度，不等按“下一个”
const count = rows => { const el = document.querySelector('#main .track'); if (rows && el) el.replaceWith(track(rows)); };
// 辨义时回车是看答案，收藏改用 S
const star = (k = ses.item.step === 'check' ? 'S' : '回车') => tool('star', PIC.star, k ? `收藏（${k}）` : '收藏', favorite, { 'data-key': 'fav', 'aria-pressed': String(!!card.fav) }, k);
const bar = () => (setStage(stageOf(ses.track.find(p => p.now).name)), h('div', { class: 'flowbar' }, track(), clock('all'), h('div', { class: 'icons' },
  star(), soundBox(),
  tool('skip', PIC.skip, '跳过（Tab）', () => keys && keys.tab && keys.tab(), {}, 'Tab'), tool('detail', PIC.detail, '详情（D）：引申、其余搭配、词族、词源', () => more(), { 'aria-pressed': 'false', disabled: true }, 'D'),
  tool('exit', PIC.exit, ses.mode === 'practice' ? '结束练习' : '退出，进度会自动保存', exit))));

// 详情：答案都看得见了才能打开，免得漏题
function more(w = card) {
  const old = document.querySelector('#main .wc-more'), btn = document.querySelector('#main .fx-btn.detail');
  btn.setAttribute('aria-pressed', String(!old));
  if (old) return old.remove();
  const el = details(w, w.drill);
  document.getElementById('main').append(el);
  el.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}
const allowMore = on => { document.querySelector('#main .fx-btn.detail').disabled = !on; };
const allowSkip = on => { document.querySelector('#main .fx-btn.skip').disabled = !on; };
function lay(ask, ...kids) {
  document.body.classList.add('drilling');
  show(bar(), h('p', { class: 'ask', role: 'status' }, ask), kids);
}

async function render() {
  refreshToday();
  card = null;
  if (reading) { reading = false; stop(); }
  if (!ses) return today();
  if (!ses.item) return onward();
  if (ses.skipped.length && !ses.told) {
    ses.told = true;
    toast(`暂无发音，跳过听写：${ses.skipped.join('、')}`);
  }
  const mine = ses, w = await get('word', { w: ses.item.w });
  if (mine !== ses || location.hash !== '#/study') return;
  card = w;
  w.drill = ses.drill;
  if (ses.item.step === 'check') check(w); else typed(w);
  scrollTo(0, 0);
  began = performance.now();
}

const spent = () => Math.round(performance.now() - began);

// 后端说这一题已经过期（例如开了两个窗口），就重新取当前这一题
async function guard(fn) {
  try { return await fn(); } catch (e) {
    if (e instanceof ApiError && e.status === 409) { toast(e.message); await resume(); return null; }
    throw e;
  }
}
const accept = next => { ses = { ...next, told: ses.told && next.skipped.length === ses.skipped.length }; };

const later = act(async () => {
  const r = await guard(async () => { await peeking; return post('later', { id: ses.id, turn: ses.turn }); });
  if (!r) return;
  if (ses.item.w === r.session.item.w) toast('这一步只剩这个词了');
  accept(r.session);
  await render();
});

const known = act(async () => {
  const w = card;
  await post('known', { word: w.word, on: true });
  toast(`${w.word} 标为已掌握，不再安排`);
  const s = (await get('home')).session;
  if (s) { accept(s); await render(); } else await resume();
});

const button = (label, k, onclick, main) => h('button', { class: 'btn' + (main ? ' main' : ''), onclick }, label, k && key(k));
const holding = (label, peek) => h('button', { class: 'btn hold', onpointerdown: e => { if (e.button === 0) peek(true); }, oncontextmenu: e => e.preventDefault() }, label, key('按住 Esc'));
// 答案刚显示时，手还没离开空格，0.3 秒内不跳到下一个
const steady = fn => { const t = performance.now(); return () => { if (performance.now() - t > 300) fn(); }; };
const note = (step, sense) => { peeking = post('peek', { id: ses.id, turn: ses.turn, sense }).catch(e => toast(e.message)); };

/* ---------- 写字母 ---------- */

// 和后端一样：不看大小写、重音符号、连字符和标点
const plain = s => s.normalize('NFD').toLowerCase().replace(/[^\p{L}\p{N}]/gu, '');
const foreign = /[\u2e80-\u9fff\uff00-\uffef]/;

/* 每条下划线各管各的。写错的字母标红、马上提示，停下来就自动清掉，只清错的那一个。
   ghost 没写到的字母淡淡地显示；live 边写边检查，默写第一次提交后才打开；
   say 显示提示；full 全部写对时调用；locked 这时候不接受输入 */
function writer(word, { line, box }, { ghost, live, misses, say, full, locked }) {
  const letters = [...word].filter(isLetter), n = letters.length;
  const put = Array(n).fill('');           // put[i] 是第 i 条上写的字母，空的是 ''
  let at = 0, wrong = -1, last = -1;       // at 接下来写到哪一条；wrong 正标红的那一条；last 刚写错、还能马上补的那一条
  let timer = 0, wiped = false;
  const right = i => plain(put[i]) === plain(letters[i]);
  const whole = () => put.every((c, i) => c && right(i));
  const gap = (i = 0) => { const k = put.findIndex((c, j) => j >= i && !c); return k < 0 ? n : k; };
  const edge = () => put.reduce((m, c, i) => c ? i + 1 : m, 0);        // 写到哪里了，光标最远到这里

  const draw = () => {
    const focus = document.activeElement === box;
    line.replaceChildren(...cells(word, (c, i) => [put[i] || (ghost ? c : ''),
      [!put[i] && 'todo', live && put[i] && !right(i) && 'bad', focus && i === at && 'here'].filter(Boolean).join(' ')]));
    line.classList.toggle('good', live && whole());
  };
  const wipe = () => { if (wrong >= 0) put[wrong] = ''; wrong = -1; };      // 只清掉写错的那一条，后面的不动
  const settle = () => { clearTimeout(timer); wipe(); last = -1; if (live) at = gap(); draw(); };       // 停下来了：光标回到最前面的空位
  function letter(c) {
    if (!live) { if (at < n) put[at++] = c; return; }
    const old = last, is = i => plain(c) === plain(letters[i]);
    wipe();
    if (at >= n) at = gap();
    if (at >= n) return;                   // 已经写满
    // 写错后马上补打对的字母：填回刚才的空位，光标不动
    if (old >= 0 && old !== at && !put[old] && is(old) && !is(at)) { put[old] = c; last = -1; return; }
    const i = at;
    put[i] = c;
    if (is(i)) { last = -1; at = gap(i + 1); if (at >= n) at = gap(); return; }
    wrongSound();
    if (old < 0 || i !== old + 1) misses.push([i, c]);           // 漏写一个字母、后面跟着错成一串的，只记第一个
    wrong = last = i;
    at = i + 1 < n && !put[i + 1] ? i + 1 : Math.min(gap(), i);
  }
  const write = raw => {
    box.value = '';
    if (locked()) return;
    const done = whole();
    clearTimeout(timer);
    [...raw].filter(c => isLetter(c) && !/\d/.test(c) && !foreign.test(c)).forEach(letter);
    say(foreign.test(raw) ? '请切换到英文输入法。' : wrong >= 0 ? '写错了，重写这个字母。' : '');
    wiped = false;
    if (live) timer = setTimeout(() => { wiped = wrong >= 0; settle(); setTimeout(() => { wiped = false; }, 700); }, 500);
    draw();
    if (!done && live && whole()) full();
  };
  const erase = all => {
    if (wiped) { wiped = false; return; }       // 错的字母刚自动清掉，习惯性地又按了退格
    clearTimeout(timer);
    wrong = last = -1; say('');
    if (all) { put.fill(''); at = 0; } else if (at > 0) put[--at] = '';
    draw();
  };
  const move = i => { settle(); at = Math.max(0, Math.min(i, edge())); draw(); };

  box.addEventListener('input', e => { if (!e.isComposing) write(box.value); });
  box.addEventListener('compositionend', () => write(box.value));
  box.addEventListener('keydown', e => {
    if (locked() || e.isComposing || e.keyCode === 229) return;
    if (e.key === 'Backspace') { e.preventDefault(); typeSound(); return erase(e.metaKey || e.altKey || e.ctrlKey); }
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const to = { ArrowLeft: at - 1, ArrowRight: at + 1, Home: 0, ArrowUp: 0, End: n, ArrowDown: n }[e.key];
    if (to !== undefined) { e.preventDefault(); move(to); } else if (e.key.length === 1 && isLetter(e.key) && !/\d/.test(e.key)) typeSound();
  });
  for (const type of ['focus', 'blur']) box.addEventListener(type, draw);
  box.addEventListener('pointerdown', e => {       // 点哪条下划线，就从哪里改
    e.preventDefault();
    const i = [...line.querySelectorAll('.cell')].findIndex(x => e.clientX < x.getBoundingClientRect().right);
    box.focus(); move(i < 0 ? n : i);
  });
  draw();
  return {
    whole, settle, stop: () => clearTimeout(timer), value: () => put.join(''),
    // 留下写对的字母，接着边写边检查
    mend: ok => { ok.forEach((x, i) => { put[i] = x || ''; }); live = true; at = gap(); draw(); },
  };
}

/* ---------- 跟写、拼写、听写、默写 ---------- */

const focusOn = box => () => { if (document.activeElement !== box) box.focus(); };

function typed(w) {
  const step = ses.item.step, follow = step === 'follow', redo = ses.item.redo;
  const id = [ses.id, ses.answered, w.word].join(), misses = slipped[id] || (slipped[id] = []);
  const st = studyCard(w, step, { drill: w.drill }), box = st.box;
  const back = follow ? null : studyCard(w, null, { drill: w.drill });     // 提示和答案，叠在同一个位置
  if (back) back.el.classList.add('behind');
  const cover = h('div', { class: 'cover' }, st.el, back && back.el);
  const say = h('p', { class: 'say', role: 'status' }), row = h('div', { class: 'row answers' });
  let busy = false, held = false, peeked = ses.peeked.length > 0;
  let first = null;                        // 默写第一次没写对时的结果：成绩已经算好，接着改到写对
  let over = false;

  const wr = writer(w.word, st, {
    ghost: follow, live: step !== 'recall', misses, say: t => { say.textContent = t; }, locked: () => held || busy || over,
    full: () => { if (follow || first) rightSound(); if (first) setTimeout(reveal, 350); },
  });
  const reveal = () => { if (over || card !== w) return; over = true; wr.stop(); answered(w, first, step, false, cover); };
  const send = act(async blank => {
    if (busy || held || over) return;
    if (first) { if (blank || wr.whole()) reveal(); else { wr.settle(); say.textContent = '还没写对，接着写；想不起来按 2。'; box.focus(); } return; }
    if (step !== 'recall') wr.settle();
    const value = wr.value();
    if (!blank && (!value || step !== 'recall' && !wr.whole())) {
      say.textContent = follow ? '照着单词写完。' : value ? '还没写完，想不起来按 2。' : '还没写，想不起来按 2。';
      box.focus();
      return;
    }
    busy = true;
    try {
      const r = await guard(async () => { await peeking; return post('answer', { id: ses.id, turn: ses.turn, typed: blank ? '' : value, ms: spent(), misses }); });
      if (!r) return;
      if (r.stay) { say.textContent = '和单词不一样，再看一眼。'; return; }
      delete slipped[id];
      accept(r.session);
      if (follow) return void await render();
      count(r.track);
      if (!blank) { if (!r.result.ok) wrongSound(); else if (!r.result.misses.length) rightSound(); }
      if (blank || r.result.ok) { over = true; wr.stop(); return answered(w, r.result, step, blank, cover); }
      // 默写没写对：只清掉错的字母，继续写到对为止
      first = r.result;
      wr.mend(r.result.letters.filter(x => isLetter(x.c)).map(x => x.ok && x.c));
      say.textContent = '有错。写错的字母已经清掉，接着写到对；成绩按刚才那次算。';
      row.replaceChildren(button('确定', '空格', () => send(false), true), button('看答案', '2', () => send(true)), holding('看提示', peek));
      Object.assign(keys, { three: null, tab: null });
      allowSkip(false);
      box.focus();
    } finally { busy = false; }
  });

  const peek = follow ? null : on => {
    if (on === held || busy || over) return;
    held = on;
    cover.classList.toggle('peek', on);
    if (on && step !== 'spell' && !peeked && !first) { peeked = true; note(step); }
    if (!on) { if (peeked && !first) say.textContent = '看过提示，这个词算没记住。'; box.focus(); }
  };
  const plays = step === 'dictate' ? prefs.dictation_plays : 1;
  keys = {
    sound: () => speak(w.word, plays),
    space: () => send(false), two: follow ? null : () => send(true), three: known, tab: later, peek, peeking: () => held,
    other: focusOn(box), ime: () => { say.textContent = '请切换到英文输入法。'; },
  };
  row.append(...[button(follow ? '下一个' : '确定', '空格', () => send(false), true), !follow && button('想不起来', '2', () => send(true)),
    button('已掌握', '3', known), !follow && holding(step === 'spell' ? '看提示' : '看提示，算没记住', peek)].filter(Boolean));
  lay([redo && h('span', { class: 'tag-redo' }, '错词重练'), ASK[step]], cover, say, row);
  allowMore(follow);
  if (peeked) say.textContent = '看过提示，这个词算没记住。';
  box.focus();
  if (step === 'dictate') speak(w.word, plays); else if (follow) aloud(w); else if (step === 'spell' && prefs.autoplay) speak(w.word);
}

const next = () => act(render)();

function answered(w, result, step, blank, cover) {
  refreshToday();
  const st = studyCard(w, null, { drill: w.drill, marks: blank ? [] : result.letters });
  cover.style.minHeight = cover.offsetHeight + 'px';
  cover.classList.remove('peek');
  cover.replaceChildren(st.el);
  const fixed = result.ok && result.misses.length > 0, good = result.ok && !result.peeked && !fixed, canFix = !good && !blank && !result.peeked;     // 想不起来、看过提示的不算手误
  const slip = act(async () => {
    const r = await guard(() => post('slip', { id: ses.id, turn: ses.turn }));
    if (r) { accept(r.session); toast('已按写对处理'); await render(); }
  });
  const wrong = result.parts.filter(p => !p.ok);
  const text = good ? '写对了' : result.ok ? (result.peeked ? '写对了，但看过提示，算没记住' : '改对了，但中间写错过，算没写对') : blank ? '没想起来'
    : wrong.length && wrong.length < result.parts.length ? `错在${[...new Set(wrong.map(p => PART[p.kind]))].join('和')}` : '没写对';
  const go = steady(next);
  keys = { sound: () => speak(w.word), space: go, back: () => { if (canFix) slip(); }, detail: () => more(w) };
  const main = document.getElementById('main');
  main.querySelector('.ask').replaceWith(h('p', { class: 'ask verdict ' + (good ? 'good' : 'wrong'), role: 'status' }, h('b', null, (good ? '✓ ' : '✗ ') + text),
    !result.ok && !blank && ['　你写的 ', h('del', { lang: 'en' }, result.typed)], !good && h('span', { class: 'muted' }, '　这一环节做完后再跟写、拼写一遍')));
  main.querySelector('.say').textContent = '';
  main.querySelector('.answers').replaceChildren(button('下一个', '空格', next, true), ...(canFix ? [button('打错了，算我对', '退格', slip)] : []));
  allowMore(true); allowSkip(false);
  if (document.activeElement) document.activeElement.blur();
  aloud(w);
}

/* ---------- 辨义：看单词和搭配，想词性和意思 ---------- */

// 回车每按一次，显示下一个意思的答案，先算记得；没想对按 2，改的是刚显示的这个。都看完再按回车就提交，有不记得的照着写一遍单词
function check(w) {
  const ids = ses.senses, picks = {}, n = ids.length, redo = ses.item.redo;
  const st = studyCard(w, 'check', { drill: w.drill, ids });
  const say = h('p', { class: 'say', role: 'status' }), row = h('div', { class: 'row answers' });
  let at = 0, open = false, busy = false, go = null, copying = false;

  const chip = id => st.chips.find(x => x.dataset.id === id), line = id => st.rows.find(x => x.dataset.id === id);
  function look(v = true) {    // 看答案
    open = true;
    picks[ids[at]] = v;
    go = steady(on);
    if (at === n - 1) { st.open(st.el); st.el.classList.add('all-bare'); allowMore(true); keys.detail = () => more(w); }
    else st.open(line(ids[at]));
    aloud(w, { word: false });
    draw();
    line(ids[Math.min(at + 1, n - 1)]).scrollIntoView({ block: 'nearest', behavior: 'smooth' });       // 窗口矮时，下一条也要看得见
  }
  function on() {              // 往下走：下一个意思的答案，或者提交
    if (at === n - 1) return void send();
    at++;
    look();
  }
  const enter = () => { if (busy || copying) return; if (open) go(); else look(); };
  function judge(v) {          // 改刚显示的这个意思；还没看答案就说想不起来，先看答案
    if (busy || copying) return;
    if (!open) return look(v);
    picks[ids[at]] = v;
    draw();
  }
  function draw() {
    ids.forEach((id, i) => {
      const c = chip(id), told = i < at || i === at && open, b = c.querySelector('.judge');
      for (const el of [c, line(id)]) { el.classList.toggle('now', i === at && !copying); el.classList.toggle('bare', told); el.classList.toggle('next', open && i === at + 1 && !copying); }
      b.classList.toggle('unseen', !(id in picks));
      if (!(id in picks)) return;
      b.className = 'judge ' + (picks[id] ? 'yes' : 'no');
      b.textContent = picks[id] ? '✓' : '✗';
      b.title = copying ? '' : (picks[id] ? '记得' : '不记得') + '，点一下改过来';
      b.setAttribute('aria-label', picks[id] ? '记得' : '不记得');
      b.onclick = () => { if (busy || copying) return; picks[id] = !picks[id]; draw(); };
    });
    if (copying) return;
    const nth = n > 1 ? `（第 ${at + 1} 个意思，共 ${n} 个）` : '', missed = open && !picks[ids[at]], last = at === n - 1;
    document.querySelector('#main .ask').replaceChildren(...[redo && h('span', { class: 'tag-redo' }, '错词重练'), (open ? missed ? '这个意思不记得' : '词性和意思都想对了吗？没想对按 2' : ASK.check) + nth].filter(Boolean));
    allowSkip(!open);
    row.replaceChildren(...(open ? [button(last ? '下一个' : '看下一个意思', '回车', enter, true), missed ? button('改成记得', '1', () => judge(true)) : button('不记得', '2', () => judge(false))]
      : [button('看答案', '回车', enter, true), button('想不起来', '2', () => judge(false)), button('已掌握', '3', known)]));
  }
  const send = act(async () => {
    if (busy) return;
    busy = true;
    try {
      const r = await guard(() => post('answer', { id: ses.id, turn: ses.turn, results: picks, ms: spent() }));
      if (!r) return;
      accept(r.session);
      if (Object.values(picks).every(Boolean)) await render(); else { count(r.track); copy(); }
    } finally { busy = false; }
  });
  // 成绩已经存好，这一遍只为加深印象，写错了不记
  function copy() {
    copying = true;
    draw();
    const box = st.box, tell = t => { say.textContent = t; };
    let done = false;
    const end = () => { if (done || card !== w) return; done = true; wr.stop(); next(); };
    box.hidden = false;
    box.setAttribute('aria-label', '照着写 ' + w.word);
    const wr = writer(w.word, st, { ghost: true, live: true, misses: [], say: tell, locked: () => done, full: () => { rightSound(); setTimeout(end, 350); } });
    const finish = () => { if (wr.whole()) end(); else { wr.settle(); tell('照着单词写完。'); box.focus(); } };
    document.querySelector('#main .fx-btn.star').replaceWith(star(''));       // 这时 S 是字母，回车是下一个
    keys = { sound: () => speak(w.word), space: finish, enter: finish, other: focusOn(box), ime: () => tell('请切换到英文输入法。') };
    document.querySelector('#main .ask').textContent = '看着意思，照着写一遍单词';
    row.replaceChildren(button('下一个', '回车', finish, true));
    box.focus();
  }
  const first = f => () => { if (!open) f(); };
  keys = { sound: () => speak(w.word), enter, space: enter, star: true, one: () => judge(true), two: () => judge(false), three: first(known), tab: first(later) };
  lay('', st.el, say, row);
  draw();
  if (document.activeElement) document.activeElement.blur();
  if (prefs.autoplay) speak(w.word);
}

/* ---------- 今日总结 ---------- */

const PARTS = { new: '新词', review: '复习', phone: '手机刷词', practice: '练习', redo: '错词重练' };
const lasted = ms => { const s = Math.round(ms / 1000); return s < 60 ? `${s} 秒` : `${Math.floor(s / 60)} 分${s % 60 ? ` ${s % 60} 秒` : ''}`; };
// 每个阶段一行：几个单词，几个一次做对，写错几个字母，用了多久
const scores = rows => h('div', { class: 'scroll' }, h('table', { class: 'grid scores' },
  h('thead', null, h('tr', null, ['阶段', '单词', '一次对', '有错', '正确率', '写错字母', '作答用时'].map(x => h('th', { scope: 'col' }, x)))),
  h('tbody', null, rows.map(r => h('tr', null, h('th', { scope: 'row' }, PARTS[r.part] + ' · ' + STEP[r.step]), [r.n, r.ok, h('span', { class: r.n > r.ok && 'late' }, r.n - r.ok), Math.round(r.ok / r.n * 100) + '%', r.step === 'check' ? '—' : r.letters, lasted(r.ms)].map(x => h('td', { class: 'num keep' }, x)))))));

async function today() {
  keys = null;
  const t = await get('today');
  if (ses || location.hash !== '#/study') return;
  const bad = t.words, again = () => start('smart', { more: true });
  const redo = act(async () => begin((await post('practice', { words: bad.map(x => x.word) })).session));
  keys = { idle: true, space: () => {}, one: t.more ? again : null, two: bad.length ? redo : null };
  const row = x => {
    const fav = h('button', { class: 'text', 'aria-pressed': String(x.fav), onclick: act(async () => { await post('favorite', { word: x.word, on: !x.fav }); x.fav = !x.fav; fav.textContent = x.fav ? '★ 已收藏' : '☆ 收藏'; }) }, x.fav ? '★ 已收藏' : '☆ 收藏');
    return h('tr', null, h('th', { scope: 'row' }, marked(x.word, x.letters)), h('td', null, h('span', { class: 'muted' }, x.pos), ' ' + x.zh), h('td', { class: 'keep' }, x.steps.map(s => STEP[s]).join('、')),
      h('td', null, slipText(x.letters) || h('span', { class: 'muted' }, '想不起来或看过提示')), h('td', { class: 'keep' }, fav));
  };
  const count = [`新词 ${t.new} 个`, t.relearned > 0 && `重学 ${t.relearned} 个`, `复习 ${t.reviewed} 个`, `用时 ${lasted(t.ms)}`].filter(Boolean).join('，');
  const laps = Object.entries({ ...NAME, phone: '手机刷词', practice: '练习' }).filter(([k]) => (t.spent || {})[k] > 0);
  undress();
  show(h('div', { class: 'flowbar' }, modes()), h('section', { class: 'panel done' }, h('h2', null, '今日总结'),
    h('p', null, t.stages.length ? `今天的都完成了：${count}。` : '今天没有要学的单词。', t.all && '词库里的单词都学过一遍了，之后按排期复习。'),
    h('div', { class: 'row' }, t.more && button('再来一轮', '1', again, true), bad.length > 0 && button(bad.length > 7 ? '重练其中 7 个错词' : '重练错词', '2', redo), h('a', { class: 'btn', href: '#/progress' }, '看单词情况')),
    h('div', { class: 'sum-cols' }, h('div', null, laps.length > 0 && [h('h3', null, '各环节用时'), h('div', { class: 'laps' }, laps.map(([k, name]) => h('div', null, h('b', { class: 'num' }, lasted(t.spent[k])), h('span', null, name))))],
    t.stages.length > 0 && [h('h3', null, '各阶段'), scores(t.stages)]),
    bad.length > 0 && h('div', null, h('h3', null, '有错的单词', h('span', { class: 'num muted' }, ' ' + bad.length)), h('div', { class: 'scroll' }, h('table', { class: 'grid slipped' },
      h('thead', null, h('tr', null, ['单词', '意思', '错在', '写错的字母', ''].map(x => h('th', { scope: 'col' }, x)))), h('tbody', null, bad.map(row))))))));
  scrollTo(0, 0);
}

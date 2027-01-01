// 学习页：开始页、跟写、拼写、听写、默写、辨义和今日总结。题目和进度都由后端保存，这里只负责显示和收集答案。
import { h, svg, show, get, post, act, toast, knownToast, key, ApiError } from './dom.js';
import { speak, cells, isLetter, marked, phraseOf, slipText } from './word.js';
import { studyCard, details } from './card.js';
import { refreshToday, clock, setStage } from './today.js';
import { prefs, play, stop } from './sound.js';
import { typeSound, wrongSound, rightSound, soundRows } from './fx.js';

// 开始页左边的 9 种学习：名称、一句话说明、详细说明。快捷键就是排第几
const GROUPS = [['今天的任务', ''], ['薄弱专练', '算进复习安排'], ['随时练', '不改动复习时间']];
const KINDS = {
  smart: [0, '智能学习', '先学新词，再复习', '先学新词，再复习上次学的和到期的词。每天做完这个就够了。'],
  new: [0, '只学新词', '复习留到后面', '新学、听写、默写、辨义都做，复习留到后面。'],
  review: [0, '只复习', '上次学的和到期的词', '第 1 轮辨义，考上次学的词和到期的意思；有不记得的，之后每轮先拼写再辨义，直到都记得。'],
  dictate: [1, '听写常错', '听得出，写不对', '听发音写单词，再默写一遍确认。'],
  recall: [1, '默写常错', '看意思，写不出', '看意思和搭配，写出单词。'],
  check: [1, '辨义常错', '想不起词性和意思', '看搭配，想词性和意思。只考忘过的那个意思。'],
  pick: [1, '自选', '自己挑单词来学', '到“单词情况”里挑单词。没学过的按新词学，学过的复习，成绩都算进复习安排。'],
  today: [2, '今日速刷', '快速过一遍今天的词', '看单词想意思，不用打字。不记得的排到后面再来一次。'],
  quiz: [2, '随机抽查', '从学过的词里抽', '从学过的词里随机抽，看看还记得多少。'],
};
const IDS = Object.keys(KINDS), DAILY = ['smart', 'new', 'review'];
const OLD = { practice: '只练这些', shuffle: '随机复习', free: '自由练习' };       // 不在上面 9 种里的，没做完可以接着做
const kindOf = mode => mode === 'repeat' ? 'smart' : mode.split('-')[0];
const STEP = { follow: '跟写', spell: '拼写', dictate: '听写', recall: '默写', check: '辨义' };
const ASK = { follow: '照着写一遍', spell: '回想着写出单词', dictate: '听发音，写出单词', recall: '看意思和搭配，写出单词', check: '看搭配，想词性和意思' };
const PART = { prefix: '前缀', root: '词根', base: '基词', suffix: '后缀' };
let ses = null, keys = null, began = 0;
let card = null;                         // 现在这一题的单词
const slipped = {};                      // 这一题写错过的字母，跳过再回来也算
let peeking = Promise.resolve();         // “看过提示”要先记下，再交答案
let held = null;                         // 回看时，正在做的题先放在这里

// 下次打开学习页时：true 直接接着做；'carry' 做到一半的直接接着做，还没开始的先看开始页
let straight = false;

export const inFlow = () => !!keys && !keys.idle;
export function leave() {
  if (inFlow() && location.hash.startsWith('#/word/')) straight = true;       // 看完那个单词回来，接着学
  keys = null; card = null; held = null; fxOpen = false; stop();
}
// 顶栏的“继续学习”，和别的页面上的回车
export const carry = () => { straight = 'carry'; };
document.addEventListener('click', e => {
  if (!e.target.closest('#today a.main')) return;
  carry();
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
  if (!keys || e.target.closest('#find, [role=combobox], .step input')) return;
  if (e.isComposing || e.keyCode === 229) return void (keys.ime && keys.ime());
  if (e.ctrlKey && e.key.toLowerCase() === 'p') { e.preventDefault(); if (!e.repeat && keys.sound) keys.sound(); return; }
  if (e.ctrlKey && !e.metaKey && !e.altKey && !keys.idle && ['j', 'k'].includes(e.key.toLowerCase())) {      // 上一个、下一个
    e.preventDefault();
    if (!e.repeat && !(keys.peeking && keys.peeking())) (e.key.toLowerCase() === 'j' ? back : ahead)();
    return;
  }
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === 'Escape') { e.preventDefault(); if (!e.repeat && keys.peek) keys.peek(true); return; }
  if (keys.peeking && keys.peeking()) return void e.preventDefault();       // 看提示时别的键都不起作用
  if (keys.pick && keys.pick(e)) return void e.preventDefault();
  const name = { ' ': 'space', Enter: 'enter', Tab: 'tab', Backspace: 'back', 1: 'one', 2: 'two', 3: 'three' }[e.key];
  if ((name === 'space' || name === 'enter') && e.target.closest('a, button:not(.pk), summary')) return;
  if (name === 'tab' && (e.shiftKey || keys.idle)) return;
  if (name === 'back' && !keys.back) return void (keys.other && keys.other());       // 作答时是普通删除
  if (name) {
    e.preventDefault();             // 单词里没有空格和数字，不会误伤输入
    if (e.repeat) return;
    if (name === 'enter') (keys.enter || favorite)(); else if (keys[name]) keys[name]();
  } else if (keys.detail && (e.key.toLowerCase() === 'd' || e.code === 'KeyD')) { if (!e.repeat) keys.detail(); }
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
  if (location.hash !== '#/study') return;
  ses = home.session;
  if (ses && (go === true || go === 'carry' && ses.answered > 0)) await render(); else await lobby();
}

// 接着做题，不经过开始页
const resume = () => { straight = true; return open(); };

// 一轮做完。智能学习接着安排，都学完了才显示今日总结；其余的只做这一种，做完回到开始页
async function onward() {
  keys = null;
  const was = ses.mode, stay = kindOf(was);
  if (was === 'practice') { toast('练完了'); return exit(); }
  if (stay === 'smart' || stay === 'new') ses = (await post('start', { mode: stay })).session;
  else if (stay === 'review' && (await get('home')).overview.review_left > 0) ses = (await post('start', { mode: 'review' })).session;
  else ses = null;
  if (ses) return render();
  if (stay !== 'smart') toast({ new: '新词学完了', review: '复习做完了', pick: '自选的单词学完了' }[stay] || '练完了');
  await open();
}

export async function begin(session) {
  from.set(location.hash);
  ses = session;
  if (location.hash === '#/study') await render(); else { straight = true; location.hash = '#/study'; }
}

// 开始选好的那一种
const start = act(async (mode, { more, fresh } = {}) => {
  if (mode === 'today') return quick();
  if (mode === 'pick' && fresh) { location.hash = '#/progress/pick'; return; }
  try {
    const next = (await (DAILY.includes(mode) ? post('start', { mode, more }) : mode === 'pick' ? post('pick', {}) : post('drill', { mode, fresh }))).session;
    if (!next) { toast(mode === 'review' ? '没有要复习的单词' : '没有要学的单词'); return void await open(); }
    ses = next;
  } catch (e) { await open(); throw e; }
  await render();
});

/* ---------- 开始页 ---------- */

const PRE = [10, 20, 50];
const big = (name, n, note) => h('div', { class: 'left-n ' + (name === '复习' ? 'due' : 'new') }, h('b', { class: 'num' }, n), h('span', null, name), h('span', { class: 'muted small' }, note));

// 左边选练什么，右边是这一种的内容。今天的都做完以后，下面接着今日总结
async function lobby() {
  const mine = ses, [c, home] = await Promise.all([get('choices'), get('home')]);
  if (mine !== ses || location.hash !== '#/study') return;
  refreshToday(home);
  const o = c.overview, set = home.settings, newOn = c.bars.slice(0, -1).some(x => x.now), done = !c.main && !c.reviewing && !o.new_left && !o.review_left && !c.held;
  const sum = done ? await get('today') : null;
  if (mine !== ses || location.hash !== '#/study') return;
  const more = o.unlearned > 0 || o.relearn_waiting > 0, anew = {};
  let at = ses && !OLD[kindOf(ses.mode)] ? kindOf(ses.mode) : 'smart';
  const size = c.size, n = k => Math.min(set['n_' + k] ?? Infinity, size[k]), wait = k => { const x = c.open[k]; return x && !anew[k] && (k !== 'quiz' || x.step === set.quiz_step) ? x : null; };
  const how = { smart: o.new_left + o.review_left, new: o.new_left, review: o.review_left };
  const num = k => k in how ? how[k] : k === 'pick' && !wait(k) ? '' : wait(k) ? wait(k).left : n(k);

  // 按钮上写什么、现在能不能开始
  const goes = {
    smart: () => done || !c.main && !how.smart ? [more && '再来一轮', { more: true }] : [c.main ? '继续学习' : '开始学习'],
    new: () => newOn ? ['继续学新词'] : o.new_left ? ['开始学新词'] : [more && '再来一轮新词', { more: true }],
    review: () => c.reviewing ? ['继续复习'] : [o.review_left ? '开始复习' : o.due > 0 && '再复习一轮'],
    pick: () => wait('pick') ? [`接着学 ${wait('pick').left} 个`] : ['去选单词', { fresh: true }],
  };
  const plan = k => goes[k] ? goes[k]() : wait(k) ? [`接着练 ${wait(k).left} 个`] : [size[k] > 0 && `开始 ${n(k)} 个`, { fresh: true }];
  const go = () => { const [label, how] = plan(at); if (label) start(at, how); };
  const NONE = { smart: '没有要学的单词', new: '没有要学的新词', review: '没有要复习的单词', dictate: '没有听写常错的词', recall: '没有默写常错的词', check: '没有辨义常错的词', today: '今天还没有学过单词', quiz: '还没有学过的单词' };

  const list = h('div', { class: 'kinds', role: 'radiogroup', 'aria-label': '练什么' }), side = h('div', { class: 'plan' });
  list.append(...GROUPS.map(([name, note], g) => h('div', { role: 'group', 'aria-label': name }, h('h3', null, name, note && h('span', null, note)), IDS.filter(k => KINDS[k][0] === g).map(k =>
    h('button', { class: 'pk', role: 'radio', 'data-k': k, onclick: () => choose(k) }, h('b', null, KINDS[k][1]), h('small', null, KINDS[k][2]), h('em', { class: 'num' }), key(IDS.indexOf(k) + 1))))));

  const save = act(async (name, v) => { set[name] = v; draw(); await post('amount', { [name]: v }); });
  // 数量：加减每次 5 个，也可以直接写
  function amount(k) {
    const all = size[k], now = n(k), put = v => save('n_' + k, v >= all ? null : Math.max(1, v)), box = h('input', { value: now, inputmode: 'numeric', 'aria-label': '数量', autocomplete: 'off' });
    const step = f => () => { box.blur(); put(f(n(k))); };       // 先收下正在写的数
    box.addEventListener('change', () => { const v = parseInt(box.value, 10); if (v > 0) put(v); else draw(); });
    box.addEventListener('focus', () => box.select());
    box.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === 'Escape') { e.preventDefault(); if (e.key === 'Escape') box.value = now; box.blur(); } });
    return h('div', { class: 'line' }, h('b', null, '数量'), h('span', { class: 'step' }, h('button', { 'aria-label': '减 5 个', disabled: now <= 1, onclick: step(v => Math.ceil(v / 5) * 5 - 5) }, '−'), box, h('button', { 'aria-label': '加 5 个', disabled: now >= all, onclick: step(v => Math.floor(v / 5) * 5 + 5) }, '+')),
      [...PRE.filter(x => x < all), all].map(x => h('button', { class: 'pre num', 'aria-pressed': String(x === now), onclick: () => { box.blur(); put(x); } }, x === all ? `全部 ${all}` : x)));
  }
  const worst = (k, rows) => [h('div', { class: 'weak' }, rows.map(x => h('div', null, h('b', { lang: 'en' }, x.word), h('span', null, k === 'check' ? x.zh : x.slip ? ['把 ', h('i', { lang: 'en' }, x.slip[0]), ' 写成 ', h('i', { lang: 'en' }, x.slip[1])] : '没写出来'), h('em', { class: 'num' }, `错 ${x.bad} / ${x.n} 次`)))),
    h('p', { class: 'muted small' }, '错得多的先练。不同的两天都答对，就移出这里。')];

  function draw() {
    for (const b of list.querySelectorAll('.pk')) {
      const k = b.dataset.k;
      b.setAttribute('aria-checked', String(k === at)); b.tabIndex = k === at ? 0 : -1;
      b.classList.toggle('none', !plan(k)[0]);
      b.querySelector('em').textContent = num(k);
    }
    const [label] = plan(at), left = wait(at), daily = at in how;
    const cards = [at !== 'review' && big('新词', o.new_left, o.new_done + o.relearned ? `今天已完成 ${o.new_done + o.relearned} 个` : '今天还没开始'), at !== 'new' && big('复习', o.review_left, o.reviewed ? `今天已完成 ${o.reviewed} 个` : o.recent ? `上次学的 ${o.recent} 个，到期的 ${o.review_left - o.recent} 个` : o.review_left ? '今天还没开始' : '今天没有要复习的')].filter(Boolean);
    side.replaceChildren(...[h('h2', null, at === 'smart' ? sum ? '今天的都完成了' : '今天的学习' : KINDS[at][1]), h('p', { class: 'tell' }, at === 'smart' && sum ? wrapped(sum) : KINDS[at][3]),
      daily && h('div', { class: 'plan-n' + (cards.length < 2 ? ' one' : '') }, cards), at === 'pick' && left && track(c.picked, 'pick'), at === 'pick' && !left && h('ul', { class: 'rules' }, [['没学过、待重学、已掌握的', '按新词学：新学、听写、默写、辨义。占今天的新词数量'], ['到期的', '按复习做，算今天的复习'], ['还没到期的', '考全部意思。记得就往后排，不记得就提前']].map(([a, b]) => h('li', null, h('b', null, a), b))),
      daily && track(at === 'new' ? c.bars.slice(0, -1) : at === 'review' ? c.bars.slice(-1) : c.bars, null),
      at === 'quiz' && h('div', { class: 'line' }, h('b', null, '考什么'), h('div', { class: 'seg', role: 'group', 'aria-label': '考什么' }, ['dictate', 'recall', 'check'].map(x => h('button', { 'aria-pressed': String(set.quiz_step === x), onclick: () => save('quiz_step', x) }, STEP[x])))),
      at === 'smart' && c.held > 0 && h('p', { class: 'muted small' }, `“自选”里还有 ${c.held} 个新词没学完，占着今天的新词数量。`),
      left && h('div', { class: 'line' }, `上次的还没${at === 'pick' ? '学' : '练'}完：一共 ${left.of} 个，还剩 ${left.left} 个。`, h('button', { class: 'text', onclick: () => { if (at === 'pick') return start(at, { fresh: true }); anew[at] = true; draw(); } }, '重新选词')),
      !daily && !left && size[at] > 0 && amount(at), c.weak[at] && c.weak[at].length > 0 && worst(at, c.weak[at]),
      h('div', { class: 'start' }, h('button', { class: 'btn main big', disabled: !label, onclick: go }, label || NONE[at], label && key('空格')), !label && h('span', { class: 'muted small' }, KINDS[at][0] === 1 && at !== 'pick' ? '在这一步答错的词会放到这里。' : ''))].flat().filter(Boolean));
  }
  const choose = k => { at = k; draw(); if (document.activeElement && document.activeElement.classList.contains('pk')) list.querySelector(`[data-k=${k}]`).focus(); };
  keys = { idle: true, space: go, enter: go, pick: e => {
    if (e.ctrlKey || e.metaKey || e.altKey) return false;
    const i = { ArrowDown: IDS.indexOf(at) + 1, ArrowUp: IDS.indexOf(at) - 1 + IDS.length }[e.key], k = i !== undefined ? IDS[i % IDS.length] : /^[1-9]$/.test(e.key) ? IDS[e.key - 1] : null;
    if (k) choose(k);
    return !!k;
  } };
  draw();
  undress();
  const old = ses && OLD[ses.mode];
  show(old && h('div', { class: 'panel stay' }, h('span', null, `还有一轮“${old}”没做完。`), h('button', { class: 'btn', onclick: act(render) }, '接着做')), h('section', { class: 'panel lobby', 'aria-label': '开始学习' }, list, side), sum && summary(sum));
  scrollTo(0, 0);
}
const undress = () => { document.body.classList.remove('drilling'); setStage(null); };

const PIC = {
  star: 'm12 3.4 2.6 5.4 5.9.8-4.3 4.1 1 5.9-5.2-2.8-5.2 2.8 1-5.9-4.3-4.1 5.9-.8z', tune: 'M4 7.5h8M18 7.5h2M4 16.5h2M12 16.5h8M12 7.5a3 3 0 1 0 6 0 3 3 0 1 0-6 0M6 16.5a3 3 0 1 0 6 0 3 3 0 1 0-6 0',
  back: 'm14.5 5-7 7 7 7', on: 'm9.5 5 7 7-7 7', detail: 'M5 6h14M5 12h14M5 18h8', exit: 'M14 4H6v16h8M10 12h10M16.5 8.5 20 12l-3.5 3.5',
};
const pic = d => svg('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true' }, svg('path', { d }));
// 只有图标；鼠标移上去或用键盘选中时，下面马上出名称和快捷键
const hint = (title, k) => h('span', { class: 'hint', 'aria-hidden': 'true' }, title.split(/[（：，]/)[0], k && key(k));
const tool = (name, d, title, onclick, props, k) => h('button', { class: 'fx-btn ' + name, 'aria-label': title, onclick, ...props }, pic(d), hint(title, k));

// 音效设置的小窗口。打开后可以接着写，边写边试；点别处收起
let fxOpen = false;
function soundBox() {
  const pop = h('div', { class: 'fx-pop sets', role: 'group', 'aria-label': '音效设置', hidden: !fxOpen });
  const btn = h('button', { class: 'fx-btn', 'aria-label': '音效设置', 'aria-expanded': String(fxOpen), onclick: () => turn(!fxOpen) }, pic(PIC.tune), hint('音效设置'));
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
// 今天的任务和薄弱专练按环节记时间，其余都算练习。mode 是 null 时是开始页
const stageOf = (name, mode = ses.mode) => !mode || ['smart', 'new', 'review', 'repeat', 'pick', 'dictate', 'recall', 'check'].includes(mode) ? name : 'practice';
const track = (rows = ses.track, mode = ses.mode) => h('div', { class: 'track' }, rows.map(p => {
  const name = p.name === 'review' && mode === 'practice' ? '练习' : NAME[p.name];
  return h('div', { class: 'seg-bar' + (p.now ? ' now' : p.done >= 1 ? ' over' : ''), title: `${name}：写对 ${p.ok}，写错 ${p.bad}，共 ${p.of} 个单词` },
    h('div', { class: 'meter', role: 'progressbar', 'aria-label': name, 'aria-valuemin': 0, 'aria-valuemax': 100, 'aria-valuenow': Math.floor(p.done * 100) }, h('i', { style: { width: p.done * 100 + '%' } })),
    h('div', { class: 'seg-text' }, h('span', { class: 'seg-name' }, h('span', null, name), clock(stageOf(p.name, mode), `今天在“${name}”用的时间`)), h('b', { class: 'num' }, `${p.ok} / `, h('span', { class: p.bad > 0 && 'late' }, p.bad), ` / ${p.of}`)));
}));
// 答完马上更新进度，不等按“下一个”
const count = rows => { const el = document.querySelector('#main .track'); if (rows && el) el.replaceWith(track(rows)); };
const star = () => tool('star', PIC.star, '收藏（回车）', favorite, { 'data-key': 'fav', 'aria-pressed': String(!!card.fav) }, '回车');
// 题目前面的标签：复习写第几轮、做什么；其余的只标错词重练
const lapTag = () => { const { step, redo } = ses.item; return ses.round ? h('span', { class: 'tag-lap' }, `第 ${ses.round} 轮 · ${STEP[step]}`) : redo && h('span', { class: 'tag-redo' }, '错词重练'); };
const bar = () => (setStage(stageOf(ses.track.find(p => p.now).name)), h('div', { class: 'flowbar' }, track(), clock('all'), h('div', { class: 'icons' },
  tool('back', PIC.back, '上一个（Ctrl+J）：回看做过的单词，可以改成绩', () => back(), { disabled: true }, 'Ctrl+J'), tool('on', PIC.on, '下一个（Ctrl+K）：还没作答时是跳过，也可以按 Tab', () => ahead(), {}, 'Ctrl+K'),
  star(), soundBox(), tool('detail', PIC.detail, '详情（D）：引申、其余搭配、词族、词源', () => more(), { 'aria-pressed': 'false', disabled: true }, 'D'),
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
// 上一个、下一个能不能点。刚答完的词就在眼前，不算“上一个”
const allowTurn = on => { document.querySelector('#main .fx-btn.on').disabled = !on; document.querySelector('#main .fx-btn.back').disabled = ses.past - (keys.done ? 1 : 0) < 1; };
function lay(ask, ...kids) {
  document.body.classList.add('drilling');
  show(bar(), h('p', { class: 'ask', role: 'status' }, ask), kids);
}

async function render() {
  refreshToday();
  card = null; held = null;
  if (reading) { reading = false; stop(); }
  if (!ses) return lobby();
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
  const next = (await post('known', { word: w.word, on: true })).session;
  // 撤销以后回到刚才那一题；已经不在做题了，就只更新这一页的数字
  knownToast(`${w.word} 标为已掌握，不再安排`, [w.word], () => location.hash !== '#/study' ? refreshToday() : inFlow() ? resume() : open());
  if (next && next.id === ses.id) { accept(next); await render(); } else await onward();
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
  const step = ses.item.step, follow = step === 'follow', lap = ses.round;
  const id = [ses.id, ses.answered, w.word].join(), misses = slipped[id] || (slipped[id] = []);
  const st = studyCard(w, step, { drill: w.drill }), box = st.box;
  const back = follow ? null : studyCard(w, null, { drill: w.drill });     // 提示和答案，叠在同一个位置
  if (back) back.el.classList.add('behind');
  const cover = h('div', { class: 'cover' }, st.el, back && back.el);
  const say = h('p', { class: 'say', role: 'status' }), row = h('div', { class: 'row answers' });
  let busy = false, shown = false, peeked = ses.peeked.length > 0;
  let first = null;                        // 默写第一次没写对时的结果：成绩已经算好，接着改到写对
  let over = false;

  const wr = writer(w.word, st, {
    ghost: follow, live: step !== 'recall', misses, say: t => { say.textContent = t; }, locked: () => shown || busy || over,
    full: () => { if (follow || first) rightSound(); if (first) setTimeout(reveal, 350); },
  });
  const reveal = () => { if (over || card !== w) return; over = true; wr.stop(); answered(w, first, step, false, cover, lap); };
  const send = act(async blank => {
    if (busy || shown || over) return;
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
      if (blank || r.result.ok) { over = true; wr.stop(); return answered(w, r.result, step, blank, cover, lap); }
      // 默写没写对：只清掉错的字母，继续写到对为止
      first = r.result;
      wr.mend(r.result.letters.filter(x => isLetter(x.c)).map(x => x.ok && x.c));
      say.textContent = '有错。写错的字母已经清掉，接着写到对；成绩按刚才那次算。';
      row.replaceChildren(button('确定', '空格', () => send(false), true), button('看答案', '2', () => send(true)), holding('看提示', peek));
      Object.assign(keys, { three: null, tab: null, done: true });
      allowTurn(false);
      box.focus();
    } finally { busy = false; }
  });

  const peek = follow ? null : on => {
    if (on === shown || busy || over) return;
    shown = on;
    cover.classList.toggle('reveal', on);
    if (on && step !== 'spell' && !peeked && !first) { peeked = true; note(step); }
    if (!on) { if (peeked && !first) say.textContent = '看过提示，这个词算没记住。'; box.focus(); }
  };
  const plays = step === 'dictate' ? prefs.dictation_plays : 1;
  keys = {
    sound: () => speak(w.word, plays),
    space: () => send(false), two: follow ? null : () => send(true), three: known, tab: later, peek, peeking: () => shown,
    other: focusOn(box), ime: () => { say.textContent = '请切换到英文输入法。'; },
  };
  row.append(...[button(follow ? '下一个' : '确定', '空格', () => send(false), true), !follow && button('想不起来', '2', () => send(true)),
    button('已掌握', '3', known), !follow && holding(step === 'spell' ? '看提示' : '看提示，算没记住', peek)].filter(Boolean));
  lay([lapTag(), ASK[step]], cover, say, row);
  allowMore(follow); allowTurn(true);
  if (peeked) say.textContent = '看过提示，这个词算没记住。';
  box.focus();
  if (step === 'dictate') speak(w.word, plays); else if (follow) aloud(w); else if (step === 'spell' && prefs.autoplay) speak(w.word);
}

const next = () => act(render)();

function answered(w, result, step, blank, cover, lap) {
  refreshToday();
  const st = studyCard(w, null, { drill: w.drill, marks: blank ? [] : result.letters });
  cover.style.minHeight = cover.offsetHeight + 'px';
  cover.classList.remove('reveal');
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
  keys = { sound: () => speak(w.word), space: go, back: () => { if (canFix) slip(); }, detail: () => more(w), done: true };
  const main = document.getElementById('main');
  main.querySelector('.ask').replaceWith(h('p', { class: 'ask verdict ' + (good ? 'good' : 'wrong'), role: 'status' }, h('b', null, (good ? '✓ ' : '✗ ') + text),
    !result.ok && !blank && ['　你写的 ', h('del', { lang: 'en' }, result.typed)], !good && h('span', { class: 'muted' }, lap ? '　拼写只为加深印象，不影响复习安排' : '　这一环节做完后再跟写、拼写一遍')));
  main.querySelector('.say').textContent = '';
  main.querySelector('.answers').replaceChildren(button('下一个', '空格', next, true), ...(canFix ? [button('打错了，算我对', '退格', slip)] : []));
  allowMore(true); allowTurn(true);
  if (document.activeElement) document.activeElement.blur();
  aloud(w);
}

/* ---------- 辨义：看单词和搭配，想词性和意思 ---------- */

// 一次一个意思，按键只管现在这一个：空格看答案，先算记得，没想对按 2；想不起来直接按 2。再按空格到下一个意思。
// ↑ ↓ 回到看过的意思，也能改。每次显示答案、换到下一个意思以后，0.3 秒内不接受空格，免得连按带过。
// 都看完就提交。复习下一轮会拼写；其余的有不记得的，照着写一遍单词
function check(w) {
  const ids = ses.senses, picks = {}, n = ids.length, lap = ses.round, tag = lapTag();
  const st = studyCard(w, 'check', { drill: w.drill, ids });
  const say = h('p', { class: 'say', role: 'status' }), row = h('div', { class: 'row answers' });
  let at = 0, top = 0, busy = false, since = performance.now(), copying = false;      // at 是现在这个意思，top 是做到了第几个
  const seen = i => ids[i] in picks;
  const fresh = () => !top && !seen(0);        // 还没看过答案，可以跳过或标为已掌握

  const chip = id => st.chips.find(x => x.dataset.id === id), line = id => st.rows.find(x => x.dataset.id === id);
  function look(v = true) {    // 看答案
    picks[ids[at]] = v;
    since = performance.now();
    if (at === n - 1) { st.open(st.el); st.el.classList.add('all-bare'); allowMore(true); keys.detail = () => more(w); }
    else st.open(line(ids[at]));
    aloud(w, { word: false });
    draw();
  }
  function on() {              // 往下走：到下一个意思，或者提交
    if (at === n - 1) return void send();
    since = performance.now();
    turnTo(at + 1);
  }
  function turnTo(i) {         // 换到第 i 个意思
    at = i; top = Math.max(top, i);
    draw();
    line(ids[at]).scrollIntoView({ block: 'nearest', behavior: 'smooth' });       // 窗口矮时也要看得见
  }
  function pick(e) {
    const to = { ArrowUp: at - 1, ArrowDown: at + 1 }[e.key];
    if (to === undefined || copying || n < 2) return false;
    if (!busy && to >= 0 && to <= top) turnTo(to);
    return true;
  }
  const space = () => { if (busy || copying || performance.now() - since < 300) return; if (seen(at)) on(); else look(); };
  function judge(v) {          // 改刚显示的这个意思；还没看答案就说想不起来，先看答案
    if (busy || copying) return;
    if (!seen(at)) return look(v);
    picks[ids[at]] = v;
    draw();
  }
  function draw() {
    ids.forEach((id, i) => {
      const c = chip(id), told = seen(i), b = c.querySelector('.judge');
      for (const el of [c, line(id)]) { el.classList.toggle('now', i === at && !copying); el.classList.toggle('bare', told); }
      b.classList.toggle('unseen', !(id in picks));
      if (!(id in picks)) return;
      b.className = 'judge ' + (picks[id] ? 'yes' : 'no');
      b.textContent = picks[id] ? '✓' : '✗';
      b.title = copying ? '' : (picks[id] ? '记得' : '不记得') + '，点一下改过来';
      b.setAttribute('aria-label', picks[id] ? '记得' : '不记得');
      b.onclick = () => { if (busy || copying) return; picks[id] = !picks[id]; draw(); };
    });
    if (copying) return;
    const open = seen(at), nth = n > 1 ? `（第 ${at + 1} 个意思，共 ${n} 个）` : '', missed = open && !picks[ids[at]], last = at === n - 1;
    document.querySelector('#main .ask').replaceChildren(...[tag, (open ? missed ? '这个意思不记得' : '词性和意思都想对了吗？没想对按 2' : ASK.check) + nth].filter(Boolean));
    allowTurn(fresh() || open);
    row.replaceChildren(...(open ? [button(last ? '下一个' : '下一个意思', '空格', space, true), missed ? button('改成记得', '1', () => judge(true)) : button('不记得', '2', () => judge(false)),
      top > 0 && h('span', { class: 'muted small' }, key('↑ ↓'), ' 改别的意思')].filter(Boolean)
      : [button('看答案', '空格', space, true), button('想不起来', '2', () => judge(false)), fresh() && button('已掌握', '3', known)].filter(Boolean)));
  }
  const send = act(async () => {
    if (busy) return;
    busy = true;
    try {
      const r = await guard(() => post('answer', { id: ses.id, turn: ses.turn, results: picks, ms: spent() }));
      if (!r) return;
      accept(r.session);
      if (lap || Object.values(picks).every(Boolean)) await render(); else { count(r.track); copy(); }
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
    keys = { sound: () => speak(w.word), space: finish, other: focusOn(box), ime: () => tell('请切换到英文输入法。'), done: true };
    allowTurn(false);
    document.querySelector('#main .ask').textContent = '看着意思，照着写一遍单词';
    row.replaceChildren(button('下一个', '空格', finish, true));
    box.focus();
  }
  const first = f => () => { if (fresh()) f(); };
  keys = { sound: () => speak(w.word), space, one: () => { if (seen(at)) judge(true); }, two: () => judge(false), three: first(known), tab: first(later), pick,
    fwd: () => { if (fresh()) later(); else if (seen(at)) space(); } };
  lay('', st.el, say, row);
  draw();
  if (document.activeElement) document.activeElement.blur();
  if (prefs.autoplay) speak(w.word);
}

/* ---------- 上一个、下一个 ---------- */

// 下一个：还没作答是跳过，看到答案以后和空格一样；回看时往后翻
const ahead = () => { const f = keys && (keys.fwd || keys.tab || (keys.done && !document.querySelector('#main .fx-btn.on').disabled ? keys.space : null)); if (f) f(); };

// 上一个：正在做的题原样放着，写了一半的也在，回来接着做
const back = act(async () => {
  if (!keys || !ses) return;
  if (keys.prev) return keys.prev();
  if (ses.past - (keys.done ? 1 : 0) < 1) return;
  const mine = ses, from = keys;
  await peeking;
  const list = (await get('past', { id: ses.id })).list;
  if (mine !== ses || keys !== from) return;
  const n = list.length - (keys.done ? 1 : 0);
  if (n < 1) return;
  held = { kids: [...document.getElementById('main').childNodes], keys, card, item: JSON.stringify(ses.item), left: performance.now() };
  stop();
  await past(list, n - 1);
});

// 回到正在做的题。改过成绩、连题目都换了的，重新取
function live() {
  const x = held;
  held = null;
  if (!x || !x.keys.done && x.item !== JSON.stringify(ses.item)) return void next();
  began += performance.now() - x.left;
  keys = x.keys; card = x.card;
  show(x.kids);
  count(ses.track);
  const fav = document.querySelector('#main .fx-btn.star');
  if (fav) fav.setAttribute('aria-pressed', String(!!card.fav));
  if (keys.other) keys.other();
}

async function past(list, i, at = 0) {
  const x = list[i], mine = held, n = list.length - (held.keys.done ? 1 : 0), w = await get('word', { w: x.w });
  if (!held || mine !== held || location.hash !== '#/study') return;
  card = w;
  if (held.card.word === w.word) held.card.fav = w.fav;
  const quiz = x.step === 'check', ids = quiz ? Object.keys(x.results) : null;
  const st = studyCard(w, quiz ? 'check' : null, { drill: x.drill, ids, marks: quiz || !x.typed ? [] : [...w.word].map((c, k) => ({ c, ok: !x.marks.includes(k) })) });
  let busy = false;
  const change = act(async results => {
    if (busy) return;
    busy = true;
    try {
      const r = await guard(() => post('revise', { id: ses.id, turn: ses.turn, at: x.at, results }));
      if (!r || !held) return;
      accept(r.session);
      refreshToday();
      const now = (await get('past', { id: ses.id })).list, to = now.findIndex(y => y.at === x.at);
      if (!held) return;
      if (to < 0) return live();
      if (!quiz) toast('已按写对处理');
      await past(now, to, at);
    } finally { busy = false; }
  });
  const go = to => { if (to < 0) return; if (to >= n) live(); else act(past)(list, to); };
  const judge = v => { if (x.results[ids[at]] === v) return; if (v && !x.can.includes(ids[at])) return void toast('看过提示的，不能改成记得'); change({ ...x.results, [ids[at]]: v }); };
  const bad = quiz && ids.filter(id => !x.results[id]).length;
  const verdict = x.step === 'follow' ? '照着写过' : quiz ? bad ? ids.length > 1 ? `${bad} 个意思不记得` : '不记得' : '都记得'
    : x.ok ? '写对了' : x.peeked ? '看过提示，算没记住' : !x.typed ? '没想起来' : x.typed.toLowerCase() === w.word.toLowerCase() ? '中间写错过' : ['写成了 ', h('del', { lang: 'en' }, x.typed)];
  const row = h('div', { class: 'row answers' });
  function draw() {
    if (quiz) ids.forEach((id, k) => {
      const c = st.chips.find(y => y.dataset.id === id), l = st.rows.find(y => y.dataset.id === id), b = c.querySelector('.judge'), v = x.results[id];
      for (const el of [c, l]) { el.classList.add('bare'); el.classList.toggle('now', k === at); }
      b.className = 'judge ' + (v ? 'yes' : 'no'); b.textContent = v ? '✓' : '✗'; b.title = (v ? '记得' : '不记得') + '，点一下改过来';
      b.setAttribute('aria-label', v ? '记得' : '不记得');
      b.onclick = () => { at = k; draw(); judge(!v); };
    });
    row.replaceChildren(...[button(held.keys.done ? '回到刚才的单词' : '回到正在做的题', '空格', live, true),
      quiz && (x.results[ids[at]] ? button('不记得', '2', () => judge(false)) : button('改成记得', '1', () => judge(true))),
      quiz && ids.length > 1 && h('span', { class: 'muted small' }, key('↑ ↓'), ' 改别的意思'),
      !quiz && x.can && button('打错了，算我对', '退格', () => change())].filter(Boolean));
  }
  keys = { space: live, fwd: () => go(i + 1), tab: () => go(i + 1), prev: () => go(i - 1), sound: () => speak(w.word), detail: () => more(w),
    one: quiz ? () => judge(true) : null, two: quiz ? () => judge(false) : null, back: () => { if (!quiz && x.can) change(); },
    pick: e => { const to = { ArrowUp: at - 1, ArrowDown: at + 1 }[e.key]; if (to === undefined || !quiz || ids.length < 2) return false; if (ids[to]) { at = to; draw(); } return true; } };
  draw();
  if (quiz) { st.open(st.el); st.el.classList.add('all-bare'); }
  lay([h('span', { class: 'tag-back' }, `回看：第 ${i + 1} 个，共 ${n} 个`), h('b', { class: x.ok ? 'good' : 'late' }, STEP[x.step] + '：', verdict)], st.el, h('p', { class: 'say' }), row);
  w.drill = x.drill;
  allowMore(true); allowTurn(true);
  document.querySelector('#main .fx-btn.back').disabled = i < 1;
  if (document.activeElement) document.activeElement.blur();
}

/* ---------- 今日速刷 ---------- */

// 看单词想意思，空格看答案，回车收藏。不记得的排到最后，直到都记得。只在这一页里记着，不写进学习记录
async function quick() {
  const queue = await get('flash'), total = queue.length, missed = new Set();
  if (location.hash !== '#/study') return;
  if (!total) { toast('今天还没有学过单词'); return; }
  let shown = false, good = 0;
  const box = h('section', { class: 'panel quick', 'aria-label': '今日速刷' }), say = () => speak(queue[0].word);
  const back = () => { keys = null; stop(); return act(open)(); };
  const next = ok => {
    const x = queue.shift();
    if (ok) good++; else { missed.add(x.word); queue.push(x); }
    if (!queue.length) { toast(`刷完了，一共 ${total} 个` + (missed.size ? `，其中 ${missed.size} 个想了不止一次` : '')); return back(); }
    shown = false; draw();
    if (prefs.autoplay) say();
  };
  function draw() {
    const x = card = queue[0], ipa = [...new Set(x.senses.map(s => s[prefs.accent]).filter(Boolean))];
    const go = shown ? steady(() => next(true)) : () => { shown = true; draw(); };
    keys = { space: go, two: shown ? () => next(false) : null, sound: say, pick: e => { const p = e.key.toLowerCase() === 'p' && !e.ctrlKey && !e.metaKey && !e.altKey; if (p && !e.repeat) say(); return p; } };
    box.replaceChildren(h('div', { class: 'quick-top' }, h('b', null, '今日速刷'), h('span', { class: 'num' }, `已记得 ${good}　不记得 `, h('span', { class: missed.size > 0 && 'late' }, missed.size), `　共 ${total}`), star(), tool('exit', PIC.exit, '退出', back)),
      h('div', { class: 'meter', role: 'progressbar', 'aria-label': '已记得', 'aria-valuemin': 0, 'aria-valuemax': total, 'aria-valuenow': good }, h('i', { style: { width: good / total * 100 + '%' } })),
      h('h2', { lang: 'en' }, x.word), h('button', { class: 'say-it', onclick: say, 'aria-label': '播放发音' }, ipa.map(p => h('span', { class: 'ipa' }, `/${p}/`)), ' ♪', key('P')),
      h('div', { class: 'quick-ans', role: 'status' }, shown && x.senses.map((s, i) => h('div', { style: { '--c': `var(--c${i % 5 + 1})` } }, h('b', null, h('i', { lang: 'en' }, s.pos), ' ' + s.zh), s.coll.map(c => h('p', null, phraseOf(c), h('span', { class: 'muted' }, '　' + c.zh)))))),
      h('div', { class: 'quick-do' }, shown ? [button('记得', '空格', () => next(true), true), button('不记得', '2', () => next(false))] : button('看意思', '空格', go, true)));
  }
  document.body.classList.add('drilling');
  setStage('practice');
  draw();
  show(box);
  if (document.activeElement) document.activeElement.blur();
  scrollTo(0, 0);
  if (prefs.autoplay) say();
}

/* ---------- 今日总结 ---------- */

const PARTS = { new: '新词', review: '复习', pick: '自选', weak: '薄弱专练', phone: '手机刷词', practice: '练习', redo: '错词重练' };
const lasted = ms => { const s = Math.round(ms / 1000); return s < 60 ? `${s} 秒` : `${Math.floor(s / 60)} 分${s % 60 ? ` ${s % 60} 秒` : ''}`; };
// 每个阶段一行：几个单词，几个一次做对，写错几个字母，用了多久
const scores = rows => h('div', { class: 'scroll' }, h('table', { class: 'grid scores' },
  h('thead', null, h('tr', null, ['阶段', '单词', '一次对', '有错', '正确率', '写错字母', '作答用时'].map(x => h('th', { scope: 'col' }, x)))),
  h('tbody', null, rows.map(r => h('tr', null, h('th', { scope: 'row' }, PARTS[r.part] + ' · ' + STEP[r.step]), [r.n, r.ok, h('span', { class: r.n > r.ok && 'late' }, r.n - r.ok), Math.round(r.ok / r.n * 100) + '%', r.step === 'check' ? '—' : r.letters, lasted(r.ms)].map(x => h('td', { class: 'num keep' }, x)))))));

const wrapped = t => (t.stages.length ? [`新词 ${t.new} 个`, t.relearned > 0 && `重学 ${t.relearned} 个`, `复习 ${t.reviewed} 个`, `用时 ${lasted(t.ms)}`].filter(Boolean).join('，') + '。' : '今天没有要学的单词。') + (t.all ? '词库里的单词都学过一遍了，之后按排期复习。' : '');

function summary(t) {
  const bad = t.words;
  if (!t.stages.length) return null;
  const redo = act(async () => begin((await post('practice', { words: bad.map(x => x.word) })).session));
  const row = x => {
    const fav = h('button', { class: 'text', 'aria-pressed': String(x.fav), onclick: act(async () => { await post('favorite', { word: x.word, on: !x.fav }); x.fav = !x.fav; fav.textContent = x.fav ? '★ 已收藏' : '☆ 收藏'; }) }, x.fav ? '★ 已收藏' : '☆ 收藏');
    return h('tr', null, h('th', { scope: 'row' }, marked(x.word, x.letters)), h('td', null, h('span', { class: 'muted' }, x.pos), ' ' + x.zh), h('td', { class: 'keep' }, x.steps.map(s => STEP[s]).join('、')),
      h('td', null, slipText(x.letters) || h('span', { class: 'muted' }, '想不起来或看过提示')), h('td', { class: 'keep' }, fav));
  };
  const laps = Object.entries({ ...NAME, phone: '手机刷词', practice: '练习' }).filter(([k]) => (t.spent || {})[k] > 0);
  return h('section', { class: 'panel done' }, h('div', { class: 'row between' }, h('h2', null, '今日总结'), h('a', { class: 'btn', href: '#/progress' }, '看单词情况')),
    h('div', { class: 'sum-cols' }, h('div', null, laps.length > 0 && [h('h3', null, '各环节用时'), h('div', { class: 'laps' }, laps.map(([k, name]) => h('div', null, h('b', { class: 'num' }, lasted(t.spent[k])), h('span', null, name))))],
      h('h3', null, '各阶段'), scores(t.stages)),
    bad.length > 0 && h('div', null, h('div', { class: 'row between' }, h('h3', null, '有错的单词', h('span', { class: 'num muted' }, ' ' + bad.length)), h('button', { class: 'btn', onclick: redo }, bad.length > 7 ? '重练其中 7 个错词' : '重练错词')), h('div', { class: 'scroll' }, h('table', { class: 'grid slipped' },
      h('thead', null, h('tr', null, ['单词', '意思', '错在', '写错的字母', ''].map(x => h('th', { scope: 'col' }, x)))), h('tbody', null, bad.map(row)))))));
}

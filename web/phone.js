// 手机页面：刷单词、看单词、查单词库。全部点按，没有拼写。
import { h, add, show, get as fetchOf, post as sendTo, toast, act, dot, endless, spell, LEVEL } from './dom.js';
import { play, stop, prefs } from './sound.js';
import { alsoOf, phraseOf } from './word.js';

const KIND = { prefix: '前缀', root: '词根', base: '基词', suffix: '后缀' };
const SCOPE = {
  due: ['到期复习', '上次学的和今天到期的意思。选了不记得的，今天在电脑上还要拼写、再考一次。'],
  preview: ['新词预习', '今天要学的新词，先混个眼熟。电脑上照常从新学开始。'],
  today: ['今天学过', '今天学过和复习过的单词。不影响复习安排。'],
  wrong: ['错词', '近 30 天写错的单词和忘了的意思。不影响复习安排。'],
  favs: ['收藏', '收藏的单词。不影响复习安排。'],
};
const EMPTY = { due: '今天没有要复习的了', preview: '今天的新词都学过了', today: '今天还没有学', wrong: '没有错词', favs: '还没有收藏' };
const $tabs = document.getElementById('tabs');

// 登录过期就回到登录页；连不上时说手机该检查什么
const call = f => async (...a) => {
  try { return await f(...a); } catch (e) {
    if (e.status === 401) { location.reload(); return new Promise(() => {}); }
    if (e.status === 0) e.message = '连不上电脑。请确认电脑上的程序开着，手机和电脑在同一 Wi-Fi。';
    throw e;
  }
};
const get = call(fetchOf), post = call(sendTo);

async function speak(text) {
  const r = await play(text);
  if (r === 'none') toast('暂无发音');
  if (r === 'blocked') toast('点喇叭播放发音');
}
const NS = 'http://www.w3.org/2000/svg';
const horn = text => {
  const s = document.createElementNS(NS, 'svg'), p = document.createElementNS(NS, 'path');
  s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('aria-hidden', 'true');
  p.setAttribute('d', 'M4 9.5v5h3.5L12 18.5v-13L7.5 9.5zM15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11');
  s.append(p);
  return h('button', { class: 'p-horn', 'aria-label': '播放发音', onclick: e => { e.stopPropagation(); speak(text); } }, s);
};
const wordAt = w => '#/word/' + encodeURIComponent(w);

/* ---------- 共用的显示 ---------- */

function title(w, senses) {
  const by = new Map();
  for (const s of senses) by.set(s[prefs.accent], new Set([...(by.get(s[prefs.accent]) || []), s.pos]));
  return h('div', { class: 'p-title' }, h('h1', { lang: 'en', class: w.word.length > 13 ? 'long' : null }, w.word),
    h('div', { class: 'p-says' }, h('div', null, [...by].map(([ipa, pos]) => h('span', { class: 'ipa' }, by.size > 1 && h('i', null, [...pos].join(' ') + ' '), `/${ipa}/`))), horn(w.word)));
}
const pieces = (w, link) => w.whole ? h('p', { class: 'p-whole muted' }, '整词') : h('div', { class: 'p-parts' }, w.parts.map(p =>
  h(link ? 'a' : 'div', { class: 'p-part', href: link ? '#/part/' + encodeURIComponent(p.part) : null }, h('b', { lang: 'en' }, p.form), h('span', null, p.meaning), h('small', null, KIND[p.kind] + (link ? ` · ${p.words} 词` : '')))));
const phrases = (s, first) => {
  const list = first > 0 ? [s.coll[first], ...s.coll.filter((_, i) => i !== first)] : s.coll;
  return list.length > 0 && h('ul', { class: 'p-coll' }, list.map(c => h('li', null, phraseOf(c), h('span', null, c.zh))));
};
const near = (name, xs, link = true) => xs.length > 0 && h('div', { class: 'p-near' }, h('b', null, name), h('div', null, xs.map(x => h('span', null,
  x.known && link ? h('a', { href: wordAt(x.w), lang: 'en' }, x.w) : h('span', { lang: 'en' }, x.w), h('span', { class: 'muted' }, ` ${x.pos} ${x.zh}`)))));
const sense = (s, { first, link } = {}) => h('section', { class: 'p-sense' + (s.core ? '' : ' extra') }, h('h2', null, h('i', null, s.pos), ' ' + s.zh),
  s.derive && h('p', { class: 'muted small' }, s.derive), phrases(s, first), near('近义', s.syn, link), near('反义', s.ant, link),
  s.forms.length > 0 && h('div', { class: 'p-near' }, h('b', null, '变形'), h('div', { lang: 'en' }, s.forms.join('，'))));
const also = (w, link) => w.also && h('section', { class: 'p-sense p-also' }, h('div', { class: 'p-near' }, h('b', null, '也是'), h('div', null,
  alsoOf(w, x => link ? h('a', { href: wordAt(x), lang: 'en' }, x) : h('b', { lang: 'en' }, x)))));
function star(w, cls) {
  const text = () => w.fav ? '★ 已收藏' : '☆ 收藏';
  const b = h('button', { class: cls, 'aria-pressed': String(!!w.fav), onclick: act(async e => {
    e.stopPropagation();
    await post('favorite', { word: w.word, on: !w.fav });
    w.fav = !w.fav; b.textContent = text(); b.setAttribute('aria-pressed', String(w.fav));
    if (all) all = null;                          // 单词库下次重新取
  }) }, text());
  return b;
}

/* ---------- 刷单词 ---------- */

/* 手上这一次：cards 是这一遍的卡片，at 刷到第几张，missed 是这一遍不记得的，again 是第几遍重看。
   存在手机上，锁屏或关掉页面后能接着刷。复习安排只按第一次的结果算，由电脑判断 */
const KEY = 'words-brush';
let run = null, card = null;
try { run = JSON.parse(localStorage.getItem(KEY)); } catch { /* 坏了就当没有 */ }
if (run && !(Array.isArray(run.cards) && SCOPE[run.scope])) run = null;
const keep = () => { try { if (run) localStorage.setItem(KEY, JSON.stringify(run)); else localStorage.removeItem(KEY); } catch { /* 存不下就只在这次有效 */ } };
const going = () => run && run.at < run.cards.length;

async function brush(live) {
  const d = await get('phone');
  if (!live()) return;
  if (run && (run.day !== d.day || !going())) { run = null; keep(); }
  const begin = act(async scope => {
    const r = await post('deck', { scope });
    if (!r.cards.length) { toast(EMPTY[scope]); return brush(live); }
    run = { scope, day: d.day, cards: r.cards, at: 0, open: false, missed: [], again: 0, total: r.cards.length, bad: [], left: r.left };
    keep();
    location.hash = '#/brush/run';
  });
  show(h('h1', { class: 'p-h1' }, '刷单词'),
    run && h('a', { class: 'btn main p-wide', href: '#/brush/run' }, `接着刷：${SCOPE[run.scope][0]} ${run.at + 1} / ${run.cards.length}`),
    h('div', { class: 'p-scopes' }, Object.entries(SCOPE).map(([k, [name, note]]) => {
      const [words, senses] = d.count[k];
      return h('button', { class: 'panel p-scope', disabled: !words, onclick: () => begin(k) },
        h('span', null, h('b', null, name), h('small', null, words ? note : EMPTY[k])), h('span', { class: 'p-n num' }, k === 'due' ? senses : words, h('small', null, k === 'due' ? '个意思' : '个单词')));
    })),
    h('p', { class: 'muted small p-foot' }, `今天在手机上刷了 ${spell(d.ms)}，今日共学习 ${spell(d.today_ms)}。`, Object.values(d.count).some(c => c[0] > d.batch) && `一次最多 ${d.batch} 个单词，刷完可以接着刷。`));
}

function runPage() {
  if (!run) { location.replace('#/brush'); return; }
  if (!going()) return finish();
  card = run.cards[run.at];
  const c = card, one = c.senses[0], preview = run.scope === 'preview', open = run.open || preview;
  const coll = one.drill === null ? null : one.coll[one.drill];
  const flip = () => { if (run.open) return; run.open = true; keep(); runPage(); };
  const head = h('header', { class: 'p-bar' }, h('a', { href: '#/brush', 'aria-label': '退出，回到刷单词' }, '‹ ' + (run.again ? '不记得的' : SCOPE[run.scope][0])), h('span', { class: 'num' }, `${run.at + 1} / ${run.cards.length}`),
    h('div', { class: 'p-meter' }, h('i', { style: { width: (run.at + (open ? 1 : 0)) / run.cards.length * 100 + '%' } })));
  const nth = c.nth[1] > 1 && h('p', { class: 'muted small p-nth' }, `第 ${c.nth[0]} 个意思，共 ${c.nth[1]} 个`);
  const face = open
    ? h('article', { class: 'panel p-card' }, title(c, c.senses), pieces(c), !preview && nth, c.senses.map(s => sense(s, { first: s.drill, link: false })), also(c, false),
      h('div', { class: 'p-more' }, star(c, 'btn'), h('a', { class: 'btn', href: wordAt(c.word) }, '详情')))
    : h('article', { class: 'panel p-card front', onclick: flip }, title(c, c.senses), coll && h('p', { class: 'p-ask' }, phraseOf(coll)), nth, h('p', { class: 'muted' }, '想词性和意思'));
  const foot = h('div', { class: 'p-acts' }, preview
    ? [h('button', { class: 'btn', disabled: !run.at, onclick: () => step(-1) }, '上一个'), h('button', { class: 'btn main', onclick: () => step(1) }, run.at + 1 < run.cards.length ? '下一个' : '看完了')]
    : open ? [h('button', { class: 'btn miss', onclick: () => tell(false) }, '不记得'), h('button', { class: 'btn main', onclick: () => tell(true) }, '记得')]
      : h('button', { class: 'btn main', onclick: flip }, '看答案'));
  show(head, face, foot);
  scrollTo(0, 0);
}

let busy = false, since = 0;
const voice = () => { since = performance.now(); if (going() && prefs.autoplay) speak(run.cards[run.at].word); };
function step(n) { run.at = Math.max(0, run.at + n); run.open = false; keep(); runPage(); voice(); }
const tell = act(async ok => {
  if (busy) return;
  busy = true;
  const mine = run, c = run.cards[run.at];
  try {
    if (run.scope === 'due' && !run.again) await post('remember', { id: c.id, ok, ms: Math.round(performance.now() - since) });
    if (run !== mine) return;
    if (!ok) { run.missed.push(c); if (!run.again) run.bad.push(c); }
    if (run.at + 1 === run.cards.length && run.missed.length) {         // 这一遍完了，不记得的再来，直到都记得
      Object.assign(run, { cards: run.missed, missed: [], at: -1, again: run.again + 1 });
    }
    if (location.hash !== '#/brush/run') { run.at++; run.open = false; keep(); return; }
    step(1);
  } finally { busy = false; }
});

function finish() {
  const r = run, preview = r.scope === 'preview', n = r.bad.length;
  stop();
  const redo = () => { run = { ...r, cards: r.bad, at: 0, open: false, missed: [], again: 1, total: n, left: 0 }; keep(); runPage(); voice(); };
  const more = act(async () => {
    const d = await post('deck', { scope: r.scope });
    if (!d.cards.length) return toast(EMPTY[r.scope]);
    run = { ...r, cards: d.cards, at: 0, open: false, missed: [], again: 0, total: d.cards.length, bad: [], left: d.left }; keep(); runPage(); voice();
  });
  show(h('section', { class: 'panel p-done' }, h('h1', null, preview ? '看完了' : '刷完了'),
    h('p', null, preview ? `看了 ${r.total} 个新词。到电脑上从新学开始。` : r.scope === 'due' || r.bad.length ? `刷了 ${r.total} 个意思，${n ? `${n} 个不记得` : '都记得'}。` : `刷了 ${r.total} 个意思，都记得。`),
    r.scope === 'due' && n > 0 && h('p', { class: 'muted' }, '不记得的单词，今天在电脑上还要拼写、再考一次。'),
    n > 0 && h('ul', { class: 'p-list' }, r.bad.map(c => h('li', null, h('a', { href: wordAt(c.word) }, h('b', { lang: 'en' }, c.word), h('span', null, c.senses[0].pos + ' ' + c.senses[0].zh))))),
    n > 0 && h('button', { class: 'btn main p-wide', onclick: redo }, '再刷一遍不记得的'),
    r.left > 0 && !preview && h('button', { class: 'btn p-wide', onclick: more }, `再刷一批（还有 ${r.left} 个单词）`),
    h('a', { class: 'btn p-wide', href: '#/brush' }, '返回')));
  scrollTo(0, 0);
}

/* 时长：正在刷、屏幕亮着才计；一分钟没有点按就不计。每 10 秒存一次 */
let touched = performance.now(), saved = 0, at = performance.now();
addEventListener('pointerdown', () => { touched = performance.now(); }, true);
addEventListener('scroll', () => { touched = performance.now(); }, { passive: true });
function tick() {
  const now = performance.now(), on = location.hash === '#/brush/run' && going() && document.visibilityState === 'visible' && now - touched < 60000;
  if (on) saved += Math.min(now - at, 3000);
  at = now;
  if (saved >= 10000 || !on && saved > 0) store();
}
function store() {
  const ms = Math.round(saved);
  saved = 0;
  sendTo('time', { ms }, true).catch(() => { saved += ms; });
}
setInterval(tick, 1000);
document.addEventListener('visibilitychange', () => { tick(); if (document.visibilityState === 'hidden') stop(); });

/* ---------- 单词 ---------- */

const LAST = 'words-last';
let from = null;                 // 从单词库点进来时，上一个、下一个按列表的顺序走

async function wordPage(live, name) {
  if (!name) name = localStorage.getItem(LAST) || (await get('phone')).first;
  let w;
  try { w = await get('word', { w: name }); } catch (e) {
    if (e.status !== 404 || name !== localStorage.getItem(LAST)) throw e;
    localStorage.removeItem(LAST);               // 词库换过，上次看的单词没有了
    w = await get('word', { w: (await get('phone')).first });
  }
  if (!live()) return;
  try { localStorage.setItem(LAST, w.word); } catch { /* 存不下就不记 */ }
  if (from && !from.includes(w.word)) from = null;
  const i = from ? from.indexOf(w.word) : -1, prev = from ? from[i - 1] : w.prev, next = from ? from[i + 1] : w.next;
  const turn = (to, text) => h('button', { class: 'btn', disabled: !to, onclick: () => { location.replace(wordAt(to)); if (prefs.autoplay) speak(to); } }, text);
  const fold = (name, ...kids) => kids.flat().some(Boolean) && h('details', { class: 'panel p-fold' }, h('summary', null, name), kids);
  const some = (name, xs) => xs.length > 0 && [h('h3', null, name), h('ul', { class: 'p-list' }, xs.map(x => h('li', null, line(x.w, `${x.pos} ${x.zh}`, x.known))))];
  show(going() && h('header', { class: 'p-bar' }, h('a', { href: '#/brush/run' }, '‹ 接着刷')),
    h('article', { class: 'panel p-card' }, title(w, w.senses), h('p', { class: 'p-state muted small' }, dot(w.level), LEVEL[w.level][1]), pieces(w, true), w.senses.map(s => sense(s, { link: true })), also(w, true)),
    w.family.length > 0 && h('section', { class: 'panel p-kin' }, h('h3', null, '派生词'), h('ul', { class: 'p-list' }, w.family.map(d => h('li', null, line(d.word, d.senses.map(s => s.pos + ' ' + s.zh).join('；'), d.known, d.level))))),
    fold('词族', some('同根词', w.same), some('易混词', w.confuse)),
    fold('词源', w.notes.map(([k, v]) => [h('h3', null, k), h('p', null, v)])),
    h('div', { class: 'p-acts above' }, turn(prev, '上一个'), star(w, 'btn'), turn(next, '下一个')));
  scrollTo(0, 0);
}
const line = (w, zh, known = true, level) => { const kids = [h('b', { lang: 'en' }, w, level && h('small', { class: 'p-lv', lang: 'zh-CN' }, dot(level), LEVEL[level][1])), h('span', null, zh)]; return known ? h('a', { href: wordAt(w) }, kids) : h('div', null, kids); };

async function partPage(live, id) {
  const p = await get('part', { id });
  if (!live()) return;
  const words = p.words.map(x => x[0]);
  const list = h('ul', { class: 'p-list', onclick: e => { if (e.target.closest('a')) from = words; } });
  show(h('header', { class: 'p-bar' }, h('button', { class: 'text', onclick: () => history.back() }, '‹ 返回'), h('span', { class: 'num' }, `${p.words.length} 个单词`)),
    h('section', { class: 'panel' }, h('h1', { class: 'p-h1', lang: 'en' }, p.main), h('p', null, h('span', { class: 'muted' }, KIND[p.kind] + '：'), p.meanings.join('；')), p.origin && h('p', { class: 'muted small' }, p.origin)),
    h('section', { class: 'panel' }, list, endless(p.words, ([w, zh, level]) => [h('li', null, line(w, zh, true, level))], list)));
  scrollTo(0, 0);
}

/* ---------- 单词库 ---------- */

let all = null, view = { level: '', only: '', letter: '', text: '', n: 0, y: 0 };

async function wordsPage(live) {
  if (!all || Date.now() - all.at > 60000) all = { at: Date.now(), words: (await get('words')).words };
  if (!live()) return;
  const words = all.words, box = h('section', { class: 'panel' }), count = h('span', { class: 'num muted' });
  let wait;
  const draw = keepAt => {
    const text = view.text.trim().toLowerCase();
    let hit = words.filter(([w, zh, level, fav, bad]) => (!view.level || level === view.level) && (!view.only || (view.only === 'fav' ? fav : bad)) && (!view.letter || w[0].toLowerCase() === view.letter)
      && (!text || w.toLowerCase().includes(text) || zh.includes(text)));
    if (view.letter || text) hit.sort((a, b) => (text ? rank(a[0], text) - rank(b[0], text) : 0) || a[0].localeCompare(b[0]));
    count.textContent = ` ${hit.length}`;
    if (!keepAt) { view.n = 0; view.y = 0; }
    const names = hit.map(x => x[0]), list = h('ul', { class: 'p-list', onclick: e => { if (e.target.closest('a')) { from = names; view.y = scrollY; } } });
    box.replaceChildren(list);
    add(box, hit.length ? endless(hit, ([w, zh, level]) => [h('li', null, line(w, zh, true, level))], list, view.n, n => { view.n = n; }) : h('p', { class: 'muted' }, '没有符合的单词。'));
  };
  const chips = (key, options, name) => {
    const row = h('div', { class: 'p-chips', role: 'group', 'aria-label': name });
    const paint = () => row.replaceChildren(...options.map(([v, label]) => h('button', { 'aria-pressed': String(view[key] === v), onclick: () => { const x = row.scrollLeft; view[key] = view[key] === v ? '' : v; paint(); row.scrollLeft = x; draw(); } }, label)));
    paint();
    return row;
  };
  const find = h('input', { type: 'search', value: view.text, placeholder: '查单词或意思', 'aria-label': '查单词或意思', autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false',
    oninput: () => { clearTimeout(wait); wait = setTimeout(() => { view.text = find.value; if (live()) draw(); }, 150); } });
  const y = view.y;
  show(h('h1', { class: 'p-h1' }, '单词库', count), find,
    chips('level', Object.entries(LEVEL).map(([k, [, name]]) => [k, name]), '学习状态'), chips('only', [['fav', '收藏'], ['bad', '错词']], '收藏和错词'),
    chips('letter', [...'abcdefghijklmnopqrstuvwxyz'].map(c => [c, c.toUpperCase()]), '首字母'), box);
  draw(true);
  scrollTo(0, y);
}
const rank = (w, text) => { const x = w.toLowerCase(); return x === text ? 0 : x.startsWith(text) ? 1 : x.includes(text) ? 2 : 3; };

/* ---------- 换页 ---------- */

let turn = 0, ready = null;
const settle = async () => { const d = await get('phone'); Object.assign(prefs, { accent: d.accent, rate: d.rate, autoplay: d.autoplay }); };

async function route() {
  const mine = ++turn, live = () => mine === turn, [, page, arg = ''] = location.hash.split('/');
  const name = decodeURIComponent(arg), running = page === 'brush' && name === 'run';
  tick();
  try {
    await (ready = ready || settle());
    if (!live()) return;
    if (running) { runPage(); if (going() && !run.open) voice(); }
    else if (page === 'word') await wordPage(live, name);
    else if (page === 'part') await partPage(live, name);
    else if (page === 'words') await wordsPage(live);
    else await brush(live);
  } catch (e) {
    ready = null;
    if (!live()) return;
    show(h('section', { class: 'panel p-done' }, h('p', null, e.message || String(e)), h('button', { class: 'btn main p-wide', onclick: route }, '重试')));
  }
  if (!live()) return;
  const done = running && !going();
  document.body.classList.toggle('running', running && !done);
  $tabs.hidden = running && !done;
  for (const a of $tabs.children) if (a.dataset.tab === (page === 'part' ? 'word' : page || 'brush')) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
}
addEventListener('hashchange', route);
route();

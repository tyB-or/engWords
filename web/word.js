// 单词的显示：部件和单词同一行，下面是意思和连线，右边是单词信息。
import { h, svg, act, add, get, post, toast, knownToast, dot, wordLink, key } from './dom.js';
import { play, prefs } from './sound.js';

export const KIND = { prefix: '前缀', root: '词根', base: '基词', suffix: '后缀' };
const COLORS = [1, 2, 3, 4, 5].map(n => `var(--c${n})`);

export async function speak(text, times = 1) {
  const r = await play(text, times);
  if (r === 'none') toast('暂无发音');
  if (r === 'blocked') toast('按 Ctrl+P 播放发音');
  return r;
}

export const speaker = (text, label = '播放发音') =>
  h('button', { class: 'icon', title: label + '（Ctrl+P）', 'aria-label': label, onclick: () => speak(text) },
    svg('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true' }, svg('path', { d: 'M4 9.5v5h3.5L12 18.5v-13L7.5 9.5zM15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11' })));

export const sensesOf = w => {
  let n = 0;
  return w.senses.map(s => ({ ...s, color: s.core ? COLORS[n++] : 'var(--line-2)' }));
};

/* 单词卡片页的卡片，可以拨动部件。学习页用另一张卡片，见 card.js。
   opt.turn “单词”一行的“上一个、下一个”；opt.fresh 判断哪个部件是刚换上的 */
// 一个字母一条下划线，连字符等照原样显示。fill(字母, 第几个字母, 第几个字符) 返回 [显示什么, 样式]
export const isLetter = c => /[\p{L}\p{N}]/u.test(c);
export function cells(word, fill = () => []) {
  let i = 0;
  return [...word].map((c, k) => {
    if (!isLetter(c)) return h('i', { class: 'mark-c' }, c);
    const [text, cls] = fill(c, i++, k);
    return h('i', { class: 'cell' + (cls ? ' ' + cls : '') }, text || '\u00a0');
  });
}

// 写错的字母：marks 是 [第几个字符, 应写什么, 写成什么, 几次]。单词里标红，后面说明写成了什么
export const slips = marks => {
  const m = new Map();
  for (const [i, want, got, n = 1] of marks) { const k = i + '|' + got, x = m.get(k) || { i, want, got, n: 0 }; x.n += n; m.set(k, x); }
  return [...m.values()].sort((a, b) => a.i - b.i || b.n - a.n);
};
export const marked = (word, marks) => { const bad = new Set(marks.map(x => x[0])); return h('span', { class: 'cells mini', lang: 'en' }, cells(word, (c, i, k) => [c, bad.has(k) && 'bad'])); };
export const slipText = marks => slips(marks).map(x => (x.got ? `${x.want} 写成 ${x.got}` : `漏写 ${x.want}`) + (x.n > 1 ? ` ${x.n} 次` : '')).join('，');

// 搭配里的单词：平常加粗；blank 时挖空，留下词尾，写法变了的注明是哪种变形
export function phraseOf(c, blank) {
  const out = [];
  let at = 0;
  for (const [a, b, tail, note] of c.at) {
    out.push(c.en.slice(at, a), blank ? [h('span', { class: 'gap', role: 'img', 'aria-label': '空' }), c.en.slice(tail, b), note && h('small', null, `（${note}）`)] : h('b', null, c.en.slice(a, b)));
    at = b;
  }
  return h('span', { class: 'phr', lang: 'en' }, out, c.en.slice(at));
}

export function stage(w, opt = {}) {
  const slots = w.slots;
  const senses = sensesOf(w);
  const chips = [];
  const grid = h('div', { class: 'stage' + (slots.length ? '' : ' whole') + (slots.length > 3 ? ' many' : ''),
    style: { '--cols': 'max-content '.repeat(slots.length * 2).trim() } });
  const at = (el, row, col) => { el.style.gridRow = row; el.style.gridColumn = col; grid.append(el); return el; };

  // 连线要经过的部件意思：看常考词义用到哪几个，没有能连的就看全部词义
  const nth = (s, slot) => Math.min(s.via[slot.part] || 0, slot.meanings.length - 1);

  slots.forEach((s, i) => {
    const c = i * 2 + 1;
    at(h('div', { class: 'lab' }, KIND[s.kind]), 1, c);
    if (s.part) {
      at(h('div', { class: 'tags' }, s.tags.map(t => h('button', {
        class: 'tag', title: `${s.form} 能搭配的${t.name}`, onclick: () => opt.onTag && opt.onTag(s, t),
      }, t.short, h('b', null, t.count)))), 2, c);
    }
    const cap = cell(s, c, i + 1);
    if (cap && opt.fresh && opt.fresh(s)) cap.classList.add('fresh');
    const eq = i === slots.length - 1;
    at(h('div', { class: 'op' + (eq ? ' eq' : ''), 'aria-hidden': 'true' }, eq ? '=' : '+'), 3, c + 1);
    {
      const list = (s.meanings || []).map((m, k) => h('span', { class: 'chip' + (senses.some(x => x.linked && nth(x, s) === k) ? '' : ' idle') }, h('span', null, s.pos && s.pos[k] && h('i', { class: 'cp' }, s.pos[k]), m)));
      chips.push(s.part ? list : null);
      if (s.part) at(h('div', { class: 'means' }, list), 5, c);
    }
  });

  const last = slots.length * 2 + 1;
  const right = (el, row, cls) => { el.classList.add('last', ...cls); return at(el, row, last); };
  if (opt.tools) right(h('div', { class: 'strip' }, h('div', { class: 'lab left' }, '单词'), opt.turn, opt.tools), '1 / 3', []);
  else right(h('div', { class: 'lab left' }, '单词'), 1, []);
  right(head(), 3, ['main']);
  const items = [];
  right(h('div', { class: 'senses two', 'aria-hidden': 'true' }, h('div', { class: 'heads' }, h('span', null, '词义'), senses.some(s => !s.linked || s.derive) && h('span', { class: 'lead' }, '引申'))), 4, ['heads-row']);
  right(h('div', { class: 'senses two' }, senses.map((s, i) => items[i] = sense(s))), 5, []);

  function cell(s, c, nth1) {
    const under = (...kids) => at(h('div', { class: 'under' }, kids), 4, c);
    const all = s.options;      // 已包含现在这个词
    const here = Math.max(0, all.findIndex(o => o.word === w.word));
    const step = d => () => opt.onGo && opt.onGo(all[(here + d + all.length) % all.length].word, s.kind);
    const spin = (d, sign, name) => all.length > 1 &&
      h('button', { class: 'spin', 'aria-label': `${name}一个${KIND[s.kind]}`, title: `换成 ${all[(here + d + all.length) % all.length].word}（${d > 0 ? '' : 'Shift+'}${nth1}）`, onclick: step(d), 'data-spin': nth1 + (d > 0 ? '+' : '-') }, sign);
    const spins = all.length > 1 && h('div', { class: 'spins' }, spin(-1, '▲', '上'), key('⇧' + nth1), key(nth1), spin(1, '▼', '下'));
    const cap = s.part ? at(h('div', { class: 'key-cap', lang: 'en' }, s.form), 3, c)
      : at(h('div', { class: 'key-cap none' + (s.addable ? '' : ' off') }, s.addable ? '无' : '无' + KIND[s.kind]), 3, c);
    under(spins, s.part ? changed(s) : s.addable > 0 && h('span', { class: 'note' }, `可加 ${s.addable} 个`));
    return cap;
  }

  function changed(s) {
    if (s.note) return h('span', { class: 'note' }, s.note);
    return s.changed && h('span', { class: 'note' }, h('span', { lang: 'en' }, s.main), ' 的变形');
  }

  function head() {
    return h('div', { class: 'word' }, h('div', { class: 'told' }, h('span', { class: 'w', lang: 'en' }, spell()), sounds(w),
      w.kind === 'whole' && h('span', { class: 'mark all' }, '整词'),
      opt.onKin && kin(w).length > 0 && h('button', { class: 'tag', 'data-key': 'd', 'aria-keyshortcuts': 'd', onclick: opt.onKin }, '派生词', h('b', null, kin(w).length), key('D'))), opt.turn && key('P'), speaker(w.word));
  }

  // 只有词根的词（如 cascade）在单词里标出词根
  function spell() {
    const roots = w.parts.filter(p => p.form !== w.word);
    return w.kind === 'split' && w.parts.length === 1 && roots.length ? h('mark', null, w.word) : w.word;
  }

  function sense(s) {
    const row = h('div', { class: 'sense' + (s.core ? '' : ' extra'), 'data-id': s.id, style: { '--c': s.color } },
      h('button', { class: 'sbox', 'aria-pressed': 'false', title: '点击锁定这条连线', onclick: () => lock(s.id) },
        h('span', { class: 'pos' }, s.pos), h('span', { class: 'zh' }, s.zh)),
      h('div', { class: 'why' },
        h('div', { class: 'lead' }, s.linked ? s.derive : h('span', { class: 'mark dash' }, '靠搭配记'),
          w.mixed && s.coll.length > 0 && phrase(s.coll, s[prefs.accent]))));
    row.addEventListener('mouseenter', () => hover(s.id));
    row.addEventListener('mouseleave', () => hover(null));
    return row;
  }

  /* 连线：共用的一段是灰色主干，分开后每个词义一种颜色 */
  const canvas = svg('svg', { class: 'wires', 'aria-hidden': 'true' });
  // 部件写法和某个单词相同：在卡片最下面居中写出那个单词的意思
  const homos = slots.filter(s => s.homo);
  if (homos.length) {
    const note = h('div', { class: 'homos' }, homos.map(s => h('p', null, '单词 ', twinWord(s.homo), '，' + twinSame(s.homo) + '：',
      s.homo.senses.map((x, i) => [i > 0 && ' / ', h('i', null, x.pos), ' ' + x.zh]))));
    at(note, 9, '1 / -1');
  }

  grid.prepend(canvas);
  let locked = null, over = null;
  const listeners = [], lockers = [];
  const active = () => over || locked;
  function hover(id) { over = id; paint(); }
  function lock(id) { locked = locked === id ? null : id; if (locked) lockers.forEach(f => f()); paint(); }
  function paint() {
    const a = active();
    grid.classList.toggle('focus', !!a);
    items.forEach(el => { el.classList.toggle('on', el.dataset.id === a); el.querySelector('.sbox').setAttribute('aria-pressed', String(el.dataset.id === locked)); });
    canvas.querySelectorAll('[data-full]').forEach(p => p.classList.toggle('on', p.dataset.full === a));
    listeners.forEach(f => f(a, locked));
  }

  function draw() {
    canvas.replaceChildren();
    if (!items.length || !grid.isConnected) return;
    const o = grid.getBoundingClientRect();
    canvas.setAttribute('width', o.width); canvas.setAttribute('height', o.height);
    const box = el => { const r = el.getBoundingClientRect(); return { l: r.left - o.left, r: r.right - o.left, y: r.top - o.top + Math.min(20, r.height / 2) }; };   // 连在第一行的高度，文字换行时线仍是平的
    const cols = slots.map((s, i) => ({ s, boxes: (chips[i] || []).map(box) })).filter(c => c.boxes.length);
    if (!cols.length) return;      // 整词和只给词义的题没有部件，不画线
    const ends = items.map(el => { const e = box(el.querySelector('.sbox')); return { x: e.l, y: e.y }; });
    const line = (d, cls, color, extra) => canvas.append(svg('path', { d, class: cls, style: color ? `stroke:${color}` : null, ...extra }));
    const bend = (a, b) => Math.abs(a.y - b.y) < 1 ? `H${b.x}` : `C${(a.x + b.x) / 2} ${a.y} ${(a.x + b.x) / 2} ${b.y} ${b.x} ${b.y}`;
    const pick = (c, s) => c.boxes[nth(s, c.s)];

    const linkedAll = senses.filter(s => s.linked), drawn = linkedAll.length ? linkedAll : senses;   // 不考的词义也画全
    // 部件之间：共用的一段画灰色主干，各走各的才用词义的颜色
    for (let k = 0; k + 1 < cols.length; k++) {
      const used = new Map();
      for (const s of drawn) {
        const a = pick(cols[k], s), b = pick(cols[k + 1], s), key = a.y + '|' + b.y;
        used.set(key, [...(used.get(key) || []), { s, a, b }]);
      }
      for (const list of used.values()) {
        const { a, b, s } = list[0], own = used.size > 1 && list.length === 1;
        line(`M${a.r} ${a.y}${bend({ x: a.r, y: a.y }, { x: b.l, y: b.y })}`, own ? 'twig' : 'trunk', own ? s.color : null);
      }
    }
    // 从最后一个部件到词义：每个意思各走一条主干，到分叉点再按颜色分开，不同意思的线不汇到一起
    const lastCol = cols[cols.length - 1], from = s => pick(lastCol, s).y;
    const fork = Math.max(...lastCol.boxes.map(b => b.r + 8), ends[0].x - 58);
    const last = new Map();
    for (const s of senses) last.set(pick(lastCol, s), [...(last.get(pick(lastCol, s)) || []), s]);
    for (const [st, list] of last) {
      const own = last.size > 1 && list.length === 1;
      line(`M${st.r} ${st.y}H${fork}`, own ? 'twig' + (list[0].linked ? '' : ' loose') : 'trunk', own ? list[0].color : null);
    }
    const order = senses.map((s, i) => i).sort((a, b) => ends[b].y - ends[a].y);
    for (const i of order) line(`M${fork} ${from(senses[i])}${bend({ x: fork, y: from(senses[i]) }, ends[i])}`, 'twig' + (senses[i].linked ? '' : ' loose'), senses[i].color);

    // 选中某个词义时，从头到尾点亮这一条
    senses.forEach((s, i) => {
      let d = '';
      cols.forEach((c, k) => {
        const a = pick(c, s), nx = cols[k + 1] && pick(cols[k + 1], s);
        d += `M${a.r} ${a.y}` + bend({ x: a.r, y: a.y }, nx ? { x: nx.l, y: nx.y } : { x: fork, y: a.y });
      });
      line(d + bend({ x: fork, y: from(s) }, ends[i]), 'full' + (s.linked ? '' : ' loose'), s.color, { 'data-full': s.id });
    });
    paint();
  }
  new ResizeObserver(draw).observe(grid);

  // 一行排不下时，依次：收紧标签，把单词和词义放到部件下面，让标签换行
  const wrap = h('div', { class: 'scroll' }, grid);
  function fit() {
    const css = getComputedStyle(wrap), room = wrap.clientWidth - parseFloat(css.paddingLeft) - parseFloat(css.paddingRight);
    const steps = ['tight', 'stack', 'wrap', 'mini'];
    const narrow = () => { for (const c of steps) if (grid.offsetWidth > room + 1) grid.classList.add(c); };
    grid.classList.remove(...steps);
    if (slots.length) narrow();
    if (whole(26) || !slots.length) return;
    grid.classList.add('tight', 'stack');
    narrow();
    whole(18);
  }
  // 单词不从中间断开：放不下就把字缩小，最小到 least；还放不下返回 false
  function whole(least) {
    const el = grid.querySelector('.main .w');
    if (!el) return true;
    el.style.cssText = '';
    const room = el.parentNode.clientWidth - 1, full = parseFloat(getComputedStyle(el).fontSize);      // 先量宽度，不换行会把卡片撑宽
    el.style.cssText = 'white-space: nowrap';
    const r = document.createRange();
    r.selectNodeContents(el);
    const size = full * Math.min(1, room / r.getBoundingClientRect().width);
    el.style.cssText = size < full ? `font-size: ${Math.max(least, Math.floor(size * 1.96) / 2)}px` : '';
    return size >= least;
  }
  new ResizeObserver(fit).observe(wrap);

  return { el: wrap, items, hover, lock, onFocus: f => listeners.push(f), onLock: f => lockers.push(f), senses };
}

// 音标。读音随词性变化的词，按读音分组，注明词性
function sounds(w) {
  if (!w.mixed) return h('span', { class: 'ipa' }, `/${w.senses[0][prefs.accent]}/`);
  const by = new Map();
  for (const s of w.senses) by.set(s[prefs.accent], new Set([...(by.get(s[prefs.accent]) || []), s.pos]));
  return [...by].map(([ipa, pos]) => h('span', { class: 'ipa' }, h('i', null, [...pos].join(' ')), ` /${ipa}/`));
}

let library = null;
export const setLibrary = words => { library = new Set(words); };
const known = w => library && library.has(w) ? wordLink(w) : h('span', { lang: 'en' }, w);

// 读音随词性变化的词，用搭配区分读音。取不到或标为读错的，换下一条搭配。
function phrase(list, ipa) {
  const box = h('span', { class: 'phrase' });
  const silent = new Set();
  const usable = () => list.filter(x => x.heard !== false && !silent.has(x));
  let c = usable().find(x => x.heard) || usable()[0];
  const mark = ok => act(async () => {
    await post('audio-check', { text: c.en, accent: prefs.accent, ok });
    c.heard = ok;
    if (!ok) { c = usable()[0]; asked = false; }
    draw();
  });
  let asked = false;
  function draw() {
    box.replaceChildren();
    if (!c) {
      const bad = list.filter(x => x.heard === false);
      add(box, [h('span', { class: 'muted' }, bad.length ? '搭配读音有误，不播放' : '暂无发音'),
        bad.length > 0 && h('button', { class: 'text', onclick: () => { bad.forEach(x => { x.heard = null; }); c = bad[0]; draw(); } }, '重新试听')]);
      return;
    }
    add(box, h('button', { class: 'text', title: '播放：' + c.en, onclick: async () => {
      let r = await play(c.en);
      while (r === 'none') { silent.add(c); c = usable()[0]; if (!c) break; r = await play(c.en); }
      if (r === 'ok' && c.heard !== true) asked = true;
      draw();
    } }, c.heard ? '播放 ' : '试听 ', h('span', { lang: 'en' }, c.en)));
    if (asked && c.heard !== true) {
      add(box, h('span', { class: 'heard' }, h('span', { class: 'muted' }, '和 ', h('span', { class: 'ipa' }, `/${ipa}/`), ' 一致吗？'), h('button', { class: 'text', onclick: mark(true) }, '一致'), h('button', { class: 'text', onclick: mark(false) }, '不一致')));
    }
  }
  draw();
  return box;
}

// 部件写法和某个单词相同时，指向那个单词
const twinSame = x => x.near ? '意思相近' : '意思不同';
const twinWord = x => x.word ? wordLink(x.form) : h('span', { lang: 'en' }, x.form);

function twinNotes(w) {
  const en = x => h('b', { lang: 'en' }, x), link = x => wordLink(x), twinIs = x => twinWord(x);
  const rows = w.slots.filter(s => s.homo).map(s => h('div', null, '这里的 ', en(s.form), ` 是${KIND[s.kind]}（${(s.homo.at ? s.homo.at.map(i => s.meanings[i]) : s.meanings).join('、')}）；单词 `, twinIs(s.homo), ` ${twinSame(s.homo)}：${s.homo.senses.map(x => x.pos + ' ' + x.zh).join(' / ')}。`));
  (w.twins || []).forEach(t => rows.push(h('div', null, t.kind === 'base' ? ['作基词时，', en(w.word), ' 有时是'] : [en(w.word), ` 也是${KIND[t.kind]}`, t.main !== w.word && ['（', h('span', { lang: 'en' }, t.main), '）'], '：'],
    t.meanings.join('、') + '，如 ', t.words.map((x, i) => [i ? '、' : '', link(x)]), `，和单词${twinSame(t)}。`)));
  return rows.length > 0 && rows;
}

/* 单词信息：
     右边  词义：每个词义一块，列出搭配、近义、反义、变形，和属于这个词义的派生词；
           其余派生词在最后的表里。在左边选中词义，这里只展开那一块
     左下  词族（同根词、易混词）和词源（起源、背景、分析、同形区分、记忆线索）
   点部件上的数量标签时，右边换成可搭配的部件，关闭后恢复 */
export const kin = w => w.family.filter(d => !d.self);
const SHOWN = 8;

// 派生词表：单词、词性、意思。一个词有几个词性时分行写
function kinTable(rows, label) {
  const one = d => d.senses.map((s, i) => h('tr', { class: [d.self && 'self', i && 'more'].filter(Boolean).join(' ') || null },
    !i && h('th', { scope: 'row', rowspan: d.senses.length }, d.self ? h('b', { lang: 'en', 'aria-current': 'true' }, d.word) : d.known ? wordLink(d.word) : h('span', { lang: 'en', title: '词库里没有，不排进学习' }, d.word)),
    h('td', { class: 'pos' }, s.pos), h('td', null, s.zh),
    !i && h('td', { class: 'st', rowspan: d.senses.length }, d.known && dot(d.level))));
  const at = rows.findIndex(d => d.self);        // 收起时也看得到当前词
  const first = rows.slice(0, SHOWN), rest = rows.slice(SHOWN);
  if (at >= SHOWN) { rest.splice(at - SHOWN, 1); rest.unshift(first.pop()); first.push(rows[at]); }
  const body = h('tbody', null, first.map(one));
  return [h('table', { class: 'kin', 'aria-label': label }, body),
    rest.length > 0 && h('button', { class: 'text', onclick: e => { e.currentTarget.remove(); add(body, rest.map(one)); } }, `显示其余 ${rest.length} 个`)];
}

export function info(w, st) {
  const item = x => h('li', null, known(x.w || x.word), h('span', { class: 'muted' }, ` ${x.pos} ${x.zh}`));
  const words = (xs, n = 20) => {
    const ul = h('ul', { class: 'plain' }, xs.slice(0, n).map(item));
    return [ul, xs.length > n && h('button', { class: 'text', onclick: e => { e.currentTarget.remove(); add(ul, xs.slice(n).map(item)); } }, `显示其余 ${xs.length - n} 个`)];
  };
  const rows = xs => h('dl', { class: 'facts' }, xs.filter(r => r[1]).map(([k, v]) => h('div', null, h('dt', null, k), h('dd', null, v))));
  const some = (xs, f) => xs.length > 0 && f(xs);
  const count = n => h('span', { class: 'num' }, ' ' + n);

  const blocks = st.senses.map(s => h('article', { class: 'about', 'data-id': s.id, style: { '--c': s.core ? s.color : 'var(--ink)' }, onmouseenter: () => st.hover(s.id), onmouseleave: () => st.hover(null) },
    h('button', { class: 'about-head', 'aria-pressed': 'false', title: '只看这个词义，再点一次恢复', onclick: () => st.lock(s.id) }, h('span', { class: 'pos' }, s.pos), ' ' + s.zh),
    rows([
      ['搭配', some(s.coll, xs => h('ul', { class: 'plain' }, xs.map(c => h('li', null, h('span', { lang: 'en' }, c.en), h('span', { class: 'muted' }, ' ' + c.zh)))))],
      ['近义', some(s.syn, words)], ['反义', some(s.ant, words)],
      ['变形', some(s.forms, xs => h('span', { lang: 'en' }, xs.join('，')))],
    ]),
    some(w.family.filter(d => d.sense === s.id), xs => h('div', { class: 'own' }, h('h4', null, '派生词', count(xs.length)), kinTable(xs, `“${s.zh}”的派生词`)))));
  st.onFocus((id, locked) => blocks.forEach(b => {
    b.classList.toggle('on', b.dataset.id === id);
    b.classList.toggle('shut', !!locked && b.dataset.id !== locked);
    b.firstChild.setAttribute('aria-pressed', String(b.dataset.id === locked));
  }));
  const left = w.family.filter(d => !d.sense), split = left.length < w.family.length;
  const shared = left.some(d => !d.self) && h('section', { class: 'shared' }, h('h4', null, split ? '其他派生词' : '派生词', count(left.filter(d => !d.self).length)), kinTable(left, '派生词'));

  const also = w.also && h('section', { class: 'also' }, h('h4', null, '也是'), h('p', null, alsoOf(w)));
  const body = h('div', { class: 'info-body' });
  const title = h('h3', null, '词义');
  const el = h('aside', { class: 'panel info', 'aria-label': '词义和派生词' }, title, body);
  const near = to => { if (to.getBoundingClientRect().top > innerHeight - 160) to.scrollIntoView({ block: 'start', behavior: 'smooth' }); };   // 窄窗口里信息在下面，带过去
  function draw() { title.hidden = false; body.replaceChildren(); add(body, [blocks, also, shared]); body.scrollTop = 0; }
  function lay(node) {
    title.hidden = true;
    body.replaceChildren(node); body.scrollTop = 0;
    node.querySelector('[data-close]').onclick = draw;
    near(el);
  }
  // 点“派生词”标签：滚到第一张派生词表
  function toKin() {
    if (title.hidden) draw();
    const t = body.querySelector('.own, .shared');
    if (!t) return;
    if (body.scrollHeight > body.clientHeight + 1) body.scrollTo({ top: t.getBoundingClientRect().top - body.getBoundingClientRect().top + body.scrollTop - 4, behavior: 'smooth' });
    else near(t);
  }
  st.onLock(() => { if (title.hidden) draw(); });
  draw();

  const group = (name, xs) => xs.length > 0 && h('section', null, h('h4', null, name, count(xs.length)), words(xs, SHOWN));
  const text = [['起源', w.origin], ['背景', w.background], ['单词分析', w.analysis], ['同形区分', twinNotes(w)], ['记忆线索', w.tip]].filter(r => r[1]);
  const below = h('div', { class: 'below' },
    w.same.length + w.confuse.length > 0 && h('section', { class: 'panel', 'aria-label': '词族' }, h('h3', null, '词族'), group('同根词', w.same), group('易混词', w.confuse)),
    h('section', { class: 'panel', 'aria-label': '词源' }, h('h3', null, '词源'), h('dl', { class: 'notes' }, text.map(([k, v]) => h('div', null, h('dt', null, k), h('dd', null, v)))),
      h('p', { class: 'source' }, '来源：' + w.source + (w.status ? '（' + w.status + '）' : ''))));
  return { el, below, toKin, lay };
}

// 左边单词卡片和词族、词源，右边词义和派生词；窄窗口里依次上下排
export const duo = (left, right) => h('div', { class: 'duo' }, h('div', { class: 'left' }, left), right);

// 单词同时是某个动词的变化形式：是哪个动词、什么意思、哪种形式，配一条搭配。只给看，不考
export const alsoOf = ({ also: a }, link = wordLink) => a && [
  h('span', null, link(a.w), ' ', h('i', null, a.pos), ` ${a.zh} 的${a.form}`, a.ipa && [' ', h('span', { class: 'ipa' }, `/${a.ipa}/`)]),
  h('span', null, phraseOf(a.coll), ' ', h('span', { class: 'muted' }, a.coll.zh))];

/* 点数量标签：列出能搭配的部件 */
export async function combos(w, slot, tag) {
  const groups = await get('combos', { w: w.word, part: slot.part, kind: tag.kind });
  const list = (direct, side) => groups.filter(g => g.at === side).map(g => {
    const ws = g.words.filter(x => !x.current && x.direct === direct);
    return ws.length > 0 && h('li', null, h('b', { lang: 'en' }, g.main), h('span', { class: 'muted' }, ' ' + g.meaning + ' → '),
      ws.map((x, i) => [i ? '，' : '', side && h('span', { lang: 'en' }, x.forms.join(' + ') + ' = '), wordLink(x.word), h('span', { class: 'muted' }, ' ' + x.zh)]));
  }).filter(Boolean);
  const block = (title, items) => items.length > 0 && h('div', null, h('h4', null, title), h('ul', null, items));
  const now = groups.find(g => g.words.some(x => x.current));
  const all = [['before', '前面'], ['after', '后面'], ['', '']].flatMap(([side, name]) => {
    const pre = name && [h('span', { lang: 'en' }, slot.form), ` ${name}：`];
    return [block([pre, '直接换'], list(true, side)), block([pre, '需要同时换其他部件'], list(false, side))];
  }).filter(Boolean);
  return h('section', { class: 'combos', 'aria-label': '可搭配的部件' },
    h('div', { class: 'row' }, h('h3', null, h('span', { lang: 'en' }, slot.form), ` 能搭配的${tag.name}`), h('button', { class: 'text push', 'data-close': '' }, '关闭', key('Esc'))),
    now && h('p', { class: 'muted' }, '现在是 ', h('b', { lang: 'en' }, now.main), '，拼成 ', h('span', { lang: 'en' }, w.word)),
    all, !all.length && h('p', null, '词库里没有别的搭配。'));
}

// 上一个、下一个，和前面不动的部件、这一组翻到第几个
// 只有图标和快捷键的按钮，名称在悬停提示里
const ICON = { back: 'M10 3 5 8l5 5', on: 'm6 3 5 5-5 5', star: 'm8 1.8 1.9 3.9 4.3.6-3.1 3 .7 4.3L8 11.6l-3.8 2 .7-4.3-3.1-3 4.3-.6z', tick: 'm3 8.5 3.3 3.3L13 4.8' };
const icon = (pic, k, name, props) => {
  const kids = [svg('svg', { viewBox: '0 0 16 16', 'aria-hidden': 'true' }, svg('path', { d: ICON[pic] })), key(k.toUpperCase())];
  return h('button', { class: 'ico ' + pic, 'data-key': k, 'aria-keyshortcuts': k, 'aria-label': name, title: name, ...props }, pic === 'on' ? kids.reverse() : kids);
};

export function turning(w, back, go) {
  const t = w.turn, prev = back || t.prev, stem = t.stem.join(' + ') || t.topic;
  const one = (to, name, k, pic, dir) => icon(pic, k, to ? `${name}：${to}` : `没有${name}了`, { disabled: !to, onclick: () => go(to, dir) });
  return h('div', { class: 'turn' }, one(prev, '上一个', 'j', 'back', -1),
    h('span', { class: 'spot', title: `${stem}：这一组里的第 ${t.n} 个，共 ${t.of} 个` }, h('b', { lang: t.stem.length ? 'en' : null }, stem), h('span', { class: 'num' }, `${t.n} / ${t.of}`)),
    one(t.next, '下一个', 'k', 'on', 1));
}

// undone：撤销“已掌握”以后调用，这时可能已经换了单词或页面
export function actions(w, reload, undone) {
  const fav = act(async () => { await post('favorite', { word: w.word, on: !w.fav }); await reload(); });
  const knownNow = w.state === 'known';
  const mark = act(async () => {
    await post('known', { word: w.word, on: !knownNow });
    if (knownNow) toast(`${w.word} 已加回来`); else knownToast(`${w.word} 标为已掌握，不再安排`, [w.word], undone);
    await reload();
  });
  return h('div', { class: 'acts' }, dot(w.level),
    icon('star', 's', w.fav ? '取消收藏' : '收藏', { 'aria-pressed': String(!!w.fav), onclick: fav }),
    icon('tick', 'm', knownNow ? '已掌握，点一下加回来学' : '标为已掌握', { 'aria-pressed': String(knownNow), onclick: mark }));
}

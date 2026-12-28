// 单词情况：每个单词一行，看学得怎么样。
import { MAC, h, key, show, get, post, act, toast, wordLink, endless, meanings, dropdown, headMenu, knownToast } from './dom.js';
import { openPeek, peeking, wordAt } from './peek.js';
import { marked, slipText } from './word.js';

const STATE = { new: '未学', learning: '学习中', relearn: '待重学', known: '已掌握' };
const PART = { prefix: '前缀', root: '词根', suffix: '后缀' };
const byWord = (a, b) => a.word.localeCompare(b.word), BIG = 1e9;
const up = f => (a, b) => (f(a) ?? BIG) - (f(b) ?? BIG), down = f => (a, b) => (f(b) ?? -BIG) - (f(a) ?? -BIG);
const rate = r => r.n ? r.ok / r.n : undefined;
// 每一列能怎么筛选：[名称, 条件]；没学过的词没有数据，选了条件就不显示
const has = f => ({ yes: ['有', r => f(r) > 0], no: ['没有', r => r.n > 0 && !f(r)] });
const FILTER = {
  word: ['单词', { split: ['可拆的词', r => r.kind !== 'whole'], whole: ['整词', r => r.kind === 'whole'], fav: ['已收藏', r => r.fav] }],
  state: ['状态', Object.fromEntries(Object.entries(STATE).map(([k, v]) => [k, [v, r => r.state === k]]))],
  due: ['到期', { late: ['已逾期', r => r.due < 0], today: ['今天到期', r => r.due === 0], week: ['7 天内到期', r => r.due <= 7] }],
  last: ['上次学习', { today: ['今天', r => r.ago === 0], week: ['7 天内', r => r.ago < 7], month: ['30 天内', r => r.ago < 30] }],
  d: ['难度', { easy: ['容易（4 以下）', r => r.d < 4], mid: ['中等（4–7）', r => r.d >= 4 && r.d < 7], hard: ['难（7 以上）', r => r.d >= 7] }],
  lapses: ['遗忘', has(r => r.lapses)],
  miss: ['写错字母', has(r => r.miss)],
  rate: ['正确率', { low: ['低于 60%', r => rate(r) < .6], mid: ['60%–90%', r => rate(r) >= .6 && rate(r) < .9], high: ['90% 以上', r => rate(r) >= .9] }],
};
// 排序写在哪一列的表头里：[列, 名称, 比较]
const SORT = {
  alpha: ['word', '按字母', byWord], freq: ['word', '常用的在前', down(r => r.freq)],
  due: ['due', '最早到期的在前', up(r => r.due)], last: ['last', '最近学的在前', up(r => r.ago)], old: ['last', '最久没学的在前', down(r => r.ago)],
  hard: ['d', '最难的在前', down(r => r.d)], lapses: ['lapses', '遗忘最多的在前', down(r => r.lapses)], miss: ['miss', '写错最多的在前', down(r => r.miss)], rate: ['rate', '正确率最低的在前', up(rate)],
};
const CLEAR = Object.fromEntries(Object.keys(FILTER).map(k => [k, '']));
const keep = { part: '', q: '', ...CLEAR, sort: 'last', shown: 0 };      // 返回时保持原样
const basket = new Set();                 // “自选”已经选上的单词：换筛选、看一眼别的页面都还在
let folded = true;                       // 窄屏上，放不下的列收在“筛选”里

const none = () => h('span', { class: 'muted' }, '—');
const when = d => d === undefined || d === null ? none() : d < 0 ? h('b', { class: 'late' }, `逾期 ${-d} 天`) : d === 0 ? h('b', null, '今天') : d + ' 天后';
const date = d => !d ? none() : d.slice(0, 4) === String(new Date().getFullYear()) ? d.slice(5) : d;
const percent = r => r.n ? Math.round(r.ok / r.n * 100) + '%' : none();

// part 是从单词库点过来的部件，例如 prefix:in-；写 pick 是“自选”：点一行就选上，选好了用 study 开始学
export async function progressPage(practice, part = '', live, study) {
  const picking = part === 'pick';
  if (picking) part = '';
  const cut = part.indexOf(':'), kind = part.slice(0, cut), main = part.slice(cut + 1);
  const [data, lib] = await Promise.all([get('progress'), PART[kind] && get('table')]);
  if (!live()) return;
  const found = lib && lib.columns[kind].find(r => r.main === main), only = found && new Set(found.words.map(w => w[0]));
  if ((only ? part : '') !== keep.part) {
    if (only) Object.assign(keep, { q: '' }, CLEAR);     // 点部件过来时，先看它的全部单词
    keep.part = only ? part : ''; keep.shown = 0;
  }
  let all = data.words;
  const chosen = picking ? basket : new Set();
  let list = [], anchor = null, opened = false;
  const body = h('div'), note = h('p', { class: 'muted small count' }), bar = h('div', { class: 'picked' + (picking ? ' choose' : ''), hidden: true, role: 'region', 'aria-label': '选中的单词' });
  const q = h('input', { type: 'search', value: keep.q, placeholder: '搜索单词或意思', 'aria-label': '搜索单词情况', oninput: () => { keep.q = q.value; draw(); } });
  const sums = h('div', { class: 'tabs sums', role: 'group', 'aria-label': '按状态筛选' });
  const size = change => rows(change).length;       // 换成某个条件后有多少个单词，其他条件不变
  const counted = k => Object.entries(FILTER[k][1]).map(([v, [name]]) => [v, name, size({ [k]: v })]);
  const set = (k, v) => { keep[k] = v; draw(); };
  // 选好的条件列在表格上面，点 × 去掉一个。状态看标题旁边的那一排
  const chips = h('div', { class: 'row chips' });
  function filtered() {
    const one = (name, value, off) => h('button', { class: 'chip-x', title: '去掉这个条件', 'aria-label': `去掉条件：${name} ${typeof value === 'string' ? value : ''}`, onclick: off }, h('span', { class: 'muted' }, name), value, h('span', { class: 'x', 'aria-hidden': 'true' }, '×'));
    const set_ = Object.keys(FILTER).filter(k => k !== 'state' && keep[k]).map(k => one(FILTER[k][0], FILTER[k][1][keep[k]][0], () => set(k, '')));
    if (only) set_.unshift(one(PART[kind], h('b', { lang: 'en' }, main), () => location.replace('#/progress')));
    chips.replaceChildren(...set_, ...(set_.length > 1 ? [h('button', { class: 'text', onclick: () => { Object.assign(keep, CLEAR); if (only) location.replace('#/progress'); else draw(); } }, '全部去掉')] : []));
  }
  // 手机上放不下的列：点“筛选”展开，用普通的下拉框
  const fold = h('button', { class: 'btn fold', onclick: () => { folded = !folded; narrow(); } });
  const extra = h('div', { class: 'folded' });
  const NARROW = ['last', 'd', 'lapses', 'miss', 'rate'];
  function narrow() {
    const n = NARROW.filter(k => keep[k]).length;
    fold.textContent = '筛选' + (n ? ' ' + n : ''); fold.setAttribute('aria-expanded', String(!folded));
    extra.hidden = folded;
    if (!folded) extra.replaceChildren(...NARROW.map(k => dropdown(FILTER[k][0], keep[k], () => [['', FILTER[k][0] + '：不限'], ...counted(k)], v => set(k, v))),
      dropdown('排序', keep.sort, () => Object.entries(SORT).map(([k, x]) => [k, x[0] === 'word' ? x[1] + (k === 'alpha' ? '排序' : '') : x[1]]), v => set('sort', v)));
  }
  const tools = h('div', { class: 'row tools' }, chips, fold);

  // 标题右边：当前条件下各状态有多少个单词，点一下只看这个状态
  function tally() {
    const n = { '': 0 };
    for (const r of rows({ state: '' })) { n['']++; n[r.state] = (n[r.state] || 0) + 1; }
    if (!sums.childElementCount) sums.append(...Object.entries({ '': '全部', ...STATE }).map(([k, name]) => h('button', { class: 'tab', 'data-k': k, onclick: () => { keep.state = k; draw(); } }, name, h('b', { class: 'num' }))));
    for (const b of sums.children) { b.setAttribute('aria-pressed', String(b.dataset.k === keep.state)); b.querySelector('b').textContent = n[b.dataset.k] || 0; }
  }

  const tests = f => Object.keys(FILTER).filter(k => f[k]).map(k => FILTER[k][1][f[k]][1]);
  function rows(change) {
    const f = { ...keep, ...change }, s = f.q.trim().toLowerCase(), must = tests(f);
    return all.filter(r => (!only || only.has(r.word)) && (!s || r.word.includes(s) || r.senses.some(x => x[1].includes(s))) && must.every(ok => ok(r)));
  }

  const again = async () => { all = (await get('progress')).words; if (live()) draw(true); };

  /* ---------- 多选 ---------- */
  const tick = r => { const b = body.querySelector(`tr[data-w="${CSS.escape(r.word)}"]`); if (b) { b.classList.toggle('on', chosen.has(r.word)); b.querySelector('input').checked = chosen.has(r.word); } };
  function choose(r, on, range) {
    const from = list.indexOf(anchor), to = list.indexOf(r);
    const part = range && from >= 0 ? list.slice(Math.min(from, to), Math.max(from, to) + 1) : [r];
    for (const x of part) { if (on) chosen.add(x.word); else chosen.delete(x.word); tick(x); }
    anchor = r;
    picked();
  }
  function picked() {
    const words = list.filter(r => chosen.has(r.word)), box = body.querySelector('thead input');
    if (box) { box.checked = words.length > 0 && words.length === list.length; box.indeterminate = words.length > 0 && words.length < list.length; }
    if (picking) return basketBar();
    bar.hidden = !words.length;
    if (!words.length) return;
    const names = words.map(r => r.word), known = words.every(r => r.state === 'known'), fav = words.every(r => r.fav);
    const send = (path, on, text) => act(async () => { await post(path, { words: names, on }); if (path === 'known' && on) knownToast(text, names, again); else toast(text); chosen.clear(); await again(); });
    const mark = h('button', { class: 'btn', onclick: known ? send('known', false, `${names.length} 个单词已取消掌握`) : e => {
      if (names.length > 20 && !e.currentTarget.dataset.sure) { e.currentTarget.dataset.sure = 1; e.currentTarget.textContent = `确定，${names.length} 个都不再安排学习`; return; }
      send('known', true, `${names.length} 个单词标为已掌握`)();
    } }, known ? '取消掌握' : '标为已掌握');
    bar.replaceChildren(h('span', null, '已选 ', h('b', { class: 'num' }, names.length), ' 个'), h('button', { class: 'btn main', title: '每次最多练 7 个，先练最久没练的；不影响复习排期', onclick: () => practice(names) }, names.length > 7 ? '练其中 7 个' : '只练这些'),
      h('button', { class: 'btn', onclick: send('favorite', !fav, `${names.length} 个单词${fav ? '已取消收藏' : '已收藏'}`) }, fav ? '取消收藏' : '收藏'), mark,
      h('button', { class: 'text', onclick: () => { chosen.clear(); list.forEach(tick); picked(); } }, '取消选择'));
  }

  // 自选：没学过、待重学、标为已掌握的按新词学，其余是复习
  function basketBar() {
    const rows = all.filter(r => basket.has(r.word)), n = rows.length, fresh = rows.filter(r => r.off || r.state === 'new' || r.state === 'relearn').length;
    const start = act(async e => {
      const b = e.currentTarget;
      if (n > 200 && !b.dataset.sure) { b.dataset.sure = 1; b.replaceChildren(`确定，学这 ${n} 个`, key('回车')); return; }
      b.disabled = true;
      try { await study(rows.map(r => r.word)); basket.clear(); } finally { b.disabled = false; }
    });
    bar.hidden = false;
    bar.replaceChildren(...[n ? h('span', null, '已选 ', h('b', { class: 'num' }, n), ' 个：', [fresh && `新词 ${fresh}`, n > fresh && `复习 ${n - fresh}`].filter(Boolean).join('，')) : h('span', { class: 'muted' }, '点一行选上，再点一次去掉'),
      h('button', { class: 'btn main', disabled: !n, onclick: start }, '开始学习', key('回车')),
      n > 0 && h('button', { class: 'btn', onclick: () => { basket.clear(); list.forEach(tick); picked(); } }, '清空'),
      h('button', { class: 'text', onclick: () => { basket.clear(); location.hash = '#/study'; } }, '取消')].filter(Boolean));
  }

  /* ---------- 表格 ---------- */
  async function detail(r, tr, arrow) {
    const next = tr.nextElementSibling;
    if (next && next.classList.contains('sub')) { next.remove(); arrow.setAttribute('aria-expanded', 'false'); return; }
    if (arrow.disabled) return;
    arrow.disabled = true;
    try {
      const { items, write } = await get('records', { w: r.word });
      const facts = h('p', { class: 'record num' }, '上次学习 ', date(r.last), '　正确率 ', percent(r), r.n ? `（${r.ok} / ${r.n}）` : '');
      tr.after(h('tr', { class: 'sub' }, h('td'), h('td', { colspan: 10 }, facts, write.length > 0 && h('table', { class: 'grid items slips' }, h('tbody', null, write.map(x => h('tr', null,
        h('th', { scope: 'row' }, x.step === 'dictate' ? '听写' : '默写'), h('td', { class: 'num keep' }, `${x.n} 次，错 ${x.wrong} 次`), h('td', { class: 'keep' }, x.letters.length > 0 && marked(r.word, x.letters)), h('td', null, slipText(x.letters)))))),
         items.length ? h('table', { class: 'grid items' },
        h('thead', null, h('tr', null, ['项目', '到期', '间隔', '难度', '答过', '遗忘'].map(x => h('th', { scope: 'col' }, x)))),
        h('tbody', null, items.map(i => h('tr', null, h('th', { scope: 'row' }, i.name), [when(i.due), i.d === null ? '—' : i.ivl + ' 天', i.d === null ? '—' : i.d.toFixed(1), i.reps + ' 次', i.lapses + ' 次'].map(x => h('td', { class: 'num keep' }, x))))))
        : h('span', { class: 'muted' }, r.state === 'known' ? '筛词时或手动标为已掌握，没有复习记录。' : '还没有复习记录，学完一组后才有。'))));
      arrow.setAttribute('aria-expanded', 'true');
    } finally { arrow.disabled = false; }
  }
  // 点一行，右边看这个单词。上一个、下一个按表格里的顺序走
  let place = 0;
  const line = w => body.querySelector(`tr[data-w="${CSS.escape(w)}"]`);
  const page = {
    step: dir => { const i = list.findIndex(r => r.word === peeking()), to = list[i >= 0 ? i + dir : dir < 0 ? place - 1 : place]; return to ? to.word : null; },       // 改了状态、不在表格里了，就从原来的位置接着走
    mark: w => {
      body.querySelectorAll('.peeking').forEach(x => x.classList.remove('peeking'));
      const i = list.findIndex(r => r.word === w), tr = w && line(w);
      if (i >= 0) place = i;
      if (tr) { tr.classList.add('peeking'); tr.scrollIntoView({ block: 'nearest' }); }
    },
    changed: again,
  };
  const look = r => openPeek(r.word, page);
  function row(r) {
    const box = h('input', { type: 'checkbox', 'aria-label': '选中 ' + r.word, checked: chosen.has(r.word), onclick: e => { e.stopPropagation(); choose(r, e.currentTarget.checked, e.shiftKey); } });
    const arrow = h('button', { class: 'arrow', 'aria-label': r.word + ' 的各项记录', 'aria-expanded': 'false', onclick: act(async e => { e.stopPropagation(); await detail(r, tr, arrow); }) });
    const num = (c, v) => h('td', { class: 'num keep ' + c }, v === undefined ? none() : v);
    const tr = h('tr', { class: 'one' + (chosen.has(r.word) ? ' on' : '') + (peeking() === r.word ? ' peeking' : ''), 'data-w': r.word, onmousedown: e => { if (e.shiftKey) e.preventDefault(); }, onclick: act(async e => {
      if (picking) { e.preventDefault(); if (!String(getSelection())) choose(r, !chosen.has(r.word), e.shiftKey); return; }
      if (wordAt(e)) return void await look(r);
      if (e.target.closest('a')) return;
      if (e.shiftKey || e.metaKey || e.ctrlKey) return choose(r, e.shiftKey || !chosen.has(r.word), e.shiftKey);
      if (e.target.closest('.ck')) return choose(r, !chosen.has(r.word));
      if (String(getSelection())) return;       // 正在选文字
      await look(r);
    }) }, h('td', { class: 'ck' }, box), h('th', { scope: 'row' }, wordLink(r.word), r.fav && h('span', { class: 'fav', title: '已收藏', 'aria-label': '已收藏' }, '★')), h('td', { class: 'zh' }, meanings(r.senses)),
    h('td', null, h('span', { class: 'pill ' + r.state }, STATE[r.state])), num('', when(r.due)), num('m', date(r.last)), num('m', r.d === undefined ? undefined : r.d.toFixed(1)), num('m', r.lapses), num('m', r.miss), num('m', percent(r)), h('td', { class: 'ar' }, arrow));
    return [tr];
  }

  function draw(same) {
    if (opened && !same) keep.shown = 0;      // 换了条件，从头显示
    opened = true;
    list = rows().sort(SORT[keep.sort][2]);
    tally();
    filtered();
    narrow();
    if (!picking) for (const w of [...chosen]) if (!list.some(r => r.word === w)) chosen.delete(w);     // 只操作看得到的词
    note.textContent = picking ? '按住 Shift 点，可以选上中间的一段 · 点 ⌄ 看各项记录' : list.length ? `Shift / ${MAC ? '⌘' : 'Ctrl'} 点选可多选 · 点 ⌄ 看各项记录` : '';
    const tb = h('tbody'), end = endless(list, row, tb, keep.shown, n => { keep.shown = n; });
    const head = h('input', { type: 'checkbox', 'aria-label': '全选', onclick: e => { const on = e.currentTarget.checked; if (!picking) chosen.clear(); list.forEach(r => { if (on) chosen.add(r.word); else chosen.delete(r.word); }); body.querySelectorAll('tr.one').forEach(x => { x.classList.toggle('on', on); x.querySelector('input').checked = on; }); picked(); } });
    // 表头：点开在这一列下面筛选和排序。正在筛选的高亮，按哪列排序就在哪列标一个箭头
    const col = (k, c) => {
      const [name] = FILTER[k], sorts = Object.entries(SORT).filter(([, x]) => x[0] === k).map(([v, x]) => [v, x[1]]);
      return h('th', { scope: 'col', class: c, 'data-col': k }, headMenu(name, { on: !!keep[k], sorted: SORT[keep.sort][0] === k }, () => [
        ['筛选', keep[k], [['', '全部', size({ [k]: '' })], ...counted(k)], v => set(k, v)], sorts.length > 0 && ['排序', keep.sort, sorts, v => set('sort', v)]].filter(Boolean)));
    };
    const at = document.activeElement && document.activeElement.closest('th[data-col]');
    body.replaceChildren(h('div', { class: 'scroll' }, h('table', { class: 'grid state' }, h('thead', null, h('tr', null, h('th', { scope: 'col', class: 'ck' }, head), col('word'), h('th', { scope: 'col' }, '意思'), col('state'), col('due'), col('last', 'm'), col('d', 'm'), col('lapses', 'm'), col('miss', 'm'), col('rate', 'm'), h('th', { class: 'ar' }))), tb)), list.length ? end : h('p', { class: 'muted' }, '没有符合的单词。'));
    if (at) { const b = body.querySelector(`th[data-col=${at.dataset.col}] button`); if (b) b.focus({ preventScroll: true }); }
    picked();
  }

  draw();
  show(h('div', { class: 'row title' }, h('h1', null, picking ? '选要学的单词' : '单词情况'), sums, q), h('section', { class: 'panel' + (picking ? ' picking' : '') }, tools, extra, body), note, bar);
}

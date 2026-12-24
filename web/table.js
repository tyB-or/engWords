// 单词库：前缀、词根、后缀、整词，以及错词本、易忘词义、收藏三个清单。
import { h, show, get, post, act, dot, wordLink, endless, meanings, dropdown, LEVEL } from './dom.js';

const PARTS = { prefix: '前缀', root: '词根', suffix: '后缀', whole: '整词' };
const LISTS = { book: '错词本', senses: '易忘词义', favs: '收藏' };
const NOTE = { book: '近 30 天写错过的单词，之后连续写对两次会移出。', senses: '近 30 天辨义时选了“不记得”的词义。', favs: '' };
const NONE = { book: '近 30 天没有写错的单词。', senses: '近 30 天没有忘记的词义。', favs: '还没有收藏。在单词卡片上点 ☆ 就会出现在这里。' };
const FEW = 40;
const keep = { tab: 'prefix', q: '', sort: '', topic: '', shown: 0 };      // 返回时保持原样

export async function tablePage(practice, live) {
  const t = await get('table');
  if (!live()) return;
  const body = h('div');
  let opened = false, made = null;
  const count = words => { const c = { known: 0, learning: 0, new: 0 }; for (const w of words) c[t.levels[w]]++; return c; };
  const total = k => k in LISTS ? t.lists[k].length : t.counts[k];
  const tab = ([k, name]) => h('button', { class: 'tab', role: 'tab', 'data-k': k, onclick: () => { keep.tab = k; keep.sort = ''; draw(); } }, name, h('b', { class: 'num' }, total(k)));
  const groups = [PARTS, LISTS].map(g => h('div', { class: 'tabs', role: 'tablist' }, Object.entries(g).map(tab)));
  const q = h('input', { type: 'search', value: keep.q, 'aria-label': '搜索单词库', oninput: () => { keep.q = q.value; draw(); } });
  const filters = h('div', { class: 'row' });

  /* 掌握情况：一条进度条加一行数字 */
  const meter = (c, wide) => {
    const list = [['k', c.known, '掌握'], ['l', c.learning, '在学'], ['n', c.new, '未学']], all = c.known + c.learning + c.new;
    return h('div', { class: 'have' + (wide ? ' wide' : '') },
      h('div', { class: 'split thin', role: 'img', 'aria-label': list.map(x => x[2] + ' ' + x[1]).join('，') }, list.map(([k, n]) => n > 0 && h('i', { class: k, style: { 'flex-grow': n } }))),
      h('span', { class: 'muted num small' }, [c.known > 0 && `掌握 ${c.known}`, c.learning > 0 && `在学 ${c.learning}`, `共 ${all}`].filter(Boolean).join(' · ')));
  };
  const one = ([w, pos, len, changed]) => h('span', { class: 'wd', title: t.zh[w] }, dot(t.levels[w]),
    wordLink(w, len === undefined || !changed ? w : [w.slice(0, pos), h('b', null, w.slice(pos, pos + len)), w.slice(pos + len)]));
  function words(list) {
    const box = h('div', { class: 'wds' }, list.slice(0, FEW).map(one));
    if (list.length <= FEW) return box;
    let rest = null;
    const more = `展开其余 ${list.length - FEW} 个`;
    const b = h('button', { class: 'text', 'aria-expanded': 'false', onclick: () => {
      if (rest) {
        rest.forEach(x => x.remove()); rest = null;
        const tr = box.closest('tr');
        if (tr.getBoundingClientRect().top < 0) tr.scrollIntoView({ block: 'start' });      // 收起后回到这一行，不会跳到别处
      } else { rest = list.slice(FEW).map(one); b.before(...rest); }
      b.textContent = rest ? '收起' : more;
      b.setAttribute('aria-expanded', String(!!rest));
    } }, more);
    box.append(b);
    return box;
  }

  function sorts() {
    if (keep.tab === 'favs') return { alpha: '按字母排序' };
    if (keep.tab in LISTS) return { most: keep.tab === 'book' ? '写错最多的在前' : '忘记最多的在前', alpha: '按字母排序' };
    if (keep.tab === 'whole') return { freq: '按词频排序', alpha: '按字母排序' };
    return { words: '按单词数排序', active: '在学最多的在前', least: '掌握最少的在前', alpha: '按字母排序' };
  }

  function rows() {
    const s = keep.q.trim().toLowerCase(), alpha = keep.sort === 'alpha';
    const has = r => r.word.includes(s) || r.senses.some(x => x[1].includes(s));
    if (keep.tab in LISTS) {
      const list = t.lists[keep.tab].filter(r => !s || has(r));
      return alpha ? list.sort((a, b) => a.word.localeCompare(b.word)) : list;
    }
    let list = t.columns[keep.tab];
    if (keep.tab === 'whole') {
      if (keep.topic) list = list.filter(r => r.topic === keep.topic);
      if (s) list = list.filter(r => has(r) || r.topic.includes(s) || r.derived.some(d => d.includes(s)));
      return [...list].sort(alpha ? (a, b) => a.word.localeCompare(b.word) : (a, b) => b.freq - a.freq);
    }
    const bare = s.replace(/-/g, '');
    if (s) list = list.filter(r => (bare && [r.main, ...r.forms].some(f => f.replace(/-/g, '').startsWith(bare))) || r.meanings.some(m => m.includes(s)) || r.words.some(w => w[0].includes(s)));
    list = list.map(r => ({ ...r, have: count(r.words.map(w => w[0])) }));
    const more = (a, b) => b.words.length - a.words.length, share = r => r.have.known / r.words.length;
    return list.sort({ alpha: (a, b) => a.main.replace(/-/g, '').localeCompare(b.main.replace(/-/g, '')), active: (a, b) => b.have.learning - a.have.learning || more(a, b), least: (a, b) => share(a) - share(b) || more(a, b) }[keep.sort] || more);
  }

  function topics() {
    const by = new Map();
    for (const r of t.columns.whole) if (r.topic) by.set(r.topic, [...(by.get(r.topic) || []), r.word]);
    return by;
  }

  function partRow(r) {
    const subs = r.groups.map(g => h('tr', { class: 'sub', hidden: true }, h('td'), h('td', null, g.meaning), h('td', null, meter(count(g.words))), h('td', null, words(g.words.map(w => [w])))));
    const open = subs.length > 0 && h('button', { class: 'text', 'aria-expanded': 'false', onclick: e => { const on = e.currentTarget.getAttribute('aria-expanded') !== 'true'; e.currentTarget.setAttribute('aria-expanded', String(on)); e.currentTarget.textContent = on ? '收起' : '按意思展开'; subs.forEach(x => { x.hidden = !on; }); } }, '按意思展开');
    return [h('tr', null, h('th', { scope: 'row', lang: 'en' }, h('a', { class: 'wlink', href: '#/progress/' + encodeURIComponent(keep.tab + ':' + r.main), title: `在单词情况里看这 ${r.words.length} 个单词` }, r.main, r.forms.length > 0 && h('span', { class: 'muted' }, ' / ' + r.forms.join(' / ')))),
      h('td', null, r.meanings.join('、'), open && [h('br'), open]), h('td', null, meter(r.have)), h('td', null, words(r.words))), ...subs];
  }
  const wholeRow = r => [h('tr', null, h('th', { scope: 'row' }, one([r.word])), h('td', null, meanings(r.senses)), h('td', { class: 'keep' }, r.topic),
    h('td', null, r.derived.length ? words(r.derived.map(d => [d])) : h('span', { class: 'muted' }, '无')))];
  const drop = r => h('button', { class: 'text', onclick: act(async () => { await post('favorite', { word: r.word, on: false }); t.lists.favs = t.lists.favs.filter(x => x !== r); groups[1].querySelector('[data-k=favs] b').textContent = total('favs'); draw(); }) }, '取消收藏');
  const listRow = r => [h('tr', null, h('th', { scope: 'row' }, one([r.word])), h('td', null, meanings(r.senses)),
    h('td', { class: 'keep num' }, keep.tab === 'favs' ? drop(r) : keep.tab === 'book' ? `${r.wrong} 次` : `${r.wrong} / ${r.total} 次`))];
  const HEADS = { whole: ['整词', '意思', '主题', '派生词'], book: ['单词', '意思', '写错'], senses: ['单词', '忘记的词义', '忘记 / 辨义'], favs: ['单词', '意思', ''] };

  function draw() {
    const whole = keep.tab === 'whole', mine = keep.tab in LISTS, names = sorts();
    groups.forEach(g => g.querySelectorAll('.tab').forEach(b => b.setAttribute('aria-selected', String(b.dataset.k === keep.tab))));
    q.placeholder = mine ? '搜索单词或意思' : '搜索部件、意思或单词';
    const by = whole ? topics() : null, have = by && new Map([...by].map(([k, ws]) => [k, count(ws)]));
    if (made !== keep.tab) {
      made = keep.tab;
      filters.replaceChildren(...[whole && dropdown('主题', keep.topic, () => [['', '全部主题'], ...[...by].map(([k, ws]) => [k, k, `${have.get(k).known} / ${ws.length}`])], v => { keep.topic = v; draw(); }),
        Object.keys(names).length > 1 && dropdown('排序', keep.sort || Object.keys(names)[0], () => Object.entries(names), v => { keep.sort = v; draw(); })].filter(Boolean));
    }
    if (opened) keep.shown = 0;      // 换了条件，从头显示
    opened = true;
    const list = rows();
    const top = [whole && keep.topic && h('div', { class: 'row topic' }, h('b', null, keep.topic), meter(have.get(keep.topic), true)),
      mine && list.length > 0 && h('div', { class: 'row between' }, h('span', { class: 'muted small' }, NOTE[keep.tab], ' 每次最多练 7 个，先练最久没练的；不影响复习排期。'),
        h('button', { class: 'btn', onclick: () => practice([...new Set(list.map(r => r.word))]) }, '只练这些'))];
    if (!list.length) return body.replaceChildren(h('section', { class: 'panel' }, h('p', { class: 'muted' }, mine && !keep.q ? NONE[keep.tab] : '没有符合的内容。')));
    const tb = h('tbody'), end = endless(list, mine ? listRow : whole ? wholeRow : partRow, tb, keep.shown, n => { keep.shown = n; });
    body.replaceChildren(h('section', { class: 'panel' }, top, h('div', { class: 'scroll' }, h('table', { class: 'grid lib ' + (mine ? 'mine' : whole ? 'wholes' : 'parts') },
      h('thead', null, h('tr', null, (HEADS[keep.tab] || ['部件（含变形）', '意思', '掌握情况', '涉及的单词']).map(x => h('th', { scope: 'col' }, x)))), tb)), end));
  }

  draw();
  show(h('div', { class: 'row title' }, h('h1', null, '单词库'), h('span', { class: 'muted' }, '共 ', h('b', { class: 'num' }, t.counts.word), ' 个单词')),
    h('div', { class: 'row filters' }, groups, h('div', { class: 'row push' }, q, filters)),
    h('p', { class: 'muted small' }, Object.values(LEVEL).map(([s, n]) => s + ' ' + n).join('　')), body);
}

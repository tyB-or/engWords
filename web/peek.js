// 侧边预览：在单词库、单词情况里点一个单词，右边滑出它的主要内容，表格还在原处。
import { h, get, post, act, toast, key, knownToast, dot, LEVEL } from './dom.js';
import { speak, phraseOf } from './word.js';
import { prefs } from './sound.js';

const KIND = { prefix: '前缀', root: '词根', base: '基词', suffix: '后缀' };
let pane = null, now = null, turn = 0;      // now：{ word, w, row, step, changed }

/** 正在预览哪个单词；没有打开时是 null */
export const peeking = () => now && now.word;
export function closePeek() {
  turn++;
  if (pane) pane.remove();
  const last = now;
  pane = now = null;
  if (last && last.mark) last.mark(null);
}

/** step(±1) 返回上一个、下一个单词，没有就返回 null；mark(单词或 null) 标出表格里的位置；changed(单词) 收藏或已掌握改动以后调用 */
export async function openPeek(word, page) {
  const mine = ++turn, [w, { row }] = await Promise.all([get('word', { w: word }), get('records', { w: word })]);
  if (mine !== turn) return;
  const fresh = !pane;
  if (now && now.mark && now.mark !== page.mark) now.mark(null);
  now = { ...page, word, w };
  page.mark(word);
  const el = view(w, row);
  if (fresh) document.body.append(el); else { el.classList.add('still'); pane.replaceWith(el); }
  pane = el;
}

const go = act(async dir => { const to = now && now.step(dir); if (to) await openPeek(to, now); });
const again = act(async () => { if (now) await openPeek(now.word, now); });
const full = () => { location.hash = '#/word/' + encodeURIComponent(now.word); };
const fav = act(async () => { const { word, w, changed } = now; await post('favorite', { word, on: !w.fav }); await changed(word); await again(); });
const known = act(async () => {
  const { word, w, changed } = now, on = w.state !== 'known';
  await post('known', { word, on });
  const after = async () => { await changed(word); await again(); };
  if (on) knownToast(`${word} 标为已掌握，不再安排`, [word], after); else toast(`${word} 已加回来`);
  await after();
});

const day = d => d === undefined || d === null ? '—' : d < 0 ? `逾期 ${-d} 天` : d === 0 ? '今天' : `${d} 天后`;
const ago = n => n === undefined || n === null ? '—' : n <= 0 ? '今天' : `${n} 天前`;

function view(w, r) {
  const parts = w.slots.filter(s => s.part && s.form), says = [...new Set(w.senses.map(s => s[prefs.accent]))].filter(Boolean);
  const turnTo = (name, dir, k) => h('button', { class: 'text-btn', disabled: !now.step(dir), onclick: () => go(dir) }, name, key(k));
  return h('aside', { class: 'peek', 'aria-label': '单词预览：' + w.word },
    h('div', { class: 'peek-top' }, turnTo('上一个', -1, 'J'), turnTo('下一个', 1, 'K'), h('button', { class: 'text-btn push', onclick: closePeek }, '关闭', key('Esc'))),
    h('div', { class: 'peek-body' },
      h('h2', { lang: 'en' }, w.word), h('button', { class: 'say-it', 'aria-label': '播放发音', onclick: () => speak(w.word) }, says.map(x => h('span', { class: 'ipa' }, `/${x}/`)), ' ♪', key('P')),
      w.whole ? h('p', { class: 'muted small' }, '整词') : h('div', { class: 'peek-parts' }, parts.map(s => h('span', { title: KIND[s.kind] }, h('b', { lang: 'en' }, s.form), s.meanings[0]))),
      w.senses.map((s, i) => h('div', { class: 'peek-sense' + (s.core ? '' : ' extra'), style: { '--c': `var(--c${i % 5 + 1})` } }, h('b', null, h('i', { lang: 'en' }, s.pos), ' ' + s.zh),
        s.coll.slice(0, 2).map(c => h('p', null, phraseOf(c), h('span', { class: 'muted' }, '　' + c.zh))))),
      h('dl', { class: 'peek-rec' }, [['状态', [dot(w.level), LEVEL[w.level][1]]], ['到期', day(r.due)], ['上次学习', ago(r.ago)], ['正确率', r.n ? Math.round(r.ok / r.n * 100) + '%' : '—']].map(([name, v]) => h('div', null, h('dd', { class: 'num' }, v), h('dt', null, name))))),
    h('div', { class: 'peek-do' }, h('button', { class: 'btn', onclick: full }, '打开完整卡片', key('回车')), h('button', { class: 'btn', 'aria-pressed': String(!!w.fav), onclick: fav }, w.fav ? '已收藏' : '收藏', key('S')),
      h('button', { class: 'btn', 'aria-pressed': String(w.state === 'known'), onclick: known }, '已掌握', key('M'))));
}

// 预览开着时，这几个键归它；正在输入框里打字、开着下拉框时不管
document.addEventListener('keydown', e => {
  if (!now || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.target.closest('input:not([type=checkbox]), [role=combobox], .head')) return;
  if (e.key === 'Enter' && e.target.closest('.peek button, .tabs button, #nav a:not([aria-current]), #today a')) return;
  const run = { j: () => go(-1), k: () => go(1), s: fav, m: known, p: () => speak(now.word), Enter: full, Escape: closePeek }[e.key.length === 1 ? e.key.toLowerCase() : e.key];
  if (!run) return;
  e.preventDefault(); e.stopImmediatePropagation();
  if (!e.repeat || 'jk'.includes(e.key.toLowerCase())) run();
}, true);

/** 表格里点单词：普通点击看预览，按着 ⌘ / Ctrl 点照常打开链接 */
export const wordAt = e => {
  const a = !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey && e.target.closest('a.wlink[href^="#/word/"]');
  if (a) e.preventDefault();
  return a || null;
};

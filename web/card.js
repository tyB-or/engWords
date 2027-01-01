// 学习页的单词卡片。从上到下：单词、音标、拆分、词根助记、串记、词性和意思、派生词、搭配。写字母也在单词的位置。
import { h, key } from './dom.js';
import { alsoOf, cells, phraseOf, info, sensesOf, kin, KIND, speaker } from './word.js';
import { prefs } from './sound.js';
import { veil, BLANK } from './veil.js';

const COLORS = [1, 2, 3, 4, 5].map(n => `var(--c${n})`);

/* 每一步看得见哪些内容。没列出的原地留空，答完在原处显示，版面不动
   follow 全部；spell 只藏单词，别处的单词和词根挖空；dictate 只有发音，有同音词时给出意思；
   recall 词性、意思和挖空的搭配；check 单词、音标和搭配，意思的位置先空着 */
const SEEN = {
  follow: ['ipa', 'split', 'memo', 'means', 'also', 'kin', 'coll', 'zh', 'near'], spell: ['ipa', 'split', 'memo', 'means', 'kin', 'coll', 'zh', 'near'],
  dictate: [], recall: ['means', 'coll', 'zh'], check: ['ipa', 'means', 'coll'],
};

// step 为空时是答完以后，全部显示。drill 是每个词义练第几条搭配，marks 是写对写错的字母
export function studyCard(w, step, { drill = {}, marks = [], ids } = {}) {
  const blank = step && step !== 'follow' && step !== 'check', hide = blank ? veil(w) : null;
  const say = t => hide ? hide.text(t) : t;
  const senses = sensesOf(w).map((s, i) => ({ ...s, color: COLORS[i % COLORS.length], asked: !ids || ids.includes(s.id) }));
  const seen = new Set(step ? SEEN[step] : SEEN.follow);
  if (step === 'dictate' && w.echo) seen.add('means');
  const part = (name, cls, ...kids) => h('div', { class: `wc-${cls || name}` + (seen.has(name) ? '' : ' unseen'), 'data-part': name }, kids);

  // 单词：每个字母一条下划线。输入框是透明的，盖在上面
  const typing = step && step !== 'check';
  const line = h('span', { class: 'w cells', lang: 'en', 'aria-hidden': typing ? 'true' : null }, cells(w.word, (c, i, k) => [typing ? '' : c, marks[k] && !marks[k].ok && 'bad']));
  const box = h('input', { type: 'text', class: 'type', lang: 'en', autocomplete: 'off', autocapitalize: 'off', autocorrect: 'off', spellcheck: 'false', hidden: !typing, 'aria-label': step === 'follow' ? '照着写 ' + w.word : '写出单词' });
  const top = h('div', { class: 'wc-word', style: { '--n': w.word.length } }, h('div', { class: 'typebox' }, line, box));

  // 音标：不同词性读音不同的，分别标出。辨义时先不说是哪个词性
  const by = new Map();
  for (const s of w.senses) by.set(s[prefs.accent], new Set([...(by.get(s[prefs.accent]) || []), s.pos]));
  const ipa = h('div', { class: 'wc-ipa' }, part('ipa', 'says', [...by].map(([x, pos]) => h('span', { class: 'ipa' }, w.mixed && h('i', { class: step === 'check' ? 'unseen late-pos' : null }, [...pos].join(' ') + ' '), `/${x}/`))), speaker(w.word), key('Ctrl+P'));

  // 拆分：部件和它在这个单词里的意思
  const slots = w.slots.filter(s => s.part);
  const used = s => { const at = new Set(w.senses.filter(x => x.linked).map(x => Math.min(x.via[s.part] || 0, s.meanings.length - 1))); return at.size ? [...at].map(i => s.meanings[i]) : s.meanings.slice(0, 1); };
  const split = slots.length > 0 && part('split', '', slots.map((s, i) => [i > 0 && h('span', { class: 'plus' }, '+'),
    h('span', { title: KIND[s.kind] }, h('b', { lang: 'en' }, hide ? BLANK : s.form), ' ', used(s).join('、'))]));

  // 词根助记讲部件怎么变成意思，串记把几个意思串起来。[n1|合同] 是这个意思的说法，和下面同一种颜色；(tract) 是部件，做题时挖空
  const tint = id => (senses.find(s => s.id === w.word + '#' + id) || {}).color;
  const memo = [['词根助记：', w.memo], ['串记：', w.chain]].map(([name, text]) => text && part('memo', '', h('span', { class: 'mk' }, name), text.split(/(\[\w+\|[^\]]+\]|\([^)]+\))/).map(t => {
    const m = /^\[(\w+)\|(.+)\]$/.exec(t);
    return m ? h('b', { style: { '--c': tint(m[1]) } }, m[2]) : t[0] === '(' ? h('i', { lang: 'en' }, `（${hide ? BLANK : t.slice(1, -1)}）`) : t;
  })));

  // 词性和意思：全部意思排一行，一种颜色对应下面的一行搭配
  const chips = senses.map(s => h('span', { class: 'mean' + (s.asked ? '' : ' later'), 'data-id': s.id, style: { '--c': s.color } }, h('span', { class: 'in' }, h('i', null, s.pos), ' ', say(s.zh)),
    step === 'check' && s.asked && h('button', { class: 'judge unseen', type: 'button' }, '✓'), step === 'check' && !s.asked && h('span', { class: 'skip' }, s.core ? '这次不考' : '少见，不考')));
  const means = part('means', '', chips);

  // 也是某个动词的变化形式：里面有单词本身，做题时先不显示
  const also = w.also && part('also', '', h('span', { class: 'tip' }, '也是'), alsoOf(w));

  const born = kin(w);
  const kins = born.length > 0 && part('kin', '', h('span', { class: 'tip' }, '派生'), born.map(d => h('span', null, h('b', { lang: 'en' }, hide ? hide.kin(d.word) : d.word), d.senses.map((x, i) => [i ? '；' : ' ', h('i', null, x.pos), ' ', say(x.zh)]))));

  // 搭配：每个意思一行，三栏是搭配、中文、近义和反义
  const near = (name, xs) => xs.map(x => h('li', null, h('span', { class: 'tip' }, name), h('b', { lang: 'en' }, hide ? hide.text(x.w) : x.w),
    x.all.map(([pos, list]) => [' ', h('i', null, pos), ' ', list.map(([zh, on], i) => [i ? '；' : '', on ? h('strong', null, say(zh)) : say(zh)])])));
  const three = senses.some(s => s.syn.length + s.ant.length);
  const rows = senses.map(s => {
    const c = s.coll[drill[s.id] || 0];
    return h('li', { 'data-id': s.id, class: s.asked ? null : 'later', style: { '--c': s.color } },
      part('coll', 'en', c ? phraseOf(c, blank) : h('b', { lang: 'en' }, hide ? BLANK : w.word)), part('zh', 'zh', c && say(c.zh)),
      three && part('near', '', h('ul', null, near('近', s.syn), near('反', s.ant))));
  });
  const el = h('section', { class: 'panel wcard' + (step ? ' q-' + step : ''), 'aria-label': '单词卡片' }, top, ipa, split, memo, means, also, kins, h('ol', { class: 'wc-coll' + (three ? '' : ' two') }, rows));
  const open = root => root.querySelectorAll('.unseen:not(.judge)').forEach(x => x.classList.remove('unseen'));
  return { el, box, line, chips, rows, senses, open };
}

// 按 D 展开的详情：引申、其余搭配、变形，下面是词族和词源
export function details(w, drill = {}) {
  const senses = sensesOf(w).map((s, i) => ({ ...s, color: COLORS[i % COLORS.length] }));
  const none = () => {};
  const { below } = info(w, { senses, hover: none, lock: none, onFocus: none, onLock: none });
  const blocks = senses.map(s => {
    const rest = s.coll.filter((_, i) => i !== (drill[s.id] || 0));
    const rows = [['引申', s.derive], ['搭配', rest.length > 0 && rest.map(c => h('div', null, h('span', { lang: 'en' }, phraseOf(c)), h('span', { class: 'muted' }, ' ' + c.zh)))], ['变形', s.forms.length > 0 && h('span', { lang: 'en' }, s.forms.join('，'))]].filter(r => r[1]);
    return rows.length > 0 && h('div', { class: 'about', style: { '--c': s.color } }, h('b', { class: 'tint' }, s.pos + ' ' + s.zh), h('dl', { class: 'facts' }, rows.map(([k, v]) => h('div', null, h('dt', null, k), h('dd', null, v)))));
  }).filter(Boolean);
  if (blocks.length) below.prepend(h('section', { class: 'panel', 'aria-label': '词义' }, h('h3', null, '词义'), blocks));
  below.classList.add('wc-more');
  return below;
}

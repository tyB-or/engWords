// 答题时遮住单词：文字里出现的单词、它的变形和词根，都换成 ＿＿，其余照常显示。
export const BLANK = '＿＿';

const fold = c => c.normalize('NFD')[0].toLowerCase();          // 一个字符对一个，位置不变
const low = s => [...s.normalize('NFC')].map(fold).join('');
const TOKEN = /[A-Za-z\u00c0-\u024f\u1e00-\u1eff]+/g;

// 两个词最长的相同一段：[在 a 里的位置, 长度, 在 b 里的位置]
function shared(a, b, fits) {
  let best = [0, 0, 0];
  for (let i = 0; i < a.length; i++) for (let j = 0; j < b.length; j++) {
    let k = 0;
    while (i + k < a.length && j + k < b.length && a[i + k] === b[j + k]) k++;
    if (k > best[1] && fits(i, k)) best = [i, k, j];
  }
  return best;
}

export function veil(w) {
  const target = low(w.word), forms = [...new Set([target, ...w.senses.flatMap(s => s.forms).map(low)])].sort((a, b) => b.length - a.length);
  let pos = 0;
  const cores = [];                        // 词根和基词在单词里的位置
  for (const p of w.parts) {
    const s = w.slots.find(x => x.part === p.part);
    if (s && (s.kind === 'root' || s.kind === 'base')) cores.push([pos, pos + p.form.length]);
    pos += p.form.length;
  }
  const roots = [...new Set(w.slots.filter(s => s.part && (s.kind === 'root' || s.kind === 'base')).flatMap(s => [low(s.form), low(s.main)]))].filter(x => x.length > 1).sort((a, b) => b.length - a.length);
  // 相同的一段要碰到词根才算，只有前缀或后缀相同的不遮；整词要从开头就相同，或者相同得够长
  const near = least => (i, k) => k >= least && (cores.length ? cores.some(([a, b]) => Math.min(b, i + k) - Math.max(a, i) >= 2) : i === 0 || k >= 5);
  const cut = (t, i, n) => t.slice(0, i) + BLANK + t.slice(i + n);

  const one = (t, { root = 3, whole = 4, like }) => {
    const s = low(t);
    if (forms.includes(s)) return BLANK;
    for (const f of forms) if (f.length >= whole && s.includes(f)) return cut(t, s.indexOf(f), f.length);
    for (const r of roots) if (r.length >= root && s.includes(r)) return cut(t, s.indexOf(r), r.length);
    const [, k, j] = shared(target, s, near(like));
    return k ? cut(t, j, k) : t;
  };
  const half = Math.max(3, Math.ceil(target.length / 2));
  const LOOSE = { like: Math.min(4, half) }, KIN = { root: 2, whole: 2, like: Math.min(4, half) };
  // 连写的多个词（by-pass、ice cream）先整个遮住
  const joined = /[^\p{L}]/u.test(w.word) ? w.word : '';
  const pre = t => joined ? t.split(joined).join(BLANK) : t;
  return {
    // 解释性的文字、近反义词
    text: t => t && pre(t).replace(TOKEN, x => one(x, LOOSE)),
    // 派生词、同根词、变形：和单词同出一源，两个字母的词根也遮
    kin: t => pre(t).replace(TOKEN, x => one(x, KIN)),
    word: t => pre(t).replace(TOKEN, x => one(x, KIN)),
    // 搭配：只遮单词本身和它的变形
    phrase: t => pre(t).replace(TOKEN, x => {
      const s = low(x);
      if (forms.includes(s)) return BLANK;
      const f = target.length > 3 && forms.find(y => y.length > 3 && s.startsWith(y));
      if (f) return cut(x, 0, f.length);
      const [i, k, j] = shared(target, s, (i, k) => i === 0 && k >= Math.max(4, Math.ceil(target.length * .7)));
      return k && j === 0 ? cut(x, 0, k) : x;
    }),
  };
}

// 顶栏的学习小卡片：每个页面都显示，学习时每答一题更新一次。
import { h, get, post, spell, brief, key, toast, untoast } from './dom.js';

const box = document.getElementById('today');
let turn = 0;
const WHEN = '停在学习页的时间；换到别的页面或别的程序、当天的目标完成以后都不计。手机上刷单词的时间也算';

const long = (name, ms) => `${name} ${spell(ms)}。${WHEN}`;

export async function refreshToday(home) {
  const mine = ++turn;
  try { home = home || await get('home'); } catch { return; }      // 连不上时保留原来的数字，由页面自己提示
  if (mine !== turn) return;
  reach(home.met);
  const o = home.overview, b = home.brief, s = home.session;
  if (o.day !== day || !b.ms) spent = {};
  day = o.day; known(b); show();
  const learned = o.new_done + o.relearned, goal = learned + o.new_left, due = o.review_goal;
  const stat = (label, value, of, title, k) => h('div', { class: 'stat', title, 'data-k': k }, h('b', { class: 'num' }, value, of !== null && h('i', null, ' / ' + of)), h('span', null, label));
  const label = s && s.answered ? (['smart', 'new', 'review', 'pick'].includes(s.mode) ? '继续学习' : '继续练习') : o.review_left || o.new_left ? '开始学习' : '今天的结果';
  const next = [
    h('div', { class: 'stats' },
      stat('新词', learned, goal, `今天的新词：学过 ${learned} 个，一共安排 ${goal} 个` + (o.relearn_waiting || o.relearned ? '，含重学的词' : '')),
      stat(['复习', o.backlog > 0 && h('em', { class: 'num' }, ' 积压 ' + o.backlog)], o.reviewed, due, `今天的复习：做完 ${o.reviewed} 个，一共要做 ${due} 个` + (o.backlog ? `；超出每天的量、排到以后的有 ${o.backlog} 个` : '')),
      stat('已学', b.learned, null, `学过的和标为已掌握的单词 ${b.learned} 个，词库里一共 ${b.words} 个`),
      stat('今日', brief(b.ms), null, long('今天学了', b.ms), 'ms'),
      stat('累计', brief(b.total_ms), null, long('一共学了', b.total_ms), 'total_ms'),
      stat('连续', b.streak + 'd', null, `连续学习 ${b.streak} 天。完成当天的新词和复习，才算一天`)),
    h('div', { class: 'go' }, h('a', { class: 'btn', href: '#/screen' }, '筛词'), h('a', { class: 'btn main', href: '#/study' }, label, key('回车')))];
  if (next.map(x => x.outerHTML).join('') !== box.innerHTML) box.replaceChildren(...next);      // 没有变化就不动
}

/* ---------- 学习时长 ---------- */

// 学习页开着、并且正在用这个窗口时才计时。每秒看一次，攒够 10 秒或停下时存一次。
// 当天的新词和复习都完成就停止，留在页面、再来一轮、自由练习都不计；调高数量后又没完成，再接着计
let on = false, at = 0, saved = 0, paused = false, told = -Infinity;
let met = null;               // 当天的目标完成了没有；还没问到时先记着，不存
let day = '', stage = null;                // 正在做的环节；开始页和总结页没有，只算进总时长
let spent = {}, sending = {};              // 今天已经存下的、正在存的；all 是总时长，其余是各环节
const known = b => { for (const [k, ms] of Object.entries({ all: b.ms, ...b.stages })) spent[k] = Math.max(spent[k] || 0, ms); };
const add = (ms, sign, name) => { for (const k of ['all', name]) if (k) sending[k] = (sending[k] || 0) + sign * ms; };
const passed = k => (spent[k] || 0) + (sending[k] || 0) + (k === 'all' || k === stage ? saved : 0);
const watch = ms => {                      // 1:02:05
  const s = Math.floor(ms / 1000), two = n => String(n).padStart(2, '0'), hours = Math.floor(s / 3600);
  return (hours ? hours + ':' + two(Math.floor(s / 60) % 60) : Math.floor(s / 60)) + ':' + two(s % 60);
};
/** 学习时走秒的时长：all 是今日时长，其余是今天在这个环节用的时长 */
export const clock = (k, title) => { const el = h('span', { class: 'clock num', 'data-clock': k, title: title || '今日时长：' + WHEN }); paint(el); return el; };
function paint(el) {
  const k = el.dataset.clock;
  el.textContent = (k === 'all' ? '今日 ' : '') + watch(passed(k));
  el.classList.toggle('still', !on);
}
const show = () => document.querySelectorAll('[data-clock]').forEach(paint);
/** 换到另一个环节：前面的时间先存给上一个环节 */
export function setStage(name) {
  if (name === stage) return;
  tick();
  if (saved > 0 && met !== null) store();
  stage = name;
  show();
}
const here = () => location.hash === '#/study' && document.visibilityState === 'visible' && document.hasFocus();

function reach(now) {
  if (now === met) return;
  if (now && met === null) saved = 0;                  // 打开时就已经完成
  if (now && met === false) {
    tick();                                            // 完成前的最后几秒照常存上
    if (location.hash === '#/study') { told = performance.now(); toast('今天的目标已完成，计时结束', 5000); }
    if (saved > 0) store();
  }
  met = now; on = false; paused = false; show();
}

function tick() {
  const now = performance.now();
  if (on) saved += Math.min(now - at, 3000);       // 电脑睡眠时会隔很久，不算
  const was = on;
  on = here() && !met; at = now;
  // 切到别的程序时一直显示“已停止”，回来后提示“已恢复”，5 秒后消失
  if (location.hash !== '#/study') { if (paused || now - told < 5000) untoast(); paused = false; told = -Infinity; }
  else if (was && !on && !met) { paused = true; toast('⏸ 已停止计时', 0); }
  else if (on && paused) { paused = false; told = now; toast('▶ 已恢复计时', 5000); }
  if (met !== null && (saved >= 10000 || !on && saved > 0)) store();
  show();
}
async function store() {
  const ms = Math.round(saved), name = stage;
  saved = 0; add(ms, 1, name);
  try {
    const b = await post('time', { ms, stage: name }, true);
    const put = (k, text) => { const el = box.querySelector(`[data-k=${k}] b`); if (el && el.textContent !== text) el.textContent = text; };
    add(ms, -1, name); known(b); show();
    put('ms', brief(b.ms)); put('total_ms', brief(b.total_ms));
  } catch { saved += ms; add(ms, -1, name); }        // 没存上，下次一起存
}
setInterval(tick, 1000);
for (const type of ['focus', 'blur', 'hashchange']) addEventListener(type, () => tick());
document.addEventListener('visibilitychange', tick);
addEventListener('pagehide', () => { tick(); if (saved > 0) store(); });

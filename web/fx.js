// 按键音、写对和写错的提示音。文件在 sound 文件夹，来源见 sound/来源.txt。
import { h, dropdown, flip } from './dom.js';
import { prefs } from './sound.js';

const VOICE = { mech1: '机械键盘1', mech2: '机械键盘2', old: '老式机械键盘', laptop: '笔记本键盘',
  click: '青轴', thock: '麻将音', block: '木块', bubble: '气泡', typewriter: '打字机' };
const CUE = { classic: '经典', bell: '铃铛', marimba: '木琴', game: '游戏机', piano: '钢琴', soft: '轻柔' };
const MP3 = ['mech1', 'mech2', 'old', 'laptop'];
const cue = (set, kind) => set === 'classic' ? kind : set + '-' + kind;
const bytes = new Map(), ready = new Map();        // 下载好的文件；解码好的声音，和从第几秒放起
let ctx = null;

const file = name => {
  if (!bytes.has(name)) bytes.set(name, fetch(`sound/${name}.${MP3.includes(name) ? 'mp3' : 'wav'}`).then(r => { if (!r.ok) throw r; return r.arrayBuffer(); }).catch(e => { bytes.delete(name); throw e; }));
  return bytes.get(name);
};
const NAMES = [...Object.keys(VOICE), ...Object.keys(CUE).flatMap(s => [cue(s, 'right'), cue(s, 'wrong')])];
for (const name of NAMES) file(name).catch(() => {});       // 先取好，第一次按键就能响

// 声音文件开头有几十毫秒空白，从真正有声音的地方放起，按下去马上就响
function onset(b) {
  const all = Array.from({ length: b.numberOfChannels }, (_, i) => b.getChannelData(i));
  let peak = 0;
  for (const c of all) for (const v of c) peak = Math.max(peak, Math.abs(v));
  const i = peak ? all[0].findIndex((_, n) => all.some(c => Math.abs(c[n]) > peak / 10)) : 0;
  return Math.max(0, i / b.sampleRate - 0.002);
}
const load = name => {
  if (!ready.has(name)) ready.set(name, file(name).then(x => ctx.decodeAudioData(x.slice(0))).then(b => ({ b, from: onset(b) })).catch(e => { ready.delete(name); throw e; }));
  return ready.get(name);
};
function wake() {
  ctx = ctx || new AudioContext({ latencyHint: 'interactive' });
  if (ctx.state !== 'running') ctx.resume().catch(() => {});
}
// 浏览器要等点过或按过键才让出声：第一次操作时就把声音全部备好，不等到打字
function warm() {
  try { wake(); for (const name of NAMES) load(name).catch(() => {}); } catch { /* 放不出声音不影响学习 */ }
}
for (const type of ['pointerdown', 'keydown']) document.addEventListener(type, warm, { capture: true, once: true });
// 从别的程序切回来，先把声音接上
const again = () => { if (ctx && !document.hidden) wake(); };
addEventListener('focus', again);
document.addEventListener('visibilitychange', again);

async function sound(name) {
  try {
    wake();
    const { b, from } = await load(name), s = ctx.createBufferSource();
    s.buffer = b;
    s.connect(ctx.destination);
    s.start(0, from);
  } catch { /* 放不出声音不影响学习 */ }
}

export const typeSound = () => { if (prefs.key_sound) sound(prefs.key_voice); };
export const wrongSound = () => { if (prefs.effects) sound(cue(prefs.effect_voice, 'wrong')); };
export const rightSound = () => { if (prefs.effects) sound(cue(prefs.effect_voice, 'right')); };

// 音效设置：学习页的小窗口和设置页共用。每项是 [名称, 控件, 说明]，改完先放一声听听
export function soundRows(v, save) {
  const pick = (key, options) => h('div', { class: 'seg', role: 'group' }, options.map(([x, label]) =>
    h('button', { 'aria-pressed': String(v[key] === x), onclick: () => save({ [key]: x }) }, label)));
  const hear = (label, name, title) => h('button', { class: 'btn', 'aria-label': title, onclick: () => sound(name()) }, label);
  const onoff = (key, name, first) => flip(name, v[key], x => { if (x && first) first(); save({ [key]: x }); });
  return {
    autoplay: ['单词自动发音', onoff('autoplay', '单词自动发音')],
    accent: ['发音口音', pick('accent', [['uk', '英音'], ['us', '美音']])],
    coll_play: ['自动播放首条搭配', onoff('coll_play', '自动播放首条搭配'), '读完单词，接着读第一条搭配。'],
    key_sound: ['按键音', onoff('key_sound', '按键音', () => sound(v.key_voice))],
    key_voice: ['按键音效', [dropdown('按键音效', v.key_voice, () => Object.entries(VOICE), x => { sound(x); save({ key_voice: x }); }), hear('试听', () => v.key_voice, '试听按键音')]],
    effects: ['提示音', onoff('effects', '提示音', () => sound(cue(v.effect_voice, 'right'))), '写对、写错时的声音。'],
    effect_voice: ['提示音效', [dropdown('提示音效', v.effect_voice, () => Object.entries(CUE), x => { sound(cue(x, 'right')); save({ effect_voice: x }); }),
      hear('写对', () => cue(v.effect_voice, 'right'), '试听写对的声音'), hear('写错', () => cue(v.effect_voice, 'wrong'), '试听写错的声音')]],
  };
}

// 打字音、写错和写对的提示音。文件在 sound 文件夹，来自 TypeWords。
import { h, dropdown, flip } from './dom.js';
import { prefs } from './sound.js';

const VOICE = { mech1: '机械键盘1', mech2: '机械键盘2', old: '老式机械键盘', laptop: '笔记本键盘' };
const bytes = new Map(), ready = new Map();        // 下载好的文件，解码好的声音
let ctx = null;

const file = name => {
  if (!bytes.has(name)) bytes.set(name, fetch(`sound/${name}.${VOICE[name] ? 'mp3' : 'wav'}`).then(r => { if (!r.ok) throw r; return r.arrayBuffer(); }).catch(e => { bytes.delete(name); throw e; }));
  return bytes.get(name);
};
for (const name of [...Object.keys(VOICE), 'wrong', 'right']) file(name).catch(() => {});       // 先取好，第一次按键就能响

async function sound(name) {
  try {
    ctx = ctx || new AudioContext({ latencyHint: 'interactive' });
    if (ctx.state !== 'running') ctx.resume();
    if (!ready.has(name)) ready.set(name, await ctx.decodeAudioData((await file(name)).slice(0)));
    const s = ctx.createBufferSource();
    s.buffer = ready.get(name);
    s.connect(ctx.destination);
    s.start();
  } catch { /* 放不出声音不影响学习 */ }
}

export const typeSound = () => { if (prefs.key_sound) sound(prefs.key_voice); };
export const wrongSound = () => { if (prefs.effects) sound('wrong'); };
export const rightSound = () => { if (prefs.effects) sound('right'); };

// 音效设置：学习页的小窗口和设置页共用。每项是 [名称, 控件, 说明]，改完先放一声听听
export function soundRows(v, save) {
  const pick = (key, options) => h('div', { class: 'seg', role: 'group' }, options.map(([x, label]) =>
    h('button', { 'aria-pressed': String(v[key] === x), onclick: () => save({ [key]: x }) }, label)));
  const onoff = (key, name, hear) => flip(name, v[key], x => { if (x && hear) hear(); save({ [key]: x }); });
  return {
    autoplay: ['单词自动发音', onoff('autoplay', '单词自动发音')],
    accent: ['发音口音', pick('accent', [['uk', '英音'], ['us', '美音']])],
    coll_play: ['自动播放首条搭配', onoff('coll_play', '自动播放首条搭配'), '读完单词，接着读第一条搭配。'],
    key_sound: ['按键音', onoff('key_sound', '按键音', () => sound(v.key_voice))],
    key_voice: ['按键音效', dropdown('按键音效', v.key_voice, () => Object.entries(VOICE), x => { sound(x); save({ key_voice: x }); })],
    effects: ['效果音', onoff('effects', '效果音', () => sound('right')), '写错、写对时的声音。'],
  };
}

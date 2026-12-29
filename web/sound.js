// 发音：只向自己的后端要，后端从有道取并存到本地。
const el = new Audio();
let run = 0;
export const prefs = { accent: 'uk', rate: 1, autoplay: true, dictation_plays: 2, coll_play: false, key_sound: true, key_voice: 'mech2', effects: true, effect_voice: 'classic' };

function once(text) {
  return new Promise(done => {
    el.onended = () => done('ok');
    el.onerror = () => done('none');
    el.src = '/api/audio?' + new URLSearchParams({ t: text, a: prefs.accent });
    el.defaultPlaybackRate = prefs.rate;
    el.playbackRate = prefs.rate;
    el.play().catch(e => { if (e.name === 'NotAllowedError') done('blocked'); });
  });
}

// 返回 ok、none（暂无发音）、blocked（浏览器要求先点一下页面）、stopped
export async function play(text, times = 1) {
  const mine = ++run;
  el.pause();
  let state = 'ok';
  for (let i = 0; i < times; i++) {
    if (i) await new Promise(r => setTimeout(r, 700));
    if (mine !== run) return 'stopped';
    state = await once(text);
    if (mine !== run) return 'stopped';
    if (state !== 'ok') break;
  }
  return state;
}

export function stop() { run++; el.pause(); }

// 设置页。改了立即保存，每天的数量可以选只改今天。
import { MAC, h, show, get, post, act, toast, dropdown, flip } from './dom.js';
import { speak } from './word.js';
import { soundRows } from './fx.js';

// 鼠标还按着时先不重画，免得按钮在松手前被换掉、点了没反应
let held = false;
addEventListener('pointerdown', () => { held = true; }, true);
for (const type of ['pointerup', 'pointercancel']) addEventListener(type, () => { held = false; }, true);
const released = async () => { for (let i = 0; held && i < 25; i++) await new Promise(r => setTimeout(r, 20)); await new Promise(r => setTimeout(r)); };

const row = (name, control, note) => h('div', { class: 'set' }, h('div', null, h('b', null, name), note && h('p', { class: 'muted small' }, note)), h('div', { class: 'row' }, control));

export async function settingsPage(refresh, live) {
  let onlyToday = false, line = Promise.resolve();
  const before = {};          // 这次打开设置页后改过的每日数量，以及改之前平时用的数
  const first = await get('settings');
  if (!live()) return;
  draw(first);

  // 一次只存一个，存完再画
  const inOrder = fn => act(() => { const p = line.then(fn); line = p.catch(() => {}); return p; });

  function draw(d) {
    const v = d.values;
    const redraw = async next => { await released(); if (live()) draw(next); };
    const save = (changes, daily) => inOrder(async () => {
      try {
        const next = await post('settings', { changes, today: !!daily && onlyToday });
        if (daily) for (const k of Object.keys(changes)) if (!(k in before)) before[k] = d.base[k];
        await refresh();
        toast(daily && onlyToday ? '已保存，只对今天有效' : '已保存');
        await redraw(next);
      } catch (e) { await redraw(await get('settings')); throw e; }
    })();
    // 切换范围时，这次已经改过的数量一起换过去
    const scope = today => inOrder(async () => {
      if (onlyToday === today) return;
      let next = await get('settings');
      const now = Object.fromEntries(Object.keys(before).map(k => [k, next.values[k]]));
      if (Object.keys(now).length) {
        if (today) await post('settings', { changes: before, today: false });
        next = await post('settings', { changes: now, today });
        await refresh();
        toast(today ? '刚才改的数量只对今天有效' : '刚才改的数量以后都有效');
      }
      onlyToday = today;
      await redraw(next);
    })();
    const long = n => { const m = Math.round(n / 30.4); return m < 12 ? '' : `（约 ${Math.floor(m / 12)} 年${m % 12 ? ` ${m % 12} 个月` : ''}）`; };
    const KIND = { both: ['单词'], split: ['可拆的词', '整词'], whole: ['整词', '可拆的词'] }[v.mix];
    // 天数下面写清楚是按多少个单词、每天几个算的
    const days = ({ days: n, left, other, today, per_day: per }) => [
      h('b', null, n === null ? '每天新词是 0，学不完' : n < 0 ? '按这组设置，10 年内学不完' : n === 0 ? '没有要学的新词了' : `约 ${n} 天学过一遍${long(n)}`),
      left > 0 && h('p', { class: 'muted small' }, `还有 ${left} 个${KIND[0]}没学，${today === per ? '' : `今天 ${today} 个，以后`}每天 ${per} 个${n > left / per + 2 ? '，其中一部分名额要留给积压重学的词' : ''}。`,
        other > 0 && KIND[1] && `${other} 个${KIND[1]}设为不学，没算在内。`)];
    const est = h('div', { class: 'est', role: 'status' }, days(d));
    let n = 0, wait;
    const guess = changes => { clearTimeout(wait); wait = setTimeout(async () => { const mine = ++n; try { const r = await post('estimate', { changes, today: onlyToday }); if (mine === n) est.replaceChildren(...days(r).filter(Boolean)); } catch { /* 数字没填完，先不估算 */ } }, 250); };
    const number = (key, unit, { min = 0, max = 1000, daily } = {}) => {
      const box = h('input', { type: 'number', min, max, step: 1, value: v[key], 'aria-label': unit, class: 'n',
        oninput: () => { if (daily && box.value !== '') guess({ [key]: Number(box.value) }); },
        onchange: () => { if (box.value === '') { box.value = v[key]; return; } if (Number(box.value) !== v[key]) save({ [key]: Number(box.value) }, daily); } });
      return box;
    };
    const pick = (key, options, daily) => h('div', { class: 'seg', role: 'group' }, options.map(([value, label]) =>
      h('button', { 'aria-pressed': String(v[key] === value), onclick: () => save({ [key]: value }, daily) }, label)));
    const today = key => d.today_only.includes(key) ? `今天临时设为这个数，平时是 ${d.base[key] === null ? '关闭' : key === 'review_cap' && !d.base[key] ? '不限' : d.base[key]}。` : '';

    const fx = soundRows(v, save);
    const cap = v.review_cap > 0, keep = v.backlog_limit !== null;
    show(h('h1', null, '设置'), h('div', { class: 'sets boxes' }, h('div', { class: 'col' },
      h('section', { class: 'panel' }, h('div', { class: 'row between' }, h('h2', null, '每天的数量'),
        h('div', { class: 'seg', role: 'group', 'aria-label': '修改范围' }, [[false, '以后都这样'], [true, '只改今天']].map(([x, l]) => h('button', { 'aria-pressed': String(onlyToday === x), onclick: () => scope(x) }, l)))),
      row('每天新词', [number('new_per_day', '每天新词', { daily: true }), '个单词', pick('new_per_day', [[10, '10'], [20, '20'], [50, '50']], true)], today('new_per_day')),
      row('每天最多复习', [cap ? [number('review_cap', '每天最多复习', { min: 1, max: 10000, daily: true }), '个单词'] : h('span', null, '不限'), h('button', { class: 'btn', onclick: () => save({ review_cap: cap ? 0 : 50 }, true) }, cap ? '改为不限' : '设上限')], today('review_cap') || '同一单词到期的卡一起复习，算 1 个。上次学的单词都会考一遍，不算在这个数里。'),
      row('积压超过多少就挪回新词', [keep ? [number('backlog_limit', '积压超过多少', { max: 100000, daily: true }), '个单词'] : h('span', null, '已关闭'), h('button', { class: 'btn', onclick: () => save({ backlog_limit: keep ? null : 50 }, true) }, keep ? '关闭' : '打开')],
        today('backlog_limit') || (keep ? '复习完当天的量后，把拖得最久的单词挪回新词重学，直到不超过这个数。' : '不挪，积压会一直增加。')),
      est),
      h('section', { class: 'panel' }, h('h2', null, '发音和音效'),
        row('口音', [fx.accent[1], h('button', { class: 'btn', onclick: () => speak('product') }, '试听')], '只使用有道。取不到时显示“暂无发音”。'),
        row('语速', [h('input', { type: 'range', min: .5, max: 1.5, step: .1, value: v.rate, 'aria-label': '语速', onchange: e => save({ rate: Number(e.target.value) }) }), h('span', { class: 'num' }, v.rate.toFixed(1))]),
        ['autoplay', 'coll_play', 'key_sound', 'key_voice', 'effects', 'effect_voice'].map(k => row(...fx[k])))),
      h('div', { class: 'col' }, h('section', { class: 'panel' }, h('h2', null, '学习'),
        row('新词学哪些', pick('mix', [['both', '都学'], ['split', '只学可拆的词'], ['whole', '只学整词']]), '都学时，可拆的词和整词约 7\u00a0:\u00a03。'),
        row('听写', flip('听写', v.dictation, x => save({ dictation: x })), '关掉后新词不听写，只默写。'),
        row('听写播放次数', [number('dictation_plays', '听写播放次数', { min: 1, max: 5 }), '次']),
        row('记忆目标', [dropdown('记忆目标', v.retention, () => [...new Set([.8, .85, .9, .95, v.retention])].sort().map(x => [x, Math.round(x * 100) + '%']), x => save({ retention: x }))], '到期复习时，希望还记得的比例。越高，复习越频繁。'),
        row('新一天开始时间', [dropdown('新一天开始时间', v.day_start, () => Array.from({ length: 13 }, (_, i) => [i, i === 0 ? '半夜 12 点' : i < 6 ? `凌晨 ${i} 点` : `${i} 点`]), x => save({ day_start: x }))])),
      backups(d, save, number, pick), phone(d))));
  }

  // 手机访问：设了密码才打开。密码只能在这里设置、修改和关闭
  function phone(d) {
    const p = d.phone, redo = async next => { if (live()) draw(next); };
    const box = h('input', { type: 'password', autocomplete: 'new-password', minlength: 6, maxlength: 100, placeholder: '至少 6 位', 'aria-label': p.on ? '新密码' : '手机访问密码' });
    const ok = h('button', { class: 'btn' + (p.on ? '' : ' main'), disabled: true }, p.on ? '改密码' : '设好密码并打开');
    box.addEventListener('input', () => { ok.disabled = box.value.length < 6; });
    const form = h('form', { class: 'row', onsubmit: act(async e => {
      e.preventDefault();
      if (box.value.length < 6) return;
      ok.disabled = true;
      try { const next = await post('phone-access', { password: box.value }); toast(p.on ? '密码已修改，手机上要重新输入' : '手机访问已打开'); await redo(next); } finally { ok.disabled = false; }
    }) }, box, ok);
    return h('section', { class: 'panel' }, h('div', { class: 'row between' }, h('h2', null, '手机访问'), p.on && confirmButton('关闭', '关闭后手机打不开，下次要重新设密码。', async () => { const next = await post('phone-access', { off: true }); toast('手机访问已关闭'); await redo(next); })),
      h('p', { class: 'muted small' }, '手机上可以刷单词、看单词、查单词库，不能拼写。手机和电脑要在同一 Wi-\u2060Fi，电脑上的程序要开着。' + (MAC ? '' : 'Windows 第一次打开时会问要不要允许联网，请勾选“专用网络”并允许，否则手机连不上。')),
      p.on && (p.error ? h('p', { class: 'late' }, p.error) : p.urls.length ? h('div', { class: 'phone-url' }, h('span', { class: 'muted small' }, '在手机浏览器里输入：'), h('b', { lang: 'en' }, p.urls[0]),
        p.urls.length > 1 && h('span', { class: 'muted small' }, '打不开时试试：', p.urls.slice(1).map((u, i) => [i > 0 && '、', h('span', { lang: 'en' }, u)])))
        : h('p', { class: 'late' }, '电脑没有连上网络，连上 Wi-Fi 后重新打开设置页，这里会显示网址。')),
      row(p.on ? '修改密码' : '设置密码', form, p.on ? '改了以后，手机上要重新输入。' : '30 天内只需输入一次。'),
      h('p', { class: 'muted small' }, '传输没有加密：公共 Wi-Fi 上不建议打开，密码也不要和其他账号相同。连续输错 5 次会锁 5 分钟。'));
  }

  function backups(d, save, number, pick) {
    const v = d.values;
    const again = async () => { const next = await get('settings'); if (live()) draw(next); };
    const list = h('table', { class: 'grid' }, h('thead', null, h('tr', null, ['时间', '类型', '大小', ''].map(x => h('th', { scope: 'col' }, x)))),
      h('tbody', null, d.backups.slice(0, 40).map(b => h('tr', null, h('td', { class: 'num' }, b.time), h('td', null, b.kind), h('td', { class: 'num' }, Math.max(1, Math.round(b.size / 1024)) + ' KB'),
        h('td', null, confirmButton('恢复', '用这份替换现在的记录？现在的会先另存一份。', async () => { await post('restore', { name: b.name }); await refresh(); toast('已恢复。恢复前的记录也存了一份备份'); await again(); }))))));
    const word = h('input', { type: 'text', placeholder: '输入“清空”', 'aria-label': '输入清空确认' });
    const wipe = h('button', { class: 'btn danger', disabled: true, onclick: act(async () => { await post('clear', { confirm: word.value.trim() }); await refresh(); toast('学习记录已清空，清空前的记录存了一份备份', 5000); await again(); }) }, '清空学习记录');
    word.addEventListener('input', () => { wipe.disabled = word.value.trim() !== '清空'; });
    const path = h('input', { type: 'text', value: v.backup_dir || d.folder, 'aria-label': '备份位置', spellcheck: 'false', autocomplete: 'off' });
    const move = h('button', { class: 'btn', disabled: true }, '修改');
    path.addEventListener('input', () => { move.disabled = !path.value.trim() || path.value.trim() === (v.backup_dir || d.folder); });
    const place = h('form', { class: 'row path', onsubmit: e => { e.preventDefault(); if (!move.disabled) save({ backup_dir: path.value }); } }, path, move,
      v.backup_dir && h('button', { class: 'btn', type: 'button', onclick: () => save({ backup_dir: null }) }, '用默认位置'));
    return h('section', { class: 'panel' }, h('div', { class: 'row between' }, h('h2', null, '备份'), h('button', { class: 'btn', onclick: act(async () => { await post('backup'); toast('已备份'); await again(); }) }, '现在备份')),
      h('div', { class: 'bk' },
        row('自动备份', pick('backup_every', [[1, '每天'], [3, '每 3 天'], [7, '每周'], [0, '关']]), v.backup_every ? '打开程序或开始学习时备份。' : '不自动备份。恢复和清空之前仍会另存一份。'),
        row('自动备份保留', [number('backup_keep', '自动备份保留几份', { min: 1, max: 365 }), '份'], '超出的，下次自动备份时从最旧的删起。手动备份不删。')),
      row('备份位置', place, v.backup_dir ? '以前的备份留在原来的文件夹，改回去就能看到。' : '可以换成别的文件夹，例如 iCloud 云盘或移动硬盘里的。'),
      d.folder_error && h('p', { class: 'late small' }, d.folder_error),
      d.backups.length > 0 && h('div', { class: 'kept' }, list),
      h('details', null, h('summary', null, '清空学习记录'), h('p', null, '进度、排期、作答记录和收藏都会清掉，设置和词库保留。清空前会自动另存一份备份。'), h('div', { class: 'row' }, word, wipe)));
  }
}

function confirmButton(label, question, run) {
  const box = h('span', { class: 'row' });
  const first = () => box.replaceChildren(h('button', { class: 'text', onclick: () => box.replaceChildren(h('span', null, question), h('button', { class: 'btn', onclick: act(run) }, '确定' + label), h('button', { class: 'text', onclick: first }, '取消')) }, label));
  first();
  return box;
}

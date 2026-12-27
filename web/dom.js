// 小工具：建元素、请求后端、提示。所有文字都用文本节点写入，不拼 HTML。
export const MAC = /Mac|iPhone|iPad/.test(navigator.platform);

export function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'style') for (const [a, b] of Object.entries(v)) el.style.setProperty(a, b);
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'value' || k === 'checked' || k === 'disabled' || k === 'hidden' || k === 'selected') el[k] = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  add(el, kids);
  return el;
}

export function add(el, kids) {
  for (const k of [kids].flat(9)) {
    if (k === null || k === undefined || k === false || k === '') continue;
    el.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
  return el;
}

export function svg(tag, props, ...kids) {
  const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [k, v] of Object.entries(props || {})) if (v !== undefined && v !== null) el.setAttribute(k, v);
  for (const k of kids.flat(9)) if (k || k === 0) el.append(k instanceof Node ? k : document.createTextNode(String(k)));
  return el;
}

// 换页时，页面的宽度等样式等新内容准备好了再一起换，免得旧内容先变形，看着闪一下
let dress = null;
export const onShow = fn => { dress = fn; };

export function show(...kids) {
  const main = document.getElementById('main');
  if (dress) { dress(); dress = null; }
  main.replaceChildren();
  add(main, kids);
  return main;
}

export class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

async function send(url, init) {
  let res;
  try { res = await fetch(url, init); }
  catch { throw new ApiError('连不上程序。请确认启动窗口还开着，再刷新页面。', 0); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(data.error || '操作没有成功', res.status);
  return data;
}

export const get = (path, q) => send('/api/' + path + (q ? '?' + new URLSearchParams(q) : ''));
export const post = (path, body, keepalive = false) => send('/api/' + path, {
  method: 'POST', keepalive, headers: { 'Content-Type': 'application/json', 'X-Words': '1' }, body: JSON.stringify(body || {}),
});

let timer;
// action 是提示里的一个按钮：[名称, 点了做什么]
export function toast(text, ms = 3200, action) {
  const el = document.getElementById('toast');
  el.replaceChildren(text);
  if (action) el.append(h('button', { class: 'undo', onmousedown: e => e.preventDefault(), onclick: () => { untoast(); action[1](); } }, action[0]));
  el.classList.add('on');
  clearTimeout(timer);
  if (ms) timer = setTimeout(() => el.classList.remove('on'), ms);      // 0 表示一直显示，等下一条换掉它
}
export const untoast = () => { clearTimeout(timer); document.getElementById('toast').classList.remove('on'); };

// 包住点击事件：出错时提示，不让页面没反应
export const act = fn => async (...a) => {
  try { return await fn(...a); } catch (e) { toast(e.message || String(e), 5000); }
};

// 标为已掌握后的提示，5 秒内可以撤销。after 收到撤销以后手上的那一轮
export const knownToast = (text, words, after) => toast(text, 5000, ['撤销', act(async () => { const r = await post('known-undo', { words }); toast('已撤销'); await after(r.session); })]);

export const LEVEL = { new: ['○', '未学'], learning: ['◐', '学习中'], known: ['●', '已掌握'] };
export const dot = level => h('span', { class: 'lv lv-' + level, title: LEVEL[level][1], 'aria-label': LEVEL[level][1] }, LEVEL[level][0]);
export const wordLink = (w, ...kids) => h('a', { href: '#/word/' + encodeURIComponent(w), class: 'wlink', lang: 'en' }, kids.length ? kids : w);
// 按钮旁的按键标记；手机宽度下不显示
export const key = name => h('kbd', { class: 'k', 'aria-hidden': 'true' }, name);
export const minutes = ms => ms < 60000 ? (ms ? '不到 1 分钟' : '0 分钟') : Math.round(ms / 60000) + ' 分钟';
export const spell = ms => {      // 小卡片里的时长，写得短一些
  const m = Math.round(ms / 60000);
  return m < 1 ? (ms ? '<1 分' : '0 分') : m < 60 ? m + ' 分' : Math.floor(m / 60) + ' 时' + (m % 60 ? ' ' + m % 60 + ' 分' : '');
};
// 顶栏里的时长，更短：6m、4h15m；满 100 小时只写小时
export const brief = ms => {
  const m = Math.round(ms / 60000), hours = Math.floor(m / 60);
  return m < 1 ? (ms ? '<1m' : '0m') : m < 60 ? m + 'm' : hours + 'h' + (hours < 100 && m % 60 ? m % 60 + 'm' : '');
};
// 滑动开关
export const flip = (label, on, set) => h('button', { type: 'button', class: 'switch', role: 'switch', 'aria-checked': String(on), 'aria-label': label, onclick: () => set(!on) });
// 长表格：滚到接近底部时自动接着加载。make 把一条数据变成几行，start 是一开始就显示多少条
export function endless(list, make, tbody, start, onMore) {
  const PAGE = 100, end = h('div', { class: 'end' });
  let n = 0;
  const put = to => { const rows = list.slice(n, to).flatMap(make); n = Math.min(to, list.length); tbody.append(...rows); };
  put(Math.max(PAGE, start || 0));
  const eye = new IntersectionObserver(es => {
    if (!end.isConnected) return eye.disconnect();
    if (!es.some(e => e.isIntersecting)) return;
    put(n + PAGE);
    onMore && onMore(n);
    eye.unobserve(end);
    if (n < list.length) eye.observe(end);       // 还没填满一屏就再来一次
  }, { rootMargin: '800px' });
  if (n < list.length) requestAnimationFrame(() => eye.observe(end));
  return end;
}
export const meanings = senses => senses.map((x, i) => [i ? h('br') : '', h('span', { class: 'muted' }, x[0]), ' ' + x[1]]);

// 下拉框：外观和页面一致。options 每次打开时现取，每项是 [值, 名称, 右侧小字]
let drops = 0;
export function dropdown(label, value, options, set) {
  const id = 'drop' + ++drops, name = h('span', { class: 'drop-now' });
  const menu = h('div', { class: 'drop-menu', id, role: 'listbox', 'aria-label': label, hidden: true, onmousedown: e => e.preventDefault() });
  const btn = h('button', { type: 'button', class: 'drop-btn', role: 'combobox', 'aria-label': label, 'aria-haspopup': 'listbox', 'aria-expanded': 'false', 'aria-controls': id }, name);
  const box = h('div', { class: 'drop' }, btn, menu);
  let list = [], at = 0;
  // 所有名称叠在一起，宽度按最长的算，换选项时不跳动
  const label_ = () => name.replaceChildren(...options().map(([v, n]) => h('span', v === value ? null : { class: 'ghosted', 'aria-hidden': 'true' }, n)));
  const move = i => {
    at = Math.max(0, Math.min(list.length - 1, i));
    [...menu.children].forEach((x, k) => x.classList.toggle('at', k === at));
    btn.setAttribute('aria-activedescendant', id + '-' + at);
    const x = menu.children[at];
    if (x.offsetTop < menu.scrollTop) menu.scrollTop = x.offsetTop - 6;
    else if (x.offsetTop + x.offsetHeight > menu.scrollTop + menu.clientHeight) menu.scrollTop = x.offsetTop + x.offsetHeight - menu.clientHeight + 6;
  };
  const close = () => { menu.hidden = true; btn.setAttribute('aria-expanded', 'false'); btn.removeAttribute('aria-activedescendant'); };
  const choose = i => { close(); const v = list[i][0]; if (v === value) return; value = v; label_(); set(v); };
  const open = () => {
    list = options();
    menu.replaceChildren(...list.map(([v, n, extra], i) => h('div', { class: 'drop-one', role: 'option', id: id + '-' + i, 'aria-selected': String(v === value), onclick: () => choose(i), onmousemove: () => { if (at !== i) move(i); } },
      h('span', null, n), extra !== undefined && h('span', { class: 'num drop-n' }, extra))));
    menu.className = 'drop-menu'; menu.style.maxHeight = '';
    menu.hidden = false;
    btn.setAttribute('aria-expanded', 'true');
    btn.focus();
    const r = btn.getBoundingClientRect(), below = innerHeight - r.bottom - 14, above = r.top - 14, want = Math.min(menu.scrollHeight + 2, 380);
    const up = below < want && above > below;
    menu.classList.toggle('up', up);
    menu.style.maxHeight = Math.min(380, Math.max(120, up ? above : below)) + 'px';
    menu.classList.toggle('right', r.left + menu.offsetWidth > document.documentElement.clientWidth - 8);
    move(Math.max(0, list.findIndex(x => x[0] === value)));
  };
  btn.addEventListener('click', () => { if (menu.hidden) open(); else close(); });
  btn.addEventListener('blur', close);
  btn.addEventListener('keydown', e => {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (menu.hidden) { if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); open(); } return; }
    const to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: list.length - 1 }[e.key];
    if (to !== undefined) { e.preventDefault(); move(to); }
    else if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); choose(at); }
    else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); }
    else if (e.key === 'Tab') close();
  });
  btn.addEventListener('keyup', e => { if (e.key === ' ' && !menu.hidden) e.preventDefault(); });
  label_();
  return box;
}

// 表头上的下拉：点开在这一列下面筛选、排序。groups() 每次打开时现取，每组是 [标题, 现在的值, [值, 名称, 右侧小字], 选中后做什么]
export function headMenu(name, { on, sorted }, groups) {
  const menu = h('div', { class: 'drop-menu head-menu', role: 'menu', 'aria-label': name, hidden: true, onmousedown: e => e.preventDefault() });
  const btn = h('button', { type: 'button', class: 'head-btn' + (on ? ' on' : ''), 'aria-haspopup': 'menu', 'aria-expanded': 'false', title: name + '：筛选、排序' }, name, sorted && h('span', { class: 'sorted', title: '按这一列排序', 'aria-label': '，按这一列排序' }, '↓'));
  let items = [], at = 0;
  const move = i => { at = (i + items.length) % items.length; items.forEach((x, k) => x.el.classList.toggle('at', k === at)); btn.setAttribute('aria-activedescendant', items[at].el.id); items[at].el.scrollIntoView({ block: 'nearest' }); };
  const close = () => { if (menu.hidden) return; menu.hidden = true; btn.setAttribute('aria-expanded', 'false'); btn.removeAttribute('aria-activedescendant'); removeEventListener('scroll', slid, true); removeEventListener('resize', close); };
  const slid = e => { if (e.target !== menu) close(); };
  const open = () => {
    items = [];
    menu.replaceChildren(...groups().map(([title, now, options, set]) => h('div', { role: 'group', 'aria-label': title }, h('div', { class: 'head-title' }, title), options.map(([v, label, extra]) => {
      const pick = () => { close(); if (v !== now) set(v); };
      const i = items.length, el = h('div', { class: 'drop-one', role: 'menuitemradio', id: 'head' + ++drops, 'aria-checked': String(v === now), onclick: pick, onmousemove: () => { if (at !== i) move(i); } }, h('span', null, label), extra !== undefined && h('span', { class: 'num drop-n' }, extra));
      items.push({ el, pick, now: v === now });
      return el;
    }))));
    menu.hidden = false;
    btn.setAttribute('aria-expanded', 'true');
    btn.focus({ preventScroll: true });
    const r = btn.getBoundingClientRect();             // 固定在屏幕上，表格左右滚动的框不会把它截断
    menu.style.maxHeight = Math.max(160, innerHeight - r.bottom - 14) + 'px';
    menu.style.top = r.bottom + 6 + 'px';
    menu.style.left = Math.max(8, Math.min(r.left - 6, document.documentElement.clientWidth - menu.offsetWidth - 8)) + 'px';
    move(Math.max(0, items.findIndex(x => x.now)));
    addEventListener('scroll', slid, true); addEventListener('resize', close);
  };
  btn.addEventListener('click', () => { if (menu.hidden) open(); else close(); });
  btn.addEventListener('blur', close);
  btn.addEventListener('keydown', e => {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (menu.hidden) { if (e.key === 'ArrowDown') { e.preventDefault(); open(); } return; }
    const to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: items.length - 1 }[e.key];
    if (to !== undefined) { e.preventDefault(); move(to); }
    else if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); items[at].pick(); }
    else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); }
  });
  btn.addEventListener('keyup', e => { if (e.key === ' ') e.preventDefault(); });
  return h('div', { class: 'head' }, btn, menu);
}

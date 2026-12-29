/* Pivot Bot control panel. Plain JavaScript, no build step.
   Add a tab from anywhere:  App.addTab({id:'x', title:'My tab', render(el){...}, onShow(){...}})  */
(() => {
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k.startsWith('on')) e[k] = v;
    else if (k === 'class') e.className = v;
    else if (k === 'value' || k === 'checked' || k === 'disabled' || k === 'selected') e[k] = v;
    else if (v !== false && v != null) e.setAttribute(k, v === true ? '' : v);
  }
  kids.flat().forEach(c => e.append(c instanceof Node ? c : document.createTextNode(c ?? '')));
  return e;
}
const OPS = [['decanting','Decanting'],['mixing','Mixing'],['filling','Filling'],['dehydration','Dehydration'],
  ['drying_mesh','Drying (Mesh)'],['syrup_cleaning','Syrup Cleaning'],['sheet_cling','Sheet Cling'],
  ['cutting','Cutting'],['air_drying','Air Drying']];
const DEFAULT_PROCS = OPS.map(([key, name]) => ({ key, name, optional: ['drying_mesh', 'syrup_cleaning', 'sheet_cling'].includes(key), machine: '' }));
const procs = () => App.config.processes;
const slug = s => (s || '').toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
const ICONS = {
  home: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/><path d="M10 21v-6h4v6"/>',
  keys: '<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/>',
  globe: '<circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
  boms: '<path d="M4 4h6v6H4z"/><path d="M14 5h6M14 9h4M4 14h6v6H4z"/><path d="M14 15h6M14 19h4"/>',
  box: '<path d="M3 7l9-4 9 4v10l-9 4-9-4z"/><path d="M3 7l9 4 9-4M12 11v10"/><path d="M7.5 5l9 4"/>',
  items: '<path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><polyline points="3.27 6.96 12 12.01 20.73 6.96"/><line x1="12" y1="22.08" x2="12" y2="12"/>',
  flow: '<rect x="3" y="3" width="6" height="6" rx="1"/><rect x="15" y="3" width="6" height="6" rx="1"/><rect x="9" y="15" width="6" height="6" rx="1"/><path d="M9 6h6M6 9v3a3 3 0 0 0 3 3M18 9v3a3 3 0 0 1-3 3"/>',
  rules: '<rect x="1" y="5" width="22" height="14" rx="7"/><circle cx="16" cy="12" r="3"/>',
  calendar: '<rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/>',
  updates: '<polyline points="8 17 12 21 16 17"/><line x1="12" y1="12" x2="12" y2="21"/><path d="M20.88 18.09A5 5 0 0 0 18 9h-1.26A8 8 0 1 0 3 16.29"/>',
  new: '<circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="16"/><line x1="8" y1="12" x2="16" y2="12"/>',
  run: '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
  templates: '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
  history: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
  settings: '<line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/>',
  file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/>',
  sun: '<circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/><line x1="4.2" y1="4.2" x2="5.6" y2="5.6"/><line x1="18.4" y1="18.4" x2="19.8" y2="19.8"/><line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/><line x1="4.2" y1="19.8" x2="5.6" y2="18.4"/><line x1="18.4" y1="5.6" x2="19.8" y2="4.2"/>',
  moon: '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>',
  power: '<path d="M18.36 6.64a9 9 0 1 1-12.73 0"/><line x1="12" y1="2" x2="12" y2="12"/>',
  ok: '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/>',
  warn: '<path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>',
  bad: '<circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/>',
  idle: '<circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/>',
  inbox: '<polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/><path d="M5.45 5.11L2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/>',
};
function svg(name) {
  const w = document.createElement('span');
  w.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' + (ICONS[name] || ICONS.file) + '</svg>';
  return w.firstChild;
}

/* ---------- sidebar groups (tabs not listed here, e.g. from plugins, go under "More") ---------- */
const SIDE_GROUPS = [
  { title: '', ids: ['home', 'pivot', 'run', 'history'] },
  { title: 'Work orders', ids: ['new', 'forms', 'calendar', 'templates'] },
  { title: 'Make in Pivot', ids: ['items', 'boms', 'packing'] },
  { title: 'More', ids: [] },
  { title: 'Setup', ids: ['processes', 'rules', 'settings', 'updates'], fold: true },
];
let foldShut = (() => { try { return localStorage.getItem('pivot_setup_open') !== '1'; } catch (e) { return true; } })();
function setFold(shut) {
  foldShut = shut; try { localStorage.setItem('pivot_setup_open', shut ? '0' : '1'); } catch (e) {}
  const g = document.querySelector('#tabs .side-group.fold'); if (g) { g.classList.toggle('shut', shut); if (!shut) setTimeout(() => g.scrollIntoView({ block: 'end', behavior: 'smooth' }), 30); }
}
function arrangeTabs() {
  const nav = document.querySelector('#tabs'), known = new Set(SIDE_GROUPS.flatMap(g => g.ids));
  const groups = SIDE_GROUPS.map(g => ({ ...g, ids: g.title === 'More' ? Object.keys(App.tabs).filter(id => !known.has(id)) : g.ids.filter(id => App.tabs[id]) }));
  const kids = [];
  for (const g of groups) {
    if (!g.ids.length) continue;
    const box = h('div', { class: 'side-group' + (g.fold ? ' fold' + (foldShut ? ' shut' : '') : '') });
    if (g.fold) box.append(h('button', { class: 'side-head', onclick: () => setFold(!foldShut) }, h('span', {}, g.title), h('span', { class: 'side-dot', id: 'setup-dot' }), h('span', { class: 'chev' }, '▾')));
    else if (g.title) box.append(h('div', { class: 'side-head' }, h('span', {}, g.title)));
    const list = h('div', { class: 'side-list' }); g.ids.forEach(id => list.append(App.tabs[id].btn)); box.append(list);
    if (g.fold) kids.push(h('div', { class: 'side-sep' }));
    kids.push(box);
  }
  nav.replaceChildren(...kids);
  if (App.updateDot) App.markUpdate(true);
}

const App = {
  token: window.PIVOT_TOKEN, state: {}, handlers: {}, tabs: {}, OPS, logLines: [], plan: null, config: { processes: DEFAULT_PROCS, rules: [] },
  async api(path, body) {
    const o = { headers: { 'X-Token': this.token } };
    if (body !== undefined) { o.method = 'POST'; o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(body); }
    const r = await fetch(path, o);
    return r.json();
  },
  on(t, fn) { (this.handlers[t] ||= []).push(fn); },
  emit(t, ev) { (this.handlers[t] || []).forEach(f => f(ev)); (this.handlers['*'] || []).forEach(f => f(ev)); },
  toast(msg, ms = 2800) { const t = $('#toast'); t.textContent = msg; t.classList.add('show'); clearTimeout(t._t); t._t = setTimeout(() => t.classList.remove('show'), ms); },
  confirm(title, text, ok = 'Yes', danger = false) {
    return new Promise(res => {
      const done = v => { bg.remove(); res(v); };
      const bg = h('div', { class: 'modal-bg top' }, h('div', { class: 'modal' }, h('h3', {}, title), h('pre', {}, text),
        h('div', { class: 'choices inline' }, h('button', { class: 'btn', onclick: () => done(false) }, 'Cancel'),
          h('button', { class: 'btn ' + (danger ? 'danger' : 'primary'), onclick: () => done(true) }, ok))));
      document.body.append(bg);
    });
  },
  recent: {},
  async loadRecent() {
    try { this.recent = await this.api('/api/recent'); } catch (e) { return; }
    for (const [k, vals] of Object.entries(this.recent)) {
      let dl = document.getElementById('recent-' + k);
      if (!dl) { dl = h('datalist', { id: 'recent-' + k }); document.body.append(dl); }
      dl.replaceChildren(...vals.map(v => h('option', { value: v })));
    }
  },
  markUpdate(on) { const was = this.updateDot; this.updateDot = on; if (was !== on) setTimeout(() => this.emit('update', { on }), 0); const d = document.querySelector('#setup-dot'); if (d) d.classList.toggle('on', on); const b = this.tabs.updates && this.tabs.updates.btn; if (b) b.classList.toggle('has-dot', on); },
  mode() { return $('input[name=mode]:checked').value; },
  addTab({ id, title, render, onShow, icon, after }) {
    const btn = h('button', { onclick: () => App.show(id) }, svg(icon || id), h('span', {}, title));
    const view = h('section', { class: 'view', id: 'view-' + id });
    if (after && this.tabs[after]) this.tabs[after].btn.after(btn); else $('#tabs').append(btn);
    $('#views').append(view);
    this.tabs[id] = { btn, view, onShow, title };
    render(view);
    clearTimeout(this._arr); this._arr = setTimeout(arrangeTabs, 0);
  },
  show(id) {
    if (SIDE_GROUPS.find(g => g.fold && g.ids.includes(id))) setFold(false);   // opening a Setup tab unfolds Setup
    for (const [k, t] of Object.entries(this.tabs)) { t.btn.classList.toggle('active', k === id); t.view.classList.toggle('active', k === id); }
    $('#page-title').textContent = this.tabs[id].title; document.title = 'Pivot Bot - ' + this.tabs[id].title;
    this.tabs[id].onShow && this.tabs[id].onShow();
  },
};
window.App = App;
App.h = h; App.svg = svg; App.$ = $; App.$$ = $$; App.OPS = OPS; App.procs = procs; App.slug = slug;

/* ---------- header ---------- */
function updateHeader() {
  const s = App.state, waiting = !!s.pending_ask;
  if (s.browser) App.opening = false;
  $('#pill-browser').textContent = s.browser ? 'Browser: ready' : (App.opening && s.worker !== false ? 'Browser: starting...' : 'Browser: not open');
  $('#dot-browser').className = 'dot ' + (s.browser ? 'on' : s.worker ? 'busy' : '');
  $('#pill-job').textContent = waiting ? 'Waiting for you' : (s.job === 'running' ? 'Running' : 'Idle');
  $('#dot-job').className = 'dot ' + (waiting ? 'bad' : s.job === 'running' ? 'busy' : '');
  $('#stop-wrap').classList.toggle('hidden', s.job !== 'running');
  if (s.job !== 'running') $('#stop-menu').classList.add('hidden');
  const opening = !s.browser && App.opening && s.worker !== false;
  $('#btn-open').className = 'pchip' + (s.browser ? ' on' : opening ? ' busy' : '');
  $('#btn-open-text').textContent = s.browser ? 'Pivot open' : opening ? 'Opening Pivot...' : 'Pivot closed: open it';
  $('#btn-open').title = s.browser ? 'The Pivot browser is open' + (App.tabs.pivot ? ' (click to show it)' : '') : 'Open the Pivot browser';
  drawRunbar();
  App.emit('state', s);
}
// ---- loud sound on every materials check (toggle in the top bar; saved in settings)
const Sound = {
  on: true, ctx: null,
  unlock() { try { this.ctx ||= new (window.AudioContext || window.webkitAudioContext)(); if (this.ctx.state === 'suspended') this.ctx.resume(); } catch (e) {} },
  clip: null, playingUntil: 0, gen: 0,
  async loadClip() {                                    // your own sound; none chosen -> null, and play() rings the built-in alarm
    if (this.clip || !this.ctx) return this.clip;
    const gen = this.gen;                               // the sound changed while this was loading: drop the old one
    let clip = null;
    try { const r = await fetch('/sound?v=' + Date.now(), { cache: 'no-store' }); if (!r.ok) throw r.status; clip = await this.ctx.decodeAudioData(await r.arrayBuffer()); } catch (e) {}
    if (gen !== this.gen) return this.loadClip();
    return (this.clip = clip);
  },
  cur: null,
  stop() { try { if (this.cur) this.cur.stop(); } catch (e) {} this.cur = null; this.playingUntil = 0; },   // silence it now
  reload() { this.stop(); this.clip = null; this.gen++; },
  async play() {
    this.unlock(); const c = this.ctx; if (!c) return;
    if (c.currentTime < this.playingUntil) return;      // still playing: do not stack them
    const clip = await this.loadClip();
    if (clip) { const src = c.createBufferSource(); src.buffer = clip; src.connect(c.destination); src.start(); this.cur = src; src.onended = () => { if (this.cur === src) this.cur = null; }; this.playingUntil = c.currentTime + clip.duration; return; }
    this.beep();
  },
  beep() {                                              // the default alarm (also if your file cannot be loaded)
    const c = this.ctx; if (!c) return;
    const t0 = c.currentTime + 0.05, out = c.createGain(); out.gain.value = 1; out.connect(c.destination);
    for (let i = 0; i < 6; i++) {                       // 3 x two-tone alarm, about 1.8 s
      const o = c.createOscillator(), g = c.createGain(), t = t0 + i * 0.3;
      o.type = 'square'; o.frequency.value = i % 2 ? 660 : 990;
      g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(0.9, t + 0.02);
      g.gain.setValueAtTime(0.9, t + 0.24); g.gain.exponentialRampToValueAtTime(0.0001, t + 0.28);
      o.connect(g); g.connect(out); o.start(t); o.stop(t + 0.3);
    }
  },
  draw() { const b = $('#btn-sound'); if (b) { b.textContent = this.on ? '🔔' : '🔕'; b.classList.toggle('off', !this.on); b.title = this.on ? 'Sound on for materials checks (click to turn off)' : 'Sound off (click to turn on)'; } },
};

App.sound = Sound;
document.addEventListener('pointerdown', () => Sound.unlock(), { once: true });   // browsers allow sound only after a click
(async () => { try { const s = await App.api('/api/settings'); Sound.on = s.sound_alerts !== false; } catch (e) {} Sound.draw(); })();
$('#btn-sound').onclick = async () => {
  Sound.on = !Sound.on; Sound.draw(); if (Sound.on) Sound.play(); else Sound.stop();
  await App.api('/api/settings', { sound_alerts: Sound.on }); App.toast(Sound.on ? 'Sound on: plays on every materials check' : 'Sound off');
};
App.on('job', ev => { if (ev.state !== 'running') Sound.stop(); });   // the run ended: no more alarm
App.on('sound', ev => {                                 // a new sound was chosen (any window): use it from now on, also mid-run
  const wasPlaying = !!Sound.cur; Sound.reload();
  if (wasPlaying && Sound.on) Sound.play();             // the alarm was going: carry on with the new sound
});
App.on('alert', ev => {
  if (ev.kind === 'materials_ok') { Sound.stop(); App.toast('Materials approved: the bot goes on', 5000); return; }
  if (ev.kind && ev.kind !== 'materials') return;
  if (!Sound.on || (ev.at && Date.now() / 1000 - ev.at > 15)) return;   // old events replayed on reconnect: stay quiet
  Sound.play();
});
/* ---------- keyboard shortcuts ---------- */
const START_BTN = { new: '#btn-start', items: '#items-start', boms: '#bom-start', packing: '#pack-start', calendar: '#cal-sync' };
const activeTab = () => Object.keys(App.tabs).find(k => App.tabs[k].view.classList.contains('active'));
const sideOrder = () => [...document.querySelectorAll('#tabs .side-list > button')].map(b => Object.keys(App.tabs).find(k => App.tabs[k].btn === b)).filter(Boolean);
function showKeys() {
  const order = sideOrder().slice(0, 9).map((id, i) => `Alt+${i + 1}   ${App.tabs[id].title}`).join('\n');
  App.confirm('Keyboard shortcuts', `Ctrl+Enter   Start (on New work order, Items, BOMs, Packing; Sync on Calendar)\nEsc          Stop the run (asks first)\n\nIn a question from the bot: 1-9 picks a numbered answer, Enter the first answer, Esc = later\nCtrl+/       this list\n\n${order}\n\nIn the Pivot tab your keys go to Pivot: click outside the picture first.`, 'OK');
}
document.addEventListener('keydown', e => {
  if (e.target.closest && e.target.closest('.pv-stage')) return;                 // typing into Pivot
  if (document.querySelector('.modal-bg:not(.hidden)')) return;                   // a question / dialog is open
  const ctrl = e.ctrlKey || e.metaKey;
  if (ctrl && e.key === 'Enter') {
    const sel = START_BTN[activeTab()], b = sel && $(sel);
    if (!b) return;
    e.preventDefault();
    if (b.disabled) App.toast(b.title || 'Not ready yet', 4000); else b.click();
  } else if (e.key === 'Escape' && App.state.job === 'running') {
    e.preventDefault();
    App.confirm('Stop the run?', 'The bot stops at the next safe point (same as the Stop button).', 'Stop', true).then(y => { if (y) App.api('/api/stop', {}); });
  } else if (e.altKey && !ctrl && /^Digit[1-9]$/.test(e.code)) {
    const id = sideOrder()[+e.code.slice(5) - 1]; if (id) { e.preventDefault(); App.show(id); }
  } else if (ctrl && (e.key === '/' || e.code === 'Slash')) { e.preventDefault(); showKeys(); }
});
App.showKeys = showKeys;
App.loadRecent();
App.on('job', ev => { if (ev.state === 'running') setTimeout(() => App.loadRecent(), 300); });
App.on('error', ev => { if (ev.text) App.toast(ev.text, 9000); updateHeader(); });
App.on('clipboard', ev => {
  if (ev.ok) App.toast(`Debug files copied (${ev.files.length}): paste them into the chat with Ctrl+V`, 7000);
  else App.toast('Could not copy the debug files: ' + ev.error + (ev.folder ? ' (they are in ' + ev.folder + ')' : ''), 8000);
});
$('#btn-open').onclick = async () => {
  if (App.state.browser) { if (App.tabs.pivot) App.show('pivot'); return; }
  App.opening = true; updateHeader(); const r = await App.api('/api/open_browser', {}); if (r.ok === false) App.opening = false; else if (r.window !== 'outside' && App.tabs.pivot) App.show('pivot'); if (r.ok === false) App.toast(r.error); else App.toast('Opening the Pivot browser...'); };
$('#btn-stop').onclick = () => App.api('/api/stop', {});
$('#btn-more').onclick = e => { e.stopPropagation(); $('#stop-menu').classList.toggle('hidden'); };
document.addEventListener('click', () => { const m = $('#stop-menu'); if (m) m.classList.add('hidden'); });
App.forceStop = async () => {
  if (!(await App.confirm('Force stop?', 'This kills the bot and closes its browser immediately.\nA work order may be left half-entered (you can open it and use Resume).', 'Force stop', true))) return;
  await App.api('/api/force_stop', {});
};
$('#btn-force').onclick = () => App.forceStop();
async function quitApp() {
  if (!(await App.confirm('Quit Pivot Bot?', 'This stops the bot and closes its browser.' + (App.state.job === 'running' ? '\n\nA run is in progress and will be stopped.' : ''), 'Quit', true))) return;
  try { await App.api('/api/shutdown', {}); } catch (e) {}
  setTimeout(() => { try { window.close(); } catch (e) {} }, 800);
  document.body.innerHTML = '<p style="padding:60px;font:17px system-ui;text-align:center">Pivot Bot has quit. You can close this window.</p>';
}
$('#btn-quit').append(svg('power')); $('#btn-quit').onclick = quitApp;
{ const k = h('button', { class: 'icon-btn', id: 'btn-keys', title: 'Keyboard shortcuts (Ctrl+/)', onclick: () => App.showKeys() }, svg('keys')); $('#btn-theme').before(k); }
const setTheme = t => { document.documentElement.dataset.theme = t; localStorage.setItem('pivot_theme', t); const b = $('#btn-theme'); b.replaceChildren(svg(t === 'dark' ? 'sun' : 'moon')); };
$('#btn-theme').onclick = () => setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
setTheme(document.documentElement.dataset.theme);
window.addEventListener('beforeunload', e => { if (App.state.job === 'running') { e.preventDefault(); e.returnValue = ''; } });
// the Ask/Auto switch: the default for new runs, and it also switches a run that is going on (no need to stop it)
App.setModeRadio = m => { const r = $(`input[name=mode][value=${m}]`); if (r) r.checked = true; try { localStorage.setItem('pivot_mode', m); } catch (e) {} };
App.switchLive = async auto => { const r = await App.api('/api/job/mode', { auto }); if (!r.ok) App.toast(r.error, 4000); };
$$('input[name=mode]').forEach(r => r.onchange = () => {
  try { localStorage.setItem('pivot_mode', App.mode()); } catch (e) {}
  if (App.state.job === 'running' && !!App.state.auto !== (App.mode() === 'auto')) App.switchLive(App.mode() === 'auto');
});

/* ---------- live events ---------- */
function connect() {
  const es = new EventSource('/api/events?token=' + encodeURIComponent(App.token));
  let lostAt = null, tick = null;
  es.onopen = () => { lostAt = null; clearInterval(tick); $('#conn').classList.add('hidden'); App.emit('reset', {}); };
  es.onerror = () => {
    if (!lostAt) lostAt = Date.now();
    clearInterval(tick);
    let n = 0;
    tick = setInterval(async () => {
      const c = $('#conn'); c.classList.remove('hidden'); c.textContent = Date.now() - lostAt > 10000 ? 'The Pivot Bot app has been closed. Start it again to continue (you can close this window).' : 'Connection to the app was lost. Reconnecting...';
      if (++n % 2) return;
      // restarted (update / phone "restart"): a new app answers with a new key, so this window reloads to reconnect
      try { const p = await (await fetch('/api/ping', { cache: 'no-store' })).json(); if (p.app === 'pivot-bot' && App.pid && p.pid !== App.pid) { c.textContent = 'Pivot Bot restarted: reconnecting...'; location.reload(); } } catch (e) {}
    }, 1000);
  };
  es.onmessage = m => {
    const ev = JSON.parse(m.data);
    if (ev.type === 'worker') { App.state.worker = !!ev.ready; if (!ev.ready) { App.state.browser = false; App.state.job = 'idle'; App.state.pending_ask = null; } }
    if (ev.type === 'browser') { App.state.browser = !!ev.ready; App.opening = false; }
    if (ev.type === 'job') { App.state.job = ev.state === 'running' ? 'running' : 'idle'; if (ev.state !== 'running') App.state.pending_ask = null; else App.state.auto = !!ev.auto; }
    if (ev.type === 'mode') { App.state.auto = !!ev.auto; App.setModeRadio(ev.auto ? 'auto' : 'ask'); drawRunbar(); App.toast(ev.auto ? 'Now in Auto mode: no questions before saving' : 'Now in Ask mode: the bot asks before each save', 3000); }
    if (ev.type === 'ask') { App.state.pending_ask = ev; showAsk(ev); }
    if (ev.type === 'ask_closed') { App.state.pending_ask = null; closeAsk(ev.id); }
    updateHeader();
    App.emit(ev.type, ev);
  };
}

/* ---------- questions from the bot ---------- */
/* ---------- small helpers for forms ---------- */
App.why = (btn, text) => {                    // a visible reason under a greyed-out Start button
  if (!btn) return;
  let w = btn.parentElement && btn.parentElement.nextElementSibling;
  if (!w || !w.classList.contains('why')) { w = h('div', { class: 'why' }); btn.parentElement.after(w); }
  w.textContent = btn.disabled && text ? text : '';
};
App.tidyHints = root => {                     // long help text: first sentence + "more"
  root.querySelectorAll('.hint:not([data-tidy])').forEach(el => {
    el.dataset.tidy = '1';
    const full = el.textContent.trim();
    if (full.length < 95 || el.children.length) return;
    const m = full.match(/^(.{20,110}?[.:])\s/);
    if (!m) return;
    const short = h('span', {}, m[1] + ' '), rest = h('span', { class: 'hidden' }, full.slice(m[1].length));
    const more = h('a', { href: '#', class: 'more' }, 'more');
    more.onclick = e => { e.preventDefault(); const open = rest.classList.toggle('hidden'); more.textContent = open ? 'more' : 'less'; };
    el.replaceChildren(short, rest, ' ', more);
  });
};

/* ---------- run bar: what is going on, on every tab ---------- */
const JOB_NAMES = { new: 'New work order', resume: 'Resuming a work order', items: 'Creating items', bom: 'Making a BOM', pack: 'Packing', form: 'WhatsApp form', undo: 'Deleting items (undo)', rename: 'Renaming items' };
App.job = { mode: '', last: '', sync: '' };
App.on('job', ev => { if (ev.state === 'running') App.job = { mode: ev.mode || 'new', last: '', sync: App.job.sync }; drawRunbar(); });
App.on('log', ev => { const l = (ev.line || '').replace(/^\[[\d:]+\]\s*/, '').trim(); if (l && App.state.job === 'running') { App.job.last = l; drawRunbar(); } });
App.on('sync', ev => { App.job.sync = ev.state === 'running' ? (ev.text || 'Syncing the calendar...') : ''; drawRunbar(); });
function drawRunbar() {
  const bar = $('#runbar'); if (!bar) return;
  const s = App.state, ask = s.pending_ask, run = s.job === 'running', sync = App.job.sync;
  if (!ask && !run && !sync) { bar.className = 'runbar hidden'; return; }
  const watch = h('button', { class: 'btn small', onclick: () => App.show('run') }, 'Watch');
  if (ask) {
    const q = String(ask.text || '').split('\n')[0].slice(0, 140);
    bar.className = 'runbar ask';
    bar.replaceChildren(h('b', {}, 'The bot needs you'), h('span', { class: 'grow' }, q),
      h('button', { class: 'btn small primary', onclick: () => openAsk() }, 'Answer'), watch);
  } else if (run) {
    bar.className = 'runbar run';
    const auto = !!s.auto;
    const modeBtn = h('button', { class: 'btn small mode-chip' + (auto ? ' auto' : ''), title: auto ? 'Running in Auto mode: click to switch to Ask (the bot asks before each save)' : 'Running in Ask mode: click to switch to Auto (no questions before saving)',
      onclick: () => App.switchLive(!auto) }, auto ? 'Auto  ⇄' : 'Ask  ⇄');
    bar.replaceChildren(h('span', { class: 'spin' }), h('b', {}, JOB_NAMES[App.job.mode] || 'Running'), h('span', { class: 'grow' }, App.job.last.slice(0, 150)),
      modeBtn, watch, h('button', { class: 'btn small warn', onclick: () => App.api('/api/stop', {}) }, 'Stop'));
  } else {
    bar.className = 'runbar run';
    bar.replaceChildren(h('span', { class: 'spin' }), h('b', {}, 'Calendar'), h('span', { class: 'grow' }, sync.slice(0, 150)));
  }
}
App.drawRunbar = drawRunbar;

/* ---------- questions from the bot: number keys, Enter, Later ---------- */
function closeAsk(id) { $$('.modal-bg.ask').forEach(m => { if (id == null || m.dataset.id == id) m.remove(); }); }
function openAsk() {
  const m = $('.modal-bg.ask');
  if (m) { m.classList.remove('hidden'); const i = m.querySelector('input'); (i || m.querySelector('.modal')).focus(); }
  else if (App.state.pending_ask) showAsk(App.state.pending_ask);
}
function showAsk(ev) {
  closeAsk(ev.id);
  const answer = async v => { closeAsk(ev.id); App.state.pending_ask = null; updateHeader(); await App.api('/api/answer', { id: ev.id, value: v }); };
  const titles = { confirm: 'Please confirm', manual: 'Your action is needed', choice: 'Choose one', text: 'Your input is needed' };
  const long = ev.kind === 'choice';
  const choices = ev.choices || [];
  const hasNums = choices.some(([v]) => /^\d$/.test(v)), enterOk = choices.length && !hasNums;   // Enter = first answer, unless it is a numbered list
  const btns = choices.map(([v, l], i) => h('button', { class: 'btn' + (i === 0 && enterOk ? ' primary' : ''), onclick: () => answer(v) },
    ev.kind === 'choice' && v !== 'q' ? `${v})  ${l}` : l));
  const who = JOB_NAMES[App.job.mode] ? h('div', { class: 'ask-who' }, JOB_NAMES[App.job.mode]) : '';
  const kids = [who, h('h3', {}, titles[ev.kind] || 'Question'), h('pre', {}, ev.text)];
  let box;
  if (ev.allow_text) {
    box = h('input', { type: 'text', placeholder: ev.placeholder || 'Type it here', value: ev.default || '' });
    box.onkeydown = e => { if (e.key === 'Enter' && box.value.trim()) { e.stopPropagation(); answer(box.value.trim()); } };
    kids.push(h('div', { class: 'field' }, box, h('button', { class: 'btn primary', onclick: () => box.value.trim() && answer(box.value.trim()) }, 'Use this')));
  }
  kids.push(h('div', { class: 'choices' + (long ? '' : ' inline') }, btns));
  const bg = h('div', { class: 'modal-bg ask', 'data-id': ev.id });
  const later = h('button', { class: 'btn small', title: 'Hide this for now; answer it from the bar at the top (Esc)', onclick: () => bg.classList.add('hidden') }, 'Later');
  kids.push(h('div', { class: 'ask-foot' }, h('span', { class: 'hint' }, (hasNums ? 'Press 1-9 to choose. ' : '') + (enterOk ? 'Enter = ' + choices[0][1] + '. ' : '') + 'Esc = later.'), later));
  const modal = h('div', { class: 'modal', tabindex: '-1' }, kids);
  bg.append(modal);
  bg.addEventListener('keydown', e => {
    // in the text box: a number picks that choice only while the box is still empty (else it is typed)
    if (e.target === box && !(box.value === '' && /^[1-9]$/.test(e.key) && choices.some(([v]) => v === e.key))) return;
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); bg.classList.add('hidden'); }
    else if (/^[1-9]$/.test(e.key) && choices.some(([v]) => v === e.key)) { e.preventDefault(); e.stopPropagation(); answer(e.key); }
    else if (e.key === 'Enter' && enterOk) { e.preventDefault(); e.stopPropagation(); answer(choices[0][0]); }
  });
  document.body.append(bg);
  (box || modal).focus();
}

/* ---------- tab: New work order ---------- */
const defaultUI = () => ({ item: '', bom: '', date: '', qty: '', batch: '', weights: [{ name: '', w: '' }], pury: '', trays: '', diff: '', diffOther: '',
  outputs: [{ k: 'cutting', v: '' }, { k: 'air_drying', v: '' }], optional: [], machines: [] });
let UI = Object.assign(defaultUI(), JSON.parse(localStorage.getItem('pivot_ui') || '{}'));
let planTimer = null;

App.fillNew = (src, note) => {
  const code = String(src.item || '').split(/\s+[—–]\s+/)[0].trim();
  UI = Object.assign(defaultUI(), { item: code, bom: src.bom || '', qty: src.qty || '' });
  try { localStorage.setItem('pivot_ui', JSON.stringify(UI)); } catch (e) {}
  const v = $('#view-new'); if (v) { v.innerHTML = ''; renderNew(v); checkPlan(); }
  App.show('new'); App.toast(note || 'Filled in: add the date and the numbers from the new sheet', 6000);
};
// Calendar: a new, empty work order with the date already set
App.newOnDate = date => {
  UI = Object.assign(defaultUI(), { date });
  try { localStorage.setItem('pivot_ui', JSON.stringify(UI)); } catch (e) {}
  const v = $('#view-new'); if (v) { v.innerHTML = ''; renderNew(v); checkPlan(); }
  App.show('new'); App.toast('Date set to ' + new Date(date + 'T00:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }) + ': fill in the rest from the sheet', 5000);
};
// "Import from the open work order": the bot read Pivot's open work order; put its values in the form
App.on('wo_read', async ev => {
  if (ev.error) return App.toast(ev.error, 7000);
  const d = ev.data || {}, done = (d.steps || []).filter(s => s.state === 'completed').map(s => s.name);
  const known = new Set(((App.config || {}).processes || []).map(p => p.key));
  const outs = (d.outputs || []).filter(o => !known.size || known.has(o.k));
  const skipped = (d.outputs || []).filter(o => known.size && !known.has(o.k)).map(o => o.name);
  if (!(await App.confirm('Fill the form from ' + (d.doc || 'the open work order') + '?',
    `Item: ${d.item_full || d.item || '-'}\nBOM: ${d.bom || '-'}\nDate: ${d.date || '-'}\nPlanned qty: ${d.qty || '-'}\n`
    + (outs.length ? '\nOutputs of the steps already done:\n' + outs.map(o => `  ${o.name}: ${o.v}`).join('\n') : '\nNo step is completed yet.')
    + (skipped.length ? '\n\nNot in your Processes list (left out): ' + skipped.join(', ') : '')
    + '\n\nThis replaces what is in the form now.', 'Fill the form'))) return;
  UI = Object.assign(defaultUI(), { item: d.item || '', bom: d.bom || '', date: d.date || '', qty: d.qty || '',
    outputs: outs.length ? outs.map(o => ({ k: o.k, v: o.v })) : defaultUI().outputs });
  try { localStorage.setItem('pivot_ui', JSON.stringify(UI)); } catch (e) {}
  const v = $('#view-new'); if (v) { v.innerHTML = ''; renderNew(v); checkPlan(); }
  App.show('new'); App.toast(`Filled from ${d.doc || 'the open work order'}` + (done.length ? `: ${done.length} step(s) already done` : ''), 5000);
});
function toRaw(ui) {
  const named = ui.weights.some(r => r.name.trim());
  const hw = named
    ? ui.weights.filter(r => r.name.trim() || r.w.trim()).map(r => r.name.trim() ? r.name.trim().replace(/\s+/g, '_') + '=' + r.w.trim() : r.w.trim()).join(' ')
    : ui.weights.map(r => r.w.trim()).filter(Boolean).join(', ');
  const pairs = rows => Object.fromEntries(rows.filter(r => r.k && r.v.trim()).map(r => [r.k, r.v.trim()]));
  return { production_item: ui.item, bom: ui.bom, date: ui.date, quantity: ui.qty, batch: ui.batch,
    sheet: { homogenizer_weights: hw, total_pury: ui.pury, total_trays: ui.trays, difference: ui.diff === 'other' ? ui.diffOther : ui.diff },
    outputs: pairs(ui.outputs), run_optional: ui.optional, machines: pairs(ui.machines) };
}
function isoDate(s) {
  if (!s) return '';
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return s;
  const m = s.match(/^(\d{1,2})[\/.-](\d{1,2})[\/.-](\d{2,4})$/);
  if (m) return `${m[3].length === 2 ? '20' + m[3] : m[3]}-${m[2].padStart(2, '0')}-${m[1].padStart(2, '0')}`;
  const d = new Date(s); return isNaN(d) ? '' : d.toISOString().slice(0, 10);
}
function fromEngine(d) {
  const ui = defaultUI(); const sh = d.sheet || {};
  ui.item = d.production_item || ''; ui.bom = d.bom || ''; ui.date = isoDate(d.date || ''); ui.qty = d.quantity || ''; ui.batch = d.batch || '';
  const hw = sh.homogenizer_weights;
  ui.weights = Array.isArray(hw) ? [{ name: '', w: hw.join(', ') }] : (hw && typeof hw === 'object') ? Object.entries(hw).map(([n, w]) => ({ name: n, w: w.join(', ') })) : [{ name: '', w: '' }];
  ui.pury = sh.total_pury || ''; ui.trays = sh.total_trays || '';
  const df = (sh.difference || '').toString();
  ui.diff = !df ? '' : /^(no|nil|none)$/i.test(df) ? 'No' : 'other'; ui.diffOther = ui.diff === 'other' ? df : '';
  const fmtv = v => typeof v === 'object' ? Object.entries(v).map(([a, b]) => a + '=' + b).join(', ') : String(v);
  const outs = Object.entries(d.outputs || {}).map(([k, v]) => ({ k, v: fmtv(v) }));
  for (const k of ['cutting', 'air_drying']) if (!outs.find(o => o.k === k)) outs.push({ k, v: '' });
  ui.outputs = outs; ui.optional = d.run_optional || [];
  ui.machines = Object.entries(d.machines || {}).map(([k, v]) => ({ k, v }));
  return ui;
}

function renderNew(view) {
  const save = () => { localStorage.setItem('pivot_ui', JSON.stringify(UI)); clearTimeout(planTimer); planTimer = setTimeout(checkPlan, 450); };
  const field = (label, key, attrs = {}, hint) => {
    const i = h('input', Object.assign({ type: 'text', value: UI[key] }, attrs));
    i.oninput = () => { UI[key] = i.value; save(); };
    return h('label', { class: 'field' }, h('span', {}, label), i, hint ? h('div', { class: 'hint' }, hint) : '');
  };
  const rowsEditor = (arr, spec) => {
    const box = h('div', { class: 'rows' });
    const draw = () => {
      box.innerHTML = '';
      arr().forEach((r, idx) => {
        const a = spec.opSelect
          ? h('select', {}, [...procs().map(p => h('option', { value: p.key, selected: r.k === p.key }, p.name)), ...(procs().some(p => p.key === r.k) ? [] : [h('option', { value: r.k, selected: true }, r.k + ' (not in your process list)')])])
          : h('input', { type: 'text', placeholder: spec.ph1, value: r.name });
        if (spec.opSelect) a.onchange = () => { r.k = a.value; save(); }; else a.oninput = () => { r.name = a.value; save(); };
        const b = h('input', { type: 'text', placeholder: spec.ph2, value: spec.opSelect ? r.v : r.w });
        b.oninput = () => { if (spec.opSelect) r.v = b.value; else r.w = b.value; save(); };
        box.append(h('div', { class: 'row' }, a, b, h('button', { title: 'Remove', onclick: () => { arr().splice(idx, 1); if (!arr().length && spec.keepOne) arr().push(spec.blank()); draw(); save(); } }, '×')));
      });
      box.append(h('button', { class: 'btn small', onclick: () => { arr().push(spec.blank()); draw(); save(); } }, spec.add));
    };
    draw(); return box;
  };
  const diffSel = h('select', {}, [['', '(not given)'], ['No', 'No'], ['other', 'A number / other...']].map(([v, l]) => h('option', { value: v, selected: UI.diff === v }, l)));
  const diffOther = h('input', { type: 'text', placeholder: 'the number written there', value: UI.diffOther, style: UI.diff === 'other' ? '' : 'display:none;margin-top:6px' });
  diffSel.onchange = () => { UI.diff = diffSel.value; diffOther.style.display = UI.diff === 'other' ? '' : 'none'; save(); };
  diffOther.oninput = () => { UI.diffOther = diffOther.value; save(); };
  const dateIn = h('input', { type: 'date', value: UI.date });
  dateIn.oninput = () => { UI.date = dateIn.value; save(); };
  const checks = h('div', { class: 'checks' }, procs().filter(p => p.optional).map(p => { const k = p.key;
    const c = h('input', { type: 'checkbox', checked: UI.optional.includes(k) });
    c.onchange = () => { UI.optional = c.checked ? [...new Set([...UI.optional, k])] : UI.optional.filter(x => x !== k); save(); };
    return h('label', {}, c, p.name);
  }));
  const tplName = h('input', { type: 'text', placeholder: 'Template name, e.g. Mango Chaunsa' });
  const fileIn = h('input', { type: 'file', accept: '.txt,.text', style: 'display:none' });
  fileIn.onchange = async () => {
    const f = fileIn.files[0]; if (!f) return;
    const r = await App.api('/api/import_text', { text: await f.text() });
    if (!r.ok) return App.toast('Import problem: ' + r.error, 6000);
    UI = fromEngine(r.data); localStorage.setItem('pivot_ui', JSON.stringify(UI)); view.innerHTML = ''; renderNew(view); checkPlan(); App.toast('Imported ' + f.name); fileIn.value = '';
  };
  const left = h('div', {},
    h('div', { class: 'card' }, h('h3', {}, 'Work order', h('span', { class: 'grow' }),
        h('button', { class: 'btn small', id: 'wo-import', title: 'Fill these boxes from the work order that is open in the Pivot browser (item, BOM, date, quantity, outputs of the steps already done)',
          onclick: async () => { const r = await App.api('/api/wo/import', {}); if (!r.ok) return App.toast(r.error, 5000); App.toast('Reading the open work order in Pivot...', 3000); } }, 'Import from the open work order')),
      field('Production item', 'item', { placeholder: 'e.g. SFG037 (code or full name)', list: 'recent-item', autocomplete: 'off' }),
      field('BOM', 'bom', { placeholder: 'blank = choose from Pivot\'s BOM list', list: 'recent-wo_bom', autocomplete: 'off' }, 'Blank: if Pivot offers several BOMs the bot shows a numbered list to choose from (in Auto mode too).'),
      h('div', { class: 'two' },
        h('label', { class: 'field' }, h('span', {}, 'Document date'), h('div', { style: 'display:flex;gap:6px' }, dateIn, h('button', { class: 'btn small', onclick: () => { UI.date = new Date().toISOString().slice(0, 10); dateIn.value = UI.date; save(); } }, 'Today'))),
        field('Planned quantity', 'qty', { type: 'number', placeholder: 'blank = scaled by drums' }, 'Blank: the BOM quantity is scaled by drums entered / drums the BOM is for.')),
      field('Batch number', 'batch', { placeholder: 'goes in Remarks (blank = the bot asks)', autocomplete: 'off' }, 'Every new work order gets its batch number in Remarks.')),
    h('div', { class: 'card' }, h('h3', {}, 'Numbers from the paper sheet', h('small', {}, 'Ignore the Drum Details box')),
      h('div', { class: 'field' }, h('span', {}, 'Homogenizer weights (top-right box, pulp row)'),
        rowsEditor(() => UI.weights, { ph1: 'Item (only if several, e.g. Plum Pulp)', ph2: 'weights, e.g. 179.98, 180.23', add: '+ Add another item', blank: () => ({ name: '', w: '' }), keepOne: true }),
        h('div', { class: 'hint' }, 'One item: leave the name empty. Several items: one row each. Each becomes its own Decanting output (sum, capped at 200 per drum).')),
      h('div', { class: 'three' }, field('Total pury', 'pury', { placeholder: 'one number' }), field('Total trays', 'trays', { placeholder: 'e.g. 846' }),
        h('label', { class: 'field' }, h('span', {}, 'Difference (After Flipping)'), diffSel, diffOther))),
    h('div', { class: 'card' }, h('h3', {}, 'Outputs you give yourself', h('small', {}, 'beats the sheet rules')),
      rowsEditor(() => UI.outputs, { opSelect: true, ph2: '500   or   Item=400, Item2=90', add: '+ Add an output', blank: () => ({ k: 'decanting', v: '' }) }),
      h('div', { class: 'hint' }, 'Cutting and Air Drying always come from you. If a step makes several items, write Item=number pairs.')),
    h('div', { class: 'card' }, h('h3', {}, 'Optional steps to run', h('small', {}, 'unticked = skipped')), checks, h('div', { class: 'hint' }, 'For a ticked step also add its output above.')),
    h('div', { class: 'card' }, h('h3', {}, 'Machines', h('small', {}, 'optional')),
      rowsEditor(() => UI.machines, { opSelect: true, ph2: 'MC-05, 5, or mixer 2', add: '+ Choose a machine for a step', blank: () => ({ k: 'mixing', v: '' }) }),
      h('div', { class: 'hint' }, 'Without a choice the bot picks a free machine of the right type and tries the next one if refused.')),
    h('div', { class: 'card' }, h('h3', {}, 'Templates and files'),
      h('div', { style: 'display:flex;gap:6px;margin-bottom:8px' }, tplName, h('button', { class: 'btn', onclick: async () => { if (!tplName.value.trim()) return App.toast('Give the template a name'); const r = await App.api('/api/templates/save', { name: tplName.value, data: { ui: UI } }); App.toast('Saved template ' + r.name); App.emit('templates', {}); } }, 'Save as template')),
      h('div', { style: 'display:flex;gap:6px' },
        h('button', { class: 'btn', onclick: () => fileIn.click() }, 'Import text file...'),
        h('button', { class: 'btn', onclick: async () => { const r = await App.api('/api/export_text', { data: toRaw(UI) }); if (!r.ok) return App.toast(r.error, 5000); const a = h('a', { href: URL.createObjectURL(new Blob([r.text])), download: 'work_order.txt' }); a.click(); } }, 'Export as text file'),
        h('button', { class: 'btn', onclick: () => { UI = defaultUI(); localStorage.setItem('pivot_ui', JSON.stringify(UI)); view.innerHTML = ''; renderNew(view); checkPlan(); } }, 'Clear form')), fileIn));
  setTimeout(() => App.tidyHints(view), 0);
  const startBtn = h('button', { class: 'btn primary', id: 'btn-start', onclick: () => go('new') }, 'Start new work order');
  const resumeBtn = h('button', { class: 'btn', id: 'btn-resume', onclick: () => go('resume') }, 'Resume open work order');
  const right = h('div', { class: 'preview' }, h('div', { class: 'card' }, h('h3', {}, 'Plan', h('small', {}, 'what the bot will do')), h('div', { id: 'plan-box' }, 'Fill in the form...'),
    h('div', { style: 'display:flex;gap:8px;margin-top:12px;flex-wrap:wrap' }, startBtn, resumeBtn),
    h('div', { class: 'hint' }, 'New: the bot opens a new work order in Pivot by itself. Resume: open the released work order first.')));
  view.append(h('div', { class: 'grid' }, left, right));
  if (!renderNew.bound) { App.on('state', gate); renderNew.bound = true; } gate();
}
function gate() {
  const ok = App.plan && App.plan.ok && App.state.browser && App.state.job !== 'running';
  const why = App.state.job === 'running' ? 'A run is going on: wait for it to finish.' : !(App.plan && App.plan.ok) ? 'Fill in the form: the Plan says what is missing (red box).'
    : !App.state.browser ? 'Open the Pivot browser first (top right: "Pivot closed").' : '';
  const a = $('#btn-start'), b = $('#btn-resume'); if (a) { a.disabled = !ok; a.title = why; App.why(a, why); }
  const imp = $('#wo-import'); if (imp) imp.disabled = !App.state.browser || App.state.job === 'running';
  // Resume does not need the form: the work order is already in Pivot (missing step numbers are asked for)
  if (b) { const okR = App.state.browser && App.state.job !== 'running'; b.disabled = !okR; b.title = okR ? 'Open the work order in Pivot first; the bot goes on from the first step that is not done' : why; }
}
async function checkPlan() {
  const box = $('#plan-box'); if (!box) return;
  const r = await App.api('/api/plan', { data: toRaw(UI) }); App.plan = r; box.innerHTML = '';
  if (!r.ok) { box.append(h('div', { class: 'err' }, r.error)); gate(); return; }
  const p = r.plan;
  box.append(h('div', { class: 'kv' }, h('b', {}, 'Item'), p.item, h('b', {}, 'BOM'), p.bom || 'you choose from Pivot\'s list (Auto: Pivot default)', h('b', {}, 'Date'), p.date, h('b', {}, 'Drums entered'), p.drums ? String(p.drums) : 'unknown (no weights)', h('b', {}, 'Quantity'), p.qty || p.qty_note));
  const rows = p.ops.map(o => h('tr', {}, h('td', {}, o.code), h('td', {}, o.name),
    h('td', {}, h('span', { class: 'chip ' + o.action }, o.action === 'nodata' ? 'ASKS YOU' : o.action.toUpperCase())),
    h('td', {}, o.output || '', h('div', { class: 'src' }, o.action === 'run' ? (o.machine ? 'machine ' + o.machine + ' - ' : 'auto machine - ') + o.source : o.source)))); 
  box.append(h('table', { class: 'plan' }, h('thead', {}, h('tr', {}, ['', 'Step', '', 'Output'].map(x => h('th', {}, x)))), h('tbody', {}, rows)));
  p.notes.forEach(n => box.append(h('div', { class: 'note' }, n)));
  p.warnings.forEach(n => box.append(h('div', { class: 'note' }, 'Warning: ' + n)));
  if (p.ops.some(o => o.bom_rule_pending)) box.append(h('div', { class: 'note' }, "Decanting rule 'not used if the BOM name contains cutting' is checked once the BOM is known."));
  App.lastPlan = p; App.emit('plan', p); gate();
}
async function go(mode) {
  const r = await App.api('/api/plan', { data: toRaw(UI), mode });
  if (!r.ok) return App.toast(r.error, 6000);
  const need = r.plan.ops.filter(o => o.action === 'nodata').map(o => o.name);
  const body = mode === 'new' ? `${r.plan.item}   -   BOM: ${r.plan.bom || 'you choose'}   -   ${r.plan.date}\nQuantity: ${r.plan.qty || r.plan.qty_note}`
    : 'The work order open in Pivot: the bot goes on from the first step that is not done yet.';
  if (App.mode() === 'ask' && !(await App.confirm(mode === 'new' ? 'Start a new work order?' : 'Resume the open work order?',
    body + (need.length ? `\n\nNo number yet for: ${need.join(', ')}. When the bot gets there it asks you.` : '') + '\n\nThe bot will work in the Pivot browser window.', mode === 'new' ? 'Start' : 'Resume'))) return;
  const res = await App.api('/api/run', { mode, auto: App.mode() === 'auto', data: toRaw(UI) });
  if (res.ok === false) return App.toast(res.error, 6000);
  App.show('run');
}
App.addTab({ id: 'new', title: 'New work order', render: renderNew, onShow: checkPlan });

/* ---------- tab: Live run ---------- */
function renderRun(view) {
  const IDLE = 'Nothing running. Start something from Home, New work order, Items or BOMs: it shows here live.';
  const banner = h('div', { id: 'run-banner', class: 'banner idle' }, svg('idle'), h('span', {}, IDLE));
  const bar = h('i'), progress = h('div', { class: 'progress' }, bar), ops = h('div', { class: 'ops', id: 'run-ops' }), log = h('div', { id: 'log' });
  const setBanner = (cls, text, icon) => { banner.className = 'banner ' + cls; banner.replaceChildren(svg(icon), h('span', {}, text)); };
  const reportText = () => { const L = App.logLines, a = L.lastIndexOf('=== PIVOT RUN REPORT ==='), b = L.lastIndexOf('=== END REPORT ==='); return (a >= 0 && b > a ? L.slice(a, b + 1) : L.slice(-60)).join('\n'); };
  view.append(banner, progress, ops,
    h('div', { class: 'toolbar' },
      h('button', { class: 'btn', onclick: async () => { await navigator.clipboard.writeText(reportText()); App.toast('Report copied: paste it to Claude'); } }, 'Copy report'),
      h('button', { class: 'btn', onclick: () => App.api('/api/open_folder', { id: App.state.last_result && App.state.last_result.run_dir ? App.state.last_result.run_dir.split(/[\\/]/).pop() : '' }) }, 'Open run folder'),
      h('button', { class: 'btn', onclick: () => App.api('/api/probe', {}) }, 'Snapshot screen'),
      h('button', { class: 'btn', title: 'Copies the newest debug files of the last run, ready to paste (Ctrl+V) into a chat', onclick: () => App.api('/api/copy_debug', {}) }, 'Copy debug files'),
      h('button', { class: 'btn', onclick: () => { App.logLines = []; log.innerHTML = ''; } }, 'Clear log'),
      h('span', { class: 'grow' }),
      h('button', { class: 'btn', id: 'log-toggle', onclick: () => { const hide = !log.classList.contains('hidden'); log.classList.toggle('hidden', hide);
        $('#log-toggle').textContent = hide ? 'Show the log' : 'Hide the log'; try { localStorage.setItem('pivot_log_hidden', hide ? '1' : '0'); } catch (e) {} } }, 'Hide the log')), log);
  try { if (localStorage.getItem('pivot_log_hidden') === '1') { log.classList.add('hidden'); setTimeout(() => { const t = $('#log-toggle'); if (t) t.textContent = 'Show the log'; }, 0); } } catch (e) {}
  ops.classList.add('hidden'); progress.classList.add('hidden');
  const chips = {}, st = {};
  const total = () => (App.lastPlan ? App.lastPlan.ops.filter(o => o.action === 'run').length : 7) || 1;
  const bump = () => { const done = Object.values(st).filter(v => v === 'done').length; bar.style.width = Math.min(100, Math.round(done / total() * 100)) + '%'; };
  const drawOps = () => { ops.innerHTML = ''; Object.keys(st).forEach(k => delete st[k]); procs().forEach((p, i) => { const c = h('span', { class: 'chip', 'data-code': 'OP-' + String(i).padStart(2, '0') }, p.name); chips[i] = c; ops.append(c); }); bar.style.width = '0%'; };
  drawOps();
  const setChip = (i, cls) => { st[i] = cls; if (chips[i]) chips[i].className = 'chip ' + cls; bump(); };
  App.on('config_loaded', () => { drawOps(); });
  App.on('reset', () => { App.logLines = []; log.innerHTML = ''; drawOps(); setBanner('idle', IDLE, 'idle'); });
  App.on('log', ev => {
    const line = ev.line ?? ''; App.logLines.push(line);
    const cls = /^\[[\d:]+\] OK /.test(line) ? 'ok' : /WARNING|!!!/.test(line) ? 'warn' : /unexpected error|STOP:|DATA PROBLEM|FORCE STOP|Stopped because: (?!finished)/.test(line) ? 'err' : /^\s*$/.test(line) ? 'mut' : '';
    const near = log.scrollHeight - log.scrollTop - log.clientHeight < 60;
    log.append(h('div', { class: cls }, line)); if (near) log.scrollTop = log.scrollHeight;
    let m;
    if ((m = line.match(/OK\s+OP-(\d+):completed/))) setChip(+m[1], 'done');
    else if ((m = line.match(/OK\s+OP-(\d+):skipped/))) setChip(+m[1], 'skip');
    else if ((m = line.match(/(?:OK\s+|\] )OP-(\d+)(?::(?:setup|start_run|output_entered)|: trying machine)/))) setChip(+m[1], 'active');
  });
  App.on('job', ev => {
    const wo = !(ev.mode === 'items' || ev.mode === 'bom' || ev.mode === 'undo' || ev.mode === 'rename');
    if (ev.state === 'running') { ops.classList.toggle('hidden', !wo); progress.classList.toggle('hidden', !wo); }
    if (!wo) {                                       // Items / BOMs tab job: no work order steps to show
      const what = ev.mode === 'bom' ? 'BOM' : ev.mode === 'undo' ? 'Undo' : ev.mode === 'rename' ? 'Rename' : 'Items';
      if (ev.state === 'running') { ops.innerHTML = ''; bar.style.width = '0%'; setBanner('stop', ev.mode === 'bom' ? 'Making the BOM...' : ev.mode === 'undo' ? 'Deleting the items of the last run...' : ev.mode === 'rename' ? 'Renaming items...' : 'Creating items...', 'run'); }
      else if (ev.state === 'finished') { const stp = ev.stopped || '', fin = /^finished/.test(stp); setBanner(fin ? 'ok' : /stopped by you/i.test(stp) ? 'stop' : 'bad', (fin ? what + ': ' : what + ' stopped: ') + stp + (ev.warnings && ev.warnings.length ? '. Notes: ' + ev.warnings.join(' | ') : ''), fin ? 'ok' : 'bad'); }
      return;
    }
    if (ev.state === 'running') { drawOps(); setBanner('stop', 'Running...', 'run'); (App.lastPlan ? App.lastPlan.ops : []).forEach((o, i) => { if (o.action === 'skip') setChip(i, 'skip'); }); }
    else if (ev.state === 'error') { setBanner('bad', ev.text, 'bad'); App.toast(ev.text, 6000); }
    else if (ev.state === 'finished') {
      const stp = ev.stopped || '', fin = /^finished/.test(stp) || !stp;
      setBanner(fin ? 'ok' : /stopped by you|FORCE/i.test(stp) ? 'stop' : 'bad',
        (fin ? 'Finished (or no more data). ' : 'Stopped: ' + stp + '. ') + (ev.docno ? 'Work order ' + ev.docno + '. ' : '') + (ev.warnings && ev.warnings.length ? 'Notes: ' + ev.warnings.join(' | ') : ''),
        fin ? 'ok' : /stopped by you|FORCE/i.test(stp) ? 'warn' : 'bad');
    }
  });
}
App.addTab({ id: 'run', title: 'Live run', render: renderRun });

/* ---------- tab: Templates ---------- */
App.addTab({ id: 'templates', title: 'Templates', render(view) {
  const list = h('div', { class: 'list' }); view.append(h('div', { class: 'card' }, h('h3', {}, 'Saved templates'), list));
  const draw = async () => {
    const t = await App.api('/api/templates'); list.innerHTML = '';
    if (!t.length) list.append(h('div', { class: 'empty' }, svg('inbox'), 'No templates yet. Fill the form and use "Save as template".'));
    t.forEach(x => list.append(h('div', { class: 'item' }, h('div', { class: 'grow' }, x.name, x.steps && x.steps.length ? h('small', {}, x.steps.join(' > ')) : h('small', {}, 'no processes saved (older template)')),
      h('button', { class: 'btn small', onclick: async () => {
        const r = await App.api('/api/templates/load?name=' + encodeURIComponent(x.name)); if (!r.ok) return;
        const cfg = r.data.config, mine = ((App.config || {}).processes || []).map(p => p.name).join(' > ');
        if (cfg && cfg.processes && cfg.processes.length && cfg.processes.map(p => p.name).join(' > ') !== mine) {
          const use = await App.confirm('Use this template\'s processes too?', `${x.name} was saved with these steps:\n${cfg.processes.map(p => p.name + (p.optional ? ' (optional)' : '')).join(' > ')}\n\nNow you have:\n${mine || '-'}\n\nYes: switch the Processes list (and its rules) to the template's.`, 'Use its processes');
          if (use) { const s = await App.api('/api/config/save', { processes: cfg.processes, ...(cfg.rules ? { rules: cfg.rules } : {}) }); if (!s.ok) App.toast(s.error, 6000); else { App.config = await App.api('/api/config'); App.emit('config_loaded', App.config); } }
        }
        UI = Object.assign(defaultUI(), r.data.ui); localStorage.setItem('pivot_ui', JSON.stringify(UI)); const v = $('#view-new'); v.innerHTML = ''; renderNew(v); checkPlan(); App.show('new'); App.toast('Loaded ' + x.name);
      } }, 'Load'),
      h('button', { class: 'btn small', onclick: async () => { if (await App.confirm('Delete template?', x.name, 'Delete', true)) { await App.api('/api/templates/delete', { name: x.name }); draw(); } } }, 'Delete'))));
  };
  App.on('templates', draw); App.tabs.templates.onShow = draw;
} });

/* ---------- tab: History ---------- */
App.addTab({ id: 'history', title: 'History', render(view) {
  const list = h('div', { class: 'list' }), logv = h('pre', { class: 'logview', style: 'display:none' });
  view.append(h('div', { class: 'card' }, h('h3', {}, 'Past runs', h('small', {}, 'each run saves a log and debug files')), h('div', { style: 'margin-bottom:8px' }, h('button', { class: 'btn small', onclick: () => App.api('/api/open_folder', {}) }, 'Open data folder')), list, logv));
  const KINDS = { wo: 'Work order', items: 'Items', bom: 'BOM', pack: 'Packing', sync: 'Sync', snapshot: 'Snapshot', rename: 'Rename', undo: 'Undo' };
  let filt = '', runs = [], query = '', qt;
  const chips = h('div', { class: 'toolbar', style: 'margin:4px 0 6px' });
  const search = h('input', { type: 'search', id: 'history-search', placeholder: 'Search the logs: work order, item, BOM, flavour, error...', style: 'width:100%;margin:6px 0 2px' });
  search.oninput = () => { clearTimeout(qt); qt = setTimeout(() => { query = search.value.trim(); draw(); }, 300); };
  view.querySelector('.card').insertBefore(search, view.querySelector('.card .list'));
  view.querySelector('.card').insertBefore(chips, view.querySelector('.card .list'));
  const when = id => { const m = id.match(/^(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})/); return m ? `${m[1]}-${m[2]}-${m[3]} ${m[4]}:${m[5]}` : id; };
  const draw = async () => {
    runs = await App.api('/api/runs' + (query ? '?q=' + encodeURIComponent(query) : ''));
    chips.replaceChildren(...[['', 'All'], ...Object.entries(KINDS)].map(([k, l]) => h('button', { class: 'btn small' + (filt === k ? ' primary' : ''), onclick: () => { filt = k; draw(); } },
      l + (k ? ` (${runs.filter(x => x.kind === k).length})` : ''))));
    const t = runs.filter(x => !filt || x.kind === filt); list.innerHTML = '';
    if (!t.length) list.append(h('div', { class: 'empty' }, svg('inbox'), query ? `No run mentions "${query}".` : 'No runs yet.'));
    t.forEach(x => list.append(h('div', { class: 'item' }, h('span', { class: 'chip kind-' + x.kind }, KINDS[x.kind] || x.kind), h('div', { class: 'grow' }, when(x.id),
      x.hit ? h('small', { class: 'hit' }, x.hit) : '', h('small', {}, x.tail + (x.debug_files ? '   (' + x.debug_files + ' debug files)' : ''))),
      h('button', { class: 'btn small', onclick: async () => { const r = await App.api('/api/runs/log?id=' + encodeURIComponent(x.id)); logv.style.display = ''; logv.textContent = r.text; } }, 'View log'),
      h('button', { class: 'btn small', onclick: () => App.api('/api/open_folder', { id: x.id }) }, 'Open folder'))));
  };
  App.tabs.history.onShow = draw;
} });

/* ---------- tab: Settings ---------- */
App.addTab({ id: 'settings', title: 'Settings', render(view) {
  // sections: a row of buttons on top shows one section at a time (other scripts add cards with data-sec)
  const SECS = [['general', 'General'], ['pivot', 'Pivot addresses'], ['calendar', 'Calendar'], ['alerts', 'Phone alerts'], ['share', 'Share'], ['advanced', 'Advanced']];
  let sec = (() => { try { return localStorage.getItem('pivot_settings_sec') || 'general'; } catch (e) { return 'general'; } })();
  const nav = h('div', { class: 'secnav' });
  const showSec = () => {
    nav.querySelectorAll('button').forEach(b => b.classList.toggle('on', b.dataset.sec === sec));
    view.querySelectorAll('.card[data-sec]').forEach(c => c.classList.toggle('hidden', c.dataset.sec !== sec));
    try { localStorage.setItem('pivot_settings_sec', sec); } catch (e) {}
  };
  nav.append(...SECS.map(([id, label]) => h('button', { 'data-sec': id, onclick: () => { sec = id; showSec(); } }, label)));
  App.settingsSections = showSec;
  const cards = {};
  for (const [id] of SECS.filter(([id]) => !['alerts', 'share'].includes(id))) cards[id] = h('div', { class: 'card', 'data-sec': id, style: 'max-width:640px' });
  view.append(nav, ...Object.values(cards));
  const draw = async () => {
    const s = await App.api('/api/settings');
    const f = (label, key, attrs = {}, hint) => { const i = h('input', Object.assign({ type: 'text', value: s[key] ?? '' }, attrs)); i.oninput = () => s[key] = attrs.type === 'number' ? Number(i.value) : i.value; return h('label', { class: 'field' }, h('span', {}, label), i, hint ? h('div', { class: 'hint' }, hint) : ''); };
    const save = async () => { await App.api('/api/settings', Object.fromEntries(Object.entries(s).filter(([k]) => !k.startsWith('al_')))); App.toast('Settings saved'); };
    const saveRow = (...extra) => h('div', { style: 'display:flex;gap:8px;margin-top:12px;flex-wrap:wrap' }, h('button', { class: 'btn primary', onclick: save }, 'Save'), ...extra);
    const ch = h('select', {}, [['', 'Built-in Chromium (default)'], ['chrome', 'Installed Google Chrome'], ['msedge', 'Installed Microsoft Edge']].map(([v, l]) => h('option', { value: v, selected: s.channel === v }, l))); ch.onchange = () => s.channel = ch.value;
    const dm = h('select', {}, [['ask', 'Ask me'], ['auto', 'Auto']].map(([v, l]) => h('option', { value: v, selected: s.default_mode === v }, l))); dm.onchange = () => s.default_mode = dm.value;
    const hl = h('input', { type: 'checkbox', checked: !!s.headless }); hl.onchange = () => s.headless = hl.checked;
    // the alert sound (materials): your own file, kept in pivot_data so updates never replace it
    const sndName = h('span', { class: 'hint' }, '...');
    const sndFile = h('input', { type: 'file', accept: 'audio/*,.mp3,.wav,.ogg,.m4a,.aac,.opus', style: 'display:none' });
    const sndInfo = async () => { const r = await App.api('/api/sound'); sndName.textContent = r.custom ? 'Yours: ' + r.name : 'The default sound'; };
    sndFile.onchange = async () => {
      const f = sndFile.files[0]; sndFile.value = ''; if (!f) return;
      const buf = await f.arrayBuffer();
      try { App.sound.unlock(); await App.sound.ctx.decodeAudioData(buf.slice(0)); } catch (e) { return App.toast('This file cannot be played here: pick an mp3, wav, ogg or m4a.', 7000); }
      const b64 = await new Promise((ok, bad) => { const rd = new FileReader(); rd.onload = () => ok(String(rd.result).split(',')[1] || ''); rd.onerror = () => bad(rd.error); rd.readAsDataURL(f); });
      const r = await App.api('/api/sound', { b64, name: f.name }); if (!r.ok) return App.toast(r.error, 7000);
      App.sound.reload(); sndInfo(); App.toast('Sound saved: ' + f.name); App.sound.play();
    };
    sndInfo();
    const soundField = h('div', { class: 'field' }, h('span', {}, 'Alert sound (materials requests)'),
      h('div', { class: 'toolbar' }, h('button', { class: 'btn small', onclick: () => { App.sound.reload(); App.sound.play(); } }, '▶ Play'),
        h('button', { class: 'btn small', onclick: () => sndFile.click() }, 'Choose sound...'),
        h('button', { class: 'btn small', onclick: async () => {
          const r = await App.api('/api/sound/reset', {}); App.sound.reload(); sndInfo();
          if (r.ok === false || r.custom) return App.toast('Could not switch to the default sound' + (r.error ? ': ' + r.error : ''), 7000);
          App.toast('Back to the default sound'); App.sound.play(); } }, 'Use the default'), sndName, sndFile),
      h('div', { class: 'hint' }, 'Your file is kept with your data: updates do not replace it.'));
    cards.general.replaceChildren(h('h3', {}, 'General'), soundField,
      h('label', { class: 'field' }, h('span', {}, 'Mode when the app starts'), dm),
      h('label', { class: 'field' }, h('span', {}, 'Browser'), ch),
      f('Close the Pivot browser when idle for (minutes, 0 = never)', 'idle_close_min', { type: 'number', min: 0 },
        'Saves memory. "Idle" = no run, no sync and no page change in the Pivot browser. Your Pivot login is kept. While it is closed, the calendar does not sync by itself and the phone "sync" command cannot run.'),
      h('div', { class: 'two' }, f('Auto mode: wait for materials (minutes)', 'wait_minutes', { type: 'number' }), f('Auto mode: re-check every (seconds)', 'poll_seconds', { type: 'number' })),
      f('Receipt and floor location', 'location'), saveRow());
    cards.pivot.replaceChildren(h('h3', {}, 'Pivot addresses', h('small', {}, 'only change these if Pivot moves')),
      f('Pivot address', 'url'), f('Work Orders page (Calendar)', 'work_orders_url'), f('Items page (Items tab)', 'items_url'), f('Bills of material (BOMs tab)', 'boms_url'), saveRow());
    cards.calendar.replaceChildren(h('h3', {}, 'Calendar'),
      f('Sync by itself every (minutes, 0 = off)', 'cal_auto_min', { type: 'number', min: 0 }, 'Only while the Pivot browser is open and the bot is not busy.'),
      f('Warn when a work order is on the same step for more than (days, 0 = off)', 'stuck_days', { type: 'number', min: 0, step: '0.5' }, 'Shown in red on Home and in the Calendar. Phone alert: Phone alerts section.'),
      f('Wait for Pivot pages to load (seconds)', 'sync_delay', { type: 'number' }, 'Waited after each Pivot page opens or changes. Raise it if Sync reads too early.'), saveRow());
    cards.advanced.replaceChildren(h('h3', {}, 'Advanced'),
      f('Slow motion (ms, for watching it work)', 'slow', { type: 'number' }),
      h('label', { class: 'checks' }, hl, 'Hide the Pivot browser window (testing only)'),
      saveRow(h('button', { class: 'btn warn', onclick: () => App.forceStop() }, 'Force stop the bot'), h('button', { class: 'btn', onclick: quitApp }, 'Quit app')),
      h('p', { class: 'hint' }, 'Data folder: ' + (App.state.data_dir || '')));
    showSec();
  };
  App.tabs.settings.onShow = draw;
} });

/* ---------- plugins ---------- */
async function loadPlugins() {
  const list = await App.api('/api/plugins');
  for (const p of list) if (p.script) { const s = document.createElement('script'); s.src = `/plugins/${p.name}/${p.script}`; document.body.append(s); }
}

/* ---------- start ---------- */
(async () => {
  App.state = await App.api('/api/state');
  try { App.pid = (await (await fetch('/api/ping', { cache: 'no-store' })).json()).pid; } catch (e) {} $('#ver').textContent = 'v' + (App.state.version || '');
  const s = await App.api('/api/settings'); const m = localStorage.getItem('pivot_mode') || s.default_mode || 'ask';
  const r = $(`input[name=mode][value=${m}]`); if (r) r.checked = true;
  try { App.config = await App.api('/api/config'); App.emit('config_loaded', App.config); } catch (e) {}
  App.on('config', async () => { App.config = await App.api('/api/config'); const v = $('#view-new'); if (v) { v.innerHTML = ''; renderNew(v); checkPlan(); } App.emit('config_loaded', App.config); });
  updateHeader(); connect(); await loadPlugins(); { const v = $('#view-new'); v.innerHTML = ''; renderNew(v); } App.show(App.tabs.home ? 'home' : 'new');
})();
})();

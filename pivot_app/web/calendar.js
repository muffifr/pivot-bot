/* Calendar tab: which dates have work orders, and whether they are complete.
   Green = every work order that day is complete. Amber = at least one is not. Plain = no work order. */
(() => {
const { h, svg, $ } = App;
let DATA = { items: [], last_sync: null };
const today = new Date(); let cursor = new Date(today.getFullYear(), today.getMonth(), 1), selected = null, syncText = '', syncState = '';
const pad = n => String(n).padStart(2, '0');
const iso = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const MONTH = d => d.toLocaleString('en-GB', { month: 'long', year: 'numeric' });
const byDate = () => { const m = {}; for (const it of DATA.items) { if (!it.date || it.void) continue; (m[it.date] ||= []).push(it); } return m; };
const statusClass = it => it.complete ? 'done' : /draft/i.test(it.status) ? 'skip' : /progress|setup|running/i.test(it.status) ? 'active' : 'run';
let root, timer, query = '';
// search: every word must appear in the work order number, item, BOM, status, step or date (any capitals)
const words = () => query.toLowerCase().split(/\s+/).filter(Boolean);
const matches = it => { const t = [it.doc, it.item, it.bom, it.status, it.step, it.date, it.note].join(' ').toLowerCase(); return words().every(w => t.includes(w)); };
let mode = (() => { try { return localStorage.getItem('pivot_cal_mode') || 'month'; } catch (e) { return 'month'; } })();
const setMode = m => { mode = m; try { localStorage.setItem('pivot_cal_mode', m); } catch (e) {} draw(); };
const monday = d => { const x = new Date(d.getFullYear(), d.getMonth(), d.getDate()); x.setDate(x.getDate() - (x.getDay() + 6) % 7); return x; };
let weekStart = monday(new Date());
function noteBox(it) {
  const t = h('textarea', { class: 'wo-note', rows: 1, placeholder: 'Note (e.g. waiting for sugar delivery)', maxlength: 500 }, it.note || '');
  t.onchange = async () => { await App.api('/api/calendar/note', { doc: it.doc, note: t.value }); it.note = t.value.trim(); App.toast('Note saved', 1500); };
  return t;
}
function weekCard() {
  const days = [...Array(7)].map((_, i) => { const d = new Date(weekStart); d.setDate(d.getDate() + i); return d; });
  const map = byDate(), end = days[6];
  const label = `${days[0].toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })} - ${end.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })}`;
  const rows = days.map(d => {
    const k = iso(d), list = (map[k] || []).filter(it => !query.trim() || matches(it)).sort((a, b) => a.doc.localeCompare(b.doc));
    return h('div', { class: 'wk-day' + (k === iso(today) ? ' today' : '') + (k === selected ? ' sel' : ''), onclick: () => { selected = k; draw(); } },
      h('div', { class: 'wk-date' }, h('b', {}, d.toLocaleDateString('en-GB', { weekday: 'short' })), h('span', {}, d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }))),
      h('div', { class: 'wk-list' }, list.length ? list.map(it => h('div', { class: 'wk-wo' + (it.stuck ? ' stuck' : '') },
        h('b', {}, it.doc), h('span', { class: 'grow' }, [String(it.item || '').replace(/^\S+\s+[—–]\s+/, ''), it.step].filter(Boolean).join('  ·  '), it.note ? h('em', {}, '  ' + it.note) : ''),
        it.stuck ? h('span', { class: 'chip bad' }, `stuck ${Math.floor(it.days_on_step)} d`) : h('span', { class: 'chip ' + statusClass(it) }, it.status || '?')))
        : h('span', { class: 'hint' }, '-')));
  });
  return h('div', { class: 'card' },
    h('div', { class: 'cal-head' },
      h('button', { class: 'btn small', onclick: () => { weekStart.setDate(weekStart.getDate() - 7); draw(); } }, '‹'),
      h('h3', {}, label),
      h('button', { class: 'btn small', onclick: () => { weekStart.setDate(weekStart.getDate() + 7); draw(); } }, '›'),
      h('button', { class: 'btn small', onclick: () => { weekStart = monday(today); selected = iso(today); draw(); } }, 'This week'),
      modeSwitch(), h('div', { class: 'grow' }),
      h('span', { class: 'hint', id: 'cal-sync-text' }, syncText || (DATA.last_sync ? `Last sync: ${DATA.last_sync}` : 'Not synced yet')),
      h('button', { class: 'btn primary', id: 'cal-sync', onclick: sync }, 'Sync from Pivot')),
    h('div', { class: 'wk' }, rows));
}
function modeSwitch() {
  return h('div', { class: 'seg small' }, ['month', 'week'].map(m => h('button', { class: mode === m ? 'on' : '', onclick: () => setMode(m) }, m === 'month' ? 'Month' : 'Week')));
}

async function load() { DATA = await App.api('/api/calendar'); draw(); }
function gate() {
  const b = $('#cal-sync'); if (!b) return;
  const ok = App.state.browser && App.state.job !== 'running' && syncState !== 'running';
  b.disabled = !ok; b.title = ok ? '' : (App.state.browser ? 'Busy' : 'Open the Pivot browser first');
  const d = $('#cal-steps'); if (d) { d.disabled = !ok; d.title = b.title; }
}
function draw() {
  if (!root) return;
  const map = byDate(), first = new Date(cursor), start = (first.getDay() + 6) % 7, days = new Date(cursor.getFullYear(), cursor.getMonth() + 1, 0).getDate();
  const cells = [];
  const hits = words().length ? DATA.items.filter(it => !it.void && matches(it)) : null;
  const hitDays = {}; (hits || []).forEach(it => { if (it.date) hitDays[it.date] = (hitDays[it.date] || 0) + 1; });
  for (let i = 0; i < 42; i++) {
    const d = new Date(cursor.getFullYear(), cursor.getMonth(), 1 - start + i), k = iso(d), list = map[k], out = d.getMonth() !== cursor.getMonth();
    const cls = list ? (list.every(x => x.complete) ? 'cal-green' : 'cal-amber') : '';
    const stuck = list ? list.filter(x => x.stuck).length : 0;
    cells.push(h('button', { class: `cal-cell ${cls}${out ? ' out' : ''}${k === iso(today) ? ' today' : ''}${k === selected ? ' sel' : ''}${hitDays[k] ? ' cal-hit' : ''}`, 'data-date': k, onclick: () => { selected = k; draw(); } },
      h('span', { class: 'n' }, String(d.getDate())), stuck ? h('span', { class: 'stuck-dot', title: `${stuck} stuck` }) : '',
      list ? h('span', { class: 'cnt' }, hitDays[k] ? `${hitDays[k]} of ${list.length} found` : `${list.length} WO`) : ''));
  }
  const inMonth = Object.entries(map).filter(([k]) => k.startsWith(`${cursor.getFullYear()}-${pad(cursor.getMonth() + 1)}`));
  const nWo = inMonth.reduce((a, [, l]) => a + l.length, 0), nGreen = inMonth.filter(([, l]) => l.every(x => x.complete)).length;
  const undated = DATA.items.filter(x => !x.date && !x.void).length;
  const grid = h('div', { class: 'cal-grid' }, ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map(x => h('div', { class: 'cal-dow' }, x)), cells);
  const left = h('div', { class: 'card' },
    h('div', { class: 'cal-head' },
      h('button', { class: 'btn small', onclick: () => { cursor = new Date(cursor.getFullYear(), cursor.getMonth() - 1, 1); draw(); } }, '‹'),
      h('h3', {}, MONTH(cursor)),
      h('button', { class: 'btn small', onclick: () => { cursor = new Date(cursor.getFullYear(), cursor.getMonth() + 1, 1); draw(); } }, '›'),
      h('button', { class: 'btn small', onclick: () => { cursor = new Date(today.getFullYear(), today.getMonth(), 1); selected = iso(today); draw(); } }, 'Today'),
      modeSwitch(),
      h('div', { class: 'grow' }),
      h('span', { class: 'hint', id: 'cal-sync-text' }, syncText || (DATA.last_sync ? `Last sync: ${DATA.last_sync}` : 'Not synced yet')),
      h('button', { class: 'btn primary', id: 'cal-sync', onclick: sync }, 'Sync from Pivot')),
    grid,
    h('div', { class: 'cal-legend' }, h('span', { class: 'sw cal-green' }), 'All complete', h('span', { class: 'sw cal-amber' }), 'At least one not complete', h('span', { class: 'sw' }), 'No work order',
      h('span', { class: 'grow' }), `${MONTH(cursor)}: ${nWo} work order${nWo === 1 ? '' : 's'} on ${inMonth.length} day${inMonth.length === 1 ? '' : 's'}, ${nGreen} fully complete`),
    undated ? h('div', { class: 'hint' }, `${undated} work order(s) have no readable date and are not shown.`) : '');
  const list = selected ? (map[selected] || []) : [];
  const right = h('div', { class: 'card' }, h('h3', {}, selected ? new Date(selected + 'T00:00').toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }) : 'Pick a date'));
  if (selected) right.append(h('div', { class: 'toolbar', style: 'margin-bottom:8px' },
    h('button', { class: 'btn small primary', id: 'cal-new', title: 'Open New work order with this date filled in', onclick: () => App.newOnDate(selected) }, '+ New work order on this day')));
  if (!selected) right.append(h('div', { class: 'empty' }, svg('calendar'), 'Click a date to see its work orders.'));
  else if (!list.length) right.append(h('div', { class: 'empty' }, svg('inbox'), 'No work orders on this date.'));
  else {
    right.append(h('div', { class: 'toolbar' }, h('button', { class: 'btn small', id: 'cal-steps', onclick: () => details(list.map(x => x.doc)) }, 'Load steps for this day')));
    list.sort((a, b) => a.doc.localeCompare(b.doc)).forEach(it => right.append(h('div', { class: 'wo' },
      h('div', { class: 'wo-top' }, h('b', {}, it.doc), h('span', { style: 'display:flex;gap:6px;align-items:center' },
        h('button', { class: 'btn small', title: 'Start a new work order like this one (same item, BOM and quantity)', onclick: () => { App.fillNew(it, `Like ${it.doc}: add the date and the numbers from the new sheet`); } }, 'Repeat'),
        h('button', { class: 'btn small', title: 'Show this work order in the Pivot browser', onclick: () => openWo(it.doc) }, 'Open in Pivot'),
        h('span', { class: 'chip ' + statusClass(it) }, it.status || '?'))),
      h('div', { class: 'wo-item' }, it.item || '(item not read)'),
      noteBox(it),
      it.stuck ? h('div', { class: 'stuck-line' }, `Stuck: ${Math.floor(it.days_on_step)} days on this step`) : '',
      h('div', { class: 'wo-step' }, it.step_error ? h('span', { class: 'err' }, 'Could not load steps: ' + it.step_error)
        : it.step ? ['Step: ', h('b', {}, it.step)] : h('span', { class: 'hint' }, 'Step not loaded yet (use "Load steps for this day")')),
      it.ops && it.ops.length ? h('div', { class: 'ops mini' }, it.ops.map(o => h('span', { class: 'chip ' + (o.status === 'completed' ? 'done' : o.status === 'skipped' ? 'skip' : /setup|progress|running/.test(o.status) ? 'active' : ''), title: o.status }, o.name))) : '',
      h('div', { class: 'src' }, [it.bom, it.qty ? 'qty ' + it.qty : '', it.source === 'bot' ? 'entered by the app' : ''].filter(Boolean).join('  -  ')))));
  }
  let side = right;
  if (hits) {                                            // search results above the day
    const res = h('div', { class: 'card' }, h('h3', {}, `Search: "${query.trim()}"`, h('small', {}, `${hits.length} work order${hits.length === 1 ? '' : 's'}`)));
    if (!hits.length) res.append(h('div', { class: 'empty' }, svg('inbox'), 'Nothing found. Sync from Pivot if it is new.'));
    else res.append(h('div', { class: 'list cal-results' }, hits.sort((a, b) => (b.date || '').localeCompare(a.date || '') || a.doc.localeCompare(b.doc)).slice(0, 200).map(it =>
      h('div', { class: 'item' + (it.date === selected ? ' on' : ''), style: it.date ? 'cursor:pointer' : '', onclick: () => {
          if (!it.date) return; const d = new Date(it.date + 'T00:00'); cursor = new Date(d.getFullYear(), d.getMonth(), 1); weekStart = monday(d); selected = it.date; draw(); } },
        h('div', { class: 'grow' }, it.doc, h('small', {}, [it.date ? new Date(it.date + 'T00:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }) : '(no date)', it.item, it.step ? 'Step: ' + it.step : ''].filter(Boolean).join('   -   '))),
        h('span', { class: 'chip ' + statusClass(it) }, it.status || '?')))));
    side = h('div', { class: 'cal-side' }, res, selected ? right : '');
  }
  root.replaceChildren(h('div', { class: 'cal-layout' }, mode === 'week' ? weekCard() : left, side));
  gate();
}
async function openWo(doc) {
  if (!App.state.browser) return App.toast('Open the Pivot browser first', 4000);
  if (App.state.job === 'running') return App.toast('A run is in progress: wait for it to finish', 4000);
  const r = await App.api('/api/calendar/open', { doc });
  if (r.ok === false) return App.toast(r.error, 5000);
  if (r.window !== 'outside' && App.tabs.pivot) App.show('pivot');
}
async function sync() { const r = await App.api('/api/calendar/sync', {}); if (r.ok === false) App.toast(r.error, 5000); }
async function details(docs) { const r = await App.api('/api/calendar/details', { docs }); if (r.ok === false) App.toast(r.error, 5000); }

App.addTab({ id: 'calendar', title: 'Calendar', icon: 'calendar', after: 'run', onShow: load, render(view) {
  // the search box lives outside the part that is redrawn, so typing never loses focus
  const box = h('input', { type: 'search', id: 'cal-search', placeholder: 'Find work orders: number, item, flavour, BOM, step...  (Esc clears)', autocomplete: 'off' });
  let t; box.oninput = () => { clearTimeout(t); t = setTimeout(() => { query = box.value; draw(); }, 150); };
  box.onkeydown = e => { if (e.key === 'Escape') { box.value = ''; query = ''; draw(); } };
  root = h('div', {}); view.append(h('div', { class: 'cal-search' }, box), root); draw();
} });
App.on('sync', ev => { syncState = ev.state; syncText = ev.text || ''; const t = $('#cal-sync-text'); if (t) t.textContent = syncText; gate(); if (ev.state === 'error') App.toast(syncText, 7000); });
App.on('calendar', () => { clearTimeout(timer); timer = setTimeout(load, 250); });
App.on('state', gate);
App.on('reset', () => { syncText = ''; syncState = ''; });
})();

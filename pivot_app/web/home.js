/* Home: the usual jobs as big buttons, plus what is going on (browser, last run, today's work orders, updates). */
(() => {
const { h, svg, $ } = App;
let root, data = { runs: [], cal: { items: [] } }, busy = false;
const pad = n => String(n).padStart(2, '0');
const today = () => { const d = new Date(); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; };
const KINDS = { wo: 'Work order', items: 'Items', bom: 'BOM', sync: 'Sync', snapshot: 'Snapshot', rename: 'Rename', undo: 'Undo' };
const when = id => { const m = id.match(/^(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})/); return m ? `${m[3]}/${m[2]} ${m[4]}:${m[5]}` : id; };

function action(icon, title, text, onclick, key) {
  return h('button', { class: 'home-act', onclick }, h('span', { class: 'home-ico' }, svg(icon)),
    h('span', { class: 'home-txt' }, h('b', {}, title), h('small', {}, text)), key ? h('kbd', {}, key) : '');
}
async function load() {
  if (busy) return; busy = true;
  try { [data.runs, data.cal] = await Promise.all([App.api('/api/runs'), App.api('/api/calendar')]); } catch (e) {}
  busy = false; draw();
}
function draw() {
  if (!root) return;
  const s = App.state, run = s.job === 'running';
  const status = h('div', { class: 'home-status' },
    h('span', { class: 'pill' + (s.browser ? ' ok' : '') }, h('span', { class: 'dot' + (s.browser ? ' on' : '') }), s.browser ? 'Pivot browser open' : 'Pivot browser closed'),
    h('span', { class: 'pill' + (run ? ' run' : '') }, run ? 'A run is going on' : 'Bot idle'),
    App.updateDot ? h('button', { class: 'pill upd', onclick: () => App.show('updates') }, 'Update available: install it') : '',
    h('span', { class: 'grow' }),
    s.browser ? (App.tabs.pivot ? h('button', { class: 'btn', onclick: () => App.show('pivot') }, 'Show Pivot') : '')
      : h('button', { class: 'btn primary', onclick: () => $('#btn-open').click() }, 'Open Pivot browser'),
    run ? h('button', { class: 'btn', onclick: () => App.show('run') }, 'Watch the run') : '');

  const acts = h('div', { class: 'home-acts' },
    action('new', 'New work order', 'Fill the sheet numbers; the bot enters it in Pivot', () => App.show('new')),
    action('boms', 'New flavour', 'Make its items, then its BOM, in one run', () => {
      App.show('boms'); const c = $('#view-boms input[type=checkbox]'); if (c && !c.checked) c.click(); }),
    action('items', 'Make items', 'Create items from a template (e.g. Frupia)', () => App.show('items')),
    action('calendar', 'Sync calendar', 'Read the work orders and their steps from Pivot', () => {
      App.show('calendar'); const b = $('#cal-sync'); if (b && !b.disabled) b.click(); else if (!s.browser) App.toast('Open the Pivot browser first', 4000); }));

  const last = (data.runs || [])[0];
  const lastCard = h('div', { class: 'card' }, h('h3', {}, 'Last run'),
    last ? h('div', { class: 'list' }, h('div', { class: 'item' }, h('span', { class: 'chip' }, KINDS[last.kind] || last.kind),
      h('div', { class: 'grow' }, when(last.id), h('small', {}, last.tail || '')),
      h('button', { class: 'btn small', onclick: () => App.show('history') }, 'History')))
      : h('div', { class: 'empty' }, svg('inbox'), 'No runs yet.'));

  const t = today(), wos = ((data.cal || {}).items || []).filter(x => x.date === t && !x.void);
  const todayCard = h('div', { class: 'card' }, h('h3', {}, 'Today', h('small', {}, wos.length ? `${wos.length} work order${wos.length > 1 ? 's' : ''}, ${wos.filter(x => x.complete).length} complete` : (data.cal.last_sync ? 'from the last calendar sync' : 'sync the calendar to see them'))),
    wos.length ? h('div', { class: 'list' }, wos.sort((a, b) => a.doc.localeCompare(b.doc)).map(w => h('div', { class: 'item' },
      h('div', { class: 'grow' }, w.doc, h('small', {}, [w.item, w.step ? 'Step: ' + w.step : '', w.note ? 'Note: ' + w.note : ''].filter(Boolean).join('   -   '))),
      h('span', { class: 'chip ' + (w.stuck ? 'bad' : w.complete ? 'done' : 'run') }, w.stuck ? `stuck ${Math.floor(w.days_on_step)} d` : (w.status || '?')))))
      : h('div', { class: 'empty' }, svg('calendar'), 'No work orders dated today.'));

  const stuck = ((data.cal || {}).items || []).filter(x => x.stuck).sort((a, b) => b.days_on_step - a.days_on_step);
  const stuckCard = stuck.length ? h('div', { class: 'card stuck-card' }, h('h3', {}, 'Stuck work orders', h('small', {}, `same step for more than ${data.cal.stuck_days} days`)),
    h('div', { class: 'list' }, stuck.slice(0, 8).map(w => h('div', { class: 'item', style: 'cursor:pointer', onclick: () => App.show('calendar') },
      h('div', { class: 'grow' }, w.doc, h('small', {}, [w.item, w.step || w.status, w.note ? 'Note: ' + w.note : ''].filter(Boolean).join('   -   '))),
      h('span', { class: 'chip bad' }, `${Math.floor(w.days_on_step)} days`))))) : '';
  root.replaceChildren(status, acts, stuckCard, h('div', { class: 'home-two' }, todayCard, lastCard),
    h('div', { class: 'hint', style: 'text-align:center;margin-top:6px' }, 'Tip: Ctrl+Enter starts, Esc stops, Alt+1-9 switches tabs, Ctrl+/ shows all keys.'));
}

App.addTab({ id: 'home', title: 'Home', icon: 'home', render(view) { root = view; draw(); }, onShow: load });
App.on('state', draw); App.on('browser', draw); App.on('update', draw);
App.on('job', ev => { draw(); if (ev.state !== 'running') setTimeout(load, 800); });
App.on('calendar', () => setTimeout(load, 400));
})();

/* Items tab: create items in Pivot from an item template (e.g. Frupia + a flavour), and edit the templates. */
(() => {
const { h, svg, $ } = App;
let T = [], cur = 0, flavour = '', edit = null, root;

const load = async () => { T = await App.api('/api/item_templates'); if (cur >= T.length) cur = 0; draw(); };
const nice = s => s.replace(/\s+/g, ' ').trim().split(' ').filter(Boolean).map(w => w[0].toUpperCase() + w.slice(1)).join(' ');
const names = t => (t ? t.items : []).map(i => ({ name: (t.name_format || '{item} - {flavour}').replace('{item}', i.item).replace('{flavour}', nice(flavour) || '<flavour>'), unit: i.unit }));

function gate() {
  const b = $('#items-start'); if (!b) return;
  const ok = App.state.browser && App.state.job !== 'running' && nice(flavour) && T[cur];
  b.disabled = !ok; b.title = !App.state.browser ? 'Open the Pivot browser first' : App.state.job === 'running' ? 'A job is running' : !nice(flavour) ? 'Type the flavour' : '';
  App.why(b, b.title);
}

async function start() {
  const t = T[cur], list = names(t);
  if (App.mode() === 'ask' && !(await App.confirm(`Create ${list.length} items in Pivot?`, list.map(x => `${x.name}   (${x.unit})`).join('\n'), 'Create'))) return;
  const r = await App.api('/api/items/run', { template: t, flavour, auto: App.mode() === 'auto' });
  if (!r.ok) return App.toast(r.error, 6000);
  App.show('run');
}

function drawCreate() {
  const t = T[cur];
  const sel = h('select', {}, T.map((x, i) => h('option', { value: i, selected: i === cur }, x.name)));
  sel.onchange = () => { cur = +sel.value; draw(); };
  const fl = h('input', { type: 'text', placeholder: 'e.g. Mango', value: flavour, list: 'recent-flavour', autocomplete: 'off' });
  const prev = h('div', { class: 'list' });
  const drawPrev = () => prev.replaceChildren(...names(t).map(x => h('div', { class: 'item' }, h('div', { class: 'grow' }, x.name), h('span', { class: 'chip' }, x.unit))));
  fl.oninput = () => { flavour = fl.value; drawPrev(); gate(); };
  drawPrev();
  return h('div', { class: 'card' }, h('h3', {}, 'Create items', h('small', {}, 'on Pivot\'s Items page, with "Add item"')),
    h('div', { class: 'two' },
      h('label', { class: 'field' }, h('span', {}, 'Item template'), sel),
      h('label', { class: 'field' }, h('span', {}, 'Flavour'), fl)),
    t ? h('div', { class: 'hint' }, `Type: ${t.type || '(not set)'}   -   Category: ${t.category || '(not set)'}   -   only Type, Name, Category and Unit are filled in.`) : '',
    h('h4', { style: 'margin:14px 0 4px' }, 'These items will be created'), prev,
    h('div', { class: 'toolbar', style: 'margin-top:12px' },
      h('button', { class: 'btn primary', id: 'items-start', onclick: start }, 'Start'),
      h('div', { class: 'hint' }, 'If an item already exists in Pivot, the bot asks you what to do. Ask mode also asks before each Save.')));
}

function drawEditor() {
  if (!edit) {
    return h('div', { class: 'card' }, h('h3', {}, 'Item templates'),
      h('div', { class: 'list' }, T.map((x, i) => h('div', { class: 'item' },
        h('div', { class: 'grow' }, x.name, h('small', {}, `${x.items.length} items - ${x.name_format}`)),
        h('button', { class: 'btn small', title: 'Make a new template from this one', onclick: () => {
          const t = JSON.parse(JSON.stringify(x)), base = x.name.replace(/ copy( \d+)?$/, '');
          let n = base + ' copy', k = 2; while (T.some(y => y.name === n)) n = `${base} copy ${k++}`;
          t.name = n; edit = { i: -1, t, from: x.name }; draw(); } }, 'Copy'),
        h('button', { class: 'btn small', onclick: () => { edit = { i, t: JSON.parse(JSON.stringify(x)) }; draw(); } }, 'Edit')))),
      h('div', { class: 'toolbar', style: 'margin-top:10px' }, h('button', { class: 'btn', onclick: () => {
        edit = { i: -1, t: { name: '', type: T[0] ? T[0].type : '', category: T[0] ? T[0].category : '', name_format: '{item} - {flavour} - ', items: [{ item: '', unit: '' }] } }; draw(); } }, '+ New template')));
  }
  const t = edit.t;
  const inp = (key, ph) => { const e = h('input', { type: 'text', value: t[key] || '', placeholder: ph || '' }); e.oninput = () => t[key] = e.value; return e; };
  const rows = h('div', { class: 'rows' });
  const drawRows = () => rows.replaceChildren(...t.items.map((it, k) => {
    const a = h('input', { type: 'text', value: it.item, placeholder: 'Item, e.g. Leather Bites' }); a.oninput = () => it.item = a.value;
    const b = h('input', { type: 'text', value: it.unit, placeholder: 'Unit as in Pivot, e.g. KGs' }); b.oninput = () => it.unit = b.value;
    return h('div', { class: 'row' }, a, b, h('button', { title: 'Remove', onclick: () => { t.items.splice(k, 1); drawRows(); } }, '×'));
  }), h('button', { class: 'btn small', onclick: () => { t.items.push({ item: '', unit: '' }); drawRows(); } }, '+ Add an item'));
  drawRows();
  const save = async () => {
    const all = T.slice(); if (edit.i < 0) all.push(t); else all[edit.i] = t;
    const r = await App.api('/api/item_templates', { templates: all }); if (!r.ok) return App.toast(r.error, 6000);
    T = r.templates; cur = Math.max(0, T.findIndex(x => x.name === t.name)); edit = null; draw(); App.toast('Template saved');
  };
  const del = async () => {
    if (!(await App.confirm('Delete this template?', t.name, 'Delete', true))) return;
    const all = T.filter((_, i) => i !== edit.i); const r = await App.api('/api/item_templates', { templates: all });
    if (!r.ok) return App.toast(r.error, 6000); T = r.templates; cur = 0; edit = null; draw();
  };
  return h('div', { class: 'card' }, h('h3', {}, edit.i < 0 ? (edit.from ? 'Copy of ' + edit.from : 'New item template') : 'Edit template: ' + (T[edit.i] || {}).name,
      edit.from ? h('small', {}, 'rename it and change what you need, then Save') : ''),
    h('div', { class: 'two' }, h('label', { class: 'field' }, h('span', {}, 'Template name'), inp('name', 'e.g. Frupia')),
      h('label', { class: 'field' }, h('span', {}, 'Name format'), inp('name_format', '{item} - {flavour} - Frupia'))),
    h('div', { class: 'hint', style: 'margin:-6px 0 10px' }, '{item} = the item below, {flavour} = the flavour you type when creating.'),
    h('div', { class: 'two' }, h('label', { class: 'field' }, h('span', {}, 'Type (as in Pivot)'), inp('type', 'Semi-Finished Goods')),
      h('label', { class: 'field' }, h('span', {}, 'Category (as in Pivot)'), inp('category', 'Production Line'))),
    h('div', { class: 'field' }, h('span', {}, 'Items and their units'), rows),
    h('div', { class: 'toolbar', style: 'margin-top:10px' }, h('button', { class: 'btn primary', onclick: save }, 'Save template'),
      h('button', { class: 'btn', onclick: () => { edit = null; draw(); } }, 'Cancel'),
      edit.i >= 0 ? h('button', { class: 'btn danger', onclick: del }, 'Delete') : ''));
}

let last = { items: [] };
async function loadLast() { try { last = await App.api('/api/items/last'); } catch (e) { last = { items: [] }; } draw(); }
function drawUndo() {
  if (!last.items || !last.items.length) return '';
  const go = async () => {
    if (!(await App.confirm(`Delete ${last.items.length} item${last.items.length > 1 ? 's' : ''} from Pivot?`,
      'These were made by the last Items run (' + last.when + '):\n\n' + last.items.join('\n') + '\n\nOnly items with exactly these names are deleted.', 'Delete them', true))) return;
    const r = await App.api('/api/items/undo', { names: last.items, auto: App.mode() === 'auto' });
    if (!r.ok) return App.toast(r.error, 6000);
    App.show('run');
  };
  const b = h('button', { class: 'btn warn', id: 'items-undo', onclick: go }, `Undo: delete these ${last.items.length}`);
  b.disabled = !App.state.browser || App.state.job === 'running';
  return h('div', { class: 'card', style: 'margin-bottom:16px' }, h('h3', {}, 'Last Items run', h('small', {}, last.when || '')),
    h('div', { class: 'list' }, last.items.map(n => h('div', { class: 'item' }, h('div', { class: 'grow' }, n)))),
    h('div', { class: 'toolbar', style: 'margin-top:10px' }, b), b.disabled ? h('div', { class: 'why' }, App.state.browser ? 'A run is going on.' : 'Open the Pivot browser first (top right).') : '');
}
function draw() { if (!root) return; root.replaceChildren(drawCreate(), drawUndo(), drawEditor()); gate(); App.tidyHints(root); }

App.addTab({ id: 'items', title: 'Items', icon: 'items', after: 'calendar', onShow: () => { load(); loadLast(); }, render(view) { root = view; load(); loadLast(); } });
App.on('job', ev => { if (ev.state === 'finished' && (ev.mode === 'items' || ev.mode === 'undo')) setTimeout(loadLast, 500); });
App.on('state', gate); App.on('job', gate); App.on('browser', gate);
})();

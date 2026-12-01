/* BOMs tab: make a new BOM for another flavour by duplicating an existing one in Pivot. */
(() => {
const { h, $ } = App;
const F = JSON.parse(localStorage.getItem('pivot_bom_form') || '{}');
const keep = () => { try { localStorage.setItem('pivot_bom_form', JSON.stringify(F)); } catch (e) {} };
function gate() {
  const b = $('#bom-start'); if (!b) return;
  const full = ['base', 'flavour', 'code'].every(k => (F[k] || '').trim());
  b.disabled = !(App.state.browser && App.state.job !== 'running' && full);
  b.title = !App.state.browser ? 'Open the Pivot browser first' : App.state.job === 'running' ? 'A job is running' : !full ? 'Fill in all three boxes' : '';
}
function field(label, key, ph, hint) {
  const i = h('input', { type: 'text', value: F[key] || '', placeholder: ph });
  i.oninput = () => { F[key] = i.value; keep(); gate(); };
  return h('label', { class: 'field' }, h('span', {}, label), i, hint ? h('div', { class: 'hint' }, hint) : '');
}
async function start() {
  if (App.mode() === 'ask' && !(await App.confirm('Make the new BOM?', `Base BOM: ${F.base}\nNew flavour: ${F.flavour}\nNew code: ${F.code}`, 'Start'))) return;
  const r = await App.api('/api/boms/run', { base: F.base, flavour: F.flavour, code: F.code, auto: App.mode() === 'auto' });
  if (!r.ok) return App.toast(r.error, 6000);
  App.show('run');
}
App.addTab({ id: 'boms', title: 'BOMs', icon: 'flow', after: 'items', onShow: gate, render(view) {
  view.append(h('div', { class: 'card', style: 'max-width:760px' }, h('h3', {}, 'New BOM for another flavour', h('small', {}, 'duplicates a BOM in Pivot and edits the copy')),
    field('Base BOM (code or name)', 'base', 'e.g. BOM-001-A-Bites', 'The BOM to copy. The original is never changed: Pivot\'s Duplicate makes an unsaved copy.'),
    h('div', { class: 'two' }, field('New flavour', 'flavour', 'e.g. Mango'), field('New BOM code', 'code', 'e.g. BOM-001-M-Bites')),
    h('div', { class: 'hint' }, 'The bot then: asks you to confirm the old flavour, swaps every item with the old flavour for the same item with the new one (production item too), asks the quantity of each Mixing input, lets you add Mixing inputs, sets code, name (flavour swapped) and Active, saves, then Update cost. Version, base qty, unit, routing, dates and Default are not touched.'),
    h('div', { class: 'toolbar', style: 'margin-top:12px' }, h('button', { class: 'btn primary', id: 'bom-start', onclick: start }, 'Start'))));
  gate();
} });
App.on('state', gate); App.on('job', gate); App.on('browser', gate);
})();

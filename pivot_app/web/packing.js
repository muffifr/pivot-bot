/* Packing tab: a packing BOM for one flavour and pack size (made from the base BOM only if Pivot does not have it yet),
   then a work order for what was packed on the given date. */
(() => {
const { h, $ } = App;
const BASE = 'BOM-002-GCZ-100 bites to 100gm Box';
const today = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const F = Object.assign({ base: BASE, base_size: '100gm' }, JSON.parse(localStorage.getItem('pivot_pack_form') || '{}'));
F.date = today();                    // the date starts at today every time the app opens
const keep = () => { try { localStorage.setItem('pivot_pack_form', JSON.stringify(F)); } catch (e) {} };
function gate() {
  const b = $('#pack-start'); if (!b) return;
  const full = (F.flavour || '').trim() || ((F.size || '').trim() && (F.size || '').trim() !== (F.base_size || '100gm').trim());
  b.disabled = !(App.state.browser && App.state.job !== 'running' && full);
  b.title = !App.state.browser ? 'Open the Pivot browser first' : App.state.job === 'running' ? 'A job is running' : !full ? 'Fill in the flavour and/or the pack size' : '';
  App.why(b, b.title);
}
function field(label, key, ph, hint, opts = {}) {
  const i = h('input', Object.assign({ type: 'text', value: F[key] || '', placeholder: ph, autocomplete: 'off' }, opts));
  i.oninput = () => { F[key] = i.value; keep(); gate(); };
  return h('label', { class: 'field' }, h('span', {}, label), i, hint ? h('div', { class: 'hint' }, hint) : '');
}
async function start() {
  const date = F.date || today();
  const text = `Flavour: ${(F.flavour || '').trim() || '(same as the base)'}\nPack size: ${(F.size || '').trim() || F.base_size || '100gm'}\nBase BOM: ${F.base || BASE} (${F.base_size || '100gm'})\nNew BOM code: ${(F.code || '').trim() || '(base code with the size swapped)'}\nPacked: ${(F.qty || '').trim() || '(the bot asks)'}\nWork order date: ${date}`;
  if (App.mode() === 'ask' && !(await App.confirm('Packing: BOM and work order?', text, 'Start'))) return;
  const r = await App.api('/api/packing/run', { flavour: F.flavour, size: F.size, base: F.base, base_size: F.base_size, code: F.code, qty: F.qty, date, auto: App.mode() === 'auto' });
  if (!r.ok) return App.toast(r.error, 6000);
  App.show('run');
}
App.addTab({ id: 'packing', title: 'Packing', icon: 'box', after: 'boms', onShow: gate, render(view) {
  if (!F.date) F.date = today();
  view.append(h('div', { class: 'card', style: 'max-width:760px' }, h('h3', {}, 'Packing', h('small', {}, 'packing BOM for a flavour and size, then the work order')),
    h('div', { class: 'two' }, field('Flavour', 'flavour', 'e.g. Mango Chili', 'Blank = the base BOM\'s flavour (Guava Chili Zing).', { list: 'recent-flavour' }),
      field('Pack size', 'size', 'e.g. 50gm (blank = 100gm)', 'Items with the base size in their name get this size instead.')),
    h('div', { class: 'two' }, field('Packed quantity (optional)', 'qty', 'blank = the bot asks', 'How much was packed: the work order\'s Planned qty.', { inputmode: 'decimal' }),
      field('Work order date', 'date', 'YYYY-MM-DD', 'The day it was packed.', { type: 'date' })),
    field('New BOM code (optional)', 'code', 'blank = the bot suggests one and you confirm it', 'e.g. Mango Chili 50gm: BOM-002-GCZ-100 bites to 100gm Box -> BOM-002-MC-50 bites to 50gm Box.'),
    h('div', { class: 'two' }, field('Base BOM (code or name)', 'base', BASE, 'The packing BOM to copy. The original is never changed.', { list: 'recent-base_bom' }),
      field('Base BOM is for', 'base_size', '100gm', '')),
    h('div', { class: 'hint' }, 'What the bot does: confirms the base flavour, works out the new BOM code and name, CHECKS whether Pivot already has that BOM and uses it if so. Otherwise it duplicates the base BOM, puts the new flavour and size in every item name (bites, inner pouch, outer box, production item), for a new size sets the bites to the size + 3 g (50gm: 0.053 kg) and asks the reel and glue (suggested by weight), saves and updates the cost. Then it asks how much was packed (unless you filled it in) and makes the work order for the date and runs it like every other work order: Save, Submit, Approve, Release, then Inner packaging and Box packaging with the packed quantity as output.'),
    h('div', { class: 'toolbar', style: 'margin-top:12px' }, h('button', { class: 'btn primary', id: 'pack-start', onclick: start }, 'Start'))));
  gate(); App.tidyHints(view);
} });
App.on('state', gate); App.on('job', gate); App.on('browser', gate);
})();

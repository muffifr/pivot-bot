/* Packing tab: a packing BOM for one flavour and pack size (made from the base BOM only if Pivot does not have it yet),
   then a work order for what was packed on the given date. */
(() => {
const { h, $ } = App;
const BASE = 'BOM-002-GCZ-100 bites to 100gm Box';
const today = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const F = Object.assign({ base: BASE, base_size: '100gm' }, JSON.parse(localStorage.getItem('pivot_pack_form') || '{}'));
F.date = today();                    // the date starts at today every time the app opens
F.batch = '';                        // a new batch number for every packing job
const keep = () => { try { localStorage.setItem('pivot_pack_form', JSON.stringify(F)); } catch (e) {} };
function gate() {
  const b = $('#pack-start'); if (!b) return;
  const full = (F.flavour || '').trim() || (F.brand || '').trim() || ((F.size || '').trim() && (F.size || '').trim() !== (F.base_size || '100gm').trim());
  b.disabled = !(App.state.browser && App.state.job !== 'running' && full);
  b.title = !App.state.browser ? 'Open the Pivot browser first' : App.state.job === 'running' ? 'A job is running' : !full ? 'Fill in the flavour, brand and/or pack size' : '';
  App.why(b, b.title);
  const f = $('#pack-finish'); if (f) f.disabled = !(App.state.browser && App.state.job !== 'running');
  const l = $('#pack-list'); if (l) l.disabled = !(App.state.browser && App.state.job !== 'running');
}
function field(label, key, ph, hint, opts = {}) {
  const i = h('input', Object.assign({ type: 'text', value: F[key] || '', placeholder: ph, autocomplete: 'off' }, opts));
  i.oninput = () => { F[key] = i.value; keep(); gate(); };
  return h('label', { class: 'field' }, h('span', {}, label), i, hint ? h('div', { class: 'hint' }, hint) : '');
}
async function start() {
  const date = F.date || today();
  const text = `Flavour: ${(F.flavour || '').trim() || '(same as the base)'}\nPack size: ${(F.size || '').trim() || F.base_size || '100gm'}\nBase BOM: ${F.base || BASE} (${F.base_size || '100gm'})\nNew BOM code: ${(F.code || '').trim() || '(base code with the size swapped)'}\nBrand: ${(F.brand || '').trim() || '(same as the base)'}\nPacked: ${(F.qty || '').trim() || '(the bot asks)'}\nBites used: ${(F.bites_kg || '').trim() ? F.bites_kg + ' kg' : '(the bot asks)'}\nWork order date: ${date}\nBatch: ${(F.batch || '').trim() || '(the bot asks)'}${(F.bites || '').trim() ? `\nBites item: ${F.bites}` : ''}\nSteps now: ${F.steps === 'inner' ? 'inner packaging only' : 'inner and box packaging'}`;
  if (App.mode() === 'ask' && !(await App.confirm('Packing: BOM and work order?', text, 'Start'))) return;
  const r = await App.api('/api/packing/run', { flavour: F.flavour, size: F.size, base: F.base, base_size: F.base_size, code: F.code, qty: F.qty, date, bites: F.bites, bites_kg: F.bites_kg, brand: F.brand, batch: F.batch, steps: F.steps || 'all', auto: App.mode() === 'auto' });
  if (!r.ok) return App.toast(r.error, 6000);
  App.show('run');
}
async function finish() {
  if (App.mode() === 'ask' && !(await App.confirm('Finish the open packing work order?', 'Open the released packing work order in the Pivot browser first. The bot runs every step that is not done yet (e.g. Box packaging) with the Planned qty as output (it asks you to confirm).', 'Start'))) return;
  const r = await App.api('/api/packing/run', { finish: true, auto: App.mode() === 'auto' });
  if (!r.ok) return App.toast(r.error, 6000);
  App.show('run');
}
const L = Object.assign({ text: '', start: '1' }, JSON.parse(localStorage.getItem('pivot_pack_list') || '{}'));
const keepL = () => { try { localStorage.setItem('pivot_pack_list', JSON.stringify(L)); } catch (e) {} };
async function startList() {
  const chk = await App.api('/api/packing/list', { text: L.text, start: L.start, check: true });
  if (!chk.ok) return App.toast(chk.error, 8000);
  const rows = chk.rows, st = parseInt(L.start || '1', 10) || 1;
  const n = rows.length - st + 1;
  const first = rows[st - 1], last = rows[rows.length - 1];
  const text = `${n} work order(s): rows ${st} to ${rows.length} of ${rows.length}.\nFirst: ${first.date}  ${first.flavour} ${first.size}  ${first.qty} packs, ${first.bites_kg} kg bites, batch ${first.batch}${first.brand ? ', ' + first.brand : ''}\nLast: ${last.date}  ${last.flavour} ${last.size}  ${last.qty} packs, ${last.bites_kg} kg bites, batch ${last.batch}${last.brand ? ', ' + last.brand : ''}\n\nFor each row: the packing BOM (made only if Pivot does not have it), then the work order, run to the end. When the store has to issue materials the bot alerts you (row, WO number and date) and waits up to a day. It stops at the first row that does not finish: fix it and start again from that row.`;
  if (!(await App.confirm('Run the packing list?', text, 'Start'))) return;
  const r = await App.api('/api/packing/list', { text: L.text, start: L.start, auto: App.mode() === 'auto' });
  if (!r.ok) return App.toast(r.error, 8000);
  App.show('run');
}
function listCard() {
  const ta = h('textarea', { id: 'pack-list-text', rows: 8, placeholder: 'Paste rows from Excel: Date, Batch, Flavour, Pack size, Packed, Bites kg, Brand (blank = Khaso Aam)\n2026-08-25\t7860565F\tFalsa\t80gm\t210\t17.01\t', style: 'width:100%;font-family:monospace' }, L.text);
  ta.oninput = () => { L.text = ta.value; keepL(); };
  const st = h('input', { type: 'text', value: L.start, inputmode: 'numeric', style: 'max-width:90px' });
  st.oninput = () => { L.start = st.value; keepL(); };
  return h('div', { class: 'card', style: 'max-width:760px;margin-top:14px' }, h('h3', {}, 'Packing list', h('small', {}, 'many packing work orders, one after another')),
    ta, h('div', { class: 'hint' }, 'Columns in this order: Date (the day it was packed), Batch (goes in Remarks), Flavour, Pack size, Packed (Planned qty), Bites used kg, Brand. A header row is skipped. Each row is a full Packing job as above, with the BOM code and base flavour the bot suggests. Use Auto mode so it does not stop to ask before each save.'),
    h('label', { class: 'field', style: 'max-width:240px' }, h('span', {}, 'Start from row'), st, h('div', { class: 'hint' }, 'To carry on after a stop.')),
    h('div', { class: 'toolbar', style: 'margin-top:12px' }, h('button', { class: 'btn primary', id: 'pack-list', onclick: startList }, 'Run list')));
}
function stepsBox() {
  const sel = h('select', {}, h('option', { value: 'all', selected: F.steps !== 'inner' }, 'Inner and box packaging (all done)'),
    h('option', { value: 'inner', selected: F.steps === 'inner' }, 'Only inner packaging (outer packing not done yet)'));
  sel.onchange = () => { F.steps = sel.value; keep(); };
  return h('label', { class: 'field' }, h('span', {}, 'Steps to run now'), sel, h('div', { class: 'hint' }, 'Only inner: the box packaging stays Pending. When it is done, open the work order in the Pivot browser and press "Finish open work order" below.'));
}
App.addTab({ id: 'packing', title: 'Packing', icon: 'box', after: 'boms', onShow: gate, render(view) {
  if (!F.date) F.date = today();
  view.append(h('div', { class: 'card', style: 'max-width:760px' }, h('h3', {}, 'Packing', h('small', {}, 'packing BOM for a flavour and size, then the work order')),
    h('div', { class: 'two' }, field('Flavour', 'flavour', 'e.g. Mango Chili', 'Blank = the base BOM\'s flavour (Guava Chili Zing).', { list: 'recent-flavour' }),
      field('Pack size', 'size', 'e.g. 50gm (blank = 100gm)', 'Items with the base size in their name get this size instead.')),
    h('div', { class: 'two' }, field('Packed quantity (optional)', 'qty', 'blank = the bot asks', 'How much was packed: the work order\'s Planned qty.', { inputmode: 'decimal' }),
      field('Work order date', 'date', 'YYYY-MM-DD', 'The day it was packed.', { type: 'date' })),
    field('Batch number', 'batch', 'goes in Remarks (blank = the bot asks)', 'Every new work order gets its batch number in Remarks.'),
    h('div', { class: 'two' }, field('Bites used, kg (optional)', 'bites_kg', 'blank = the bot asks', 'What was ACTUALLY used (weighed), e.g. 147. It goes in the work order instead of the BOM amount, before materials are requested.', { inputmode: 'decimal' }),
      field('Brand (optional)', 'brand', 'e.g. Frupia (blank = Khaso Aam)', 'Another brand: its name goes in every item and the BOM code, e.g. Peach 100gm - Frupia.')),
    h('div', { class: 'two' }, field('Bites item (optional)', 'bites', 'blank = the flavour\'s usual bites', 'When the bites are not the usual item, e.g. Leather Bites - Peach - Frupia.'), stepsBox()),
    field('New BOM code (optional)', 'code', 'blank = the bot suggests one and you confirm it', 'e.g. Mango Chili 50gm: BOM-002-GCZ-100 bites to 100gm Box -> BOM-002-MC-50 bites to 50gm Box.'),
    h('div', { class: 'two' }, field('Base BOM (code or name)', 'base', BASE, 'The packing BOM to copy. The original is never changed.', { list: 'recent-base_bom' }),
      field('Base BOM is for', 'base_size', '100gm', '')),
    h('div', { class: 'hint' }, 'What the bot does: confirms the base flavour, works out the new BOM code and name, CHECKS whether Pivot already has that BOM and uses it if so. Otherwise it duplicates the base BOM, puts the new flavour and size in every item name (bites, inner pouch, outer box, production item), for a new size sets the bites to the size + 3 g (50gm: 0.053 kg) and the reel per pack (40gm 3 g, 50gm 3 g, 80gm 4 g, 100gm 5 g, 150gm 7.5 g, 500gm 20 g), keeps the glue the same as the base, saves and updates the cost. Then it asks how much was packed (unless you filled it in) and makes the work order for the date and runs it like every other work order: Save, Submit, Approve, Release, then Inner packaging (on MC-05, with the bites you actually used) and Box packaging with the packed quantity as output. 500gm packs only go in a pouch: they are copied from BOM-002-GCZ-500 bites to 500gm Pouch (Clear Reel 330mm 20 g, Inner packaging only) whatever base is shown here. Khaso Aam packs use Clear Reel 280mm - Printed, other brands Clear Reel 280mm - Plain.'),
    h('div', { class: 'toolbar', style: 'margin-top:12px' }, h('button', { class: 'btn primary', id: 'pack-start', onclick: start }, 'Start'),
      h('button', { class: 'btn', id: 'pack-finish', onclick: finish, title: 'Runs the remaining steps of the packing work order open in the Pivot browser' }, 'Finish open work order'))));
  view.append(listCard());
  gate(); App.tidyHints(view);
} });
App.on('state', gate); App.on('job', gate); App.on('browser', gate);
// A packing list shipped with an update (e.g. the Aug-Nov catch-up): offered once when the app opens. Yes = the bot
// opens Pivot if it is closed and runs the whole list in Auto mode by itself.
async function offerPreset() {
  const p = await App.api('/api/packing/preset');
  if (!p || !p.ok || !p.id) return;
  L.text = p.text; L.start = '1'; keepL();
  const ta = document.getElementById('pack-list-text'); if (ta) ta.value = p.text;
  const yes = await App.confirm('New packing list', `${p.title}\n\n${p.rows} work orders. Run them now?\n\nThe bot opens Pivot if it is closed and runs every row in Auto mode: packing BOM if missing, work order with the batch in Remarks, inner and box packaging. When the store has to issue materials it alerts you with the work order and its date and waits. The list stays on the Packing tab if you say Later.`, 'Run now');
  await App.api('/api/packing/preset_seen', { id: p.id });
  if (!yes) return App.toast('The list is on the Packing tab: press Run list when you are ready.', 6000);
  if (!App.state.browser) {
    App.opening = true; const o = await App.api('/api/open_browser', {});
    if (o.ok === false) { App.opening = false; return App.toast(o.error, 8000); }
    App.toast('Opening the Pivot browser, the list starts when it is ready...', 6000);
    for (let i = 0; i < 180 && !App.state.browser; i++) await new Promise(r => setTimeout(r, 1000));
    if (!App.state.browser) return App.toast('Pivot did not open: open it, then press Run list on the Packing tab.', 10000);
  }
  for (let i = 0; i < 60 && App.state.job === 'running'; i++) await new Promise(r => setTimeout(r, 1000));
  const r = await App.api('/api/packing/list', { text: L.text, start: '1', auto: true });
  if (!r.ok) return App.toast(r.error, 8000);
  App.show('run');
}
setTimeout(() => offerPreset().catch(() => {}), 2500);
})();

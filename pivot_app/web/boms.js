/* BOMs tab: make a new BOM for another flavour by duplicating an existing one in Pivot. */
(() => {
const { h, $ } = App;
const F = JSON.parse(localStorage.getItem('pivot_bom_form') || '{}');
const keep = () => { try { localStorage.setItem('pivot_bom_form', JSON.stringify(F)); } catch (e) {} };
function gate() {
  const b = $('#bom-start'); if (!b) return;
  const full = ['base', 'flavour'].every(k => (F[k] || '').trim());
  b.disabled = !(App.state.browser && App.state.job !== 'running' && full);
  b.title = !App.state.browser ? 'Open the Pivot browser first' : App.state.job === 'running' ? 'A job is running' : !full ? 'Fill in the base BOM and the flavour' : '';
  App.why(b, b.title);
}
function field(label, key, ph, hint, list) {
  const i = h('input', { type: 'text', value: F[key] || '', placeholder: ph, list: list || '', autocomplete: 'off' });
  i.oninput = () => { F[key] = i.value; keep(); gate(); };
  return h('label', { class: 'field' }, h('span', {}, label), i, hint ? h('div', { class: 'hint' }, hint) : '');
}
let TPL = [];
async function start() {
  const tpl = F.items ? TPL.find(t => t.name === F.tpl) || TPL[0] : null;
  if (F.items && !tpl) return App.toast('No item template: make one on the Items tab first', 6000);
  const first = tpl ? `First the items: template ${tpl.name}, ${tpl.items.length} items\n` : '';
  if (App.mode() === 'ask' && !(await App.confirm(tpl ? 'Make the items and the BOM?' : 'Make the new BOM?', `${first}Base BOM: ${F.base}\nNew flavour: ${F.flavour}\nNew code: ${(F.code || '').trim() || '(suggested by the bot)'}`, 'Start'))) return;
  const r = await App.api('/api/boms/run', { base: F.base, flavour: F.flavour, code: F.code, auto: App.mode() === 'auto', make_items: !!tpl, template: tpl });
  if (!r.ok) return App.toast(r.error, 6000);
  App.show('run');
}
const itemsBox = h('div', { class: 'card', style: 'padding:10px 12px;margin:6px 0 4px;background:var(--panel2)' });
async function drawItemsBox() {
  try { TPL = await App.api('/api/item_templates'); } catch (e) { TPL = []; }
  const cb = h('input', { type: 'checkbox', checked: !!F.items }); cb.onchange = () => { F.items = cb.checked; keep(); drawItemsBox(); };
  const sel = h('select', { disabled: !F.items }, TPL.map(t => h('option', { value: t.name, selected: t.name === F.tpl }, t.name)));
  sel.onchange = () => { F.tpl = sel.value; keep(); };
  if (!F.tpl && TPL[0]) F.tpl = TPL[0].name;
  itemsBox.replaceChildren(h('label', { class: 'checks', style: 'display:flex;gap:8px;align-items:center' }, cb, h('b', {}, 'New flavour in one go: first create the items'), sel),
    h('div', { class: 'hint' }, 'Makes the template\'s items for this flavour (Items tab), then this BOM. If the items step stops, the BOM is not started.'));
}
// ---- flavour item rules: a flavour that uses another item (and quantity) than the usual one
let RULES = [];
const rulesCard = h('div', { class: 'card', style: 'max-width:760px;margin-top:16px' });
async function drawRules() {
  try { RULES = await App.api('/api/bom_rules'); } catch (e) { RULES = []; }
  const rows = h('div', { class: 'rule-list' });
  const head = h('div', { class: 'rule-row rule-head' }, h('span', {}, 'Flavour'), h('span', {}, 'Usual item'), h('span', {}, 'Use instead'), h('span', {}, 'Qty ×'), h('span', {}));
  const drawRows = () => rows.replaceChildren(head, ...RULES.map((r, k) => {
    const inp = (key, ph, label) => { const e = h('input', { type: key === 'factor' ? 'number' : 'text', value: r[key] ?? '', placeholder: ph, 'aria-label': label, step: 'any', min: 0 }); e.oninput = () => r[key] = e.value; return e; };
    return h('div', { class: 'rule-row' }, inp('flavour', 'e.g. Peach', 'Flavour'), inp('normal', 'e.g. {flavour} Pulp - Drum', 'Usual item'),
      inp('special', 'e.g. Peach Pulp 100kg - Drum', 'Use instead'), inp('factor', '2', 'Quantity factor'),
      h('button', { class: 'rule-del', title: 'Remove this rule', onclick: () => { RULES.splice(k, 1); drawRows(); } }, '×'));
  }), h('button', { class: 'btn small', style: 'justify-self:start', onclick: () => { RULES.push({ flavour: '', normal: '{flavour} Pulp - Drum', special: '', factor: 1 }); drawRows(); } }, '+ Add a rule'));
  drawRows();
  const save = async () => { const r = await App.api('/api/bom_rules', { rules: RULES }); if (!r.ok) return App.toast(r.error, 6000); RULES = r.rules; drawRules(); App.toast('Rules saved'); };
  rulesCard.replaceChildren(h('h3', {}, 'Flavour item rules', h('small', {}, 'when a flavour uses another item than the usual one')), rows,
    h('div', { class: 'hint', style: 'margin-top:8px' }, 'Example: Peach uses "Peach Pulp 100kg - Drum" instead of "{flavour} Pulp - Drum", and 2 of its drums = 1 normal drum, so qty × 2. Works both ways: a BOM copied FROM Peach gets the usual item back and the quantity ÷ 2. {flavour} = the flavour\'s name.'),
    h('div', { class: 'toolbar', style: 'margin-top:10px' }, h('button', { class: 'btn primary', onclick: save }, 'Save rules')));
}
App.addTab({ id: 'boms', title: 'BOMs', icon: 'boms', after: 'items', onShow: () => { gate(); drawItemsBox(); }, render(view) {
  drawItemsBox();
  view.append(h('div', { class: 'card', style: 'max-width:760px' }, h('h3', {}, 'New BOM for another flavour', h('small', {}, 'duplicates a BOM in Pivot and edits the copy')),
    field('Base BOM (code or name)', 'base', 'e.g. BOM-001-A-Bites', 'The BOM to copy. The original is never changed: Pivot\'s Duplicate makes an unsaved copy.', 'recent-base_bom'),
    h('div', { class: 'two' }, field('New flavour', 'flavour', 'e.g. Mango', '', 'recent-flavour'), field('New BOM code (optional)', 'code', 'blank = the bot suggests one', 'Blank: made from the base code, e.g. BOM-001-A-Bites + Mango = BOM-001-M-Bites. You confirm it.', 'recent-bom_code')),
    itemsBox,
    h('div', { class: 'hint' }, 'What the bot does: it confirms the old flavour with you, swaps every item of the old flavour for the new one, asks the Mixing quantities, sets code, name and Active, saves, then Update cost. Version, base qty, unit, routing, dates and Default stay as they are.'),
    h('div', { class: 'toolbar', style: 'margin-top:12px' }, h('button', { class: 'btn primary', id: 'bom-start', onclick: start }, 'Start'))), rulesCard);
  drawRules(); gate(); App.tidyHints(view);
} });
App.on('state', gate); App.on('job', gate); App.on('browser', gate);
})();

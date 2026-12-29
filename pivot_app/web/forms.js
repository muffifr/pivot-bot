/* Forms tab: the WhatsApp forms Claude put in pivot_data/forms, and how far each work order is (see forms.py). */
(() => {
const { h, svg, $ } = App;
let root, data = { forms: [], auto: true, folder: '' };
const CLS = { complete: 'done', running: 'active', starting: 'active', 'needs you': 'bad', error: 'bad', 'check in Pivot': 'bad', stopped: 'bad',
  hold: 'skip', 'waiting for materials': 'run', 'waiting for number': 'run' };
const NO_START = ['complete', 'hold', 'error', 'check in Pivot'];

async function load() { try { data = await App.api('/api/forms'); } catch (e) { return; } draw(); }
async function start(f) {
  const auto = App.mode() === 'auto';
  if (!(await App.confirm((f.work_order ? 'Go on with ' + f.work_order : 'Make the work order') + '?',
    `Batch ${f.batch}\n${f.item}\nForm date: ${f.form_date}\n\nThe bot ` + (f.work_order ? 'opens it and runs the steps that are not done' : 'makes it (Save, Submit, Approve, Release) and runs the steps')
    + ' up to the first step without a number.', 'Start'))) return;
  const r = await App.api('/api/forms/run', { batch: f.batch, auto });
  if (!r.ok) return App.toast(r.error, 6000);
  App.show('run');
}
async function link(f, wo) {
  if (!wo && !(await App.confirm('No work order in Pivot?', `Only if you searched Pivot and batch ${f.batch} has none.\nThe bot may then make one.`, 'There is none', true))) return;
  const r = await App.api('/api/forms/link', { batch: f.batch, wo });
  if (!r.ok) App.toast(r.error, 6000);
  load();
}
function row(f) {
  const s = App.state, busy = s.job === 'running';
  const kids = [h('div', { class: 'grow' }, (f.batch || f.key) + (f.work_order ? '  ' + f.work_order : ''),
    h('small', {}, [f.item, f.form_date, f.step ? 'Step: ' + f.step : '', f.note, f.updated ? 'Updated ' + f.updated : ''].filter(Boolean).join('   -   '))),
    h('span', { class: 'chip ' + (CLS[f.status] || '') }, f.status === 'pending' && f.approved ? 'pending, approved' : f.status)];
  if (f.status === 'check in Pivot') {
    const i = h('input', { type: 'text', placeholder: 'WO-2026-...', 'aria-label': 'Work order number of ' + f.batch, style: 'width:140px' });
    kids.push(i, h('button', { class: 'btn small', onclick: () => i.value.trim() ? link(f, i.value) : App.toast('Type the work order number first') }, 'This is it'),
      h('button', { class: 'btn small', onclick: () => link(f, '') }, 'None in Pivot'));
  } else if (!NO_START.includes(f.status)) {
    kids.push(h('button', { class: 'btn small', disabled: busy || !s.browser, title: busy ? 'A job is running' : s.browser ? '' : 'Open the Pivot browser first', onclick: () => start(f) }, f.work_order ? 'Go on' : 'Start'));
  }
  return h('div', { class: 'item' }, kids);
}
function draw() {
  if (!root || root.contains(document.activeElement) && document.activeElement.type === 'text') return;   // you are typing a number
  const sw = h('input', { type: 'checkbox', checked: data.auto });
  sw.onchange = async () => { await App.api('/api/settings', { forms_auto: sw.checked }); App.toast(sw.checked ? 'Approved forms start by themselves' : 'Forms start only when you press Start'); load(); };
  root.replaceChildren(h('div', { class: 'card' }, h('h3', {}, 'WhatsApp forms', h('small', {}, 'made up to Cutting, then again when the numbers are in')),
    h('label', { class: 'check' }, sw, ' Start approved forms by itself'),
    data.forms.length ? h('div', { class: 'list' }, data.forms.map(row)) : h('div', { class: 'empty' }, svg('inbox'), 'No forms yet.'),
    h('div', { class: 'hint' }, 'Folder: ' + data.folder)));
}
App.addTab({ id: 'forms', title: 'Forms', icon: 'inbox', after: 'new', render(view) { root = view; draw(); }, onShow: load });
let t; const soon = () => { if (!App.tabs.forms.view.classList.contains('active')) return; clearTimeout(t); t = setTimeout(load, 300); };
['form', 'job', 'calendar', 'state'].forEach(k => App.on(k, soon));
setInterval(soon, 15000);                            // a file was added or changed
})();

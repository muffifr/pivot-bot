/* Settings: Share this app -> a ready-to-send zip, you choose what of your data goes in. */
(() => {
const { h } = App;
const card = h('div', { class: 'card', 'data-sec': 'share', style: 'max-width:640px' });
let picks = null;
async function draw() {
  const parts = await App.api('/api/share');
  if (!picks) picks = Object.fromEntries(parts.map(p => [p.id, p.on]));
  const res = h('div', {});
  const boxes = parts.map(p => {
    const c = h('input', { type: 'checkbox', checked: !!picks[p.id] }); c.onchange = () => picks[p.id] = c.checked;
    return h('label', { class: 'checks' }, c, h('span', {}, p.label, p.note ? h('small', { class: 'hint', style: 'margin-left:6px' + (/YOU/.test(p.note) ? ';color:var(--err)' : '') }, '(' + p.note + ')') : ''));
  });
  const go = async () => {
    if (picks.login && !(await App.confirm('Include your Pivot login?', 'Whoever opens this zip will be signed into Pivot AS YOU.\nOnly do this for your own other PC.', 'Include it', true))) return;
    if (picks.alerts && !(await App.confirm('Include your phone alert channel?', 'Their bot\'s alerts would go to YOUR phone.', 'Include it', true))) return;
    btn.disabled = true; btn.textContent = 'Making the zip...';
    const r = await App.api('/api/share', { parts: picks });
    btn.disabled = false; btn.textContent = 'Make share zip';
    if (!r.ok) return App.toast(r.error, 8000);
    res.replaceChildren(h('div', { class: 'banner ok', style: 'margin-top:10px' }, h('span', {}, `Ready: ${r.path}  (${r.size_text}, ${r.files} files). The folder is open with it selected: send that zip.`)));
    App.toast('Share zip ready', 5000);
  };
  const btn = h('button', { class: 'btn primary', onclick: go }, 'Make share zip');
  card.replaceChildren(
    h('h3', {}, 'Share this app', h('small', {}, 'a ready-to-send zip')),
    h('div', { class: 'hint', style: 'margin:0 0 8px' }, 'The app itself always goes in. Tick what of YOUR data goes with it. Never included: the setup files that point to this PC\'s Python, logs. The other person unzips it and double-clicks "Start Pivot Bot.vbs" (a HOW TO START note is inside).'),
    h('div', { class: 'field' }, h('span', {}, 'Include'), boxes),
    picks.login ? h('div', { class: 'hint' }, 'Close the Pivot browser first, or some login files may be skipped.') : '',
    h('div', { style: 'display:flex;gap:8px;margin-top:10px' }, btn), res);
}
const t = App.tabs.settings;
if (t) { t.view.append(card); const old = t.onShow; t.onShow = () => { old && old(); draw().then(() => App.settingsSections && App.settingsSections()); }; }
})();

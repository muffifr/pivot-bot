/* Settings: phone alerts on WhatsApp (CallMeBot). */
(() => {
const { h } = App;
const card = h('div', { class: 'card', style: 'max-width:640px;margin-top:16px' });
async function draw() {
  const s = await App.api('/api/settings');
  const txt = (key, ph, attrs = {}) => { const i = h('input', Object.assign({ type: 'text', value: s[key] ?? '', placeholder: ph }, attrs)); i.oninput = () => s[key] = attrs.type === 'number' ? Number(i.value) : i.value; return i; };
  const sw = (key, label) => { const c = h('input', { type: 'checkbox', checked: !!s[key] }); c.onchange = () => s[key] = c.checked; return h('label', { class: 'checks' }, c, label); };
  const save = async () => { await App.api('/api/settings', Object.fromEntries(Object.entries(s).filter(([k]) => k.startsWith('wa_')))); App.toast('Phone alert settings saved'); };
  const test = async () => {
    App.toast('Sending a test message...', 4000);
    const r = await App.api('/api/phone/test', { wa_phone: s.wa_phone, wa_key: s.wa_key });
    App.toast(r.ok ? 'Sent: check WhatsApp on your phone' : r.message, 9000);
  };
  card.replaceChildren(
    h('h3', {}, 'Phone alerts', h('small', {}, 'WhatsApp, through the free CallMeBot service')),
    h('div', { class: 'hint', style: 'margin:0 0 10px' },
      'One-time setup on your phone: open callmebot.com, section "Free WhatsApp API", save the number they show in your contacts and send it ',
      h('b', {}, 'I allow callmebot to send me messages'), '. You get an API key back. Put your number and that key below.'),
    sw('wa_on', 'Send alerts to my phone'),
    h('div', { class: 'two', style: 'margin-top:8px' },
      h('label', { class: 'field' }, h('span', {}, 'Your WhatsApp number (with country code)'), txt('wa_phone', '+92 300 1234567')),
      h('label', { class: 'field' }, h('span', {}, 'CallMeBot API key'), txt('wa_key', 'e.g. 123456', { autocomplete: 'off' }))),
    h('div', { class: 'field' }, h('span', {}, 'Alert me when'),
      sw('wa_needs', 'The bot needs me (a question or a manual step is waiting)'),
      sw('wa_materials', 'It is waiting for materials to be approved'),
      sw('wa_error', 'A run stopped with an error'),
      sw('wa_done', 'A run finished OK')),
    h('label', { class: 'field', style: 'max-width:300px' }, h('span', {}, 'Materials: remind me again every (minutes)'), txt('wa_materials_every', '15', { type: 'number', min: 1 })),
    h('div', { class: 'hint' }, 'Messages go from this PC to CallMeBot to your WhatsApp. They contain the work order number and the step.'),
    h('div', { style: 'display:flex;gap:8px;margin-top:12px' },
      h('button', { class: 'btn primary', onclick: save }, 'Save'),
      h('button', { class: 'btn', onclick: async () => { await save(); test(); } }, 'Save and send a test message')));
}
const t = App.tabs.settings;
if (t) { t.view.append(card); const old = t.onShow; t.onShow = () => { old && old(); draw(); }; }
})();

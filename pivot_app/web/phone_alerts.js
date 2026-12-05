/* Settings: phone alerts through the ntfy push app. */
(() => {
const { h } = App;
const card = h('div', { class: 'card', 'data-sec': 'alerts', style: 'max-width:640px' });
const MINE = k => k.startsWith('al_');
async function draw() {
  const s = await App.api('/api/settings');
  if (!s.al_topic) s.al_topic = (await App.api('/api/phone/topic')).topic;      // fresh random name, saved on Save
  const txt = (key, ph, attrs = {}) => { const i = h('input', Object.assign({ type: 'text', value: s[key] ?? '', placeholder: ph }, attrs)); i.oninput = () => s[key] = attrs.type === 'number' ? Number(i.value) : i.value; return i; };
  const sw = (key, label) => { const c = h('input', { type: 'checkbox', checked: !!s[key] }); c.onchange = () => s[key] = c.checked; return h('label', { class: 'checks' }, c, label); };
  const save = async () => { await App.api('/api/settings', Object.fromEntries(Object.entries(s).filter(([k]) => MINE(k)))); App.toast('Phone alert settings saved'); };
  const test = async () => {
    App.toast('Sending a test alert...', 4000);
    const r = await App.api('/api/phone/test', { al_server: s.al_server, al_topic: s.al_topic });
    App.toast(r.ok ? 'Sent: check your phone' : r.message, 9000);
  };
  const topic = txt('al_topic', 'pivot-bot-k7m2', { autocomplete: 'off', style: 'font-family:ui-monospace,monospace;font-size:15px' });
  const warn = h('div', { class: 'hint', style: 'color:var(--warn, #b26a00)' });
  const check = () => { warn.textContent = /^pivot-?bot$|^[a-z]+$/i.test(topic.value.trim()) ? 'Careful: a plain name like this may be used by other people too. They would see your alerts. Add a few random letters, e.g. pivot-bot-k7m2.' : ''; };
  topic.addEventListener('input', check); check();
  const copy = async () => { try { await navigator.clipboard.writeText(topic.value); App.toast('Channel name copied'); } catch (e) { topic.select(); } };
  const fresh = async () => {
    if (!(await App.confirm('Make a new channel name?', 'Your phone will then need to subscribe to the new name (the old one stops getting alerts).', 'New name'))) return;
    s.al_topic = topic.value = (await App.api('/api/phone/topic')).topic; check();
  };
  card.replaceChildren(
    h('h3', {}, 'Phone alerts', h('small', {}, 'through the free ntfy app')),
    h('div', { class: 'hint', style: 'margin:0 0 10px' },
      'One-time setup: install ', h('b', {}, 'ntfy'), ' on your phone (Play Store / App Store), tap ', h('b', {}, '+'),
      ', type the channel name below exactly, Subscribe. Then press "Save and send a test alert". Tip: in ntfy, open the channel\'s settings to choose a loud sound.'),
    sw('al_on', 'Send alerts to my phone'),
    h('label', { class: 'field', style: 'margin-top:8px' }, h('span', {}, 'Channel name (type it the same in the ntfy app; anyone who knows it can read the alerts)'),
      h('div', { style: 'display:flex;gap:6px' }, topic, h('button', { class: 'btn small', onclick: copy }, 'Copy'), h('button', { class: 'btn small', onclick: fresh }, 'New channel name')), warn),
    h('div', { class: 'field' }, h('span', {}, 'Alert me when'),
      sw('al_needs', 'The bot needs me (a question or a manual step is waiting)'),
      sw('al_materials', 'It is waiting for materials to be approved'),
      sw('al_error', 'A run stopped with an error'),
      sw('al_done', 'A run finished OK'),
      sw('al_stuck', 'A work order is stuck on the same step (see Calendar settings; once a day each)'),
      sw('al_approved', 'Materials got approved and the bot goes on again')),
    h('div', { class: 'field' }, h('span', {}, 'Daily summary'),
      sw('al_daily', 'Send a summary every day (done today, open, stuck, waiting) at'),
      txt('al_daily_time', '18:00', { type: 'time', style: 'max-width:140px' })),
    h('div', { class: 'field' }, h('span', {}, 'Ask from your phone'),
      sw('al_cmds', 'Answer commands I send to this channel in the ntfy app'),
      h('div', { class: 'hint' }, 'Send e.g.  today  ·  stuck  ·  waiting  ·  status  ·  wo 110050  ·  find mango  ·  sync  ·  auto  ·  ask  ·  update  ·  restart  ·  help. auto / ask switch the run going on now; update installs the newest version; nothing can be started or stopped from the phone. Answers come within about 15 seconds while the app runs.')),
    h('div', { class: 'two' },
      h('label', { class: 'field' }, h('span', {}, 'Materials: remind me again every (minutes)'), txt('al_every', '15', { type: 'number', min: 1 })),
      h('label', { class: 'field' }, h('span', {}, 'ntfy server (leave as is)'), txt('al_server', 'https://ntfy.sh'))),
    h('div', { class: 'hint' }, 'Alerts go from this PC to the ntfy server to your phone. They contain the work order number and the step.'),
    h('div', { style: 'display:flex;gap:8px;margin-top:12px' },
      h('button', { class: 'btn primary', onclick: save }, 'Save'),
      h('button', { class: 'btn', onclick: async () => { await save(); test(); } }, 'Save and send a test alert')));
}
const t = App.tabs.settings;
if (t) { t.view.append(card); const old = t.onShow; t.onShow = () => { old && old(); draw().then(() => App.settingsSections && App.settingsSections()); }; }
})();

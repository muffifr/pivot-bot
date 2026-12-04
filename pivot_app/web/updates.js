/* Updates tab: check a link you host (GitHub / Google Drive), install, roll back. Your data is never touched. */
(() => {
const { h, svg, $ } = App;
let S = {};
function banner(text, onclick) {
  let b = $('#update-bar');
  if (!b) { b = h('div', { id: 'update-bar', class: 'conn', style: 'background:var(--accent);cursor:pointer' }); $('#conn').after(b); }
  b.textContent = text; b.onclick = onclick; b.classList.remove('hidden');
}
function hideBanner() { const b = $('#update-bar'); if (b) b.classList.add('hidden'); }
async function waitRestart(oldVersion, msg) {
  document.body.append(h('div', { class: 'modal-bg top' }, h('div', { class: 'modal' }, h('h3', {}, msg), h('pre', {}, 'The app is restarting. This window will reload by itself.\nThe Pivot browser was closed: click "Open Pivot browser" again afterwards.'))));
  await new Promise(r => setTimeout(r, 2500));
  for (let i = 0; i < 80; i++) {
    try { const r = await fetch('/api/ping', { cache: 'no-store' }); const p = await r.json(); if (p.app === 'pivot-bot' && p.version !== oldVersion) { location.reload(); return; } } catch (e) {}
    await new Promise(r => setTimeout(r, 1000));
  }
  location.reload();
}
// Installed app (PivotBot-Setup.exe) or folder version: where it lives, and moving over from the folder version.
function installBox(st) {
  if (!st.installed) {
    return st.setup_url ? h('div', { class: 'hint', style: 'margin-bottom:12px' }, 'Folder version, in ' + st.root + '.   Want a normal Windows app instead? ',
      h('a', { href: st.setup_url, target: '_blank' }, 'Download PivotBot-Setup.exe'), '  (close this app before installing; your settings come with it).') : '';
  }
  const path = h('input', { type: 'text', placeholder: st.old || 'e.g. C:\\Users\\you\\Downloads\\pivot-app', value: st.old || '' });
  const go = async () => {
    if (!(await App.confirm('Bring over the old settings?', 'From: ' + (path.value.trim() || st.old) + '\n\nSettings, templates, calendar, history and the Pivot login are copied here (the old folder is not changed). The app restarts.', 'Bring over'))) return;
    const r = await App.api('/api/install/bring_over', { path: path.value.trim() });
    if (!r.ok) return App.toast(r.error, 8000);
    waitRestart(null, 'Brought over' + (r.error_count ? ` (${r.error_count} files could not be copied)` : '') + '. Restarting...');
  };
  return h('div', { class: 'note', style: 'margin-bottom:12px' },
    h('div', {}, h('b', {}, 'Installed app'), '  -  updates install here like before. Data: ' + st.data),
    st.moved_from ? h('div', { class: 'hint' }, 'Your settings were brought over from ' + st.moved_from) : '',
    h('details', { style: 'margin-top:6px' }, h('summary', {}, 'Bring over settings from the old Pivot Bot folder'),
      h('div', { class: 'hint' }, 'Paste the old app folder (the one with Start Pivot Bot.vbs). Close the old app and the Pivot browser first.'),
      h('div', { class: 'toolbar', style: 'margin-top:6px' }, path, h('button', { class: 'btn', onclick: go }, 'Bring over'))));
}
App.addTab({ id: 'updates', title: 'Updates', icon: 'updates', render(view) {
  const card = h('div', { class: 'card', style: 'max-width:720px' }), res = h('div', { id: 'upd-result' }), bk = h('div', {});
  view.append(card, h('div', { class: 'card', style: 'max-width:720px' }, h('h3', {}, 'Backups', h('small', {}, 'made automatically before every update')), bk));
  const draw = async () => {
    S = await App.api('/api/settings'); const st = await App.api('/api/update/status');
    const url = h('input', { type: 'text', placeholder: 'https://github.com/you/repo/releases/latest/download/pivot-app.zip', value: S.update_url || '' });
    const auto = h('input', { type: 'checkbox', checked: S.auto_check !== false });
    const file = h('input', { type: 'file', accept: '.zip', style: 'display:none' });
    file.onchange = async () => {
      const f = file.files[0]; if (!f) return;
      if (!(await App.confirm('Install this update?', `${f.name}\nThe app will restart.`, 'Install'))) return;
      // read as a data: URL (spreading the bytes into String.fromCharCode overflows the stack on real-size zips)
      const b64 = await new Promise((ok, bad) => { const rd = new FileReader(); rd.onload = () => ok(String(rd.result).split(',')[1] || ''); rd.onerror = () => bad(rd.error); rd.readAsDataURL(f); });
      file.value = '';
      const r = await App.api('/api/update/file', { b64 }); if (!r.ok) return App.toast(r.error, 7000); waitRestart(st.current, `Updating to v${r.version}...`);
    };
    const save = async () => { await App.api('/api/settings', { update_url: url.value.trim(), auto_check: auto.checked }); App.toast('Update link saved'); };
    card.replaceChildren(h('h3', {}, 'Updates', h('small', {}, `you have v${st.current}`)),
      installBox(st),
      st.frozen ? h('div', { class: 'note' }, 'This is the packaged .exe build: it cannot update itself. Use the Python version, or rebuild the exe.') : '',
      h('label', { class: 'field' }, h('span', {}, 'Update link (a direct link to pivot-app.zip, or to a version.json)'), url,
        h('div', { class: 'hint' }, 'GitHub: use the release link .../releases/latest/download/pivot-app.zip. Google Drive: share the file as "Anyone with the link" and paste the share link. Only links you host yourself are used.')),
      h('label', { class: 'checks' }, auto, 'Check for updates when the app starts'),
      h('div', { class: 'toolbar', style: 'margin-top:12px' }, h('button', { class: 'btn', onclick: save }, 'Save link'),
        h('button', { class: 'btn primary', onclick: async () => { await save(); check(true); } }, 'Check for updates'),
        h('button', { class: 'btn', onclick: () => file.click() }, 'Update from a file...'), file), res);
    bk.replaceChildren(...(st.backups.length ? st.backups.map(n => h('div', { class: 'item list' }, h('div', { class: 'grow' }, n),
      h('button', { class: 'btn small', onclick: async () => { if (!(await App.confirm('Go back to this version?', `${n}\nThe app will restart.`, 'Roll back', true))) return; const r = await App.api('/api/update/rollback', { name: n }); if (!r.ok) return App.toast(r.error, 7000); waitRestart(st.current, `Going back to v${r.version}...`); } }, 'Restore'))) : [h('div', { class: 'hint' }, 'No backups yet.')]));
    check.st = st;
  };
  async function check(manual) {
    res.replaceChildren(h('div', { class: 'hint' }, 'Checking...'));
    const r = await App.api('/api/update/check', {});
    if (!r.ok) { res.replaceChildren(h('div', { class: 'err' }, r.error)); return; }
    App.markUpdate(!!r.available); if (!r.available) hideBanner();
    if (!r.available) { res.replaceChildren(h('div', { class: 'banner ok' }, svg('ok'), h('span', {}, `You are up to date (v${r.current}).`))); return; }
    res.replaceChildren(h('div', { class: 'banner stop' }, svg('updates'), h('span', {}, `Update available: v${r.latest} (you have v${r.current}).`)),
      r.notes ? h('pre', { style: 'white-space:pre-wrap;margin:6px 0 10px' }, r.notes) : '',
      h('button', { class: 'btn primary', onclick: async () => { if (App.state.job === 'running') return App.toast('A run is in progress: finish or stop it first.', 5000);
        if (!(await App.confirm(`Install v${r.latest}?`, 'Your data, settings and templates are kept; a backup is made first.\nThe app restarts and the Pivot browser closes.', 'Install'))) return;
        const i = await App.api('/api/update/install', {}); if (!i.ok) return App.toast(i.error, 8000); waitRestart(r.current, `Updating to v${i.version}...`); } }, `Install v${r.latest}`));
  }
  App.tabs.updates.onShow = draw; App.tabs.updates.check = check; draw();
} });
// quiet check at start
(async () => {
  await new Promise(r => setTimeout(r, 2500));
  try { const s = await App.api('/api/settings'); if (!s.update_url || s.auto_check === false) return;
    const r = await App.api('/api/update/check', {}); if (r.ok && r.available) { App.markUpdate(true); banner(`Update available: v${r.latest}. Click to review.`, () => { hideBanner(); App.show('updates'); App.tabs.updates.check(false); }); } } catch (e) {}
})();
})();

/* Processes tab (names, sequence, flow chart) and Rules tab (switch rules on/off). */
(() => {
const { h, svg, $, slug } = App;
const cfg = () => App.config;
let draft = null, flowBox, listBox, msgBox, savedJson = '';
const val = p => ({ name: p.name, optional: !!p.optional, machine: p.machine || '' });
const loadDraft = () => { draft = cfg().processes.map(val); savedJson = JSON.stringify(draft); };
const rulesFor = name => cfg().rules.filter(r => r.scope === 'process' && r.enabled && slug(r.params.process) === slug(name));
const VALUE_RULES = ['decanting_weights', 'mixing_pury', 'filling_trays', 'dehydration_same'];
function badges(p) {
  const out = []; let hasValue = false;
  for (const r of rulesFor(p.name)) {
    if (r.id === 'decanting_weights') { out.push('Σ weights, max ' + r.params.per_drum_cap + '/drum'); hasValue = true; }
    else if (r.id === 'cutting_bom') out.push(`BOM "${r.params.keyword}" → you type`);
    else if (r.id === 'mixing_pury') { out.push('= Total Pury'); hasValue = true; }
    else if (r.id === 'filling_trays') { out.push('= Total Trays'); hasValue = true; }
    else if (r.id === 'dehydration_same') { out.push('= ' + r.params.source + ' if Diff. No'); hasValue = true; }
    else if (r.id === 'skip_no_difference') out.push('skip if Diff. No');
  }
  if (!hasValue) out.push('you type the output');
  return out;
}
function drawFlow() {
  if (!flowBox) return;
  const items = draft.filter(p => p.name.trim());
  flowBox.replaceChildren(...items.flatMap((p, i) => [
    h('div', { class: 'fbox' + (p.optional ? ' opt' : '') },
      h('div', { class: 'fhead' }, h('span', { class: 'fnum' }, String(i + 1)), h('b', {}, p.name), p.optional ? h('span', { class: 'chip skip' }, 'optional') : ''),
      ...badges(p).map(b => h('div', { class: 'fbadge' }, b)), p.machine ? h('div', { class: 'fmach' }, 'machine: ' + p.machine) : ''),
    i < items.length - 1 ? h('div', { class: 'farrow' }, '→') : '']));
  if (!items.length) flowBox.append(h('div', { class: 'empty' }, svg('inbox'), 'No processes yet.'));
  const dirty = JSON.stringify(draft) !== savedJson; const d = $('#proc-dirty'); if (d) d.textContent = dirty ? 'Unsaved changes' : '';
}
function drawList() {
  listBox.replaceChildren(h('div', { class: 'prow head' }, ...['Seq.', 'Process name (as in Pivot)', 'Optional', 'Machine type', '', '', ''].map(x => h('span', {}, x))),
    ...draft.map((p, i) => {
      const seq = h('input', { type: 'number', min: 1, max: draft.length, value: String(i + 1) });
      seq.onchange = () => { const at = draft.indexOf(p), to = Math.max(1, Math.min(draft.length, parseInt(seq.value) || at + 1)) - 1; if (to === at) return; draft.splice(at, 1); draft.splice(to, 0, p); drawList(); drawFlow(); };
      const name = h('input', { type: 'text', value: p.name, placeholder: 'e.g. Mixing' }); name.oninput = () => { p.name = name.value; drawFlow(); };
      const opt = h('input', { type: 'checkbox', checked: p.optional }); opt.onchange = () => { p.optional = opt.checked; drawFlow(); };
      const mach = h('input', { type: 'text', value: p.machine, placeholder: 'e.g. MIXER (blank = any)' }); mach.oninput = () => { p.machine = mach.value; drawFlow(); };
      const mv = d => () => { const at = draft.indexOf(p), j = at + d; if (j < 0 || j >= draft.length) return; [draft[at], draft[j]] = [draft[j], draft[at]]; drawList(); drawFlow(); };
      return h('div', { class: 'prow' }, seq, name, h('label', { class: 'checks' }, opt), mach,
        h('button', { class: 'ibtn', title: 'Move up', onclick: mv(-1) }, '↑'), h('button', { class: 'ibtn', title: 'Move down', onclick: mv(1) }, '↓'),
        h('button', { class: 'ibtn del', title: 'Remove', onclick: () => { draft.splice(draft.indexOf(p), 1); drawList(); drawFlow(); } }, '×'));
    }));
}
App.addTab({ id: 'processes', title: 'Processes', icon: 'flow', after: 'calendar', onShow: () => { if (!draft) loadDraft(); drawList(); drawFlow(); },
  render(view) {
    loadDraft(); flowBox = h('div', { class: 'flow' }); listBox = h('div', { class: 'plist' }); msgBox = h('div', {});
    view.append(
      h('div', { class: 'card' }, h('h3', {}, 'Process flow', h('small', {}, 'the order the bot works in; dashed = optional')), flowBox,
        h('div', { class: 'hint' }, 'Under each process: where its output comes from (the rules on the Rules tab).')),
      h('div', { class: 'card' }, h('h3', {}, 'Your processes', h('small', {}, 'the name must match the step name in Pivot (not case sensitive)'), h('span', { class: 'hint', id: 'proc-dirty', style: 'margin-left:12px;color:var(--warn)' })),
        listBox, msgBox,
        h('div', { class: 'toolbar', style: 'margin-top:10px' },
          h('button', { class: 'btn small', onclick: () => { draft.push({ name: 'New process', optional: false, machine: '' }); drawList(); drawFlow(); } }, '+ Add process'),
          h('button', { class: 'btn small', onclick: async () => { const r = await App.api('/api/config/import', {}); if (r.ok === false) App.toast(r.error, 5000); } }, 'Import from the open work order'),
          h('button', { class: 'btn small', onclick: async () => { if (await App.confirm('Reset the process list?', 'Back to the original nine processes. Rules are kept.', 'Reset', true)) { const cur = cfg().rules; await App.api('/api/config/reset', {}); await App.api('/api/config/save', { rules: Object.fromEntries(cur.map(r => [r.id, { enabled: r.enabled, params: r.params }])) }); App.config = await App.api('/api/config'); loadDraft(); drawList(); drawFlow(); } } }, 'Reset to defaults'),
          h('div', { class: 'grow' }),
          h('button', { class: 'btn primary', onclick: async () => {
            const r = await App.api('/api/config/save', { processes: draft.filter(p => p.name.trim()) });
            msgBox.replaceChildren(r.ok ? '' : h('div', { class: 'err' }, r.error)); if (r.ok) { draft = draft.filter(p => p.name.trim()); savedJson = JSON.stringify(draft); drawList(); drawFlow(); App.toast('Processes saved'); } } }, 'Save processes'))),
      h('div', { class: 'hint' }, 'Types of output: a process gets its output from a rule if one applies to its name, otherwise you type it on the New work order tab (Outputs you give yourself).'));
  } });
App.on('processes_read', ev => {
  if (ev.error) return App.toast(ev.error, 7000);
  const old = Object.fromEntries(draft.map(p => [slug(p.name), p]));
  draft = ev.processes.map(p => ({ name: p.name, optional: p.optional, machine: (old[slug(p.name)] || {}).machine || '' }));
  drawList(); drawFlow(); App.toast(`Read ${draft.length} steps from the open work order. Review them, then Save processes.`, 6000);
});
App.on('config_loaded', () => { if (!draft || JSON.stringify(draft) === savedJson) { loadDraft(); if (flowBox) { drawList(); drawFlow(); } } });

/* ---------- Rules ---------- */
const PARAM_LABEL = { process: 'Applies to the process named', source: 'Source process', per_drum_cap: 'Cap per drum', keyword: 'Word in the BOM name' };
let saveT;
function saveRules() { clearTimeout(saveT); saveT = setTimeout(async () => {
  const r = await App.api('/api/config/save', { rules: Object.fromEntries(cfg().rules.map(x => [x.id, { enabled: x.enabled, params: x.params }])) });
  App.toast(r.ok ? 'Rules saved' : r.error, r.ok ? 2200 : 7000); }, 500); }
App.addTab({ id: 'rules', title: 'Rules', icon: 'rules', after: 'processes', onShow: () => App.tabs.rules.draw(),
  render(view) {
    const wrap = h('div', { style: 'max-width:900px' }); view.append(wrap);
    const dl = h('datalist', { id: 'proc-names' });
    App.tabs.rules.draw = () => {
      dl.replaceChildren(...cfg().processes.map(p => h('option', { value: p.name })));
      wrap.replaceChildren(h('div', { class: 'hint', style: 'margin-bottom:10px' }, 'A rule is used only when its process name matches a process in your list. Switch a rule off and you type that output yourself. Changes save automatically.'),
        dl, ...cfg().rules.map(r => {
          const sw = h('input', { type: 'checkbox', checked: r.enabled }); sw.onchange = () => { r.enabled = sw.checked; card.classList.toggle('off', !r.enabled); saveRules(); };
          const params = Object.entries(r.params).map(([k, v]) => {
            const i = h('input', { type: 'text', value: v, list: ['process', 'source'].includes(k) ? 'proc-names' : null, style: k === 'per_drum_cap' ? 'max-width:110px' : '' });
            const st = h('span', { class: 'hint' });
            const check = () => { if (k === 'process' || k === 'source') { const ok = cfg().processes.some(p => slug(p.name) === slug(i.value)); st.textContent = ok ? '✓ found in your process list' : '✗ no process with this name: the rule is not used'; st.style.color = ok ? 'var(--ok)' : 'var(--err)'; } };
            i.oninput = () => { r.params[k] = i.value; check(); saveRules(); }; check();
            return h('label', { class: 'field' }, h('span', {}, PARAM_LABEL[k] || k), i, st);
          });
          const card = h('div', { class: 'card rule' + (r.enabled ? '' : ' off') },
            h('div', { class: 'rule-top' }, h('label', { class: 'switch' }, sw, h('span', { class: 'slider' })), h('b', {}, r.title), h('span', { class: 'chip ' + (r.scope === 'global' ? 'run' : '') }, r.scope === 'global' ? 'always' : 'by process name')),
            h('div', { class: 'hint', style: 'margin:4px 0 8px 52px' }, r.desc), params.length ? h('div', { class: 'rule-params' }, params) : '');
          return card;
        }));
    };
    App.tabs.rules.draw();
  } });
App.on('config_loaded', () => { if (App.tabs.rules.draw) App.tabs.rules.draw(); });
})();

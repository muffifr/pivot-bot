/* Pivot tab: the Pivot browser shown inside the app. The real browser window waits off-screen; this tab shows a live
   picture of it (Chrome screencast) and passes your mouse, keys, scrolling and pasting to it.
   Default is its own normal window; "Try showing it here" reopens it inside this tab, "Own window" reopens it normally. */
(() => {
const { h, $ } = App;
const OFF = -10000;
let root, img, stage, bar, info, cdp = null, target = null, known = new Set(), meta = null, shown = false, pollT = null, win = 'outside', lastPages = [];

class CDP {
  constructor(url) {
    this.n = 0; this.wait = new Map(); this.on = {};
    this.ready = new Promise((ok, bad) => {
      this.ws = new WebSocket(url);
      this.ws.onopen = ok; this.ws.onerror = bad;
      this.ws.onclose = () => { this.closed = true; for (const [, w] of this.wait) w.bad(new Error('closed')); this.wait.clear(); };
      this.ws.onmessage = m => {
        const d = JSON.parse(m.data);
        if (d.id && this.wait.has(d.id)) { const w = this.wait.get(d.id); this.wait.delete(d.id); d.error ? w.bad(new Error(d.error.message)) : w.ok(d.result); }
        else if (d.method && this.on[d.method]) this.on[d.method](d.params);
      };
    });
  }
  send(method, params = {}) {
    if (this.closed) return Promise.reject(new Error('closed'));
    const id = ++this.n; this.ws.send(JSON.stringify({ id, method, params }));
    return new Promise((ok, bad) => this.wait.set(id, { ok, bad }));
  }
  close() { try { this.ws.close(); } catch (e) {} }
}

function status(text) { info.textContent = text || ''; info.style.display = text ? '' : 'none'; img.style.display = text ? 'none' : ''; }

async function attach(t) {
  if (cdp) { cdp.close(); cdp = null; }
  target = t; meta = null; vp = null; logged = false;
  if (!t) return status(App.state.browser ? 'Waiting for the Pivot browser...' : 'The Pivot browser is not open. Click "Open Pivot browser".');
  const c = new CDP(t.ws); cdp = c;
  try { await c.ready; } catch (e) { return status('Could not connect to the Pivot browser. Close it and open it again.'); }
  c.on['Page.screencastFrame'] = p => {
    c.send('Page.screencastFrameAck', { sessionId: p.sessionId }).catch(() => {});
    if (c !== cdp) return;
    const first = !meta || meta.deviceWidth !== p.metadata.deviceWidth || meta.deviceHeight !== p.metadata.deviceHeight;
    meta = p.metadata; show(p.data); status('');
    if (first) setTimeout(measure, 200);                    // size changed: ask the page again
  };
  c.ws.addEventListener('close', () => { if (c === cdp) { cdp = null; setTimeout(poll, 300); } });
  await fit();
  if (shown) start();
  drawTabs();
}
// Draw frames on a canvas, decoded off the main thread; while one decodes, only the newest waiting frame is kept
// (so a slow moment never builds up a queue of old pictures).
let pending = null, decoding = false, frames = 0;
function show(b64) { pending = b64; if (!decoding) drawNext(); }
async function drawNext() {
  if (!pending) return;
  const b64 = pending; pending = null; decoding = true;
  try {
    const bin = atob(b64), buf = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) buf[i] = bin.charCodeAt(i);
    const bmp = await createImageBitmap(new Blob([buf], { type: 'image/jpeg' }));
    if (img.width !== bmp.width || img.height !== bmp.height) { img.width = bmp.width; img.height = bmp.height; }
    img.getContext('2d').drawImage(bmp, 0, 0); bmp.close(); frames++;
  } catch (e) {}
  decoding = false; if (pending) drawNext();
}
let sharp = (() => { try { return localStorage.getItem('pivot_view_sharp') === '1'; } catch (e) { return false; } })();
function start() {
  if (!cdp || !stage) return;
  // Fast: frames at the panel's size and lighter JPEG; Sharp: full screen resolution (slower on scaled screens)
  const r = stage.getBoundingClientRect(), dpr = sharp ? (window.devicePixelRatio || 1) : 1;
  cdp.send('Page.startScreencast', { format: 'jpeg', quality: sharp ? 85 : 65, maxWidth: Math.round(r.width * dpr), maxHeight: Math.round(r.height * dpr), everyNthFrame: 1 }).catch(() => {});
}
function stop() { if (cdp) cdp.send('Page.stopScreencast').catch(() => {}); }
// no picture while the app window is minimized or hidden: nobody sees it, and making it costs CPU
document.addEventListener('visibilitychange', () => { if (!shown) return; if (document.hidden) stop(); else start(); });

// keep the browser window the same size as this panel (only while it is inside the app)
async function fit() {
  if (!cdp || win !== 'inside' || !stage) return;
  const r = stage.getBoundingClientRect(); if (r.width < 50 || r.height < 50) return;
  try {
    const { windowId } = await cdp.send('Browser.getWindowForTarget');
    const ev = await cdp.send('Runtime.evaluate', { expression: '[outerWidth - innerWidth, outerHeight - innerHeight]', returnByValue: true });
    const [dx, dy] = ev.result.value || [16, 88];
    await cdp.send('Browser.setWindowBounds', { windowId, bounds: { windowState: 'normal' } });
    await cdp.send('Browser.setWindowBounds', { windowId, bounds: { left: OFF, top: OFF, width: Math.round(r.width) + dx, height: Math.round(r.height) + dy } });
  } catch (e) {}
  if (shown) start();
}
async function setWindow(where, quiet) {
  win = where; rescued = where === 'outside' ? rescued : false; blindSince = 0;
  const r = await App.api('/api/browser_window', { where });   // the browser closes and opens again the other way
  attach(null); lastPages = []; known = new Set(); drawTabs();
  if (!quiet) App.toast(r.reopened ? 'Reopening the Pivot browser ' + (where === 'outside' ? 'in its own window' : 'inside the app') + '... (your login is kept)'
                                   : (where === 'outside' ? 'The Pivot browser will open in its own window' : 'The Pivot browser will open inside the app'), 6000);
  if (where === 'outside') status(rescueMsg || 'The Pivot browser opens in its own window (the normal way).');
}
let blindSince = 0, rescued = false, rescueMsg = '';

async function poll() {
  clearTimeout(pollT);
  let r = null;
  try { r = await App.api('/api/pivotview'); } catch (e) {}
  if (r) {
    win = r.window || 'inside'; lastPages = r.pages || [];
    const ids = new Set(lastPages.map(p => p.id));
    const fresh = lastPages.filter(p => !known.has(p.id));
    known = ids;
    let t = target && ids.has(target.id) ? lastPages.find(p => p.id === target.id) : null;
    if (fresh.length && target) t = fresh[0];               // the bot opened a new tab: follow it
    if (!t) t = lastPages[0] || null;
    if (!t || !target || t.id !== target.id || !cdp) await attach(t);
    else { target = t; drawTabs(); }
    if (r.headless && !lastPages.length && App.state.browser) status('The browser runs hidden (Settings: headless).');
    // browser open but this tab cannot see it: say why, and after 15 s put the real window on screen
    if (App.state.browser && !lastPages.length && !r.headless) {
      blindSince = blindSince || Date.now();
      const why = (r.link && r.link.ok === false && r.link.text) || r.error || '';
      if (win === 'outside') status(rescueMsg || 'The Pivot browser is in its own window (the normal way). To try showing it here instead: "Try showing it here" (top right).');
      else if (Date.now() - blindSince > 15000 && !rescued) {
        rescued = true; await setWindow('outside', true);
        rescueMsg = 'Could not show the Pivot browser here' + (why ? ' (' + why + ')' : '') + '. It is open in its own window now. Send a screenshot of this to get it fixed.';
        status(rescueMsg);
        App.toast('The Pivot browser opened in its own window', 7000);
      } else if (!rescued) status('Connecting to the Pivot browser...' + (why ? '\n' + why : ''));
    } else { blindSince = 0; if (lastPages.length) rescued = false; }
  }
  drawTabs();
  if (shown && cdp) measure();
  pollT = setTimeout(poll, document.hidden ? 15000 : shown ? 1500 : 4000);
}

function drawTabs() {
  if (!bar) return;
  const tabs = lastPages.map(p => h('button', { class: 'pv-tab' + (target && p.id === target.id ? ' on' : ''), title: p.url, onclick: () => attach(p) }, (p.title || p.url || 'tab').slice(0, 40)));
  const nav = (fn) => () => cdp && cdp.send('Runtime.evaluate', { expression: fn }).catch(() => {});
  bar.replaceChildren(h('div', { class: 'pv-tabs' }, tabs),
    h('button', { class: 'btn small', title: 'Back', onclick: nav('history.back()') }, '←'),
    h('button', { class: 'btn small', title: 'Reload', onclick: () => cdp && cdp.send('Page.reload').catch(() => {}) }, '⟳'),
    win === 'inside' ? h('button', { class: 'btn small', title: sharp ? 'Sharp picture (slower). Click for Fast.' : 'Fast picture. Click for Sharp (sharper text, slower).',
      onclick: () => { sharp = !sharp; try { localStorage.setItem('pivot_view_sharp', sharp ? '1' : '0'); } catch (e) {} stop(); start(); drawTabs(); } }, sharp ? 'Sharp' : 'Fast') : '',
    win === 'inside'
      ? h('button', { class: 'btn small', title: 'Reopen the Pivot browser as its own normal window', onclick: () => setWindow('outside') }, '⇱ Own window')
      : h('button', { class: 'btn small', title: 'Experimental: reopen the Pivot browser shown inside this tab', onclick: () => setWindow('inside') }, '⇲ Try showing it here'));
}

// ---- input: mouse, wheel, keys, paste -> the browser
const MOD = e => (e.altKey ? 1 : 0) | (e.ctrlKey ? 2 : 0) | (e.metaKey ? 4 : 0) | (e.shiftKey ? 8 : 0);
// Where you clicked on the picture -> where to click in the page. The page's own visible size (innerWidth/Height) is
// the truth for clicks; Chrome's reported frame size can differ on Windows with display scaling (clicks landed high).
let vp = null, logged = false;
async function measure() {
  if (!cdp) return;
  try {
    const r = await cdp.send('Runtime.evaluate', { expression: '[innerWidth, innerHeight, devicePixelRatio]', returnByValue: true });
    vp = r.result.value;
    if (!logged && meta && img.width > 1) {
      logged = true; const b = img.getBoundingClientRect();
      App.api('/api/client_log', { line: `Pivot tab sizes: picture ${img.width}x${img.height}, Chrome says ${meta.deviceWidth}x${meta.deviceHeight} (top ${meta.offsetTop}, zoom ${meta.pageScaleFactor}), page ${vp[0]}x${vp[1]} at ${vp[2]}x, shown ${Math.round(b.width)}x${Math.round(b.height)}` }).catch(() => {});
    }
  } catch (e) {}
}
function at(e) {
  if (!meta || img.width <= 1) return null;
  const r = img.getBoundingClientRect();
  const w = vp ? vp[0] : meta.deviceWidth, hgt = vp ? vp[1] : meta.deviceHeight;
  return { x: (e.clientX - r.left) / r.width * w, y: (e.clientY - r.top) / r.height * hgt };
}
const BTN = ['left', 'middle', 'right'];
let lastMove = 0;
function mouse(type, e) {
  const p = at(e); if (!p || !cdp) return;
  cdp.send('Input.dispatchMouseEvent', { type, x: p.x, y: p.y, modifiers: MOD(e), button: type === 'mouseMoved' && !e.buttons ? 'none' : BTN[e.button] || 'left',
    buttons: e.buttons, clickCount: type === 'mouseMoved' ? 0 : (e.detail || 1) }).catch(() => {});
}
function key(e) {
  if (!cdp) return;
  if ((e.ctrlKey || e.metaKey) && (e.key === 'v' || e.key === 'V')) return;      // let the paste event bring the text
  e.preventDefault();
  const printable = e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey;
  const text = printable ? e.key : e.key === 'Enter' ? '\r' : '';
  const base = { key: e.key, code: e.code, windowsVirtualKeyCode: e.keyCode, nativeVirtualKeyCode: e.keyCode, modifiers: MOD(e) };
  cdp.send('Input.dispatchKeyEvent', { type: text ? 'keyDown' : 'rawKeyDown', text, unmodifiedText: text, ...base }).catch(() => {});
  cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', ...base }).catch(() => {});
}

App.addTab({ id: 'pivot', title: 'Pivot', icon: 'globe', render(view) {
  root = view; view.classList.add('pv-view');
  bar = h('div', { class: 'pv-bar' });
  img = h('canvas', { class: 'pv-img', width: 1, height: 1 });
  info = h('div', { class: 'pv-info' }, '');
  stage = h('div', { class: 'pv-stage', tabindex: '0' }, img, info);
  view.append(bar, stage);
  stage.addEventListener('mousedown', e => { stage.focus(); e.preventDefault(); mouse('mousePressed', e); });
  stage.addEventListener('mouseup', e => mouse('mouseReleased', e));
  stage.addEventListener('mousemove', e => { const n = Date.now(); if (n - lastMove > 30 || e.buttons) { lastMove = n; mouse('mouseMoved', e); } });
  stage.addEventListener('contextmenu', e => e.preventDefault());
  stage.addEventListener('wheel', e => { e.preventDefault(); const p = at(e); if (p && cdp) cdp.send('Input.dispatchMouseEvent', { type: 'mouseWheel', x: p.x, y: p.y, deltaX: e.deltaX, deltaY: e.deltaY, modifiers: MOD(e) }).catch(() => {}); }, { passive: false });
  stage.addEventListener('keydown', key);
  stage.addEventListener('paste', e => { const t = e.clipboardData && e.clipboardData.getData('text'); if (t && cdp) { e.preventDefault(); cdp.send('Input.insertText', { text: t }).catch(() => {}); } });
  let rt; new ResizeObserver(() => { clearTimeout(rt); rt = setTimeout(fit, 250); }).observe(stage);
  status('The Pivot browser is not open. Click "Open Pivot browser".');
  drawTabs(); poll();
}, onShow() { shown = true; start(); poll(); setTimeout(() => stage && stage.focus(), 50); } });

// leaving the tab: stop the live picture (saves CPU)
const _show = App.show.bind(App);
App.show = id => { if (id !== 'pivot' && shown) { shown = false; stop(); } _show(id); };
App.on('browser', ev => { if (ev.ready) { known = new Set(); setTimeout(poll, 600); } else attach(null); });
})();

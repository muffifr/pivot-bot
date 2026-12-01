/* Example plugin tab. App.addTab() adds a tab; App.api() talks to the server; App.on() listens to events. */
App.addTab({
  id: 'notes', title: 'Notes',
  render(view) {
    const ta = document.createElement('textarea'); ta.rows = 14; ta.placeholder = 'Notes for yourself (saved on this computer)...';
    const save = document.createElement('button'); save.className = 'btn primary'; save.textContent = 'Save notes';
    save.onclick = async () => { await App.api('/api/plugins/notes/notes', { text: ta.value }); App.toast('Notes saved'); };
    const card = document.createElement('div'); card.className = 'card'; card.style.maxWidth = '700px';
    card.append(ta, document.createElement('br'), save); view.append(card);
    this.ta = ta;
  },
  async onShow() { const r = await App.api('/api/plugins/notes/notes'); document.querySelector('#view-notes textarea').value = r.text; },
});

// Added by phone.py to SwarmChat's own viewer: a box under the open chat to write in it as the human.
// phone.py fills in __HUMAN__ (name) and __HUMAN_LABEL__ (display form).
(() => {
  const css = document.createElement('style');
  css.textContent = `
    #nk-compose { position: fixed; z-index: 7; display: none; gap: 8px; align-items: flex-end; padding: 10px 12px;
      padding-bottom: calc(10px + env(safe-area-inset-bottom)); background: var(--panel); border-top: 1px solid var(--line); }
    #nk-compose textarea { flex: 1; resize: none; max-height: 140px; font: inherit; font-size: 16px; line-height: 22px;
      color: var(--text); background: var(--side); border: 1px solid var(--line2); border-radius: 20px; padding: 9px 14px; outline: none; }
    #nk-compose textarea:focus { border-color: var(--accent); }
    #nk-compose button { flex: none; width: 40px; height: 40px; border: 0; border-radius: 50%; background: var(--accent);
      color: #fff; display: grid; place-items: center; cursor: pointer; }
    #nk-compose button:disabled { opacity: .45; cursor: default; }
    #nk-compose svg { width: 20px; height: 20px; fill: none; stroke: currentColor; stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; }
    #nk-compose .err { position: absolute; left: 16px; bottom: 100%; margin-bottom: 4px; font-size: 13px; color: var(--bad); }
    body.nk-on #main { padding-bottom: var(--nk-h, 62px); }`;
  document.head.appendChild(css);
  const box = document.createElement('form');
  box.id = 'nk-compose';
  box.innerHTML = `<div class="err" role="alert"></div>
    <textarea rows="1" aria-label="Message as __HUMAN_LABEL__" placeholder="Message as __HUMAN_LABEL__"></textarea>
    <button aria-label="Send" disabled><svg viewBox="0 0 24 24"><path d="M5 12h13M13 6l6 6-6 6"/></svg></button>`;
  document.body.appendChild(box);
  const [err, ta, btn] = [box.querySelector('.err'), box.querySelector('textarea'), box.querySelector('button')];
  // Where a message goes: the open chat, or, on a person's page, a direct message to them.
  const target = () => {
    const p = new URLSearchParams(location.hash.slice(1));
    if ((p.get('layout') || 'chat') !== 'chat' || p.get('as') || p.get('q')) return null;
    if (p.get('chat')) return {to: p.get('chat'), hint: 'Message as __HUMAN_LABEL__'};
    const who = p.get('person');
    return who && who !== '__HUMAN__' ? {to: who, dm: true, hint: `Direct message to ${who} as __HUMAN_LABEL__`} : null;
  };
  const chat = () => (target() || {}).to;
  function place() {
    const main = document.getElementById('main'), id = chat();
    const show = !!(id && main && main.offsetParent !== null);
    box.style.display = show ? 'flex' : 'none';
    if (show && ta.placeholder !== target().hint) ta.placeholder = target().hint;
    document.body.classList.toggle('nk-on', show);
    if (!show) return;
    const r = main.getBoundingClientRect();
    box.style.left = r.left + 'px'; box.style.width = r.width + 'px';
    box.style.bottom = Math.max(0, innerHeight - r.bottom) + 'px';
    document.body.style.setProperty('--nk-h', box.offsetHeight + 'px');
  }
  ta.addEventListener('input', () => {
    btn.disabled = !ta.value.trim(); err.textContent = '';
    ta.style.height = 'auto'; ta.style.height = ta.scrollHeight + 'px'; place();
  });
  ta.addEventListener('keydown', e => {  // Enter sends on a keyboard; on a phone Return stays a new line
    if (e.key === 'Enter' && !e.shiftKey && matchMedia('(hover: hover)').matches) { e.preventDefault(); box.requestSubmit(); }
  });
  box.addEventListener('submit', async e => {
    e.preventDefault();
    const text = ta.value.trim(), id = chat();
    if (!text || !id) return;
    btn.disabled = true;
    try {
      const r = await fetch('/phone/send', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                            body: JSON.stringify({chat: id, text})});
      const j = await r.json();
      if (!r.ok || j.error) throw new Error(j.error || 'Send failed (' + r.status + ')');
      ta.value = ''; ta.style.height = 'auto';
      if (target().dm && j.chat && j.chat.id) location.hash = '#layout=chat&chat=' + encodeURIComponent(j.chat.id);  // open the DM
    } catch (x) { err.textContent = x.message; btn.disabled = false; }
    place();
  });
  addEventListener('hashchange', () => setTimeout(place, 50));
  addEventListener('resize', place);
  new MutationObserver(() => requestAnimationFrame(place)).observe(document.body, {attributes: true, attributeFilter: ['class']});
  setInterval(place, 1000);  // shortcut: catches layout changes the observers miss (sidebar drag); cheap
  place();
})();

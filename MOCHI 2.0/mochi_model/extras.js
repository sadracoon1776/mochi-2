// Objectives buttons, and messages that survive a refresh of this tab.
(function extras() {
  const log = document.getElementById('messages');
  const form = document.getElementById('chatForm');
  const quick = form && form.previousElementSibling;
  if (!log || !quick) return;
  const KEY = 'mochi-screen';  // sessionStorage: gone when the tab closes

  function submit(text) {
    form.querySelector('#chatInput').value = text;
    form.requestSubmit();
  }
  function addButton(parent, label, text) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = label;
    button.addEventListener('click', () => submit(text));
    parent.appendChild(button);
  }
  // Left rail Objectives is provided by the shared desktop in bridge.js.
  // The following actions remain for an explicitly typed chat command.

  // only under MOCHI's answer to "objectives", never under other words from the model
  function decisions(bubble) {
    const asked = bubble.previousElementSibling;
    const text = bubble.firstChild ? bubble.firstChild.textContent : '';
    const at = text.indexOf('Waiting for a decision:');
    if (at < 0 || !asked || asked.textContent !== 'objectives' || bubble.querySelector('.quick')) return;
    for (const [, number] of text.slice(at).matchAll(/^(\d+)\. /gm)) {
      const row = document.createElement('div');
      row.className = 'quick';
      addButton(row, 'Accept ' + number, 'accept objective ' + number);
      addButton(row, 'Decline ' + number, 'decline objective ' + number);
      bubble.appendChild(row);
    }
  }

  try {
    const saved = JSON.parse(sessionStorage.getItem(KEY)) || [];
    if (saved.length) {
      log.textContent = '';
      for (const [kind, text] of saved) {
        const bubble = document.createElement('div');
        bubble.className = kind;
        bubble.textContent = text;
        log.appendChild(bubble);
      }
      log.scrollTop = log.scrollHeight;  // open at the newest
    }
  } catch (e) {}

  function save() {
    const all = [...log.querySelectorAll(':scope > .msg')];
    all.forEach(decisions);
    // anything from before a "forget" is not kept for a refresh
    let from = 0;
    all.forEach((bubble, i) => { if (bubble.matches('.user') && /^forget\b/i.test(bubble.textContent)) from = i; });
    const keep = all.slice(from).filter(bubble => bubble.dataset.screenRetention !== 'private').slice(-40)
      .map((bubble) => [bubble.className, typeof bubble.dataset.originalText==='string' ? bubble.dataset.originalText : bubble.firstChild ? bubble.firstChild.textContent : ''])
      .filter(([, text]) => text && text !== 'Thinking\u2026');
    try { sessionStorage.setItem(KEY, JSON.stringify(keep)); } catch (e) {}
  }
  new MutationObserver(save).observe(log, {childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['data-screen-retention']});
})();

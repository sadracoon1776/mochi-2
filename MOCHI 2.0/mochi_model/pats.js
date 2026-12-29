// Lets MOCHI know about friendly pats. Her instant reaction is the interface's own, unchanged.
(function notePats() {
  const friendly = /^(head|forehead|(ear|cheek|hand)-(left|right))$/;
  // on window, so this runs before the interface's own tap handler stops the event
  window.addEventListener('click', (event) => {
    if (!event.target.closest || event.target.closest('.chat,.settings-panel,.settings-bubble')) return;
    const button = event.target.closest('[data-zone]');
    const zone = event.detail && window.MochiZoneAt
      ? window.MochiZoneAt(event.clientX, event.clientY) : button && button.dataset.zone;
    if (!zone || !friendly.test(zone)) return;  // other taps are never sent
    fetch('/pat', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({zone}),
    }).catch(() => {});
  }, true);
})();

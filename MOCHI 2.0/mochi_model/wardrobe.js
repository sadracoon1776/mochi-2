// Same-origin selection: preserve other query parameters and the existing local session.
(() => {
  const select = document.getElementById('mochiOutfit');
  if (!select) return;
  select.addEventListener('change', () => {
    if (!['original', 'cozy', 'elegant'].includes(select.value)) return;
    const url = new URL(location.href);
    if (select.value === 'original') url.searchParams.delete('outfit');
    else url.searchParams.set('outfit', select.value);
    location.assign(url.href);
  });
})();

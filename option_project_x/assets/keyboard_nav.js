// keyboard_nav.js

console.log("keyboard_nav.js");

document.addEventListener('keydown', (e) => {
  // ─── Save on Ctrl+S ─────────────────────────────
  // Only on the Notes page (optional)
  if (window.location.pathname === '/notes' && e.ctrlKey && (e.key === 's' || e.key === 'S')) {
    const saveBtn = document.getElementById('save-notes-button');
    if (saveBtn) {
      saveBtn.click();       // trigger our Dash Save callback
      e.preventDefault();    // stop the browser from opening “Save as…”
    }
    return;  // skip the rest of the handler
  }

  // ─── Existing Shift+Arrow navigation ─────────────
   // Shift+Arrow navigation
  if (!e.shiftKey || (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight')) return;

  // only consider links in your <nav id="page-nav">
  const links = Array.from(
    document.querySelectorAll('#page-nav a[href^="/"]')
  );
  if (!links.length) return;

  const currentPath = window.location.pathname;
  // find the index of the link whose href path matches currentPath
  const activeIndex = links.findIndex(link =>
    currentPath === new URL(link.href).pathname
  );
  if (activeIndex < 0) return;

  // move left or right
  const nextIndex = e.key === 'ArrowLeft' ? activeIndex - 1 : activeIndex + 1;
  if (nextIndex < 0 || nextIndex >= links.length) return;

  window.location.href = links[nextIndex].href;
  e.preventDefault();
});
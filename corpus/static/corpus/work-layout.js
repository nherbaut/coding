/* Layout controls never rerender document text or annotation editors. */
(() => {
  const body = document.body;
  const workspace = document.querySelector('.workspace');
  const divider = document.querySelector('#panel-divider');
  const drawer = document.querySelector('#case-drawer');
  const storageKey = 'corpus-coding-panel-width';
  let preferredWidth = 320;
  try {
    const stored = Number(localStorage.getItem(storageKey));
    if (Number.isFinite(stored) && stored >= 280) preferredWidth = stored;
  } catch { /* Layout remains usable without local storage. */ }
  function resize(width = preferredWidth, persist = false) {
    const max = Math.max(280, workspace.clientWidth - 488);
    const clamped = Math.round(Math.max(280, Math.min(max, width)));
    workspace.style.setProperty('--codes-width', `${clamped}px`);
    divider.setAttribute('aria-valuemin', '280');
    divider.setAttribute('aria-valuemax', String(max));
    divider.setAttribute('aria-valuenow', String(clamped));
    if (persist) {
      preferredWidth = clamped;
      try { localStorage.setItem(storageKey, String(clamped)); } catch {}
    }
  }
  document.querySelector('#open-cases').onclick = () => drawer.showModal();
  document.querySelector('#focus-workspace').onclick = (event) => {
    const focused = body.classList.toggle('workspace-focus');
    event.currentTarget.setAttribute('aria-pressed', String(focused));
    event.currentTarget.textContent = focused ? 'Exit Focus' : 'Focus';
  };
  for (const pane of ['document', 'codes']) {
    document.querySelector(`#show-${pane}`).onclick = () => {
      window.rememberReadingPosition?.();
      workspace.dataset.pane = pane;
      for (const name of ['document', 'codes']) {
        const button = document.querySelector(`#show-${name}`);
        button.setAttribute('aria-pressed', String(name === pane));
        button.classList.toggle('secondary', name !== pane);
      }
    };
  }
  divider.addEventListener('pointerdown', (event) => {
    event.preventDefault();
    divider.setPointerCapture(event.pointerId);
  });
  divider.addEventListener('pointermove', (event) => {
    if (!divider.hasPointerCapture(event.pointerId)) return;
    resize(workspace.getBoundingClientRect().right - event.clientX, true);
  });
  for (const type of ['pointerup', 'pointercancel']) divider.addEventListener(type, (event) => {
    if (divider.hasPointerCapture(event.pointerId)) divider.releasePointerCapture(event.pointerId);
  });
  divider.addEventListener('keydown', (event) => {
    const width = Number(divider.getAttribute('aria-valuenow'));
    const values = {ArrowLeft: width + 20, ArrowRight: width - 20,
      Home: 280, End: Number(divider.getAttribute('aria-valuemax'))};
    if (!(event.key in values)) return;
    event.preventDefault();
    resize(values[event.key], true);
  });
  window.addEventListener('resize', () => resize());
  document.querySelectorAll('.workspace-menu button, .workspace-menu a').forEach((item) => {
    item.addEventListener('click', () => { document.querySelector('.workspace-menu').open = false; });
  });
  resize();
})();

/* Online-only installation. Access and the origin remain the authority. */
(() => {
  'use strict';
  if (document.querySelector('meta[name="rm-admin-remote"]')?.content !== '1') return;
  const standalone = () => matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
  const button = document.getElementById('rmInstallApp');
  let promptEvent = null;
  let locked = false;
  let offered = false;
  window.addEventListener('beforeinstallprompt', event => {
    event.preventDefault();
    if (!button || standalone() || offered || locked) return;
    offered = true;
    promptEvent = event;
    button.hidden = false;
  });
  button?.addEventListener('click', async () => {
    const pending = promptEvent;
    if (!pending) return;
    promptEvent = null;
    button.hidden = true;
    try { await pending.prompt(); await pending.userChoice; }
    catch { /* Browser cancelled or withdrew its one-shot offer. */ }
  });
  window.addEventListener('appinstalled', () => {
    promptEvent = null;
    if (button) button.hidden = true;
  });
  function lock() {
    if (locked) return;
    locked = true;
    promptEvent = null;
    document.body.classList.add('rm-pwa-locked');
    const message = document.createElement('main');
    message.className = 'rm-pwa-message';
    message.setAttribute('role', 'status');
    const title = document.createElement('h1');
    title.textContent = 'RentalManager';
    const text = document.createElement('p');
    text.textContent = 'Conéctate para continuar. Es necesario comprobar de nuevo el acceso.';
    const retry = document.createElement('button');
    retry.type = 'button';
    retry.className = 'btn btn-outline-secondary';
    retry.textContent = 'Volver a conectar';
    retry.addEventListener('click', () => location.reload());
    message.append(title, text, retry);
    // Discard the private rendered document, including detail dialogs.
    document.body.replaceChildren(message);
    document.title = 'RentalManager';
  }
  window.addEventListener('offline', lock);
  window.addEventListener('online', () => { if (locked) location.reload(); });
  window.addEventListener('pagehide', lock);
  window.addEventListener('pageshow', event => { if (event.persisted) { lock(); location.reload(); } });
  document.addEventListener('visibilitychange', () => {
    if (!standalone()) return;
    if (document.hidden) lock();
    else if (locked && navigator.onLine) location.reload();
  });
  if (!navigator.onLine) lock();
})();

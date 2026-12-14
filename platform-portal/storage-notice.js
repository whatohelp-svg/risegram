'use strict';

(() => {
  const key = 'risegram-storage-notice-v1';
  const duration = 180 * 24 * 60 * 60 * 1000;
  const notice = document.getElementById('storage-notice');
  const reset = document.getElementById('storage-notice-reset');

  if (notice && !location.hostname.endsWith('.github.io')) {
    try {
      notice.hidden = Number(localStorage.getItem(key)) > Date.now();
    } catch {
      notice.hidden = false;
    }

    notice.querySelector('button').addEventListener('click', () => {
      try {
        localStorage.setItem(key, String(Date.now() + duration));
      } catch {
        // Dismissal still works when browser storage is disabled.
      }
      notice.hidden = true;
      document.getElementById('main')?.focus();
    });
  }

  reset?.addEventListener('click', () => {
    const status = document.getElementById('storage-notice-status');
    try {
      localStorage.removeItem(key);
      status.textContent = 'Уведомление появится при следующем открытии сайта.';
    } catch {
      status.textContent = 'Браузер ограничил доступ к хранилищу сайта.';
    }
  });
})();

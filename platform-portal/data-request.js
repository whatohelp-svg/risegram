const form = document.querySelector('#erasure');
const token = sessionStorage.getItem('risegram-service-session') || sessionStorage.getItem('risegram_session');
if (token) {
  form.hidden = false;
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const button = form.querySelector('button');
    const status = form.querySelector('[role="status"]');
    if (button.disabled) return;
    button.disabled = true;
    try {
      const response = await fetch('/api/privacy/request-erasure', {
        method: 'POST', headers: {Authorization: 'Bearer ' + token}, cache: 'no-store'
      });
      if (response.status === 401) {
        status.textContent = 'Сессия истекла. Откройте ссылку поддержки ниже.';
        return;
      }
      if (!response.ok) throw new Error();
      const {ticket} = await response.json();
      status.textContent = 'Обращение №' + ticket + ' зарегистрировано. Аккаунт ожидает рассмотрения запроса.';
    } catch {
      status.textContent = 'Не удалось получить подтверждение. Попробуйте ещё раз или напишите в поддержку.';
      button.disabled = false;
    }
  });
}

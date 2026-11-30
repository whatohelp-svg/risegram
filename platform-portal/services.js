const content = document.querySelector('#content');
const status = document.querySelector('#status');
const service = document.body.dataset.service;
const production = 'https://risegram-risegram.up.railway.app';
const onPages = location.hostname.endsWith('.github.io');
let token = sessionStorage.getItem('risegram-service-session');

const errors = {
  invalid_code: 'Проверьте код из бота.',
  terms_acceptance_required: 'Примите условия в боте RiseGram и запросите код заново.',
  market_disabled: 'Маркет временно закрыт.',
  unauthorized: 'Сессия истекла. Войдите снова.',
};

function element(tag, text, parent = content) {
  const item = document.createElement(tag);
  if (text) item.textContent = text;
  parent.append(item);
  return item;
}

function panel(title) {
  const section = element('section');
  section.className = 'module-panel';
  if (title) element('h2', title, section);
  return section;
}

function input(form, title, attributes) {
  const label = element('label', title, form);
  return Object.assign(element('input', '', label), { required: true, ...attributes });
}

function button(parent, title, action) {
  const control = element('button', title, parent);
  control.type = 'button';
  control.addEventListener('click', () => run(control, action));
  return control;
}

function submit(form, title, action) {
  const control = element('button', title, form);
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    if (!control.disabled) run(control, action);
  });
}

async function run(control, action) {
  status.textContent = '';
  control.disabled = true;
  try {
    await action();
  } catch (error) {
    status.textContent = error.message;
  } finally {
    control.disabled = false;
  }
}

async function request(path, body, key) {
  const headers = {};
  if (token) headers.Authorization = 'Bearer ' + token;
  if (body) headers['Content-Type'] = 'application/json';
  if (key) headers['Idempotency-Key'] = key;
  const response = await fetch('/api/' + path, {
    method: body ? 'POST' : 'GET',
    headers,
    body: body ? JSON.stringify(body) : undefined,
    cache: 'no-store',
  });
  const data = await response.json();
  if (response.status === 401 && token) {
    signOut();
    login();
  }
  if (!response.ok || !data.ok) {
    throw new Error(data.message || errors[data.error] || data.error || 'Сервис недоступен.');
  }
  return data;
}

function signOut() {
  token = null;
  sessionStorage.removeItem('risegram-service-session');
}

function login() {
  content.replaceChildren();
  const form = element('form', '', panel('Вход в RiseGram'));
  const phone = input(form, 'Номер RiseGram', { type: 'tel', autocomplete: 'tel' });
  const code = input(form, 'Код из бота', { inputMode: 'numeric', autocomplete: 'one-time-code' });
  code.parentElement.hidden = true;
  code.disabled = true;
  let requestedPhone;
  submit(form, 'Получить код', async () => {
    if (requestedPhone !== phone.value) {
      await request('auth/request', { phone: phone.value });
      requestedPhone = phone.value;
      code.disabled = false;
      code.parentElement.hidden = false;
      code.focus();
      form.querySelector('button').textContent = 'Войти';
      status.textContent = 'Проверьте сообщения в боте RiseGram.';
      return;
    }
    const data = await request('auth/verify', { phone: requestedPhone, code: code.value });
    token = data.token;
    sessionStorage.setItem('risegram-service-session', token);
    await openService();
  });
  phone.addEventListener('input', () => {
    requestedPhone = undefined;
    code.value = '';
    code.disabled = true;
    code.parentElement.hidden = true;
    form.querySelector('button').textContent = 'Получить код';
  });
}

function wallet(user) {
  const card = element('section');
  card.className = 'wallet-card';
  element('span', 'RiseGram · Баланс', card);
  const gram = element('strong', '', card);
  const stars = element('span', '', card);
  function showBalance(balances) {
    gram.textContent = balances.gram_balance == null ? 'GRAM недоступен' : '◈ ' + balances.gram_balance + ' GRAM';
    stars.textContent = balances.risestars == null ? 'RiseStars недоступны' : balances.risestars + ' RiseStars';
  }
  showBalance(user);
  const form = element('form', '', panel('Обмен'));
  const select = element('select', '', element('label', 'Направление', form));
  element('option', 'GRAM → RiseStars', select).value = 'gram_to_stars';
  element('option', 'RiseStars → GRAM', select).value = 'stars_to_gram';
  const amount = input(form, 'Сумма', { type: 'number', min: '0.01', step: '0.01' });
  let pending;
  submit(form, 'Обменять', async () => {
    const body = { direction: select.value, amount: amount.value };
    if (!pending || JSON.stringify(pending.body) !== JSON.stringify(body)) {
      pending = { body, key: crypto.randomUUID() };
    }
    const data = await request('exchange', pending.body, pending.key);
    pending = null;
    amount.value = '';
    showBalance(data.balances);
    status.textContent = 'Обмен выполнен.';
  });
}

async function market() {
  const [marketData, inventory] = await Promise.all([request('market?type=username'), request('inventory')]);
  const marketPanel = panel('Юзернеймы в продаже');
  const list = element('ul', '', marketPanel);
  if (!marketData.items.length) element('p', 'Пока нет лотов.', marketPanel);
  for (const listing of marketData.items) {
    const row = element('li', '@' + listing.value.replace(/^@/, '') + ' · ' + listing.price + ' RiseStars', list);
    button(row, 'Купить', async () => {
      if (!confirm('Купить этот юзернейм за ' + listing.price + ' RiseStars?')) return;
      await request('market/' + listing.id + '/buy', {});
      await openService();
      status.textContent = 'Покупка завершена.';
    });
  }
  const sell = panel('Выставить юзернейм');
  const items = inventory.items.filter((item) => item.type === 'username');
  if (!items.length) {
    element('p', 'В инвентаре пока нет коллекционных юзернеймов.', sell);
    return;
  }
  const form = element('form', '', sell);
  const item = element('select', '', element('label', 'Юзернейм', form));
  for (const entry of items) element('option', '@' + entry.value.replace(/^@/, ''), item).value = entry.id;
  const price = input(form, 'Цена в RiseStars', { type: 'number', min: '1', step: '1' });
  submit(form, 'Выставить', async () => {
    await request('market', { item_id: item.value, price: price.value });
    await openService();
    status.textContent = 'Лот опубликован.';
  });
}

function games() {
  element('p', 'Тренировочные игры без ставок.');
  const rocket = panel('Crash Rocket');
  const stage = element('div', '', rocket);
  stage.className = 'game-stage';
  const icon = element('span', '🚀', stage);
  const multiplier = element('output', ' 1,00×', stage);
  let timer;
  let value = 1;
  const start = button(rocket, 'Запустить', () => {
    if (timer) return;
    value = 1;
    const started = performance.now();
    const crashAt = 1.1 + Math.random() * 3.9;
    stage.classList.add('is-running');
    icon.textContent = '🚀';
    multiplier.textContent = ' 1,00×';
    timer = setInterval(() => {
      value = Math.min(crashAt, 1 + (performance.now() - started) / 1300);
      multiplier.textContent = ' ' + value.toFixed(2).replace('.', ',') + '×';
      if (value >= crashAt) finish('Ракета упала.', '💥');
    }, 50);
  });
  function finish(message, symbol) {
    clearInterval(timer);
    timer = null;
    stage.classList.remove('is-running');
    icon.textContent = symbol;
    status.textContent = message;
    start.focus();
  }
  button(rocket, 'Зафиксировать', () => {
    if (timer) finish('Результат ' + value.toFixed(2).replace('.', ',') + '×', '✓');
  });

  const cards = panel('Хай-Лоу');
  const face = element('div', '', cards);
  face.className = 'game-stage';
  const draw = () => 1 + Math.floor(Math.random() * 13);
  const names = ['','Туз','2','3','4','5','6','7','8','9','10','Валет','Дама','Король'];
  let current = draw();
  face.textContent = names[current] + ' ♠';
  function guess(higher) {
    const next = draw();
    status.textContent = next === current ? 'Ничья.' : (next > current) === higher ? 'Угадали.' : 'Попробуйте ещё.';
    current = next;
    face.textContent = names[current] + ' ♠';
  }
  button(cards, 'Выше', () => guess(true));
  button(cards, 'Ниже', () => guess(false));
}

async function openService() {
  const { user } = await request('me');
  content.replaceChildren();
  button(content, 'Выйти', () => {
    signOut();
    login();
  });
  if (service === 'wallet') wallet(user);
  else await market();
}

if (service === 'games') {
  games();
} else if (onPages) {
  element('a', 'Открыть в RiseGram').href = production + '/' + service + '/';
} else if (token) {
  openService().catch((error) => { status.textContent = error.message; });
} else {
  login();
}

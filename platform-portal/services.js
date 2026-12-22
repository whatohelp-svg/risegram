const content = document.querySelector('#content');
const status = document.querySelector('#status');
const service = document.body.dataset.service;
const production = 'https://flygram15.up.railway.app';
const onPages = location.hostname.endsWith('.github.io');
let token = sessionStorage.getItem('risegram-service-session');

const errors = {
  invalid_code: 'Проверьте код из бота.',
  terms_acceptance_required: 'Примите условия в боте FlyGram и запросите код заново.',
  market_disabled: 'Маркет временно закрыт.',
  fragment_unavailable: 'Лоты подарков временно недоступны.',
  bad_filter: 'Проверьте номер, диапазон цены и редкость.',
  wishlist_criteria_required: 'Для уведомления укажите фильтр подарка и максимальную цену.',
  too_many_watches: 'Можно сохранить до 10 условий. Удалите одно, чтобы добавить новое.',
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
  section.className = 'module-panel rise-in';
  if (title) element('h2', title, section);
  return section;
}

function input(form, title, attributes) {
  const label = element('label', title, form);
  return Object.assign(element('input', '', label), { required: true, ...attributes });
}

function button(parent, title, action) {
  const control = element('button', title, parent);
  control.className = 'glass-button';
  control.type = 'button';
  control.addEventListener('click', () => run(control, action));
  return control;
}

function submit(form, title, action) {
  const control = element('button', title, form);
  control.className = 'glass-button primary';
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
  marketType = 'username';
  marketOffset = 0;
  giftFilters = {};
  marketRenderId++;
}

function login() {
  content.replaceChildren();
  const loginPanel = panel('Вход в FlyGram');
  loginPanel.classList.add('login-panel');
  const form = element('form', '', loginPanel);
  const info = element('p', 'Для входа нужен виртуальный номер FlyGram и одноразовый код. ', form);
  element('a', 'Условия использования', info).href = '/terms';
  info.append(' · ');
  element('a', 'Обработка данных', info).href = '/privacy';
  const consentLabel = element('label', '', form);
  consentLabel.className = 'consent-line';
  const consent = element('input', '', consentLabel);
  consent.type = 'checkbox';
  consent.required = true;
  consentLabel.append('Принимаю условия использования и ознакомился с политикой обработки данных.');
  const phone = input(form, 'Номер FlyGram', { type: 'tel', autocomplete: 'tel' });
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
      status.textContent = 'Проверьте сообщения в боте FlyGram.';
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
  card.className = 'wallet-card rise-in';
  element('span', 'FlyGram · Баланс', card);
  const gram = element('strong', '', card);
  const stars = element('span', '', card);
  function showBalance(balances) {
    gram.textContent = balances.gram_balance == null ? 'GRAM недоступен' : '◈ ' + balances.gram_balance + ' GRAM';
    stars.textContent = balances.risestars == null ? 'RiseStars недоступны' : balances.risestars + ' RiseStars';
  }
  showBalance(user);
  const transfer = element('a', 'Перевод между кошельками →', card);
  transfer.className = 'glass-button';
  transfer.href = '/web/?wallet=1';
  const form = element('form', '', panel('Обмен'));
  element('p', 'Внутренний курс: 1 GRAM = 100 RiseStars.', form);
  const select = element('select', '', element('label', 'Направление', form));
  element('option', 'GRAM → RiseStars', select).value = 'gram_to_stars';
  element('option', 'RiseStars → GRAM', select).value = 'stars_to_gram';
  const amount = input(form, 'Сумма', { type: 'number', min: '0.01', step: '0.01' });
  let pending;
  submit(form, 'Обменять', async () => {
    const toStars = select.value === 'gram_to_stars';
    const received = toStars ? Math.round(Number(amount.value) * 100) : Number(amount.value) / 100;
    if (!confirm('Обменять ' + amount.value + (toStars ? ' GRAM на ' : ' RiseStars на ') +
        received.toLocaleString('ru-RU') + (toStars ? ' RiseStars?' : ' GRAM?'))) return;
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

let marketType = 'username';
let marketOffset = 0;
let giftFilters = {};
let marketRenderId = 0;
const giftRarities = {
  permille: 'По частоте выпадения', uncommon: 'Необычная', rare: 'Редкая',
  epic: 'Эпическая', legendary: 'Легендарная',
};
const numberFormat = new Intl.NumberFormat('ru');
const starPrice = amount => numberFormat.format(amount) + ' RiseStars';

function giftSummary(gift) {
  return gift.title + ' #' + gift.number + ' · ' + gift.model;
}

function giftRow(gift, parent) {
  const row = element('li', '', parent);
  const details = element('div', '', row);
  details.className = 'fragment-details';
  element('strong', giftSummary(gift), details);
  const rarity = gift.rarity === 'permille' && gift.rarity_permille != null
    ? numberFormat.format(gift.rarity_permille / 10) + '%'
    : giftRarities[gift.rarity] || '—';
  element('small', 'Редкость модели: ' + rarity + ' · Узор: ' + gift.pattern + ' · Фон: ' + gift.backdrop, details);
  element('strong', starPrice(gift.price), details);
  const link = element('a', 'Открыть подарок в приложении', row);
  link.className = 'glass-button';
  // The native client displays the current price and confirms the purchase.
  // Do not initiate a purchase or send a FlyGram slug to external websites.
  link.href = 'tg://nft?slug=' + encodeURIComponent(gift.slug);
}

function marketTabs(kind, change) {
  const tabs = element('div');
  tabs.className = 'market-tabs';
  for (const [type, title] of [
    ['username', 'Имена'], ['number', 'Номера +888'], ['gift', 'NFT-подарки'], ['wishlist', 'Список желаний'],
  ]) {
    const tab = button(tabs, title, () => change(type));
    tab.setAttribute('aria-pressed', String(type === kind));
  }
}

async function fragmentGifts(offset, change, isCurrent) {
  const params = new URLSearchParams({ ...giftFilters, offset });
  const data = await request('fragment/gifts?' + params);
  if (!isCurrent()) return;
  const filters = panel('Поиск подарков');
  const form = element('form', '', filters);
  form.className = 'fragment-filters';
  const fields = {
    model: input(form, 'Модель', { type: 'search', maxLength: 100, required: false }),
    number: input(form, 'Номер подарка', { type: 'number', min: 1, max: 2147483647, step: '1', required: false }),
    min_price: input(form, 'Цена от, RiseStars', { type: 'number', min: 1, max: 999000000000, step: '1', required: false }),
    max_price: input(form, 'Цена до, RiseStars', { type: 'number', min: 1, max: 999000000000, step: '1', required: false }),
    rarity: element('select', '', element('label', 'Редкость модели', form)),
    max_permille: input(form, 'Редкость до, ‰', { type: 'number', min: 0, max: 1000, step: '1', required: false }),
  };
  element('option', 'Любая', fields.rarity).value = '';
  for (const [key, name] of Object.entries(giftRarities)) element('option', name, fields.rarity).value = key;
  element('small', '10 ‰ = 1%. Этот фильтр не применяется к крафтовым редкостям.', filters);
  for (const [key, field] of Object.entries(fields)) field.value = giftFilters[key] ?? '';
  const values = () => Object.fromEntries(Object.entries(fields)
    .map(([key, field]) => [key, field.value.trim()]).filter(([, value]) => value !== ''));
  submit(form, 'Найти', async () => {
    giftFilters = values();
    await change('gift');
  });
  button(form, 'Сбросить', async () => {
    giftFilters = {};
    await change('gift');
  });
  button(form, 'Следить за ценой', async () => {
    if (!form.reportValidity()) return;
    await request('fragment/wishlist', values());
    await change('wishlist');
    status.textContent = 'Условие сохранено.';
  });

  const offers = panel('Подарки в продаже');
  element('p', 'Откройте карточку в FlyGram, чтобы проверить цену и оформить покупку. Сайт не списывает баланс.', offers);
  const list = element('ul', '', offers);
  list.className = 'market-list';
  if (!data.items.length) element('p', 'Подарков по этим фильтрам не найдено.', offers);
  for (const gift of data.items) giftRow(gift, list);
  if (offset) button(offers, 'Назад', () => change('gift', Math.max(0, offset - 20)));
  if (data.next_offset != null) button(offers, 'Дальше', () => change('gift', data.next_offset));
}

async function fragmentWishlist(change, isCurrent) {
  const data = await request('fragment/wishlist');
  if (!isCurrent()) return;
  const panelView = panel('Список желаний');
  element('p', 'Здесь появляются текущие совпадения по выбранной цене. Список обновляется при открытии вкладки или по кнопке. Бот и push-уведомления пока не подключены.', panelView);
  button(panelView, 'Обновить совпадения', () => change('wishlist'));
  button(panelView, 'Добавить условие', () => change('gift'));
  if (!data.matches_available) element('p', 'Сейчас не удалось проверить лоты. Сохранённые условия на месте.', panelView);
  if (!data.watches.length) element('p', 'Выберите фильтры и максимальную цену во вкладке «NFT-подарки», затем нажмите «Следить за ценой».', panelView);
  const alerts = element('p', '', panelView);
  const matches = data.watches.filter(watch => watch.match).length;
  alerts.setAttribute('role', 'status');
  alerts.textContent = matches ? 'Найдены подходящие лоты: ' + matches : '';
  const watches = element('ol', '', panelView);
  watches.className = 'fragment-watches';
  for (const { id, criteria, match } of data.watches) {
    const item = element('li', '', watches);
    const description = [criteria.model && 'Модель: ' + criteria.model, criteria.number && '#' + criteria.number,
      criteria.rarity && giftRarities[criteria.rarity],
      criteria.max_permille != null && 'До ' + criteria.max_permille + ' ‰',
      criteria.min_price && 'От ' + starPrice(criteria.min_price), 'До ' + starPrice(criteria.max_price)
    ].filter(Boolean).join(' · ');
    element('strong', description, item);
    if (data.matches_available && !match) element('p', 'Подходящих лотов пока нет.', item);
    if (match) {
      const list = element('ul', '', item);
      list.className = 'market-list';
      giftRow(match, list);
    }
    button(item, 'Удалить условие', async () => {
      await request('fragment/wishlist/' + id + '/remove', {});
      await change('wishlist');
    });
  }
}

async function market() {
  const renderId = ++marketRenderId;
  const kind = marketType;
  const numbers = kind === 'number';
  const offset = marketOffset;
  const pageSize = 20;
  const current = () => token && renderId === marketRenderId && marketType === kind && marketOffset === offset;
  const change = async (type, start = 0) => {
    marketType = type;
    marketOffset = start;
    await openService();
  };
  marketTabs(kind, change);
  if (kind === 'gift') return fragmentGifts(offset, change, current);
  if (kind === 'wishlist') return fragmentWishlist(change, current);
  const [data, inventory] = await Promise.all([
    request('market?type=' + kind + '&limit=21&offset=' + offset), request('inventory')
  ]);
  if (!current()) return;
  const format = value => numbers ? '+' + value.replace(/^\+/, '') : '@' + value.replace(/^@/, '');
  const offers = panel(numbers ? 'Номера в продаже' : 'Имена в продаже');
  element('p', 'Ваш баланс · ' + (data.balance ?? '—') + ' RiseStars', offers);
  const list = element('ul', '', offers);
  list.className = 'market-list';
  if (!data.items.length) element('p', 'Здесь пока нет лотов.', offers);
  for (const listing of data.items.slice(0, pageSize)) {
    const row = element('li', '', list);
    const name = format(listing.value);
    element('span', name + ' · ' + listing.price + ' RiseStars', row);
    button(row, listing.mine ? 'Снять' : 'Купить', async () => {
      if (!confirm(listing.mine ? 'Снять ' + name + ' с продажи?' : 'Купить ' + name + ' за ' + listing.price + ' RiseStars?')) return;
      await request('market/' + listing.id + (listing.mine ? '/cancel' : '/buy'), {});
      await change(kind);
      status.textContent = listing.mine ? 'Лот снят с продажи.' : 'Покупка завершена.';
    });
  }
  if (offset) button(offers, 'Назад', () => change(kind, offset - pageSize));
  if (data.items.length > pageSize) button(offers, 'Дальше', () => change(kind, offset + pageSize));
  const sell = panel(numbers ? 'Продать номер' : 'Продать имя');
  element('p', 'Комиссия с продавца — ' + data.seller_fee_percent + '% от цены с округлением до целой RiseStar. Покупатель платит цену лота.', sell);
  element('a', 'Оплата и возвраты', sell).href = '/refunds';
  const items = inventory.items.filter(item => item.type === kind && !item.in_use && (!numbers || item.value.startsWith('888')));
  if (!items.length) {
    element('p', numbers ? 'Для продажи нужен свободный номер +888.' : 'Для продажи нужно неактивное коллекционное имя.', sell);
    return;
  }
  const form = element('form', '', sell);
  const item = element('select', '', element('label', numbers ? 'Номер' : 'Имя', form));
  for (const entry of items) element('option', format(entry.value), item).value = entry.id;
  const price = input(form, 'Цена в RiseStars', { type: 'number', min: data.minimum, max: data.maximum, step: '1' });
  submit(form, 'Выставить', async () => {
    if (!confirm('Выставить ' + item.selectedOptions[0].textContent + ' за ' + price.value + ' RiseStars?')) return;
    await request('market', { item_id: item.value, price: price.value });
    await change(kind);
    status.textContent = 'Лот опубликован.';
  });
}

async function games(user) {
  const balance = element('p');
  balance.className = 'game-balance';
  function showBalance(account) {
    balance.textContent = 'Баланс: ' + (account.gram_balance ?? '—') + ' GRAM · ' +
      (account.risestars ?? '—') + ' RiseStars';
  }
  showBalance(user);
  const form = element('form', '', panel('Новый раунд'));
  element('p', 'При старте спишется указанная ставка. Проигрыш означает потерю всей ставки.', form);
  const kind = element('select', '', element('label', 'Игра', form));
  element('option', 'Crash Rocket', kind).value = 'crash';
  element('option', 'Хай-Лоу', kind).value = 'hl';
  const currency = element('select', '', element('label', 'Валюта', form));
  element('option', 'RiseStars', currency).value = 'stars';
  element('option', 'GRAM', currency).value = 'gram';
  const bet = input(form, 'Ставка', { type: 'number', min: '1', max: '100000000', step: '1' });
  currency.addEventListener('change', () => {
    bet.step = currency.value === 'gram' ? '0.01' : '1';
  });

  const table = panel('Текущий раунд');
  const stage = element('div', '', table);
  stage.className = 'game-stage';
  const icon = element('span', '', stage);
  const output = element('output', '', stage);
  const result = element('p', '', table);
  let round;
  let serverOffset = 0;
  let pendingStart;
  let busy = false;
  let timer;
  let poll;
  const higher = button(table, 'Выше', () => play('hi'));
  const lower = button(table, 'Ниже', () => play('lo'));
  const cash = button(table, 'Забрать', () => play('cash'));
  submit(form, 'Поставить', async () => {
    if (busy) return;
    const body = { kind: kind.value, currency: currency.value, bet: bet.value };
    const intent = JSON.stringify(body);
    if (!pendingStart || pendingStart.intent !== intent) pendingStart = { intent, key: crypto.randomUUID() };
    busy = true;
    try {
      const data = await request('games/round', body, pendingStart.key);
      pendingStart = undefined;
      render(data.round);
      showBalance((await request('me')).user);
    } finally {
      busy = false;
      updateControls();
    }
  });

  async function play(action) {
    if (busy || !round || round.status !== 'active') return;
    busy = true;
    updateControls();
    try {
      const { round: updated } = await request('games/round/' + round.id, { action, version: round.version });
      render(updated);
      if (updated.status !== 'active') showBalance((await request('me')).user);
    } finally {
      busy = false;
      updateControls();
    }
  }

  function updateControls() {
    const active = round?.status === 'active';
    const isCards = round?.kind === 'hl';
    form.parentElement.hidden = Boolean(active);
    table.hidden = !round;
    higher.hidden = lower.hidden = !active || !isCards;
    higher.disabled = busy || !round?.can_guess_higher;
    lower.disabled = busy || !round?.can_guess_lower;
    cash.hidden = !active;
    cash.disabled = busy || !active || (!isCards && Date.now() / 1000 + serverOffset < round.starts_at);
  }

  function render(next) {
    clearInterval(timer);
    clearTimeout(poll);
    const previousCard = round?.card;
    round = next;
    updateControls();
    if (!next) return;
    serverOffset = next.server_time - Date.now() / 1000;
    updateControls();
    const active = next.status === 'active';
    const rocket = next.kind === 'crash';
    icon.textContent = rocket ? (next.status === 'lost' ? '💥' : '🚀') : next.card;
    if (!rocket && previousCard && previousCard !== next.card
        && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
      icon.animate([{ transform: 'rotateY(90deg)', opacity: 0.4 }, { transform: 'rotateY(0)' }], { duration: 240 });
    }
    result.textContent = ({
      won: 'Выигрыш: ' + next.payout + (next.currency === 'gram' ? ' GRAM' : ' RiseStars'),
      lost: 'Раунд проигран.',
      refunded: 'Ставка возвращена.',
    })[next.status] || '';
    const setFactor = (factor) => {
      output.textContent = ' · ' + factor.toFixed(2).replace('.', ',') + '×';
    };
    setFactor(next.multiplier);
    stage.classList.remove('is-running');
    if (!active || !rocket) return;
    const animate = () => {
      if (!token || !stage.isConnected) {
        clearInterval(timer);
        clearTimeout(poll);
        return;
      }
      const elapsed = Date.now() / 1000 + serverOffset - next.starts_at;
      stage.classList.toggle('is-running', elapsed >= 0);
      if (elapsed < 0) output.textContent = ' Старт через ' + Math.ceil(-elapsed) + ' с';
      else setFactor(Math.min(100, Math.exp(next.growth * elapsed)));
      updateControls();
    };
    timer = setInterval(animate, 60);
    animate();
    async function check() {
      if (!token || !stage.isConnected || round !== next) return;
      if (!busy) {
        try {
          const { round: updated } = await request('games/round');
          if (round !== next) return;
          if (updated?.status !== 'active' || updated.id !== next.id) {
            render(updated);
            showBalance((await request('me')).user);
            return;
          }
        } catch (error) {
          status.textContent = error.message;
        }
      }
      poll = setTimeout(check, 400);
    }
    poll = setTimeout(check, 400);
  }

  render((await request('games/round')).round);
}

async function openService() {
  const { user } = await request('me');
  content.replaceChildren();
  const tools = element('div');
  tools.className = 'session-tools';
  button(tools, 'Выйти', () => {
    signOut();
    login();
  });
  if (service === 'wallet') wallet(user);
  else if (service === 'games') await games(user);
  else await market();
}

if (onPages) {
  const link = element('a', 'Открыть в FlyGram');
  link.className = 'glass-button primary';
  link.href = production + '/' + service + '/';
} else if (token) {
  openService().catch((error) => { status.textContent = error.message; });
} else {
  login();
}

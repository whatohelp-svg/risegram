'use strict';

const el = id => document.getElementById(id);
const make = (tag, text = '') => Object.assign(document.createElement(tag), {textContent: text});
const styled = (tag, className, text) => Object.assign(make(tag, text), {className});
const motion = matchMedia('(prefers-reduced-motion: no-preference)');
const formatter = new Intl.NumberFormat('ru-RU');
const number = value => formatter.format(Number(value) || 0);
let state;
let section = 'overview';
let busy = false;

const modules = {
  overview: ['Обзор', 'Управление', 'layout-grid', 'silver', 'Основные показатели и быстрый доступ к разделам FlyGram.'],
  stats: ['Аналитика', 'Управление', 'chart-column', 'bright', 'Регистрации, активность игроков, покупки и движение лотов за последние дни.'],
  users: ['Пользователи', 'Аккаунты', 'users', 'bright', 'Поиск по имени или номеру, статусы и карточки пользователей FlyGram.'],
  vermenu: ['Верификации', 'Аккаунты', 'badge-check', 'pearl', 'Метки подтверждения для аккаунтов, групп и каналов.'],
  nftmenu: ['NFT-юзернеймы', 'Аккаунты', 'at-sign', 'silver', 'Управление коллекционными именами и их владельцами.'],
  legacy: ['Перенос номеров', 'Аккаунты', 'phone-forwarded', 'bright', 'Номера для привязки к аккаунтам, созданным в прошлых версиях.'],
  localgifts: ['Подарки', 'Экономика', 'gift', 'steel', 'Коллекции, цены, тиражи и расписание новых дропов.'],
  mkt: ['Маркет', 'Экономика', 'store', 'bright', 'Лоты с коллекционными именами и номерами.'],
  buys: ['Покупки', 'Экономика', 'receipt', 'pearl', 'История платежей, статусы и управление возвратами.'],
  compensation: ['Массовая компенсация', 'Экономика', 'gift', 'silver', 'Проверьте сумму и список получателей перед подтверждением.'],
  grant: ['Валюта', 'Экономика', 'wallet', 'light', 'Пополнения и списания GRAM и RiseStars.'],
  postmenu: ['Звёзды поста', 'Экономика', 'star', 'light', 'Управление административными звёздами на публикациях.'],
  scam: ['Жалобы', 'Модерация', 'shield-alert', 'steel', 'Проверьте обращения о SCAM и FAKE и примите решение по заявке.'],
  risks: ['Выдать SCAM / FAKE', 'Модерация', 'shield-alert', 'steel', 'Поставить предупреждение об обмане или поддельном профиле.'],
  riskclear: ['Снять SCAM / FAKE', 'Модерация', 'shield-check', 'pearl', 'Снять предупреждение с аккаунта, группы или канала.'],
  ban: ['Блокировки', 'Модерация', 'hammer', 'steel', 'Изменить статус блокировки конкретного игрока.'],
  sup: ['Поддержка', 'Модерация', 'life-buoy', 'bright', 'История обращений и инструменты поддержки клиентов.'],
  recoverlist: ['Восстановление', 'Аккаунты', 'rotate-ccw', 'pearl', 'Аккаунты с активным сроком восстановления и поиск запросов из клиента.'],
  restorephone: ['Поиск восстановления', 'Аккаунты', 'rotate-ccw', 'pearl', 'Найти запрос на восстановление по номеру или имени.'],
  delphone: ['Отложенное удаление', 'Аккаунты', 'trash-2', 'light', 'Запустить 30-дневный срок, в течение которого аккаунт можно восстановить.'],
  purgephone: ['Удаление навсегда', 'Аккаунты', 'trash-2', 'steel', 'Сразу запустить удаление после проверки аккаунта и подтверждения владельца.'],
  feat: ['Функции', 'Настройки', 'toggle-left', 'pearl', 'Переключатели отдельных модулей FlyGram.'],
  tasks: ['Задания', 'Настройки', 'list-checks', 'light', 'Кампании, награды и число выполнений.'],
  testers: ['Тестеры', 'Настройки', 'flask-conical', 'silver', 'Команда тестирования и управление доступом.'],
  cast: ['Рассылка', 'Настройки', 'megaphone', 'silver', 'Подготовить сообщение, проверить его и отправить игрокам.'],
  logs: ['Журнал действий', 'Настройки', 'scroll-text', 'bright', 'Последние действия админки в хронологическом порядке.'],
  autojoin: ['Автовступление', 'Настройки', 'user-round-plus', 'pearl', 'Пространства, к которым подключаются новые аккаунты.'],
  maint: ['Техработы', 'Настройки', 'wrench', 'light', 'Просмотреть состояние сервиса и переключить режим техработ.'],
  admins: ['Администраторы', 'Настройки', 'shield', 'silver', 'Назначить администратора или отозвать доступ к панели.'],
  dbmenu: ['База данных', 'Настройки', 'database', 'silver', 'Обслуживание хранилища FlyGram и просмотр состояния.'],
  command: ['Команды', 'Настройки', 'wrench', 'silver', 'Результат выполнения команды.'],
};

const verificationIcons = {
  risegram: 'badge-risegram', major: 'badge-major', official: 'badge-check', hold: 'badge-hold',
  developer: 'badge-code', tester: 'flask-conical', moderator: 'shield', admin: 'shield-check',
  media: 'badge-media', headadmin: 'badge-headadmin', support: 'life-buoy',
};

function route(item) {
  return item.action.split(':')[1];
}

function icon(name) {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  const use = document.createElementNS(ns, 'use');
  use.setAttribute('href', '/admin/nav-icons.svg#' + name);
  svg.classList.add('nav-icon');
  svg.setAttribute('aria-hidden', 'true');
  svg.append(use);
  return svg;
}

function label(text) {
  if (text.startsWith('◀')) return 'Назад';
  if (text.startsWith('▶') && text.length <= 3) return 'Далее';
  return text.replace(/^[\p{Extended_Pictographic}\uFE0F\u200D\s]+/u, '').trim() || text;
}

async function post(url, data) {
  const res = await fetch('/admin/' + url, {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-RiseGram-Admin': '1'},
    body: JSON.stringify(data),
  });
  if (res.ok) return res.json();
  if (url === 'console' && (res.status === 401 || res.status === 403 && data.mode === 'current')) {
    el('app').hidden = true;
    el('login').hidden = false;
  }
  const errors = {401: 'Запросите новый код командой /webadmin.',
    403: 'Действие недоступно для вашей роли или этого экрана.',
    503: 'База FlyGram временно недоступна. Можно открыть обзор и аналитику.',
    409: 'Экран изменился. Откройте раздел заново.'};
  if (res.status === 400 && data.mode === 'dropPreview') throw new Error(await res.text());
  throw new Error(errors[res.status] || 'Не удалось получить ответ. Перед повтором проверьте состояние операции.');
}

function navigate(item, fromNavigation = false) {
  const key = route(item);
  if (key === 'stats') openPanel('analytics', undefined, fromNavigation);
  else openPanel('action', item.action, fromNavigation);
}

function control(item) {
  const button = styled('button', 'glass-button', label(item.label));
  button.type = 'button';
  if (item.style) button.dataset.kind = item.style;
  button.disabled = item.action === 'adm:noop';
  button.onclick = () => navigate(item);
  return button;
}

function nav() {
  if (!state) return;
  const query = el('search').value.trim().toLocaleLowerCase('ru');
  const groups = new Map();
  for (const item of state.nav) {
    const key = route(item);
    const [title, group, symbol, , description] = modules[key];
    if (!(title + ' ' + item.label + ' ' + description).toLocaleLowerCase('ru').includes(query)) continue;
    if (!groups.has(group)) {
      const block = make('section');
      block.append(make('h2', group));
      groups.set(group, block);
    }
    const button = make('button', key === 'scam' && /\(\d+\)/.test(item.label) ? title + ' ' + item.label.match(/\(\d+\)/)[0] : title);
    button.prepend(icon(symbol));
    if (key === section) button.setAttribute('aria-current', 'page');
    button.onclick = () => navigate(item, true);
    groups.get(group).append(button);
  }
  if (section === 'overview') el('overviewNav').setAttribute('aria-current', 'page');
  else el('overviewNav').removeAttribute('aria-current');
  el('nav').replaceChildren(...['Управление', 'Аккаунты', 'Экономика', 'Модерация', 'Настройки']
    .filter(group => groups.has(group)).map(group => groups.get(group)));
}

function heading() {
  const [title, group, symbol, tone, description] = modules[section];
  el('sectionHeading').dataset.tone = tone;
  el('sectionGroup').textContent = group;
  el('title').textContent = title;
  el('sectionDescription').textContent = description;
  el('sectionSymbol').replaceChildren(icon(symbol));
  el('access').textContent = state.owner ? 'Владелец' : 'Администратор';
}

function displayTable(screen) {
  const {columns, rows, actions, note, kind} = screen.table;
  const view = el('structured');
  const head = styled('div', 'table-head');
  head.append(make('h2', screen.text), styled('div', 'table-actions'));
  head.lastChild.append(...actions.map(control));
  view.append(head);
  if (note) view.append(styled('p', 'table-note', note));
  if (!rows.length) {
    view.append(styled('p', 'empty', 'Здесь пока нет записей.'));
    return;
  }
  if (kind === 'table') {
    const frame = styled('div', 'table-frame');
    const table = make('table');
    table.setAttribute('aria-label', screen.text);
    const header = table.createTHead().insertRow();
    const hasActions = rows.some(row => row.buttons.length);
    for (const title of [...columns, ...(hasActions ? ['Действия'] : [])]) {
      const th = make('th', title);
      th.scope = 'col';
      header.append(th);
    }
    const body = table.createTBody();
    for (const entry of rows) {
      const row = body.insertRow();
      for (const value of entry.cells) row.append(make('td', value ?? '—'));
      if (hasActions) {
        const cell = row.insertCell();
        const controls = styled('div', 'table-actions');
        controls.append(...entry.buttons.map(control));
        cell.append(controls);
      }
    }
    frame.append(table);
    view.append(frame);
    return;
  }
  const records = styled('div', {cards: 'record-grid', timeline: 'timeline', switches: 'switch-list'}[kind]);
  for (const entry of rows) {
    const card = styled('article', kind === 'switches' ? 'record switch-row' : 'record');
    card.append(make('h3', entry.cells[0] ?? '—'));
    if (kind === 'switches') {
      const toggle = make('button');
      toggle.type = 'button';
      toggle.setAttribute('role', 'switch');
      toggle.setAttribute('aria-label', entry.cells[0]);
      toggle.setAttribute('aria-checked', String(entry.cells[1]));
      toggle.onclick = () => navigate(entry.buttons[0]);
      card.append(toggle);
    } else {
      const fields = make('dl');
      for (const [index, value] of entry.cells.slice(1).entries()) {
        const field = make('div');
        field.append(make('dt', columns[index + 1]), make('dd', value ?? '—'));
        fields.append(field);
      }
      card.append(fields);
      if (entry.buttons.length) {
        const controls = styled('div', 'table-actions');
        controls.append(...entry.buttons.map(control));
        card.append(controls);
      }
    }
    records.append(card);
  }
  view.append(records);
}

function renderReadout(text) {
  const groups = text.trim().split(/\n\s*\n/u).filter(Boolean);
  for (const [index, group] of groups.entries()) {
    const block = styled('div', index ? 'readout-block readout-detail' : 'readout-block');
    const lines = group.split('\n').map(line => line.trim()).filter(Boolean);
    block.append(...lines.map((line, position) => make(index === 0 && position === 0 ? 'h2' : 'p', label(line))));
    el('readout').append(block);
  }
}

const fields = {
  usearch: ['Имя или номер', '@имя или +номер'],
  delete_phone: ['Аккаунт', '@имя или +номер'],
  purge_phone: ['Аккаунт', '@имя или +номер'],
  restore_phone: ['Аккаунт', '@имя или +номер'],
  grant_target: ['Получатель', '@имя или +номер'],
  g_amount: ['Изменение баланса', '100 или −100', 'decimal'],
  ban_target: ['Пользователь', '@имя'],
  tester_add: ['Новый тестер', '@имя'],
  admin_add: ['Новый администратор', '@имя'],
  legacy_add: ['Старый номер', '+номер', 'tel'],
  autojoin_add: ['Канал или группа', '@имя'],
  cast_text: ['Текст рассылки', 'Сообщение для игроков', 'multiline'],
  umsg: ['Сообщение', '', 'multiline'],
  t_title: ['Название задания', '3–60 символов'],
  t_desc: ['Описание задания', '', 'multiline'],
  t_reward: ['Награда', 'Количество RiseStars', 'decimal'],
  t_channel: ['Канал', '@канал или -'],
  t_max: ['Лимит', '0 — без лимита', 'numeric'],
};

function fieldForm(visible) {
  const form = el('inputForm');
  form.hidden = !visible;
  if (!visible) return;
  const [title, placeholder, type] = fields[state.field] || ['Значение для этого действия', ''];
  const multiline = type === 'multiline' || !state.field;
  const short = form.elements.value;
  const long = form.elements.message;
  el('fieldLabel').textContent = title;
  short.hidden = short.disabled = multiline;
  short.required = !multiline;
  short.placeholder = placeholder;
  short.inputMode = type && !multiline ? type : 'text';
  long.hidden = long.disabled = !multiline;
  long.required = multiline;
  long.placeholder = placeholder;
  form.querySelector('button').textContent = ['purge_phone', 'delete_phone', 'grant_target', 'ban_target', 'restore_phone'].includes(state.field)
    ? 'Найти аккаунт' : state.field === 'cast_text' ? 'Проверить текст' : state.field === 'usearch' ? 'Найти' : 'Продолжить';
}

function giftImage(id) {
  return '/admin/gifts/' + encodeURIComponent(id) + '.webp';
}

function renderScreen() {
  const {screen} = state;
  const grid = el('giftGrid');
  const form = el('dropForm');
  el('readout').replaceChildren();
  el('structured').replaceChildren();
  el('operation').dataset.danger = String(section === 'purgephone' || screen.buttons.some(item =>
    item.action.startsWith('adm:delconfirm:') && label(item.label) === 'Удалить навсегда'));
  if (screen.table) displayTable(screen);
  else if (screen.text) renderReadout(screen.text);
  grid.hidden = !screen.gifts;
  grid.replaceChildren(...(screen.gifts || []).map(gift => {
    const card = make('button');
    const img = document.createElement('img');
    img.alt = '';
    img.loading = 'lazy';
    img.src = giftImage(gift.id);
    card.append(img, make('span', gift.title));
    card.onclick = () => openPanel('action', 'adm:localgift:pick:' + gift.id);
    return card;
  }));
  form.hidden = !screen.editor;
  if (screen.editor) {
    if (form.dataset.gift !== screen.editor.id) form.reset();
    form.dataset.gift = screen.editor.id;
    el('giftTitle').textContent = screen.editor.title;
    el('giftImage').src = giftImage(screen.editor.id);
    el('upgradeField').hidden = !screen.editor.upgrade;
    form.elements.upgrade.disabled = !screen.editor.upgrade;
    scheduleField();
  } else delete form.dataset.gift;
  const actions = screen.table ? [] : screen.buttons.filter(item => !screen.gifts || !item.action.startsWith('adm:localgift:pick:'));
  const deck = !state.input && ['vermenu', 'nftmenu', 'risks', 'riskclear'].includes(section) && actions.length > 2;
  if (deck) {
    const grid = styled('div', 'action-grid');
    for (const action of actions) {
      const tile = control(action);
      tile.classList.add('action-tile');
      const [, actionRoute, mode, mark] = action.action.split(':');
      const isBack = /^(назад|отмена|в админку)$/iu.test(label(action.label)) || actionRoute === 'home';
      if (!isBack) {
        const symbol = actionRoute === 'verinput' ? verificationIcons[mark]
          : actionRoute === 'verpick' ? (mode === 'grant' ? 'badge-check' : 'shield-alert') : modules[section][2];
        tile.prepend(icon(symbol || 'badge-check'));
      }
      grid.append(tile);
    }
    el('structured').append(grid);
  }
  el('controls').replaceChildren(...(deck ? [] : actions.map(control)));
  fieldForm(state.input && !screen.editor && !screen.buttons.some(item => item.action === 'adm:localgift:publish' || item.action.startsWith('adm:localgift:deliver:')));
}

function scheduleField() {
  const form = el('dropForm');
  const later = form.elements.when.value === 'later';
  el('dateField').hidden = !later;
  form.elements.start.required = later;
}
el('dropForm').onchange = scheduleField;
el('dropForm').onsubmit = event => {
  event.preventDefault();
  const f = event.target.elements;
  openPanel('dropPreview', {qty: Number(f.qty.value), price: Number(f.price.value),
    upgrade: f.upgrade.checked && !f.upgrade.disabled, when: f.when.value, start: f.start.value});
};

function countUp(node, final) {
  const target = Number(final) || 0;
  node.setAttribute('aria-label', number(target));
  node.textContent = number(motion.matches ? 0 : target);
  if (!target || !motion.matches) return;
  let start;
  function step(now) {
    if (!node.isConnected) return;
    start ??= now;
    const progress = Math.min(1, (now - start) / 1160);
    node.textContent = number(progress === 1 ? target : Math.round(target * (1 - (1 - progress) ** 3)));
    if (progress < 1) requestAnimationFrame(step);
  }
  requestAnimationFrame(step);
}

function summary(data, analytics) {
  const s = data.stats;
  const items = [
    ['Пользователи', s.users, 'users'], ['Новые за сутки', s.new_day, 'user-round-plus'],
    ['Оплаченные покупки', s.purchases, 'receipt'], ['Продажи на маркете', s.market_sold, 'store'],
  ];
  if (analytics) items.push(
    ['Новые за неделю', s.new_week, 'chart-column'], ['Сыграно раундов', s.games_total, 'layout-grid'],
    ['Активные задания', s.tasks, 'list-checks'], ['Жалобы на проверке', s.scam_pending, 'shield-alert'],
  );
  el('metrics').replaceChildren(...items.map(([title, val, symbol]) => {
    const card = styled('article', 'rise-in');
    const value = make('b');
    card.append(icon(symbol), make('span', title), value);
    countUp(value, val);
    return card;
  }));
  const max = Math.max(1, ...data.days.map(([, n]) => n));
  el('bars').replaceChildren(...data.days.map(([day, n]) => {
    const column = make('div');
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    const rect = document.createElementNS(ns, 'rect');
    const gradient = document.createElementNS(ns, 'linearGradient');
    const gradientId = 'bar-' + day;
    gradient.id = gradientId;
    gradient.setAttribute('x2', '0');
    gradient.setAttribute('y2', '1');
    for (const [offset, color] of [['0%', '#fff'], ['100%', '#8b8b8b']]) {
      const stop = document.createElementNS(ns, 'stop');
      stop.setAttribute('offset', offset);
      stop.setAttribute('stop-color', color);
      gradient.append(stop);
    }
    svg.setAttribute('viewBox', '0 0 40 100');
    svg.setAttribute('preserveAspectRatio', 'none');
    svg.setAttribute('aria-hidden', 'true');
    const height = 100 * n / max;
    for (const [key, value] of Object.entries({y: 100 - height, height, width: 40, rx: 4, fill: 'url(#' + gradientId + ')'})) {
      rect.setAttribute(key, value);
    }
    svg.append(gradient, rect);
    column.append(make('small', number(n)), svg, make('small', day.slice(8) + '.' + day.slice(5, 7)));
    return column;
  }));
  const total = s.market_active + s.market_sold;
  const arc = el('arc');
  const dash = String(total ? 100 * s.market_sold / total : 0) + ' 100';
  arc.toggleAttribute('hidden', !s.market_sold);
  arc.setAttribute('stroke-dasharray', dash);
  arc.getAnimations().forEach(animation => animation.cancel());
  if (motion.matches && s.market_sold) {
    arc.animate([{strokeDasharray: '0 100'}, {strokeDasharray: dash}],
      {duration: 1020, delay: 160, easing: 'cubic-bezier(.22,.82,.23,1)', fill: 'backwards'});
  }
  const totalValue = make('b');
  totalValue.id = 'marketTotal';
  el('marketTotal').replaceWith(totalValue);
  countUp(totalValue, total);
  el('legend').textContent = 'Продано ' + number(s.market_sold) + ' · В продаже ' + number(s.market_active);
  el('shortcuts').replaceChildren(...(analytics ? [] : data.nav.filter(item => ['users', 'localgifts', 'scam'].includes(route(item)))
    .map(item => {
      const [title, , symbol, , description] = modules[route(item)];
      const tile = styled('button', 'shortcut card rise-in');
      tile.append(icon(symbol), make('b', title), make('small', description));
      tile.onclick = () => navigate(item);
      return tile;
    })));
}

function animateSurface(node, delay = 0) {
  if (!motion.matches) return;
  node.getAnimations().forEach(animation => animation.cancel());
  node.animate([{opacity: .1, translate: '0 34px', scale: '.985'}, {opacity: 1, translate: '0 0', scale: '1'}],
    {duration: 720, delay, easing: 'cubic-bezier(.22,.82,.23,1)', fill: 'backwards'});
}

function animateOperation() {
  animateSurface(el('operation'));
  if (!motion.matches) return;
  const entries = el('operation').querySelectorAll('.record, .table-frame tbody tr, .action-tile, #giftGrid button, #readout > :first-child, #dropForm:not([hidden]), #inputForm:not([hidden]), #controls > button');
  [...entries].slice(0, 14).forEach((node, index) => {
    node.animate([{opacity: .18, transform: 'translateY(17px)'}, {opacity: 1, transform: 'translateY(0)'}],
      {duration: 600, delay: 85 + Math.min(index, 7) * 37, easing: 'cubic-bezier(.22,.82,.23,1)', fill: 'backwards'});
  });
}

// Only route to an entry returned by the authenticated navigation endpoint.
// Never accept raw callbacks, command arguments or confirmation tokens in a URL.
let entrySection = location.hash.slice(1);
function openEntry() {
  const key = entrySection;
  entrySection = '';
  if (!key) return;
  history.replaceState(null, '', location.pathname + location.search);
  if (key === 'overview') return;
  if (key === 'command' && state.owner) {
    el('cmd').closest('details').open = true;
    el('cmd').elements.value.focus();
    return;
  }
  const item = state.nav.find(entry => route(entry) === key);
  if (item && Object.hasOwn(modules, key)) navigate(item, true);
  else el('notice').textContent = 'Раздел недоступен для этой учётной записи.';
}

async function openPanel(mode, value, fromNavigation = false) {
  if (busy) return;
  busy = true;
  el('notice').textContent = '';
  try {
    state = await post('console', {mode, value, revision: state?.revision});
    if (mode === 'action' && value === 'adm:home') {
      mode = 'overview';
      state = await post('console', {mode});
    }
    const isSummary = mode === 'overview' || mode === 'analytics';
    const old = section;
    if (isSummary) section = mode === 'analytics' ? 'stats' : 'overview';
    else if (mode === 'command') section = 'command';
    else if (mode === 'action' && state.nav.some(item => item.action === value)) section = value.split(':')[1];
    el('login').hidden = true;
    el('app').hidden = false;
    el('overview').hidden = !isSummary;
    el('operation').hidden = isSummary;
    heading();
    nav();
    if (isSummary) {
      summary(state, mode === 'analytics');
      [...el('overview').querySelectorAll('.charts article')].forEach((chart, index) => animateSurface(chart, 170 + index * 85));
    } else {
      el('inputForm').reset();
      renderScreen();
      animateOperation();
    }
    if (isSummary || old !== section) animateSurface(el('sectionHeading'));
    el('notice').textContent = state.notice || '';
    if (mode === "overview" && entrySection) queueMicrotask(openEntry);
    if (old !== section && fromNavigation) {
      el('title').focus({preventScroll: true});
      if (matchMedia('(max-width: 730px)').matches) {
        el('sectionHeading').scrollIntoView({block: 'nearest', behavior: 'instant'});
      }
    }
  } catch (err) {
    if (!el('app').hidden) {
      try {
        state = await post('console', {mode: 'current'});
        if (!el('operation').hidden) renderScreen();
        nav();
      } catch {}
    }
    el(el('app').hidden ? 'loginError' : 'notice').textContent = err.message;
  } finally {
    busy = false;
  }
}

const auth = el('auth');
const digits = [...auth.querySelectorAll('.otp-fields input')];
function distribute(index, text) {
  const code = text.replace(/\s/g,'');
  if (!code || !/^[a-f0-9]+$/i.test(code)) return false;
  if (code.length === 20) index = 0;
  if (code.length > (digits.length-index)*5) return false;
  let last = index;
  for (let offset=0; offset<code.length; offset+=5) {
    last=index+offset/5;
    digits[last].value=code.slice(offset,offset+5);
  }
  digits[Math.min(last+(digits[last].value.length===5 ? 1 : 0),3)].focus();
  return true;
}
digits.forEach((input,index)=>{
  input.addEventListener('input',()=>{
    el('loginError').textContent='';
    if(input.value.length>=5 && !distribute(index,input.value)) input.value=input.value.slice(0,5);
  });
  input.addEventListener('paste',event=>{
    const text=event.clipboardData.getData('text');
    if(text.trim().length>5 && distribute(index,text)) event.preventDefault();
  });
  input.addEventListener('keydown',event=>{
    if(event.key==='Backspace' && !input.value && index>0) {
      event.preventDefault(); digits[index-1].focus(); digits[index-1].select();
    }
  });
});
auth.onsubmit=async event=>{
  event.preventDefault();
  if(auth.dataset.stage)return;
  const code=digits.map(i=>i.value).join('');
  const motion=!matchMedia('(prefers-reduced-motion: reduce)').matches;
  const pause=ms=>new Promise(resolve=>setTimeout(resolve,motion?ms:0));
  el('loginError').textContent='';
  auth.dataset.stage='checking';
  digits.forEach(input=>input.disabled=true);
  el('authSubmit').disabled=true;
  el('authSubmit').textContent='Проверяем код…';
  try {
    await Promise.all([post('login',{code,remember:el('remember').checked,bindDevice:true}),pause(650)]);
    auth.dataset.stage='verified';
    el('authTitle').textContent='Вход подтверждён';
    el('authSubmit').textContent='Открываем панель…';
    auth.reset();
    await pause(600);
    await openPanel('overview');
  } catch(err) {
    el('loginError').textContent=err.message;
  } finally {
    delete auth.dataset.stage;
    digits.forEach(input=>input.disabled=false);
    el('authTitle').textContent='Вход в панель';
    el('authSubmit').disabled=false;
    el('authSubmit').textContent='Подтвердить вход';
    if(!el('login').hidden){ digits[0].focus(); digits[0].select(); }
  }
};
el('inputForm').onsubmit = event => {
  event.preventDefault();
  const field = event.target.elements.message.disabled ? 'value' : 'message';
  openPanel('input', event.target.elements[field].value);
};
el('cmd').onsubmit=e=>{e.preventDefault();openPanel('command',e.target.elements.value.value);};
el('overviewNav').onclick=()=>openPanel('overview', undefined, true);
el('search').oninput=nav;
el('logout').onclick=async()=>{try{await post('console',{mode:'logout'});location.reload();}catch(e){el('notice').textContent=e.message;}};
post('console',{mode:'current'}).then(()=>openPanel('overview')).catch(()=>{});

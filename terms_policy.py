"""Versioned public terms and explicit acceptance before login-code delivery."""
import asyncio
import hashlib
import html
import re
import time
from pathlib import Path
from string import Template
from aiohttp import web
import database as db
from ui import btn,kb,safe_send,esc

VERSION="2026-12-14.1"
URL="https://flygram.up.railway.app/terms"
RULES_URL="https://flygram.up.railway.app/rules"
RULES = (
    ("Аккаунт и безопасность", "Храните коды, пароли и данные сессии в секрете. Используйте свои аккаунты. "
     "О подозрительном входе или уязвимости сообщите в поддержку."),
    ("Общение", "Запрещены спам, мошенничество, фишинг, угрозы, травля, выдача себя за сотрудников "
     "и публикация чужих личных данных без законных оснований. У каждой группы могут быть дополнительные правила."),
    ("Внутренний маркет и кошелёк", "Проверяйте цену, валюту и получателя перед подтверждением. "
     "Запрещено обманывать участников сделок, обходить ограничения и получать выгоду за счёт ошибок сервиса."),
    ("Официальные пространства", "При регистрации FlyGram подключает аккаунт к группе @group, каналу @rise_gram "
     "и другим публичным пространствам из списка проекта. Из любого такого пространства можно выйти."),
    ("Модерация и обжалование", "За нарушения модерация может ограничить доступ к отдельным функциям или аккаунту. "
     "Для обжалования откройте «Поддержка» в @flygramauthbot. Укажите обстоятельства, номер операции или ссылку на сообщение."),
)
TEXT="""ПОЛЬЗОВАТЕЛЬСКОЕ СОГЛАШЕНИЕ И ПОЛИТИКА КОНФИДЕНЦИАЛЬНОСТИ RISEGRAM
Редакция от 14 декабря 2026 года

1. О FlyGram и принятии соглашения
FlyGram — самостоятельный проект, не являющийся официальным Telegram и не связанный с ним. Сервис находится в разработке. Принятие условий добровольное; если вы не согласны, не продолжайте вход. Если по применимому законодательству требуется согласие законного представителя, получите его. Существенные изменения условий публикуются в новой редакции; для новых входов требуется повторное принятие. Официальные ресурсы проекта — @rise_gram и @flygramauthbot. Связь с администрацией через «Поддержка» в @flygramauthbot или @support внутри FlyGram.

2. Аккаунт и безопасность
Используйте свой виртуальный номер FlyGram. Не передавайте коды входа, данные сессий и пароли. Запрещён доступ к чужим аккаунтам без разрешения, мошенничество, фишинг, вредоносный код, обход блокировок, травля, публикация чужих личных данных без законного основания, незаконный контент и нарушение работы сервиса. Сообщайте об уязвимостях в поддержку, не используйте их для получения выгоды.

3. Внутренние активы и покупки
RiseStars, Gram, виртуальные номера, NFT-юзернеймы и коллекционные подарки — внутренние виртуальные активы FlyGram, а не активы Telegram или гарантированные активы блокчейна TON. Они не являются денежным вкладом, инвестиционным продуктом или обещанием дохода либо вывода денег. Курс внутри проекта: 1 Gram = 100 RiseStars; он не означает курс обмена на реальные деньги.
Перед покупкой проверяйте товар, цену, валюту, получателя и условия. Внутренние покупки списывают RiseStars/Gram, а отдельные покупки через Telegram могут оплачиваться Telegram Stars. Оплата через Telegram также регулируется правилами соответствующей платформы. Платные метки, включая Hold, косметические: не подтверждают личность и не предоставляют права модератора или администратора.
Цены и доступность могут меняться для будущих покупок. При ошибочном, повторном списании или недоставленном товаре обратитесь в поддержку с номером операции; администрация проверит платёж и, при наличии оснований, предоставит исправление либо возврат доступным способом. Это не ограничивает обязательные права покупателя. Не отправляйте коды входа или платёжные секреты.
Администрация вправе исправлять ошибочные начисления и последствия эксплуатации уязвимостей, ограничивать операции при угрозе безопасности. Виртуальные активы могут изменяться при обновлениях, о существенных изменениях по возможности сообщается заранее.

4. Общение, модерация и жалобы
Соблюдайте правила групп и каналов. В официальном чате правила доступны по !правила. Модерация может ограничивать отправку сообщений, выдавать предупреждения и блокировать за нарушения. Автоматическая проверка спама использует частоту и повторяемость сообщений; спорные случаи рассматривают люди. Обжалование и исправление ошибок — через поддержку. Служебные метки могут быть отозваны при изменении роли. Запрещён обход ограничений.

5. Работа сервиса
Возможны ошибки, временные отключения, ограничения функциональности и обновления. Администрация стремится устранять ошибки и восстанавливать данные при сбоях, но не обещает непрерывную доступность. Не используйте экспериментальный сервис как единственное место хранения важных данных.

6. Изменения соглашения и связь с проектом
Об изменениях условий сообщаем в новой редакции сайта и, когда требуется, запрашиваем повторное принятие. Политика конфиденциальности, правила проекта и условия покупок доступны в разделе документов. По вопросам соглашения обращайтесь в «Поддержка» в @flygramauthbot. Обязательные права пользователей сохраняются.

7. Какие данные обрабатываются
Для работы сервиса используются внутренний ID аккаунта, виртуальный номер, имя, юзернейм, сведения о профиле и привязке к Telegram-боту, записи авторизации и сессий, технические данные соединений и журналов, сообщения и медиа, данные групп и каналов, списки контактов и взаимодействий, балансы и история операций, обращения в поддержку и записи модерации. Публичные профили, группы и каналы могут быть видны другим пользователям согласно настройкам и типу пространства. Не публикуйте секретные и лишние персональные данные. Не следует считать все чаты сквозным шифрованием.

8. Для чего используются данные
Вход и восстановление аккаунта; доставка сообщений; работа профилей, групп, подарков, валюты и покупок; предотвращение мошенничества, спама и злоупотреблений; диагностика ошибок; поддержка пользователей и исполнение применимых обязательств. Запись принятия условий хранит внутренний идентификатор, версию и дату принятия. Новости в личном чате бота приходят по отдельной подписке в настройках. Команда /unsubscribe отключает их. Коды входа, ответы поддержки и чеки доставляются отдельно.

9. Хранение, доступ и передача
Сервис использует серверную инфраструктуру, в том числе Railway и Neon, а связанный Telegram-бот используется для доставки кодов и отдельных функций. Данные могут обрабатываться инфраструктурными поставщиками и авторизованными сотрудниками в объёме, необходимом для работы и безопасности сервиса; сообщения, отправленные другим участникам, доступны получателям, а боты в группах могут обрабатывать доступные им сообщения. Возможна обработка за пределами страны пользователя. Доступ к служебным данным должен быть ограничен назначением и полномочиями. Не следует считать сервис анонимным.
Данные хранятся, пока нужны для работы аккаунта, безопасности, расчётов, разрешения споров и применимых обязательств. Резервные копии и записи операций могут сохраняться после удаления аккаунта. Точный срок зависит от категории данных и необходимости их сохранения.

10. Запросы пользователя и удаление
Через поддержку можно запросить сведения об обработке своих данных, исправление, удаление аккаунта и данных либо ограничение обработки, где это применимо. Для защиты от чужих запросов может потребоваться подтверждение владения аккаунтом без передачи кодов входа. Некоторые записи могут сохраняться, если это необходимо для безопасности, разрешения споров или соблюдения обязательных требований. Удаление аккаунта может привести к потере внутренних активов; уже отправленные сообщения у других участников могут сохраниться.

11. Контакты и изменения политики
Актуальная политика конфиденциальности опубликована в разделе документов сайта. По вопросам условий, конфиденциальности, платежей и обжалования обращайтесь в «Поддержка» в @flygramauthbot или @support внутри FlyGram. Условия не отменяют обязательные права, предусмотренные применимым законодательством.
"""
AGREEMENT, PRIVACY = TEXT.split("\n7. Какие данные обрабатываются", 1)
PRIVACY = re.sub(r"^(\d+)\. ", lambda match: f"{int(match[1]) - 6}. ",
                 "7. Какие данные обрабатываются" + PRIVACY, flags=re.MULTILINE)
DIGEST=hashlib.sha256(TEXT.encode()).hexdigest()
# A displayed revision was reused during the FlyGram rename. Distinguish the
# exact document in both new receipts and inline buttons, without deleting
# old audit records or treating an earlier document as current.
RECEIPT_REVISION=VERSION+"."+DIGEST[:16]
PENDING={}
LOCKS=[asyncio.Lock() for _ in range(128)]
BASE="https://flygram.up.railway.app"
PRIVACY_URL=BASE+"/privacy"
PURCHASE_URL=BASE+"/purchase-terms"
PURCHASE_VERSION="2026-11-24.1"
# The separate purchase document uses the same published economic terms.
PURCHASE_TEXT=TEXT.split("3. Внутренние активы и покупки\n",1)[1].split("\n4. Общение",1)[0].strip()
PURCHASE_DIGEST=hashlib.sha256(PURCHASE_TEXT.encode()).hexdigest()
PROMPT=("💎 <b>Добро пожаловать в FlyGram!</b>\n\n"
        "Перед скачиванием и использованием приложения ознакомьтесь с пользовательским соглашением и политикой конфиденциальности.\n\n"
        "Нажимая «Принимаю», вы принимаете соглашение, подтверждаете ознакомление с политикой данных и право пользоваться сервисом по возрасту. Если требуется разрешение законного представителя, получите его до продолжения.\n"
        "Редакция: "+VERSION)
PURCHASE_PROMPT=("🛒 <b>Условия покупки в FlyGram</b>\n\n"
        "Перед первой покупкой ознакомьтесь с условиями оплаты, получения виртуальных товаров и возвратов.\n\n"
        "Нажимая «Принимаю», вы соглашаетесь с условиями покупок. Согласие сохраняется, повторно принимать его не нужно, пока редакция не изменится.")

def markup(uid=None):
    suffix = ":" + str(uid) if uid is not None else ""
    return kb([btn("📄 Пользовательское соглашение",url=URL)],
              [btn("🔐 Политика конфиденциальности",url=PRIVACY_URL)],
              [btn("Правила проекта",url=RULES_URL)],
              [btn("✅ Принимаю","terms:accept:"+RECEIPT_REVISION+suffix,style="success")],
              [btn("Не согласен","terms:decline:"+RECEIPT_REVISION+suffix)])

def purchase_markup():
    return kb([btn("📄 Условия покупки",url=PURCHASE_URL)],
              [btn("✅ Принимаю","purchase_terms:accept:"+PURCHASE_VERSION,style="success")],
              [btn("Отмена","purchase_terms:decline:"+PURCHASE_VERSION)])

async def purchase_accepted(uid):
    return bool(await db.fetchone("SELECT 1 AS x FROM rg_terms_acceptance WHERE tg_id=? AND version=? AND document_hash=?",
                                  (uid,"purchase:"+PURCHASE_VERSION,PURCHASE_DIGEST)))

async def accept_purchase(uid):
    await db.execute("""INSERT INTO rg_terms_acceptance(tg_id,version,document_hash,accepted_at)
        VALUES(?,?,?,?) ON CONFLICT(tg_id,version) DO NOTHING""",
        (uid,"purchase:"+PURCHASE_VERSION,PURCHASE_DIGEST,db.now()))

async def accepted(uid):
    return bool(await db.fetchone(
        "SELECT 1 AS x FROM rg_terms_acceptance WHERE tg_id=? AND version IN (?,?) AND document_hash=?",
        (uid,VERSION,RECEIPT_REVISION,DIGEST)))

async def accept(uid):
    await db.execute("""INSERT INTO rg_terms_acceptance(tg_id,version,document_hash,accepted_at)
        SELECT ?,?,?,? WHERE NOT EXISTS (
            SELECT 1 FROM rg_terms_acceptance WHERE tg_id=? AND version IN (?,?) AND document_hash=?
        ) ON CONFLICT(tg_id,version) DO NOTHING""",
        (uid,RECEIPT_REVISION,DIGEST,db.now(),uid,VERSION,RECEIPT_REVISION,DIGEST))

def lock_for(uid):
    return LOCKS[uid % len(LOCKS)]

async def prompt(bot,uid,code_message=None):
    # Keep pending OTP only in volatile memory, never logs or persistent storage.
    # It must be a newly authenticated delivery from the OTP provider.
    now=time.monotonic()
    for k,v in list(PENDING.items()):
        if v[0]<now:
            PENDING.pop(k,None)
    if code_message is not None and len(PENDING)<10000:
        item=(now+120,code_message)
        PENDING[uid]=item
        def erase():
            if PENDING.get(uid) is item:
                PENDING.pop(uid,None)
        asyncio.get_running_loop().call_later(120,erase)
    sent=await safe_send(bot,uid,PROMPT,markup(uid))
    if not sent:
        PENDING.pop(uid,None)
    return sent

async def confirm(bot,uid):
    async with lock_for(uid):
        await accept(uid)
        pending=PENDING.pop(uid,None)
        if pending and pending[0]>=time.monotonic():
            return await safe_send(bot,uid,pending[1])
    return False

DOCUMENT_TEMPLATE = Template((Path(__file__).parent / "platform-portal" / "document.html").read_text(encoding="utf-8"))
DOCUMENT_LINKS = {
    "/terms": "Соглашение",
    "/privacy": "Конфиденциальность",
    "/cookies": "Cookie",
    "/purchase-terms": "Условия покупок",
    "/refunds": "Возвраты",
    "/data-requests": "Удаление данных",
    "/rules": "Правила проекта",
    "/contacts": "Контакты",
}


def document_paragraphs(text):
    paragraphs = []
    for line in text.strip().splitlines():
        if not line.strip():
            continue
        tag = "h2" if line.partition(". ")[0].isdigit() else "p"
        paragraphs.append(f"<{tag}>{html.escape(line)}</{tag}>")
    return "".join(paragraphs)


async def page(request):
    path = request.path
    if path == "/rules":
        title = "Правила проекта"
        body_text = ""
    elif path == "/privacy":
        title="Политика конфиденциальности FlyGram"
        body_text = "Редакция от 14 декабря 2026 года\n\n" + PRIVACY
    elif path == "/cookies":
        title = "Политика cookie и хранилища браузера"
        body_text = """Редакция от 14 декабря 2026 года

1. Что используется на сайте
Публичные страницы FlyGram используют техническое хранилище. На этих страницах нет рекламных и аналитических скриптов. Сообщение о хранилище носит информационный характер. Кнопка «Понятно» скрывает его и не принимает пользовательское соглашение.

2. Вход в кошелёк, маркет и игры
Токен входа хранится в sessionStorage текущей вкладки. Кнопка «Выйти» удаляет его. При завершении сеанса браузера токен обычно удаляется, но браузер может восстановить сессию вкладки.

3. Веб-клиент и панель управления
Веб-клиент использует localStorage и другие средства хранения браузера для сессии, настроек и кэша. Сохранение входа зависит от выбранных настроек. Панель управления использует защищённый cookie __Host-rise-admin сроком до одного часа. Выход из панели удаляет этот cookie и завершает сессию.

4. Как управлять данными
Кнопка ниже сбрасывает отметку о просмотре уведомления. Cookie и данные сайта можно удалить в настройках браузера. После очистки сохранённой сессии нужно снова войти. Закрытие уведомления хранится в localStorage до 180 дней.

5. Внешние сервисы
При открытии мини-приложения подключается Telegram Web App SDK. При переходе по ссылкам на Telegram или GitHub действуют правила этих сервисов.
"""
    elif path == "/refunds":
        title = "Как запросить возврат"
        body_text = ("Если товар не доставлен, сумма списана повторно или неверно, укажите в поддержке номер операции, товар и валюту. "
                     "Если номера нет, укажите примерное время покупки. Не передавайте пароль или код входа. "
                     "Поддержка проверит операцию и сообщит о результате. Порядок возврата зависит от способа оплаты. "
                     "Для Telegram Stars применяются также правила платформы. Обязательные права покупателя сохраняются.")
    elif path == "/data-requests":
        title = "Удаление аккаунта и персональных данных"
        body_text = ("Отправьте запрос из связанного аккаунта. Укажите, хотите ли вы удалить аккаунт целиком или отдельные данные. "
                     "Поддержка зарегистрирует обращение и может проверить владение аккаунтом. Создание обращения само по себе не удаляет данные. "
                     "Удаление аккаунта может привести к потере подарков и баланса. Сообщения у получателей, резервные копии и записи, необходимые для расчётов или исполнения обязательств, могут сохраниться.")
    elif path == "/contacts":
        title = "Контакты проекта FlyGram"
        body_text = ("По вопросам сервиса, платежей и обработки данных обратитесь в раздел «Поддержка» в @flygramauthbot. "
                     "Внутри FlyGram доступен @support. Для обращения достаточно описать вопрос.")
    elif path=="/purchase-terms":
        title="Условия покупок FlyGram"
        body_text="Редакция от 24 ноября 2026 года\n\n"+PURCHASE_TEXT+"\n\nПо вопросам платежей и возвратов: «Поддержка» в @flygramauthbot."
    else:
        title="Пользовательское соглашение FlyGram"
        body_text = AGREEMENT.split("\n", 1)[1].strip()
    content = document_paragraphs(body_text)
    if path == "/rules":
        content = "".join(f"<section><h2>{html.escape(label)}</h2><p>{html.escape(text)}</p></section>"
                          for label, text in RULES)
    form = ""
    if path == "/cookies":
        form = ('<div class="doc-request"><button type="button" class="glass-button" '
                'id="storage-notice-reset">Сбросить отметку о просмотре</button>'
                '<p id="storage-notice-status" role="status"></p></div>'
                '<script src="/storage-notice.js" defer></script>')
    if path == "/data-requests":
        form = ('<form id="erasure" class="doc-request" hidden><h2>Обращение из текущего аккаунта</h2>'
                '<p>Прошу удалить мой аккаунт и персональные данные. Поддержка проверит обращение до удаления.</p>'
                '<button class="glass-button primary" type="submit">Отправить запрос об удалении</button><p role="status"></p></form>'
                '<script src="/data-request.js" defer></script>')
    action = "data_request" if path == "/data-requests" else "support"
    action_label = "Запросить удаление" if path == "/data-requests" else "Написать в поддержку"
    links = []
    for href, label in DOCUMENT_LINKS.items():
        current = ' aria-current="page"' if href == path else ""
        links.append(f'<a href="{href}"{current}>{label}</a>')
    body = DOCUMENT_TEMPLATE.substitute(title=html.escape(title), content=content, form=form,
                                        navigation="".join(links), action=action, action_label=action_label)
    return web.Response(text=body, content_type="text/html", headers={
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    })

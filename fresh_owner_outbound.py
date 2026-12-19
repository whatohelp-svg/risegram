"""Outbound-only proof adapter for the existing aiogram Bot client."""
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

class OwnerOTPOutbound:
    def __init__(self, bot, *, owner_id, bot_id):
        if bot.id != bot_id or type(owner_id) is not int or owner_id <= 0:
            raise ValueError("unexpected configured Bot API identity or owner")
        self.__bot = bot
        self.__owner = owner_id

    def _check(self, owner_id):
        if owner_id != self.__owner:
            raise ValueError("wrong recipient")

    async def invite(self, owner_id, url):
        self._check(owner_id)
        keyboard = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
            text="Прочитать и принять условия", web_app=WebAppInfo(url=url))]])
        await self.__bot.send_message(owner_id, "Вы запросили код для входа во FlyGram. "
            "Откройте страницу только если запрос сделали вы.", reply_markup=keyboard,
            protect_content=True, request_timeout=5)

    async def code(self, owner_id, code):
        self._check(owner_id)
        await self.__bot.send_message(owner_id,
            f"Одноразовый код входа FlyGram: {code}. Никому не сообщайте его.",
            protect_content=True, request_timeout=5)

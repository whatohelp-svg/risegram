"""Opt-in private same-bot launcher. No poller, old DB or payment handling."""
from dataclasses import dataclass
from typing import Awaitable, Callable
import inspect
import re
import time
from collections import OrderedDict

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo

COMMAND = "/start flygram_fresh"
PATH = "/fresh-signup/v1"
READY_KEY = "flygram_fresh_ordinary_launcher"
LIMIT = 4096

@dataclass(frozen=True)
class FreshLauncherProof:
    """Injected only by a mounted fresh grant endpoint after its readiness proof."""
    origin: str
    ready: Callable[[], bool | Awaitable[bool]]
    invite: Callable[[int], Awaitable[str | None]] | None = None


def verified_proof(app, env):
    if env.get("FLYGRAM_FRESH_START_ENABLED")!="1" or app is None:
        return None
    proof=app.get(READY_KEY)
    if not isinstance(proof,FreshLauncherProof) or proof.invite is None:
        return None
    local=env.get("RAILWAY_PUBLIC_DOMAIN","").strip().lower()
    if not re.fullmatch(r"[a-z0-9]+(?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9]+(?:[a-z0-9-]*[a-z0-9])?)+",local):
        return None
    expected="https://"+local
    if proof.origin != expected:
        return None
    route=any(r.method=="GET" and r.resource.canonical==PATH for r in app.router.routes())
    return proof if route else None


class FreshPrivateStart:
    def __init__(self, *, enabled, clock=time.monotonic):
        self.enabled=enabled
        self.clock=clock
        self.last=OrderedDict()

    @staticmethod
    def _exact(event):
        if (not isinstance(event,Message) or event.text!=COMMAND or event.chat.type!="private"
                or event.from_user is None or event.from_user.is_bot or event.from_user.id<=0
                or event.chat.id!=event.from_user.id or event.sender_chat is not None
                or event.via_bot is not None or event.forward_origin is not None
                or event.business_connection_id is not None or event.is_automatic_forward
                or event.successful_payment is not None or event.refunded_payment is not None
                or event.invoice is not None):
            return False
        return any(e.type=="bot_command" and e.offset==0 and e.length==6 for e in (event.entities or ()))

    async def handle(self,event,proof):
        if not self.enabled or not self._exact(event):
            return False
        now=self.clock()
        user=event.from_user.id
        if now-self.last.get(user,float("-inf"))<6:
            return True
        self.last[user]=now
        self.last.move_to_end(user)
        if len(self.last)>LIMIT:
            self.last.popitem(last=False)
        url = None
        try:
            if isinstance(proof,FreshLauncherProof) and proof.invite is not None:
                availability = proof.ready()
                if inspect.isawaitable(availability):
                    availability = await availability
                if availability is True:
                    candidate = await proof.invite(user)
                    if (isinstance(candidate,str) and candidate.startswith(proof.origin+PATH+"#reg=")
                            and candidate == proof.origin+PATH+"#reg="+candidate.rsplit("=",1)[-1]
                            and re.fullmatch(r"[A-Za-z0-9_-]{43}",candidate.rsplit("=",1)[-1])):
                        url=candidate
        except Exception:
            pass
        if url is None:
            await event.answer("Новая регистрация FlyGram пока недоступна.")
            return True
        keyboard=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="Начать новую регистрацию FlyGram",
                                web_app=WebAppInfo(url=url))
        ]])
        await event.answer("Откройте новую регистрацию. Старый аккаунт и покупки не меняются.",
                           reply_markup=keyboard)
        return True

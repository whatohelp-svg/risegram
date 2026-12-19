"""Isolated same-bot owner Mini App proof. Not wired into production."""
import asyncio
from dataclasses import dataclass
import re
import secrets
import time
from urllib.parse import parse_qs, urlsplit

from aiohttp import web

PATH = "/qa/fresh-owner"
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
           "X-Content-Type-Options": "nosniff"}
PAGE = """<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<title>Вход владельца FlyGram</title>
<h1>Вход владельца FlyGram</h1><p>Продолжайте, только если вы сами запросили код входа.</p>
<form><p><a href="/terms" target="_blank" rel="noopener">Условия использования</a></p>
<label><input required type="checkbox" id="consent"> Принимаю условия использования</label>
<button>Принять и получить код в личном чате</button></form>
<p id="result" role="status"></p><script src="/qa/fresh-owner.js" defer></script></html>"""
SCRIPT = """document.querySelector('form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const button = form.querySelector('button');
  const result = document.getElementById('result');
  button.disabled = true;
  try {
    const response = await fetch('/qa/fresh-owner', {method: 'POST',
      headers: {'Content-Type': 'application/json'}, credentials: 'omit',
      body: JSON.stringify({challenge: new URLSearchParams(location.hash.slice(1)).get('c'),
        init_data: window.Telegram?.WebApp?.initData || '',
        consent: document.getElementById('consent').checked})});
    result.textContent = response.ok ? 'Код отправлен в личный чат.' : 'Запрос недействителен. Запросите новый код в FlyGram.';
  } catch (_) {
    result.textContent = 'Нет подтверждения отправки. Запросите новый код в FlyGram.';
  }
});"""

@dataclass(frozen=True)
class Delivery:
    generation: str
    recipient: str
    delivery_id: str
    code: str
    expires_at: float

class OwnerMiniApp:
    def __init__(self, *, origin, generation, owner, recipient, terms_version,
                 verify_init_data, accept_terms, outbound, clock=time.time, journal=None, path=PATH, realm_check=None):
        endpoint = urlsplit(origin)
        if (endpoint.scheme != "https" or not endpoint.hostname or endpoint.username
                or endpoint.path or endpoint.query or endpoint.fragment or endpoint.netloc != endpoint.hostname
                or type(owner) is not int or owner <= 0 or not generation or not terms_version
                or not re.fullmatch("[0-9]{7,20}", recipient)):
            raise ValueError("invalid owner Mini App configuration")
        self.origin, self.generation, self.owner = origin, generation, owner
        self.recipient, self.terms_version, self.clock = recipient, terms_version, clock
        self.verify_init_data, self.accept_terms, self.outbound = verify_init_data, accept_terms, outbound
        self.lock = asyncio.Lock()
        self.pending = None
        self.journal = journal
        self.path, self.realm_check = path, realm_check
        self.issued = {}
        self.seen_queries = {}

    async def issue(self, delivery):
        """Only callable by an independently authenticated fresh native ingress."""
        now = self.clock()
        if (delivery.generation != self.generation or delivery.recipient != self.recipient
                or not re.fullmatch("[a-zA-Z0-9_-]{1,128}", delivery.delivery_id)
                or not re.fullmatch("[0-9]{4,16}", delivery.code)
                or not now < delivery.expires_at <= now + 120):
            return False
        async with self.lock:
            if len(self.issued) >= 256 or delivery.delivery_id in self.issued:
                return False
            if self.journal is not None and not await self.journal.reserve(delivery.delivery_id, int(now)):
                return False
            token = secrets.token_urlsafe(32)
            self.issued[delivery.delivery_id] = True
            self.pending = (token, now, delivery)
            try:
                await self.outbound.invite(self.owner, self.origin + self.path + "#c=" + token)
            except Exception:
                self.pending = None
                return False
        return True

    async def confirm(self, request):
        if request.headers.get("Origin") != self.origin or request.content_type != "application/json":
            return web.json_response({"ok": False}, status=403, headers=HEADERS)
        try:
            body = await request.json()
            assert isinstance(body, dict)
            token, raw = body.get("challenge"), body.get("init_data")
            if (body.get("consent") is not True or not isinstance(token, str)
                    or not re.fullmatch("[A-Za-z0-9_-]{43}", token)
                    or not isinstance(raw, str) or len(raw) > 8192
                    or self.verify_init_data(raw) != self.owner):
                raise ValueError
            fields = parse_qs(raw, strict_parsing=True, max_num_fields=64)
            query, stamp = fields["query_id"][0], int(fields["auth_date"][0])
            if not query or len(query) > 256:
                raise ValueError
        except (AssertionError, KeyError, TypeError, ValueError):
            return web.json_response({"ok": False}, status=403, headers=HEADERS)
        async with self.lock:
            if self.realm_check is not None and not await self.realm_check():
                return web.json_response({"ok": False}, status=503, headers=HEADERS)
            if not self.pending:
                return web.json_response({"ok": False}, status=410, headers=HEADERS)
            key, issued_at, delivery = self.pending
            now = self.clock()
            if (not secrets.compare_digest(token, key) or not int(issued_at) <= stamp <= now
                    or not 0 <= now-stamp <= 120 or not now < delivery.expires_at
                    or query in self.seen_queries):
                return web.json_response({"ok": False}, status=403, headers=HEADERS)
            self.pending = None
            self.seen_queries[query] = True
            try:
                accepted = (await self.journal.consume(delivery.delivery_id, query, self.terms_version, int(now))
                            if self.journal is not None else
                            await self.accept_terms(self.generation, self.owner, self.terms_version))
                if not accepted:
                    raise RuntimeError("could not record consent")
                if not self.clock() < delivery.expires_at:
                    raise RuntimeError("expired during consent")
                await self.outbound.code(self.owner, delivery.code)
            except Exception:
                return web.json_response({"ok": False}, status=503, headers=HEADERS)
        return web.json_response({"ok": True}, headers=HEADERS)

def install_test_routes(app, owner, *, path=PATH):
    app.router.add_get(path, lambda _: web.Response(text=PAGE.replace(PATH,path), content_type="text/html",
        headers=HEADERS | {"Content-Security-Policy": "default-src 'none'; script-src 'self' https://telegram.org; connect-src 'self'; base-uri 'none'; form-action 'none'"}))
    app.router.add_get(path + ".js", lambda _: web.Response(text=SCRIPT.replace(PATH,path),
                       content_type="application/javascript", headers=HEADERS))
    app.router.add_post(path, owner.confirm)

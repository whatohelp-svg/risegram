"""Bound work at the public aiohttp entry point, before request bodies and SQL."""
from collections import OrderedDict
from ipaddress import ip_address, ip_network
import logging
import os
import time

from aiohttp import web

log = logging.getLogger("risegram.ingress")

# Per-source burst / refill per minute, service burst / refill per minute,
# and maximum simultaneous handlers. Long polling has a separate budget.
_LIMITS = {
    "login": (6, 6, 30, 60, 6),
    "console": (32, 180, 80, 600, 12),
    "auth": (16, 24, 100, 240, 12),
    "internal": (120, 600, 240, 1200, 20),
    "ws": (12, 30, 80, 180, 64),
    "poll": (60, 360, 180, 1200, 64),
    "bot": (100, 1800, 250, 4800, 32),
    "api": (90, 900, 300, 4500, 48),
}
MAX_CLIENTS = 8192


def client_key(request):
    # Railway terminates HTTP. Only use its single, validated address for
    # throttling. Forwarding headers never grant access to a protected route.
    peer = request.remote or "unknown"
    try:
        addr = ip_address(peer)
        real = request.headers.getall("X-Real-IP", [])
        if os.getenv("RAILWAY_ENVIRONMENT_ID") and addr.is_private and len(real) == 1:
            addr = ip_address(real[0])
        if addr.version == 6:
            if addr.ipv4_mapped:
                return str(addr.ipv4_mapped)
            return str(ip_network((addr, 64), strict=False))
        return str(addr)
    except ValueError:
        return peer


def _group(request):
    path = request.path
    if path == "/admin/login":
        return "login"
    if path == "/admin/console":
        return "console"
    if path.startswith(("/api/auth/", "/api/webapp/auth/")) or path in ("/appeal", "/api/privacy/request-erasure"):
        return "auth"
    if path.startswith("/internal/"):
        return "internal"
    if path in ("/apiws", "/api/events"):
        return "ws"
    if path.startswith(("/bot", "/file/bot", "/api/bot/")):
        return "poll" if path.rsplit("/", 1)[-1].lower() == "getupdates" else "bot"
    return "api"


def _take(buckets, key, burst, rate, now):
    tokens, last = buckets.get(key, (burst, now))
    available = min(burst, tokens + (now - last) * rate / 60)
    if available < 1:
        return False
    buckets[key] = (available - 1, now)
    return True


def guard():
    clients, global_limits = OrderedDict(), {}
    running = dict.fromkeys(_LIMITS, 0)
    next_warning = {}
    large_requests = 0
    hosts = {h.strip().lower() for h in (
        os.getenv("RAILWAY_PUBLIC_DOMAIN", ""), "flygram15.up.railway.app",
        *os.getenv("FLYGRAM_ADMIN_HOSTS", "").split(",")
    ) if h.strip()}

    @web.middleware
    async def protect(request, handler):
        nonlocal large_requests
        group = _group(request)
        if request.path == "/admin" or request.path.startswith("/admin/"):
            host = request.headers.getall("Host", [])
            if len(host) != 1 or host[0].lower().removesuffix(":443") not in hosts:
                raise web.HTTPForbidden()
            origin = request.headers.getall("Origin", [])
            if origin and origin != ["https://" + host[0].lower().removesuffix(":443")]:
                raise web.HTTPForbidden()
            if request.headers.get("Sec-Fetch-Site") == "cross-site" and request.method == "POST":
                raise web.HTTPForbidden()
        if group in ("login", "console", "auth", "internal"):
            if request.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise web.HTTPUnsupportedMediaType()
            limit = 65536 if group == "internal" else 16384
            if (request.content_length or 0) > limit:
                raise web.HTTPRequestEntityTooLarge(max_size=limit, actual_size=request.content_length)
            request = request.clone(client_max_size=limit)
        now = time.monotonic()
        burst, rate, total, refill, cap = _LIMITS[group]
        key = (group, client_key(request))
        large = (group in ("api", "bot", "poll") and request.can_read_body and
                 (request.content_length is None or request.content_length > 256 * 1024))
        allowed = (running[group] < cap and (not large or large_requests < 4)
                   and _take(clients, key, burst, rate, now))
        if allowed:
            clients.move_to_end(key)
            if len(clients) > MAX_CLIENTS:
                clients.popitem(last=False)
        if not allowed or not _take(global_limits, group, total, refill, now):
            if now >= next_warning.get(group, 0):
                log.warning("ingress throttled group=%s", group)
                next_warning[group] = now + 30
            result = web.json_response({"ok": False, "error": "too_many_requests",
                                        "error_code": 429, "description": "Too many requests"},
                                       status=429, headers={"Retry-After": "2", "Cache-Control": "no-store"})
            if request.can_read_body:
                result.force_close()
            return result
        running[group] += 1
        large_requests += int(large)
        try:
            return await handler(request)
        finally:
            running[group] -= 1
            large_requests -= int(large)

    return protect

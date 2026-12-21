# FlyGram Admin 15.0

Keep FLYGRAM_NATIVE_OWNER_ID unset until the account of the owner has been verified in this exact realm. Set the positive numeric FlyGram user ID on MTProto. Never infer it from an alias, Telegram ID, first registration or another database. The old pair setting is ignored. Restart after configuration changes.

Only the owner can look up accounts, manage membership and inspect access events. Confirm the target ID before granting. Revoke from the same menu. Team membership is scoped to the configured owner. An old grant can become active again if you restore that owner in the same database.

Web destinations open the existing admin panel. The web session and its permissions are independent. Revoke separately on the web if needed. URLs identify navigation entries only. No access tokens travel in links.

For isolated tests only, set FLYGRAM_ISOLATED_DB to the exact database ending in _test or _staging. Draft publishing requires FLYGRAM_DROP_WRITES=1. Trades require the installed trade tables, FLYGRAM_TRADE_TEST=1 and FLYGRAM_TRADE_TEST_PARTNER_ID for a separately granted team member. This ID grants no role.

Check the Android menu against the site with Python, Playwright and Chromium installed.

    python3 scripts/check_admin_sections.py /path/to/Telegram

The test intercepts all requests and uses synthetic responses.

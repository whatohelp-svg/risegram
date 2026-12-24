"""Recover one approved native check overwritten by legacy issuer synchronization."""
import asyncio
from aiohttp import ClientSession, ClientTimeout
import config
from issuer_marks import command
from native_economy import transaction


async def main():
    if not config.CLEAN_RELAUNCH_BOOT or config.MTPROTO_ADMIN_API_URL != 'http://risegram-mtproto.railway.internal:2599':
        raise RuntimeError("Not FlyGram")
    async with transaction() as conn:
        row = await (await conn.execute("""
            SELECT u.id FROM users u WHERE current_database()='flygram_fresh' AND u.id=1780243200
            AND u.username='owner' AND NOT u.verified AND u.deleted_at IS NULL
            AND (SELECT request->>'verified' FROM admin_commands WHERE action='account.set_verified'
                 AND target_user_id=u.id AND actor<>'risegram-bot' AND status='completed' AND NOT dry_run
                 ORDER BY created_at DESC LIMIT 1)='true'
        """)).fetchone()
    if row:
        async with ClientSession(timeout=ClientTimeout(total=30),headers={
                "Authorization":"Bearer "+config.MTPROTO_ADMIN_API_TOKEN}) as session:
            await command(session, "/v1/accounts/set-verified", "fly15-recover-winter-check-1",
                          dict(user_id=row["id"], verified=True))


if __name__ == "__main__":
    asyncio.run(main())

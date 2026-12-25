"""Start with Python 3.10+, aiohttp and FLYGRAM_BOT_TOKEN set in the environment."""
import asyncio
import os

import aiohttp

BASE = "https://flygram15.up.railway.app/api/bot/v1/"


async def call(session, method, **fields):
    async with session.post(BASE + method, json=fields, allow_redirects=False) as response:
        if response.status != 200:
            raise RuntimeError(f"{method} returned HTTP {response.status}")
        data = await response.json()
        if not data.get("ok"):
            raise RuntimeError(f"{method} was rejected")
        return data["result"]


async def main():
    token = os.environ["FLYGRAM_BOT_TOKEN"].strip()
    async with aiohttp.ClientSession(headers={"Authorization": "Bearer " + token},
                                     timeout=aiohttp.ClientTimeout(total=45)) as session:
        bot = await call(session, "getMe")
        print("Connected to FlyGram as @" + bot["username"])
        offset = 0
        while True:
            updates = await call(session, "getUpdates", offset=offset, timeout=20)
            for update in updates:
                message = update.get("message", {})
                chat = message.get("chat", {})
                if chat.get("type") == "private" and message.get("text") == "/start":
                    await call(session, "sendMessage", chat_id=chat["id"], text="Привет! Бот FlyGram работает.")
                offset = update["update_id"] + 1
            if not updates:
                await asyncio.sleep(1)


if __name__ == "__main__":
    asyncio.run(main())

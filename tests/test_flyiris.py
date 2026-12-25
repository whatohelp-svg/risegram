import time
import unittest
from unittest.mock import patch
import flyiris
from flyiris import iris


def message(text, kind="supergroup"):
    return {"date":int(time.time()), "chat":{"id":-1000000000050, "type":kind}, "from":{"id":22},
            "text":text, "message_id":7}


class FlyIrisTests(unittest.IsolatedAsyncioTestCase):
    async def test_help(self):
        self.assertIn("@FlyIrisBot", await flyiris.reply(message("/start","private"),"fixture"))
        self.assertIsNone(await flyiris.reply(message("привет"),"fixture"))

    async def test_no_replays_or_bot_loops(self):
        with patch.object(iris,"moderate") as moderate:
            for attrs in ({"date":1},{"from":{"is_bot":True,"id":1}},{"sender_chat":{"id":1}},
                          {"text":"/ban@SomeOtherBot @member"}):
                self.assertIsNone(await flyiris.reply({**message("/ban @member"),**attrs},"fixture"))
            moderate.assert_not_awaited()

    async def test_native_moderation_only(self):
        item=message("/mute@FlyIrisBot @member 15м флуд")
        with patch.object(flyiris.config, "CLEAN_RELAUNCH_BOOT", True):
            self.assertEqual(iris.parse(item["text"]),("mute","member",900,"флуд"))
            with self.assertRaises(ValueError):
                iris.parse("/ban@riseirisbot @member")
        with patch.object(iris,"moderate",return_value=iris.result({"ok":False,"error":"Отказано"},409)) as mod:
            self.assertEqual(await flyiris.reply(item,"fixture"),"Отказано")
            mod.assert_awaited_once_with("Bearer fixture",dict(chat_id=-1000000000050,message_id=7,user_id=22,text=item["text"]))

    def test_admin_permission(self):
        row={"role":"admin","status":"active","admin_rights":{}}
        self.assertFalse(iris.manager(row))
        row["admin_rights"]["BanUsers"]=True
        self.assertTrue(iris.manager(row))
        self.assertFalse(iris.manager(dict(row,status="left")))

    async def test_no_moderation_until_verified(self):
        with patch.object(iris,"BOT",0):
            self.assertEqual((await iris.moderate("Bearer fixture",{})).status,401)

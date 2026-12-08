"""表情覆盖更多场合：私聊补看／念头／主动／道别／收尾／离线短应答都能发表情，并提醒她多发表情。

python -I -B stickerscope249_test.py <源码目录> [复刻包目录] [临时目录]
兼容 firefly / multichat；没有仪表盘对话栏的版本自动跳过那一项。
只用假模型、假发送和临时数据；不读真实运行数据，不调用真实服务。
"""
from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
spec = importlib.util.spec_from_file_location("_stickerscope249_fixture", Path(__file__).with_name("no_reply233_test.py"))
F = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = F
spec.loader.exec_module(F)
E, G, NOW, MIN, HOUR, PRIMARY = F.E, F.G, F.NOW, F.MIN, F.HOUR, F.PRIMARY
ST = F.module("stickers")
TOOLS = F.module("tools")
Farewell = F.module("farewell")
OFFLINE_STATE = F.S.HerState(False, "base", "sleep", 3.0, 0)


def sticker(emotion="开心"):
    return ("send_sticker", {"emotion": emotion})


class OrderSender(F.Sender):
    """记下文字和图片的先后顺序。"""
    def __init__(self):
        super().__init__()
        self.order = []

    async def send(self, *args, **kwargs):
        self.order.append(("text", args[1] if len(args) >= 2 else args[0]))
        return await super().send(*args, **kwargs)

    async def send_image(self, *args, **kwargs):
        self.order.append(("image", args[-1]))
        return await super().send_image(*args, **kwargs)


class PickStickers(F.Stickers):
    def __init__(self, path):
        self.path, self.picked = path, []

    def pick(self, label):
        self.picked.append(label)
        return self.path


class StickerScopeTest(unittest.IsolatedAsyncioTestCase):
    asyncTearDown = F.NoReplyTest.asyncTearDown
    recall = F.NoReplyTest.recall
    group = F.NoReplyTest.group
    private_message = F.NoReplyTest.private_message
    group_message = F.NoReplyTest.group_message

    async def asyncSetUp(self):
        await F.NoReplyTest.asyncSetUp(self)
        self.sender = OrderSender()
        self.hub.sender = self.sender
        image = self.root / "sticker.png"
        image.write_bytes(b"\x89PNG\r\n\x1a\nfake")
        self.stk = PickStickers(str(image))
        self.hub.stickers = self.stk

    def engine(self, peer=False):
        e = F.NoReplyTest.engine(self, peer)
        e.stickers = self.stk
        return e

    def request(self):
        self.assertTrue(self.provider.requests, "必须真正调用假 Provider")
        return self.provider.requests[-1]

    def tool_names(self, request=None):
        return [t["name"] for t in (request or self.request())["tools"] or []]

    def plain_model(self):
        self.provider.provider_config["modalities"] = ["text"]

    def seed_rounds(self, e, n, with_sticker_last=False):
        """他和她来回 n 轮（都已经看过、回过），最后一轮可以配表情。"""
        for i in range(n):
            u = e.store.new_msg("user", f"之前的话{i}", ts=NOW - (n - i) * 10 * MIN)
            u.update(seen=True, answered=True)
            e.history.append(u)
            e.history.append(e.store.new_msg("her", f"之前的回复{i}", ts=NOW - (n - i) * 10 * MIN + MIN))
        if with_sticker_last:
            e.history.append({**e.store.new_msg("her", "", ts=NOW - 5 * MIN), "sticker": "开心"})

    async def drain(self, target):
        for _ in range(40):
            await asyncio.sleep(0)
            tasks = [t for t in target._running if not t.done() and t is not asyncio.current_task()]
            if not tasks:
                return
            await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), 10)
        self.fail("后台任务没有结束")

    # ---------- 规则本身 ----------

    async def test_01_tool_description_encourages_more_stickers(self):
        with tempfile.TemporaryDirectory() as tmp:
            real = ST.Stickers(tmp, str(Path(tmp) / "没有自带图"))
            (Path(tmp) / "stickers" / "happy" / "a.png").write_bytes(b"x")
            tool = real.tool()
        self.assertEqual(tool["description"], ST.TOOL_DESCRIPTION)
        for word in ("多用", "打招呼", "道别", "只发表情", "想发就发"):
            self.assertIn(word, tool["description"])
        for word in ("接住", "接话"):
            self.assertNotIn(word, tool["description"] + ST.REMINDER)
        self.assertEqual(tool["input_schema"]["properties"]["emotion"]["enum"], ["开心"])
        self.assertEqual(TOOLS.result_for({"name": "send_sticker", "input": {"emotion": "开心"}}), "表情发出去了。")

    async def test_02_reminder_counts_her_rounds_since_last_sticker(self):
        her = lambda text="嗯", **kw: {"role": "her", "text": text, **kw}
        user = lambda: {"role": "user", "text": "他说"}
        self.assertEqual(ST.REMIND_ROUNDS, 3)
        self.assertIsNone(ST.reminder([]))
        self.assertIsNone(ST.reminder([user(), her(), user(), her()]))
        self.assertEqual(ST.reminder([her(), user(), her(), user(), her(), her("第二条")]), ST.REMINDER)
        self.assertIsNone(ST.reminder([user(), her(), user(), her(), user(), her("先说话"), her("", sticker="开心")]))
        self.assertEqual(ST.rounds_since_sticker([her("", sticker="开心"), user(), her(), user(), her()]), 2)
        self.assertEqual(ST.reminder([her("", sticker="开心"), user(), her(), user(), her(), user(), her()]), ST.REMINDER)
        # 系统消息不算她说话，也不打断一轮
        self.assertEqual(ST.rounds_since_sticker([her(), user(), her(system=True), user(), her()]), 2)
        self.assertEqual(ST.rounds_since_sticker([her(), her(system=True), her()]), 1)

    # ---------- 普通回复：久没发就提醒 ----------

    async def test_03_normal_reply_reminds_after_three_rounds_without_sticker(self):
        e = self.engine()
        self.seed_rounds(e, 3)
        await self.private_message(e, "今天天气真好")
        await e.run_turn()
        self.assertIn("send_sticker", self.tool_names())
        self.assertIn(ST.REMINDER, self.request()["system"])

    async def test_04_no_reminder_when_she_just_sent_one(self):
        e = self.engine()
        self.seed_rounds(e, 3, with_sticker_last=True)
        await self.private_message(e, "今天天气真好")
        await e.run_turn()
        self.assertIn("send_sticker", self.tool_names())
        self.assertNotIn(ST.REMINDER, self.request()["system"])

    async def test_05_group_turn_reminds_too(self):
        c = self.group()
        for i in range(3):
            await self.group_message(c, text=f"群里聊天{i}")
            c.msgs.append({**c.store.new_msg("her", f"她在群里说{i}"), "read": True})
        m = await self.group_message(c, text="你也来看看")
        await c.turn("called", [m["id"]])
        self.assertIn("send_sticker", self.tool_names())
        self.assertIn(ST.REMINDER, self.request()["system"])

    # ---------- 以前没有表情工具的私聊场合 ----------

    async def test_06_catchup_offers_and_sends_sticker_only(self):
        e = self.engine()
        m = e.store.new_msg("user", "刚才留言问声好", ts=NOW - MIN)
        m["undelivered"] = True
        e.history.append(m)
        self.provider.script = [F.Response("", [sticker("打招呼")])]
        await e._catchup_now()
        self.assertEqual(self.tool_names(), ["no_reply", "send_sticker"])
        self.assertEqual(self.sender.order, [("image", self.stk.path)])
        self.assertEqual(self.stk.picked, ["打招呼"])
        self.assertEqual(e.history[-1].get("sticker"), "打招呼")
        self.assertFalse(m.get("undelivered"))
        self.assertTrue(m.get("answered"))
        # 不回复的说明仍在最后
        self.assertTrue(self.request()["system"].endswith("不必为了交代刚上线而另发一句。"))

    async def test_07_catchup_text_then_sticker(self):
        e = self.engine()
        m = e.store.new_msg("user", "在吗", ts=NOW - MIN)
        m["undelivered"] = True
        e.history.append(m)
        self.provider.script = [F.Response("我回来啦", [sticker()])]
        await e._catchup_now()
        self.assertEqual(self.sender.order, [("text", "我回来啦"), ("image", self.stk.path)])
        self.assertEqual([x.get("sticker") or x["text"] for x in e.history if x["role"] == "her"], ["我回来啦", "开心"])

    async def test_08_thought_recheck_can_send_only_a_sticker(self):
        e = self.engine()
        e.store.thought = {"id": "thought", "topic": "稍后问候", "tier": "soon", "createdAt": NOW - MIN,
                           "dueAt": NOW - 1, "waited": False}
        self.provider.script = [F.Response("", [sticker()])]
        await e._maybe_recheck(NOW)
        names = self.tool_names()
        self.assertIn("send_sticker", names)
        self.assertIn("let_go", names)
        self.assertEqual(len(self.provider.requests), 1, "只发表情就算这轮说完了，不再回传")
        self.assertEqual(self.sender.order, [("image", self.stk.path)])
        self.assertTrue(e.history[-1].get("lead"))
        self.assertIsNone(e.store.thought)

    async def test_09_proactive_can_open_with_a_sticker(self):
        e = self.engine()
        e._should_reach_out = lambda now: True
        self.provider.script = [F.Response("", [sticker("打招呼")])]
        await e._maybe_reach_out(NOW)
        self.assertEqual(self.tool_names(), ["let_go", "send_sticker"])
        self.assertEqual(len(self.provider.requests), 1)
        self.assertEqual(self.sender.order, [("image", self.stk.path)])
        self.assertTrue(e.history[-1].get("lead"))
        self.assertEqual(e.store.proactive_day.get("n"), 1)
        self.assertEqual(e.store.extra.get("proactiveOpening", {}).get("message"), e.history[-1]["id"])

    async def test_10_proactive_let_go_sends_nothing(self):
        e = self.engine()
        e._should_reach_out = lambda now: True
        self.provider.script = [F.Response("", [("let_go", {}), sticker()])]
        await e._maybe_reach_out(NOW)
        self.assertEqual(self.sender.order, [])

    async def test_11_standalone_farewell_offers_sticker(self):
        e = self.engine()
        u = e.store.new_msg("user", "我也要去忙了", ts=NOW - MIN)
        u.update(seen=True, answered=True)
        e.history.append(u)
        with patch.object(E, "offline_after", lambda t: NOW + 5 * MIN):
            self.provider.script = [F.Response("我先下线啦，回头见", [sticker("再见")])]
            await e._maybe_farewell(NOW)
        self.assertEqual(self.tool_names(), ["send_sticker"])
        self.assertNotIn("recall", self.request()["system"])
        self.assertEqual(self.sender.order, [("text", "我先下线啦，回头见"), ("image", self.stk.path)])
        self.assertTrue(e.history[-2].get("lead"))
        self.assertTrue(e.farewell_said)

    async def test_12_farewell_followup_sticker_only_uses_the_one_followup(self):
        e = self.engine()
        e.history.append(e.store.new_msg("her", "我得先离开了。", ts=NOW - MIN))
        Farewell.begin(e.store, NOW - MIN, NOW + 5 * MIN)
        m = e.store.new_msg("user", "好，注意休息", ts=NOW)
        m.update(undelivered=True, farewellFollowup=True)
        e.history.append(m)
        self.provider.script = [F.Response("", [sticker("再见")])]
        await e._farewell_reply()
        self.assertEqual(self.tool_names(), ["send_sticker"])
        self.assertEqual(self.sender.order, [("image", self.stk.path)])
        self.assertTrue(e.store.extra["farewellLock"].get("used"))
        self.assertTrue(m.get("answered"))
        self.assertFalse(m.get("undelivered"))

    async def test_13_plain_model_gets_no_sticker_tool_anywhere(self):
        self.plain_model()
        e = self.engine()
        m = e.store.new_msg("user", "在吗", ts=NOW - MIN)
        m["undelivered"] = True
        e.history.append(m)
        await e._catchup_now()
        self.assertEqual(self.tool_names(), [])
        self.assertNotIn(ST.REMINDER, self.request()["system"])
        e2 = self.engine()
        u = e2.store.new_msg("user", "我也要去忙了", ts=NOW - MIN)
        u.update(seen=True, answered=True)
        e2.history.append(u)
        with patch.object(E, "offline_after", lambda t: NOW + 5 * MIN):
            await e2._maybe_farewell(NOW)
        self.assertEqual(self.tool_names(), [])

    # ---------- 离线短应答 ----------

    async def test_14_private_offline_reply_sends_text_then_sticker(self):
        self.opts["offline_reply"] = True
        e = self.engine()
        self.seed_rounds(e, 3)
        self.provider.script = [F.Response("我在休息呢，醒了回你", [sticker("害羞")])]
        with patch.object(E, "state_at", lambda t: OFFLINE_STATE):
            await e.on_user_message("睡了吗", [], "q-offline")
            await self.drain(e)
        self.assertIn("send_sticker", self.tool_names())
        self.assertIn(ST.REMINDER, self.request()["system"])
        self.assertEqual(self.sender.order, [("text", "我在休息呢，醒了回你"), ("image", self.stk.path)])
        self.assertEqual(e.store.extra["offlineNoticeText"]["text"], "我在休息呢，醒了回你")
        self.assertTrue(e.history[-1].get("undelivered"), "短应答不算回过，留言等上线再补")
        self.assertFalse(any(x.get("sticker") for x in e.history), "短应答配的表情和那句一样不进聊天记录")

    async def test_15_dashboard_offline_reply_keeps_sticker_in_notice(self):
        if not hasattr(E.Engine, "_dash_notice"):
            self.skipTest("这一版没有仪表盘对话栏")
        self.opts["offline_reply"] = True
        e = self.engine()
        self.provider.script = [F.Response("在休息呢", [sticker()])]
        with patch.object(E, "state_at", lambda t: OFFLINE_STATE):
            await e.on_user_message("睡了吗", [], "q-dash", via="dashboard")
            await self.drain(e)
        self.assertEqual(self.sender.order, [], "仪表盘来的不经过 QQ")
        self.assertEqual(e.store.extra["dashNotices"][-1].get("sticker"), "开心")
        self.assertEqual(e.store.extra["dashNotices"][-1].get("text"), "在休息呢")

    async def test_16_offline_sticker_only_falls_back_to_fixed_text(self):
        self.opts["offline_reply"] = True
        e = self.engine()
        self.provider.script = [F.Response("", [sticker()])]
        with patch.object(E, "state_at", lambda t: OFFLINE_STATE):
            await e.on_user_message("睡了吗", [], "q-only")
            await self.drain(e)
        self.assertEqual([k for k, _ in self.sender.order], ["text", "image"])
        self.assertEqual(self.events.today().get("模型失败", 0), 0, "只选了表情不算模型失败")

    async def test_17_group_offline_ack_can_add_sticker(self):
        c = self.group()
        self.provider.script = [F.Response("我在休息，回头说", [sticker()])]
        with patch.object(G, "state_at", lambda t: OFFLINE_STATE):
            await c.on_message(PRIMARY, "测试联系人", "在吗", [], "g-offline", True)
        self.assertIn("send_sticker", self.tool_names())
        self.assertEqual(self.sender.order, [("text", "我在休息，回头说"), ("image", self.stk.path)])
        self.assertEqual(c.msgs[-1].get("sticker"), "开心")


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(StickerScopeTest)
    result = unittest.TextTestRunner(verbosity=2, stream=sys.stdout).run(suite)
    ran = result.testsRun - len(result.skipped)  # 跳过的（这一版没有的功能）不计入
    passed = ran - len(result.failures) - len(result.errors)
    print(f"stickerscope249: {passed}/{ran} ({F.PKG})")
    raise SystemExit(0 if result.wasSuccessful() else 1)

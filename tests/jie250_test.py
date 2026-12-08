"""v0.2.50：提示词里剩下的「接」换掉；她上一轮用「接」讲怎么回应别人时，下一轮提醒一次。

python -I -B jie250_test.py <插件目录或框架源码目录> [复刻包目录] [临时目录]
兼容 firefly / multichat：框架没有知识边界那句和群记事里那句，自动跳过这两项。
用户 2026-12-09 选“A＋B＋清理旧数据”（待办 032）。这里只验 A、B：真实构建函数拼出的提示、源码字面量、
认口癖的规则（含运行数据里真出现过的说法和不该算的正常用法），再用假模型走私聊、群里各两轮。
只用假模型和临时数据，不调用真实服务。
"""
from __future__ import annotations

import importlib.util
import io
from pathlib import Path
import sys
import tokenize
import unittest

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
PLUGIN = Path(sys.argv[1]).resolve()
spec = importlib.util.spec_from_file_location("_jie250_fixture", Path(__file__).with_name("no_reply233_test.py"))
F = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = F
spec.loader.exec_module(F)
NOW = F.NOW
P = F.module("persona")
W = F.module("winext")
WY = F.module("ways")
R = F.module("rounds")
PKG = F.PKG

# 用户这次决定换掉的旧说法（含原版逐字的两句和群里「接个梗」）
OLD = ["这次要接的话", "帮助接上对话", "从你之前的回复接起", "你想认真接", "接得上就提", "接不上他现在的话",
       "按你的理解去接", "直接接他的话", "接个梗", "聊到了再接", "才接得上"]
# 运行数据扫描里她真说过的（12-08 只读扫描）＋常见口癖
HITS = ["这话我一时接不太上", "我也不知道接什么好", "这下我真不知道怎么接了", "他倒是接得又快又稳",
        "这件事我会认真地接", "这个问题我没办法接。", "这种事我不太想拿来当玩笑接。",
        "我接住了", "稳稳接住你", "接话挺快的", "他还接梗", "我接你的话说", "我接了一句"]
# 不该算的正常用法
NORMAL = ["那个链接我点不开呢", "直接说吧", "我接受", "接下来去哪", "你接着说", "我去接你", "接电话呀", "这个责任有点大，我不敢全接下来",
          "信号接不上", "我接到任务了", "连接断了一下", "迎接新年", "离基地很接近了", "这个接口不对"]


def literals(path: Path) -> list[str]:
    """源码里的字符串字面量（不含 docstring）"""
    out, prev = [], None
    for tok in tokenize.generate_tokens(io.StringIO(path.read_text(encoding="utf-8")).readline):
        if tok.type == tokenize.STRING:
            doc = prev in (None, tokenize.INDENT, tokenize.NEWLINE, tokenize.DEDENT) and \
                tok.string.lstrip("rbuRBUfF").startswith(('"""', "'''"))
            if not doc:
                out.append(tok.string)
        if tok.type not in (tokenize.NL, tokenize.COMMENT):
            prev = tok.type
    return out


class JieTest(unittest.IsolatedAsyncioTestCase):
    asyncTearDown = F.NoReplyTest.asyncTearDown
    recall = F.NoReplyTest.recall
    group = F.NoReplyTest.group
    private_message = F.NoReplyTest.private_message
    group_message = F.NoReplyTest.group_message
    engine = F.NoReplyTest.engine

    async def asyncSetUp(self):
        await F.NoReplyTest.asyncSetUp(self)

    def system(self):
        self.assertTrue(self.provider.requests, "必须真正调用假 Provider")
        return self.provider.requests[-1]["system"]

    # ---------- A：提示词 ----------

    def test_01_builders_use_new_words(self):
        if PKG == "firefly":
            self.assertIn("你可以按你的理解去回应，理解偏了也没关系", P.build_system_prompt(None, "plain"))
            self.assertIn("别人追问时才答得上。", R.ROUND_SYSTEM)
        self.assertIn("但直接回他的话也完全可以", P.build_return_context(25, "你在基地的夜里醒着"))
        self.assertIn("和他现在聊的对不上、或者不想说了，就算了。", P.build_carry_thought_context("补一句"))
        self.assertIn("和现在聊的对得上就提，对不上就不提。", P.build_recollection_context(["[清晰] 前几天：聊了猫"]))
        self.assertTrue(W.threads_block(["周末去看烟花"]).endswith("→ 聊到了再说，不用特意提起。"))
        self.assertIn("或者你想认真回、一时拿不准怎么说的时候", W.GROUP_THINK["description"])
        self.assertTrue(WY.GROUP_WAYS[3]["desc"].startswith("玩个梗、开个玩笑，或者"))

    def test_02_no_old_words_left_in_source(self):
        found = []
        for path in sorted((PLUGIN / PKG).glob("*.py")):
            for s in literals(path):
                found += [f"{path.name}:{w}" for w in OLD if w in s]
        self.assertEqual(found, [], "旧说法应全部换掉")
        group_src = (PLUGIN / PKG / "group.py").read_text(encoding="utf-8")
        farewell_src = (PLUGIN / PKG / "farewell.py").read_text(encoding="utf-8")
        engine_src = (PLUGIN / PKG / "engine.py").read_text(encoding="utf-8")
        self.assertIn("优先回应标为「这次要回的话」的发言", group_src)
        self.assertIn("「本群前文」是之前看过、帮你理解前面在聊什么的内容", group_src)
        self.assertEqual(group_src.count('"【这次要回的话】"'), 1)
        self.assertEqual(farewell_src.count('"【这次要回的话】"'), 1)
        self.assertIn("**标为「这次要回的话」的才是本次要回复的；", farewell_src)
        self.assertIn("【未整理的私聊前文】下面从你之前的回复开始；", engine_src)

    # ---------- B：认口癖的规则 ----------

    def test_03_pattern_catches_what_she_really_said(self):
        missed = [i for i, t in enumerate(HITS) if not W.JIE.search(t)]
        self.assertEqual(missed, [], "这些都该认出来（只报序号）")

    def test_04_pattern_leaves_normal_words_alone(self):
        wrong = [t for t in NORMAL if W.JIE.search(t)]
        self.assertEqual(wrong, [], "正常用法不算")

    def test_05_last_round_is_her_latest_block(self):
        msgs = [{"role": "user", "text": "a"}, {"role": "her", "text": "旧的一轮"}, {"role": "user", "text": "b"},
                {"role": "her", "text": "失败提示", "system": True}, {"role": "her", "text": "第一条"},
                {"role": "her", "text": "", "sticker": "happy"}, {"role": "her", "text": "第二条"},
                {"role": "user", "text": "c"}, {"role": "user", "text": "d"}]
        self.assertEqual(W.last_round(msgs), ["第一条", "第二条"])
        self.assertEqual(W.last_round(msgs[:7]), ["第一条", "第二条"], "她刚说完、还没新来话也一样")
        self.assertEqual(W.last_round([{"role": "user", "text": "x"}]), [])
        self.assertEqual(W.last_round([]), [])

    def test_06_note_only_when_last_round_had_it(self):
        note = W.jie_note(["嗯", "我有点不知道怎么接了"])
        self.assertTrue(note.startswith("【留意】\n你上一轮说了「怎么接」"))
        self.assertIn("这次换个说法，想说什么直接说就好。", note)
        self.assertIsNone(W.jie_note(["今天下雨了", "那个链接我点不开"]))
        self.assertIsNone(W.jie_note([]))

    def test_07_no_standing_rule_in_base_prompt(self):
        """不常驻：平时的系统提示里不出现这条提醒，也不点名「接」。"""
        for text in (P.build_system_prompt("你现在心情平稳。", "tools"), P.build_system_prompt(None, "plain")):
            self.assertNotIn("【留意】", text)
            self.assertNotIn("拿「接」来讲", text)

    # ---------- 私聊、群里：说了才提醒一次 ----------

    async def test_08_private_reminds_once_after_she_says_it(self):
        e = self.engine()
        self.provider.script = [F.Response("这下我真不知道怎么接了")]
        await self.private_message(e, "我今天想夸夸你")
        await e.run_turn()
        self.assertNotIn("拿「接」来讲", self.system(), "她还没说过，不提醒")
        self.assertEqual(e.history[-1]["text"], "这下我真不知道怎么接了")
        self.provider.script = [F.Response("那我就收下啦")]
        await self.private_message(e, "真的，你很好")
        await e.run_turn()
        self.assertIn("【留意】\n你上一轮说了「怎么接」", self.system())
        await self.private_message(e, "晚上吃什么")
        await e.run_turn()
        self.assertNotIn("拿「接」来讲", self.system(), "上一轮没再说，就不再提醒")

    async def test_09_group_reminds_once_after_she_says_it(self):
        c = self.group()
        self.provider.script = [F.Response("这个问题我没办法接。还是谢谢你。")]
        m = await self.group_message(c, text="你觉得这个怎么样")
        await c.turn("called", [m["id"]])
        self.assertNotIn("拿「接」来讲", self.system())
        self.provider.script = [F.Response("嗯，周末见。")]
        m = await self.group_message(c, text="周末一起玩吗")
        await c.turn("called", [m["id"]])
        system = self.system()
        self.assertIn("【留意】\n你上一轮说了「没办法接」", system)
        m = await self.group_message(c, text="你在干嘛")
        await c.turn("called", [m["id"]])
        self.assertNotIn("拿「接」来讲", self.system())


if __name__ == "__main__":
    runner = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0)
    result = runner.run(unittest.defaultTestLoader.loadTestsFromTestCase(JieTest))
    total, bad = result.testsRun, len(result.failures) + len(result.errors)
    for case, trace in result.failures + result.errors:
        print(f"[错] {case.id().rsplit('.', 1)[-1]}\n{trace}")
    print(f"jie250: {total - bad}/{total} ({PLUGIN.name})")
    sys.exit(0 if bad == 0 and total else 1)

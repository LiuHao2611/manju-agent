# -*- coding: utf-8 -*-
"""对话页「面板发消息落库」验证（2026-10-28）。

背景：对话页之前只能看历史、不能回话；补上输入区后，`POST /api/qq/send_msg`
必须把刚发的那条写进 history，否则刷新一下就消失（看着像没发成功）。

本脚本不依赖 nonebot：用假的 `qq_bridge.config` 顶住 import，
把 `history.DB_PATH` 指向临时库，直接验证 record_outgoing 的落库结果。

跑法：python tests/verify_qq_send_persist.py
"""
import importlib.util
import os
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, "qq_bridge", "src", "plugins", "qq_bridge")
HIST = os.path.join(PKG, "history", "__init__.py")

checks = []


def check(ok, name, extra=""):
    checks.append((ok, name, extra))
    print(("PASS " if ok else "FAIL ") + name + (" | " + extra if extra else ""))


# ---- 1) 假的包结构，只为让 history 能独立 import ----
pkg = types.ModuleType("qq_bridge")
pkg.__path__ = [PKG]
sys.modules["qq_bridge"] = pkg

cfg = types.ModuleType("qq_bridge.config")


class _Config:
    USER_BLACKLIST = ()
    BOT_OWNER_QQ = ()


cfg.Config = _Config
cfg.get_logger = lambda: __import__("logging").getLogger("verify")
cfg.jlog = lambda ev, **kw: "%s %s" % (ev, kw)
sys.modules["qq_bridge.config"] = cfg
pkg.config = cfg

spec = importlib.util.spec_from_file_location(
    "qq_bridge.history", HIST, submodule_search_locations=[os.path.dirname(HIST)]
)
history = importlib.util.module_from_spec(spec)
sys.modules["qq_bridge.history"] = history
spec.loader.exec_module(history)

# ---- 2) 临时库 ----
tmpdir = tempfile.mkdtemp(prefix="qq_hist_")
history.DB_PATH = os.path.join(tmpdir, "qq_history.db")
history.QQ_FILES_DIR = os.path.join(tmpdir, "qq_files")
history.init_db()

GID = 123456789
BOT = "2503891418"

# ---- 3) 模拟面板发出的一条带 CQ 码的消息（@ + 表情 + 纯文本）----
raw = "[CQ:at,qq=all] 面板发送测试[CQ:face,id=14] 结尾文本"
history.record_outgoing({"group_id": GID}, raw, BOT, 987654321)

page = history.list_messages_page("group", GID, 20)
msgs = page["messages"]
check(len(msgs) == 1, "面板消息已落库 1 条", "实际=%d" % len(msgs))
m = msgs[0] if msgs else {}
check(m.get("direction") == "out", "direction=out（渲染在右侧）", str(m.get("direction")))
check(str(m.get("user_id")) == BOT, "user_id 记为机器人本体", str(m.get("user_id")))
check(int(m.get("message_id") or 0) == 987654321, "message_id 已写入（可撤回）", str(m.get("message_id")))
text = m.get("text") or ""
check("[CQ:" not in text, "CQ 码已拆成可读文本", text)
check("[@all]" in text, "@全体 转成占位文本", text)
check("面板发送测试" in text and "结尾文本" in text, "原文完整保留", text)
check((m.get("kind") or "") == "text", "kind=text", str(m.get("kind")))

# ---- 4) 私聊落库：peer_id 取 user_id ----
history.record_outgoing({"user_id": 1743124119}, "私聊一条", BOT, 111)
p = history.list_messages_page("private", 1743124119, 10)["messages"]
check(len(p) == 1 and p[0]["direction"] == "out", "私聊消息按 user_id 落库", str(len(p)))

# ---- 5) 会话列表要能看到这条（last_text 有内容）----
convs = history.list_conversations() if hasattr(history, "list_conversations") else None
if convs is not None:
    row = [c for c in convs if c.get("scene") == "group" and c.get("peer_id") == GID]
    check(bool(row), "conversations 里出现该群", str(len(convs)))
    if row:
        check(bool(row[0].get("last_text")), "last_text 非空（左栏摘要）", str(row[0].get("last_text"))[:40])


# ---- 6) 回补真实历史（2026-10-28）：去重 / 方向 / 段解析 ----
raws = [
    {"message_id": 1111, "time": 1793000000,
     "sender": {"user_id": 555, "nickname": "群友", "card": "群友A", "role": "member"},
     "message": [{"type": "text", "data": {"text": "在吗"}}]},
    {"message_id": 1112, "time": 1793000010,
     "sender": {"user_id": int(BOT), "nickname": "机器人", "role": "owner"},
     "message": [{"type": "at", "data": {"qq": "555"}},
                 {"type": "text", "data": {"text": " 在的"}},
                 {"type": "face", "data": {"id": "14"}}]},
]
r1 = history.import_raw_messages("group", GID, BOT, raws)
check(r1["imported"] == 2, "回补导入 2 条", str(r1))
r2 = history.import_raw_messages("group", GID, BOT, raws)
check(r2["imported"] == 0 and r2["skipped"] == 2, "重复回补按 message_id 去重", str(r2))

after = history.list_messages_page("group", GID, 50)["messages"]
by_mid = {m["message_id"]: m for m in after}
in_msg = by_mid.get(1111) or {}
out_msg = by_mid.get(1112) or {}
check(in_msg.get("direction") == "in", "群友消息记为 in", str(in_msg.get("direction")))
check(in_msg.get("card") == "群友A" or in_msg.get("nickname") == "群友", "回补保留群名片/昵称", str(in_msg.get("card")))
check(out_msg.get("direction") == "out", "机器人自己的消息记为 out", str(out_msg.get("direction")))
check("[@555]" in (out_msg.get("text") or ""), "回补把 @ 段转占位文本", str(out_msg.get("text")))
check("[表情]" in (out_msg.get("text") or ""), "回补把表情转占位文本", str(out_msg.get("text")))

ok = sum(1 for c in checks if c[0])
print("\nPASS %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)

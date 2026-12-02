# -*- coding: utf-8 -*-
"""验证 QQ 机器人配置页：所有字段的展示值是否正确回填。

背景（2026-09-05）：.env 未显式配置某些 key 时，原逻辑回退 SCHEMA 的 default
字符串，而 TEST_REPLY / GROUP_JOIN_REPLY / GROUP_WELCOME_REPLY /
LOCAL_NEGATIVE_PROMPT / MANJU_FILE_BASE 的 SCHEMA default 写死为 ""，
导致前端输入框空白但 config.py 里其实有真实生效的默认文案。

修复后：get_config_view 优先取 config.Config 运行时真实值。

运行：python tests/verify_qq_config_defaults.py
"""
import sys
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[1] / "qq_bridge" / "src" / "plugins" / "qq_bridge"
sys.path.insert(0, str(PLUGIN_DIR))

import config_api  # noqa: E402
import config as bridge_config  # noqa: E402

# 这 5 个字段此前前端显示为空（SCHEMA default 是 ""，但 config.py 有真实默认值）
MUST_NOT_BE_EMPTY = [
    "TEST_REPLY",
    "GROUP_JOIN_REPLY",
    "GROUP_WELCOME_REPLY",
    "LOCAL_NEGATIVE_PROMPT",
    "MANJU_FILE_BASE",
]

# 这些字段允许为空（语义上就是"未启用/留空"）
ALLOW_EMPTY = {
    "SAFETY_EXTRA_WORDS",   # 额外敏感词，空=只用内置词表
    "PRIVATE_WHITELIST",    # 空=仅主人
    "USER_BLACKLIST",       # 空=不拉黑
    "LOCAL_TEMPLATE_ID",    # 空=本地通道不可用（用户需自行填）
}

view = config_api.get_config_view()

print("=" * 78)
print("QQ 机器人配置页展示值逐项核对")
print("=" * 78)

empty = []
for g in view["groups"]:
    print(f"\n【{g['name']}】{'核心' if g['core'] else '常规'}")
    for it in g["items"]:
        val = it["value"]
        shown = str(val)
        if len(shown) > 58:
            shown = shown[:55] + "..."
        flag = ""
        if shown == "" or shown == "None":
            flag = "  <-- 空"
            if it["key"] not in ALLOW_EMPTY:
                empty.append(it["key"])
        print(f"  {it['key']:<28} [{it['type']:<8}] {shown}{flag}")

print("\n" + "=" * 78)
print("关键校验：修复前显示为空的 5 个字段")
print("=" * 78)
failed = []
for key in MUST_NOT_BE_EMPTY:
    found = None
    for g in view["groups"]:
        for it in g["items"]:
            if it["key"] == key:
                found = it["value"]
    ok = bool(found)
    runtime = getattr(bridge_config.Config, key, "<无此属性>")
    match = str(found) == str(runtime)
    status = "PASS" if ok else "FAIL"
    if not ok:
        failed.append(key)
    print(f"  [{status}] {key}")
    print(f"        展示值: {str(found)[:70]}")
    print(f"        运行时: {str(runtime)[:70]}")
    print(f"        与 config.py 一致: {'是' if match else '否'}")

print("\n" + "=" * 78)
if empty:
    print(f"其它为空但不在白名单的字段（需人工确认是否应有默认值）: {empty}")
else:
    print("除白名单字段外，没有其它字段显示为空。")
print(f"\n结果: {'全部通过' if not failed else 'FAILED: ' + str(failed)}")
print("=" * 78)

sys.exit(1 if failed else 0)

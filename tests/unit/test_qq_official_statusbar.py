# -*- coding: utf-8 -*-
"""官方页顶部状态栏「固定宽度槽位」的契约测试（2026-11-30）。

用户原话：「顶部栏把硬件的各个元素给改成固定宽度，可见视觉效果不变」。

为什么要有这条守门：状态栏每 5s 轮询一次，CPU/内存/温度/速率/运行时长这些值一变，
如果槽宽随内容走，整条会左右抖（改前实测：12s 内 5 项值变化 → 邻居跟着位移）。
槽位是靠 `.w-* { width:Npx }` + `.sb-i { flex:0 0 auto }` 两者配合成立的：
少任何一个，宽度都会退回内容宽度或被子项压缩，抖动回来且不易察觉。

这里守三件事（不启动服务、不连手机，纯读源码）：
  1. 每个硬件项都必须挂一个槽位类（10 个，少一个就是漏配）。
  2. 槽位类必须在 CSS 里给出 px 宽度 —— 不能用 % 或 em（.sb 字号固定，px 才对得上实测值）。
  3. `.sb-i` 规则必须同时有 `flex:0 0 auto`（不被压缩）和 `overflow:hidden`（超长不出格）。
"""
import os

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_VUE = os.path.join(_ROOT, "src", "components", "QQOfficialConsole.vue")

#: 硬件项与它的槽位类。顺序 = 页面上的显示顺序，改顺序要同步改这张表。
SLOTS = [
    ("ip", "w-ip"),
    ("rate", "w-rate"),
    ("battery", "w-bat"),      # 动态：可用 w-bat / 不可用 w-bat-off
    ("charge", "w-chg"),       # 动态：有 power_supply w-chg / 只有 USB w-chg-usb
    ("time", "w-time"),
    ("tz", "w-tz"),
    ("temp", "w-temp"),
    ("cpu", "w-cpu"),
    ("mem", "w-mem"),
    ("uptime", "w-up"),
]


@pytest.fixture(scope="module")
def src():
    with open(_VUE, encoding="utf-8") as f:
        return f.read()


def _style_block(src: str) -> str:
    i = src.index("<style")
    return src[i:]


def test_every_hardware_item_has_a_width_slot(src):
    """10 个硬件项，一项都不能少槽位类。

    其中 8 项是静态 `class="sb-i w-xxx"`，2 项按状态切槽宽（电量、供电），
    用 `:class` 绑两组宽度 —— 这两项最容易在改造时漏掉，单独钉。
    """
    static_bound = src.count('class="sb-i w-')
    assert static_bound == 8, \
        "静态槽位只有 %d 项（应为 8）—— 新加硬件项忘了挂槽位就会接着抖" % static_bound

    # 电量：电池节点可用才需要宽槽（100%），本机读不到时仍是原来的 25px
    assert "hw.battery_available ? 'w-bat' : 'w-bat-off'" in src, \
        "电量项必须按 battery_available 切 w-bat / w-bat-off 两套槽宽"
    # 供电：有 power_supply 才显示「充 充电中」，否则「USB 已连」
    assert "chargeRaw ? 'w-chg' : 'w-chg-usb'" in src, \
        "供电项必须按 chargeRaw 切 w-chg / w-chg-usb 两套槽宽"

    for cls in ("w-bat", "w-bat-off", "w-chg", "w-chg-usb"):
        assert cls in src, "缺槽位类 %s" % cls

    assert static_bound + 2 == len(SLOTS), "槽位总数与 SLOTS 表对不上"


def test_slot_classes_have_px_widths(src):
    """槽位只用 px（.sb 的 font-size 固定 11.5px，px 与实测值一一对应）。"""
    style = _style_block(src)
    for _, cls in SLOTS:
        assert ".%s " % cls in style or ".%s{" % cls in style or ".%s {" % cls in style, \
            "CSS 里没有槽位类 .%s" % cls
    # 逐个把 .w-xxx 的宽度取出来检查单位
    import re
    pairs = re.findall(r"\.(w-[a-z-]+)\s*\{\s*width:\s*([0-9.]+)(px|em|rem|%)?", style)
    assert pairs, "没解析到任何 .w-* 宽度定义"
    for cls, num, unit in pairs:
        assert unit == "px", "槽位 .%s 用了 %r，必须用 px（否则字号一变就错位）" % (cls, unit)
        assert float(num) >= 20, "槽位 .%s 只有 %spx，窄到放不下内容" % (cls, num)


def test_sb_item_rule_pins_width_and_hides_overflow(src):
    """.sb-i 必须 flex:0 0 auto（不被压缩）+ overflow:hidden（超长不出格）。"""
    style = _style_block(src)
    i = style.index(".sb-i {")
    block = style[i:style.index("}", i)]
    assert "flex:0 0 auto" in block, "缺 flex:0 0 auto —— 空间紧张时槽位会被压缩，宽度又跟着内容走了"
    assert "overflow:hidden" in block, "缺 overflow:hidden —— 超长值会溢出槽位盖住邻居"
    assert "white-space:nowrap" in block, "缺 white-space:nowrap —— 换行会把整条撑高"


def test_status_bar_never_shrinks_items(src):
    """防御：.sb-i 上不许出现 flex:1 / flex-grow，否则槽位会被拉伸均匀分配、宽度不再固定。"""
    style = _style_block(src)
    i = style.index(".sb-i {")
    block = style[i:style.index("}", i)]
    assert "flex-grow" not in block and "flex:1" not in block

# -*- coding: utf-8 -*-
"""变异反证：证明 2026-11-30 新增的三条「充电/USB 状态」用例真的能拦住回退。

做法：把源码/前端复制到临时文件，注入一种「看起来还能跑、但结论是错的」改法，
然后直接调用对应测试函数，要求它必须抛 AssertionError。三条都要报红才算有效。

用：
    ./server/.venv/Scripts/python.exe tools/probe_phone_status_charging_20261130.py
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from server import phone_status as ps          # noqa: E402
from tests.unit import test_phone_status as T  # noqa: E402

_results = []


def _expect_red(name, fn):
    try:
        fn()
    except AssertionError as e:
        _results.append((name, True, str(e).splitlines()[0][:90]))
        return
    except StopIteration:
        _results.append((name, True, "StopIteration（断言必填字段时源已不含该键）"))
        return
    _results.append((name, False, "注入坏实现后测试仍然通过 —— 用例无效"))


def _mutant_body(repl):
    src = open(ps.__file__, encoding="utf-8").read()
    out = repl(src)
    assert out != src, "变异未生效（替换串没匹配上）"
    fd, path = tempfile.mkstemp(suffix=".py")
    os.close(fd)
    with open(path, "w", encoding="utf-8") as f:
        f.write(out)
    return path


def probe_script():
    """对采集脚本体做两种注入。"""
    orig_file = ps.__file__
    try:
        # 变异 1：撤掉 usb 相关的三个字段 → 「插没插线」这条退路整个没了
        p = _mutant_body(lambda s: s
                         .replace('out["usb_udc_state"]', 'out["_x1"]')
                         .replace('out["usb_connected"]', 'out["_x2"]')
                         .replace('out["battery_status"]', 'out["_x3"]'))
        ps.__file__ = p
        _expect_red("M1 采集脚本撤掉 battery_status/usb_* 字段", T.test_remote_script_exposes_charging_fallback_fields)

        # 变异 2：把原因码顺序换掉（先设备树 disabled，后燃料计）→ 根因说错
        p = _mutant_body(lambda s: s
                         .replace('"fuelgauge_probe_failed"', '"@@FG@@"')
                         .replace('"charger_disabled_in_dt"', '"fuelgauge_probe_failed"')
                         .replace('"@@FG@@"', '"charger_disabled_in_dt"'))
        ps.__file__ = p
        _expect_red("M2 原因码顺序反转（设备树优先于燃料计）", T.test_battery_reason_prefers_fuel_gauge_over_disabled_dt)
    finally:
        ps.__file__ = orig_file


def probe_frontend():
    """对前端标签做两种注入：把 USB 说成充电中 / 写死已连。"""
    orig = T._VUE_FILE
    src = open(orig, encoding="utf-8").read()
    try:
        # 变异 3：标签不随数据源分流，一律叫「充」
        mut = src.replace("const chargeLabel = computed(() => (chargeRaw.value ? '充' : 'USB'))",
                          "const chargeLabel = computed(() => '充')")
        assert mut != src, "变异 3 未生效"
        f = tempfile.NamedTemporaryFile("w", suffix=".vue", delete=False, encoding="utf-8")
        f.write(mut); f.close()
        T._VUE_FILE = f.name
        _expect_red("M3 前端把 USB 一律标成「充」", T.test_frontend_never_labels_usb_as_charging)

        # 变异 4：写死「已连」，不再看 usb_connected
        mut = src.replace("return hw.value.usb_connected ? '已连' : '未连'", "return '已连'")
        assert mut != src, "变异 4 未生效"
        f = tempfile.NamedTemporaryFile("w", suffix=".vue", delete=False, encoding="utf-8")
        f.write(mut); f.close()
        T._VUE_FILE = f.name
        _expect_red("M4 前端写死「已连」不看 usb_connected", T.test_frontend_never_labels_usb_as_charging)
    finally:
        T._VUE_FILE = orig


def main():
    probe_script()
    probe_frontend()

    print("=" * 78)
    ok = True
    for name, red, msg in _results:
        print(("[PASS] " if red else "[FAIL] ") + name)
        print("        -> " + msg)
        ok = ok and red
    print("=" * 78)
    print("变异反证 %d/%d 全部报红" % (sum(1 for r in _results if r[1]), len(_results)) if ok
          else "存在未被拦住的变异，用例无效")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

"""验证 ComfyMathExpression 的 COMFY_AUTOGROW values 转换/修复。

回归点：之前转换只在 values.a/values.b 有 link 时还原，未连接的 c/d 被丢弃，
导致 ComfyUI 报 'c' is not defined。修复后：
- ComfyUI API 格式里 autogrow 变量必须是**点分隔键** values.a / values.b / values.c
  （绝非合并成一个 values dict，否则 ComfyUI 报 required_input_missing: values.a）。
- 未连接的变量（link=null 且无 widget 字段）需按表达式用到的单字母变量补齐默认 1。
"""
import io
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ai_local  # noqa: E402

DB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_work_snapshot.db")
CTEMPL = r"D:/AI/ComfyUI-aki-v3.2/ComfyUI/user/default/comfy.templates.json"


def _load_ui_workflow():
    d = json.load(io.open(CTEMPL, encoding="utf-8"))
    items = d if isinstance(d, list) else (d.get("templates") or [])
    for it in items:
        if it.get("name") == "高清放大模板":
            wf = it.get("workflow") or it.get("prompt") or it.get("data")
            if isinstance(wf, str):
                wf = json.loads(wf)
            return wf
    raise AssertionError("高清放大模板 not found in comfy.templates.json")


def test_convert_ui_save_uses_dotted_keys_with_c():
    ui = _load_ui_workflow()
    api = ai_local._ui_save_to_api_nodes(ui)
    cms = [n for n in api.values() if isinstance(n, dict) and n.get("class_type") == "ComfyMathExpression"]
    assert cms, "no ComfyMathExpression in converted workflow"
    for n in cms:
        inp = n.get("inputs") or {}
        # 必须是点分隔键，不能是合并的 values dict
        assert "values" not in inp or not isinstance(inp.get("values"), dict), \
            "must NOT merge autogrow into a values dict"
        assert "values.a" in inp, "values.a missing"
        assert "values.c" in inp, "values.c missing -> ComfyUI would raise NameNotDefined"
        assert inp["values.c"] == 1, "unconnected variable default must be 1"


def test_db_template_has_c_fixed_dotted():
    con = sqlite3.connect(DB, timeout=10)
    cur = con.cursor()
    cur.execute("SELECT key,value FROM settings WHERE key='t2iTemplates'")
    r = cur.fetchone()
    con.close()
    assert r, "t2iTemplates missing"
    data = json.loads(r[1])
    tmpls = data if isinstance(data, list) else (data.get("custom") or [])
    tpl = next((t for t in tmpls if t.get("id") == "tpl_1dc29df5"), None)
    assert tpl, "tpl_1dc29df5 missing"
    wf = tpl["workflow"]
    if isinstance(wf, str):
        wf = json.loads(wf)
    for nid in ("13", "20"):
        n = wf.get(nid)
        assert isinstance(n, dict) and n.get("class_type") == "ComfyMathExpression", "node %s wrong" % nid
        inp = n.get("inputs") or {}
        assert "values" not in inp or not isinstance(inp.get("values"), dict), \
            "node %s must NOT use merged values dict" % nid
        assert inp.get("values.c") == 1, "node %s values.c not fixed" % nid
        assert isinstance(inp.get("values.a"), list) and inp.get("values.a") == ["23", 0 if nid == "13" else 1], \
            "node %s values.a wrong" % nid
        assert inp.get("values.b") == ["10", 0], "node %s values.b wrong" % nid


if __name__ == "__main__":
    test_convert_ui_save_uses_dotted_keys_with_c()
    test_db_template_has_c_fixed_dotted()
    print("PASS")

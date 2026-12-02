"""回归测试：_ui_save_to_api_nodes 按 /object_info 给 required widget 补 default。

根因：之前 tpl_1dc29df5 节点 11（LayerUtility: PurgeVRAM V2）导入后 inputs
缺 purge_cache/purge_models（BOOLEAN required，默认 true），提交 ComfyUI 报
required_input_missing → /t2i/edit 500。

修复（server/ai_local.py）：新增 _comfy_widget_defaults，在 _ui_save_to_api_nodes
widget 还原循环后，对 required widget 补 spec default 值（不覆盖已有）。
"""
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ai_local  # noqa: E402

DB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_work_snapshot.db")


def test_ui_save_fills_purge_vram_defaults():
    """最小 UI Save（widgets_values 空）→ 转换后 PurgeVRAM V2 inputs 补默认。"""
    ui = {
        "nodes": [{
            "id": 1,
            "type": "LayerUtility: PurgeVRAM V2",
            "inputs": [],
            "widgets_values": [],
        }],
        "links": [],
    }
    api = ai_local._ui_save_to_api_nodes(ui)
    n = api["1"]
    inp = n["inputs"]
    assert inp.get("purge_cache") is True, "purge_cache 应补默认 true, got %r" % inp.get("purge_cache")
    assert inp.get("purge_models") is True, "purge_models 应补默认 true, got %r" % inp.get("purge_models")


def test_db_template_purge_fixed():
    """tpl_1dc29df5 节点 11 inputs 修复后含 purge_cache/purge_models=true。"""
    con = sqlite3.connect(DB, timeout=10)
    cur = con.cursor()
    cur.execute("SELECT key,value FROM settings WHERE key='t2iTemplates'")
    r = cur.fetchone()
    con.close()
    assert r, "t2iTemplates missing"
    data = json.loads(r[1]) if isinstance(r[1], str) else r[1]
    tmpls = data if isinstance(data, list) else (data.get("custom") or [])
    tpl = next((t for t in tmpls if t.get("id") == "tpl_1dc29df5"), None)
    assert tpl, "tpl_1dc29df5 missing"
    wf = tpl["workflow"]
    if isinstance(wf, str):
        wf = json.loads(wf)
    n11 = wf["11"]
    assert n11.get("class_type") == "LayerUtility: PurgeVRAM V2", "node 11 class_type wrong"
    inp = n11["inputs"]
    assert inp.get("purge_cache") is True, "purge_cache missing: %s" % inp
    assert inp.get("purge_models") is True, "purge_models missing: %s" % inp


if __name__ == "__main__":
    test_ui_save_fills_purge_vram_defaults()
    test_db_template_purge_fixed()
    print("PASS")
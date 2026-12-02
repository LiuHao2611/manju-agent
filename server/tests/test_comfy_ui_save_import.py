"""回归测试：UI Save → API 格式转换中，纯前端节点（Note/MarkdownNote）必须整节点跳过。

真实故障（2026-09-06）：导入工作流「图像编辑固定尺寸.json」时后端 500：
  「节点 163（Note）有 1 个控件参数无法还原：拿不到该节点类型的控件名序列」
原因：Note 是 ComfyUI **纯前端**节点，服务端未注册（/object_info/Note 返回 {}），
没有 INPUT_TYPES，其 widgets_values 只有注释文本。strict 校验把它当成
「参数丢失」硬失败，导致整份（完全正常的）工作流无法导入。
同时这类节点也不能提交给 /prompt（服务端无该节点类型），必须剔除。

修复：_ui_save_to_api_nodes 按 UI_ONLY_NODE_TYPES 跳过纯前端节点。
"""
import os
import sys
import urllib.request

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ai_local  # noqa: E402


def _comfy_online():
    """导入/还原测试需 ComfyUI 在线取 /object_info；离线则优雅跳过。"""
    try:
        urllib.request.urlopen("http://127.0.0.1:8188/system_stats", timeout=3)
        return True
    except Exception:
        return False


def _ui_save(nodes):
    return {"nodes": nodes, "links": []}


def test_note_node_is_skipped():
    """Note / MarkdownNote 不进入 API 格式（服务端未注册，提交会报节点不存在）。"""
    if not _comfy_online():
        pytest.skip("需 ComfyUI 在线取 /object_info 才能还原 SaveImage 等节点")
    ui = _ui_save([
        {"id": 163, "type": "Note", "widgets_values": ["这是一段注释"], "inputs": [], "outputs": []},
        {"id": 164, "type": "MarkdownNote", "widgets_values": ["# md"], "inputs": [], "outputs": []},
        {"id": 23, "type": "SaveImage", "widgets_values": ["Klein-BFS"], "inputs": [], "outputs": []},
    ])
    api = ai_local._ui_save_to_api_nodes(ui, strict=True)
    assert "163" not in api, "Note 节点未被剔除，提交 /prompt 会失败"
    assert "164" not in api, "MarkdownNote 节点未被剔除"
    assert "23" in api, "正常节点被误伤"


def test_note_skip_under_strict_with_offline_comfy(monkeypatch):
    """核心回归：strict + ComfyUI 离线时，含 Note 的工作流也不该因注释节点报错。"""

    def _boom(url, *a, **kw):
        raise OSError("[WinError 10061] 无法连接")

    monkeypatch.setattr(ai_local.urllib.request, "urlopen", _boom)
    ai_local._WIDGET_NAMES_CACHE.clear()
    ui = _ui_save([
        {"id": 1, "type": "Note", "widgets_values": ["注释"], "inputs": [], "outputs": []},
    ])
    # 不抛异常即通过（Note 被跳过，无需还原控件）
    assert ai_local._ui_save_to_api_nodes(ui, strict=True) == {}


def test_widget_slot_alignment_when_earlier_widget_is_linked(monkeypatch):
    """控件位错位回归：required 顺序靠前的普通 widget 不得被后面被连线的控件抢走槽位。

    实例（用户工作流「图像编辑固定尺寸.json」）：Flux2Scheduler
      required 顺序 = steps(INT), width(INT), height(INT)
      widgets_values = [5, 1024, 1024]  → steps=5, width=1024, height=1024
      width / height 被 PrimitiveInt 连线（inputs[] 里带 widget 标记）
    旧逻辑按 inputs[] 顺序消费槽位 → steps 被填成 1024（实际应为 5）。
    """
    import io
    import json

    info = {
        "Flux2Scheduler": {
            "input": {
                "required": {
                    "steps": ["INT", {"default": 20}],
                    "width": ["INT", {"default": 1024}],
                    "height": ["INT", {"default": 1024}],
                }
            }
        }
    }

    def _ok(url, *a, **kw):
        return io.BytesIO(json.dumps(info).encode("utf-8"))

    monkeypatch.setattr(ai_local.urllib.request, "urlopen", _ok)
    ai_local._WIDGET_NAMES_CACHE.clear()

    ui = {
        "nodes": [{
            "id": 15,
            "type": "Flux2Scheduler",
            "widgets_values": [5, 1024, 1024],
            "inputs": [
                {"name": "width", "type": "INT", "widget": {"name": "width"}, "link": 330},
                {"name": "height", "type": "INT", "widget": {"name": "height"}, "link": 331},
            ],
            "outputs": [],
        }],
        "links": [[330, 167, 0, 15, 0, "INT"], [331, 168, 0, 15, 1, "INT"]],
    }
    api = ai_local._ui_save_to_api_nodes(ui, strict=True)
    ins = api["15"]["inputs"]
    assert ins["steps"] == 5, ins
    assert ins["width"] == ["167", 0] and ins["height"] == ["168", 0], ins


def test_real_workflow_file_import_if_present():
    """用户真实工作流（含 CFGGuider + Note）端到端转换：不报错且关键参数还原。"""
    if not _comfy_online():
        pytest.skip("需 ComfyUI 在线取 /object_info 才能还原真实工作流节点")
    path = r"D:/AI/json/宗师工作流们/图像编辑固定尺寸.json"
    if not os.path.exists(path):
        pytest.skip("用户工作流文件不存在，跳过")
    import json

    with open(path, encoding="utf-8") as f:
        ui = json.load(f)
    api = ai_local._ui_save_to_api_nodes(ui, strict=True)
    assert api, "转换结果为空"
    # 纯前端节点已剔除
    assert all(n.get("class_type") not in ("Note", "MarkdownNote") for n in api.values())
    # 采样执行节点与输出节点保留
    types = [n.get("class_type") for n in api.values()]
    assert "SamplerCustomAdvanced" in types
    assert "SaveImage" in types
    assert "LoadImage" in types
    # CFGGuider 的 cfg 控件值（widgets_values=[1]）已还原为具名输入
    cfg_guider = next(n for n in api.values() if n.get("class_type") == "CFGGuider")
    assert cfg_guider["inputs"].get("cfg") == 1, cfg_guider["inputs"]

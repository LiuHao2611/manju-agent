#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""参考图生成工作流链路 · 机器判定单测（设计文档 §3.3 / §4.2）。

覆盖本轮改动的三个闭环点（缺一即失败，非零退出码）：
  ① generate_reference_set 必须接受 workflow 参数（回归：此前签名缺参导致必崩）
  ② asset_ref_tasks.render_plan 列存在（render_plan 持久化，刷新后前台仍可可视化）
  ③ _process_ref_task 将 workflow 下传生成函数，并把实际使用的模板/模型/节点/参数
     （render_plan）持久化；GET queue 端点透出 asset_name + render_plan

验证方式：临时 sqlite（D 盘 .tmp）+ FastAPI TestClient + mock 隔离 ComfyUI，
断言确定、可重复（最高规范：正式测试替代一次性脚本）。
"""
import os
import sys
import json
import inspect
import tempfile
import unittest
from unittest import mock

_SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVER not in sys.path:
    sys.path.insert(0, _SERVER)

_TMP = os.path.join(_SERVER, ".tmp")
os.makedirs(_TMP, exist_ok=True)
_fd, _DB = tempfile.mkstemp(suffix=".db", dir=_TMP)
os.close(_fd)
os.environ["MANJU_DB_PATH"] = _DB  # 必须在 import db 之前

import db  # noqa: E402
db.init_db()

import routers  # noqa: E402
import features  # noqa: E402
import main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(main.app)
PID = "test_proj_ref_wf_pipeline"
UID = db.SINGLE_USER_ID

# 模拟一次真实生成产出的 render_plan（模板/模型/节点/参数快照）
_FAKE_PLAN = {
    "template_name": "参考图生成工作流", "mode": "t2i",
    "model": {"type": "checkpoint", "name": "v1-5-pruned.safetensors"},
    "sampler": {"class_type": "KSampler", "steps": 28, "cfg": 8.5, "denoise": 1.0},
    "size": {"width": 1024, "height": 1024},
    "loras": [], "positive": "single character portrait", "negative": "低分辨率",
    "nodes": [{"class_type": "CheckpointLoaderSimple"}, {"class_type": "KSampler"},
              {"class_type": "VAEDecode"}],
}


def _seed():
    conn = db.get_conn()
    try:
        conn.execute("INSERT OR IGNORE INTO users (user_id, nickname) VALUES (?, 'u')", (UID,))
        conn.execute(
            "INSERT OR IGNORE INTO projects (project_id, user_id, name, story_version) VALUES (?, ?, 'REFWF', 1)",
            (PID, UID))
        conn.commit()
    finally:
        conn.close()


def _add_role(aid, name, outfit="蓝白校服", hairstyle="黑色短发", body_type="偏瘦高个"):
    conn = db.get_conn()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO assets (asset_id, user_id, name, type, role_type, project_id, status) "
            "VALUES (?,?,?,?, 'protagonist', ?, 'draft')",
            (aid, UID, name, "role", PID))
        conn.execute(
            "INSERT OR REPLACE INTO identity_card (asset_id, outfit, hairstyle, body_type) VALUES (?,?,?,?)",
            (aid, outfit, hairstyle, body_type))
        conn.commit()
    finally:
        conn.close()


class WorkflowParamRegressionTest(unittest.TestCase):
    """① 回归：generate_reference_set 必须接受 workflow 参数（此前缺参 → NameError/TypeError 必崩）。"""

    def test_generate_reference_set_signature_has_workflow(self):
        sig = inspect.signature(features.generate_reference_set)
        self.assertIn("workflow", sig.parameters,
                      "generate_reference_set 必须接受 workflow 参数（参考图工作流可自定义/可切换）")

    def test_generate_standard_portrait_signature_has_workflow(self):
        sig = inspect.signature(features.generate_standard_portrait)
        self.assertIn("workflow", sig.parameters)


class RenderPlanColumnTest(unittest.TestCase):
    """② asset_ref_tasks 必须有 render_plan 列（持久化模板/模型/节点/参数，刷新不丢）。"""

    def test_column_exists(self):
        conn = db.get_conn()
        try:
            cols = [r[1] for r in conn.execute("PRAGMA table_info(asset_ref_tasks)").fetchall()]
        finally:
            conn.close()
        self.assertIn("render_plan", cols, "asset_ref_tasks 缺 render_plan 列（前台刷新后可视化依赖它）")


class ProcessTaskPersistTest(unittest.TestCase):
    """③ _process_ref_task：workflow 下传 + render_plan/进度持久化（mock 隔离 ComfyUI）。"""

    @classmethod
    def setUpClass(cls):
        _seed()

    def test_process_persists_render_plan_and_passes_workflow(self):
        aid, tid = "rwp_role1", "rwp_task1"
        _add_role(aid, "周岩")
        conn = db.get_conn()
        try:
            conn.execute("DELETE FROM asset_ref_tasks WHERE task_id=?", (tid,))
            conn.execute(
                "INSERT INTO asset_ref_tasks (task_id, asset_id, project_id, status, parallelism, created_at, updated_at) "
                "VALUES (?, ?, ?, 'queued', 1, strftime('%s','now'), strftime('%s','now'))",
                (tid, aid, PID))
            conn.commit()
        finally:
            conn.close()

        # 2026-09-17：参考图改链式生成，_process_ref_task 改调 generate_reference_chain
        calls = {"chain": []}

        def _fake_chain(asset_id, emitter=None, img_cfg=None, engine="online",
                        timeout=None, return_prompt=False):
            calls["chain"].append({"asset_id": asset_id, "engine": engine})
            return {"asset_id": asset_id,
                    "items": [{"ref_kind": k, "image_url": "/file?name=x.png",
                               "has_vector": True, "ref_id": "REF-x"}
                              for k in ("standard_portrait", "styling", "front_half",
                                        "front_full", "side_full", "back_full")],
                    "failed": [], "plans": [_FAKE_PLAN]}

        with mock.patch.object(features, "generate_reference_chain", _fake_chain), \
             mock.patch.object(routers, "_director_review_asset",
                               return_value={"passed": True, "issues": [], "summary": "全部校验通过",
                                             "checks": {"ref_count": 6}}):
            routers._process_ref_task(tid, aid, PID)

        # 链式生成必须被调用一次，且引擎参数由队列任务透传（不得写死引擎）
        self.assertEqual(len(calls["chain"]), 1, "一键生成必须走链式 generate_reference_chain")
        self.assertIn(calls["chain"][0]["engine"], ("local", "online", "auto"),
                      "引擎必须由任务配置透传：%s" % calls["chain"][0])

        conn = db.get_conn()
        try:
            row = conn.execute(
                "SELECT status, progress, render_plan FROM asset_ref_tasks WHERE task_id=?", (tid,)
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(row["status"], "succeeded")
        self.assertEqual(float(row["progress"]), 1.0)
        plan = json.loads(row["render_plan"])
        self.assertEqual(plan["template_name"], "参考图生成工作流")
        self.assertEqual(plan["model"]["name"], "v1-5-pruned.safetensors")
        self.assertEqual([n["class_type"] for n in plan["nodes"]],
                         ["CheckpointLoaderSimple", "KSampler", "VAEDecode"])


class QueueEndpointExposeTest(unittest.TestCase):
    """④ GET queue 透出 asset_name + render_plan（前台可视化后台生成过程的数据面）。"""

    @classmethod
    def setUpClass(cls):
        _seed()

    def test_queue_exposes_asset_name_and_render_plan(self):
        aid, tid = "rwp_role2", "rwp_task2"
        _add_role(aid, "林晚")
        conn = db.get_conn()
        try:
            conn.execute("DELETE FROM asset_ref_tasks WHERE task_id=?", (tid,))
            conn.execute(
                "INSERT INTO asset_ref_tasks (task_id, asset_id, project_id, status, progress, "
                "render_plan, created_at, updated_at) "
                "VALUES (?, ?, ?, 'running', 0.8, ?, strftime('%s','now'), strftime('%s','now'))",
                (tid, aid, PID, json.dumps(_FAKE_PLAN, ensure_ascii=False)))
            conn.commit()
        finally:
            conn.close()

        r = client.get("/api/v1/projects/%s/assets/reference-set/queue" % PID)
        self.assertEqual(r.status_code, 200, r.text)
        tasks = r.json()["data"]["tasks"]
        me = [t for t in tasks if t["task_id"] == tid]
        self.assertEqual(len(me), 1, "队列必须包含刚入队的任务")
        t = me[0]
        self.assertEqual(t["asset_name"], "林晚", "队列必须透出资产名（前台任务卡显示用）")
        self.assertIsInstance(t["render_plan"], dict, "render_plan 必须解析为对象透出")
        self.assertEqual(t["render_plan"]["template_name"], "参考图生成工作流")
        self.assertEqual(t["render_plan"]["sampler"]["steps"], 28)


class SettingsSaveRoundTripTest(unittest.TestCase):
    """⑤ 参考图工作流选择必须经 PATCH /settings 持久化并可读回（回归：旧前端 {key,value}
    错误格式导致选择永远不生效，页面始终显示内置）。"""

    @classmethod
    def setUpClass(cls):
        _seed()

    def test_patch_settings_persists_reference_workflow(self):
        # 正确格式：以 reference.workflow 为键直传对象（后端 json.dumps 存库）
        r = client.patch("/api/v1/settings", json={"reference.workflow": {"source": "builtin"}})
        self.assertEqual(r.status_code, 200, r.text)
        r = client.get("/api/v1/reference/workflow")
        self.assertEqual(r.status_code, 200, r.text)
        sel = r.json()["data"]["selection"]
        self.assertEqual(sel, {"source": "builtin"}, "保存后必须读回同一选择")
        # 旧错误格式 {key,value} 不得再产生脏数据：写入后 settings 不应出现 key/value 行
        r = client.get("/api/v1/settings")
        self.assertEqual(r.status_code, 200)
        keys = r.json()["data"]["settings"].keys()
        self.assertNotIn("key", keys)
        self.assertNotIn("value", keys)

    def test_template_selection_readable(self):
        r = client.patch("/api/v1/settings", json={
            "reference.workflow": {"source": "template", "template_id": "character_genesis"}})
        self.assertEqual(r.status_code, 200, r.text)
        r = client.get("/api/v1/reference/workflow")
        sel = r.json()["data"]["selection"]
        self.assertEqual(sel.get("source"), "template")
        self.assertEqual(sel.get("template_id"), "character_genesis")
        # 恢复内置默认，避免影响其他用例
        client.patch("/api/v1/settings", json={"reference.workflow": {"source": "builtin"}})


class BrokenLinkRepairTest(unittest.TestCase):
    """⑥ 断链自动修复（回归：用户导入的 character_genesis 模板 VAEDecode 缺 samples
    连线，ComfyUI 校验直接 400 'required input missing'，适配器必须自动补连）。"""

    def _broken_wf(self):
        # 复刻真实故障形态：VAEDecode 只有 vae 输入，缺 samples；PreviewImage 缺 images
        return {
            "13": {"class_type": "UNETLoader", "inputs": {"unet_name": "x.safetensors", "weight_dtype": "default"}},
            "16": {"class_type": "ModelSamplingAuraFlow", "inputs": {"shift": 3, "model": ["13", 0]}},
            "15": {"class_type": "VAELoader", "inputs": {"vae_name": "ae.safetensors"}},
            "18": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["14", 0]}},
            "10": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["18", 0]}},
            "11": {"class_type": "KSampler", "inputs": {
                "seed": 1, "steps": 8, "cfg": 1, "sampler_name": "euler", "scheduler": "simple",
                "denoise": 1, "model": ["16", 0], "positive": ["18", 0],
                "negative": ["10", 0], "latent_image": ["17", 0]}},
            "7": {"class_type": "VAEDecode", "inputs": {"vae": ["15", 0]}},
            "12": {"class_type": "PreviewImage", "inputs": {}},
            "17": {"class_type": "EmptyLatentImage", "inputs": {"width": 1280, "height": 720, "batch_size": 1}},
        }

    def test_find_broken_links_detects_missing_samples(self):
        from features import workflow_adapter as wa
        missing = wa.find_broken_links(self._broken_wf())
        keys = [(m["class_type"], m["input_name"]) for m in missing]
        self.assertIn(("VAEDecode", "samples"), keys)
        self.assertIn(("PreviewImage", "images"), keys)

    def test_apply_intent_repairs_links(self):
        from features import workflow_adapter as wa
        wf = self._broken_wf()
        analysis = wa.analyze_workflow(wf)
        adapted, _ = wa.apply_intent(wf, {"prompt": "x", "seed": 1}, analysis)
        self.assertEqual(adapted["7"]["inputs"]["samples"], ["11", 0],
                         "VAEDecode.samples 必须自动连到采样器输出")
        self.assertEqual(adapted["12"]["inputs"]["images"], ["7", 0],
                         "PreviewImage.images 必须自动连到 VAEDecode 输出")
        self.assertEqual(wa.find_broken_links(adapted), [], "适配后不得再有断链")

    def test_real_character_genesis_template_repaired(self):
        # 真实模板文件（用户导入的 character_genesis）必须能被修复到无断链
        from features import workflow_adapter as wa
        tpl = os.path.join(_SERVER, "intent_engine", "templates", "user_custom", "character_genesis.json")
        if not os.path.isfile(tpl):
            self.skipTest("character_genesis 模板未导入")
        raw = json.load(open(tpl, encoding="utf-8"))["raw"]
        adapted, _ = wa.apply_intent(raw, {"prompt": "x", "seed": 1, "width": 768, "height": 1024},
                                     wa.analyze_workflow(raw))
        self.assertEqual(wa.find_broken_links(adapted), [],
                         "character_genesis 模板适配后不得有断链（否则 ComfyUI 400）")


class QueueFilterAndClearTest(unittest.TestCase):
    """⑦ 队列展示过滤 + 手动清除：重新生成成功后旧失败不再展示；终态可手动清除，
    进行中诚实拒绝（用户可见缺陷修复：失败任务永久残留/无法清理）。"""

    AID = "rwp_role_filter"

    @classmethod
    def setUpClass(cls):
        _seed()
        _add_role(cls.AID, "陈默")

    def _insert_task(self, tid, status, created_at):
        conn = db.get_conn()
        try:
            conn.execute("DELETE FROM asset_ref_tasks WHERE task_id=?", (tid,))
            conn.execute(
                "INSERT INTO asset_ref_tasks (task_id, asset_id, project_id, status, progress, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, 1.0, ?, ?)",
                (tid, self.AID, PID, status, created_at, created_at))
            conn.commit()
        finally:
            conn.close()

    def _queue_ids(self):
        r = client.get("/api/v1/projects/%s/assets/reference-set/queue" % PID)
        self.assertEqual(r.status_code, 200, r.text)
        return [t["task_id"] for t in r.json()["data"]["tasks"] if t["asset_id"] == self.AID]

    def test_old_failed_hidden_after_success(self):
        # 时间线：旧成功(1000) → 旧失败(2000) → 新成功(3000) → 新失败(4000)
        self._insert_task("flt_ok_old", "succeeded", 1000)
        self._insert_task("flt_fail_old", "failed", 2000)
        self._insert_task("flt_ok_new", "succeeded", 3000)
        self._insert_task("flt_fail_new", "failed", 4000)
        ids = self._queue_ids()
        self.assertNotIn("flt_ok_old", ids, "最新成功之前的旧成功不得重复展示")
        self.assertNotIn("flt_fail_old", ids, "重新生成成功后旧失败必须不再展示")
        self.assertIn("flt_ok_new", ids, "最新一次成功必须展示")
        self.assertIn("flt_fail_new", ids, "最新成功之后的新失败必须展示（待处理）")

    def test_clear_terminal_task(self):
        self._insert_task("flt_clear_me", "failed", 5000)
        r = client.delete("/api/v1/projects/%s/assets/reference-set/queue/flt_clear_me" % PID)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotIn("flt_clear_me", self._queue_ids(), "清除后不得再展示")

    def test_clear_active_task_rejected(self):
        self._insert_task("flt_running", "running", 6000)
        r = client.delete("/api/v1/projects/%s/assets/reference-set/queue/flt_running" % PID)
        self.assertNotEqual(r.status_code, 200, "进行中的任务不得被清除")
        self.assertIn("flt_running", self._queue_ids(), "拒绝清除后任务必须仍在队列")

    def test_clear_missing_task_404ish(self):
        r = client.delete("/api/v1/projects/%s/assets/reference-set/queue/no_such_task" % PID)
        self.assertNotEqual(r.status_code, 200, "不存在的任务诚实报错")


if __name__ == "__main__":
    unittest.main(verbosity=2)

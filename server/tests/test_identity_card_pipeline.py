#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""身份卡五阶段全链路 · 机器判定单测（设计文档 §3.2 / §4）。

链路（五阶段全部打通，缺一即失败）：
  ① 提取：步骤①出角色清单（_extract_assets_prompt，刻意不出身份卡，避免注意力摊薄）；
     角色专项（步骤② _extract_roles_identity_prompt）要求 LLM 产出 identity_card_draft
  ② 归一化保留 draft（ai_local._normalize_extracted_assets）
  ③ 前端透传 + 后端 batch create 落库（routers.batch_create_project_assets）
  ④ identity_card 表持久化（DB）
  ⑤ 参考图集消费：_build_prompt 逐字锚定 + 前置闸门 + 端点透出提示词（reference_set）

验证方式：临时 sqlite + FastAPI TestClient + mock 隔离 ComfyUI（断言确定、可重复、非零退出码）。
"""
import os
import sys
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
import ai_local  # noqa: E402
import main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(main.app)
PID = "test_proj_icd_pipeline"
UID = db.SINGLE_USER_ID


def _seed():
    conn = db.get_conn()
    try:
        conn.execute("INSERT OR IGNORE INTO users (user_id, nickname) VALUES (?, 'u')", (UID,))
        conn.execute(
            "INSERT OR IGNORE INTO projects (project_id, user_id, name, story_version) VALUES (?, ?, 'ICD', 1)",
            (PID, UID))
        conn.commit()
    finally:
        conn.close()


def _add_asset(aid, name, atype, role_type=None, outfit="", hairstyle="", body_type=""):
    conn = db.get_conn()
    try:
        conn.execute(
            "INSERT INTO assets (asset_id, user_id, name, type, role_type, project_id, status) "
            "VALUES (?,?,?,?,?,?, 'draft')",
            (aid, UID, name, atype, role_type, PID))
        if atype == "role" and (outfit or hairstyle or body_type):
            conn.execute(
                "INSERT OR REPLACE INTO identity_card (asset_id, outfit, hairstyle, body_type) VALUES (?,?,?,?)",
                (aid, outfit, hairstyle, body_type))
        conn.commit()
    finally:
        conn.close()


class ExtractPromptTest(unittest.TestCase):
    """角色专项 prompt（步骤②）必须要求 LLM 产出 identity_card_draft（含三字段）。

    注意：步骤① _extract_assets_prompt 刻意只出角色清单
    （name/role_type/description/stage_hint），不出 identity_card_draft——
    单次调用 60+ 字段会摊薄模型注意力，身份卡由步骤②专项生成（见 ai_local.py:1541）。
    验收点因此放在步骤②，而非步骤①。
    """

    def test_extract_prompt_requires_identity_card_draft(self):
        # 身份卡草稿由【步骤②角色专项】_extract_roles_identity_prompt 产出；
        # 步骤①只出清单，断言它含三字段会违反有意设计（且步骤②已真实接入流程：
        # ai_local.py:1925 调用、_merge_roles_identity 合并落库）。
        roles = [{"name": "周岩", "role_type": "protagonist",
                  "description": "高二男生，额角有浅疤", "stage_hint": "youth"}]
        prompt = ai_local._extract_roles_identity_prompt(
            "测试剧本：周岩穿着蓝白校服，黑色短发。", roles)
        self.assertIn("identity_card_draft", prompt, "角色专项 prompt 必须要求身份卡草稿字段")
        self.assertIn("outfit", prompt, "草稿必须含服装字段")
        self.assertIn("hairstyle", prompt, "草稿必须含发型字段")
        self.assertIn("body_type", prompt, "草稿必须含体型字段")


class NormalizeDraftTest(unittest.TestCase):
    """阶段②：归一化必须保留 LLM 提取的 identity_card_draft。"""

    def test_normalize_keeps_identity_card_draft(self):
        raw = {
            "roles": [{
                "name": "周岩",
                "description": "消防员",
                "role_type": "protagonist",
                "identity_card_draft": {
                    "outfit": "蓝白校服外套，白色衬衫", "hairstyle": "黑色短发", "body_type": "偏瘦高个",
                },
            }],
            "scenes": [], "props": [],
        }
        out = ai_local._normalize_extracted_assets(raw)
        icd = out["roles"][0].get("identity_card_draft")
        self.assertIsNotNone(icd, "归一化不得丢弃 identity_card_draft")
        self.assertEqual(icd["outfit"], "蓝白校服外套，白色衬衫")
        self.assertEqual(icd["hairstyle"], "黑色短发")
        self.assertEqual(icd["body_type"], "偏瘦高个")

    def test_normalize_drops_all_empty_draft(self):
        raw = {"roles": [{
            "name": "路人甲", "description": "",
            "identity_card_draft": {"outfit": "", "hairstyle": "", "body_type": ""},
        }], "scenes": [], "props": []}
        out = ai_local._normalize_extracted_assets(raw)
        self.assertNotIn("identity_card_draft", out["roles"][0], "全空草稿不得携带（payload 干净）")


class BatchCreatePersistTest(unittest.TestCase):
    """阶段③→④：batch create 请求体带 draft → identity_card 表必须有值。"""

    @classmethod
    def setUpClass(cls):
        _seed()

    def test_batch_create_persists_identity_card(self):
        r = client.post("/api/v1/projects/%s/assets/batch" % PID, json={"assets": [{
            "name": "周岩", "type": "role", "role_type": "protagonist",
            "description": "消防员",
            "identity_card_draft": {
                "outfit": "蓝白校服", "hairstyle": "黑色短发", "body_type": "偏瘦高个"},
        }]})
        self.assertEqual(r.status_code, 200, r.text)
        created = r.json()["data"]["created"]
        self.assertEqual(len(created), 1)
        aid = created[0]["asset_id"]
        conn = db.get_conn()
        try:
            row = conn.execute(
                "SELECT outfit, hairstyle, body_type FROM identity_card WHERE asset_id=?", (aid,)).fetchone()
        finally:
            conn.close()
        self.assertIsNotNone(row, "identity_card 表必须有行（曾因前端漏传而全空）")
        self.assertEqual(row["outfit"], "蓝白校服")
        self.assertEqual(row["hairstyle"], "黑色短发")
        self.assertEqual(row["body_type"], "偏瘦高个")

    def test_batch_create_without_draft_has_no_identity_row(self):
        r = client.post("/api/v1/projects/%s/assets/batch" % PID, json={"assets": [{
            "name": "无卡角色", "type": "role", "description": "",
        }]})
        self.assertEqual(r.status_code, 200, r.text)
        created = r.json()["data"]["created"]
        icd_resp = created[0].get("identity_card_draft")
        # 无草稿 → 响应携带 None 或全空 dict（后端 icd or {} 行为），且均不得有非空字段
        self.assertFalse(
            icd_resp and any(str(v or "").strip() for v in icd_resp.values()),
            "无草稿响应不得携带任何非空身份字段：%r" % (icd_resp,))
        aid = created[0]["asset_id"]
        conn = db.get_conn()
        try:
            row = conn.execute(
                "SELECT outfit, hairstyle, body_type FROM identity_card WHERE asset_id=?", (aid,)).fetchone()
        finally:
            conn.close()
        # 无草稿 → 不得落任何非空身份字段（init_db 启动回填可能建全空行，属现有行为；
        # 闸门按「三字段全空」判定，语义不受影响——由 GenerateGateTest 机器判定）
        if row is not None:
            self.assertFalse((row["outfit"] or "").strip(), "无草稿时 outfit 必须为空")
            self.assertFalse((row["hairstyle"] or "").strip(), "无草稿时 hairstyle 必须为空")
            self.assertFalse((row["body_type"] or "").strip(), "无草稿时 body_type 必须为空")


class PromptAnchorTest(unittest.TestCase):
    """阶段⑤消费：_build_prompt 必须逐字锚定身份卡三字段；build_prompt_preview 覆盖链式 6 段。"""

    @classmethod
    def setUpClass(cls):
        _seed()
        _add_asset("icd_full", "周岩", "role", "protagonist",
                   outfit="蓝白校服外套", hairstyle="黑色短发", body_type="偏瘦高个")

    def test_build_prompt_anchors_identity_card(self):
        prompt = features.reference_set._build_prompt("icd_full", "front")
        self.assertIn("周岩", prompt)
        self.assertIn("蓝白校服外套", prompt, "服装必须逐字进提示词")
        self.assertIn("黑色短发", prompt, "发型必须逐字进提示词")
        self.assertIn("偏瘦高个", prompt, "体型必须逐字进提示词")
        self.assertIn("character consistency", prompt)

    def test_build_prompt_preview_covers_all_kinds(self):
        # 2026-09-17 改造：预览只覆盖链式 6 段（CHAIN_KINDS）。overview 是本地拼接产物不预览；
        # 旧类型 front/three_quarter/expression/full_body 为存量兼容，不再生成故不预览。
        pv = features.reference_set.build_prompt_preview("icd_full")
        self.assertEqual(set(pv.keys()), set(features.reference_set.CHAIN_KINDS),
                         "预览必须覆盖链式全部 6 段")
        for kind, p in pv.items():
            self.assertIn("蓝白校服外套", p, "%s 的预览必须含服装锚定" % kind)


class ReferenceSetEndpointTest(unittest.TestCase):
    """阶段⑤端点：GET 返回 prompt_preview（未生成不抛错）；generate 响应带实际 prompts。"""

    @classmethod
    def setUpClass(cls):
        _seed()
        _add_asset("icd_e1", "程晴", "role", "protagonist",
                   outfit="校服胸口暗红字母", hairstyle="马尾", body_type="娇小")

    def test_get_returns_prompt_preview_even_before_generate(self):
        r = client.get("/api/v1/assets/icd_e1/reference-set")
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()["data"]
        self.assertEqual(data["items"], [], "未生成时 items 为空列表（不再抛 404）")
        pv = data.get("prompt_preview") or {}
        self.assertTrue(pv, "未生成时也必须返回提示词预览（生成前可见）")
        # 2026-09-17：预览覆盖链式类型，front 已不再生成（存量兼容），改验证定妆照
        self.assertIn("校服胸口暗红字母", pv.get("styling", ""))

    def test_generate_returns_prompts_and_passes_gate(self):
        # 2026-09-17 改造：一键生图改调 generate_reference_chain（链式：基础设定图→定妆照→四视图），
        # 不再单独调 generate_standard_portrait + generate_reference_set。mock 链式子隔离 ComfyUI/在线模型，
        # 断言响应透出实际提示词（覆盖链式 6 段）。
        _chain_out = {
            "asset_id": "icd_e1",
            "items": [
                {"ref_kind": "standard_portrait", "image_url": "/file?name=a.png", "has_vector": True, "ref_id": "REF-0"},
                {"ref_kind": "styling", "image_url": "/file?name=b.png", "has_vector": True, "ref_id": "REF-1"},
                {"ref_kind": "front_half", "image_url": "/file?name=c.png", "has_vector": True, "ref_id": "REF-2"},
                {"ref_kind": "front_full", "image_url": "/file?name=d.png", "has_vector": True, "ref_id": "REF-3"},
                {"ref_kind": "side_full", "image_url": "/file?name=e.png", "has_vector": True, "ref_id": "REF-4"},
                {"ref_kind": "back_full", "image_url": "/file?name=f.png", "has_vector": True, "ref_id": "REF-5"},
            ],
            "failed": [], "plans": [None],
            "prompts": {"standard_portrait": "p0", "styling": "p1", "front_half": "p2",
                        "front_full": "p3", "side_full": "p4", "back_full": "p5"},
        }
        with mock.patch.object(features, "generate_reference_chain", return_value=_chain_out) as mc:
            r = client.post("/api/v1/assets/icd_e1/reference-set/generate", json={})
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()["data"]
        # 响应透出实际提示词（覆盖链式 6 段）
        self.assertEqual(data["prompts"]["standard_portrait"], "p0")
        self.assertEqual(data["prompts"]["styling"], "p1")
        self.assertEqual(data["prompts"]["front_half"], "p2")
        mc.assert_called_once()
        # return_prompt 必须透传（否则端点拿不到提示词）
        self.assertIn("return_prompt", str(mc.call_args))


class GenerateGateTest(unittest.TestCase):
    """阶段⑤前置闸门：身份卡三字段全空 → 拒绝生成（422/20022），force 显式放行。"""

    @classmethod
    def setUpClass(cls):
        _seed()
        _add_asset("icd_empty", "空白角色", "role", "supporting")  # 三字段全空
        _add_asset("icd_scene", "教学楼天台", "scene")             # 场景不受闸门

    def test_gate_blocks_empty_identity_card_without_comfy_call(self):
        with mock.patch.object(features, "generate_standard_portrait") as mp:
            r = client.post("/api/v1/assets/icd_empty/reference-set/generate", json={})
        self.assertEqual(r.status_code, 422, r.text)
        body = r.json()
        self.assertEqual(body["code"], 20022, "必须返回 IDENTITY_CARD_INCOMPLETE 语义码")
        self.assertIn("身份卡", body["message"])
        mp.assert_not_called()

    def test_gate_force_allows_through(self):
        # force=true → 过闸门（失败开放）；mock 抛 ComfyUI 不可用以证明已进入生成阶段
        with mock.patch.object(
                features, "generate_standard_portrait",
                side_effect=RuntimeError("ComfyUI 不可用")):
            r = client.post("/api/v1/assets/icd_empty/reference-set/generate", json={"force": True})
        self.assertNotEqual(r.status_code, 422, "force=true 必须越过身份卡闸门")
        self.assertNotEqual(r.json().get("code"), 20022)

    def test_gate_not_applied_to_scene(self):
        with mock.patch.object(
                features, "generate_standard_portrait",
                side_effect=RuntimeError("ComfyUI 不可用")):
            r = client.post("/api/v1/assets/icd_scene/reference-set/generate", json={})
        # 场景资产不受闸门（进入生成阶段即证明；错误来自 ComfyUI 而非闸门）
        self.assertNotEqual(r.json().get("code"), 20022, "场景资产不受身份卡闸门限制")


class BatchEnqueueGateTest(unittest.TestCase):
    """阶段⑤批量闸门：不完整角色不入队 + skipped_incomplete 诚实返回；force 放行。"""

    @classmethod
    def setUpClass(cls):
        _seed()
        _add_asset("bq_full", "满卡角色", "role", "protagonist", outfit="黑夹克")
        _add_asset("bq_empty", "空卡角色", "role", "supporting")
        routers._ensure_ref_dispatcher = lambda: None  # 隔离 dispatcher 线程

    def setUp(self):
        # 用例隔离：清掉 bq_* 的任务与参考图行（force 用例先于 skips 按字母序执行，
        # 遗留 queued 任务会让 has_ref/active 判定跳过，导致 count 断言失真）
        conn = db.get_conn()
        try:
            conn.execute("DELETE FROM asset_ref_tasks WHERE asset_id IN ('bq_full','bq_empty')")
            conn.execute("DELETE FROM asset_reference_set WHERE asset_id IN ('bq_full','bq_empty')")
            conn.commit()
        finally:
            conn.close()

    def test_batch_gate_skips_incomplete_roles(self):
        r = client.post("/api/v1/projects/%s/assets/reference-set/generate-batch" % PID,
                        json={"asset_ids": ["bq_full", "bq_empty"]})
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()["data"]
        self.assertEqual(data["count"], 1, "只有身份卡完整的角色入队")
        skipped = data.get("skipped_incomplete") or []
        self.assertEqual([s["asset_id"] for s in skipped], ["bq_empty"],
                         "空卡角色必须出现在 skipped_incomplete")
        self.assertEqual(skipped[0]["name"], "空卡角色")

    def test_batch_gate_force_enqueues_all(self):
        r = client.post("/api/v1/projects/%s/assets/reference-set/generate-batch" % PID,
                        json={"asset_ids": ["bq_full", "bq_empty"], "force": True})
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()["data"]
        self.assertEqual(data["count"], 2, "force=true 必须两个都入队")
        self.assertEqual(data.get("skipped_incomplete"), [])


class LegacyTaskGateTest(unittest.TestCase):
    """阶段⑤防御闸门：闸门前已入队的旧任务执行时再拦一次（诚实 failed + 错误信息）。"""

    def test_process_ref_task_blocks_incomplete_role(self):
        _seed()
        _add_asset("lg_empty", "遗留空卡", "role", "supporting")
        conn = db.get_conn()
        try:
            conn.execute(
                "INSERT INTO asset_ref_tasks (task_id, asset_id, project_id, status, parallelism, created_at, updated_at) "
                "VALUES ('lg_task', 'lg_empty', ?, 'running', 1, 0, 0)", (PID,))
            conn.commit()
        finally:
            conn.close()
        with mock.patch("progress.ProgressEmitter") as emitter_cls:
            emitter_cls.return_value = mock.MagicMock()
            routers._process_ref_task("lg_task", "lg_empty", PID)
        conn = db.get_conn()
        try:
            row = conn.execute(
                "SELECT status, error_message FROM asset_ref_tasks WHERE task_id='lg_task'").fetchone()
        finally:
            conn.close()
        self.assertEqual(row["status"], "failed", "旧任务必须被诚实置 failed，不得生成无面目角色")
        self.assertIn("身份卡", row["error_message"] or "")


if __name__ == "__main__":
    unittest.main()

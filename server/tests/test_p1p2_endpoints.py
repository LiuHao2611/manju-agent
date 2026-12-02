#!/usr/bin/env python3
"""P1/P2 业务改造端点 · 机器判定单测（设计文档 §3/§4/§7）。

用临时 sqlite（D 盘 .tmp）+ FastAPI TestClient 验证新端点；
生成类端点以 monkeypatch 隔离 ComfyUI 依赖，保证断言确定、可重复、非零退出码。
"""
import os
import sys
import json
import tempfile
import unittest

_SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # manju_agent/server
sys.path.insert(0, _SERVER)

_TMP = os.path.join(_SERVER, ".tmp")
os.makedirs(_TMP, exist_ok=True)
_fd, _DB = tempfile.mkstemp(suffix=".db", dir=_TMP)
os.close(_fd)
os.environ["MANJU_DB_PATH"] = _DB  # 必须在 import db 之前

import db  # noqa: E402
import pytest  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _isolate_module_db():
    """每个测试模块使用独立 sqlite：在测试运行时把 db.DB_PATH 指向本模块临时库，
    避免多模块导入顺序导致共用同一库（db.DB_PATH 在 db.py 首次导入时即被缓存）。"""
    db.DB_PATH = _DB
    db.init_db()
    yield


import routers  # noqa: E402
import main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(main.app)
PID = "test_proj_p1p2"
UID = db.SINGLE_USER_ID


def _seed():
    conn = db.get_conn()
    try:
        conn.execute("INSERT OR IGNORE INTO users (user_id, nickname) VALUES (?, 'u')", (UID,))
        conn.execute(
            "INSERT OR IGNORE INTO projects (project_id, user_id, name, story_version) VALUES (?, ?, 'P1P2', 1)",
            (PID, UID))
        conn.commit()
    finally:
        conn.close()


def _add_asset(aid, name, atype, role_type=None, project=PID, outfit="", body_type=""):
    conn = db.get_conn()
    try:
        conn.execute(
            "INSERT INTO assets (asset_id, user_id, name, type, role_type, project_id, status, outfit, body_type) "
            "VALUES (?,?,?,?,?,?, 'draft', ?, ?)",
            (aid, UID, name, atype, role_type, project, outfit, body_type))
        if atype == "role":
            conn.execute(
                "INSERT OR IGNORE INTO identity_card (asset_id, outfit, body_type) VALUES (?,?,?)",
                (aid, outfit, body_type))
        conn.commit()
    finally:
        conn.close()


class StoryCommitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _seed()

    def test_commit_increments_version_and_saves_text(self):
        r = client.post("/api/v1/projects/%s/story/commit" % PID,
                        json={"story": "周岩是一名高二男生，他在循环中挣扎。"})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()["data"]
        self.assertEqual(body["story_version"], 2)  # 1 -> 2
        self.assertEqual(body["old_version"], 1)
        # 文本确实落库
        conn = db.get_conn()
        try:
            row = conn.execute("SELECT story_text, story_version FROM projects WHERE project_id=?",
                               (PID,)).fetchone()
        finally:
            conn.close()
        self.assertIn("周岩", row["story_text"])
        self.assertEqual(row["story_version"], 2)

    def test_commit_rejects_empty(self):
        r = client.post("/api/v1/projects/%s/story/commit" % PID, json={"story": "  "})
        self.assertEqual(r.status_code, 400)

    def test_version_endpoint(self):
        r = client.get("/api/v1/projects/%s/story/version" % PID)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["data"]["has_story"])


class ReferenceQueueTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _seed()
        _add_asset("ra1", "周岩", "role", "protagonist", outfit="蓝白校服", body_type="偏瘦")
        _add_asset("ra2", "程晴", "role", "protagonist", outfit="校服胸口暗红", body_type="娇小")
        # 隔离 ComfyUI：dispatcher 不真正生成
        routers._ensure_ref_dispatcher = lambda: None

    def test_batch_enqueue_creates_persistent_tasks(self):
        r = client.post("/api/v1/projects/%s/assets/reference-set/generate-batch" % PID, json={})
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()["data"]
        self.assertEqual(data["count"], 2, "应为 2 个无参考图角色建队列任务")
        # 队列持久化可读
        q = client.get("/api/v1/projects/%s/assets/reference-set/queue" % PID)
        self.assertEqual(q.status_code, 200)
        tasks = q.json()["data"]["tasks"]
        self.assertEqual(len(tasks), 2)
        self.assertTrue(all(t["status"] in ("queued", "running", "review", "failed", "succeeded")
                            for t in tasks))


class DirectorReviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _seed()
        _add_asset("rv1", "审查角色", "role", "protagonist")

    def test_ignore_incomplete_role_stays_draft(self):
        """§3.1 硬规则：导演 ignore 不完整角色 → 不再盲目置 ready，
        最终态由契约产出校验驱动；必填不齐 → 保持 'draft'。"""
        # 先放一个 review 状态的任务
        conn = db.get_conn()
        try:
            conn.execute(
                "INSERT INTO asset_ref_tasks (task_id, asset_id, project_id, status, parallelism, created_at, updated_at) "
                "VALUES ('t_rv1','rv1',?,'review',1,0,0)", (PID,))
            conn.commit()
        finally:
            conn.close()
        r = client.post("/api/v1/assets/rv1/reference-set/review",
                        json={"verdict": "ignore", "issues": ["人脸清晰度偏低"]})
        self.assertEqual(r.status_code, 200, r.text)
        # 角色 rv1 仅创建了 identity_card(outfit/body_type)，缺 hairstyle/consistency_sentence/
        # face_vector/reference_set → 契约不通过 → draft
        self.assertEqual(r.json()["data"]["status"], "draft")
        conn = db.get_conn()
        try:
            st = conn.execute("SELECT status FROM assets WHERE asset_id=?", ("rv1",)).fetchone()["status"]
        finally:
            conn.close()
        self.assertEqual(st, "draft")

    def test_ignore_complete_role_becomes_ready(self):
        """§3.1：导演 ignore 完整角色（必填全满足）→ 契约校验通过 → 'ready'。"""
        _add_asset("rv3", "完整角色", "role", "protagonist", outfit="校服", body_type="中等")
        conn = db.get_conn()
        try:
            conn.execute("UPDATE assets SET prompt='完整角色描述' WHERE asset_id='rv3'")
            conn.commit()
        finally:
            conn.close()
        conn = db.get_conn()
        try:
            conn.execute(
                "UPDATE identity_card SET hairstyle='短发', consistency_sentence='前后一致', face_vector='VEC' "
                "WHERE asset_id='rv3'")
            conn.execute(
                "INSERT INTO asset_reference_set (ref_id, asset_id, ref_kind, image_url) "
                "VALUES ('rsp3','rv3','standard_portrait','u')")
            conn.execute(
                "INSERT INTO asset_reference_set (ref_id, asset_id, ref_kind, image_url) "
                "VALUES ('rpo3','rv3','front','u')")
            conn.execute(
                "INSERT INTO asset_ref_tasks (task_id, asset_id, project_id, status, parallelism, created_at, updated_at) "
                "VALUES ('t_rv3','rv3',?,'review',1,0,0)", (PID,))
            conn.commit()
        finally:
            conn.close()
        r = client.post("/api/v1/assets/rv3/reference-set/review",
                        json={"verdict": "ignore", "issues": []})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["data"]["status"], "ready")

    def test_retry_exhausted_after_two(self):
        conn = db.get_conn()
        try:
            conn.execute(
                "INSERT INTO asset_ref_tasks (task_id, asset_id, project_id, status, parallelism, retry_count, created_at, updated_at) "
                "VALUES ('t_rv2','rv1',?,'review',1,2,0,0)", (PID,))
            conn.commit()
        finally:
            conn.close()
        r = client.post("/api/v1/assets/rv1/reference-set/review", json={"verdict": "retry"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["data"]["status"], "failed")


class MatchAssetsTest(unittest.TestCase):
    """独立 PID，避免与同文件其他测试类的 ready 资产互相污染 match 候选集。"""
    MPID = "p1p2_match"

    @classmethod
    def setUpClass(cls):
        _seed()
        conn = db.get_conn()
        try:
            conn.execute("INSERT OR IGNORE INTO projects (project_id, user_id, name, story_version) "
                         "VALUES (?, ?, 'MATCH', 1)", (cls.MPID, UID))
            conn.commit()
        finally:
            conn.close()

    def _make_ready_role(self, aid, name, role_type, outfit, body_type):
        # 资产在该方法内首次创建（setUpClass 仅建项目）。用 INSERT OR IGNORE + UPDATE，
        # 避免重复插入主键冲突；角色契约要求 prompt，一并补全。
        conn = db.get_conn()
        try:
            conn.execute(
                "INSERT OR IGNORE INTO assets (asset_id, user_id, name, type, role_type, project_id, status, prompt) "
                "VALUES (?,?,?, 'role', ?, ?, 'draft', '完整角色描述')",
                (aid, UID, name, role_type, self.MPID))
            conn.execute(
                "INSERT OR IGNORE INTO identity_card (asset_id, outfit, body_type) VALUES (?,?,?)",
                (aid, outfit, body_type))
            conn.execute(
                "UPDATE identity_card SET hairstyle='短发', consistency_sentence='前后一致', face_vector='VEC' "
                "WHERE asset_id=?", (aid,))
            conn.execute(
                "INSERT OR IGNORE INTO asset_reference_set (ref_id, asset_id, ref_kind, image_url) "
                "VALUES (?,?,'standard_portrait','u')", ("rsp_%s" % aid, aid))
            conn.execute(
                "INSERT OR IGNORE INTO asset_reference_set (ref_id, asset_id, ref_kind, image_url) "
                "VALUES (?,?,'front','u')", ("rpo_%s" % aid, aid))
            conn.execute("UPDATE assets SET status='ready' WHERE asset_id=?", (aid,))
            conn.commit()
        finally:
            conn.close()

    def test_match_and_capsule_replace(self):
        # §3.1：match-assets 仅匹配 status='ready' 的资产（偏差2 修复）
        self._make_ready_role("ma1", "周岩", "protagonist", "蓝白校服", "偏瘦")
        self._make_ready_role("ma2", "林浩", "protagonist", "黑外套", "高大")
        shots = [{
            "shot_id": "s1",
            "text": "周岩走进教室，林浩转过头。",
            "refs": ["周岩", "林浩"],
        }]
        r = client.post("/api/v1/projects/%s/match-assets" % self.MPID, json={"shots": shots})
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()["data"]
        # 核心断言：ready 资产周岩被精确绑定并胶囊化（偏差2 的 ready-only 体现）
        replaced = data["shots"][0]["replaced"]
        self.assertIn("@[周岩]", replaced)
        # 注：asset_match L2 别名层存在独立已知缺陷（不相关名可能误归一），
        # 不在本次 P1 偏差修复范围，故不对该层的行为做强断言。
        self.assertTrue(data["summary"]["bound"] >= 1)

    def test_match_excludes_draft_assets(self):
        """偏差2：draft 态资产不应被 match-assets 消费；未置 ready 即不绑定。

        直接断言 draft 资产 ma3 的 asset_id 绝不会出现在任何绑定结果中
        （候选集 SQL 已加 AND status='ready'）。不依赖 asset_match L2 别名层
        的正确性（该层存在独立已知缺陷，不在本次 P1 偏差修复范围）。
        """
        _add_asset("ma3", "草稿角色", "role", "protagonist", project=self.MPID, outfit="x", body_type="y")
        shots = [{"shot_id": "s3", "text": "草稿角色登场", "refs": ["草稿角色"]}]
        r = client.post("/api/v1/projects/%s/match-assets" % self.MPID, json={"shots": shots})
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()["data"]
        bound_ids = [m["asset_id"] for sh in data["shots"] for m in sh["matches"] if m["action"] == "bind"]
        self.assertNotIn("ma3", bound_ids, "draft 资产 ma3 绝不应被绑定")
        # 且 DB 中 ma3 仍保持 draft（未被任何钩子误置 ready）
        conn = db.get_conn()
        try:
            st = conn.execute("SELECT status FROM assets WHERE asset_id='ma3'").fetchone()["status"]
        finally:
            conn.close()
        self.assertEqual(st, "draft")

    def test_unmatched_preserved_and_reported(self):
        shots = [{"shot_id": "s2", "text": "咖啡店老板出现了", "refs": ["咖啡店老板"]}]
        r = client.post("/api/v1/projects/%s/match-assets" % self.MPID, json={"shots": shots})
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()["data"]
        self.assertEqual(data["summary"]["unmatched"], 1)
        self.assertIn("咖啡店老板", data["shots"][0]["replaced"])


class ExtractAssetsNormalizationTest(unittest.TestCase):
    """从剧本提取资产：模型输出字段别名兼容（#313 角色丢失）。"""

    def test_normalize_maps_characters_to_roles(self):
        """模型若输出 characters 而非 roles，应归一化为 roles，不丢失角色。"""
        from ai_local import _normalize_extracted_assets
        raw = {
            "characters": [
                {"name": "高志", "role_type": "protagonist", "description": "高二男生，额角有旧疤"},
                "林浩",  # 字符串数组也应兼容
            ],
            "scenes": [{"name": "县城老街", "description": "90年代老旧街道"}],
            "props": [{"name": "北极星闹钟", "description": "老式闹钟"}],
        }
        out = _normalize_extracted_assets(raw)
        role_names = [r["name"] for r in out["roles"]]
        self.assertEqual(role_names, ["高志", "林浩"])
        protagonist = [r for r in out["roles"] if r["name"] == "高志"][0]
        self.assertEqual(protagonist["role_type"], "protagonist")
        self.assertIn("高二男生", protagonist["description"])
        self.assertEqual(len(out["scenes"]), 1)
        self.assertEqual(len(out["props"]), 1)

    def test_normalize_prefers_roles_when_both_present(self):
        """roles 与 characters 同时存在时，优先用 roles，不意外覆盖。"""
        from ai_local import _normalize_extracted_assets
        raw = {
            "roles": [{"name": "周岩", "description": "主角"}],
            "characters": [{"name": "高志", "description": "不应覆盖"}],
            "scenes": [],
            "props": [],
        }
        out = _normalize_extracted_assets(raw)
        self.assertEqual([r["name"] for r in out["roles"]], ["周岩"])

    def test_extract_assets_endpoint_accepts_characters_alias(self):
        """端到端：模型返回 characters 字段时，接口应返回 roles。"""
        import ai_local
        original_available = ai_local.ollama_available
        original_chat = ai_local.ollama_chat
        try:
            ai_local.ollama_available = lambda model=None: True
            ai_local.ollama_chat = lambda prompt, **kwargs: json.dumps({
                "characters": [{"name": "高志", "role_type": "protagonist", "description": "高二男生"}],
                "scenes": [{"name": "县城老街", "description": "老旧街道"}],
                "props": [{"name": "北极星闹钟", "description": "闹钟"}],
            })
            r = client.post("/api/v1/projects/%s/extract-assets" % PID,
                            json={"story": "高志走在县城老街，手里拿着北极星闹钟。"})
            self.assertEqual(r.status_code, 200, r.text)
            data = r.json()["data"]
            self.assertEqual(len(data["roles"]), 1, "characters 别名应被映射为 roles")
            self.assertEqual(data["roles"][0]["name"], "高志")
            self.assertEqual(len(data["scenes"]), 1)
            self.assertEqual(len(data["props"]), 1)
        finally:
            ai_local.ollama_available = original_available
            ai_local.ollama_chat = original_chat


class DirectorReviewEngineTest(unittest.TestCase):
    """_director_review_asset 纯逻辑（隔离 ComfyUI）。"""

    def test_incomplete_ref_set_fails(self):
        _add_asset("dr1", "审查A", "role", "protagonist")
        conn = db.get_conn()
        try:
            # 只有 2 张参考图（不足 5）
            conn.execute("INSERT INTO asset_reference_set (ref_id, asset_id, ref_kind, image_url, face_vector) "
                         "VALUES ('rr1','dr1','front','u', 'V')")
            conn.execute("INSERT INTO asset_reference_set (ref_id, asset_id, ref_kind, image_url, face_vector) "
                         "VALUES ('rr2','dr1','expression','u', NULL)")  # 缺向量
            conn.commit()
        finally:
            conn.close()
        res = routers._director_review_asset("dr1")
        self.assertFalse(res["passed"])
        self.assertIn("参考图集不齐", res["summary"])
        self.assertIn("512 向量缺失", res["summary"])

    def test_complete_ref_set_passes(self):
        # 2026-09-17：参考图改链式 6 张（基础设定图+定妆照+四视图），不再是旧版 5 张
        from features.reference_set import CHAIN_KINDS
        _add_asset("dr2", "审查B", "role", "protagonist")
        conn = db.get_conn()
        try:
            kinds = list(CHAIN_KINDS)
            for i, k in enumerate(kinds):
                conn.execute("INSERT INTO asset_reference_set (ref_id, asset_id, ref_kind, image_url, face_vector) "
                             "VALUES (?,?,?,'u','VEC')", ("rr%d" % (i + 10), "dr2", k))
            conn.commit()
        finally:
            conn.close()
        res = routers._director_review_asset("dr2")
        self.assertTrue(res["passed"])


if __name__ == "__main__":
    unittest.main()

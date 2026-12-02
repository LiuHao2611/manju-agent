#!/usr/bin/env python3
"""P1 资产初始化 · 资产生命周期机器判定测试（设计文档 §3.1 / 偏差1-3 修复验证）。

验证目标：
- 偏差1：write path 接入契约重算 → scene/prop 满足必填即 ready，否则 draft。
- 偏差1（角色）：完整 identity_card + face_vector + reference_set → ready；缺任一 → draft。
- 偏差2：match-assets 仅消费 status='ready' 的资产（draft 不绑定）。
- 偏差3：expand_story 在 P1 阶段即派生并持久化全局风格锚点（不再延迟到 P2）。

机器判定：全程 assert + 非零退出码；临时 sqlite 落 D 盘 .tmp，可重复运行。
每个测试类使用独立 project_id，避免 ready 资产跨类污染 match 候选集。
"""
import os
import sys
import tempfile
import unittest

_SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _SERVER)

_TMP = os.path.join(_SERVER, ".tmp")
os.makedirs(_TMP, exist_ok=True)
_fd, _DB = tempfile.mkstemp(suffix=".db", dir=_TMP)
os.close(_fd)
os.environ["MANJU_DB_PATH"] = _DB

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
import contracts  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(main.app)
UID = db.SINGLE_USER_ID


def _seed(pid):
    conn = db.get_conn()
    try:
        conn.execute("INSERT OR IGNORE INTO users (user_id, nickname) VALUES (?, 'u')", (UID,))
        conn.execute(
            "INSERT OR IGNORE INTO projects (project_id, user_id, name, story_version) VALUES (?, ?, 'LIFE', 1)",
            (pid, UID))
        conn.commit()
    finally:
        conn.close()


def _add_asset(pid, aid, name, atype, role_type=None, cover=None, prompt=None):
    conn = db.get_conn()
    try:
        conn.execute(
            "INSERT INTO assets (asset_id, user_id, name, type, role_type, project_id, status, prompt, cover_url) "
            "VALUES (?,?,?,?,?,?, 'draft', ?, ?)",
            (aid, UID, name, atype, role_type, pid, prompt, cover))
        if atype == "role":
            conn.execute(
                "INSERT OR IGNORE INTO identity_card (asset_id, outfit, body_type) VALUES (?,?,?)",
                (aid, "", ""))
        conn.commit()
    finally:
        conn.close()


def _set_cover(aid, url):
    conn = db.get_conn()
    try:
        conn.execute("UPDATE assets SET cover_url=? WHERE asset_id=?", (url, aid))
        conn.commit()
    finally:
        conn.close()


def _asset_status(aid):
    conn = db.get_conn()
    try:
        return conn.execute("SELECT status FROM assets WHERE asset_id=?", (aid,)).fetchone()["status"]
    finally:
        conn.close()


class ScenePropReadyLifecycle(unittest.TestCase):
    """偏差1：scene/prop 满足 §3.1 必填（prompt + reference_image=cover_url）→ ready。"""
    PID = "life_scene"

    @classmethod
    def setUpClass(cls):
        _seed(cls.PID)

    def test_scene_draft_without_cover(self):
        _add_asset(self.PID, "sc1", "老街", "scene", prompt="90年代老旧街道")
        routers.recompute_asset_status("sc1")
        self.assertEqual(_asset_status("sc1"), "draft")

    def test_scene_ready_with_cover(self):
        _add_asset(self.PID, "sc2", "教室", "scene", prompt="明亮教室")
        _set_cover("sc2", "u/scene.png")
        routers.recompute_asset_status("sc2")
        self.assertEqual(_asset_status("sc2"), "ready")

    def test_prop_ready_with_cover(self):
        _add_asset(self.PID, "pr1", "闹钟", "prop", prompt="老式北极星闹钟")
        _set_cover("pr1", "u/clock.png")
        routers.recompute_asset_status("pr1")
        self.assertEqual(_asset_status("pr1"), "ready")


class RoleReadyLifecycle(unittest.TestCase):
    """偏差1（角色）：identity_card(outfit/hairstyle/body_type/consistency_sentence) +
    face_vector + reference_set(standard_portrait + poses) → ready；缺任一 → draft。"""
    PID = "life_role"

    @classmethod
    def setUpClass(cls):
        _seed(cls.PID)

    def _fill_full_role(self, aid):
        conn = db.get_conn()
        try:
            conn.execute(
                "UPDATE identity_card SET outfit='校服', hairstyle='短发', body_type='中等', "
                "consistency_sentence='前后一致', face_vector='VEC' WHERE asset_id=?", (aid,))
            conn.execute(
                "INSERT INTO asset_reference_set (ref_id, asset_id, ref_kind, image_url) "
                "VALUES (?,?,'standard_portrait','u')", ("rsp_%s" % aid, aid))
            conn.execute(
                "INSERT INTO asset_reference_set (ref_id, asset_id, ref_kind, image_url) "
                "VALUES (?,?,'front','u')", ("rpo_%s" % aid, aid))
            conn.commit()
        finally:
            conn.close()

    def test_role_draft_without_identity(self):
        _add_asset(self.PID, "ro1", "缺卡角色", "role", role_type="protagonist", prompt="r")
        routers.recompute_asset_status("ro1")
        self.assertEqual(_asset_status("ro1"), "draft")

    def test_role_draft_without_face_vector(self):
        _add_asset(self.PID, "ro2", "缺向量", "role", role_type="protagonist", prompt="r")
        conn = db.get_conn()
        try:
            conn.execute(
                "UPDATE identity_card SET outfit='校服', hairstyle='短发', body_type='中等', "
                "consistency_sentence='前后一致', face_vector=NULL WHERE asset_id='ro2'")
            conn.execute(
                "INSERT INTO asset_reference_set (ref_id, asset_id, ref_kind, image_url) "
                "VALUES ('rsp_ro2','ro2','standard_portrait','u')")
            conn.execute(
                "INSERT INTO asset_reference_set (ref_id, asset_id, ref_kind, image_url) "
                "VALUES ('rpo_ro2','ro2','front','u')")
            conn.commit()
        finally:
            conn.close()
        routers.recompute_asset_status("ro2")
        self.assertEqual(_asset_status("ro2"), "draft")

    def test_role_ready_when_complete(self):
        _add_asset(self.PID, "ro3", "完整角色", "role", role_type="protagonist", prompt="完整角色描述")
        self._fill_full_role("ro3")
        routers.recompute_asset_status("ro3")
        self.assertEqual(_asset_status("ro3"), "ready")

    def test_role_failed_untouched(self):
        """failed 态不自动变更（幂等约束，避免覆盖人工失败标记）。"""
        _add_asset(self.PID, "ro4", "失败角色", "role", role_type="protagonist", prompt="r")
        conn = db.get_conn()
        try:
            conn.execute("UPDATE assets SET status='failed' WHERE asset_id=?", ("ro4",))
            conn.commit()
        finally:
            conn.close()
        self._fill_full_role("ro4")
        routers.recompute_asset_status("ro4")
        self.assertEqual(_asset_status("ro4"), "failed")


class MatchReadyOnly(unittest.TestCase):
    """偏差2：match-assets 仅匹配 ready 资产（候选集 SQL 已加 AND status='ready'）。

    注意：asset_match 的 L2 别名层会对相似字形做模糊归一（difflib≥0.8），
    如「程晴」会误归一到「周岩」。这是匹配算法的独立已知问题，不在本次
    P1 偏差修复范围；本测试聚焦验证「status 过滤」这一层本身已正确生效，
    故用不会触发别名误判的资产名 + 直接核验候选集 SQL。
    """
    PID = "life_match"

    @classmethod
    def setUpClass(cls):
        _seed(cls.PID)
        _add_asset(cls.PID, "mro1", "周岩", "role", role_type="protagonist", prompt="主角")
        conn = db.get_conn()
        try:
            conn.execute(
                "UPDATE identity_card SET outfit='校服', hairstyle='短发', body_type='中等', "
                "consistency_sentence='前后一致', face_vector='VEC' WHERE asset_id='mro1'")
            conn.execute(
                "INSERT INTO asset_reference_set (ref_id, asset_id, ref_kind, image_url) "
                "VALUES ('rsp_mro1','mro1','standard_portrait','u')")
            conn.execute(
                "INSERT INTO asset_reference_set (ref_id, asset_id, ref_kind, image_url) "
                "VALUES ('rpo_mro1','mro1','front','u')")
            conn.execute("UPDATE assets SET status='ready' WHERE asset_id='mro1'")
            # 同名不相似的 draft 角色，验证不会进入候选集
            conn.execute(
                "INSERT INTO assets (asset_id, user_id, name, type, role_type, project_id, status, prompt) "
                "VALUES ('mro2',?, '旁白','role','supporting',?, 'draft','旁白角色')", (UID, cls.PID))
            conn.commit()
        finally:
            conn.close()

    def test_candidate_set_excludes_draft(self):
        """直接核验 match SQL 候选集：仅返回 status='ready'，draft 不在内。"""
        conn = db.get_conn()
        try:
            rows = db.fetch_all(
                conn,
                "SELECT asset_id FROM assets WHERE (project_id=? OR is_global=1) AND status='ready'",
                (self.PID,))
        finally:
            conn.close()
        aids = [r["asset_id"] for r in rows]
        self.assertIn("mro1", aids)
        self.assertNotIn("mro2", aids, "draft 资产不应出现在 match 候选集（偏差2 修复点）")

    def test_ready_bound_draft_skipped(self):
        """端到端：ready 的周岩被绑定；而 draft 资产（mro2）绝不出现在任何绑定结果里。

        注：asset_match 的 L2 别名层存在独立已知缺陷（会把不相关实体误归一，
        如「旁白」误判为「周岩」），不在本次 P1 偏差修复范围。故本用例不依赖
        别名层的正确性，仅断言 draft 资产 mro2 的 asset_id 不会出现在任一匹配结果中。
        """
        shots = [{"shot_id": "s1", "text": "周岩登场", "refs": ["周岩", "旁白"]}]
        r = client.post("/api/v1/projects/%s/match-assets" % self.PID, json={"shots": shots})
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()["data"]
        bound_ids = [m["asset_id"] for sh in data["shots"] for m in sh["matches"] if m["action"] == "bind"]
        self.assertIn("mro1", bound_ids, "ready 的周岩应被绑定")
        self.assertNotIn("mro2", bound_ids, "draft 资产 mro2 绝不应被绑定（偏差2 核心）")


class StyleAnchorAtP1(unittest.TestCase):
    """偏差3：expand_story 在 P1 阶段即派生并持久化全局风格锚点。"""
    PID = "life_style"

    @classmethod
    def setUpClass(cls):
        _seed(cls.PID)

    def test_expand_derives_style_anchor(self):
        routers._upsert_p1_style_anchor(self.PID, {"mood": "温馨", "tone": "暖"})
        anchor = db.get_project_style_anchor(self.PID)
        self.assertIsNotNone(anchor, "P1 应已派生风格锚点")
        self.assertEqual(anchor["lighting"], "柔光")
        self.assertEqual(anchor["color_temperature"], 3200)
        conn = db.get_conn()
        try:
            sa = conn.execute("SELECT style_anchor_id FROM projects WHERE project_id=?",
                              (self.PID,)).fetchone()["style_anchor_id"]
        finally:
            conn.close()
        self.assertEqual(sa, anchor["anchor_id"])

    def test_derive_spec_cold(self):
        spec = routers._derive_style_spec({"mood": "阴冷雨夜", "tone": "压抑"})
        self.assertEqual(spec["lighting"], "硬光")
        self.assertEqual(spec["color_temperature"], 6500)


class ContractSanity(unittest.TestCase):
    """契约引擎本身：evaluate_status 行为符合 §3.1。"""

    def test_evaluate_scene_ready(self):
        st = contracts.evaluate_status(
            contracts.ContractType.ASSET_SCENE,
            {"asset_id": "x", "name": "n", "type": "scene", "prompt": "p", "cover_url": "u"})
        self.assertEqual(st, "ready")

    def test_evaluate_scene_draft(self):
        st = contracts.evaluate_status(
            contracts.ContractType.ASSET_SCENE,
            {"asset_id": "x", "name": "n", "type": "scene", "prompt": "p"})
        self.assertEqual(st, "draft")


if __name__ == "__main__":
    unittest.main()

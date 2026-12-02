#!/usr/bin/env python3
"""分镜资产引用解析（@[资产名] → asset_id）· 机器判定单测。

编译版 _reconcile_segment_refs（_vendor/routers_compiled.py:974）有三处缺陷，
导致分镜里写的 @[周岩] 之类提及永远解析不出资产、shots.asset_refs 恒为 []，
worker 生成时取不到资产 → 表现为「生成的视频与上传的资产无关」：
  1) `if text: return found` —— 有文本时直接返回空集（应为 not text）
  2) `if aid: continue`      —— 命中资产反而跳过（应为 not aid）
  3) `for r in []:`          —— 遍历空列表，前端已解析好的 asset_refs 被整体丢弃

本用例锁定 routers.py 的修正版：能解析提及、保留前端结构化引用、去重并遵守 BR-009。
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
os.environ["MANJU_DB_PATH"] = _DB  # 必须在 import db 之前

import db  # noqa: E402

db.DB_PATH = _DB
db.init_db()

import json  # noqa: E402

import routers  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402

client = TestClient(main.app)


class TestReconcileSegmentRefs(unittest.TestCase):
    def setUp(self):
        self.name_to_id = {"周岩": "asset-zy", "程晴": "asset-cq", "教室": "asset-js"}

    def test_bracket_mention_is_resolved(self):
        """@[资产名] 必须解析出 asset_id（编译版此处逻辑反了，永远解析不出）。"""
        shots = [{"description": "@[周岩]紧绷的下半张脸，以及怀里@[程晴]苍白的额头"}]
        seg = routers._reconcile_segment_refs(shots, self.name_to_id)
        self.assertIn("asset-zy", seg)
        self.assertIn("asset-cq", seg)
        self.assertEqual(
            [r["asset_id"] for r in shots[0]["asset_refs"]], ["asset-zy", "asset-cq"]
        )

    def test_loose_at_mention_is_resolved(self):
        """松散写法 @资产名 也应解析（需分隔符界定边界）。

        注意：正则字符集含中文，无分隔符时（如「@教室里很安静」）会贪婪吞掉后续文字
        而匹配不到资产名 —— 这是该正则的固有局限（前端 syncMentionRefs 同款，
        主用法是拖入/胶囊插入的 @[名称]，不受影响）。
        """
        shots = [{"voiceover": "@周岩 站在 @教室 里"}]
        seg = routers._reconcile_segment_refs(shots, self.name_to_id)
        self.assertEqual(sorted(seg), sorted(["asset-zy", "asset-js"]))

    def test_unknown_name_produces_nothing(self):
        """未知名称不得产生引用（编译版反过来，会把 None 加进集合）。"""
        shots = [{"description": "@[查无此人]在说话"}]
        seg = routers._reconcile_segment_refs(shots, self.name_to_id)
        self.assertEqual(seg, [])
        self.assertEqual(shots[0]["asset_refs"], [])

    def test_frontend_asset_refs_are_preserved(self):
        """前端已解析好的结构化 asset_refs 必须保留（编译版 `for r in []:` 丢弃了）。"""
        shots = [{
            "description": "没有提及任何资产",
            "asset_refs": [{"asset_id": "asset-manual", "asset_type": "scene", "stage_id": "st-1"}],
        }]
        seg = routers._reconcile_segment_refs(shots, self.name_to_id)
        self.assertEqual(seg, ["asset-manual"])

    def test_dedup_across_mentions(self):
        """同一资产多次提及只算一次。"""
        shots = [{"description": " ".join(["@[周岩]"] * 5)}]
        seg = routers._reconcile_segment_refs(shots, self.name_to_id)
        self.assertEqual(seg, ["asset-zy"])

    def test_capped_at_nine(self):
        """超过 9 个不同引用时截断（BR-009）。"""
        names = {("角色%d" % i): ("asset-%d" % i) for i in range(12)}
        shots = [{"description": " ".join("@[角色%d]" % i for i in range(12))}]
        seg = routers._reconcile_segment_refs(shots, names)
        self.assertEqual(len(seg), 9)


class TestPutShotsPrefersProjectAsset(unittest.TestCase):
    """put_shots 解析 @提及时，本项目资产必须优先于全局同名资产。

    编译版用 `WHERE project_id=? OR is_global=1` + setdefault，同名时谁先遍历到算谁，
    全局 mock 资产（如 'char1'）常抢占名称，导致 @[周岩] 绑到没图的 mock 上。
    """

    def setUp(self):
        conn = db.get_conn()
        try:
            conn.execute(
                "INSERT INTO projects (project_id, user_id, name) VALUES (?,?,?)",
                ("proj-test", db.SINGLE_USER_ID, "t"))
            conn.execute(
                'INSERT INTO segments (segment_id, project_id, "index", duration) '
                "VALUES (?,?,?,?)", ("seg-test", "proj-test", 1, 8))
            # 同名资产：一个全局 mock，一个属于本项目
            conn.execute(
                "INSERT INTO assets (asset_id, user_id, project_id, is_global, type, name) "
                "VALUES (?,?,?,?,?,?)",
                ("global-x", db.SINGLE_USER_ID, None, 1, "role", "测试角色"))
            conn.execute(
                "INSERT INTO assets (asset_id, user_id, project_id, is_global, type, name) "
                "VALUES (?,?,?,?,?,?)",
                ("proj-y", db.SINGLE_USER_ID, "proj-test", 0, "role", "测试角色"))
            conn.commit()
        finally:
            conn.close()

    def tearDown(self):
        conn = db.get_conn()
        try:
            conn.execute("DELETE FROM shots WHERE segment_id='seg-test'")
            conn.execute("DELETE FROM segment_asset_refs WHERE segment_id='seg-test'")
            conn.execute("DELETE FROM assets WHERE asset_id IN ('global-x','proj-y')")
            conn.execute("DELETE FROM segments WHERE segment_id='seg-test'")
            conn.execute("DELETE FROM projects WHERE project_id='proj-test'")
            conn.commit()
        finally:
            conn.close()

    def _put(self, description):
        return client.put(
            "/api/v1/projects/proj-test/segments/seg-test/shots",
            json={"shots": [{"index": 1, "duration": 8, "description": description}]},
        )

    def test_project_asset_wins(self):
        r = self._put("@[测试角色]在说话")
        self.assertEqual(r.status_code, 200, r.text[:200])
        refs = r.json()["data"]["shots"][0]["asset_refs"]
        if isinstance(refs, str):
            refs = json.loads(refs)
        self.assertEqual(refs[0]["asset_id"], "proj-y",
                         "同名时应命中本项目资产，而非全局 mock")

    def test_unique_name_still_resolves(self):
        """不同名时不受影响，仍按名称解析。"""
        r = self._put("@[测试角色]和旁白")
        self.assertEqual(r.status_code, 200, r.text[:200])
        refs = r.json()["data"]["shots"][0]["asset_refs"]
        if isinstance(refs, str):
            refs = json.loads(refs)
        self.assertEqual([x["asset_id"] for x in refs], ["proj-y"])


if __name__ == "__main__":
    unittest.main()

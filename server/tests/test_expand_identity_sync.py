#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""扩写后自动同步角色身份卡 · 机器判定单测（2026-08-19 遗留增量功能）。

链路：
  ① 扩写 prompt 要求 LLM 顺带产出 identity_card_draft（ai_local._expand_story_prompt，
     普通叙事 + 分镜脚本两分支）
  ② 归一化保留 draft（ai_local._normalize_expanded_story，全空不带 key）
  ③ 扩写落库后自动同步（routers.expand_story_endpoint → features.sync_identity_cards_from_expansion）
  ④ 同步规则：仅填空卡（已有任一字段 → skipped: already_filled，绝不覆盖）、
     名字无匹配 / draft 全空跳过、幂等
  ⑤ 响应透出 identity_sync；assets 四列镜像同步（save_identity_card 复用，不造轮子）

验证方式：临时 sqlite + FastAPI TestClient + mock ai_local.expand_story（不依赖真实 LLM）。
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
PID = "test_proj_expand_sync"
UID = db.SINGLE_USER_ID


def _seed_project():
    conn = db.get_conn()
    try:
        conn.execute("INSERT OR IGNORE INTO users (user_id, nickname) VALUES (?, 'u')", (UID,))
        conn.execute(
            "INSERT OR IGNORE INTO projects (project_id, user_id, name, story_version) "
            "VALUES (?, ?, 'ExpandSync', 1)",
            (PID, UID))
        conn.commit()
    finally:
        conn.close()


def _add_asset(aid, name, atype, outfit="", hairstyle="", body_type=""):
    conn = db.get_conn()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO assets "
            "(asset_id, user_id, name, type, role_type, project_id, status, "
            " outfit, hairstyle, body_type) "
            "VALUES (?, ?, ?, ?, ?, ?, 'draft', ?, ?, ?)",
            (aid, UID, name, atype,
             "protagonist" if atype == "role" else None,
             PID, outfit, hairstyle, body_type))
        conn.commit()
    finally:
        conn.close()
    if atype == "role" and any((outfit, hairstyle, body_type)):
        # 有值的卡需同步写独立 identity_card 表（get_identity_card 优先读它）
        conn = db.get_conn()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO identity_card "
                "(asset_id, outfit, hairstyle, body_type) VALUES (?, ?, ?, ?)",
                (aid, outfit, hairstyle, body_type))
            conn.commit()
        finally:
            conn.close()


_DETAILED = {
    "setting": {
        "characters": [
            {"name": "周岩", "role": "主角", "desc": "高中生",
             "identity_card_draft": {"outfit": "蓝白校服", "hairstyle": "短发", "body_type": "偏瘦高个"}},
            {"name": "程晴", "role": "主角", "desc": "同班同学",
             "identity_card_draft": {"outfit": "校服胸口暗红", "hairstyle": "及肩发", "body_type": "娇小"}},
            {"name": "无卡路人", "role": "NPC", "desc": "无身份草稿"},
            {"name": "不存在角色", "role": "配角", "desc": "项目里没有该资产",
             "identity_card_draft": {"outfit": "风衣"}},
        ],
        "scenes": [{"name": "教室", "desc": "主场景"}],
        "tone": "悬疑", "theme": "循环", "conflict": "宿命",
    },
    "scenes": [{"title": "第1场", "summary": "开端", "characters": ["周岩"], "location": "教室", "beat": "钩子"}],
}


# ---------------------------------------------------------------------------
# ① prompt 两分支要求产出身份卡草稿
# ---------------------------------------------------------------------------
class PromptTest(unittest.TestCase):
    def test_base_prompt_contains_identity_draft(self):
        p = ai_local._expand_story_prompt("张三和李四在咖啡馆相遇。张三说：我们走吧。")
        self.assertIn("identity_card_draft", p)
        self.assertIn("outfit", p)
        self.assertIn("hairstyle", p)
        self.assertIn("body_type", p)

    def test_storyboard_prompt_contains_identity_draft(self):
        sb = ("【镜头1】特写 | 3秒\n场景描述：周岩坐起。\n动作/台词：周岩：「第几回了……」\n"
              "摄影指导：固定近景\n音效/配乐：低频呼吸\n情绪标记：疲惫\n")
        self.assertTrue(ai_local._looks_like_storyboard(sb))
        p = ai_local._expand_story_prompt(sb)
        self.assertIn("identity_card_draft", p)
        self.assertIn("outfit", p)
        self.assertIn("hairstyle", p)
        self.assertIn("body_type", p)


# ---------------------------------------------------------------------------
# ② 归一化保留 draft
# ---------------------------------------------------------------------------
class NormalizeTest(unittest.TestCase):
    def test_normalize_keeps_nonempty_draft(self):
        out = ai_local._normalize_expanded_story({
            "setting": {"characters": [
                {"name": "周岩", "role": "主角", "desc": "d",
                 "identity_card_draft": {"outfit": "校服", "hairstyle": "  ", "body_type": None}}]},
            "scenes": [{"title": "t", "summary": "s"}]})
        c = out["setting"]["characters"][0]
        self.assertEqual(c["identity_card_draft"], {"outfit": "校服", "hairstyle": "", "body_type": ""})

    def test_normalize_drops_empty_draft(self):
        out = ai_local._normalize_expanded_story({
            "setting": {"characters": [
                {"name": "周岩", "role": "主角", "desc": "d",
                 "identity_card_draft": {"outfit": "  ", "hairstyle": "", "body_type": None}}]},
            "scenes": [{"title": "t", "summary": "s"}]})
        self.assertNotIn("identity_card_draft", out["setting"]["characters"][0])

    def test_normalize_draft_not_dict_ignored(self):
        out = ai_local._normalize_expanded_story({
            "setting": {"characters": [
                {"name": "周岩", "role": "主角", "desc": "d", "identity_card_draft": "校服"}]},
            "scenes": [{"title": "t", "summary": "s"}]})
        self.assertNotIn("identity_card_draft", out["setting"]["characters"][0])


# ---------------------------------------------------------------------------
# ③④ 同步函数规则（仅填空卡 / 不覆盖 / 幂等 / 类型过滤）
# ---------------------------------------------------------------------------
class SyncRuleTest(unittest.TestCase):
    def setUp(self):
        _seed_project()
        conn = db.get_conn()
        try:
            conn.execute("DELETE FROM assets WHERE project_id=?", (PID,))
            conn.execute("DELETE FROM identity_card WHERE asset_id LIKE 'exp_sync_%'")
            conn.commit()
        finally:
            conn.close()
        # 周岩空卡 / 程晴已填卡 / 同名场景资产（验证 type='role' 过滤）
        _add_asset("exp_sync_zhou", "周岩", "role")
        _add_asset("exp_sync_cheng", "程晴", "role", outfit="旧描述", hairstyle="旧发型")
        _add_asset("exp_sync_scene", "周岩", "scene")

    def _card(self, aid):
        conn = db.get_conn()
        try:
            return features.get_identity_card(conn, aid)
        finally:
            conn.close()

    def test_sync_fills_empty_card_only(self):
        conn = db.get_conn()
        try:
            out = features.sync_identity_cards_from_expansion(conn, PID, _DETAILED)
        finally:
            conn.close()
        names = {s["name"] for s in out["synced"]}
        self.assertEqual(names, {"周岩"})  # 程晴已填卡 → 不覆盖；无卡路人/不存在角色 → 跳过
        card = self._card("exp_sync_zhou")
        self.assertEqual(card["outfit"], "蓝白校服")
        self.assertEqual(card["hairstyle"], "短发")
        self.assertEqual(card["body_type"], "偏瘦高个")
        # 程晴已有数据不被覆盖
        cheng = self._card("exp_sync_cheng")
        self.assertEqual(cheng["outfit"], "旧描述")
        self.assertEqual(cheng["hairstyle"], "旧发型")
        # skipped 里诚实记录 already_filled
        self.assertTrue(any(s["reason"] == "already_filled" and s["name"] == "程晴"
                            for s in out["skipped"]))
        # assets 四列镜像同步（save_identity_card 复用）
        conn = db.get_conn()
        try:
            row = conn.execute(
                "SELECT outfit, hairstyle, body_type FROM assets WHERE asset_id=?",
                ("exp_sync_zhou",)).fetchone()
        finally:
            conn.close()
        self.assertEqual(row["outfit"], "蓝白校服")
        self.assertEqual(row["hairstyle"], "短发")

    def test_sync_idempotent(self):
        conn = db.get_conn()
        try:
            features.sync_identity_cards_from_expansion(conn, PID, _DETAILED)
            out2 = features.sync_identity_cards_from_expansion(conn, PID, _DETAILED)
        finally:
            conn.close()
        self.assertEqual(out2["synced"], [])  # 第二次无新写入
        self.assertTrue(all(s["reason"] == "already_filled" for s in out2["skipped"]))

    def test_sync_empty_characters_noop(self):
        conn = db.get_conn()
        try:
            out = features.sync_identity_cards_from_expansion(
                conn, PID, {"setting": {"characters": []}, "scenes": []})
        finally:
            conn.close()
        self.assertEqual(out, {"synced": [], "skipped": []})


# ---------------------------------------------------------------------------
# ⑤ 端到端：POST /story/expand（mock LLM）→ 落库 + 自动同步 + 响应透出
# ---------------------------------------------------------------------------
class ExpandEndpointTest(unittest.TestCase):
    def setUp(self):
        _seed_project()
        conn = db.get_conn()
        try:
            conn.execute("DELETE FROM assets WHERE project_id=?", (PID,))
            conn.execute("DELETE FROM identity_card WHERE asset_id LIKE 'exp_sync_%'")
            conn.commit()
        finally:
            conn.close()
        _add_asset("exp_sync_zhou", "周岩", "role")
        _add_asset("exp_sync_cheng", "程晴", "role", outfit="旧描述")

    def test_expand_endpoint_syncs_identity_cards(self):
        def _fake_expand(story, model_config=None, emitter=None):
            if emitter is not None:
                emitter.start()
                emitter.done(result="detailed_story")
            return {"detailed_story": _DETAILED, "meta": {"model": "mock"}, "trace_id": "t"}

        with mock.patch("ai_local.expand_story", _fake_expand):
            r = client.post("/api/v1/projects/%s/story/expand" % PID,
                            json={"story": "周岩：「别走……」"})
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json().get("data", {})
        # 响应透出 identity_sync
        isync = data.get("identity_sync") or {}
        self.assertEqual({s["name"] for s in isync.get("synced", [])}, {"周岩"})
        self.assertIsNone(isync.get("error"))
        # detailed_story 落库且保留 draft
        conn = db.get_conn()
        try:
            row = conn.execute(
                "SELECT detailed_story FROM projects WHERE project_id=?", (PID,)).fetchone()
        finally:
            conn.close()
        import json as _json
        saved = _json.loads(row["detailed_story"])
        zhou = [c for c in saved["setting"]["characters"] if c["name"] == "周岩"][0]
        self.assertEqual(zhou["identity_card_draft"]["outfit"], "蓝白校服")
        # DB 身份卡已被同步填充（周岩）/ 未被覆盖（程晴）
        conn = db.get_conn()
        try:
            z = features.get_identity_card(conn, "exp_sync_zhou")
            c = features.get_identity_card(conn, "exp_sync_cheng")
        finally:
            conn.close()
        self.assertEqual(z["outfit"], "蓝白校服")
        self.assertEqual(c["outfit"], "旧描述")

    def test_expand_endpoint_sync_failure_does_not_block(self):
        def _fake_expand(story, model_config=None, emitter=None):
            if emitter is not None:
                emitter.start()
                emitter.done(result="detailed_story")
            return {"detailed_story": _DETAILED, "meta": {"model": "mock"}, "trace_id": "t"}

        def _boom(conn, project_id, detailed):
            raise RuntimeError("同步器炸了")

        with mock.patch("ai_local.expand_story", _fake_expand), \
             mock.patch("features.sync_identity_cards_from_expansion", _boom):
            r = client.post("/api/v1/projects/%s/story/expand" % PID,
                            json={"story": "周岩：「别走……」"})
        # 扩写主流程不受影响（detailed_story 已落库），但错误诚实透出
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json().get("data", {})
        self.assertEqual(data["identity_sync"]["error"], "同步器炸了")


if __name__ == "__main__":
    unittest.main(verbosity=2)

# -*- coding: utf-8 -*-
"""验收：角色参考图「链式生成」（基础设定图 → 定妆照 → 四视图）+ 本地拼接总览图。

机器判定：assert + pytest 非零退出码；全程 mock 掉在线模型调用，**零额度**。
真实出图冒烟另见 tests/verify_reference_chain_online.mjs（需用户确认后跑，会消耗额度）。

覆盖：
  ① 类型契约：CHAIN_KINDS 顺序 = 生成顺序；四视图属于图生图；旧类型仍在白名单（存量兼容）
  ② 提示词契约：图生图段含身份锁、四视图强制纯白背景；基础设定图是文生图（不含身份锁）
  ③ _local_image_to_data_url：data URL 格式正确 / 文件缺失或超限诚实抛错
  ④ generate_reference_chain：严格串行 + init_image 传递正确
     （基础图=None、定妆照←基础图、四视图←定妆照，四视图之间不串联）
  ⑤ 图生图段缺参考图 → 抛错，绝不静默退化成文生图（防变脸）
  ⑥ 引擎非在线 → 诚实拒绝（本地 ComfyUI 无 I2I 工作流会把 init_image 丢掉）
  ⑦ build_overview_image：本地 Pillow 拼接 16:9 + 落库 overview（不调用模型）
  ⑧ _store_reference 拒绝未知 ref_kind（DB 已解除 CHECK，校验改在代码层）
"""
import os
import sys
import sqlite3
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # server/

import features
from features import reference_set as rs

_SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_TMP = os.path.join(_SERVER, ".tmp")
os.makedirs(_TMP, exist_ok=True)

_ORIG_REF_OUT = rs.REF_OUT
_ORIG_GET_CONN = rs.get_conn


def _png(path, w=64, h=96, color=(200, 60, 60)):
    """造一张真实存在的 png（供 resolve_ref_local_path / 拼图使用）。"""
    from PIL import Image
    Image.new("RGB", (w, h), color).save(path, "PNG")
    return path


def _connect(path):
    """每次新建连接（生产 db.get_conn 亦如此；避免 mock 返回同一连接被 close 后复用）。"""
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    return c


def _make_conn():
    fd, path = tempfile.mkstemp(suffix=".db", dir=_TMP)
    os.close(fd)
    conn = _connect(path)
    # 与 db.py 迁移后的正式 schema 一致：ref_kind 无 CHECK 枚举
    conn.execute(
        "CREATE TABLE asset_reference_set ("
        " ref_id TEXT PRIMARY KEY, asset_id TEXT NOT NULL,"
        " ref_kind TEXT NOT NULL, image_url TEXT, face_vector TEXT, created_at TEXT)")
    conn.execute(
        "CREATE TABLE standard_portrait ("
        " asset_id TEXT PRIMARY KEY, image_path TEXT, created_at TEXT)")
    # get_identity_card 读的是 assets 上的身份列（见 identity_card.py:96），必须齐全
    conn.execute(
        "CREATE TABLE assets (asset_id TEXT PRIMARY KEY, user_id TEXT, project_id TEXT,"
        " name TEXT, type TEXT, role_type TEXT, description TEXT, prompt TEXT,"
        " consistency_sentence TEXT, cover_url TEXT, status TEXT, updated_at TEXT,"
        " outfit TEXT, hairstyle TEXT, body_type TEXT)")
    conn.execute(
        "CREATE TABLE identity_card (asset_id TEXT PRIMARY KEY, outfit TEXT, hairstyle TEXT,"
        " body_type TEXT, consistency_sentence TEXT, age TEXT, gender TEXT, face_features TEXT)")
    # get_identity_card 会顺带读主阶段向量（identity_card.py:_primary_stage_face_vector）
    conn.execute(
        "CREATE TABLE asset_stages (stage_id TEXT PRIMARY KEY, asset_id TEXT,"
        " face_vector TEXT, selected INTEGER)")
    conn.commit()
    return conn, path


class _Base(unittest.TestCase):
    def setUp(self):
        self.conn, self.db_path = _make_conn()
        self.tmpdir = tempfile.mkdtemp(dir=_TMP)
        rs.REF_OUT = self.tmpdir                          # 落盘隔离，不污染真实 outputs
        rs.get_conn = lambda: _connect(self.db_path)      # 库隔离，不写真实 _work_snapshot.db
        self.asset = "A-CHAIN-1"
        self.conn.execute(
            "INSERT INTO assets (asset_id, name, type, description, project_id,"
            " outfit, hairstyle, body_type) VALUES (?,?,?,?,?,?,?,?)",
            (self.asset, "周岩", "role", "17 岁男高中生，额角有浅疤，眼神疲惫",
             "P-1", "蓝白校服", "黑色短发", "清瘦"))
        self.conn.execute(
            "INSERT INTO identity_card (asset_id, outfit, hairstyle, body_type, age, gender)"
            " VALUES (?,?,?,?,?,?)",
            (self.asset, "蓝白校服", "黑色短发", "清瘦", "17", "男"))
        self.conn.commit()

    def tearDown(self):
        rs.REF_OUT = _ORIG_REF_OUT
        rs.get_conn = _ORIG_GET_CONN
        try:
            self.conn.close()
        except Exception:
            pass


class KindContractTest(unittest.TestCase):
    """① 类型契约。"""

    def test_chain_order_is_generation_order(self):
        self.assertEqual(
            rs.CHAIN_KINDS,
            ["standard_portrait", "styling", "front_half", "front_full", "side_full", "back_full"],
            "CHAIN_KINDS 必须等于生成顺序（基础设定图→定妆照→四视图）")

    def test_views_are_i2i(self):
        for k in rs.VIEW_KINDS:
            self.assertIn(k, rs.I2I_KINDS, "四视图必须是图生图段")
        self.assertIn("styling", rs.I2I_KINDS)
        self.assertNotIn("standard_portrait", rs.I2I_KINDS, "基础设定图是文生图，不需要参考图")

    def test_legacy_kinds_still_writable(self):
        for k in ("front", "three_quarter", "expression", "full_body"):
            self.assertIn(k, rs.REF_KINDS, "旧类型存量可查/可重生成，必须留在白名单")
        self.assertIn("overview", rs.REF_KINDS)
        self.assertEqual(rs.SET_KINDS, rs.VIEW_KINDS, "兼容旧调用方：参考图集=四视图")


class PromptContractTest(_Base):
    """② 提示词契约（身份锁 / 纯白背景）。"""

    def test_i2i_prompts_carry_identity_lock(self):
        for k in rs.I2I_KINDS:
            p = rs._build_prompt(self.asset, k)
            self.assertIn("based on the given reference image", p,
                          "%s 必须显式声明以参考图为本（身份锁）" % k)
            self.assertIn("100% identical to the reference image", p,
                          "%s 必须写死「脸/发型/身材不能改」" % k)

    def test_view_prompts_force_plain_white_background(self):
        for k in rs.VIEW_KINDS:
            p = rs._build_prompt(self.asset, k)
            self.assertIn("plain pure white background", p,
                          "四视图背景必须统一纯白：%s" % k)

    def test_base_prompt_is_t2i(self):
        p = rs._build_prompt(self.asset, "standard_portrait")
        self.assertNotIn("based on the given reference image", p,
                         "基础设定图是文生图，不应带图生图身份锁前缀")
        self.assertIn("周岩", p)
        self.assertIn("蓝白校服", p, "身份卡服装必须逐字进提示词")


class DataUrlTest(_Base):
    """③ 本地图 → data URL（在线平台访问不到本地文件，必须内嵌）。"""

    def test_data_url_format(self):
        p = _png(os.path.join(self.tmpdir, "src.png"))
        url = rs._local_image_to_data_url(p)
        self.assertTrue(url.startswith("data:image/png;base64,"),
                        "必须是官方要求的 data:image/<fmt>;base64,<b64> 格式")
        import base64
        raw = base64.b64decode(url.split(",", 1)[1])
        self.assertEqual(len(raw), os.path.getsize(p), "base64 解码回原图字节数应一致")

    def test_missing_file_raises(self):
        with self.assertRaises(RuntimeError):
            rs._local_image_to_data_url(os.path.join(self.tmpdir, "nope.png"))


class ChainOrderTest(_Base):
    """④ 串行顺序与 init_image 传递（核心：后一段以前一段产物为参考）。"""

    def test_chain_is_serial_and_passes_upstream(self):
        calls = []

        def _fake(asset_id, ref_kind, anchor=None, timeout=None, return_prompt=False,
                  img_cfg=None, emitter=None, init_image=None, step_index=0):
            calls.append({"kind": ref_kind, "init": init_image, "step": step_index})
            fname = "ref-%s-%s.png" % (asset_id, ref_kind)
            _png(os.path.join(self.tmpdir, fname))
            return ("REF-" + ref_kind, "/file?name=" + fname, True,
                    {"engine": "online"}, "prompt-of-" + ref_kind)

        with mock.patch.object(rs, "_generate_one_online", _fake):
            out = rs.generate_reference_chain(self.asset, engine="online", return_prompt=True)

        self.assertEqual([c["kind"] for c in calls], rs.CHAIN_KINDS,
                         "必须严格按链式顺序串行生成")
        self.assertEqual([c["step"] for c in calls], list(range(len(rs.CHAIN_KINDS))),
                         "步骤序号必须递增（前台步骤级进度）")
        # 基础设定图：文生图，无参考图
        self.assertIsNone(calls[0]["init"], "基础设定图是文生图，不应有参考图")
        # 定妆照 ← 基础设定图
        base_local = os.path.join(self.tmpdir, "ref-%s-standard_portrait.png" % self.asset)
        self.assertEqual(calls[1]["init"], base_local, "定妆照必须以基础设定图为参考")
        # 四视图 ← 定妆照（不是上一个视图，避免误差累积）
        styling_local = os.path.join(self.tmpdir, "ref-%s-styling.png" % self.asset)
        for c in calls[2:]:
            self.assertEqual(c["init"], styling_local,
                             "四视图一律以定妆照为参考，不可串联上一张视图（防误差累积）")
        self.assertEqual(len(out["items"]), len(rs.CHAIN_KINDS))
        self.assertEqual(out["failed"], [])
        self.assertIn("front_half", out["prompts"])

    def test_missing_upstream_fails_loudly_not_silently(self):
        """基础设定图没落盘 → 定妆照拿不到参考图 → 必须整链失败，不许静默退化成文生图。"""

        def _fake(asset_id, ref_kind, anchor=None, timeout=None, return_prompt=False,
                  img_cfg=None, emitter=None, init_image=None, step_index=0):
            # 故意返回不存在的图（模拟产物未落盘）
            return ("REF-x", "/file?name=not-exist-%s.png" % ref_kind, True,
                    {"engine": "online"}, "p")

        with mock.patch.object(rs, "_generate_one_online", _fake):
            with self.assertRaises(RuntimeError) as ctx:
                rs.generate_reference_chain(self.asset, engine="online")
        msg = str(ctx.exception)
        self.assertIn("定妆照", msg, "失败必须点名是哪一段：%s" % msg)
        self.assertIn("缺少图生图参考图", msg,
                      "必须说明缺的是图生图参考图（不许静默退化成文生图重新脑补）")


class GuardTest(_Base):
    """⑤⑥ 守卫：缺参考图 / 引擎不支持，都诚实拒绝。"""

    def test_i2i_without_init_image_raises(self):
        # 不 mock 在线调用：守卫必须在发起请求前拦截，故本用例零额度
        with self.assertRaises(RuntimeError) as ctx:
            rs._generate_one_online(self.asset, "front_half")
        self.assertIn("图生图阶段", str(ctx.exception))

    def test_local_engine_rejected(self):
        with self.assertRaises(RuntimeError) as ctx:
            rs.generate_reference_chain(self.asset, engine="local")
        self.assertIn("在线模型", str(ctx.exception),
                      "本地 ComfyUI 无 I2I 工作流会让 init_image 被丢弃，必须拒绝")


class StoreGuardTest(_Base):
    """⑧ 写入校验：DB 解除 CHECK 后，合法性由代码层把关。"""

    def test_unknown_kind_rejected(self):
        with self.assertRaises(ValueError):
            rs._store_reference(self.conn, self.asset, "not_a_kind", "/file?name=x.png", None)

    def test_new_kinds_accepted(self):
        for k in rs.CHAIN_KINDS + ["overview"]:
            ref_id = rs._store_reference(self.conn, self.asset, k, "/file?name=%s.png" % k, None)
            self.assertTrue(ref_id)


class OverviewTest(_Base):
    """⑦ 本地拼接总览图（Pillow，不调用模型）。"""

    def test_build_overview_is_16x9_and_persisted(self):
        for i, k in enumerate(rs.VIEW_KINDS):
            rs._store_reference(self.conn, self.asset, k,
                                "/file?name=ref-%s-%s.png" % (self.asset, k), None)
            _png(os.path.join(self.tmpdir, "ref-%s-%s.png" % (self.asset, k)),
                 w=120 + i * 10, h=200, color=(30 * i, 80, 160))
        rs._store_reference(self.conn, self.asset, "styling",
                            "/file?name=ref-%s-styling.png" % (self.asset), None)
        _png(os.path.join(self.tmpdir, "ref-%s-styling.png" % (self.asset)),
             w=150, h=230, color=(200, 120, 40))
        # _store_reference 不 commit（由调用方负责），build_overview_image 走独立连接读取
        self.conn.commit()

        url = rs.build_overview_image(self.asset)
        self.assertTrue(url.startswith("/file?name="), "总览图必须落到可服务路径")
        fname = "ref-%s-%s.png" % (self.asset, rs.OVERVIEW_KIND)
        local = os.path.join(self.tmpdir, fname)
        self.assertTrue(os.path.isfile(local), "总览图文件必须落盘")

        from PIL import Image
        with Image.open(local) as im:
            self.assertEqual(im.size, (1920, 1080), "总览图必须是 16:9")
        row = self.conn.execute(
            "SELECT ref_kind, image_url FROM asset_reference_set WHERE asset_id=? AND ref_kind=?",
            (self.asset, rs.OVERVIEW_KIND)).fetchone()
        self.assertIsNotNone(row, "总览图必须落库为 ref_kind=overview")

    def test_build_overview_without_images_raises(self):
        with self.assertRaises(RuntimeError):
            rs.build_overview_image(self.asset)


if __name__ == "__main__":
    import pytest as _pytest
    raise SystemExit(_pytest.main([__file__, "-v"]))

#!/usr/bin/env python3
"""片段「重新生成」端点 · 机器判定单测。

编译版（_vendor/routers_compiled.py:1126）的 regenerate_segment 有三处致命问题，
导致前端点「重新生成」必然失败：
  1) `if pre_auth_id:` 条件写反 → 传了 pre_auth_id 反而报「pre_auth_id 必填」(400)；
  2) 末尾 `except:` 无对应 try + 裸 `raise` → 即便走到成功分支也抛空异常；
  3) `conn.close()` 不可达，异常路径还会漏退预授权（违反 CLOSE-04）。

本用例锁定 routers.py 的覆盖版：只有「缺失」pre_auth_id 才拒绝，
传了就必须进入后续流程（而不是被当成缺失）。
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

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402

client = TestClient(main.app)

_PATH = "/api/v1/projects/p_x/segments/s_x/regenerate"


class TestRegeneratePreAuthId(unittest.TestCase):
    """pre_auth_id 校验方向：缺失才拒绝，不能「传了反而报错」。"""

    def test_missing_pre_auth_id_is_rejected(self):
        r = client.post(_PATH, json={"params": {}})
        body = r.json()
        self.assertEqual(r.status_code, 400)
        self.assertIn("pre_auth_id", body.get("message") or "")

    def test_present_pre_auth_id_not_rejected_as_missing(self):
        """传了 pre_auth_id 不得再报缺失（编译版条件写反：传了才报）。

        片段不存在时会走到 INVALID_PARAMS「片段不存在」，
        关键是不能再出现 pre_auth_id 相关的拒绝。
        """
        r = client.post(_PATH, json={"pre_auth_id": "pa_test_001", "params": {}})
        body = r.json()
        self.assertNotIn(
            "pre_auth_id", body.get("message") or "",
            "传了 pre_auth_id 却被当成缺失（条件写反）",
        )
        self.assertEqual(body.get("message"), "片段不存在")


if __name__ == "__main__":
    unittest.main()

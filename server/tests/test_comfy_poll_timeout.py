"""ComfyUI 出图轮询超时（settings.comfy.pollTimeout）的单元测试。

验证 _get_comfy_poll_timeout 的：默认回退、读取设置值、区间钳制 [60, 18000]。
使用临时 DB 隔离，绝不污染活跃库（MANJU_DB_PATH）。
"""
import os
import sys
import sqlite3
import tempfile

# 必须在 import ai_local / db 之前把活跃库重定向到临时库，避免污染 _work_snapshot.db
_TMP_DB = os.path.join(tempfile.gettempdir(), "test_comfy_poll_timeout.db")
if os.path.exists(_TMP_DB):
    os.remove(_TMP_DB)
os.environ["MANJU_DB_PATH"] = _TMP_DB

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import db  # noqa: E402
from ai_local import _get_comfy_poll_timeout  # noqa: E402


# 临时库没有建表逻辑，测试前先确保 settings 表存在
_conn0 = db.get_conn()
try:
    _conn0.execute(
        "CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT, updated_at INTEGER)"
    )
    _conn0.commit()
finally:
    _conn0.close()


def _set(val):
    conn = db.get_conn()
    try:
        if val is None:
            conn.execute("DELETE FROM settings WHERE key='comfy.pollTimeout'")
        else:
            conn.execute(
                "INSERT OR REPLACE INTO settings(key,value) VALUES('comfy.pollTimeout',?)",
                (str(val),),
            )
        conn.commit()
    finally:
        conn.close()


def test_default_is_2400():
    _set(None)
    assert _get_comfy_poll_timeout() == 2400


def test_reads_set_value():
    _set(3600)
    assert _get_comfy_poll_timeout() == 3600


def test_clamp_low():
    _set(10)  # < 60
    assert _get_comfy_poll_timeout() == 60


def test_clamp_high():
    _set(99999)  # > 18000
    assert _get_comfy_poll_timeout() == 18000


def test_non_numeric_falls_back_to_default():
    _set("not-a-number")
    assert _get_comfy_poll_timeout() == 2400

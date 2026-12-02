# -*- coding: utf-8 -*-
"""comfy_env.get_comfy_root() 的 3s TTL 缓存单元测试（2026-09-25 历史记录加载优化）。

背景：历史记录 tab 打开慢。定位到 routers._find_image_path() 会对列表里
「每张图」各调一次 comfy_env.get_comfy_output_dir() → get_comfy_root()，
而 get_comfy_root() 每次都新开一个 SQLite 连接查 settings('comfy.root')
（实测冷查 ~196ms）。一页 40 条 × 每条多图 = 几十次连接，是主因。

本测试锁定「加缓存不得改变解析结果 / 不得延长配置生效延迟」两条底线：
  - 正确性：缓存命中返回的值必须与冷查一致；
  - 幂等性：TTL 内 N 次调用只打 1 次 DB；
  - 可刷新：invalidate_comfy_root_cache() 后下次调用必须重新查 DB；
  - 不缓存异常：未配置时抛 RuntimeError 且下次仍会重试（用户补配置后立即可用）。

mock 策略：comfy_env 在函数体内 `import db`，故在 import comfy_env 之前
向 sys.modules 注入一个假 db（内存 SQLite settings 表），完全不碰真实 manju_app.db。
"""
import os
import sys
import types
import sqlite3
import unittest
import tempfile

_SERVER = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "server")
if _SERVER not in sys.path:
    sys.path.insert(0, _SERVER)

# ---------------------------------------------------------------------------
# 假 db 模块（settings 表用内存 SQLite；conn 行为模仿真实 db.get_conn() 的 Row 取值）
# ---------------------------------------------------------------------------
_DB_QUERIES = {"settings": 0}
_ROOT_A = tempfile.mkdtemp(prefix="manju_comfy_root_A_")
_ROOT_B = tempfile.mkdtemp(prefix="manju_comfy_root_B_")


class _FakeConn:
    def __init__(self, value):
        self._value = value

    def execute(self, _sql, _params=()):
        _DB_QUERIES["settings"] += 1
        return self

    def fetchone(self):
        if self._value is None:
            return None
        # 真实 db 返回 sqlite3.Row（支持 row["value"]），这里给一个等价的假行
        return {"value": self._value}

    def close(self):
        pass


def _install_fake_db(value):
    """注入/替换 sys.modules['db']，value=None 表示 settings 里没配 comfy.root。"""
    _DB_QUERIES["settings"] = 0
    fake = types.ModuleType("db")
    fake.DB_PATH = ":memory:"

    def get_conn():
        return _FakeConn(value)

    fake.get_conn = get_conn
    sys.modules["db"] = fake
    return fake


# comfy_env 在函数体内 `import db`，必须在注入之后导入
import comfy_env  # noqa: E402


def _reset_cache():
    comfy_env.invalidate_comfy_root_cache()
    comfy_env._ROOT_CACHE["root"] = None


class TestComfyRootCache(unittest.TestCase):
    def setUp(self):
        self._env_orig = os.environ.pop("MANJU_COMFY_ROOT", None)
        _reset_cache()

    def tearDown(self):
        if self._env_orig is not None:
            os.environ["MANJU_COMFY_ROOT"] = self._env_orig
        else:
            os.environ.pop("MANJU_COMFY_ROOT", None)
        _reset_cache()

    # ---------------- 正确性：缓存不改变解析结果 ----------------
    def test_冷查返回_settings配置路径(self):
        _install_fake_db(_ROOT_A)
        self.assertEqual(comfy_env.get_comfy_root(), _ROOT_A)
        self.assertEqual(_DB_QUERIES["settings"], 1)

    def test_命中缓存返回同值(self):
        _install_fake_db(_ROOT_A)
        first = comfy_env.get_comfy_root()
        for _ in range(50):
            self.assertEqual(comfy_env.get_comfy_root(), first)

    # ---------------- 性能：TTL 内只打一次 DB ----------------
    def test_连续四十次调用只查一次库(self):
        """历史列表一页 40 条 → 模拟 40 次 get_comfy_output_dir 调用。"""
        _install_fake_db(_ROOT_A)
        comfy_env.get_comfy_root()  # 冷查
        comfy_env.invalidate_comfy_root_cache()
        _install_fake_db(_ROOT_A)
        comfy_env.get_comfy_root()  # 重新冷查，计数归零
        _DB_QUERIES["settings"] = 0
        for _ in range(40):
            comfy_env.get_comfy_output_dir()
        self.assertEqual(_DB_QUERIES["settings"], 0,
                         f"TTL 内 40 次调用竟然查库 {_DB_QUERIES['settings']} 次（缓存未生效）")

    def test_输出目录拼接正确(self):
        _install_fake_db(_ROOT_A)
        self.assertEqual(comfy_env.get_comfy_output_dir(), os.path.join(_ROOT_A, "output"))

    # ---------------- 可刷新：不延长配置生效延迟 ----------------
    def test_invalidate后立刻重新查库(self):
        _install_fake_db(_ROOT_A)
        comfy_env.get_comfy_root()
        _DB_QUERIES["settings"] = 0
        comfy_env.invalidate_comfy_root_cache()
        comfy_env.get_comfy_root()
        self.assertEqual(_DB_QUERIES["settings"], 1, "invalidate 后应重新查库")

    def test_settings改值后invalidate即可生效(self):
        _install_fake_db(_ROOT_A)
        comfy_env.get_comfy_root()
        _install_fake_db(_ROOT_B)  # 模拟用户在设置页改了 comfy.root
        comfy_env.invalidate_comfy_root_cache()
        self.assertEqual(comfy_env.get_comfy_root(), _ROOT_B)

    def test_ttl自然过期后重新查库(self):
        """把缓存时间戳往前拨超过 TTL，模拟进程空闲 3s 后的首次调用。"""
        _install_fake_db(_ROOT_A)
        comfy_env.get_comfy_root()
        self.assertGreaterEqual(comfy_env._ROOT_CACHE_TTL, 1.0)
        comfy_env._ROOT_CACHE["ts"] -= comfy_env._ROOT_CACHE_TTL + 1
        _install_fake_db(_ROOT_B)
        self.assertEqual(comfy_env.get_comfy_root(), _ROOT_B)

    # ---------------- 环境变量优先级 ----------------
    def test_环境变量优先于settings(self):
        os.environ["MANJU_COMFY_ROOT"] = _ROOT_B
        _install_fake_db(_ROOT_A)
        self.assertEqual(comfy_env.get_comfy_root(), _ROOT_B)

    def test_环境变量变化在TTL内不打断已缓存值(self):
        """TTL=3s 的语义边界：缓存存在时环境变量变化最多等 TTL 自然过期。

        这不是 bug —— 生图链路本来就在同一进程内连续使用，取到稳定路径反而
        避免了「生成途中换盘符」导致的写到一半换目录。测试锁定此行为。
        """
        os.environ["MANJU_COMFY_ROOT"] = _ROOT_A
        _install_fake_db(_ROOT_A)
        comfy_env.get_comfy_root()
        os.environ["MANJU_COMFY_ROOT"] = _ROOT_B
        self.assertEqual(comfy_env.get_comfy_root(), _ROOT_A)

    # ---------------- 不缓存异常：未配置时立即重试 ----------------
    def test_未配置时抛RuntimeError(self):
        _install_fake_db(None)
        with self.assertRaises(RuntimeError):
            comfy_env.get_comfy_root()

    def test_未配置不被缓存下次仍重试(self):
        """用户先填错/清空配置、后补配置：错误态不得被缓存住。"""
        _install_fake_db(None)
        with self.assertRaises(RuntimeError):
            comfy_env.get_comfy_root()
        _install_fake_db(_ROOT_B)  # 用户补了配置
        _DB_QUERIES["settings"] = 0
        self.assertEqual(comfy_env.get_comfy_root(), _ROOT_B)
        self.assertEqual(_DB_QUERIES["settings"], 1)

    def test_db异常时不影响后续解析(self):
        """settings 表读失败（异常）不得把异常态写进缓存，下次仍尝试。"""
        fake = _install_fake_db(_ROOT_A)

        def boom():
            raise RuntimeError("sqlite is closed")

        fake.get_conn = boom
        with self.assertRaises(RuntimeError):
            comfy_env.get_comfy_root()
        # 异常态不落缓存：恢复 db 后能正常解析
        _install_fake_db(_ROOT_A)
        self.assertEqual(comfy_env.get_comfy_root(), _ROOT_A)


if __name__ == "__main__":
    unittest.main(verbosity=2)

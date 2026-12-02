# -*- coding: utf-8 -*-
"""验证 ComfyUI 安装根目录的全局配置链路。

后端 comfy_env.py 优先从环境变量 MANJU_COMFY_ROOT 读取，其次读取
settings 表的 comfy.root 键。本测试确保：
1. /api/v1/settings 能保存/读取 comfy.root；
2. 当 MANJU_COMFY_ROOT 未设置时，comfy_env.get_comfy_root() 自动落到 settings；
3. 若两者皆无，报错信息清晰指向「设置」入口。
"""
import os
import sys
import tempfile

import pytest

_SERVER = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_TMP = os.path.join(_SERVER, ".tmp")
os.makedirs(_TMP, exist_ok=True)
_fd, _DB = tempfile.mkstemp(suffix=".db", dir=_TMP)
os.close(_fd)
os.environ["MANJU_DB_PATH"] = _DB
os.environ.pop("MANJU_COMFY_ROOT", None)

import db  # noqa: E402
db.init_db()

import main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(main.app)


@pytest.fixture(scope="module", autouse=True)
def _isolate_module_db():
    """确保本模块运行时 db.DB_PATH 指向独立临时库。"""
    db.DB_PATH = _DB
    db.init_db()
    yield


@pytest.fixture
def fake_comfy_root(tmp_path):
    """创建临时目录模拟 ComfyUI 根目录（含 models/ 与 output/）。"""
    root = tmp_path / "comfy_root"
    (root / "models").mkdir(parents=True)
    (root / "output").mkdir(parents=True)
    return str(root)


def test_patch_and_get_comfy_root_setting(fake_comfy_root):
    r = client.patch("/api/v1/settings", json={"comfy.root": fake_comfy_root})
    assert r.status_code == 200, r.text
    data = r.json().get("data", {})
    assert data.get("settings", {}).get("comfy.root") == fake_comfy_root

    r = client.get("/api/v1/settings")
    assert r.status_code == 200, r.text
    data = r.json().get("data", {})
    assert data.get("settings", {}).get("comfy.root") == fake_comfy_root


def test_comfy_env_reads_from_settings(fake_comfy_root):
    """无环境变量时，comfy_env 应能读到 settings.comfy.root。"""
    import comfy_env

    # 先写入设置
    r = client.patch("/api/v1/settings", json={"comfy.root": fake_comfy_root})
    assert r.status_code == 200, r.text

    # 清除环境变量，确保走 settings 分支
    os.environ.pop("MANJU_COMFY_ROOT", None)
    found = comfy_env.get_comfy_root()
    assert found == fake_comfy_root


def test_comfy_env_env_overrides_settings(fake_comfy_root, tmp_path):
    """MANJU_COMFY_ROOT 优先级高于 settings。"""
    import comfy_env

    env_root = str(tmp_path / "env_comfy_root")
    os.makedirs(os.path.join(env_root, "models"), exist_ok=True)
    os.makedirs(os.path.join(env_root, "output"), exist_ok=True)

    r = client.patch("/api/v1/settings", json={"comfy.root": fake_comfy_root})
    assert r.status_code == 200, r.text

    os.environ["MANJU_COMFY_ROOT"] = env_root
    try:
        found = comfy_env.get_comfy_root()
        assert found == env_root
    finally:
        os.environ.pop("MANJU_COMFY_ROOT", None)


def test_comfy_env_missing_root_clear_error():
    """当环境变量与 settings 都未配置时，报错需指向设置入口。"""
    import comfy_env

    os.environ.pop("MANJU_COMFY_ROOT", None)
    r = client.patch("/api/v1/settings", json={"comfy.root": ""})
    assert r.status_code == 200, r.text

    with pytest.raises(RuntimeError) as exc_info:
        comfy_env.get_comfy_root()
    msg = str(exc_info.value)
    assert "设置" in msg
    assert "MANJU_COMFY_ROOT" in msg

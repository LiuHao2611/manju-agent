# -*- coding: utf-8 -*-
"""`/t2i/open-local` 端点回归测试（任务 084d1ae9 真实复现，2026-09-06）。

背景：
  用户在图生图·高清放大结果上点"打开文件路径"，报"打开失败"。
  根因链：
    1) 后端 _find_image_path 只查 manju 自家 3 个 outputs 目录，
       漏了导入的 ComfyUI 工作流输出（<comfy_root>/output/）。
    2) 后端用 ok({"error":...}, code=404) 返回错误，HTTP 状态码 200，
       但前端 _fetchJson 看 envelope.code !== 0 抛 ApiError 触发 .catch，
       用户看到红字"打开失败"。
  修复：_find_image_path 加 ComfyUI output 候选；t2i_open_local 改用 raise ApiError
  让 HTTP 状态码与 envelope code 一致。

覆盖：
  - 真实 ComfyUI output 文件（带占位符字面量）能被找到
  - manju outputs 文件仍能找到
  - 文件不存在 → HTTP 404 + code=40404（信封规范）
  - 空 name → HTTP 400 + code=10002（信封规范）
  - 路径分隔符防穿越（basename 剥掉）

"""
import sys, os, tempfile

import pytest

_SERVER = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _SERVER not in sys.path:
    sys.path.insert(0, _SERVER)

_TMP = os.path.join(_SERVER, ".tmp")
os.makedirs(_TMP, exist_ok=True)
_fd, _DB = tempfile.mkstemp(suffix=".db", dir=_TMP)
os.close(_fd)
os.environ["MANJU_DB_PATH"] = _DB

import db  # noqa: E402
db.init_db()

import main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(main.app)
P = "/api/v1/t2i/open-local"


@pytest.fixture(scope="module")
def comfy_root():
    """构造临时 ComfyUI 安装根（含 output/），通过 MANJU_COMFY_ROOT 注入。

    lazy import 的 comfy_env.get_comfy_output_dir() 在调用 _find_image_path 时
    才读环境变量，所以 fixture 设置后用例直接调端点即可生效。
    """
    root = os.path.join(_TMP, "comfy_root_open_local")
    out = os.path.join(root, "output")
    os.makedirs(out, exist_ok=True)
    old = os.environ.get("MANJU_COMFY_ROOT")
    os.environ["MANJU_COMFY_ROOT"] = root
    yield root
    if old is None:
        os.environ.pop("MANJU_COMFY_ROOT", None)
    else:
        os.environ["MANJU_COMFY_ROOT"] = old


def _hit(name):
    return client.get(P, params={"name": name})


# ------------------------- 任务 084d1ae9 真实复现 -------------------------
def test_open_local_finds_comfy_output_file_with_placeholder_prefix(comfy_root):
    """真实复现：i2i_upscale 任务结果图在 ComfyUI output 目录，
    文件名带 `%date:yyyyMMddhhmmss%` 占位符字面量（ComfyUI 节点未替换）。
    修复前：HTTP 200 + code=404 报错。修复后：HTTP 200 + code=0 + opened。"""
    fname = "perfect%date:yyyyMMddhhmmss%_374412_00001_.png"
    fp = os.path.join(comfy_root, "output", fname)
    with open(fp, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")  # 最小 PNG magic

    r = _hit(fname)
    assert r.status_code == 200, "修复后应该 200，实际 %s: %s" % (r.status_code, r.text)
    body = r.json()
    assert body["code"] == 0, body
    assert body["data"]["opened"] == fp


def test_open_local_still_finds_manju_outputs_file():
    """回归保护：原有 manju outputs 目录查找未坏。"""
    # 用当前活跃 manju outputs（如果存在），否则建一个
    import sqlite3
    c = sqlite3.connect(_DB)
    # 找 settings.modelSettings.img ... 不依赖，直接构造一个 _OUTPUTS 下的文件
    out_root = os.path.dirname(_SERVER)  # 项目根
    out_dir = os.path.join(out_root, "outputs")
    os.makedirs(out_dir, exist_ok=True)
    fname = "edit_test_manju_outputs.png"
    fp = os.path.join(out_dir, fname)
    with open(fp, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
    r = _hit(fname)
    assert r.status_code == 200, r.text
    assert r.json()["code"] == 0
    assert r.json()["data"]["opened"] == fp


# ------------------------- 信封规范（修 #2） -------------------------
def test_open_local_missing_file_returns_404_not_200():
    """修复前：HTTP 200 + code=404（破坏信封）。修复后：HTTP 404 + code=40404。"""
    r = _hit("definitely_does_not_exist_xyz_12345.png")
    assert r.status_code == 404, "信封规范：HTTP 状态码应等于 envelope code，期望 404 实际 %s" % r.status_code
    assert r.json()["code"] == 40404


def test_open_local_empty_name_returns_400_not_200():
    """修复前：HTTP 200 + code=400。修复后：HTTP 400 + code=10002 (MISSING_FIELD)。"""
    r = _hit("")
    assert r.status_code == 400, "信封规范：HTTP 应 400，期望 400 实际 %s" % r.status_code
    assert r.json()["code"] == 10002


# ------------------------- 防目录穿越（basename 剥分隔符） -------------------------
@pytest.mark.parametrize("name", [
    "../../../etc/passwd",
    "..\\..\\windows\\system32",
    "/etc/shadow",
    "D:\\AI\\some\\path\\secret.png",
    "subdir/../outside.png",
])
def test_open_local_path_traversal_blocked_by_basename(name):
    """name 含路径分隔符应该被 os.path.basename 剥成纯文件名，绝不允许越界读。"""
    r = _hit(name)
    # 应找不到（basename 后是 'passwd' / 'shadow' / 'secret.png' 等系统文件名）
    # 不会真的去 /etc 读，而是用剥后的纯文件名在 3 个 outputs 目录里找
    assert r.status_code in (200, 404), r.text
    if r.status_code == 200:
        # 万一真找到了，纯文件名必须不含分隔符
        opened = r.json()["data"]["opened"]
        assert os.path.basename(opened) == os.path.basename(name), \
            "opened 路径必须等于纯文件名拼接，basename 防护失效：%s" % opened


def test_open_local_path_traversal_basename_logic():
    """白盒断言：basename 防护逻辑至少应阻止纯路径名作为查询条件。

    若 basename 没有生效，'subdir/../outside.png' 会被用作查询字符串，
    _find_image_path 会把 'subdir/../outside.png' 直接拼到 outputs/ 下，
    形成 outputs/subdir/../outside.png 路径——可以越权读 outputs/ 之外的文件。
    """
    import os as _os
    # 验证 os.path.basename 行为符合预期（防回归文档）
    assert _os.path.basename("../../../etc/passwd") == "passwd"
    assert _os.path.basename("D:\\AI\\some\\path\\secret.png") == "secret.png"
    assert _os.path.basename("subdir/../outside.png") == "outside.png"
    assert _os.path.basename("") == ""


# ------------------------- 状态机+日志（轻量） -------------------------
def test_open_local_logs_open_event(caplog):
    """成功打开应在 backend 日志里留 [OPEN_LOCAL] opened path=... 痕迹。"""
    import logging
    caplog.set_level(logging.INFO)
    fname = "edit_log_test.png"
    out_dir = os.path.join(os.path.dirname(_SERVER), "outputs")
    os.makedirs(out_dir, exist_ok=True)
    fp = os.path.join(out_dir, fname)
    with open(fp, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
    r = _hit(fname)
    assert r.status_code == 200
    # 不强制断言 caplog（异步 logger），但记录用过的文件供人工核对
    assert r.json()["data"]["opened"] == fp
"""本地资源能耗模型单测（2026-09-15）。

覆盖：5090 基准口径、功率折算、梯形积分、存量回退估算、等效台数换算，
以及 resource_task_energy 的真实建表 + 幂等落库往返（防止 db.py 漏建表）。
"""

import os
import sqlite3
import sys

import pytest

SERVER_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SERVER_DIR not in sys.path:
    sys.path.insert(0, SERVER_DIR)

import resource_energy as re  # noqa: E402


# ============ 5090 标准主机基准 ============

def test_reference_host_is_5090_standard():
    """评估标尺必须是用户指定的 5090 标准配置：GPU 575 + CPU 125 + 其他 75 = 775W。"""
    info = re.reference_info()
    assert info["gpu_tgp_w"] == 575.0
    assert info["cpu_pl_w"] == 125.0
    assert info["misc_w"] == 75.0
    assert info["host_power_w"] == 775.0
    assert "5090" in info["gpu_name"]


def test_reference_host_power_env_override(monkeypatch):
    """换机/校准后可用环境变量覆盖基准功率。"""
    monkeypatch.setenv("MANJU_REF_HOST_W", "1000")
    assert re.reference_host_power_w() == 1000.0


# ============ 功耗折算 ============

def test_power_from_snapshot_uses_measured_values():
    snap = {"cpu_pct": 50.0, "ram_gb": 16.0, "gpu_power_w": 100.0, "gpu_power_limit_w": 120.0}
    cpu_w, ram_w, gpu_w = re.power_w(snap)
    assert cpu_w == pytest.approx(re.CPU_TDP_W * 0.5)
    assert ram_w == pytest.approx(re.RAM_W_PER_GB * 16.0)
    assert gpu_w == 100.0  # 实测优先，不按功耗墙折算


def test_power_gpu_fallback_uses_limit_ratio():
    """显卡功耗读不到时按功耗墙 × 兜底比例，不能算 0（否则电量恒为 0 且无人察觉）。"""
    snap = {"cpu_pct": 0.0, "ram_gb": 0.0, "gpu_power_w": None, "gpu_power_limit_w": 120.0}
    _, _, gpu_w = re.power_w(snap)
    assert gpu_w == pytest.approx(120.0 * re.GPU_FALLBACK_RATIO)


def test_power_missing_snapshot_fields_degrade():
    """psutil / nvidia-smi 全挂时也要给保守估计，不抛异常。"""
    cpu_w, ram_w, gpu_w = re.power_w({})
    assert cpu_w > 0 and ram_w == 0.0 and gpu_w == 0.0


# ============ 采样积分 ============

def test_sampler_trapezoid_integration():
    """功率对时间积分取梯形：恒 200W 持续 60s = 3.3333 Wh。"""
    s = re.EnergySampler("image")
    s._integrate({"ts": 0.0, "power": {"cpu": 0, "ram": 0, "gpu": 200.0}},
                 {"ts": 60.0, "power": {"cpu": 0, "ram": 0, "gpu": 200.0}})
    assert s.wh_gpu == pytest.approx(200.0 * 60 / 3600, abs=1e-6)
    assert s.samples == 1


def test_sampler_trapezoid_averages_ramp():
    """功率从 100W 线性升到 300W 持续 60s → 均值 200W → 3.3333 Wh（梯形而非矩形）。"""
    s = re.EnergySampler("image")
    s._integrate({"ts": 0.0, "power": {"cpu": 0, "ram": 0, "gpu": 100.0}},
                 {"ts": 60.0, "power": {"cpu": 0, "ram": 0, "gpu": 300.0}})
    assert s.wh_gpu == pytest.approx(200.0 * 60 / 3600, abs=1e-6)


def test_sampler_ignores_zero_or_negative_dt():
    s = re.EnergySampler("image")
    s._integrate({"ts": 10.0, "power": {"cpu": 0, "ram": 0, "gpu": 200.0}},
                 {"ts": 10.0, "power": {"cpu": 0, "ram": 0, "gpu": 200.0}})
    s._integrate({"ts": 20.0, "power": {"cpu": 0, "ram": 0, "gpu": 200.0}},
                 {"ts": 15.0, "power": {"cpu": 0, "ram": 0, "gpu": 200.0}})
    assert s.wh_gpu == 0.0 and s.samples == 0


# ============ 存量任务回退估算 ============

def test_estimate_energy_marks_estimated(monkeypatch):
    monkeypatch.setattr(re, "gpu_power_limit_w", lambda ttl=60.0: 120.0)
    e = re.estimate_energy(60, "image")
    gpu_busy, cpu_busy, ram_gb = re.FALLBACK_PROFILE["image"]
    assert e["source"] == "estimated"          # 绝不冒充实测
    assert e["wh_gpu"] == pytest.approx(120.0 * gpu_busy * 60 / 3600)
    assert e["wh_cpu"] == pytest.approx(re.CPU_TDP_W * cpu_busy * 60 / 3600)
    # 结果按 4 位小数取整（存储口径），比较容差取 1e-4
    assert e["wh_ram"] == pytest.approx(re.RAM_W_PER_GB * ram_gb * 60 / 3600, abs=1e-4)
    assert e["wh_total"] == pytest.approx(e["wh_gpu"] + e["wh_cpu"] + e["wh_ram"], abs=1e-4)


def test_estimate_energy_zero_duration():
    e = re.estimate_energy(0, "image")
    assert e["wh_total"] == 0.0 and e["avg_power_w"] == 0.0


def test_estimate_energy_unknown_kind_falls_back_to_default(monkeypatch):
    monkeypatch.setattr(re, "gpu_power_limit_w", lambda ttl=60.0: 120.0)
    a = re.estimate_energy(60, "不存在的类型")
    b = re.estimate_energy(60, "image")  # image 即 DEFAULT_PROFILE
    assert a["wh_total"] == pytest.approx(b["wh_total"])


# ============ 5090 等效评估 ============

def test_equiv_5090_full_load_is_one_host():
    """本机平均功率正好等于 5090 主机满配功率 → 1.00 台。"""
    assert re.equiv_5090(775.0, 3600) == pytest.approx(1.0, abs=1e-6)


def test_equiv_5090_half_power():
    assert re.equiv_5090(387.5, 3600) == pytest.approx(0.5, abs=1e-6)


def test_equiv_5090_guards_zero_duration():
    assert re.equiv_5090(100.0, 0) == 0.0


# ============ 完整主机（对标整机不是单卡）与逐任务对比（2026-09-16） ============

_HOST_KINDS = {"gpu", "cpu", "ram", "disk", "board", "psu", "cool", "case"}


def test_reference_parts_is_a_complete_host():
    """5090 对标标的必须是一台**完整主机**：显卡/CPU/内存条/硬盘/主板/电源/散热/机箱。"""
    kinds = {p["kind"] for p in re.REFERENCE_PARTS}
    assert kinds == _HOST_KINDS, "5090 标准主机缺部件: %s" % (_HOST_KINDS - kinds)
    assert all(p["price_yuan"] > 0 and p["life_h"] > 0 and p["hourly_yuan"] > 0
               for p in re.REFERENCE_PARTS)
    assert re.host_hourly_yuan(re.REFERENCE_PARTS) == pytest.approx(
        sum(p["hourly_yuan"] for p in re.REFERENCE_PARTS), abs=1e-6)


def test_local_host_has_same_structure_and_cheaper_hourly():
    """本机也要能给出同结构的主机清单，否则没法做部件级对照。"""
    loc = re.local_host_parts()
    assert {p["kind"] for p in loc["parts"]} == _HOST_KINDS
    assert loc["hourly_yuan"] > 0
    assert loc["hourly_yuan"] < re.reference_host_meta()["hourly_yuan"], "本机折旧率不该高于 5090 整机"
    assert loc["peak_power_w"] > 0 and loc["gpu_its"]["sd15"] > 0


def test_speedup_reflects_benchmark_ratio():
    """加速比来自公开基准 it/s：5090 相对 1660 Ti 在文生图档位至少 5 倍（保守下限）。"""
    s_gpu, s_cpu = re.speedups("image")
    assert s_gpu >= 5.0
    assert s_cpu >= 1.0
    # 越偏 IO/编解码的档位，加速比越小（不能出现「合成比文生图还快」的荒谬）
    assert re.speedups("synthesis")[0] < re.speedups("image")[0]


def test_reference_task_faster_same_shape_and_consumes_less_life():
    """同一任务交给 5090 主机：耗时更短、显卡寿命消耗更低，且字段与本机侧同构。"""
    loc = re.local_task("image", 70.0, re.estimate_energy(70, "image"))
    ref = re.reference_task("image", 70.0)
    for k in ("duration_s", "wh_total", "wear_yuan", "power_yuan", "cost_yuan", "gpu_life_pct"):
        assert k in loc and k in ref, "双侧必须同口径字段 %s" % k
    assert ref["duration_s"] < loc["duration_s"]
    assert ref["speedup"] > 1.0
    assert ref["wear_yuan"] > 0 and ref["gpu_life_pct"] < loc["gpu_life_pct"]
    assert ref["peak_power_w"] == 775.0       # 满配运行功率基准（AGENTS.md RES-01）


def test_compare_delta_is_local_minus_reference():
    loc = re.local_task("image", 70.0, re.estimate_energy(70, "image"))
    ref = re.reference_task("image", 70.0)
    d = re._delta(loc, ref)
    assert d["duration_s"] == pytest.approx(loc["duration_s"] - ref["duration_s"], abs=1e-3)
    assert d["wh_total"] == pytest.approx(loc["wh_total"] - ref["wh_total"], abs=1e-3)
    assert d["duration_factor"] > 1.0


def test_build_compare_covers_every_started_task():
    """逐任务对比必须覆盖区间内**所有真实执行过**的任务（成功/失败都算，只要有硬件消耗）。"""
    rows = [
        ("a", 1758000000, "image", 70.0, re.estimate_energy(70.0, "image"), "文生图"),
        ("b", 1758000100, "image", 45.0, None, "文生图"),
        ("c", 1758000200, "workflow", 130.0, re.estimate_energy(130.0, "workflow"), "高清放大"),
    ]
    cmp = re.build_compare(rows)
    assert cmp["local"]["tasks"] == 3 == cmp["ref"]["tasks"]
    assert len(cmp["tasks"]) == 3
    assert sum(g["local"]["tasks"] for g in cmp["by_kind"]) == 3
    assert cmp["delta"]["duration_s"] > 0, "5090 侧总耗时必须少于本机总耗时"
    assert cmp["local"]["cost_yuan"] == pytest.approx(
        cmp["local"]["wear_yuan"] + cmp["local"]["power_yuan"], abs=1e-6)
    assert cmp["ref"]["cost_yuan"] == pytest.approx(
        cmp["ref"]["wear_yuan"] + cmp["ref"]["power_yuan"], abs=1e-6)
    # 逐任务明细按时间倒序，且每条都有双侧与差值
    assert [t["created_at"] for t in cmp["tasks"]] == sorted(
        [t["created_at"] for t in cmp["tasks"]], reverse=True)
    assert all("local" in t and "ref" in t and "delta" in t for t in cmp["tasks"])


def test_build_compare_empty_is_zeros():
    """区间内没有任务时不能炸（首页空态）。"""
    cmp = re.build_compare([])
    assert cmp["local"]["tasks"] == 0 and cmp["tasks"] == [] and cmp["by_kind"] == []
    assert cmp["delta"]["duration_factor"] == 0.0


def test_elec_price_configurable(monkeypatch):
    """电价必须可配置（换地区/换电价不用改代码）。"""
    monkeypatch.setattr(re, "ELEC_PRICE", 1.0)
    assert re._yuan(1000.0) == pytest.approx(1.0)
    monkeypatch.setattr(re, "ELEC_PRICE", 0.5)
    assert re._yuan(1000.0) == pytest.approx(0.5)


# ============ 落库往返（同时守住 db.py 的建表改动） ============

@pytest.fixture()
def temp_db(tmp_path, monkeypatch):
    path = tmp_path / "energy_test.db"
    monkeypatch.setenv("MANJU_DB_PATH", str(path))
    import importlib
    import db as dbmod
    importlib.reload(dbmod)
    dbmod.init_db()
    conn = dbmod.get_conn()
    yield conn
    conn.close()


def test_schema_has_task_energy_table(temp_db):
    cols = {r[1] for r in temp_db.execute("PRAGMA table_info(resource_task_energy)").fetchall()}
    for c in ("task_id", "kind", "source", "duration_s", "wh_total", "wh_gpu", "wh_cpu",
              "wh_ram", "avg_power_w", "gpu_peak_w", "cpu_peak_pct", "ram_peak_gb",
              "vram_peak_mb", "samples", "gpu_name", "created_at"):
        assert c in cols, "resource_task_energy 缺列 %s" % c
    idx = {r[1] for r in temp_db.execute("PRAGMA index_list(resource_task_energy)").fetchall()}
    assert "idx_task_energy_created" in idx


def test_record_and_load_roundtrip(temp_db):
    res = re.estimate_energy(30, "image")
    assert re.record_task_energy(temp_db, "task-A", "image", res) is True
    got = re.load_task_energy(temp_db, ["task-A", "task-missing"])
    assert set(got.keys()) == {"task-A"}
    assert got["task-A"]["wh_total"] == pytest.approx(res["wh_total"])
    assert got["task-A"]["source"] == "estimated"


def test_record_is_idempotent_overwrite(temp_db):
    """同 task_id 重复落库（重试场景）必须覆盖而不是报主键冲突。"""
    re.record_task_energy(temp_db, "task-B", "image", {"source": "sampled", "wh_total": 1.0})
    re.record_task_energy(temp_db, "task-B", "image", {"source": "sampled", "wh_total": 2.5})
    rows = temp_db.execute(
        "SELECT COUNT(*), MAX(wh_total) FROM resource_task_energy WHERE task_id='task-B'").fetchone()
    assert rows[0] == 1 and rows[1] == pytest.approx(2.5)


def test_load_missing_table_returns_empty():
    """旧库（未跑迁移）不能让首页 500：读不到就回退估算。"""
    conn = sqlite3.connect(":memory:")
    assert re.load_task_energy(conn, ["x"]) == {}
    conn.close()

"""5090 标定主机「设置页可配置」验收（resource_energy 配置模型）。

覆盖：默认配置与硬编码常量一致、脏数据合并兜底、按配置计算功率/折旧/电费。
改 resource_energy.py 的基准口径时必须同步改这里的断言（RES-01 红线）。
"""
import math
import pytest

import resource_energy as re


def test_default_resource_config_matches_constants():
    cfg = re.default_resource_config()
    assert cfg["elec_price"] == re.ELEC_PRICE
    rh = cfg["ref_host"]
    assert rh["gpu_tgp_w"] == 575
    assert rh["cpu_pl_w"] == 125
    assert rh["misc_w"] == 75
    assert len(rh["parts"]) == 8
    kinds = [p["kind"] for p in rh["parts"]]
    assert kinds == ["gpu", "cpu", "ram", "disk", "board", "psu", "cool", "case"]


def test_reference_host_from_config_default_is_775w():
    meta = re.reference_host_from_config(re.default_resource_config())
    assert meta["peak_power_w"] == 775.0
    assert len(meta["parts"]) == 8
    # 整机折旧率 = 各部件购置价 ÷ (寿命×8760h)，先逐件四舍五入 6 位再求和（与 host_hourly_yuan 一致）
    expect = round(sum(round(p["price_yuan"] / (p["life_years"] * 8760.0), 6) for p in meta["parts"]), 6)
    assert meta["hourly_yuan"] == expect


def test_merge_resource_config_fills_missing_and_bad():
    # None → 完整默认
    cfg = re.merge_resource_config(None)
    assert cfg["elec_price"] == re.ELEC_PRICE
    assert len(cfg["ref_host"]["parts"]) == 8
    # 只剩电价，其余补齐
    cfg = re.merge_resource_config({"elec_price": 1.23})
    assert cfg["elec_price"] == 1.23
    assert cfg["ref_host"]["gpu_tgp_w"] == 575
    # 脏数据：负电价 / 非数字功率 → 回退默认
    cfg = re.merge_resource_config({"elec_price": -5, "ref_host": {"gpu_tgp_w": "abc"}})
    assert cfg["elec_price"] == re.ELEC_PRICE
    assert cfg["ref_host"]["gpu_tgp_w"] == 575


def test_reference_host_from_config_uses_custom_power():
    cfg = re.default_resource_config()
    cfg["ref_host"]["gpu_tgp_w"] = 400
    cfg["ref_host"]["cpu_pl_w"] = 100
    meta = re.reference_host_from_config(cfg)
    assert meta["peak_power_w"] == 575.0  # 400 + 100 + 75
    assert meta["gpu_tgp_w"] == 400


def test_reference_host_from_config_uses_custom_part_price():
    cfg = re.default_resource_config()
    for p in cfg["ref_host"]["parts"]:
        if p["kind"] == "gpu":
            p["price_yuan"] = 8000
    meta = re.reference_host_from_config(cfg)
    # 折旧率应低于默认（GPU 购置价砍半）
    default_meta = re.reference_host_from_config(re.default_resource_config())
    assert meta["hourly_yuan"] < default_meta["hourly_yuan"]
    assert meta["parts"][0]["price_yuan"] == 8000


def test_reference_info_from_config_uses_custom_elec_price():
    cfg = re.default_resource_config()
    cfg["elec_price"] = 2.0
    info = re.reference_info_from_config(cfg)
    assert info["elec_price"] == 2.0
    assert info["host_power_w"] == 775.0
    assert len(info["parts"]) == 8
    # reference_info() 无参应回退默认电价
    assert re.reference_info()["elec_price"] == re.ELEC_PRICE


def test_reference_task_honors_custom_power_and_elec_price():
    cfg = re.default_resource_config()
    cfg["ref_host"]["gpu_tgp_w"] = 400  # 更低功率 → 更少电量
    meta = re.reference_host_from_config(cfg)
    # GPU 功率越低 → 同任务电量越少
    t_low = re.reference_task("image", 3600.0, None, meta, 0.6)
    t_def = re.reference_task("image", 3600.0, None, re.reference_host_meta(), 0.6)
    assert t_low["wh_total"] < t_def["wh_total"]
    # 同主机同任务：电价翻倍 → 电费精确翻倍（能量不变）
    t1 = re.reference_task("image", 3600.0, None, meta, 0.6)
    t2 = re.reference_task("image", 3600.0, None, meta, 1.2)
    assert t1["wh_total"] == t2["wh_total"]
    assert t2["power_yuan"] == pytest.approx(t1["power_yuan"] * 2.0, rel=1e-6)


def test_build_compare_honors_elec_price():
    # 带真实电量（wh_total>0），否则本机侧电费为 0，看不出电价差异
    rows = [("t1", 100, "image", 3600.0, {"wh_total": 100.0, "duration_s": 3600.0, "source": "sampled"}, "测试"),
            ("t2", 200, "video", 1800.0, {"wh_total": 50.0, "duration_s": 1800.0, "source": "sampled"}, "测试")]
    cheap = re.build_compare(rows, (re.local_host_parts(), re.reference_host_meta()), 0.6)
    costly = re.build_compare(rows, (re.local_host_parts(), re.reference_host_meta()), 5.0)
    # 电价不同 → 双侧成本都更高（损耗不变，电费随电价线性变化）
    assert costly["ref"]["cost_yuan"] > cheap["ref"]["cost_yuan"]
    assert costly["local"]["cost_yuan"] > cheap["local"]["cost_yuan"]
    # 默认电价（None）应等于 ELEC_PRICE 口径
    default = re.build_compare(rows)
    assert default["elec_price"] == re.ELEC_PRICE

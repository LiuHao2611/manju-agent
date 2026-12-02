"""本地资源能耗采样与「本机 vs 5090 标准主机」逐任务对比（2026-09-15 起，09-16 扩展）。

用户口径（2026-09-16 澄清后定稿）：首页「本地资源消耗」不是「对标 5090 的功率对比」，
而是把**本机每执行一个任务**（无论成功失败，只要有真实硬件消耗）的
**耗时 / 电量 / 硬件损耗 / 折算成本**，与**一台标准配置的完整 5090 主机
（显卡 + CPU + 内存条 + 硬盘 + 主板 + 电源 + 散热 + 机箱）执行同一任务时**的
同样四项**逐一对比；选定档位就比该档位（当天比当天、7 天比 7 天、年月同理）。

设计要点
--------
1. **真实采样优先**：任务执行期间起一个采样线程，逐次读取
   ① 显卡：`nvidia-smi` 的 utilization / memory.used / power.draw / power.limit；
   ② CPU：`psutil.cpu_percent`；③ 内存：`psutil.virtual_memory`。
   电量按「功率 × 采样间隔」累加积分（Wh），得到 GPU / CPU / 内存三分量。
2. **存量回退估算**：历史任务（上线前）没有采样数据，按时长 × 档位系数估算，
   并在结果里标注 `source=estimated`，绝不假装是实测（CLOSE-02 不静默）。
3. **5090 标准主机（对标整机，不是单卡）**：`REFERENCE_HOST` 保留满配运行功率
   基准 775W（GPU 575 + CPU 125 + 其他 75，云主机同口径）；`REFERENCE_PARTS` 描述
   **完整主机部件清单**（购置价 / 设计寿命 / 职责），用于折算「硬件损耗」。
   硬件损耗（元）三部分：① 部件折旧摊销 `单价 ÷ (寿命年 × 8760h) × 应力系数 × 耗时`；
   ② 电费 `电量 × ELEC_PRICE`；③ 存储写入损耗 `写入量 ÷ SSD TBW × SSD 单价`。
   **折旧率按「可运行小时」摊销**，与云主机按时计费同口径，便于横向对比。
4. **耗时对比**：5090 侧耗时 = 本机耗时 × 加速比。加速比由「公开基准表 it/s 之比」
   按任务档位（文生图/工作流/视频/合成）的 GPU 占比与缩放系数合成，
   见 `WORKLOAD_PROFILE`；CPU 部分按 CPU 相对性能比缩放，IO 部分不加速。
5. **持久化**：任务电量落 `resource_task_energy` 表（task_id 主键），与任务同生命周期。
6. 所有硬件读取都做了**降级**：无 nvidia-smi / 无 psutil / 超时 → 返回 None 并打 warning，
   绝不阻塞任务执行（REDUN-01 关键依赖降级链）。
7. **情报来源**（2026-09 检索）：显卡 it/s 取自 2026 年公开基准表
   （RTX 5090：SD1.5 ≈95 it/s / SDXL ≈43 it/s / Flux ≈19 it/s；RTX 1660 Ti 无 Tensor
   Core，按同表方法论推算 SD1.5 ≈6.5 it/s / SDXL ≈2.0 it/s），与项目内 1660 Ti 实测
   （480p~768p 单张 60~80s）互相印证；折旧口径参考服务器 TCO / 折旧摊销的通行做法。
"""

import logging
import os
import shutil
import subprocess
import threading
import time

logger = logging.getLogger(__name__)

# ======================================================================
# 基准与系数（均可通过环境变量覆盖，便于换机后校准）
# ======================================================================

#: RTX 5090 标准主机（用户指定的评估标尺）
REFERENCE_HOST = {
    "name": "RTX 5090 标准主机",
    "gpu_name": "GeForce RTX 5090",
    "gpu_tgp_w": 575.0,   # 公版 TGP
    "cpu_pl_w": 125.0,    # 桌面旗舰 PL1
    "misc_w": 75.0,       # 主板 / 内存条 / 风扇 / 固态等
}


def reference_host_power_w():
    """5090 标准主机满配总功率（W）。"""
    env = os.getenv("MANJU_REF_HOST_W")
    if env:
        try:
            return float(env)
        except ValueError:
            pass
    return REFERENCE_HOST["gpu_tgp_w"] + REFERENCE_HOST["cpu_pl_w"] + REFERENCE_HOST["misc_w"]


#: 电价（元 / kWh），用于把电量折算成电费
ELEC_PRICE = float(os.getenv("MANJU_ELEC_PRICE", "0.6"))
#: 整机基础功耗（W）：主板 / 内存条 / 风扇 / 硬盘等，任务运行期恒定计入（与 REFERENCE_HOST 一致）
HOST_BASE_W = float(REFERENCE_HOST["misc_w"])


# ======================================================================
# 完整主机部件清单（硬件损耗折算的唯一口径）
# ----------------------------------------------------------------------
# 折旧率 = 购置价 ÷（设计寿命年数 × 8760 小时）→「元 / 可运行小时」。
# 口径与云主机「按时计费」一致：机器买了就老了，跑得越久摊得越薄；
# 单任务损耗 = 折旧率 × 应力系数 × 任务耗时。绝不用「台数/功率」替代这条主线。
# ======================================================================

def _part(name, price_yuan, years, kind, spec=""):
    life_h = float(years) * 8760.0
    return {
        "name": name,
        "kind": kind,
        "spec": spec,
        "price_yuan": float(price_yuan),
        "life_years": float(years),
        "life_h": round(life_h, 1),
        "hourly_yuan": round(float(price_yuan) / life_h, 6),
    }


#: RTX 5090 标准主机 —— 完整配置（显卡 / CPU / 内存条 / 硬盘 / 主板 / 电源 / 散热 / 机箱）
REFERENCE_PARTS = [
    _part("RTX 5090 显卡", 16500, 5, "gpu", "32GB GDDR7 · TGP 575W"),
    _part("旗舰桌面 CPU", 3600, 6, "cpu", "8P+16E · PL1 125W"),
    _part("DDR5 64GB 内存条", 1800, 10, "ram", "6000MT/s ×2"),
    _part("4TB NVMe 固态盘", 2300, 5, "disk", "TBW 2400TB", ),
    _part("Z790 级主板", 2200, 7, "board", "PCIe 5.0 ×16"),
    _part("1200W 白金电源", 1300, 8, "psu", "80PLUS Platinum"),
    _part("360 一体式水冷", 700, 5, "cool", ""),
    _part("机箱 + 机箱风扇", 500, 10, "case", ""),
]

#: 参考 SSD 的写入总寿命（TBW，TB）——用于折算存储写入损耗
REFERENCE_SSD_TBW_TB = 2400.0


#: 显卡知识库：公开基准 it/s（2026 年检索）+ 公开规格。
#: 未收录的显卡按「最接近的档位」匹配，匹配不到用 DEFAULT_GPU。
GPU_DB = [
    {"match": ("5090",), "name": "NVIDIA GeForce RTX 5090", "price_yuan": 16500,
     "years": 5, "tgp_w": 575.0,
     "its": {"sd15": 95.0, "sdxl": 43.0, "flux": 19.0}},
    {"match": ("4090",), "name": "NVIDIA GeForce RTX 4090", "price_yuan": 13000,
     "years": 5, "tgp_w": 450.0,
     "its": {"sd15": 70.0, "sdxl": 31.0, "flux": 13.0}},
    {"match": ("3090",), "name": "NVIDIA GeForce RTX 3090", "price_yuan": 7000,
     "years": 5, "tgp_w": 350.0,
     "its": {"sd15": 42.0, "sdxl": 17.0, "flux": 6.5}},
    {"match": ("3070", "3060 ti", "2080"), "name": "NVIDIA RTX 3070/3060Ti 级", "price_yuan": 3000,
     "years": 5, "tgp_w": 220.0,
     "its": {"sd15": 30.0, "sdxl": 12.0, "flux": 4.2}},
    {"match": ("1660 ti", "1660ti", "1660 super", "1660"), "name": "NVIDIA GeForce GTX 1660 Ti",
     "price_yuan": 2200, "years": 5, "tgp_w": 120.0,
     "its": {"sd15": 6.5, "sdxl": 2.0, "flux": 0.35}},
    {"match": ("1650", "1060", "1050"), "name": "NVIDIA GTX 1650/1060 级", "price_yuan": 1400,
     "years": 5, "tgp_w": 100.0,
     "its": {"sd15": 4.5, "sdxl": 1.3, "flux": 0.2}},
]
DEFAULT_GPU = {"name": "未知显卡", "price_yuan": 2000, "years": 5, "tgp_w": 150.0,
               "its": {"sd15": 6.0, "sdxl": 2.0, "flux": 0.35}}


def _pick_gpu(raw_name, db):
    """按显卡名匹配知识库（大小写不敏感的子串匹配）。"""
    low = (raw_name or "").lower()
    for g in db:
        if any(k in low for k in g["match"]):
            return dict(g)
    return dict(DEFAULT_GPU)


#: CPU 知识库：perf_index 为相对性能指数（Haswell 4C/8T ≈ 100，仅用于 CPU 部分耗时缩放）
CPU_DB = [
    {"match": ("i9-", "ultra 9", "ryzen 9", "i7-1", "i7-14", "i5-14", "i7-13", "i5-13",
               "ryzen 7 7", "ryzen 7 9"), "name": "现代 8 核以上桌面 CPU",
     "price_yuan": 3000, "years": 6, "pl_w": 125.0, "perf_index": 320.0},
    {"match": ("i7-4", "i5-4", "e3-12", "xeon e3-12"), "name": "Intel Haswell 4 核 8 线程",
     "price_yuan": 450, "years": 6, "pl_w": 84.0, "perf_index": 100.0},
    {"match": ("i5-", "i3-", "ryzen 5", "ryzen 3"), "name": "主流 4~6 核桌面 CPU",
     "price_yuan": 900, "years": 6, "pl_w": 105.0, "perf_index": 150.0},
]
DEFAULT_CPU = {"name": "未知处理器", "price_yuan": 900, "years": 6, "pl_w": 95.0,
               "perf_index": 120.0}

#: 5090 标准主机搭配的旗舰 CPU（与 CPU_DB[0] 同档，显式固定避免被模糊匹配带偏）
REFERENCE_CPU = {"name": "旗舰桌面 CPU", "price_yuan": 3600, "years": 6, "pl_w": 125.0,
                 "perf_index": 320.0}


def _pick_cpu(raw_name):
    low = (raw_name or "").lower()
    for c in CPU_DB:
        if any(k in low for k in c["match"]):
            return dict(c)
    return dict(DEFAULT_CPU)


_local_cpu_name_cache = {"name": None}


def local_cpu_name():
    """本机 CPU 型号（Windows 读注册表 ProcessorNameString；失败回退 platform）。"""
    if _local_cpu_name_cache["name"] is not None:
        return _local_cpu_name_cache["name"]
    name = ""
    try:  # Windows 注册表最准（platform.processor() 只给 "Intel64 Family 6 …" 这类族名）
        import winreg  # noqa: PLC0415
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            name = str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
    except Exception:
        try:
            import platform  # noqa: PLC0415
            name = (platform.processor() or "").strip()
        except Exception:
            name = ""
    _local_cpu_name_cache["name"] = name
    return name


def local_ram_gb():
    try:
        import psutil  # noqa: PLC0415
        return round(psutil.virtual_memory().total / 1073741824.0, 1)
    except Exception as e:
        logger.warning("psutil 不可用，本机内存容量取默认 16GB: %s", e)
        return 16.0


def local_disk_part():
    """本机系统盘档位（拿不到容量时用保守默认 512GB SSD）。"""
    try:
        import psutil  # noqa: PLC0415
        root = os.environ.get("SystemDrive", "C:") + "\\"
        for p in psutil.disk_partitions(all=False):
            if p.mountpoint.upper().startswith(root.upper()):
                total_gb = psutil.disk_usage(p.mountpoint).total / 1073741824.0
                if total_gb >= 2000:
                    return _part("2TB 以上 NVMe 固态盘", 1600, 5, "disk", "系统 + 模型盘")
                if total_gb >= 900:
                    return _part("1TB NVMe 固态盘", 900, 5, "disk", "系统 + 模型盘")
                return _part("512GB 固态盘", 400, 5, "disk", "系统 + 模型盘")
    except Exception as e:
        logger.warning("读取系统盘容量失败，按 512GB 固态盘估算: %s", e)
    return _part("512GB 固态盘", 400, 5, "disk", "系统 + 模型盘")


_local_host_cache = {"value": None}


def local_host_parts():
    """本机完整主机部件清单（含显卡 / CPU / 内存 / 硬盘 / 主板 / 电源 / 散热 / 机箱）。

    与 5090 标准主机**同结构**，这样才能做部件级对照。识别不到的部分用同档位默认值，
    并在返回的 `detected` 里标注哪些是自动识别的（诚实标注，不假装精确）。
    """
    if _local_host_cache["value"] is not None:
        return _local_host_cache["value"]
    gpu_raw = gpu_name() or ""
    g = _pick_gpu(gpu_raw, GPU_DB)
    if g["name"] == DEFAULT_GPU["name"] and gpu_raw:
        g["name"] = gpu_raw
    limit = gpu_power_limit_w()
    if limit:  # 实测功耗墙优先（用户可能改过 GAIN/功耗墙）
        g["tgp_w"] = float(limit)
    c = _pick_cpu(local_cpu_name())
    ram_gb = local_ram_gb()
    ram_part = _part("DDR 内存条 %dGB" % int(round(ram_gb)), max(120.0, ram_gb * 18.0), 10, "ram",
                     "%.0fGB" % ram_gb)
    parts = [
        _part(g["name"], g["price_yuan"], g["years"], "gpu",
              "TGP %.0fW" % g["tgp_w"]),
        _part(c["name"], c["price_yuan"], c["years"], "cpu", "PL1 %.0fW" % c["pl_w"]),
        ram_part,
        local_disk_part(),
        _part("本机主板", 800, 7, "board", ""),
        _part("本机电源", 500, 8, "psu", ""),
        _part("CPU 散热器", 200, 5, "cool", ""),
        _part("机箱 + 机箱风扇", 200, 10, "case", ""),
    ]
    info = {
        "kind": "local",
        "gpu_name": g["name"],
        "gpu_raw": gpu_raw,
        "cpu_name": c["name"],
        "cpu_raw": local_cpu_name(),
        "ram_gb": ram_gb,
        "parts": parts,
        "hourly_yuan": host_hourly_yuan(parts),
        "peak_power_w": round(float(g["tgp_w"]) + float(c["pl_w"]) + HOST_BASE_W, 1),
        "gpu_its": g["its"],
        "cpu_perf_index": c["perf_index"],
        "_ssd_tbw_tb": 600.0,
        "_gpu_life_h": float(g["years"]) * 8760.0,
        "_cpu_life_h": float(c["years"]) * 8760.0,
    }
    _local_host_cache["value"] = info
    return info


def default_resource_config():
    """5090 标准主机对标配置的「出厂默认」（与 REFERENCE_HOST / REFERENCE_PARTS / ELEC_PRICE 一致）。

    用户可在设置页覆盖：电价、主机名、各部件购置价/寿命/功率、硬盘 TBW。设置页写入
    settings 表 key=resourceEnergy 即覆盖；此函数是唯一真相源的默认值，端点读取时与已存
    配置合并（见 merge_resource_config）。
    """
    return {
        "elec_price": ELEC_PRICE,
        "ref_host": {
            "name": REFERENCE_HOST["name"],
            "gpu_name": REFERENCE_HOST["gpu_name"],
            "gpu_tgp_w": REFERENCE_HOST["gpu_tgp_w"],
            "cpu_pl_w": REFERENCE_HOST["cpu_pl_w"],
            "misc_w": REFERENCE_HOST["misc_w"],
            "parts": [dict(p) for p in REFERENCE_PARTS],
        },
    }


def merge_resource_config(saved):
    """把用户保存的配置与默认合并，补齐缺失字段并做基础校验（防脏数据导致首页崩溃）。"""
    cfg = default_resource_config()
    if isinstance(saved, dict):
        try:
            v = float(saved.get("elec_price", cfg["elec_price"]))
            if v > 0:
                cfg["elec_price"] = v
        except (TypeError, ValueError):
            pass
        rh = saved.get("ref_host") or {}
        if isinstance(rh, dict):
            for k in ("name", "gpu_name"):
                if isinstance(rh.get(k), str) and rh[k].strip():
                    cfg["ref_host"][k] = rh[k].strip()
            for num_k in ("gpu_tgp_w", "cpu_pl_w", "misc_w"):
                try:
                    cfg["ref_host"][num_k] = float(rh.get(num_k, cfg["ref_host"][num_k]))
                except (TypeError, ValueError):
                    pass
            saved_parts = rh.get("parts") or []
            if isinstance(saved_parts, list):
                by_kind = {p["kind"]: p for p in saved_parts
                           if isinstance(p, dict) and p.get("kind") in {pp["kind"] for pp in REFERENCE_PARTS}}
                new_parts = []
                for dp in REFERENCE_PARTS:
                    sp = by_kind.get(dp["kind"], {})
                    name = sp.get("name") if isinstance(sp.get("name"), str) and sp["name"].strip() else dp["name"]
                    try:
                        price = float(sp.get("price_yuan", dp["price_yuan"]))
                    except (TypeError, ValueError):
                        price = float(dp["price_yuan"])
                    try:
                        years = float(sp.get("life_years", dp["life_years"]))
                    except (TypeError, ValueError):
                        years = float(dp["life_years"])
                    spec = sp.get("spec") if isinstance(sp.get("spec"), str) else dp.get("spec", "")
                    part = {"kind": dp["kind"], "name": name, "price_yuan": price,
                            "life_years": years, "spec": spec}
                    if dp["kind"] == "disk":
                        try:
                            part["tbw_tb"] = float(sp.get("tbw_tb", REFERENCE_SSD_TBW_TB))
                        except (TypeError, ValueError):
                            part["tbw_tb"] = REFERENCE_SSD_TBW_TB
                    new_parts.append(part)
                cfg["ref_host"]["parts"] = new_parts
    if cfg["elec_price"] <= 0:
        cfg["elec_price"] = ELEC_PRICE
    return cfg


def reference_host_from_config(cfg):
    """从配置构建 5090 标准主机的「主机级元信息」（与 local_host_parts 同结构），供对比与展示。"""
    rh = cfg["ref_host"]
    gpu_tgp = float(rh.get("gpu_tgp_w") or REFERENCE_HOST["gpu_tgp_w"])
    cpu_pl = float(rh.get("cpu_pl_w") or REFERENCE_HOST["cpu_pl_w"])
    misc_w = float(rh.get("misc_w") or REFERENCE_HOST["misc_w"])
    parts, ssd_tbw = [], REFERENCE_SSD_TBW_TB
    gpu_years, cpu_years = 5.0, 6.0
    for p in rh.get("parts") or []:
        kind = p.get("kind")
        part = _part(p.get("name", ""), float(p.get("price_yuan") or 0.0),
                     float(p.get("life_years") or 5.0), kind, p.get("spec", ""))
        if kind == "gpu":
            gpu_years = float(p.get("life_years") or 5.0)
        elif kind == "cpu":
            cpu_years = float(p.get("life_years") or 6.0)
        elif kind == "disk":
            ssd_tbw = float(p.get("tbw_tb") or REFERENCE_SSD_TBW_TB)
            part["tbw_tb"] = ssd_tbw
        parts.append(part)
    return {
        "kind": "reference",
        "gpu_name": rh.get("gpu_name") or REFERENCE_HOST["gpu_name"],
        "parts": parts,
        "hourly_yuan": host_hourly_yuan(parts),
        "gpu_its": _pick_gpu("5090", GPU_DB)["its"],
        "cpu_perf_index": REFERENCE_CPU["perf_index"],
        "peak_power_w": round(gpu_tgp + cpu_pl + misc_w, 1),
        "_ssd_tbw_tb": ssd_tbw,
        "_gpu_life_h": gpu_years * 8760.0,
        "_cpu_life_h": cpu_years * 8760.0,
        "gpu_tgp_w": gpu_tgp,
        "cpu_pl_w": cpu_pl,
        "misc_w": misc_w,
        "name": rh.get("name") or REFERENCE_HOST["name"],
    }


def reference_host_meta():
    """5090 标准主机主机级元信息（部件 / 折旧率 / 峰值功率），与 local_host_parts 同结构。"""
    return reference_host_from_config(default_resource_config())


def host_hourly_yuan(parts):
    """整机折旧率（元 / 可运行小时）= Σ 部件 单价 ÷（寿命年 × 8760h）。"""
    return round(sum(float(p.get("hourly_yuan") or 0.0) for p in (parts or [])), 6)


#: 硬件「应力系数」：空转也在老化，满载热应力加速（Arrhenius 温度经验的线性近似）
def _stress(kind, busy):
    if kind == "gpu":
        return 0.5 + 1.5 * max(0.0, min(1.0, busy))
    if kind == "cpu":
        return 0.7 + 0.6 * max(0.0, min(1.0, busy))
    return 1.0


def _disk_wear_yuan(parts, disk_mb, tbw_tb):
    """存储写入损耗（元）= 写入 TB ÷ TBW × SSD 单价（图片/视频写入量真实计入）。"""
    if not disk_mb or not tbw_tb:
        return 0.0
    price = 0.0
    for p in parts or []:
        if p.get("kind") == "disk":
            price = float(p.get("price_yuan") or 0.0)
            break
    if not price:
        return 0.0
    tb = float(disk_mb) / 1048576.0  # MB → TB
    return tb / float(tbw_tb) * price


def host_wear(host, duration_s, gpu_busy, cpu_busy, disk_mb=0.0):
    """整机硬件损耗（元）与显卡寿命消耗（‰）。

    · 折旧摊销：Σ 部件折旧率 × 应力系数 × 耗时
    · 存储写入：写入量 ÷ TBW × SSD 单价
    · 显卡寿命消耗（‰）= 耗时(h) × GPU 应力 ÷ GPU 寿命(h) × 1000
    """
    dur_h = max(0.0, float(duration_s or 0)) / 3600.0
    dep = 0.0
    for p in host.get("parts") or []:
        dep += float(p.get("hourly_yuan") or 0.0) * _stress(p.get("kind"), gpu_busy if p.get("kind") == "gpu" else cpu_busy) * dur_h
    disk = _disk_wear_yuan(host.get("parts"), disk_mb, host.get("_ssd_tbw_tb"))
    gpu_life_h = float(host.get("_gpu_life_h") or (5 * 8760))
    gpu_life_pct = dur_h * _stress("gpu", gpu_busy) / gpu_life_h * 1000.0
    return {
        "wear_yuan": round(dep + disk, 6),          # 硬件损耗合计（元）
        "depreciation_yuan": round(dep, 6),         # 其中折旧摊销
        "disk_wear_yuan": round(disk, 8),           # 其中存储写入损耗
        "gpu_life_pct": round(gpu_life_pct, 6),     # 显卡寿命消耗（‰）
    }
#: 本机 CPU 估算 TDP（W）：psutil 拿不到 TDP，用可配置系数近似（默认桌面级 95W）
CPU_TDP_W = float(os.getenv("MANJU_CPU_TDP_W", "95"))
#: 内存功耗系数（W/GB）：DDR4/DDR5 整条平均约 0.3~0.4 W/GB
RAM_W_PER_GB = float(os.getenv("MANJU_RAM_W_PER_GB", "0.35"))
#: 显卡功耗读取失败时的兜底比例（按 power.limit 折算）
GPU_FALLBACK_RATIO = 0.8
#: 采样间隔（秒）
SAMPLE_INTERVAL = float(os.getenv("MANJU_ENERGY_SAMPLE_INTERVAL", "1.5"))
#: 单次 nvidia-smi 超时（REDUN-05：显式超时）
SMI_TIMEOUT = 3.0

#: 存量任务回退档位：kind -> (gpu 忙碌系数, cpu 忙碌系数, 内存占用 GB)
FALLBACK_PROFILE = {
    "image": (0.70, 0.45, 8.0),       # 文生图 / 图生图（本地 ComfyUI）
    "workflow": (0.78, 0.48, 10.0),   # 导入工作流（高清放大等）
    "generation": (0.88, 0.50, 12.0),  # 视频 / 语音管线
    "synthesis": (0.35, 0.80, 6.0),   # 成片合成：偏 CPU / IO
}
DEFAULT_PROFILE = (0.70, 0.45, 8.0)


# ======================================================================
# 硬件读数
# ======================================================================

_smi_path_cache = {"path": None, "checked": False}
_gpu_name_cache = {"name": ""}


def _nvidia_smi_path():
    if not _smi_path_cache["checked"]:
        _smi_path_cache["path"] = shutil.which("nvidia-smi")
        _smi_path_cache["checked"] = True
    return _smi_path_cache["path"]


def gpu_snapshot():
    """读取显卡实时指标；不可用返回 None（降级，不抛错）。"""
    exe = _nvidia_smi_path()
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe, "--query-gpu=name,utilization.gpu,memory.used,memory.total,power.draw,power.limit",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=SMI_TIMEOUT,
        )
    except Exception as e:  # 超时 / 权限 / 驱动异常
        logger.warning("nvidia-smi 读取失败，显卡能耗按兜底系数估算: %s", e)
        return None
    if out.returncode != 0:
        logger.warning("nvidia-smi 退出码 %s，显卡能耗按兜底系数估算", out.returncode)
        return None
    line = (out.stdout or "").strip().splitlines()
    if not line:
        return None
    parts = [p.strip() for p in line[0].split(",")]
    if len(parts) < 6:
        return None
    try:
        name = parts[0]
        _gpu_name_cache["name"] = name
        return {
            "gpu_name": name,
            "gpu_util": float(parts[1]),
            "vram_mb": float(parts[2]),
            "vram_total_mb": float(parts[3]),
            "gpu_power_w": float(parts[4]),
            "gpu_power_limit_w": float(parts[5]),
        }
    except ValueError:
        return None


def gpu_name():
    """本机显卡名（有缓存；读不到返回空串）。"""
    if _gpu_name_cache["name"]:
        return _gpu_name_cache["name"]
    snap = gpu_snapshot()
    return snap["gpu_name"] if snap else ""


_limit_cache = {"value": None, "ts": 0.0}


def gpu_power_limit_w(ttl=60.0):
    """显卡功耗墙（W），带 TTL 缓存。

    存量任务回退估算会对每个历史任务算一次，若每次都 spawn nvidia-smi，
    190 个任务要 190 次子进程（约 10s+），故必须缓存（性能红线）。
    """
    now = time.time()
    if _limit_cache["value"] is not None and (now - _limit_cache["ts"]) < ttl:
        return _limit_cache["value"]
    g = gpu_snapshot()
    if g:
        _limit_cache["value"] = g["gpu_power_limit_w"]
        _limit_cache["ts"] = now
    return _limit_cache["value"]


def host_snapshot():
    """一次完整采样：CPU / 内存 / 显卡。任何一项不可用则该字段为 None。"""
    snap = {"ts": time.time(), "cpu_pct": None, "ram_gb": None,
            "gpu_util": None, "vram_mb": None, "gpu_power_w": None, "gpu_power_limit_w": None}
    try:
        import psutil  # 延迟导入：缺失时整机 CPU/内存采样降级
        snap["cpu_pct"] = float(psutil.cpu_percent(interval=None))
        snap["ram_gb"] = round(psutil.virtual_memory().used / 1073741824.0, 3)
    except Exception as e:
        logger.warning("psutil 不可用，CPU/内存能耗按兜底系数估算: %s", e)
    g = gpu_snapshot()
    if g:
        snap.update({k: g[k] for k in ("gpu_util", "vram_mb", "gpu_power_w", "gpu_power_limit_w")})
    return snap


# ======================================================================
# 功耗模型
# ======================================================================

def power_w(snap):
    """把一次采样折算成 (cpu_w, ram_w, gpu_w)。

    - 显卡：优先用实测 `power.draw`；读不到则按 `power.limit × 兜底比例` 估算。
    - CPU：`CPU_TDP_W × cpu_pct%`（psutil 拿不到 TDP，用可配置系数近似）。
    - 内存：`RAM_W_PER_GB × 已用 GB`。
    """
    cpu_pct = snap.get("cpu_pct")
    cpu_w = (CPU_TDP_W * (cpu_pct / 100.0)) if cpu_pct is not None else CPU_TDP_W * 0.5
    ram_gb = snap.get("ram_gb")
    ram_w = RAM_W_PER_GB * ram_gb if ram_gb is not None else 0.0
    gpu_w = snap.get("gpu_power_w")
    if gpu_w is None:
        limit = snap.get("gpu_power_limit_w")
        gpu_w = (limit * GPU_FALLBACK_RATIO) if limit else 0.0
    return max(0.0, cpu_w), max(0.0, ram_w), max(0.0, gpu_w)


class EnergySampler:
    """任务级能耗采样器：`with EnergySampler('image') as s: ...` → `s.result()`。

    后台线程按 `SAMPLE_INTERVAL` 采样，把功率对时间积分成 Wh（三分量）。
    采样失败不影响任务本身（所有异常都在线程内兜住并打 warning）。
    """

    def __init__(self, kind="image", interval=None):
        self.kind = kind if kind in FALLBACK_PROFILE else "image"
        self.interval = float(interval or SAMPLE_INTERVAL)
        self._stop = threading.Event()
        self._thread = None
        self._lock = threading.Lock()
        self.wh_gpu = 0.0
        self.wh_cpu = 0.0
        self.wh_ram = 0.0
        self.samples = 0
        self._last = None  # 上一次采样（用于梯形积分）
        self.gpu_peak_w = 0.0
        self.cpu_peak_pct = 0.0
        self.ram_peak_gb = 0.0
        self.vram_peak_mb = 0.0
        self.gpu_name = ""
        self.started_at = None

    # ---- 内部 ----
    def _integrate(self, prev, cur):
        dt = max(0.0, cur["ts"] - prev["ts"])
        if dt <= 0:
            return
        for comp, attr in (("gpu", "wh_gpu"), ("cpu", "wh_cpu"), ("ram", "wh_ram")):
            w = (prev["power"][comp] + cur["power"][comp]) / 2.0  # 梯形积分（比矩形更贴合波动）
            setattr(self, attr, getattr(self, attr) + w * dt / 3600.0)
        self.samples += 1

    def _loop(self):
        try:
            prev = self._take()
        except Exception:
            prev = None
        while not self._stop.wait(self.interval):
            try:
                cur = self._take()
                with self._lock:
                    if prev is not None:
                        self._integrate(prev, cur)
                prev = cur
            except Exception as e:  # 采样异常只影响能耗统计，不影响任务
                logger.warning("能耗采样异常（已跳过该次）: %s", e)
        with self._lock:
            if prev is not None and self._last is None:
                self._last = prev

    def _take(self):
        snap = host_snapshot()
        cpu_w, ram_w, gpu_w = power_w(snap)
        rec = {"ts": snap["ts"], "power": {"cpu": cpu_w, "ram": ram_w, "gpu": gpu_w}, "snap": snap}
        self.gpu_peak_w = max(self.gpu_peak_w, gpu_w)
        if snap.get("cpu_pct") is not None:
            self.cpu_peak_pct = max(self.cpu_peak_pct, snap["cpu_pct"])
        if snap.get("ram_gb") is not None:
            self.ram_peak_gb = max(self.ram_peak_gb, snap["ram_gb"])
        if snap.get("vram_mb") is not None:
            self.vram_peak_mb = max(self.vram_peak_mb, snap["vram_mb"])
        if not self.gpu_name:
            self.gpu_name = gpu_name()
        return rec

    # ---- 生命周期 ----
    def start(self):
        self.started_at = time.time()
        self._thread = threading.Thread(target=self._loop, name="energy-sampler", daemon=True)
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=max(2.0, self.interval * 2))
        return self.result()

    def __enter__(self):
        return self.start()

    def __exit__(self, exc_type, exc, tb):
        self.stop()
        return False

    # ---- 结果 ----
    def result(self):
        duration_s = max(0.0, (time.time() - self.started_at)) if self.started_at else 0.0
        wh_total = self.wh_gpu + self.wh_cpu + self.wh_ram
        return {
            "kind": self.kind,
            "duration_s": round(duration_s, 3),
            "wh_gpu": round(self.wh_gpu, 4),
            "wh_cpu": round(self.wh_cpu, 4),
            "wh_ram": round(self.wh_ram, 4),
            "wh_total": round(wh_total, 4),
            "avg_power_w": round(wh_total * 3600.0 / duration_s, 2) if duration_s > 0 else 0.0,
            "peak_power_w": round(self.gpu_peak_w + CPU_TDP_W, 2),
            "gpu_peak_w": round(self.gpu_peak_w, 2),
            "cpu_peak_pct": round(self.cpu_peak_pct, 1),
            "ram_peak_gb": round(self.ram_peak_gb, 2),
            "vram_peak_mb": round(self.vram_peak_mb, 1),
            "samples": self.samples,
            "gpu_name": self.gpu_name or gpu_name(),
            "source": "sampled",
        }


def estimate_energy(duration_s, kind="image"):
    """存量任务（无实测采样）按时长 × 档位系数估算电量。

    用同一套功率模型（CPU_TDP_W / RAM_W_PER_GB / 5090 基准无关），只是把
    「实测占用」换成「档位系数」，结果标注 source=estimated，绝不冒充实测。
    """
    gpu_busy, cpu_busy, ram_gb = FALLBACK_PROFILE.get(kind, DEFAULT_PROFILE)
    dur = max(0.0, float(duration_s or 0))
    limit = gpu_power_limit_w()  # 带 TTL 缓存，避免逐任务 spawn nvidia-smi
    gpu_w = (limit * gpu_busy) if limit else 0.0
    cpu_w = CPU_TDP_W * cpu_busy
    ram_w = RAM_W_PER_GB * ram_gb
    wh_gpu = gpu_w * dur / 3600.0
    wh_cpu = cpu_w * dur / 3600.0
    wh_ram = ram_w * dur / 3600.0
    total = wh_gpu + wh_cpu + wh_ram
    return {
        "kind": kind,
        "duration_s": round(dur, 3),
        "wh_gpu": round(wh_gpu, 4),
        "wh_cpu": round(wh_cpu, 4),
        "wh_ram": round(wh_ram, 4),
        "wh_total": round(total, 4),
        "avg_power_w": round(total * 3600.0 / dur, 2) if dur > 0 else 0.0,
        "peak_power_w": round(gpu_w + CPU_TDP_W, 2),
        "gpu_peak_w": round(gpu_w, 2),
        "cpu_peak_pct": round(cpu_busy * 100.0, 1),
        "ram_peak_gb": round(ram_gb, 2),
        "vram_peak_mb": 0.0,
        "samples": 0,
        "gpu_name": gpu_name(),
        "source": "estimated",
    }


# ======================================================================
# 逐任务对比：本机 vs 5090 标准主机（耗时 / 电量 / 硬件损耗 / 成本）
# ======================================================================

#: 任务档位：GPU/CPU 占比 + GPU 缩放系数（越偏「搬运/编解码」越难靠算力加速）
#: · gpu_frac / cpu_frac：任务耗时里 GPU / CPU 主导的比例，余下为 IO / 排队 / 加载
#: · gpu_scale：该场景对 it/s 基准差距的兑现程度（放大/编解码类 < 1.0）
#: · disk_mb：单任务落盘写入量估算（用于存储写入损耗）
WORKLOAD_PROFILE = {
    "image": {"label": "文生图 / 图生图", "tier": "sd15", "gpu_frac": 0.88, "cpu_frac": 0.07,
              "gpu_scale": 1.00, "disk_mb": 16.0},
    "workflow": {"label": "导入工作流（放大 / 重绘）", "tier": "sd15", "gpu_frac": 0.80,
                 "cpu_frac": 0.12, "gpu_scale": 0.62, "disk_mb": 64.0},
    "generation": {"label": "视频 / 语音生成", "tier": "sdxl", "gpu_frac": 0.90, "cpu_frac": 0.06,
                   "gpu_scale": 0.45, "disk_mb": 160.0},
    "synthesis": {"label": "成片合成", "tier": "sd15", "gpu_frac": 0.25, "cpu_frac": 0.60,
                  "gpu_scale": 0.30, "disk_mb": 512.0},
}
DEFAULT_WORKLOAD = WORKLOAD_PROFILE["image"]


def workload_profile(kind):
    return WORKLOAD_PROFILE.get(kind, DEFAULT_WORKLOAD)


def _busy(kind):
    """档位忙碌系数（与 FALLBACK_PROFILE 同源，保证两侧口径一致）。"""
    gpu_busy, cpu_busy, _ram = FALLBACK_PROFILE.get(kind, DEFAULT_PROFILE)
    return gpu_busy, cpu_busy


def speedups(kind, local_host=None, ref_host=None):
    """(GPU 加速比, CPU 加速比)。GPU 比来自公开基准 it/s，CPU 比来自相对性能指数。"""
    prof = workload_profile(kind)
    lh = local_host or local_host_parts()
    rh = ref_host or reference_host_meta()
    tier = prof.get("tier") or "sd15"
    l_it = float((lh.get("gpu_its") or {}).get(tier) or (lh.get("gpu_its") or {}).get("sd15") or 1.0)
    r_it = float((rh.get("gpu_its") or {}).get(tier) or (rh.get("gpu_its") or {}).get("sd15") or 1.0)
    s_gpu = max(1.0, (r_it / max(1e-6, l_it)) * float(prof.get("gpu_scale") or 1.0))
    s_cpu = max(1.0, float(rh.get("cpu_perf_index") or 1.0) / max(1e-6, float(lh.get("cpu_perf_index") or 1.0)))
    return round(s_gpu, 4), round(s_cpu, 4)


def reference_task(kind, duration_s, local_host=None, ref_host=None, elec_price=None):
    """5090 标准主机执行**同一个任务**的耗时 / 电量 / 损耗。

    · 耗时：本机耗时按档位占比拆分，GPU 部分 ÷ 加速比、CPU 部分 ÷ CPU 比、IO 部分不加速；
    · 电量：5090 主机在同样负载下功率更高（TGP 575W），但任务更快结束 → 功率 × 更短耗时；
    · 损耗：用同一套 `host_wear`，只是换成 5090 整机的部件折旧率与更短的耗时。
    """
    lh = local_host or local_host_parts()
    rh = ref_host or reference_host_meta()
    prof = workload_profile(kind)
    gpu_frac = float(prof.get("gpu_frac") or 0.0)
    cpu_frac = float(prof.get("cpu_frac") or 0.0)
    io_frac = max(0.0, 1.0 - gpu_frac - cpu_frac)
    s_gpu, s_cpu = speedups(kind, lh, rh)
    ratio = gpu_frac / s_gpu + cpu_frac / s_cpu + io_frac
    dur = max(0.0, float(duration_s or 0))
    t_ref = dur * ratio
    gpu_busy, cpu_busy = _busy(kind)
    gpu_w = float(rh.get("gpu_tgp_w") or REFERENCE_HOST["gpu_tgp_w"]) * gpu_busy
    cpu_w = float(rh.get("cpu_pl_w") or REFERENCE_HOST["cpu_pl_w"]) * cpu_busy
    misc_w = float(rh.get("misc_w") or HOST_BASE_W)
    wh_total = (gpu_w + cpu_w + misc_w) * t_ref / 3600.0
    wear = host_wear(rh, t_ref, gpu_busy, cpu_busy, prof.get("disk_mb") or 0.0)
    power_yuan = _yuan(wh_total, elec_price)
    return {
        "duration_s": round(t_ref, 3),
        "speedup": round(dur / t_ref, 3) if t_ref > 0 else 0.0,
        "wh_total": round(wh_total, 4),
        "wh_gpu": round(gpu_w * t_ref / 3600.0, 4),
        "wh_cpu": round(cpu_w * t_ref / 3600.0, 4),
        "wh_misc": round(misc_w * t_ref / 3600.0, 4),
        "avg_power_w": round((gpu_w + cpu_w + misc_w) if t_ref > 0 else 0.0, 2),
        "peak_power_w": round(float(rh.get("peak_power_w") or reference_host_power_w()), 2),
        "gpu_speedup": s_gpu,
        "cpu_speedup": s_cpu,
        "source": "modeled",
        "power_yuan": power_yuan,
        "cost_yuan": round(wear["wear_yuan"] + power_yuan, 6),
        **wear,
    }


def local_task(kind, duration_s, energy, local_host=None, elec_price=None):
    """本机任务侧的同一套口径（耗时 / 电量 / 损耗 / 成本），用于与 5090 侧逐项相减。"""
    lh = local_host or local_host_parts()
    prof = workload_profile(kind)
    gpu_busy, cpu_busy = _busy(kind)
    dur = float(duration_s or 0.0)
    e = energy or {}
    wh_total = float(e.get("wh_total") or 0.0)
    wear = host_wear(lh, dur, gpu_busy, cpu_busy, prof.get("disk_mb") or 0.0)
    limit = gpu_power_limit_w()
    peak = float(e.get("peak_power_w") or 0.0)
    if not peak and limit:
        peak = limit * gpu_busy + float(CPU_TDP_W) * cpu_busy + HOST_BASE_W
    power_yuan = _yuan(wh_total, elec_price)
    return {
        "duration_s": round(dur, 3),
        "wh_total": round(wh_total, 4),
        "wh_gpu": round(float(e.get("wh_gpu") or 0.0), 4),
        "wh_cpu": round(float(e.get("wh_cpu") or 0.0), 4),
        "wh_ram": round(float(e.get("wh_ram") or 0.0), 4),
        "avg_power_w": round(float(e.get("avg_power_w") or 0.0), 2),
        "peak_power_w": round(peak, 2),
        "source": e.get("source") or "sampled",
        "power_yuan": power_yuan,
        "cost_yuan": round(wear["wear_yuan"] + power_yuan, 6),
        **wear,
    }


def task_compare(kind, duration_s, energy):
    """单个任务的双侧对比（本机 / 5090 标准主机）。"""
    loc = local_task(kind, duration_s, energy)
    ref = reference_task(kind, duration_s)
    out = {"kind": kind, "kind_label": workload_profile(kind)["label"], "local": loc, "ref": ref}
    out["delta"] = _delta(loc, ref)
    return out


def _yuan(wh, price=None):
    return round(float(wh or 0.0) / 1000.0 * (ELEC_PRICE if price is None else price), 8)


def _delta(loc, ref, elec_price=None):
    """5090 侧相对本机侧的差值（正数 = 5090 更省 / 更快）。"""
    l_power = _yuan(loc.get("wh_total"), elec_price)
    r_power = _yuan(ref.get("wh_total"), elec_price)
    l_cost = float(loc.get("wear_yuan") or 0.0) + l_power
    r_cost = float(ref.get("wear_yuan") or 0.0) + r_power
    l_dur = float(loc.get("duration_s") or 0.0)
    r_dur = float(ref.get("duration_s") or 0.0)
    return {
        "duration_s": round(l_dur - r_dur, 3),                 # 省下的耗时（秒）
        "duration_factor": round(l_dur / r_dur, 3) if r_dur > 0 else 0.0,   # 快多少倍
        "wh_total": round(float(loc.get("wh_total") or 0.0) - float(ref.get("wh_total") or 0.0), 4),
        "wear_yuan": round(float(loc.get("wear_yuan") or 0.0) - float(ref.get("wear_yuan") or 0.0), 6),
        "power_yuan": round(l_power - r_power, 8),
        "cost_yuan": round(l_cost - r_cost, 6),
        "gpu_life_pct": round(float(loc.get("gpu_life_pct") or 0.0) - float(ref.get("gpu_life_pct") or 0.0), 6),
    }


def _blank_side():
    return {"tasks": 0, "duration_s": 0.0, "wh_total": 0.0, "wear_yuan": 0.0,
            "power_yuan": 0.0, "cost_yuan": 0.0, "gpu_life_pct": 0.0, "peak_power_w": 0.0}


def _accumulate(side, one):
    side["tasks"] += 1
    side["duration_s"] += float(one.get("duration_s") or 0.0)
    side["wh_total"] += float(one.get("wh_total") or 0.0)
    side["wear_yuan"] += float(one.get("wear_yuan") or 0.0)
    side["gpu_life_pct"] += float(one.get("gpu_life_pct") or 0.0)
    side["peak_power_w"] = max(side["peak_power_w"], float(one.get("peak_power_w") or 0.0))


def _finalize(side, elec_price=None):
    side["power_yuan"] = _yuan(side["wh_total"], elec_price)
    side["cost_yuan"] = round(side["wear_yuan"] + side["power_yuan"], 6)
    n = side["tasks"] or 0
    side["avg_duration_s"] = round(side["duration_s"] / n, 2) if n else 0.0
    side["avg_wh"] = round(side["wh_total"] / n, 4) if n else 0.0
    side["avg_wear_yuan"] = round(side["wear_yuan"] / n, 6) if n else 0.0
    side["avg_cost_yuan"] = round(side["cost_yuan"] / n, 6) if n else 0.0
    for k in ("duration_s", "wh_total", "wear_yuan", "cost_yuan"):
        side[k] = round(side[k], 6)
    side["gpu_life_pct"] = round(side["gpu_life_pct"], 6)
    side["peak_power_w"] = round(side["peak_power_w"], 2)
    return side


def build_compare(task_rows, hosts=None, elec_price=None):
    """把逐任务行聚合成「本机 vs 5090 标准主机」的区间对比。

    task_rows: [(task_id, created_ts, kind, duration_s, energy_dict_or_None, label)]
    返回 {tasks_total, tasks_shown, local, ref, delta, by_kind, tasks}
    """
    lh, rh = (hosts or (None, None))
    lh = lh or local_host_parts()
    rh = rh or reference_host_meta()
    elec_price = ELEC_PRICE if elec_price is None else elec_price
    local_side, ref_side = _blank_side(), _blank_side()
    by_kind, items = {}, []
    for tid, created, kind, dur, energy, label in task_rows:
        loc = local_task(kind, dur, energy, lh, elec_price)
        ref = reference_task(kind, dur, lh, rh, elec_price)
        _accumulate(local_side, loc)
        _accumulate(ref_side, ref)
        g = by_kind.setdefault(kind, {"kind": kind, "kind_label": workload_profile(kind)["label"],
                                     "local": _blank_side(), "ref": _blank_side()})
        _accumulate(g["local"], loc)
        _accumulate(g["ref"], ref)
        items.append({
            "task_id": tid,
            "created_at": int(created or 0),
            "label": label or workload_profile(kind)["label"],
            "kind": kind,
            "kind_label": workload_profile(kind)["label"],
            "local": loc,
            "ref": ref,
            "delta": _delta(loc, ref, elec_price),
        })
    items.sort(key=lambda x: x["created_at"], reverse=True)
    local_side = _finalize(local_side, elec_price)
    ref_side = _finalize(ref_side, elec_price)
    return {
        "local": local_side,
        "ref": ref_side,
        "delta": _delta(local_side, ref_side, elec_price),
        "elec_price": elec_price,
        "by_kind": [
            {"kind": g["kind"], "kind_label": g["kind_label"],
             "local": _finalize(g["local"], elec_price), "ref": _finalize(g["ref"], elec_price)}
            for g in sorted(by_kind.values(), key=lambda x: -x["local"]["tasks"])
        ],
        "tasks": items,
    }


# ======================================================================
# 5090 基准评估
# ======================================================================

def equiv_5090(energy_wh, duration_s):
    """以 5090 标准主机为标尺评估：这批任务相当于几台 5090 主机在满载运行。

    口径 = 本机任务平均功率 / 5090 主机满配功率（默认 775W）。
    例：平均 210W → ≈ 0.27 台。duration_s 为区间内任务实测挂钟总时长。
    """
    ref = reference_host_power_w()
    if ref <= 0 or not duration_s or duration_s <= 0:
        return 0.0
    avg_w = float(energy_wh) * 3600.0 / float(duration_s)
    return round(avg_w / ref, 4)


def reference_info_from_config(cfg=None, ref_meta=None, local=None):
    """从配置构建 5090 标准主机基准信息（供前端展示评估口径：完整主机部件 + 折旧率 + 单价系数）。

    cfg/ref_meta/local 均可外部注入：端点读取 settings.resourceEnergy 后直接复用，避免重复计算。
    """
    cfg = cfg or default_resource_config()
    ref_host = ref_meta or reference_host_from_config(cfg)
    loc = local or local_host_parts()
    return {
        "name": ref_host["name"],
        "gpu_name": ref_host["gpu_name"],
        "gpu_tgp_w": ref_host["gpu_tgp_w"],
        "cpu_pl_w": ref_host["cpu_pl_w"],
        "misc_w": ref_host["misc_w"],
        "host_power_w": ref_host["peak_power_w"],
        "local_gpu": gpu_name(),
        "cpu_tdp_w": CPU_TDP_W,
        "ram_w_per_gb": RAM_W_PER_GB,
        "elec_price": cfg["elec_price"],
        # 对标整机（完整主机）的部件清单与折旧率 —— 前端「硬件损耗」口径的唯一来源
        "parts": ref_host["parts"],
        "hourly_yuan": ref_host["hourly_yuan"],
        "cpu_peak_w": ref_host["cpu_pl_w"],
        "host_peak_power_w": ref_host["peak_power_w"],
        # 本机整机（同结构），供前端并列展示「本机 vs 5090 标准主机」
        "local_host": {
            "gpu_name": loc["gpu_name"],
            "cpu_name": loc["cpu_name"],
            "ram_gb": loc["ram_gb"],
            "parts": loc["parts"],
            "hourly_yuan": loc["hourly_yuan"],
            "peak_power_w": loc["peak_power_w"],
        },
    }


def reference_info():
    """基准信息（供前端展示评估口径：完整主机部件 + 折旧率 + 单价系数）。"""
    return reference_info_from_config()


# ======================================================================
# 持久化：resource_task_energy（task_id 主键，与任务同生命周期）
# ======================================================================

def record_task_energy(conn, task_id, kind, res):
    """落库单任务电量（幂等：同 task_id 覆盖写）。失败只打日志，不影响任务主流程。"""
    if not task_id or not res:
        return False
    try:
        conn.execute(
            """INSERT OR REPLACE INTO resource_task_energy
               (task_id, kind, source, duration_s, wh_total, wh_gpu, wh_cpu, wh_ram,
                avg_power_w, gpu_peak_w, cpu_peak_pct, ram_peak_gb, vram_peak_mb,
                samples, gpu_name, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (task_id, kind, res.get("source") or "sampled", res.get("duration_s") or 0.0,
             res.get("wh_total") or 0.0, res.get("wh_gpu") or 0.0, res.get("wh_cpu") or 0.0,
             res.get("wh_ram") or 0.0, res.get("avg_power_w") or 0.0, res.get("gpu_peak_w") or 0.0,
             res.get("cpu_peak_pct") or 0.0, res.get("ram_peak_gb") or 0.0,
             res.get("vram_peak_mb") or 0.0, int(res.get("samples") or 0),
             res.get("gpu_name") or "", int(time.time())),
        )
        conn.commit()
        return True
    except Exception as e:
        logger.warning("任务能耗落库失败（不影响任务）: task=%s err=%s", task_id, e)
        return False


def load_task_energy(conn, task_ids):
    """批量读取任务电量：{task_id: row_dict}。表不存在时返回空字典（旧库容错）。"""
    ids = [t for t in (task_ids or []) if t]
    if not ids:
        return {}
    out = {}
    try:
        qmarks = ",".join("?" for _ in ids)
        cur = conn.execute(
            "SELECT * FROM resource_task_energy WHERE task_id IN (%s)" % qmarks, tuple(ids))
        for r in cur.fetchall():
            d = dict(r)
            out[d["task_id"]] = d
    except Exception as e:
        logger.warning("读取任务能耗失败（按估算回退）: %s", e)
    return out

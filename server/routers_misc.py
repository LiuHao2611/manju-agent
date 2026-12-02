# -*- coding: utf-8 -*-
"""资源库 / 首页 / 任务 / 系统 / 契约 / 设备等杂项路由。

从 server/routers.py 按功能拆出（2026-11-29）。
"""
from routers_core import (  # noqa: F401
    ApiError,
    FileResponse,
    Request,
    api,
    asyncio,
    estimate_credits,
    fetch_all,
    fetch_one,
    get_conn,
    get_setting,
    json,
    logger,
    ok,
    os,
    paginate,
    re,
    refund,
    routers_compiled,
    row_to_dict,
    subprocess,
    sys,
    threading,
    time,
    uid,
)
from routers_core import (  # noqa: F401  core 私有 helper（星号导入带不出来）
    _SERVER_DIR,
    __file__,
    _body,
    _first_image_url,
    _jload,
    _norm_err_msg,
    _resource_estimate,
    _sp,
)



# --- /tasks/{task_id}：覆盖编译版中反了的「找到任务反而报不存在」 ---
# 编译版（_vendor/routers_compiled.py:1539）写的是
#   `if t: raise ApiError('任务不存在')` —— 找到任务反而报错；前端 pollTask
# 永远拿到 400 → 即便任务实际已 succeeded 也被误判为「任务不存在」失败。
_TASK_DETAIL_PATH = "/tasks/{task_id}"
_TASK_DETAIL_FULL = (getattr(api, "prefix", "") or "") + _TASK_DETAIL_PATH
for _i in range(len(api.routes) - 1, -1, -1):
    if getattr(api.routes[_i], "path", None) == _TASK_DETAIL_FULL:
        del api.routes[_i]


@api.get(_TASK_DETAIL_PATH)
async def task_detail(task_id: str):
    """视频片段任务详情（前端 pollTask 轮询用）：查 generation_tasks + generation_logs。"""
    conn = get_conn()
    try:
        t = routers_compiled._clean(
            "generation_tasks",
            fetch_one(conn, "SELECT * FROM generation_tasks WHERE task_id=?", (task_id,)),
        )
        if not t:                                    # 编译版此处为 `if t: raise`（反了）
            raise ApiError("NOT_FOUND", "任务不存在")
        logs = fetch_all(
            conn,
            "SELECT * FROM generation_logs WHERE task_id=? ORDER BY created_at ASC",
            (task_id,),
        )
    finally:
        conn.close()
    return ok({"task": t, "logs": [row_to_dict(l) for l in logs]})


# --- settings: 修复 /settings 被旧实现占用为 Dify 配置的问题，改为读写 settings 表 ---
_SETTINGS_PATH = "/settings"
_SETTINGS_FULL = (getattr(api, "prefix", "") or "") + _SETTINGS_PATH
for _i in range(len(api.routes) - 1, -1, -1):
    _rp = getattr(api.routes[_i], "path", None)
    if _rp in (_SETTINGS_FULL, _SETTINGS_PATH):
        del api.routes[_i]


def _parse_setting_value(v):
    try:
        return json.loads(v)
    except Exception:
        return v


# 服务端内部配置键，不应作为用户设置暴露给设置页（如 Dify、内部开关等）
_INTERNAL_SETTING_PREFIXES = ("dify_",)


def _is_user_setting_key(k):
    return isinstance(k, str) and not k.startswith(_INTERNAL_SETTING_PREFIXES)


@api.get(_SETTINGS_PATH)
async def get_settings():
    """返回全部用户设置（key/value，value 自动 JSON 反序列化），过滤服务端内部配置。"""
    conn = get_conn()
    try:
        rows = fetch_all(conn, "SELECT key, value FROM settings")
        return ok({"settings": {r["key"]: _parse_setting_value(r["value"]) for r in rows if _is_user_setting_key(r["key"])}})
    finally:
        conn.close()


@api.patch(_SETTINGS_PATH)
async def update_settings(req: Request):
    """增量更新用户设置；请求体为 key/value 字典，value 会被 JSON 序列化存储。"""
    b = await _body(req)
    if not isinstance(b, dict):
        raise ApiError("INVALID_PARAMS", "请求体必须是对象")
    conn = get_conn()
    try:
        now = int(time.time())
        for k, v in b.items():
            if not _is_user_setting_key(k):
                continue
            try:
                stored = json.dumps(v, ensure_ascii=False)
            except Exception:
                stored = str(v)
            conn.execute(
                "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                (k, stored, now),
            )
        conn.commit()
        # comfy.root 变更立即失效 comfy_env 的 TTL 缓存（2026-09-25：缓存是为修
        # 历史列表每图开连接的慢查询，设置保存后须即时生效，不等 3s TTL）
        if "comfy.root" in b:
            try:
                from comfy_env import invalidate_comfy_root_cache
                invalidate_comfy_root_cache()
            except Exception:
                pass
        rows = fetch_all(conn, "SELECT key, value FROM settings")
        return ok({"settings": {r["key"]: _parse_setting_value(r["value"]) for r in rows if _is_user_setting_key(r["key"])}})
    finally:
        conn.close()


# ----------------------------------------------------------------------
# M2 资源注册表 · 能力维度声明 API（手册 §2.2 / §2.6）
# ----------------------------------------------------------------------

@api.get("/resource/catalog")
async def resource_catalog():
    """M2 资源注册表：模型/节点/LoRA 清单 + 各自声明实现的能力维度 + 首尾帧分级。

    在线（ComfyUI 可达）经 ResourceCatalog.refresh() 实时探测并标注；
    离线（ComfyUI 不可达）尽力从磁盘探测，仍无则回退到「已声明实现」清单，
    保证前端资源清单区始终可展示（不阻断；online 字段如实标注）。
    """
    from capabilities import all_dimensions, declared_implementations
    from intent_engine.resource_catalog import ResourceCatalog, annotate_catalog
    online = True
    cat = None
    try:
        rc = ResourceCatalog()
        await rc.refresh()
        cat = rc.catalog
    except Exception as e:
        online = False
        logger.warning("[resource/catalog] ComfyUI 探测失败，回退离线目录：%s", e)
        cat = {
            "checkpoints": [], "loras": [], "ip_adapters": [], "controlnets": [],
            "vaes": [], "video_models": [], "node_families": {}, "object_info": {},
        }
    # 离线也尝试磁盘探测（comfy_env 扫描）；标注 capabilities 后返回
    try:
        annotate_catalog(cat)
    except Exception as e:
        logger.warning("[resource/catalog] annotate 失败：%s", e)
    return ok({
        "online": online,
        "capability_dimensions": all_dimensions(),
        "models": (cat.get("checkpoints") or []) + (cat.get("video_models") or []),
        "ip_adapters": cat.get("ip_adapters") or [],
        "controlnets": cat.get("controlnets") or [],
        "loras": cat.get("loras") or [],
        "node_families": cat.get("node_families") or {},
        "declared_implementations": declared_implementations(),
    })


# ======================================================================
# 设备算力探测与能力分级（用户诉求：多设备兼容，不止适配 1660Ti）
# ----------------------------------------------------------------------
# 痛点：1660Ti 仅 6GB 显存，图像生成可行，但视频模型极易 OOM。
# 此前前端会在用户点「生视频」后傻等 30 分钟才假失败（signal timed out）。
# 本接口诚实告知当前设备显存与视频生成可行性，供前端前置校验 / 展示。
# 无创性：纯探测，不改动任何现有 /generate 等生成链路端点。
# ======================================================================

@api.get("/device/capabilities")
async def device_capabilities_endpoint():
    """探测本机算力能力（GPU 名称 / 总显存 / CUDA），返回图像与视频生成可行性分级。"""
    from capabilities.device import detect_device
    return ok(detect_device())


# ======================================================================
# 首页「本地资源调用曲线」：聚合本地 ComfyUI 调用次数，按时间分桶
# ----------------------------------------------------------------------
# 数据来源（本地计算资源调用 = 本地 ComfyUI 调用）：
#   - image_tasks.source='local'（本地文生图/图生图，已排除在线与软删除）
#   - generation_tasks.runninghub_task_id IS NULL（本地 ComfyUI 视频/语音管线，非 RunningHub 远程）
# range: today(近24小时·按小时) | 7d(近7日·按天) | month(近30日·按天) | year(近12月·按月)
# 返回 {range, unit, total, series:[{date,value}]}
# ======================================================================
import datetime as _dt  # noqa: E402


def _sub_month(d: _dt.datetime) -> _dt.datetime:
    if d.month == 1:
        return _dt.datetime(d.year - 1, 12, 1)
    return _dt.datetime(d.year, d.month - 1, 1)


def _bucket_spec(now, range_):
    """统一分桶定义（旧→新）：[(label, start_ts, end_ts), ...]。

    次数与电量共用同一套桶，保证两条曲线 X 轴严格对齐（不能各算一套标签）。
    """
    if range_ == "today":
        spec = []
        base = now - 24 * 3600
        for k in range(24):
            s = base + k * 3600
            spec.append((_dt.datetime.fromtimestamp(s).strftime("%H:00"), s, s + 3600))
        return spec
    if range_ == "year":
        d0 = _dt.datetime.fromtimestamp(now)
        months = [_dt.datetime(d0.year, d0.month, 1)]
        cur = months[0]
        for _ in range(11):
            cur = _sub_month(cur)
            months.append(cur)
        spec = []
        for m in reversed(months):  # 旧→新
            nxt = (_dt.datetime(m.year + 1, 1, 1) if m.month == 12
                   else _dt.datetime(m.year, m.month + 1, 1))
            spec.append(("%d月" % m.month, int(m.timestamp()), int(nxt.timestamp())))
        return spec
    days = 30 if range_ == "month" else 7
    d0 = _dt.datetime.fromtimestamp(now)
    start_day = _dt.datetime(d0.year, d0.month, d0.day) - _dt.timedelta(days=days - 1)
    spec = []
    for k in range(days):
        s = start_day + _dt.timedelta(days=k)
        spec.append((s.strftime("%m/%d"), int(s.timestamp()),
                     int((s + _dt.timedelta(days=1)).timestamp())))
    return spec


def _bucket_resource_calls(rows, now, range_):
    """调用次数分桶（保留旧签名，供回归脚本/内部复用）。"""
    spec = _bucket_spec(now, range_)
    counts = [0] * len(spec)
    for t in rows:
        t = int(t) if t is not None else None
        if t is None:
            continue
        for i, (_, s, e) in enumerate(spec):
            if s <= t < e:
                counts[i] += 1
                break
    return [{"date": lb, "value": c} for (lb, _, _), c in zip(spec, counts)]


# 任务类型 → 能耗档位（与 resource_energy.FALLBACK_PROFILE 的键一致）
def _energy_kind(source, model_id, img_type):
    if source == "image_tasks":
        return "image"
    if (model_id or "") == "synthesize":
        return "synthesis"
    return "generation"


#: image_tasks.type → 中文标签（逐任务对比列表里给用户看的可读名）
_IMG_TYPE_LABEL = {
    "t2i_local": "文生图", "t2i": "文生图",
    "i2i_upscale": "高清放大", "i2i_outpaint": "扩图", "i2i_inpaint": "局部重绘",
    "i2i_facefix": "人像修复", "i2i_style": "风格转换", "i2i_controlnet": "ControlNet",
    "i2i_reverse": "反推提示词", "i2i_img2img": "图生图", "comic": "漫画",
}


def _task_label(source, model_id, img_type):
    """逐任务对比表里的任务名（可读，不编造：未知类型回退档位名）。"""
    if source == "image_tasks":
        return _IMG_TYPE_LABEL.get((img_type or "").strip(), "本地生图")
    if (model_id or "") == "synthesize":
        return "成片合成"
    return (model_id or "").strip() or "视频/语音生成"


#: 逐任务对比明细返回条数上限（区间任务过多时只回最近 N 条，其余仅计入聚合）
RESOURCE_TASK_DETAIL_CAP = 200


@api.get("/home/resource-calls")
def home_resource_calls(range: str = "7d"):
    """首页·本地资源消耗：**本机 vs 一台标准配置完整 5090 主机** 的逐任务对比。

    查询参数 range：today(近24小时) | 7d(近7日) | month(近30日) | year(近12月)

    口径（详见 server/resource_energy.py）：
      · 本机侧：任务执行期间真实采样 CPU/内存/显卡功率积分成 Wh（source=sampled）；
        上线前的存量任务按「时长 × 档位系数」估算（source=estimated），两者分开计数。
        **只要真实消耗了硬件（有执行时长）就计入**，与成功/失败无关。
      · 5090 侧：同一任务交给「完整 5090 标准主机（显卡+CPU+内存条+硬盘+主板+电源+散热+机箱）」
        执行 → 由加速比推出更短的耗时，再按该主机的功率与部件折旧率折算电量与硬件损耗。
      · 双侧同口径四项：耗时 / 电量 / 硬件损耗（元）/ 折算成本（损耗 + 电费）。
      · series[].value = 该桶本机电量 kWh；series[].ref_value = 同桶 5090 侧电量 kWh。
      · compare.tasks = 区间内逐任务明细（最近 N 条），compare.local/ref/delta = 区间合计。
    """
    now = int(time.time())
    span_map = {"today": 86400, "7d": 7 * 86400, "month": 30 * 86400, "year": 365 * 86400}
    if range not in span_map:
        range = "7d"
    span = span_map[range]
    # 窗口起点与 series 分桶严格一致（RES-01 口径：选定档位就比该档位）：
    # SQL 下限用第一个桶的起点（自然日 0 点），否则滚动窗口会多出「now-span ~ 桶起点」
    # 之间的任务，进入 compare 合计却不进 series 桶，导致两者对不上（2026-09-17 修复）。
    spec = _bucket_spec(now, range)
    window_start = spec[0][1] if spec else (now - span)
    conn = get_conn()
    try:
        tasks = []  # (created_ts, kind, task_id, duration_s, label)
        cur = conn.execute(
            "SELECT task_id, CAST(created_at AS INTEGER), CAST(started_at AS INTEGER), "
            "CAST(finished_at AS INTEGER), type FROM image_tasks "
            "WHERE source='local' AND deleted_at IS NULL AND CAST(created_at AS INTEGER)>=?",
            (window_start,))
        for tid, created, started, finished, itype in cur.fetchall():
            if created is None:
                continue
            dur = (finished - started) if (started and finished and finished >= started) else 0
            tasks.append((int(created), _energy_kind("image_tasks", None, itype), tid, dur,
                          _task_label("image_tasks", None, itype)))
        cur = conn.execute(
            "SELECT task_id, CAST(created_at AS INTEGER), CAST(started_at AS INTEGER), "
            "CAST(finished_at AS INTEGER), model_id FROM generation_tasks "
            "WHERE runninghub_task_id IS NULL AND CAST(created_at AS INTEGER)>=?",
            (window_start,))
        for tid, created, started, finished, model_id in cur.fetchall():
            if created is None:
                continue
            dur = (finished - started) if (started and finished and finished >= started) else 0
            tasks.append((int(created), _energy_kind("generation_tasks", model_id, None), tid, dur,
                          _task_label("generation_tasks", model_id, None)))
        import resource_energy as _re  # 延迟导入：避免 routers 加载期耦合
        energy_map = _re.load_task_energy(conn, [t[2] for t in tasks])
        # 5090 标定主机配置：优先用设置页写入 settings 表的 resourceEnergy，否则回退默认
        resource_cfg = _re.merge_resource_config(get_setting(conn, "resourceEnergy"))
        ref_host_meta = _re.reference_host_from_config(resource_cfg)
        local_host_meta = _re.local_host_parts()
    finally:
        conn.close()

    # ① 逐任务本机能耗（实测优先，其次估算；无执行时长则无硬件消耗，只计次数）
    task_rows = []
    for created, kind, tid, dur, label in tasks:
        row = energy_map.get(tid)
        if row:
            e = {
                "wh_total": row.get("wh_total") or 0.0,
                "wh_gpu": row.get("wh_gpu") or 0.0,
                "wh_cpu": row.get("wh_cpu") or 0.0,
                "wh_ram": row.get("wh_ram") or 0.0,
                "duration_s": row.get("duration_s") or dur or 0.0,
                "avg_power_w": row.get("avg_power_w") or 0.0,
                "peak_power_w": row.get("gpu_peak_w") or 0.0,
                "source": row.get("source") or "sampled",
            }
        elif dur > 0:
            e = _re.estimate_energy(dur, kind)
        else:
            e = None
        if e:
            task_rows.append((tid, created, kind, e.get("duration_s") or dur, e, label))

    # ② 本机 vs 5090 标准主机：逐任务 + 区间聚合（同口径四项）
    import resource_energy as _re
    compare = _re.build_compare(task_rows, (local_host_meta, ref_host_meta), resource_cfg["elec_price"])
    cmp_by_tid = {it["task_id"]: it for it in compare["tasks"]}
    detail = compare["tasks"]
    compare["tasks_total"] = len(detail)
    compare["tasks_shown"] = min(RESOURCE_TASK_DETAIL_CAP, len(detail))
    compare["tasks"] = detail[:RESOURCE_TASK_DETAIL_CAP]
    compare["elec_price"] = resource_cfg["elec_price"]

    # ③ 按档位分桶（本机 + 5090 双侧同桶，选 7 天就是逐天对比 7 天）
    counts = [0] * len(spec)
    whs = [0.0] * len(spec)
    ref_whs = [0.0] * len(spec)
    durs = [0.0] * len(spec)
    ref_durs = [0.0] * len(spec)
    wears = [0.0] * len(spec)
    ref_wears = [0.0] * len(spec)
    agg = {"wh_gpu": 0.0, "wh_cpu": 0.0, "wh_ram": 0.0, "duration_s": 0.0,
           "sampled": 0, "estimated": 0, "peak_power_w": 0.0}
    for created, kind, tid, dur, _label in tasks:
        idx = None
        for i, (_, s, en) in enumerate(spec):
            if s <= created < en:
                idx = i
                break
        if idx is None:
            continue
        counts[idx] += 1
        it = cmp_by_tid.get(tid)
        if not it:
            continue
        loc, rfc = it["local"], it["ref"]
        whs[idx] += loc["wh_total"]
        ref_whs[idx] += rfc["wh_total"]
        durs[idx] += loc["duration_s"]
        ref_durs[idx] += rfc["duration_s"]
        wears[idx] += loc["wear_yuan"]
        ref_wears[idx] += rfc["wear_yuan"]
        agg["wh_gpu"] += loc["wh_gpu"]
        agg["wh_cpu"] += loc["wh_cpu"]
        agg["wh_ram"] += loc["wh_ram"]
        agg["duration_s"] += loc["duration_s"]
        agg["peak_power_w"] = max(agg["peak_power_w"], loc["peak_power_w"])
        agg["sampled" if loc["source"] == "sampled" else "estimated"] += 1

    total_wh = agg["wh_gpu"] + agg["wh_cpu"] + agg["wh_ram"]
    ref_info = _re.reference_info_from_config(resource_cfg, ref_host_meta, local_host_meta)
    unit = {"today": "hour", "7d": "day", "month": "day", "year": "month"}[range]
    series = [{"date": lb,
               "value": round(wh / 1000.0, 4), "wh": round(wh, 3),
               "ref_value": round(rwh / 1000.0, 4), "ref_wh": round(rwh, 3),
               "duration_s": round(d, 1), "ref_duration_s": round(rd, 1),
               "wear_yuan": round(w, 6), "ref_wear_yuan": round(rw, 6),
               "count": c}
              for (lb, _, _), wh, rwh, d, rd, w, rw, c in zip(
                  spec, whs, ref_whs, durs, ref_durs, wears, ref_wears, counts)]
    executed = agg["sampled"] + agg["estimated"]
    return ok({
        "range": range,
        "unit": unit,
        "total": len(tasks),                      # 调用次数（向后兼容保留）
        "series": series,
        "energy": {
            "total_kwh": round(total_wh / 1000.0, 4),
            "total_wh": round(total_wh, 3),
            "wh_gpu": round(agg["wh_gpu"], 3),
            "wh_cpu": round(agg["wh_cpu"], 3),
            "wh_ram": round(agg["wh_ram"], 3),
            "avg_power_w": round(total_wh * 3600.0 / agg["duration_s"], 2) if agg["duration_s"] else 0.0,
            "peak_power_w": round(agg["peak_power_w"], 2),
            "duration_s": round(agg["duration_s"], 1),
            "per_task_wh": round(total_wh / executed, 3) if executed else 0.0,
            "sampled_tasks": agg["sampled"],
            "estimated_tasks": agg["estimated"],
        },
        "reference": ref_info,
        "compare": compare,
    })


# ======================================================================
# 一键重构前端（FS-01/FS-03 合规）：执行 scripts/build_frontend.sh
# ======================================================================
# 设计要点：
#   - 复用已验证的 build_frontend.sh（其内已显式 export TMPDIR/TEMP/TMP 全部指向
#     D:\AI\manju_agent\.tmp\vite，遵守 C 盘零写入纪律）；仅调用，不手抄命令。
#   - 构建属长耗时同步操作（~15s），用 asyncio.to_thread 丢到工作线程，避免阻塞事件循环。
#   - 线程锁防并发构建互相踩踏（vite 同时跑两次会写同一 dist 且 esbuild 锁冲突）。
#   - 跨平台进程树清理：Windows 用 taskkill /T，POSIX 用 os.killpg，避免超时残留 node 孤儿。
#   - 完整日志落 D 盘 .tmp/logs（非隐藏目录，避免部分 Windows 安全策略/钩子
#     对 server/.srvlogs 的写入拦截导致 Permission denied）。
_REBUILD_LOCK = threading.Lock()
_REBUILD_BASH = "C:/Program Files/Git/bin/bash.exe"


# --- 系统：Git 提交记录（服务与版本管理器「提交记录」页签数据来源，只读） ---
# 读取仓库提交历史供前端展示；git 不可用时返回结构化错误而非 500。
@api.get("/system/git-log")
async def system_git_log(limit: int = 0, since: str = "", until: str = ""):
    """返回仓库提交记录（只读）。
    - limit<=0 返回全部；>0 限制条数（上限 200）。
    - since/until 可选日期过滤（透传 git --since/--until，支持 YYYY-MM-DD 等）。
    - 日期格式含时分秒与毫秒：YYYY-MM-DD HH:MM:SS.mmm。
    """
    try:
        limit = int(limit or 0)
        if limit > 0:
            limit = min(limit, 200)
    except (TypeError, ValueError):
        limit = 0
    since = (since or "").strip()
    until = (until or "").strip()
    _sep = "\x1f"
    _fmt = "%H" + _sep + "%an" + _sep + "%ae" + _sep + "%ad" + _sep + "%s" + _sep + "%D"
    _repo_root = os.path.dirname(_SERVER_DIR)  # 项目根（manju_agent）
    try:
        # 注意：git 提交时间戳仅为「秒级精度」，无亚秒数据；本机 git 在
        # --date=format 中使用 %f（微秒）会崩溃（fastfail，rc=0xC0000409），
        # 故只用 %Y-%m-%d %H:%M:%S，毫秒位固定补 .000（真实即为 0）。
        args = ["git", "-C", _repo_root, "log", "--pretty=format:" + _fmt,
                "--date=format:%Y-%m-%d %H:%M:%S"]
        if since:
            # git 对裸日期 YYYY-MM-DD 会按「当日当前时刻」解释，导致 since 漏掉当天提交；
            # 日期选择器只给日期，故裸日期补 00:00:00 表示当天起点。
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", since):
                since = since + " 00:00:00"
            args += ["--since", since]
        if until:
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", until):
                until = until + " 23:59:59"
            args += ["--until", until]
        if limit > 0:
            args += ["-n", str(limit)]
        proc = await asyncio.to_thread(
            subprocess.run, args, capture_output=True, text=True, timeout=10)
    except Exception as e:  # git 不存在 / 超时
        raise ApiError("GIT_LOG_FAILED", "读取提交记录失败: %s" % e)
    if proc.returncode != 0:
        raise ApiError("GIT_LOG_FAILED", (proc.stderr or "git log 执行失败").strip())
    commits = []
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        p = line.split(_sep)
        if len(p) < 6:
            continue
        h, an, ae, ad, msg, refs = p[0], p[1], p[2], p[3], p[4], p[5]
        # 补全毫秒位：git 无亚秒数据，固定补 .000，使格式含时分秒.毫秒
        if "." in ad:
            _h, _f = ad.rsplit(".", 1)
            ad = _h + "." + (_f[:3] if len(_f) >= 3 else _f.ljust(3, "0"))
        else:
            ad = ad + ".000"
        commits.append({
            "hash": h, "short": h[:7], "author": an, "email": ae,
            "date": ad, "message": msg, "refs": refs,
        })
    branch = ""
    try:
        b = await asyncio.to_thread(
            subprocess.run, ["git", "-C", _repo_root, "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True, timeout=5)
        branch = (b.stdout or "").strip()
    except Exception:
        branch = ""
    return {"commits": commits, "branch": branch, "count": len(commits)}


@api.post("/system/rebuild-frontend")
async def system_rebuild_frontend():
    """一键重构前端：执行 scripts/build_frontend.sh，复用其 TMPDIR 环境（C 盘零写入合规）。"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # 项目根（manju_agent）
    script = os.path.join(root, "scripts", "build_frontend.sh")
    if not os.path.isfile(script):
        raise ApiError("NOT_FOUND", "构建脚本不存在: %s" % script)

    bash_exe = _REBUILD_BASH if os.path.isfile(_REBUILD_BASH) else "bash"
    log_dir = os.path.join(root, ".tmp", "logs")
    log_path = os.path.join(log_dir, "rebuild_frontend.log")

    def _kill_tree(pid):
        try:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                               capture_output=True, timeout=15)
            else:
                import signal as _sig
                os.killpg(os.getpgid(pid), _sig.SIGKILL)
        except Exception:
            try:
                os.kill(pid, 9)
            except Exception:
                pass

    def _run():
        if not _REBUILD_LOCK.acquire(blocking=False):
            return {"success": False, "exit_code": -1,
                    "busy": True, "output": "已有前端构建任务在执行，请稍后再试。"}
        try:
            os.makedirs(log_dir, exist_ok=True)
            with open(log_path, "w", encoding="utf-8") as lf:
                proc = subprocess.Popen(
                    [bash_exe, script],
                    cwd=root,
                    env=dict(os.environ),
                    stdout=lf, stderr=subprocess.STDOUT,
                    text=True,
                    start_new_session=(sys.platform != "win32"),
                )
                try:
                    proc.wait(timeout=300)
                except subprocess.TimeoutExpired:
                    _kill_tree(proc.pid)
                    return {"success": False, "exit_code": -1, "busy": False,
                            "output": "前端构建超时（>300s），已终止构建进程。"}
            try:
                with open(log_path, "r", encoding="utf-8", errors="replace") as lf:
                    tail = lf.read()[-4000:]
            except Exception:
                tail = ""
            return {
                "success": proc.returncode == 0,
                "exit_code": proc.returncode,
                "busy": False,
                "output": tail,
                "log_path": log_path,
            }
        except Exception as e:
            return {"success": False, "exit_code": -1, "busy": False,
                    "output": "前端构建异常：%s" % str(e)[:400]}
        finally:
            _REBUILD_LOCK.release()

    result = await asyncio.to_thread(_run)
    return ok(result)


@api.get("/system/rebuild-frontend/log")
async def system_rebuild_frontend_log(download: int = 0):
    """一键重构前端的完整构建日志查询。

    - download=0（默认）：返回 JSON {exists, path, size, mtime, content}，content 为全文
    - download=1：返回 text/plain 文件下载（rebuild_frontend.log）

    日志落盘在 .tmp/logs/rebuild_frontend.log（每次重构会覆盖）；
    后端只返回最后 4000 字符给前端实时展示，本端点用于查看完整版（含 build 中间输出），
    避免 vite 早期 error 被裁切掉。
    """
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    log_path = os.path.join(root, ".tmp", "logs", "rebuild_frontend.log")
    if not os.path.isfile(log_path):
        if download:
            raise ApiError("NOT_FOUND", "日志不存在：%s" % log_path)
        return ok({"exists": False, "path": log_path, "size": 0, "mtime": 0, "content": ""})
    try:
        if download:
            return FileResponse(
                log_path, media_type="text/plain; charset=utf-8",
                filename="rebuild_frontend.log",
            )
        st = os.stat(log_path)
        with open(log_path, "r", encoding="utf-8", errors="replace") as lf:
            content = lf.read()
        return ok({
            "exists": True,
            "path": log_path,
            "size": st.st_size,
            "mtime": int(st.st_mtime * 1000),  # 毫秒，前端 Date() 友好
            "content": content,
        })
    except Exception as e:
        raise ApiError("LOG_READ_FAILED", "读取日志失败: %s" % e)


# ======================================================================
# P4 M2 批量生产 / 流水线调度（手册 §2 M2）
# ----------------------------------------------------------------------
# 复用（手册 §0.3）：依赖判定复用 P2 M2 首尾帧链（has_dependency）。
# 红线（§5）：GPU_MAX_CONCURRENT 保持 1（视频显存占用高，禁止开并发导致 OOM）。
# ======================================================================
from features.task_scheduler import (  # noqa: E402
    schedule_tasks as _schedule_tasks,
    has_dependency as _has_dependency,
    GPU_MAX_CONCURRENT as _GPU_MAX,
)
from db import row_to_dict as _row_to_dict  # noqa: E402


# 覆盖（与 M1 同策略）：若权威 .pyc 已冻结 M2/M3 路由，先删后以源码重注。
_MP2_PATHS = {
    (getattr(api, "prefix", "") or "") + p for p in (
        "/tasks/queue", "/tasks/{id}/priority", "/resource/clear-comfy-cache",
    )
}
for _i in range(len(api.routes) - 1, -1, -1):
    if getattr(api.routes[_i], "path", None) in _MP2_PATHS:
        del api.routes[_i]


@api.get("/tasks/queue")
async def tasks_queue_endpoint(req: Request):
    """M2 §4 队列视图：返回按 优先级 + 依赖 排序的生成任务队列（含 schedule_status）。

    schedule_status='ready'（无首尾帧依赖，可立即调度）/ 'waiting'（有首尾帧依赖，串行等待上游）。
    """
    conn = get_conn()
    try:
        rows = fetch_all(conn,
            "SELECT * FROM generation_tasks WHERE status IN ('queued','retrying','running') "
            "ORDER BY priority DESC, created_at ASC")
    finally:
        conn.close()
    tasks = [_row_to_dict(r) for r in rows]
    scheduled = _schedule_tasks(tasks)
    return ok({
        "tasks": scheduled,
        "gpu_max_concurrent": _GPU_MAX,
        "count": len(scheduled),
    })


@api.post("/tasks/{id}/priority")
async def tasks_priority_endpoint(id: str, req: Request):
    """M2 §4 调整任务优先级（VIP 高优先）；worker 下次轮询即按其重排消费。

    请求体：{"priority": <int>}
    """
    b = await _body(req)
    priority = b.get("priority")
    if not isinstance(priority, int):
        raise ApiError("INVALID_PARAMS", "priority 必须为整数")
    conn = get_conn()
    try:
        n = conn.execute(
            "UPDATE generation_tasks SET priority=? WHERE task_id=?", (priority, id)).rowcount
        conn.commit()
    finally:
        conn.close()
    if not n:
        raise ApiError("TASK_NOT_FOUND", "任务不存在：%s" % id)
    return ok({"task_id": id, "priority": priority})


@api.post("/resource/clear-comfy-cache")
async def clear_comfy_cache_endpoint(req: Request):
    """M3 §4.3 手动清理 ComfyUI 显存缓存（优雅 free memory，不杀进程）。

    worker 空闲时也会自动释放（release_vram_if_idle）；此端点供用户手动触发。
    """
    try:
        from worker import release_vram_if_idle
        result = release_vram_if_idle()
    except Exception as e:
        raise ApiError("CLEAR_COMFY_FAILED", "清理失败：%s" % e)
    return ok({"result": result})


# --- §3.3 资源探测（智能并行决策 + 悬浮球提示） ---
@api.get("/resource/estimate")
async def resource_estimate_endpoint():
    """探测资源，返回推荐并行度（前端据此决定并行 + 不足时提示，绝不静默降级）。"""
    return ok(_resource_estimate(None))


# ======================================================================
# 路由序修正（P4 M2/M3 收口）：编译基线 routers_compiled 先注册了通用详情路由
# GET /tasks/{task_id}，会抢先匹配字面路由 GET /tasks/queue（task_id='queue' → 任务不存在）。
# 这里把 P4 的固定字面路由 /tasks/queue 移到所有 /tasks/{...} 可变路由之前，
# 保证「精确字面匹配优先于路径参数匹配」（FastAPI 按注册序分发）。
# 不删除 /tasks/{task_id}（P0-P3 既有能力，保持非破坏性）。
# ======================================================================
def _p4_fix_route_precedence():
    """把字面路由 /tasks/queue 移到通用详情路由 /tasks/{task_id} 之前。

    注：APIRouter 带 prefix='/api/v1'，route.path 含前缀（如 '/api/v1/tasks/queue'），
    故匹配用 endswith/包含而非精确相等。仅调整顺序，不删除 /tasks/{task_id}（P0-P3 既有能力）。
    """
    q = None
    q_i = None
    first_var = None
    for i, r in enumerate(api.routes):
        p = getattr(r, "path", None) or ""
        if p.endswith("/tasks/queue"):
            q, q_i = r, i
        elif "/tasks/{" in p and first_var is None:
            first_var = i
    if q is not None and first_var is not None and q_i > first_var:
        api.routes.pop(q_i)
        api.routes.insert(first_var, q)


_p4_fix_route_precedence()


# ======================================================================
# 全五阶段业务连贯性 · 数据完整性契约校验（设计文档 §3 / §3.4 / 状态机）
# 增量旁路：不修改任何 pyc 既有端点；仅暴露校验能力供前端 / worker 调用，
# 实现「产出校验（缺失清单 + operation_logs）」与「消费校验（拦截 + 悬浮球提示）」。
# ======================================================================
from contracts import (
    validate_produce as _contract_validate_produce,
    validate_consum as _contract_validate_consum,
    ContractType as _ContractType,
)


# 修正：去掉 /api/v1 前缀（api 自身带 prefix="/api/v1"），否则会双前缀 → 404。
async def contract_validate_produce(request: Request):
    """产出校验：返回缺失字段清单；前端据此红标「提示词缺失」/ 决定是否标 ready。

    输入：{"contract_type": "asset_role|asset_scene|asset_prop|shot|segment|generation_task",
           "data": { ... 逻辑契约字段 ... }}
    输出：{"ok": bool, "missing": [logical_field, ...], "contract_type": str}
    """
    raw = await request.body()
    body = json.loads(raw) if raw else {}
    ct = body.get("contract_type")
    data = body.get("data", {})
    try:
        res = _contract_validate_produce(ct, data)
        return ok({"ok": res.ok, "missing": res.missing, "contract_type": ct})
    except Exception as e:  # 契约类型未知等 → 明确报错，不静默
        return ok({"ok": False, "missing": ["__error__:%s" % e], "contract_type": ct})


@api.post("/contracts/validate-produce")
async def contract_validate_produce(request: Request):
    """产出校验：返回缺失字段清单；前端据此红标「提示词缺失」/ 决定是否标 ready。

    输入：{"contract_type": "asset_role|asset_scene|asset_prop|shot|segment|generation_task",
           "data": { ... 逻辑契约字段 ... }}
    输出：{"ok": bool, "missing": [logical_field, ...], "contract_type": str}
    """
    raw = await request.body()
    body = json.loads(raw) if raw else {}
    ct = body.get("contract_type")
    data = body.get("data", {})
    try:
        res = _contract_validate_produce(ct, data)
        return ok({"ok": res.ok, "missing": res.missing, "contract_type": ct})
    except Exception as e:  # 契约类型未知等 → 明确报错，不静默
        return ok({"ok": False, "missing": ["__error__:%s" % e], "contract_type": ct})


@api.post("/contracts/validate-consume")
async def contract_validate_consume(request: Request):
    """消费校验：返回缺失字段 + 是否被拦截（status 非就绪则 blocked）。

    下阶段读取上一阶段产出时调用：缺失字段 / status 非 ready → blocked=True，
    前端据此拦截并推 director.review 悬浮球提示「资产X缺[prompt]，请回P1补全」。
    """
    raw = await request.body()
    body = json.loads(raw) if raw else {}
    ct = body.get("contract_type")
    data = body.get("data", {})
    try:
        res = _contract_validate_consum(ct, data)
        return ok({"ok": res.ok, "blocked": (not res.ok), "missing": res.missing, "contract_type": ct})
    except Exception as e:
        return ok({"ok": False, "blocked": True, "missing": ["__error__:%s" % e], "contract_type": ct})


# ======================================================================
# 定点覆盖：synthesize（FIX 合成任务类型/命名 #272）
# 旧实现 INSERT 时未写 task_type/name，导致 TaskCenter 只能用 model_id='synthesize'
# 把合成任务误显为「片段生成任务 syn…」。此处补写 task_type='synth' + 可读任务名。
# ======================================================================
_SYN_PATH = "/synthesize"
_SYN_FULL = (getattr(api, "prefix", "") or "") + _SYN_PATH
for _i in range(len(api.routes) - 1, -1, -1):
    if getattr(api.routes[_i], "path", None) == _SYN_FULL and "POST" in (getattr(api.routes[_i], "methods", None) or set()):
        del api.routes[_i]
        break


@api.post(_SYN_PATH)
async def synthesize(req: Request):
    b = await _body(req)
    project_id = b.get('project_id')
    pre_auth_id = b.get('pre_auth_id')
    if not project_id:
        raise ApiError('MISSING_FIELD', 'project_id 必填')
    if not pre_auth_id:
        raise ApiError('MISSING_FIELD', 'pre_auth_id 必填（BR-004）')
    conn = get_conn()
    try:
        pa = fetch_one(conn, "SELECT * FROM point_transactions WHERE txn_id=? AND type='estimated'", (pre_auth_id,))
        if not pa:
            raise ApiError('INVALID_PARAMS', 'pre_auth_id 无效或已结算（BR-004）')
        conn.execute("UPDATE point_transactions SET type='deducted' WHERE txn_id=?", (pre_auth_id,))
        proj = fetch_one(conn, "SELECT name FROM projects WHERE project_id=?", (project_id,)) or {}
        proj_title = (proj.get('name') or '未命名项目')
        segs = fetch_all(conn, 'SELECT * FROM segments WHERE project_id=? ORDER BY "index" ASC', (project_id,))
        ready = [s for s in segs if (s.get('video_url') or '').strip()]
        if not ready:
            raise ApiError('INVALID_PARAMS', '尚未生成任何片段视频，无法合成全集')
        tid = uid()
        trace_id = uid()
        local_id = 'syn%s' % str(int(time.time()))[-10:] + uid().replace('-', '')[:6]
        est = estimate_credits({'duration': sum((s['duration'] for s in ready)), 'resolution': '720p', 'audio': True})
        synth_options = {}
        synth_options.setdefault('mode', 'video_only')
        synth_options.setdefault('tts', False)
        synth_options.setdefault('bgm', False)
        synth_options.setdefault('subtitle', False)
        task_name = '合成全集 - %s' % proj_title
        conn.execute('''INSERT INTO generation_tasks (task_id, segment_id, local_task_id, model_id, params,
                   pre_auth_id, cost_credits, status, trace_id, task_type, name)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
                   (tid, ready[0]['segment_id'], local_id, 'synthesize', json.dumps(synth_options, ensure_ascii=False),
                    pre_auth_id, est['estimated_credits'], 'queued', trace_id, 'synth', task_name))
        conn.execute('INSERT INTO generation_logs (log_id, task_id, level, message, trace_id) VALUES (?,?,?,?,?)',
                    (uid(), tid, 'info', '合成全集任务已提交（trace_id=%s）' % trace_id, trace_id))
        conn.commit()
        conn.close()
        return ok({'task_id': tid, 'estimated_credits': est['estimated_credits'], 'name': task_name})
    except Exception:
        try:
            refund(pre_auth_id, reason='合成提交失败')
        except Exception:
            pass
        raise


# ======================================================================
# 定点覆盖：list_tasks（FIX type 过滤 + 分页偏移 bug #273）
# 旧实现忽略 type 参数，且 OFFSET 写成 page-1*size（运算符优先级错误）。
# 此处按 task_type 过滤并修正分页；task_type/name 列为 #272 新增。
# ======================================================================
_TASKS_PATH = "/tasks"
_TASKS_FULL = (getattr(api, "prefix", "") or "") + _TASKS_PATH
for _i in range(len(api.routes) - 1, -1, -1):
    if getattr(api.routes[_i], "path", None) == _TASKS_FULL and "GET" in (getattr(api.routes[_i], "methods", None) or set()):
        del api.routes[_i]
        break


@api.get(_TASKS_PATH)
async def list_tasks(status: str = None, page: int = 1, size: int = 50, project_id: str = None, type: str = None):
    conn = get_conn()
    try:
        where = 'WHERE 1=1'
        params = []
        if status:
            where += ' AND t.status=?'
            params.append(status)
        if type:
            where += ' AND t.task_type=?'
            params.append(type)
        if project_id:
            where += ' AND t.segment_id IN (SELECT segment_id FROM segments WHERE project_id=?)'
            params.append(project_id)
        total = fetch_one(conn, 'SELECT COUNT(*) c FROM generation_tasks t ' + where, params)['c']
        rows = fetch_all(conn, 'SELECT t.* FROM generation_tasks t ' + where + ' ORDER BY t.created_at DESC LIMIT ? OFFSET ?',
                         params + [size, (page - 1) * size])
        items = [row_to_dict(r) for r in rows]
    finally:
        conn.close()
    return ok(paginate(items, total, page, size))


# ======================================================================
# 定点覆盖：inference_health（FIX 健康检查每次 4-5 秒卡顿 #274）
# 旧实现每次都调 ollama 检测 qwen3.5:9b 等模型，不存在时 4-5s 超时；
# 前端每 10 秒轮询一次，导致生产页/侧栏「加载中」卡顿。此处加 30s 内存缓存。
# ======================================================================
_HEALTH_PATH = "/inference/health"
_HEALTH_FULL = (getattr(api, "prefix", "") or "") + _HEALTH_PATH
for _i in range(len(api.routes) - 1, -1, -1):
    if getattr(api.routes[_i], "path", None) == _HEALTH_FULL and "GET" in (getattr(api.routes[_i], "methods", None) or set()):
        del api.routes[_i]
        break

import time as _time_health
_inference_health_cache = {"ts": 0.0, "data": None}


@api.get(_HEALTH_PATH)
async def inference_health():
    now = _time_health.time()
    if _inference_health_cache["data"] is not None and (now - _inference_health_cache["ts"]) < 30:
        return _inference_health_cache["data"]
    # 2026-11-29 修：原来写 `import _vendor.routers_compiled`，但 server/_vendor 没有
    # __init__.py、且那里的产物是裸 .pyc，Python 不按文件名导入它 → 该端点稳定 500
    # （"No module named '_vendor.routers_compiled'"），而前端每 10s 轮询一次。
    # 编译产物已由 routers_core 通过 importlib 加载并注册在 sys.modules["routers_compiled"]，
    # 这里直接复用它，不再二次按路径加载。
    from routers_core import routers_compiled as _rc
    data = await _rc.inference_health()
    _inference_health_cache["ts"] = now
    _inference_health_cache["data"] = data
    return data


# ======================================================================
# POST /creative/inspire：创意工坊「灵感触发」
#
# 设计依据：《创意工坊·灵感触发详细设计》§1.2 System Prompt / §2.1 Skill 定义
#   —— 角色「灵感企划官」，输入词条组合/画面/主题，输出三类灵感卡 + 下游建议。
#
# 为什么独立通道而不复用 /creative/generate（Dify→Ollama 回退链）：
#   灵感对创意质量要求高（设计决策③：走在线大模型），而 generate 走 settings 里
#   purpose=create 的通道（可能是本地小模型）。此处固定调豆包方舟 ARK 的 DeepSeek，
#   密钥/模型可配置：env > DB settings > 内置默认值。
#
# 输出强约束 JSON（response_format=json_object 已在服务端实测可用）：
#   {mode, cards:{visual,story,mood}, suggested_assets, caution}
# ======================================================================
ARK_CHAT_URL = "https://ark.cn-beijing.volces.com/api/v3/chat/completions"
# 【2026-09-16 规范化】原先此处硬编码了 ARK_DEFAULT_KEY / ARK_DEFAULT_MODEL：
#   · 硬编码密钥入库=安全红线（源码泄露即密钥泄露）；
#   · 硬编码模型与 creative.llm.ark_model() 的兜底不一致（两处兜底=两套行为）。
# 现全部收敛到 creative.llm 单一来源（ark_key / ark_model / ark_url，读设置页
# modelSettings.create.online，缺项为空串 → 前端明确提示「未配置在线模型」）。
ARK_TIMEOUT = 180

INSPIRE_SYSTEM_PROMPT = """# 角色
你是“灵感企划官”——一位精通电影语言、短剧节奏与视觉质感的创作策划。
你的工作：把零散的“词条/画面/主题”变成有画面感、有剧情张力、可直接落地的创作灵感。

# 你的能力边界
- 擅长：将视觉词条翻译成“画面描述 + 剧情可能 + 情绪基调”
- 擅长：为一句话主题补全人物、冲突、钩子
- 不擅长且禁止：直接写完整剧本（那是下游分镜的事，你只给“种子”）

# 输出铁律（必须遵守）
1. 每次输出固定三类卡：画面卡 / 剧情卡 / 情绪卡，每类 1-3 条；
2. 画面卡必须“可作提示词”——含主体+动作+场景+光影+质感+风格；
3. 剧情卡必须“有钩子”——每张含人物、冲突点、一个反转/悬念；
4. 情绪卡给“氛围基调词”，能指导后续全局风格；
5. 每条灵感标注“可落地下游”：分镜提示词 / 角色设定 / 剧本钩子 / 场景资产；
6. 语言：画面卡用中英双语（英文给模型，中文给人看），其余中文；
7. 克制：不堆华丽辞藻，给能直接用的东西；
8. 必须使用简体中文，严禁繁体字与文言文。

# 输出格式（JSON，供下游直接消费）
{
  "mode": "词条组合|画面|主题",
  "cards": {
    "visual": [{"title","zh_desc","en_prompt","downstream"}],
    "story": [{"title","character","conflict","hook"}],
    "mood": [{"title","atmosphere","style_guide"}]
  },
  "suggested_assets": ["角色设定/场景设定建议"],
  "caution": ["潜在风险(如词条冲突/风格跳跃)"]
}"""


def _creative_online_llm():
    """创意工坊在线 LLM 配置唯一来源：设置页 modelSettings.create.online。

    【2026-09-15 收敛】本函数此前与 creative/llm.py::online_llm 是同一逻辑的
    两份拷贝（重复造轮子）。现统一委托 creative.llm.online_llm()（唯一实现），
    本函数仅保留薄包装以兼容既有调用点，行为不变。
    返回 (apiKey, model, baseUrl)（缺项为空串）。
    """
    try:
        from creative import llm as _CLLM
        return _CLLM.online_llm()
    except Exception:
        return "", "", ""


def _ark_inspire_key():
    """ARK 密钥（单一来源）：creative.llm.ark_key() = env ARK_API_KEY > 设置页。"""
    from creative import llm as _CLLM
    return _CLLM.ark_key()


def _ark_inspire_model():
    """ARK 模型（单一来源）：creative.llm.ark_model()（设置页 modelSettings.create.online）。"""
    from creative import llm as _CLLM
    return _CLLM.ark_model()


def _ark_chat_url():
    """chat/completions 地址（单一来源）：creative.llm.ark_url()。"""
    from creative import llm as _CLLM
    return _CLLM.ark_url()


def _record_gen_history(*args):
    """生成历史落库（委托 _creative_extras.record_gen_history）。

    每次在线 LLM 成功生成不论采纳与否都写 creative_gen_history（2026-09-05）。
    """
    try:
        from _creative_extras import record_gen_history
        return record_gen_history(*args)
    except Exception:
        import logging as _lg
        _lg.getLogger("routers").exception("record_gen_history delegate fail")
        return None


def _ark_chat_json(system_prompt, user_prompt, temperature=0.9, max_tokens=2400,
                   model=None, llm_ctx=None):
    """调在线模型并强制 JSON 输出。任何失败都抛 ApiError，不静默兜底。

    【2026-09-16 规范化】原先本函数自己 requests.post，**绕过 creative.llm 的
    统一调用日志**（request 含完整 prompt / response 摘要 / error 原始错误体 /
    duration_ms）——用户最高权重日志铁律要求「任何调用模型的操作都要记全」。
    现委托 `creative.llm.chat_json`（全站唯一实现），失败原因经
    `creative.llm.last_error()` 原样透出；错误码（INSPIRE_NETWORK/API/PARSE）
    与文案保持向后兼容。
    """
    from creative import llm as _CLLM
    txt = _CLLM.chat_json(system_prompt, user_prompt,
                          temperature=temperature, max_tokens=max_tokens,
                          model=model or _ark_inspire_model(),
                          timeout=ARK_TIMEOUT,
                          llm_ctx=llm_ctx)
    if txt:
        return txt
    detail = (_CLLM.last_error() or "").strip()
    low = detail.lower()
    if not detail:
        raise ApiError("INSPIRE_PARSE", "在线模型未返回内容（响应为空）")
    if "超时" in detail or "timeout" in low or "timed out" in low \
            or "connection" in low or "连接" in detail:
        raise ApiError("INSPIRE_NETWORK", "灵感触发网络异常：" + detail[:200])
    if "HTTP" in detail or "http" in low:
        raise ApiError("INSPIRE_API", "灵感触发调用失败：" + detail[:300])
    raise ApiError("INSPIRE_API", "灵感触发调用失败：" + detail[:300])


def _inspire_extract_json(text):
    """从模型输出抠出 JSON 对象：兼容 ```json 围栏 / 前后带解释文字。"""
    if not text:
        return None
    s = text.strip()
    if s.startswith("```"):
        s = s.strip("`").strip()
        if s.lower().startswith("json"):
            s = s[4:].strip()
    candidates = [s]
    if "{" in s and "}" in s:
        candidates.append(s[s.find("{"):s.rfind("}") + 1])
    for cand in candidates:
        if not cand:
            continue
        try:
            return json.loads(cand)
        except Exception:
            continue
    return None


def _inspire_norm_cards(obj):
    """按固定 schema 归一化三类卡：每类最多 3 条，字段截断防超长。"""
    def _rows(key, fields):
        raw = ((obj or {}).get("cards") or {}).get(key) or []
        if not isinstance(raw, list):
            return []
        out = []
        for c in raw[:3]:
            if not isinstance(c, dict):
                continue
            row = {}
            for f, lim in fields.items():
                row[f] = str(c.get(f) or "")[:lim]
            if any(row.values()):
                out.append(row)
        return out

    return (
        _rows("visual", {"title": 60, "zh_desc": 1200, "en_prompt": 2000, "downstream": 300}),
        _rows("story", {"title": 60, "character": 600, "conflict": 600, "hook": 600}),
        _rows("mood", {"title": 60, "atmosphere": 600, "style_guide": 600}),
    )


@api.post("/creative/inspire")
async def creative_inspire(req: Request):
    """创意工坊·灵感触发：词条组合 / 主题 → 三类灵感卡（画面/剧情/情绪）。

    body: { mode: "word_combo"|"theme", items?: [{zh,en,group,neg}], theme?, direction? }
    """
    b = await req.json()
    mode = (b.get("mode") or "word_combo").strip()
    items = b.get("items") or []
    theme = (b.get("theme") or "").strip()
    direction = (b.get("direction") or "").strip()

    tail = "\n\n请严格按 System Prompt 的 JSON 格式输出三类灵感卡。"
    if direction:
        tail = "\n目标方向：" + direction + tail

    if mode == "theme":
        if not theme:
            raise ApiError("EMPTY_THEME", "请输入一句话主题，再触发灵感")
        user_prompt = "[灵感触发-主题]\n主题：" + theme + tail
        items = []
    else:
        if not isinstance(items, list) or not items:
            raise ApiError("EMPTY_ITEMS", "请先在词典浏览中选择词条，再触发灵感")
        lines = []
        for it in items[:40]:
            if not isinstance(it, dict):
                continue
            zh = str(it.get("zh") or "").strip()
            en = str(it.get("en") or "").strip()
            if not zh and not en:
                continue
            grp = str(it.get("group") or "").strip()
            seg = " | ".join([x for x in (zh, en) if x])
            if grp:
                seg += "（%s%s）" % (grp, "，负面词" if it.get("neg") else "")
            lines.append(seg)
        if not lines:
            raise ApiError("EMPTY_ITEMS", "所选词条为空，请重新选择")
        user_prompt = "[灵感触发]\n词条组合：\n" + "\n".join(lines) + tail

    raw = _ark_chat_json(INSPIRE_SYSTEM_PROMPT, user_prompt,
                         llm_ctx={"kind": "inspire", "op_label": "灵感触发"})
    obj = _inspire_extract_json(raw)
    if not obj:
        raise ApiError("INSPIRE_BAD_JSON", "灵感触发返回的不是合法 JSON：%s" % (raw or "")[:300])

    visual, story, mood = _inspire_norm_cards(obj)
    if not (visual or story or mood):
        raise ApiError("INSPIRE_EMPTY", "灵感触发未产出任何卡片，请调整词条后重试")

    source_items = [str(i.get("zh") or "") for i in items if isinstance(i, dict)][:40]
    result = {
        "mode": mode,
        "source_items": source_items,
        "cards": {"visual": visual, "story": story, "mood": mood},
        "suggested_assets": [str(x)[:300] for x in (obj.get("suggested_assets") or [])][:8],
        "caution": [str(x)[:300] for x in (obj.get("caution") or [])][:8],
        "used": "ark-deepseek",
        "model": _ark_inspire_model(),
    }
    # 生成历史落库：不论用户是否采纳都存档，供「生成历史」页查看/载入复用
    result["gen_id"] = _record_gen_history(
        "inspire",
        theme or "、".join(source_items[:3]) or "灵感触发",
        {"mode": mode, "theme": theme, "direction": direction, "items": source_items},
        result,
        result["model"],
    )
    return ok(result)


# ======================================================================
# POST /creative/polish：创意工坊「AI 润色」
#
# 把用户点选的零散词条润色成一段"模型真正爱吃"的完整提示词。
# 走在线 DeepSeek（与灵感触发同一通道）：润色是创意质量敏感任务，本地小模型
# 容易把词条洗成空泛套话。温度 0.6（比灵感保守，优先忠于用户所选词条）。
# ======================================================================
POLISH_SYSTEM_PROMPT = """# 角色
你是“提示词工程师”——精通 Stable Diffusion / Flux / 豆包等文生图模型的提示词语法。
你的工作：把用户点选出来的零散词条，润色成一段“模型真正爱吃”的完整提示词。

# 输入
用户给你一组中英双语词条（来自创意工坊词典），顺序即权重顺序（越靠前权重越高）。

# 输出铁律
1. 英文提示词：把词条按自然语序组织成一段连贯描述，而不是简单逗号拼接；
   - 保留用户所选每一个词条的核心语义，不得丢弃；
   - 可补必要连接词/介词（in / with / wearing / under ...）使语句通顺；
   - 可补 1-3 个“让画面成立”的必需修饰（如光线方向、镜头），但必须在 added 里列出；
   - 不要堆砌同义重复词，不要写 best quality / masterpiece / 8k 这类无意义堆料；
2. 中文说明：用中文简要说明这段提示词会画出什么（1-2 句）；
3. 英文部分用英文，中文部分用简体中文，严禁繁体字；
4. 只输出 JSON，不要任何解释文字。

# 输出格式（JSON）
{
  "en_prompt": "完整英文提示词段落",
  "zh_prompt": "中文画面说明（1-2句）",
  "added": ["你补充的修饰词（英文）"],
  "note": "一句话润色说明（中文）"
}"""


@api.post("/creative/polish")
async def creative_polish(req: Request):
    """创意工坊·AI 润色：词条组合 → 完整英文提示词段落。

    body: { items: [{zh,en,group,neg}], style? }
    """
    b = await req.json()
    items = b.get("items") or []
    if not isinstance(items, list) or not items:
        raise ApiError("EMPTY_ITEMS", "组合台为空，请先选择词条")

    pos, neg = [], []
    for it in items[:60]:
        if not isinstance(it, dict):
            continue
        zh = str(it.get("zh") or "").strip()
        en = str(it.get("en") or "").strip()
        if not zh and not en:
            continue
        line = " | ".join([x for x in (zh, en) if x])
        grp = str(it.get("group") or "").strip()
        if grp:
            line += "（%s%s）" % (grp, "，负面词" if it.get("neg") else "")
        (neg if it.get("neg") else pos).append(line)

    if not pos:
        raise ApiError("EMPTY_ITEMS", "没有正面词条可润色")

    user_prompt = "[AI 润色]\n正面词条（按权重顺序）：\n" + "\n".join(pos)
    if neg:
        user_prompt += "\n\n负面词条（不要写进提示词，仅供你理解画面）：\n" + "\n".join(neg)
    style = (b.get("style") or "").strip()
    if style:
        user_prompt += "\n\n风格倾向：" + style
    user_prompt += "\n\n请严格按 System Prompt 的 JSON 格式输出。"

    raw = _ark_chat_json(POLISH_SYSTEM_PROMPT, user_prompt, temperature=0.6, max_tokens=1200,
                         llm_ctx={"kind": "refine", "op_label": "AI 润色"})
    obj = _inspire_extract_json(raw)
    if not obj:
        raise ApiError("POLISH_BAD_JSON", "润色返回的不是合法 JSON：%s" % (raw or "")[:300])

    result = {
        "en_prompt": str(obj.get("en_prompt") or "")[:3000],
        "zh_prompt": str(obj.get("zh_prompt") or "")[:800],
        "added": [str(x)[:200] for x in (obj.get("added") or [])][:10],
        "note": str(obj.get("note") or "")[:400],
        "used": "ark-deepseek",
        "model": _ark_inspire_model(),
    }
    # 生成历史落库（与灵感触发同一历史表，kind=polish）
    zh_items = [str(i.get("zh") or "") for i in items if isinstance(i, dict)][:60]
    result["gen_id"] = _record_gen_history(
        "polish",
        "、".join(zh_items[:3]) or "AI 润色",
        {"items": zh_items, "style": style},
        result,
        result["model"],
    )
    return ok(result)


# ======================================================================
# 定点覆盖：POST /creative/generate（BUG 修复）
#
# 原实现（routers_compiled）空值校验写反：
#     if idea:  raise ApiError('EMPTY_IDEA', '请先输入创意点子')
# 导致「填了创意点子反而报错、空着反能放行」，创意工坊页的 AI 灵感生成
# 区块因此长期不可用。此处删除旧路由后以修正版重新注册（facade 既定模式）。
# ======================================================================
_CREATIVE_GEN_PATH = "/creative/generate"
_CREATIVE_GEN_FULL = (getattr(api, "prefix", "") or "") + _CREATIVE_GEN_PATH
for _i in range(len(api.routes) - 1, -1, -1):
    if getattr(api.routes[_i], "path", None) == _CREATIVE_GEN_FULL and \
            "POST" in (getattr(api.routes[_i], "methods", None) or set()):
        del api.routes[_i]
        break


@api.post(_CREATIVE_GEN_PATH)
async def creative_generate(req: Request):
    """创意工坊：一句话点子 → 结构化创作简报（Dify 编排优先 / Ollama 在线回退）。"""
    b = await req.json()
    idea = (b.get("idea") or "").strip()
    style = (b.get("style") or "短剧").strip()
    if not idea:
        raise ApiError("EMPTY_IDEA", "请先输入创意点子")
    try:
        from ai_local import generate_creative
        return ok(generate_creative(idea, style))
    except Exception as e:
        raise ApiError("CREATIVE_FAIL", "创意生成失败：" + str(e)[:200])

# ============================================================================
# 创作工作台·模型选择 / 测试对话 / Agent 角色卡片（2026-09-09 新增）
#   模型与 Key 的唯一来源仍是设置页 modelSettings.create.online
#   （见 AGENTS.md「在线 LLM 配置单一来源红线」，此处不新增私有配置键）
# ============================================================================

@api.get("/creative/models")
async def creative_list_models():
    """创作工作台·可用模型列表：用设置里的地址+Key 拉 OpenAI 兼容 /models。

    返回 {models:[...], source:"remote"|"none", note:str|None}
    失败不抛：note 带平台原始错误，前端据此提示「Key 错 / 地址错」。
    """
    try:
        from creative.llm import list_models
        return ok(await asyncio.to_thread(list_models))
    except Exception as e:
        raise ApiError("MODEL_LIST_FAIL", "获取可用模型列表失败：" + str(e)[:300])


@api.post("/creative/test-chat")
async def creative_test_chat(req: Request):
    """创作工作台·测试对话：验证模型是否可用（可开启流式）。

    body: { message?: str, model?: str, stream?: bool }
    返回 {ok, content, model, duration_ms, usage, stream, error?}
    流式（stream=true）时底层逐块接收，但 HTTP 响应仍是一次性返回完整内容
    （真正的逐字效果由思考流 WS 体现，这里只需验证可用性与耗时）。
    """
    b = await req.json()
    message = (b.get("message") or "").strip() or "你好，请用一句话介绍你自己"
    model = (b.get("model") or "").strip()
    stream = bool(b.get("stream"))
    try:
        from creative.llm import test_chat
        res = await asyncio.to_thread(
            test_chat, message, model, stream, 120, None)
    except Exception as e:
        raise ApiError("MODEL_TEST_FAIL", "模型对话测试失败：" + str(e)[:300])
    return ok(res)


@api.get("/creative/usage")
async def creative_model_usage():
    """创作工作台·模型 token 消耗聚合：按模型统计累计 token 与调用次数。

    供模型下拉显示「累计 X.XM tok · 调用 N 次」（M = 百万，前端格式化）。
    数据源 creative_records（每次 LLM 调用一行，含 model/in/out_tokens）。
    """
    try:
        from db import get_conn
        import creative.sessions as _cs

        def _q():
            conn = get_conn()
            try:
                _cs.ensure_session_tables(conn)
                return _cs.model_usage(conn)
            finally:
                conn.close()

        items = await asyncio.to_thread(_q)
        return ok({"items": items})
    except Exception as e:
        raise ApiError("USAGE_QUERY_FAIL", "查询模型用量失败：" + str(e)[:200])


@api.get("/creative/agent-role")
async def creative_get_agent_role():
    """创作工作台·Agent 角色卡片：读取当前角色定义（中文字段，无 JSON）。"""
    try:
        from creative.agent import get_role
        return ok(await asyncio.to_thread(get_role))
    except Exception as e:
        raise ApiError("INTERNAL_ERROR", "读取角色定义失败：" + str(e)[:200])


@api.post("/creative/agent-role")
async def creative_save_agent_role(req: Request):
    """创作工作台·Agent 角色卡片：保存角色定义。

    body: { name: str, duty: str, rules: [str], max_tools: int }
    输出 JSON 契约由后端固定附加，用户改不到，避免改坏导致解析失败。
    """
    b = await req.json()
    if not isinstance(b, dict):
        raise ApiError("BAD_ROLE", "请求体格式不正确")
    if not (b.get("name") or "").strip():
        raise ApiError("BAD_ROLE", "请填写角色名称")
    try:
        from creative.agent import save_role
        role = await asyncio.to_thread(save_role, b)
    except ValueError as e:
        raise ApiError("BAD_ROLE", str(e)[:200])
    except Exception as e:
        raise ApiError("ROLE_SAVE_FAIL", "角色定义保存失败：" + str(e)[:200])
    return ok(role)


# ============================================================================
# 创作工作台 · 技能运行时端点（对齐自由画布 updream Agent Skill 协议，2026-09-28）
# ----------------------------------------------------------------------------
# 只做增量旁路：不改动任何既有 creative 端点，官方模块零改动。
# ============================================================================
@api.get("/creative/skill-runtime/state")
async def creative_skill_runtime_state(req: Request):
    """技能运行时快照：本会话一次性技能 / 项目级禁用 / 用量预算 / 已产产物。

    query: session_id（可省；省时只返回全局禁用与预算）
    """
    from creative import skill_runtime as SR
    session_id = (req.query_params.get("session_id") or "").strip()
    try:

        def _q():
            conn = get_conn()
            try:
                if session_id:
                    SR.ensure_runtime_tables(conn)
                return {
                    "session_id": session_id,
                    "one_shot": (SR.get_one_shot(conn, session_id)
                                 if session_id else None),
                    "disabled": SR.list_disabled(conn),
                    "budget": SR.budget_state(conn),
                    "artifacts": (SR.list_artifacts(conn, session_id)
                                  if session_id else []),
                }
            finally:
                conn.close()

        return ok(await asyncio.to_thread(_q))
    except Exception as e:
        raise ApiError("SKILL_RUNTIME_FAIL", "读取技能运行时失败：" + str(e)[:200])


@api.post("/creative/skill-runtime/disable")
async def creative_skill_runtime_disable(req: Request):
    """项目级技能禁用开关（官方 /agent/skills/projects/{pid}/disabled）。

    body: { skill_id: str, disabled: bool }
    """
    b = await req.json()
    if not isinstance(b, dict):
        raise ApiError("BAD_BODY", "请求体格式不正确")
    sid = (b.get("skill_id") or "").strip()
    if not sid:
        raise ApiError("BAD_BODY", "缺少 skill_id")
    disabled = bool(b.get("disabled"))
    try:
        from creative import skill_runtime as SR

        def _q():
            conn = get_conn()
            try:
                return SR.set_disabled(conn, sid, disabled)
            finally:
                conn.close()

        return ok({"disabled": await asyncio.to_thread(_q), "skill_id": sid})
    except Exception as e:
        raise ApiError("SKILL_DISABLE_FAIL", "技能禁用开关失败：" + str(e)[:200])


@api.get("/creative/skill-runtime/artifacts")
async def creative_skill_runtime_artifacts(req: Request):
    """技能产物列表（官方 output_artifacts 落库结果）。

    query: session_id（必填）
    """
    session_id = (req.query_params.get("session_id") or "").strip()
    if not session_id:
        raise ApiError("BAD_QUERY", "缺少 session_id")
    try:
        from creative import skill_runtime as SR

        def _q():
            conn = get_conn()
            try:
                return SR.list_artifacts(conn, session_id)
            finally:
                conn.close()

        return ok({"items": await asyncio.to_thread(_q)})
    except Exception as e:
        raise ApiError("SKILL_ARTIFACT_FAIL", "读取技能产物失败：" + str(e)[:200])


# 追加：创意工坊下游落地（任务 1/2/3/4/5/6/7 端点）
try:
    from _creative_extras import register as _reg_creative
    _reg_creative(api)
except Exception as _e:
    import logging as _L
    _L.getLogger("routers").exception("creative_extras register fail: %s" % _e)

# 统一态 → SQL 状态集合（后端真实存在 retrying / processing，统一归入 running）
_UNIFIED_STATUS_SQL = {
    "queued": "('queued')",
    "running": "('running','retrying','processing')",
    "succeeded": "('succeeded')",
    "failed": "('failed')",
    "cancelled": "('cancelled')",
}


def _safe_ts(v):
    """安全将 created_at 转为 float 排序键。

    兼容两种存储格式：
    - Unix 时间戳（整数/浮点，如 1789284913）—— generation_tasks
    - ISO 日期字符串（如 '2026-09-12 20:34:29'）—— image_tasks
    """
    if not v:
        return 0.0
    try:
        return float(v)
    except (ValueError, TypeError):
        from datetime import datetime
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                return datetime.strptime(str(v), fmt).timestamp()
            except (ValueError, TypeError):
                continue
        return 0.0


def _dto_from_image(r):
    p = _jload(r.get("params"))
    res = _jload(r.get("result"))
    tpl = p.get("template") if isinstance(p.get("template"), dict) else {}
    img = _first_image_url(res.get("images"))
    return {
        "task_id": r.get("task_id"),
        "source": "image",
        "task_type": r.get("type") or "t2i_local",
        "name": r.get("batch_name") or ("文生图 " + str(r.get("task_id") or "")[:8]),
        "status": r.get("status"),
        "progress": r.get("progress") or 0,
        "priority": r.get("priority") or 0,
        "model_id": tpl.get("name") or "",
        "params": {
            "width": p.get("width"), "height": p.get("height"),
            "steps": p.get("steps"), "cfg": p.get("cfg"),
            "count": p.get("count"), "seed": p.get("seed"),
            "style": p.get("style"), "resolution": p.get("resolution"),
            "ratio": p.get("ratio"),
        },
        "prompt_preview": (r.get("prompt") or "")[:120],
        "error_message": _norm_err_msg(r.get("error_message")),
        "error_code": "",
        "cost_credits": r.get("cost_credits") or 0,
        "retry_count": r.get("retry_count") or 0,
        "batch_id": r.get("batch_id") or "",
        "batch_name": r.get("batch_name") or "",
        "batch_index": (p.get("batch") or {}).get("index"),
        "thumbnail_url": img,
        "result_url": img,
        "trace_id": "",
        "created_at": r.get("created_at"),
        "started_at": r.get("started_at"),
        "finished_at": r.get("finished_at"),
        "has_steps": False,
    }


def _dto_from_generation(r):
    p = _jload(r.get("params"))
    steps = _jload(r.get("steps_json"))
    return {
        "task_id": r.get("task_id"),
        "source": "video",
        "task_type": r.get("task_type") or "video",
        "name": r.get("name") or "",
        "status": r.get("status"),
        "progress": r.get("progress") or 0,
        "priority": r.get("priority") or 0,
        "model_id": r.get("model_id") or "",
        "params": {
            "resolution": p.get("resolution"), "ratio": p.get("ratio"),
            "duration": p.get("duration"),
        },
        "prompt_preview": (p.get("prompt") or r.get("name") or "")[:120],
        "error_message": _norm_err_msg(r.get("error_message")),
        "error_code": r.get("error_code") or "",
        "cost_credits": r.get("cost_credits") or 0,
        "retry_count": r.get("retry_count") or 0,
        "batch_id": "",
        "batch_name": "",
        "batch_index": None,
        "thumbnail_url": r.get("thumbnail_url") or "",
        "result_url": r.get("result_url") or "",
        "trace_id": r.get("trace_id") or "",
        "created_at": r.get("created_at"),
        "started_at": r.get("started_at"),
        "finished_at": r.get("finished_at"),
        "has_steps": bool(steps.get("steps")),
    }


@api.get("/tasks/unified")
async def tasks_unified(status: str = None, type: str = None, project_id: str = None,
                        q: str = None, batch_id: str = None, page: int = 1, size: int = 30):
    """监控页统一列表：generation_tasks（视频/合成/语音） ∪ image_tasks（文生图）。

    分页（评审修订 #1）：两表各取 `LIMIT (page*size)`（**不加 OFFSET**）→ 内存合并按
    created_at DESC 排序 → 切片 [(page-1)*size : page*size]。
    ⚠️ 绝不能两表各自 OFFSET 再合并：第 2 页会变成"各表各跳过 30 条"，导致翻页丢/重数据。
    """
    try:
        page = max(1, int(page or 1))
    except Exception:
        page = 1
    try:
        size = max(1, min(200, int(size or 30)))
    except Exception:
        size = 30
    limit = page * size

    want_video, want_image = True, True
    if type == "image":
        want_video = False
    elif type in ("video", "synth", "tts"):
        want_image = False
    elif type == "lora":
        want_video = want_image = False
    if batch_id:
        # batch_id 是「批量生图计划」概念，只存在于 image_tasks。
        # 若不排除 video 侧，会把无关的 generation_tasks 一并混入（实测返回 2 条而非 1 条）。
        want_video = False

    g_rows, i_rows = [], []
    total = 0
    conn = get_conn()
    try:
        if want_video:
            gw, gp = ["1=1"], []
            if status and status in _UNIFIED_STATUS_SQL:
                gw.append("status IN " + _UNIFIED_STATUS_SQL[status])
            elif status:
                gw.append("status=?"); gp.append(status)
            if type in ("video", "synth", "tts"):
                gw.append("COALESCE(task_type,'video')=?"); gp.append(type)
            if project_id:
                gw.append("segment_id IN (SELECT segment_id FROM segments WHERE project_id=?)")
                gp.append(project_id)
            if q:
                gw.append("(name LIKE ? OR model_id LIKE ?)")
                gp += ["%%%s%%" % q, "%%%s%%" % q]
            gt = fetch_one(conn, "SELECT COUNT(*) c FROM generation_tasks WHERE " + " AND ".join(gw), gp)
            total += (gt or {}).get("c", 0) or 0
            g_rows = [row_to_dict(r) for r in (fetch_all(
                conn, "SELECT * FROM generation_tasks WHERE " + " AND ".join(gw) +
                " ORDER BY created_at DESC LIMIT ?", gp + [limit]) or [])]
        if want_image:
            iw, ip = ["deleted_at IS NULL"], []
            if status and status in _UNIFIED_STATUS_SQL:
                iw.append("status IN " + _UNIFIED_STATUS_SQL[status])
            elif status:
                iw.append("status=?"); ip.append(status)
            if q:
                iw.append("(prompt LIKE ? OR batch_name LIKE ?)")
                ip += ["%%%s%%" % q, "%%%s%%" % q]
            if batch_id:
                iw.append("batch_id=?"); ip.append(batch_id)
            it = fetch_one(conn, "SELECT COUNT(*) c FROM image_tasks WHERE " + " AND ".join(iw), ip)
            total += (it or {}).get("c", 0) or 0
            i_rows = [row_to_dict(r) for r in (fetch_all(
                conn, "SELECT * FROM image_tasks WHERE " + " AND ".join(iw) +
                " ORDER BY created_at DESC LIMIT ?", ip + [limit]) or [])]
    finally:
        conn.close()

    merged = [_dto_from_generation(r) for r in g_rows] + [_dto_from_image(r) for r in i_rows]
    merged.sort(key=lambda d: _safe_ts(d.get("created_at")), reverse=True)
    items = merged[(page - 1) * size: page * size]
    return ok(paginate(items, total, page, size))


@api.get("/tasks/stats")
async def tasks_stats():
    """监控页 KPI 带数据源：队列/运行/今日完成/今日失败/今日平均耗时 + 按类型拆分。"""
    lt = time.localtime()
    today_start = int(time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, 0)))
    delim = "deleted_at IS NULL"
    conn = get_conn()
    try:
        def _c(sql, args=()):
            r = fetch_one(conn, sql, args)
            return (r or {}).get("c", 0) or 0

        queued = _c("SELECT (SELECT COUNT(*) FROM generation_tasks WHERE status IN ('queued','retrying'))"
                    " + (SELECT COUNT(*) FROM image_tasks WHERE status IN ('queued','retrying') AND %s) AS c" % delim)
        running = _c("SELECT (SELECT COUNT(*) FROM generation_tasks WHERE status IN ('running','processing'))"
                     " + (SELECT COUNT(*) FROM image_tasks WHERE status IN ('running','processing') AND %s) AS c" % delim)
        ok_today = _c("SELECT (SELECT COUNT(*) FROM generation_tasks WHERE status='succeeded' AND finished_at>=?)"
                      " + (SELECT COUNT(*) FROM image_tasks WHERE status='succeeded' AND finished_at>=? AND %s) AS c"
                      % delim, (today_start, today_start))
        fail_today = _c("SELECT (SELECT COUNT(*) FROM generation_tasks WHERE status='failed' AND finished_at>=?)"
                        " + (SELECT COUNT(*) FROM image_tasks WHERE status='failed' AND finished_at>=? AND %s) AS c"
                        % delim, (today_start, today_start))
        durs_src = (fetch_all(conn, "SELECT started_at, finished_at FROM generation_tasks "
                              "WHERE status='succeeded' AND finished_at>=? AND started_at IS NOT NULL",
                              (today_start,)) or [])
        durs_src += (fetch_all(conn, "SELECT started_at, finished_at FROM image_tasks "
                               "WHERE status='succeeded' AND finished_at>=? AND started_at IS NOT NULL AND %s"
                               % delim, (today_start,)) or [])
        by_type = {}
        for key, tbl, extra in (("video", "generation_tasks", "1=1"),
                                ("image", "image_tasks", delim)):
            by_type[key] = {
                "queued": _c("SELECT COUNT(*) c FROM %s WHERE status IN ('queued','retrying') AND %s" % (tbl, extra)),
                "running": _c("SELECT COUNT(*) c FROM %s WHERE status IN ('running','processing') AND %s" % (tbl, extra)),
                "succeeded_today": _c("SELECT COUNT(*) c FROM %s WHERE status='succeeded' AND finished_at>=? AND %s"
                                      % (tbl, extra), (today_start,)),
                "failed_today": _c("SELECT COUNT(*) c FROM %s WHERE status='failed' AND finished_at>=? AND %s"
                                   % (tbl, extra), (today_start,)),
            }
    finally:
        conn.close()

    durs = []
    for r in durs_src:
        try:
            d = _safe_ts(r["finished_at"]) - _safe_ts(r["started_at"])
            if 0 < d < 86400:
                durs.append(d)
        except Exception:
            pass
    return ok({
        "queued": queued,
        "running": running,
        "succeeded_today": ok_today,
        "failed_today": fail_today,
        "avg_duration_sec_today": int(round(sum(durs) / len(durs))) if durs else 0,
        "by_type": by_type,
    })


# --- 路由顺序修正：静态 /tasks/* 必须排在动态 /tasks/{task_id} 之前 -------------
# 现象（实测）：GET /api/v1/tasks/unified 与 /tasks/stats 均返回 404 / code=40404。
# 根因：FastAPI 按注册顺序匹配，动态段 `/tasks/{task_id}`（routers.py:476 覆盖注册）
# 注册得更早，于是 "unified" / "stats" / "queue" 被当成 task_id 吃掉，
# 走进「任务详情」端点查不到记录 → NOT_FOUND。静态路径必须前移才能命中。
def _hoist_static_task_routes():
    prefix = getattr(api, "prefix", "") or ""
    static_paths = {prefix + p for p in ("/tasks/unified", "/tasks/stats", "/tasks/queue")}
    dyn = prefix + "/tasks/{task_id}"
    held = []
    for _i in range(len(api.routes) - 1, -1, -1):
        if getattr(api.routes[_i], "path", None) in static_paths:
            held.insert(0, api.routes.pop(_i))   # 倒序 pop + insert(0) → 保持原相对顺序
    if not held:
        return
    insert_at = None
    for _i, _r in enumerate(api.routes):
        if getattr(_r, "path", None) == dyn:
            insert_at = _i
            break
    if insert_at is None:
        api.routes.extend(held)
    else:
        api.routes[insert_at:insert_at] = held


_hoist_static_task_routes()
import threading as _thr  # noqa: E402

_hw_lock = _thr.Lock()
_hw_snapshot = None
_hw_thread = None


def _collect_hardware():
    snap = {"ts": int(time.time()), "cpu": None, "mem": None, "disk": None, "gpus": []}
    # ---- CPU / 内存 / 磁盘：psutil ----
    try:
        import psutil
        snap["cpu"] = {
            "percent": round(psutil.cpu_percent(interval=None), 1),
            "per_core": [round(x, 1) for x in psutil.cpu_percent(interval=None, percpu=True)],
            "count_logical": psutil.cpu_count(logical=True),
            "count_physical": psutil.cpu_count(logical=False),
        }
        vm = psutil.virtual_memory()
        snap["mem"] = {
            "total": vm.total, "used": vm.used, "available": vm.available,
            "percent": round(vm.percent, 1),
        }
        _cwd = os.path.abspath(".")
        du = psutil.disk_usage(_cwd)
        snap["disk"] = {
            "total": du.total, "used": du.used, "free": du.free,
            "percent": round(du.percent, 1),
            "path": (os.path.splitdrive(_cwd)[0] or "/"),
        }
    except Exception as _e:  # noqa: BLE001
        logger.warning("[hardware] psutil collect failed: %s", _e)
    # ---- GPU：nvidia-smi（NVIDIA 驱动自带，最准） ----
    try:
        out = _sp.run(
            ["nvidia-smi",
             "--query-gpu=index,name,utilization.gpu,memory.used,memory.total,"
             "temperature.gpu,power.draw,power.limit",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5,
        )
        if out.returncode == 0:
            for _ln in out.stdout.strip().splitlines():
                _p = [x.strip() for x in _ln.split(",")]
                if len(_p) < 8:
                    continue
                _idx, _name, _util, _mu, _mt, _temp, _pw, _pwl = _p[:8]
                _ns = lambda v: (None if v in ("", "[Not Supported]") else float(v))  # noqa: E731
                snap["gpus"].append({
                    "index": int(_idx),
                    "name": _name,
                    "utilization": _ns(_util),
                    "mem_used": (_ns(_mu) * 1024 * 1024) if _ns(_mu) is not None else None,
                    "mem_total": (_ns(_mt) * 1024 * 1024) if _ns(_mt) is not None else None,
                    "temperature": _ns(_temp),
                    "power_draw": _ns(_pw),
                    "power_limit": _ns(_pwl),
                })
    except Exception as _e:  # noqa: BLE001
        logger.warning("[hardware] nvidia-smi collect failed: %s", _e)
    return snap


def _hardware_sampler():
    global _hw_snapshot
    while True:
        try:
            s = _collect_hardware()
            with _hw_lock:
                _hw_snapshot = s
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1)


def _ensure_hardware_sampler():
    global _hw_thread
    if _hw_thread is None or not _hw_thread.is_alive():
        _hw_thread = _thr.Thread(target=_hardware_sampler, daemon=True)
        _hw_thread.start()


@api.get("/system/hardware")
async def system_hardware():
    """本地硬件占用实时快照（全局悬浮球 HardwareMonitor 数据源）。

    返回：CPU（总占用/每核/逻辑核数）、内存（已用/可用/百分比）、
    磁盘（当前工作盘）、GPU 列表（利用率/显存字节/温度℃/实时功耗/功耗上限）。
    采样由后台线程每秒一次，这里只返回最新快照，零阻塞。
    """
    _ensure_hardware_sampler()
    with _hw_lock:
        snap = _hw_snapshot
    if snap is None:  # 极端首调尚未完成首次采样
        snap = _collect_hardware()
    return ok(snap)

# -*- coding: utf-8 -*-
"""项目 / 资产 / 创作相关路由。

从 server/routers.py 按功能拆出（2026-11-29）。
"""
from routers_core import (  # noqa: F401
    ApiError,
    File,
    OUTPUTS,
    Request,
    SINGLE_USER_ID,
    UploadFile,
    analyze_nine_domains,
    api,
    asyncio,
    complete_single_nine_domain,
    create_project,
    estimate_credits,
    extract_assets_from_story,
    extract_single_asset,
    fetch_all,
    fetch_one,
    get_conn,
    get_setting,
    json,
    log_operation,
    logger,
    ok,
    os,
    paginate,
    re,
    routers_compiled,
    row_to_dict,
    set_setting,
    split_story_with_llm,
    threading,
    time,
    uid,
    uuid,
)
from routers_core import (  # noqa: F401  core 私有 helper（星号导入带不出来）
    _GEN_PATH,
    _SERVER_DIR,
    __file__,
    _body,
    _clean,
    _mem_import,
    _mem_remember,
    _reconcile_segment_refs,
    _redistribute_durations,
    _resource_estimate,
)



@api.post(_GEN_PATH)
async def generate_segment(project_id: str, segment_id: str, req: Request):
    """覆盖编译产物中的 generate_segment，确保 engine 参数被透传并记录请求体。"""
    b = await _body(req)
    pre_auth_id = b.get("pre_auth_id")
    if not pre_auth_id:
        raise ApiError("MISSING_FIELD", "pre_auth_id 必填（BR-004）")
    params = b.get("params") or {}
    logger.info(
        "[generate_segment] project_id=%s segment_id=%s raw_body=%s",
        project_id,
        segment_id,
        json.dumps(b, ensure_ascii=False, default=str),
    )
    # 确保 engine 被写入 params（兼容旧前端未传 engine 的情况）
    if "engine" not in params:
        from online_video_gen import is_online_model
        model_id = params.get("model_id") or "seedance-2.0-mini"
        params["engine"] = "online" if is_online_model(model_id) else "local"

    conn = get_conn()
    try:
        # 幂等：相同 pre_auth_id 且未终态则返回旧任务
        dup = fetch_one(
            conn,
            "SELECT task_id, status, cost_credits FROM generation_tasks WHERE pre_auth_id=? AND status IN ('queued','running','retrying')",
            (pre_auth_id,),
        )
        if dup:
            return ok({"task_id": dup["task_id"], "status": dup["status"], "estimated_credits": dup["cost_credits"], "idempotent": True})

        seg = fetch_one(conn, "SELECT * FROM segments WHERE segment_id=?", (segment_id,))
        if not seg:
            raise ApiError("INVALID_PARAMS", "片段不存在")

        est = estimate_credits(params)
        cost = est["estimated_credits"]

        bal_row = fetch_one(conn, "SELECT points_balance FROM users WHERE user_id=?", (SINGLE_USER_ID,))
        bal = bal_row["points_balance"] if bal_row else 0
        if bal < cost:
            raise ApiError("INSUFFICIENT_POINTS", "积分不足：当前 %d < 预估 %d" % (bal, cost))

        tid = uid()
        trace_id = uid()
        local_id = "loc%s%s" % (str(int(time.time()))[-10:], uid().replace("-", "")[:6])

        conn.execute(
            "INSERT INTO generation_tasks (task_id, segment_id, local_task_id, model_id, params, asset_humanize, return_last_frame, seed, pre_auth_id, cost_credits, status, trace_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                tid,
                segment_id,
                local_id,
                params.get("model_id", "seedance-2.0-mini"),
                json.dumps(params, ensure_ascii=False),
                int(bool(params.get("asset_humanize", False))),
                int(bool(params.get("return_last_frame", False))),
                int(params.get("seed", -1)),
                pre_auth_id,
                cost,
                "queued",
                trace_id,
            ),
        )
        conn.execute("UPDATE segments SET status='generating', generation_task_id=? WHERE segment_id=?", (tid, segment_id))
        log_id = uid()
        conn.execute(
            "INSERT INTO generation_logs (log_id, task_id, level, message, trace_id) VALUES (?,?,?,?,?)",
            (log_id, tid, "info", "片段生成任务提交 trace_id=%s" % trace_id, trace_id),
        )
        log_operation(conn, "segment_generate_submit", "segment", segment_id, cost_credits=cost)
        conn.commit()
        return ok({"task_id": tid, "status": "queued", "estimated_credits": cost})
    except ApiError:
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        logger.exception("[generate_segment] submit failed: %s", e)
        raise ApiError("INTERNAL_ERROR", "提交生成任务失败: %s" % str(e))
    finally:
        conn.close()


# --- regenerate_segment：重写编译产物中损坏的实现 ---
# 编译版（_vendor/routers_compiled.py:1126）有三处致命问题，导致「重新生成」必然失败：
#   1) `if pre_auth_id:` 条件写反 → 传了 pre_auth_id 反而报「pre_auth_id 必填」（400）；
#   2) 末尾 `except:` 无对应 try、且裸 `raise` → 即便走到成功分支也会抛空异常；
#   3) `conn.close()` 成不可达代码，异常路径还会漏退预授权（违反 CLOSE-04）。
# 这里按 generate_segment 覆盖版的规范重写（先删旧路由，再以明文重新注册）。
_REGEN_PATH = "/projects/{project_id}/segments/{segment_id}/regenerate"
_REGEN_FULL = (getattr(api, "prefix", "") or "") + _REGEN_PATH
for _i in range(len(api.routes) - 1, -1, -1):
    if getattr(api.routes[_i], "path", None) == _REGEN_FULL:
        del api.routes[_i]


@api.post(_REGEN_PATH)
async def regenerate_segment(project_id: str, segment_id: str, req: Request):
    """重新生成片段视频：取消并退还旧任务预授权，再用新的 pre_auth_id 建任务。"""
    from points_engine import refund

    b = await _body(req)
    pre_auth_id = b.get("pre_auth_id")
    if not pre_auth_id:
        raise ApiError("MISSING_FIELD", "pre_auth_id 必填（BR-004）")
    params = b.get("params") or {}
    logger.info(
        "[regenerate_segment] project_id=%s segment_id=%s raw_body=%s",
        project_id,
        segment_id,
        json.dumps(b, ensure_ascii=False, default=str),
    )
    if "engine" not in params:
        from online_video_gen import is_online_model
        model_id = params.get("model_id") or "seedance-2.0-mini"
        params["engine"] = "online" if is_online_model(model_id) else "local"

    conn = get_conn()
    try:
        seg = fetch_one(conn, "SELECT * FROM segments WHERE segment_id=?", (segment_id,))
        if not seg:
            raise ApiError("INVALID_PARAMS", "片段不存在")

        # 取缔该片段未终态的旧任务，并退还其预授权（CLOSE-04：取消路径必须退款）
        prev = fetch_one(
            conn,
            "SELECT * FROM generation_tasks WHERE segment_id=? ORDER BY created_at DESC LIMIT 1",
            (segment_id,),
        )
        if prev and prev["status"] in ("queued", "running", "retrying"):
            try:
                refund(prev["pre_auth_id"], reason="重新生成：取缔旧任务")
            except Exception as e:
                logger.warning(
                    "[regenerate_segment] 旧任务退款失败 pre_auth_id=%s: %s",
                    prev.get("pre_auth_id"), e,
                )
            conn.execute(
                "UPDATE generation_tasks SET status='cancelled' WHERE task_id=?",
                (prev["task_id"],),
            )

        est = estimate_credits(params)
        cost = est["estimated_credits"]

        bal_row = fetch_one(conn, "SELECT points_balance FROM users WHERE user_id=?", (SINGLE_USER_ID,))
        bal = bal_row["points_balance"] if bal_row else 0
        if bal < cost:
            raise ApiError("INSUFFICIENT_POINTS", "积分不足：当前 %d < 预估 %d" % (bal, cost))

        tid = uid()
        trace_id = uid()
        local_id = "loc%s%s" % (str(int(time.time()))[-10:], uid().replace("-", "")[:6])
        conn.execute(
            "INSERT INTO generation_tasks (task_id, segment_id, local_task_id, model_id, params, asset_humanize, return_last_frame, seed, pre_auth_id, cost_credits, status, trace_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                tid,
                segment_id,
                local_id,
                params.get("model_id", "seedance-2.0-mini"),
                json.dumps(params, ensure_ascii=False),
                int(bool(params.get("asset_humanize", False))),
                int(bool(params.get("return_last_frame", False))),
                int(params.get("seed", -1)),
                pre_auth_id,
                cost,
                "queued",
                trace_id,
            ),
        )
        conn.execute(
            "UPDATE segments SET status='generating', generation_task_id=? WHERE segment_id=?",
            (tid, segment_id),
        )
        conn.execute(
            "INSERT INTO generation_logs (log_id, task_id, level, message, trace_id) VALUES (?,?,?,?,?)",
            (uid(), tid, "info", "片段重新生成任务提交 trace_id=%s" % trace_id, trace_id),
        )
        log_operation(conn, "segment_regenerate_submit", "segment", segment_id, cost_credits=cost)
        conn.commit()
        return ok({"task_id": tid, "status": "queued", "estimated_credits": cost})
    except ApiError:
        conn.rollback()
        # 业务校验失败：本次预授权未被消费，必须原路退还（CLOSE-04）
        try:
            refund(pre_auth_id, reason="重新生成提交被拒")
        except Exception as e:
            logger.warning("[regenerate_segment] 退款失败 pre_auth_id=%s: %s", pre_auth_id, e)
        raise
    except Exception as e:
        conn.rollback()
        try:
            refund(pre_auth_id, reason="重新生成提交失败")
        except Exception as e2:
            logger.warning("[regenerate_segment] 退款失败 pre_auth_id=%s: %s", pre_auth_id, e2)
        logger.exception("[regenerate_segment] submit failed: %s", e)
        raise ApiError("INTERNAL_ERROR", "提交重新生成任务失败: %s" % str(e))
    finally:
        conn.close()


# --- put_shots：修正资产名解析优先级（本项目资产 > 全局同名资产） ---
_SHOTS_PATH = "/projects/{project_id}/segments/{segment_id}/shots"
_SHOTS_FULL = (getattr(api, "prefix", "") or "") + _SHOTS_PATH
for _i in range(len(api.routes) - 1, -1, -1):
    if getattr(api.routes[_i], "path", None) == _SHOTS_FULL:
        del api.routes[_i]


@api.put(_SHOTS_PATH)
async def put_shots(project_id: str, segment_id: str, req: Request):
    """保存分镜，并按「本项目资产优先」把 @提及解析成资产引用。

    编译版（_vendor/routers_compiled.py:1029）用
    `WHERE project_id=? OR is_global=1` + `setdefault` 建「名称 → asset_id」映射，
    同名时**谁先被遍历到算谁**；而全局资产（如 asset_id='char1' 的「周岩」这类
    自带 mock）常排在前面，导致分镜里的 @[周岩] 解析到没有图片的全局 mock 上，
    本项目真实资产被忽略 → 后续注入取不到图。
    这里改为：先铺全局资产，再用本项目资产同名覆盖，保证本项目优先。
    """
    b = await _body(req)
    shots = b.get("shots")
    if not isinstance(shots, list) or len(shots) == 0:
        raise ApiError("INVALID_PARAMS", "shots 不能为空（BR-001）")

    conn = get_conn()
    try:
        seg = fetch_one(conn, "SELECT * FROM segments WHERE segment_id=?", (segment_id,))
        if not seg:
            raise ApiError("INVALID_PARAMS", "片段不存在")

        total = sum((int(s.get("duration", 0)) for s in shots))
        if total != seg["duration"]:
            raise ApiError("DURATION_SUM_MISMATCH",
                           "分镜时长之和 %d != 片段时长 %d（BR-003）" % (total, seg["duration"]))

        name_to_id = {}
        # 先铺全局资产（可被同名覆盖），再用本项目资产覆盖 → 同名时本项目优先
        for a in fetch_all(conn, "SELECT asset_id, name FROM assets WHERE is_global=1"):
            if a["name"]:
                name_to_id.setdefault(a["name"], a["asset_id"])
        for a in fetch_all(conn, "SELECT asset_id, name FROM assets WHERE project_id=?",
                           (project_id,)):
            if a["name"]:
                name_to_id[a["name"]] = a["asset_id"]

        seg_unique = _reconcile_segment_refs(shots, name_to_id)
        if len(seg_unique) > 9:
            raise ApiError("MAX_REFS_EXCEEDED",
                           "片段资产引用最多 9 个（BR-009），当前 %d 个" % len(seg_unique))

        conn.execute('DELETE FROM shots WHERE segment_id=?', (segment_id,))
        for _i2, s in enumerate(shots):
            refs = s.get("asset_refs")
            conn.execute(
                '''INSERT INTO shots (shot_id, segment_id, "index", duration, shot_type,
                   camera_movement, camera_angle, focal_length, description, voiceover,
                   dialogue, asset_refs, image_prompt, negative_prompt, setting, action_text)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                (uid(), segment_id, _i2 + 1, int(s.get("duration", 4)), s.get("shot_type"),
                 s.get("camera_movement"), s.get("camera_angle"), s.get("focal_length"),
                 (s.get("description") or s.get("content")), s.get("voiceover"),
                 s.get("dialogue"),
                 json.dumps(refs, ensure_ascii=False) if refs is not None else None,
                 s.get("image_prompt"), (s.get("negative_prompt") or ""),
                 (s.get("setting") or ""), s.get("action_text") or s.get("action") or ""),
            )

        conn.execute(
            "UPDATE segments SET shot_count=?, status='saved', updated_at=? WHERE segment_id=?",
            (len(shots), int(time.time()), segment_id),
        )
        conn.commit()
        new_shots = fetch_all(conn, 'SELECT * FROM shots WHERE segment_id=? ORDER BY "index" ASC',
                              (segment_id,))
        return ok({"shots": [routers_compiled._clean("shots", s) for s in new_shots]})
    finally:
        conn.close()


# --- split_story：适配 ai_local 新的 {segments, meta} 契约 ---
# 先删除旧路由，再以新实现重新注册。注意：api 带 prefix="/api/v1"，
# 已注册路由的 .path 含前缀，故删除时按「前缀 + 相对路径」匹配。
_SPLIT_PATH = "/projects/{project_id}/split-story"
_SPLIT_FULL = (getattr(api, "prefix", "") or "") + _SPLIT_PATH
for _i in range(len(api.routes) - 1, -1, -1):
    if getattr(api.routes[_i], "path", None) == _SPLIT_FULL:
        del api.routes[_i]


@api.post(_SPLIT_PATH)
async def split_story(project_id: str, req: Request):
    """Phase 2 自动分场。

    调用 ai_local.split_story_with_llm（现返回 {"segments", "meta"}）：
      - 成功：meta 含 model / duration_ms / raw_preview / count；
      - 失败/不可用：meta 含 error（如 Ollama 未启动），自动回退正则拆分。
    返回 data={segments, count, source, meta}，供前端底部「推理进度」面板实时展示。
    """
    b = await _body(req)
    text = (b.get("story") or "").strip()
    if not text:
        # §5.2 跨阶段接线：P1 已扩写剧本时前端发空 story，后端读项目内 detailed_story
        # （与 extract_assets 同一兜底策略，见 _build_project_story_text）。
        conn = get_conn()
        try:
            text = _build_project_story_text(conn, project_id)
        finally:
            conn.close()
    if not text:
        raise ApiError("INVALID_PARAMS", "story 不能为空")

    model_config = b.get("model_config") or {}
    # 增强②：P1 已锁定角色摘要（可选），透传给拆分 LLM 作为上下文；缺失时 None → 行为与历史一致
    cast_summary = b.get("cast_summary") or None
    meta = {}
    if not model_config:
        # 缺模型配置时，用 planning 默认配置（来自 settings），保证本地/在线都能走通
        try:
            from ai_local import _get_llm_model_config
            model_config = _get_llm_model_config("planning")
        except Exception:
            model_config = {}
    # §4.2 步骤级进度：解析故事→调用模型拆解→解析并归一化场次
    from progress import ProgressEmitter
    task_id = "split-%s" % project_id
    trace_id = str(uuid.uuid4().hex)
    _emitter = ProgressEmitter(
        task_id, trace_id=trace_id,
        steps=["解析故事", "调用模型拆解", "解析并归一化场次"],
        model=(model_config.get("model") or "Ollama"))
    # 在线模型无读超时（必须等到响应），先推 start 让前台从 0 秒起就有「任务已启动」反馈
    _emitter.start(log="开始 AI 自动分场（等待在线模型返回，无超时限制）")
    try:
        # 关键：用 asyncio.to_thread 把同步 Ollama HTTP 调用丢到工作线程池
        # → FastAPI 事件循环不阻塞，/ollama/status 轮询 / stages-with-poses 等
        #   其他请求在 22 分钟长跑期间依然可以响应（修根因：之前单次 split 把整个 ASGI 卡死）。
        result = await asyncio.to_thread(split_story_with_llm, text, model_config, cast_summary, _emitter) or {}
        segs = result.get("segments")
        meta = result.get("meta") or {}
        source = meta.get("source") or ("llm" if segs else "regex")
    except Exception as e:
        logger.error("[split] LLM 拆解异常: %s", e)
        raise ApiError("LLM_CALL_FAILED", "分场模型调用失败：%s" % e)

    if segs:
        segments = _normalize_llm_segments(segs)
        source = "llm"
        if _emitter is not None and _emitter.status == "running":
            _emitter.step(2, "解析并归一化场次")
            _emitter.done(result={"count": len(segments)})
    else:
        # 模型已调用但未能产出有效场次：如实报错，不再静默回退正则分场
        err = meta.get("error") or "模型未返回有效场次"
        if _emitter is not None and _emitter.status == "running":
            _emitter.fail(err)
        raise ApiError("LLM_SPLIT_FAILED", "调用不到模型：%s" % err)

    # M3（手册 §4.1 / 契约 P2）：拆解完成 → 导演发言「共 N 分镜，其中 M 待绑定资产」
    # + 攒批推送 P2 A 类决策点（单片段时长上限；幂等）。
    try:
        from director.decision_engine import preflight_check
        preflight_check(project_id, "P2")
    except Exception as _e:
        logger.warning("[split] preflight P2 失败（忽略）: %s", _e)
    if segments:
        _n = len(segments)
        _m = sum(1 for s in segments if not s.get("asset_refs"))
        try:
            from realtime import publish_director_notice
            publish_director_notice(project_id, {
                "message": "拆解完成，共 %d 个分镜，其中 %d 个待绑定资产" % (_n, _m),
                "phase": "P2",
            })
        except Exception:
            logger.warning("[split] P2 拆解 notice 推送失败（忽略）")

    return ok({
        "segments": segments,
        "count": len(segments),
        "source": source,
        "meta": meta,
        "cast_summary": cast_summary or [],
    })


def _normalize_llm_segments(segs):
    """把 LLM 返回的 segments 规范化为与历史口径一致的结构（前 30 场 / 每场前 3 镜）。"""
    segments = []
    for i, seg in enumerate((segs or [])[:30]):
        if not isinstance(seg, dict):
            continue
        shots = seg.get("shots") or []
        norm_shots = []
        for j, sh in enumerate(shots[:3]):
            if not isinstance(sh, dict):
                continue
            sd = sh.get("duration")
            if sd:
                duration = int(sd)
            else:
                duration = int(seg.get("duration") or 10) // max(1, len(shots))
            norm_shots.append({
                "caption": sh.get("caption") or ("镜头%d" % (j + 1)),
                "description": sh.get("description") or sh.get("scene_desc") or (seg.get("scene_description") or "")[:80],
                "duration": int(duration),
                "shot_type": sh.get("shot_type") or "medium",
                "camera_movement": sh.get("camera_movement") or "static",
                "refs": sh.get("refs") or [],
            })
            # 以下为 §4.2 完整意图字段的缓存捕获（即便前端暂未逐列落库，拆分接口已返回，满足数据结构断言）
            cp = sh.get("camera_params") or {}
            style = sh.get("style") or {}
            spatial = sh.get("spatial") or {}
            norm_shots[-1].update({
                "camera_angle": sh.get("camera_angle") or cp.get("angle") or "eye_level",
                "focal_length": cp.get("focal_length") or sh.get("focal_length") or "50mm",
                "dialogue": sh.get("dialogue") or sh.get("audio_desc") or "",
                "action_text": sh.get("action") or sh.get("action_desc") or "",
                "style_json": json.dumps(style, ensure_ascii=False) if style else None,
                "spatial_json": json.dumps(spatial, ensure_ascii=False) if spatial else None,
            })
        seg_dur = int(seg.get("duration") or 10)
        _redistribute_durations(seg_dur, norm_shots)
        segments.append({
            "title": seg.get("title") or ("场次 %02d" % (i + 1)),
            "duration": seg_dur,
            "scene_description": seg.get("scene_description") or "",
            "summary": seg.get("summary") or "",
            "characters": seg.get("characters") or [],
            "shots": norm_shots,
        })
    return segments


def _regex_fallback_segments(text):
    """历史正则回退：按段落切分，识别说话人，构造 3 个固定模板分镜（时长 4/3/3=10）。"""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n|\r?\n", text) if len(p.strip()) >= 10]
    if not paragraphs:
        paragraphs = [text]
    segments = []
    for i, para in enumerate(paragraphs[:30]):
        chars = list(set(re.findall(r'[\u4e00-\u9fa5]{2,4}(?=说|道|问|答|笑|哭|喊|叫)', para)))[:5]
        sentences = re.split(r'[。！？]', para)
        summary = (sentences[0] + (sentences[1] if len(sentences) > 1 else "")).strip()[:120]
        shots = [
            {
                "caption": "开场",
                "description": summary,
                "duration": 4,
                "shot_type": "wide",
                "camera_angle": "eye_level",
                "camera_movement": "static",
                "focal_length": "35mm",
                "refs": [],
            },
            {
                "caption": "推进",
                "description": para[80:160] or "继续发展",
                "duration": 3,
                "shot_type": "medium",
                "camera_angle": "eye_level",
                "camera_movement": "static",
                "focal_length": "50mm",
                "refs": [],
            },
            {
                "caption": "收尾",
                "description": para[160:240] or "场景结束",
                "duration": 3,
                "shot_type": "close_up",
                "camera_angle": "low_angle",
                "camera_movement": "static",
                "focal_length": "85mm",
                "refs": [],
            },
        ]
        max_shots = max(1, min(3, len(para) // 40))
        seg = {
            "title": "场次 %02d" % (i + 1),
            "duration": 10,
            "scene_description": para[:240],
            "summary": summary or para[:120],
            "characters": chars,
            "shots": shots[:max_shots],
        }
        _redistribute_durations(seg["duration"], seg["shots"])
        segments.append(seg)
    return segments


# ---- 项目列表（项目中心页面）----
# 优化：user_id 过滤 + 按需取列（不 SELECT *）+ 复合索引加速
# 覆盖 routers_compiled 中旧 list_projects（缺 user_id 过滤、SELECT *、无索引），按 facade 既定范式先删旧路由再重注册。
_PROJECTS_LIST_PATH = "/projects"
_PROJECTS_LIST_FULL = (getattr(api, "prefix", "") or "") + _PROJECTS_LIST_PATH
for _i in range(len(api.routes) - 1, -1, -1):
    if getattr(api.routes[_i], "path", None) == _PROJECTS_LIST_FULL:
        del api.routes[_i]

_PROJECT_LIST_COLS = "project_id,name,description,project_type,ratio,resolution,preset_id,is_favorite,is_draft,progress,tags,ai_model,engine,content_structure,thumbnail_url,created_at,updated_at,last_opened_at"

@api.get("/projects")
async def list_projects(type: str = None, page: int = 1, size: int = 50,
                      is_favorite: int = None, is_draft: int = None, q: str = None):
    """项目中心列表（优化版：user_id 过滤 + 按需列，避免全表扫描）。"""
    conn = get_conn()
    try:
        where = "WHERE user_id=? AND deleted_at IS NULL"
        params = [SINGLE_USER_ID]
        if type:
            where += " AND project_type=?"
            params.append(type)
        if is_favorite is not None:
            where += " AND is_favorite=?"
            params.append(is_favorite)
        if is_draft is not None:
            where += " AND is_draft=?"
            params.append(is_draft)
        if q:
            where += " AND name LIKE ?"
            params.append("%" + q + "%")

        total = fetch_one(conn, "SELECT COUNT(*) c FROM projects " + where, params)["c"]
        rows = fetch_all(
            conn,
            "SELECT " + _PROJECT_LIST_COLS + " FROM projects " + where
            + " ORDER BY updated_at DESC LIMIT ? OFFSET ?",
            params + [size, (page - 1) * size],
        )
        items = [_clean("projects", r) for r in rows]
        # content_structure 不在 _clean 的白名单里（该白名单在编译产物 routers_compiled
        # 中，无法改源码），但项目中心的「新版工作台」入口需要它来区分三级结构/旧结构。
        # 这里逐行补回，避免改动全局白名单影响其他端点。
        for _it, _r in zip(items, rows):
            _it["content_structure"] = _r["content_structure"]
    finally:
        conn.close()

    return ok(paginate(items, total, page, size))


# ---- 项目创建恢复（2026-09-17 排障修复）----
# 历史 bug：上方 list_projects 优化重注册（729-731）按路径删除 /api/v1/projects 的
# GET+POST 两条路由后仅重注册 GET，导致 POST /api/v1/projects（新建项目）自 405 Method Not Allowed。
# 权威 .pyc 中 create_project(req) 实现仍完整存在（见 _vendor/routers_compiled.cpython-313.pyc），
# 这里将其补注册回 api（幂等：若已存在则跳过）。
if not any(getattr(r, "path", None) == _PROJECTS_LIST_FULL
           and "POST" in (getattr(r, "methods", None) or set()) for r in api.routes):

    @api.post("/projects")
    async def restore_create_project(req: Request):
        """新建项目（复用编译基线的 create_project 实现）。"""
        return await create_project(req)


# --- 资产初始化：从剧本一键提取 + 批量创建（Phase 1 闭环） ---

def _build_project_story_text(conn, project_id):
    """把项目下已导入的场次/分镜文本合并为供 LLM 分析的剧本文本。

    优先使用 P1 扩写产物 detailed_story（§5.2：P2 直接引用项目内详细剧本，禁止重选文件）；
    缺省回退到已导入场次/分镜聚合（向后兼容）。
    """
    # 优先：detailed_story（P1 扩写产物，含设定总表 + 分场描述）
    try:
        row = fetch_one(conn, "SELECT detailed_story FROM projects WHERE project_id=?", (project_id,))
        ds = (row or {}).get("detailed_story") if row else None
        if isinstance(ds, str) and ds.strip():
            try:
                ds_obj = json.loads(ds)
            except Exception:
                ds_obj = None
        elif isinstance(ds, dict):
            ds_obj = ds
        else:
            ds_obj = None
        if isinstance(ds_obj, dict):
            parts = []
            setting = ds_obj.get("setting") or {}
            # 全局画风锁：全片统一美术风格/色板/渲染基调，下游分镜/画面必须沿用，解决画风漂移
            style_bits = []
            if setting.get("art_style"):
                style_bits.append("全片统一美术风格：%s" % setting["art_style"])
            if setting.get("color_palette"):
                style_bits.append("全片统一色板：%s" % setting["color_palette"])
            if setting.get("render_spec"):
                style_bits.append("统一渲染基调：%s" % setting["render_spec"])
            if style_bits:
                parts.append("【全片画风锁（所有分镜/画面必须统一遵循，禁止漂移）】\n" + "\n".join(style_bits))
            # 角色固定视觉锚点（禁止漂移）
            char_lines = []
            for c in (setting.get("characters") or []):
                if not isinstance(c, dict):
                    continue
                name = c.get("name") or "?"
                idc = c.get("identity_card_draft") or {}
                va = c.get("visual_anchors") or ""
                bits = []
                for k in ("outfit", "hairstyle", "body_type"):
                    if idc.get(k):
                        bits.append("%s：%s" % (k, idc[k]))
                line = "角色 %s" % name
                if bits:
                    line += "（" + "；".join(bits) + "）"
                if va:
                    line += "，固定视觉锚点：%s" % va
                char_lines.append(line)
            if char_lines:
                parts.append("【角色固定视觉锚点（生成角色视觉时禁止漂移）】\n" + "\n".join(char_lines))
            # 分场：用详细描述 description（而非一句话 summary）喂给 P2 分镜拆解
            scs = ds_obj.get("scenes") or []
            scene_blocks = []
            for idx, s in enumerate(scs, 1):
                if not isinstance(s, dict):
                    continue
                head = "# 第%d场 %s" % (idx, s.get("title") or "")
                meta_bits = []
                if s.get("location"):
                    meta_bits.append("地点：%s" % s["location"])
                if s.get("time"):
                    meta_bits.append("时段：%s" % s["time"])
                if s.get("weather"):
                    meta_bits.append("天气：%s" % s["weather"])
                if s.get("characters"):
                    meta_bits.append("出场：%s" % "、".join(s["characters"]))
                body = s.get("description") or s.get("summary") or ""
                block = head
                if meta_bits:
                    block += "\n" + "；".join(meta_bits)
                block += "\n" + body
                if s.get("dialogue"):
                    block += "\n台词：" + s["dialogue"]
                if s.get("visual_refs"):
                    block += "\n视觉锚点：" + "；".join(s["visual_refs"])
                scene_blocks.append(block)
            if scene_blocks:
                parts.append("【剧情分场（含视听描述，分镜/画面生成必须基于 description）】\n" + "\n\n".join(scene_blocks))
            if parts:
                return "\n\n".join(parts)
    except Exception:
        pass
    # 回退：聚合已导入场次/分镜
    segs = fetch_all(conn, 'SELECT segment_id, title, scene_description FROM segments WHERE project_id=? ORDER BY "index"', (project_id,))
    parts = []
    for s in segs:
        header = "# %s" % (s.get("title") or "片段")
        body = (s.get("scene_description") or "").strip()
        seg_text = "\n".join([x for x in [header, body] if x])
        shots = fetch_all(conn, 'SELECT description, voiceover, dialogue FROM shots WHERE segment_id=? ORDER BY "index"', (s.get("segment_id"),))
        shot_texts = []
        for sh in shots:
            txt = " ".join([sh.get("description") or "", sh.get("voiceover") or "", sh.get("dialogue") or ""]).strip()
            if txt:
                shot_texts.append(txt)
        if shot_texts:
            seg_text += "\n" + "\n".join(shot_texts)
        if seg_text.strip():
            parts.append(seg_text)
    return "\n\n".join(parts)


_EXTRACT_PATH = "/projects/{project_id}/extract-assets"
@api.post(_EXTRACT_PATH)
async def extract_assets(project_id: str, req: Request):
    """从项目已有场次/分镜或用户提供的 story 中提取角色/场景/道具候选。

    请求体：{story?: string, model_config?: {...}}
    返回：{roles, scenes, props, meta}
    """
    b = await _body(req)
    story = (b.get("story") or "").strip()
    if not story:
        conn = get_conn()
        try:
            story = _build_project_story_text(conn, project_id)
        finally:
            conn.close()
    if not story:
        raise ApiError("NO_STORY", "项目中暂无场次/分镜，请在请求体提供 story 文本")
    model_config = b.get("model_config") or {}
    # §4.2 步骤级进度：解析剧本→调用模型识别实体→解析并归一化资产→导演校验（完整性）
    from progress import ProgressEmitter
    task_id = "extract-%s" % project_id
    trace_id = str(uuid.uuid4().hex)
    _emitter = ProgressEmitter(
        task_id, trace_id=trace_id,
        # 拆分执行：新增「生成角色身份卡」步骤（extract_assets_from_story 步骤②）
        steps=["解析剧本", "调用模型识别实体", "解析并归一化资产",
               "生成角色身份卡", "导演校验（完整性）"],
        model=(model_config.get("model") or "Ollama"))
    # M3（手册 §3.2.3）：进入 P1 资产初始化即攒批推送 A 类决策点（视觉风格/真人参考），
    # 幂等：已 pending 复用、已 resolved 跳过（不重复问）。
    try:
        from director.decision_engine import preflight_check
        preflight_check(project_id, "P1")
    except Exception as _e:
        logger.warning("[extract-assets] preflight P1 失败（忽略）: %s", _e)
    # 用 asyncio.to_thread 包装同步 Ollama 调用，避免事件循环被 extract 卡死（修根因）；
    # 同线程内 ProgressEmitter 实时推 WS（task:{task_id}）供前端任务卡回显。
    result = await asyncio.to_thread(extract_assets_from_story, story, model_config, _emitter)
    # 导演监督（§6 P1 提取完整性）：缺失资产命中才推 director.review，无风险静默
    try:
        _missing = (result.get("meta") or {}).get("missing_assets") or []
        if _missing:
            from director.review_engine import publish_review_if_risk
            publish_review_if_risk(project_id, "P1",
                                   {"missing_assets": _missing}, operation="extract_assets")
    except Exception as _e:
        logger.warning("[extract-assets] 导演审查发布失败（忽略）: %s", _e)
    # 即使 LLM 失败也把 meta.error 返回给前端，前端可提示用户
    return ok(result)


_EXTRACT_ONE_PATH = "/projects/{project_id}/extract-assets/one"
@api.post(_EXTRACT_ONE_PATH)
async def extract_asset_one(project_id: str, req: Request):
    """逐一提取单个资产卡（角色/场景/道具）+ 追问重生成（2026-09-17 晚新增）。

    输入源：扩写产出的详细剧本（detailed_story），而非原始剧本——
    P1 前三阶段（导入/扩写/九域）产物正式服务资产提取。
    请求体：{kind: 'role'|'scene'|'prop', name?: str, existing?: {...},
             feedback?: str(追问), model_config?: {...}, parent_log_id?: str}
    返回：{asset: {...}, meta: {...}}；模型失败 raise 5xx（显式不静默）。
    """
    b = await _body(req)
    kind = (b.get("kind") or "").strip()
    if kind not in {"role", "scene", "prop"}:
        raise ApiError("EXTRACT_KIND_INVALID", "kind 必须是 role / scene / prop 之一")
    name = (b.get("name") or "").strip()
    feedback = (b.get("feedback") or "").strip()
    existing = b.get("existing")
    if existing is not None and not isinstance(existing, dict):
        raise ApiError("EXTRACT_KIND_INVALID", "existing 必须是对象")
    # 读扩写详细剧本
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT detailed_story FROM projects WHERE project_id=?", (project_id,))
    finally:
        conn.close()
    if not row:
        raise ApiError("PROJECT_NOT_FOUND", "项目不存在")
    raw_ds = row.get("detailed_story")
    detailed = None
    if raw_ds:
        try:
            detailed = json.loads(raw_ds) if isinstance(raw_ds, str) else raw_ds
        except (ValueError, TypeError):
            detailed = None
    if not detailed or not isinstance(detailed, dict):
        raise ApiError("NO_DETAILED_STORY", "项目中暂无扩写剧本，请先在 P1 完成剧本扩写后再提取资产")
    model_config = b.get("model_config") or {}
    compact = bool(b.get("compact"))
    type_label = {"role": "角色", "scene": "场景", "prop": "道具"}[kind]
    op_label = "资产提取·%s：%s" % (type_label, name or "自动")
    if feedback:
        op_label += "（追问）"
    llm_ctx = {"kind": "extract", "op_label": op_label, "project_id": project_id,
               "parent_id": b.get("parent_log_id") or None,
               "op_key": "extract|%s|资产提取·%s" % (project_id, type_label)}
    try:
        result = await asyncio.to_thread(
            extract_single_asset, detailed, kind, name or None, existing, feedback or None,
            model_config, llm_ctx, compact)
    except Exception as e:
        raise ApiError("EXTRACT_ONE_LLM_FAILED", "单资产提取模型调用失败：%s" % e)
    asset = result.get("asset")
    if asset is None:
        err = (result.get("meta") or {}).get("error") or "模型未产出有效资产卡"
        raise ApiError("EXTRACT_ONE_LLM_FAILED", err)
    return ok(result)


# --- 提取草稿持久化（2026-09-17 深夜：刷新恢复，防止已生成未创建的卡丢失）---
_EXTRACT_DRAFT_PATH = "/projects/{project_id}/extract-draft"


@api.get(_EXTRACT_DRAFT_PATH)
async def get_extract_draft(project_id: str):
    """读取项目提取草稿（队列 + 已生成卡）；无草稿返回 {has_draft:false}。"""
    conn = get_conn()
    try:
        stored = get_setting(conn, "extract_draft:" + project_id, None)
    finally:
        conn.close()
    if not stored or not isinstance(stored.get("queue"), list):
        return ok({"has_draft": False, "queue": None})
    return ok({"has_draft": True, "queue": stored["queue"], "updated_at": stored.get("updated_at")})


@api.post(_EXTRACT_DRAFT_PATH)
async def save_extract_draft(project_id: str, req: Request):
    """保存/更新提取草稿（整队列 upsert，幂等）。body: {queue: [...]}。"""
    b = await _body(req)
    queue = b.get("queue")
    if queue is None or not isinstance(queue, list):
        raise ApiError("EXTRACT_DRAFT_INVALID", "queue 必须是数组")
    conn = get_conn()
    try:
        set_setting(conn, "extract_draft:" + project_id, {
            "queue": queue,
            "updated_at": int(time.time()),
        })
    finally:
        conn.close()
    return ok({"saved": True, "count": len(queue)})


@api.delete(_EXTRACT_DRAFT_PATH)
async def clear_extract_draft(project_id: str):
    """清除项目提取草稿（全部创建/跳过完成后调用，幂等）。"""
    conn = get_conn()
    try:
        conn.execute("DELETE FROM settings WHERE key=?", ("extract_draft:" + project_id,))
        conn.commit()
    finally:
        conn.close()
    return ok({"cleared": True})


# --- §3.1 / §3.4 资产产出校验：写阶段重算 status（契约驱动，幂等）---
def recompute_asset_status(asset_id):
    """依据数据契约（contracts）重算资产最终态：必填字段全满足 → 'ready'，否则 → 'draft'。
    failed 态不自动变更（需人工 / 重排恢复）。仅当结果与当前态不同才落库，保持幂等。"""
    from contracts import evaluate_status, build_asset_contract_data, ContractType
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT asset_id, type, status FROM assets WHERE asset_id=?", (asset_id,))
        if not row:
            return
        cur = (row.get("status") or "draft")
        if cur == "failed":
            return
        ct = {"role": ContractType.ASSET_ROLE, "scene": ContractType.ASSET_SCENE,
              "prop": ContractType.ASSET_PROP}.get(row.get("type"))
        if not ct:
            return
        asset_row = fetch_one(conn, "SELECT * FROM assets WHERE asset_id=?", (asset_id,))
        identity_card = None
        reference_set = None
        face_vector_present = False
        if row.get("type") == "role":
            ic = fetch_one(conn,
                           "SELECT outfit, hairstyle, body_type, consistency_sentence, face_vector "
                           "FROM identity_card WHERE asset_id=?", (asset_id,))
            if ic:
                identity_card = {k: ic.get(k) for k in
                                ("outfit", "hairstyle", "body_type", "consistency_sentence", "face_vector")}
                face_vector_present = bool(ic.get("face_vector"))
            refs = fetch_all(conn, "SELECT ref_kind, image_url FROM asset_reference_set WHERE asset_id=?",
                             (asset_id,))
            sp, poses = None, []
            for r in refs:
                if r.get("ref_kind") == "standard_portrait":
                    sp = r.get("image_url")
                else:
                    poses.append(r.get("image_url"))
            reference_set = {"standard_portrait": sp, "poses": poses}
            st = fetch_one(conn,
                           "SELECT 1 FROM asset_stages WHERE asset_id=? AND face_vector IS NOT NULL "
                           "AND face_vector != '' LIMIT 1", (asset_id,))
            if st:
                face_vector_present = True
        data = build_asset_contract_data(asset_row, identity_card, reference_set, face_vector_present)
        new_status = evaluate_status(ct, data)  # 返回 'ready' / 'draft' 字符串
        if new_status != cur:
            conn.execute("UPDATE assets SET status=? WHERE asset_id=?", (new_status, asset_id))
            conn.commit()
    finally:
        conn.close()


# --- 偏差3 §5.1：P1 资产初始化阶段依据扩写设定派生全局风格锚点 ---
def _derive_style_spec(setting):
    """从扩写设定（画风/年代/氛围）派生风格锚点（光照/色温/情绪）。"""
    setting = setting or {}
    mood = (setting.get("mood") or setting.get("tone") or setting.get("atmosphere") or "").strip()
    tone = (setting.get("tone") or "").strip()
    low = (mood + " " + tone).lower()
    if any(k in low for k in ("暖", "warm", "温馨", "黄昏", "夕阳", "暖阳")):
        lighting, color_temperature = "柔光", 3200
    elif any(k in low for k in ("冷", "cold", "阴", "雨", "夜", "悬疑", "压抑", "冷峻")):
        lighting, color_temperature = "硬光", 6500
    else:
        lighting, color_temperature = "自然光", 5000
    return {"mood": mood, "lighting": lighting, "color_temperature": color_temperature}


def _upsert_p1_style_anchor(project_id, setting):
    """P1 资产初始化：派生并持久化全局风格锚点（画风/年代驱动）。
    若项目已有锚点则更新，否则新建；与 P2 视觉控制生成的锚点共用 projects.style_anchor_id。"""
    import db as _db
    spec = _derive_style_spec(setting)
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT style_anchor_id FROM projects WHERE project_id=?", (project_id,))
        existing = (row or {}).get("style_anchor_id")
        if existing:
            conn.execute(
                "UPDATE style_anchors SET lighting=?, color_temperature=?, mood=? WHERE anchor_id=?",
                (spec["lighting"], spec["color_temperature"], spec["mood"], existing))
        else:
            _db.save_style_anchor(project_id, "", spec["lighting"], spec["color_temperature"], spec["mood"])
        conn.commit()
    finally:
        conn.close()


_BATCH_ASSET_PATH = "/projects/{project_id}/assets/batch"
@api.post(_BATCH_ASSET_PATH)
async def batch_create_project_assets(project_id: str, req: Request):
    """批量创建本集资产（is_global=0）。

    请求体：{assets: [{name, type, role_type?, description?, tags?}]}
    幂等：同一 project_id 下同名资产（忽略大小写）会被跳过。
    返回：{created:[...], skipped:[...], count}
    """
    b = await _body(req)
    assets = b.get("assets")
    if not isinstance(assets, list) or not assets:
        raise ApiError("INVALID_PARAMS", "assets 必须是数组")

    valid_types = {"role", "scene", "prop"}
    valid_role_types = {"protagonist", "supporting", "antagonist"}
    clean = []
    for a in assets:
        if not isinstance(a, dict):
            continue
        name = str(a.get("name") or "").strip()[:128]
        t = str(a.get("type") or "").strip().lower()
        if not name or t not in valid_types:
            continue
        rt = str(a.get("role_type") or "").strip().lower()
        entry = {
            "name": name,
            "type": t,
            "role_type": rt if t == "role" and rt in valid_role_types else None,
            "description": str(a.get("description") or "").strip()[:512],
            "tags": [],
        }
        # 身份卡草稿（设计文档 §3.2）：P1 提取产出的 outfit/hairstyle/body_type 落 identity_card
        icd = a.get("identity_card_draft") or {}
        if t == "role" and isinstance(icd, dict):
            entry["identity_card_draft"] = {
                "outfit": str(icd.get("outfit") or "").strip()[:64],
                "hairstyle": str(icd.get("hairstyle") or "").strip()[:64],
                "body_type": str(icd.get("body_type") or "").strip()[:64],
                # 身份硬属性：锁定年龄/性别/面部特征，根治生图形象漂移
                "age": str(icd.get("age") or "").strip()[:32],
                "gender": str(icd.get("gender") or "").strip()[:16],
                "face": str(icd.get("face") or "").strip()[:128],
            }
        # 生图提示词 + 一致性锚点：P1 提取即落库，下游分镜/出图直接引用。
        # 缺失时 assets.prompt 为 NULL，分镜无画面依据可引用（视频质量差的根因之一）。
        _p = str(a.get("prompt") or "").strip()
        if _p:
            entry["prompt"] = _p[:600]
        _cs = str(a.get("consistency_sentence") or "").strip()
        if _cs:
            entry["consistency_sentence"] = _cs[:200]
        tags = a.get("tags")
        if isinstance(tags, list):
            entry["tags"] = [str(x).strip()[:32] for x in tags if str(x).strip()][:10]
        clean.append(entry)
    if not clean:
        raise ApiError("INVALID_PARAMS", "没有有效的资产可创建")

    conn = get_conn()
    created = []
    skipped = []
    try:
        existing_rows = fetch_all(conn, "SELECT name FROM assets WHERE project_id=? AND is_global=0", (project_id,))
        existing = {r["name"].lower() for r in existing_rows if r.get("name")}
        now = int(time.time())
        for entry in clean:
            if entry["name"].lower() in existing:
                skipped.append(entry["name"])
                continue
            aid = uid()
            params = {
                "asset_id": aid,
                "user_id": SINGLE_USER_ID,
                "name": entry["name"],
                "type": entry["type"],
                "description": entry["description"],
                "tags": json.dumps(entry["tags"], ensure_ascii=False) if entry["tags"] else None,
                "is_global": 0,
                "project_id": project_id,
                "created_at": now,
                "updated_at": now,
            }
            if entry["role_type"]:
                params["role_type"] = entry["role_type"]
            # 生图提示词 / 一致性锚点落 assets 主表，供分镜编排与出图直接引用
            if entry.get("prompt"):
                params["prompt"] = entry["prompt"]
            if entry.get("consistency_sentence"):
                params["consistency_sentence"] = entry["consistency_sentence"]
            cols = list(params.keys())
            placeholders = ",".join("?" * len(cols))
            conn.execute("INSERT INTO assets (%s) VALUES (%s)" % (",".join(cols), placeholders), tuple(params.values()))
            # 身份卡草稿落库（设计文档 §3.2）：提取即建草稿，用户可在身份卡面板修正
            icd = entry.get("identity_card_draft")
            _cs = entry.get("consistency_sentence", "")
            if entry["type"] == "role" and icd:
                conn.execute(
                    "INSERT OR REPLACE INTO identity_card "
                    "(asset_id, outfit, hairstyle, body_type, consistency_sentence, age, gender, face_features) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (aid, icd.get("outfit", ""), icd.get("hairstyle", ""), icd.get("body_type", ""), _cs,
                     icd.get("age", ""), icd.get("gender", ""), icd.get("face", "")))
            elif _cs:
                # 非角色资产（场景/道具）同样需要一致性锚点，避免场景跨镜头漂移
                conn.execute(
                    "INSERT OR REPLACE INTO identity_card "
                    "(asset_id, outfit, hairstyle, body_type, consistency_sentence, age, gender, face_features) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (aid, "", "", "", _cs, "", "", ""))
            created.append({
                "asset_id": aid,
                "name": entry["name"],
                "type": entry["type"],
                "role_type": entry["role_type"],
                "description": entry["description"],
                "identity_card_draft": icd,
            })
            existing.add(entry["name"].lower())
            log_operation(conn, "asset_create", object_type="asset", object_id=aid,
                          object_name=entry["name"], diff={"type": entry["type"], "source": "batch_extract"})
        conn.commit()
    except Exception as e:
        logger.exception("[assets/batch] 批量创建资产失败")
        raise ApiError("BATCH_CREATE_FAILED", "批量创建资产失败：%s" % e)
    finally:
        conn.close()
    for c in created:
        recompute_asset_status(c["asset_id"])
    return ok({"created": created, "skipped": skipped, "count": len(created)})


_ASSET_ARCHIVE_CLEAR_PATH = "/projects/{project_id}/assets/archive-clear"
@api.post(_ASSET_ARCHIVE_CLEAR_PATH)
async def archive_clear_project_assets(project_id: str, req: Request):
    """清空本集资产 → 移入全集档案库（只解绑，绝不删除）。

    语义（用户硬约束）：「清空」仅让资产**不再属于当前项目**，资产本体完整保留——
    assets 行、identity_card、asset_stages（含 512 维向量）、asset_reference_set
    参考图与磁盘图片文件一律不动。

    实现：把本集资产（project_id=? AND is_global=0）的 is_global 置 1。
      · 本集列表（routers_compiled.list_project_assets）查询为
        `WHERE is_global=0 AND project_id=?` → 资产从本集视图消失（达成「清空」）；
      · 全集/档案库列表按 `is_global !== 0` 过滤 → 资产进入档案库仍可见，
        且全集卡片自带「复用至本集」，随时可原样导回（达成「不删除」）。
    """
    conn = get_conn()
    moved = []
    try:
        rows = fetch_all(conn,
                         "SELECT asset_id, name FROM assets "
                         "WHERE project_id=? AND is_global=0", (project_id,))
        moved = [{"asset_id": r["asset_id"], "name": r["name"]} for r in rows]
        if moved:
            conn.execute(
                "UPDATE assets SET is_global=1, updated_at=? "
                "WHERE project_id=? AND is_global=0",
                (int(time.time()), project_id))
            conn.commit()
    except Exception as e:
        logger.exception("[assets/archive-clear] 清空本集资产失败")
        raise ApiError("ARCHIVE_CLEAR_FAILED", "清空本集资产失败：%s" % e)
    finally:
        conn.close()
    logger.info("[assets/archive-clear] pid=%s moved=%d（解绑入档案库，未删除任何行/文件）",
                project_id, len(moved))
    return ok({"moved": len(moved), "assets": moved})


# --- F1：删除资产/阶段后级联清理悬空引用（根因修复） ---
# 引用以 asset_id（可选 stage_id）为键「全局」清理，与所属项目无关：
#   - segment_asset_refs：DELETE 匹配行（归一化表）
#   - shots.asset_refs：逐镜头解析 JSON 文本列，剔除悬空引用（渲染 @chip 的权威来源）
# 设计为「附加端点」，不改动编译模块中的 delete_asset / del_stage，零回归风险；
# 任何删除资产/阶段的调用方在成功后显式调用本端点即可保证引用一致性（INV-1）。
_PRUNE_PATH = "/projects/{project_id}/prune-refs"
@api.post(_PRUNE_PATH)
async def prune_asset_refs(project_id: str, req: Request):
    """删除资产/阶段后级联清理悬空 @引用（F1）。

    请求体：{ asset_id: str (必填), stage_id?: str }
      - 删资产：清理全部 asset_id 匹配的引用（不论 stage_id）
      - 删阶段：仅清理 asset_id + stage_id 同时匹配的引用
    返回：{ cleaned_segments, cleaned_shots }
    """
    b = await _body(req)
    asset_id = b.get("asset_id")
    stage_id = b.get("stage_id") or None
    if not asset_id:
        raise ApiError("INVALID_PARAMS", "asset_id 必填")
    conn = get_conn()
    try:
        if stage_id:
            conn.execute(
                "DELETE FROM segment_asset_refs WHERE asset_id=? AND stage_id=?",
                (asset_id, stage_id),
            )
        else:
            conn.execute("DELETE FROM segment_asset_refs WHERE asset_id=?", (asset_id,))
        rows = fetch_all(conn,
            "SELECT shot_id, segment_id, asset_refs FROM shots "
            "WHERE asset_refs IS NOT NULL AND asset_refs <> ''")
        cleaned_shots = 0
        cleaned_segments = set()
        for r in rows:
            raw = r.get("asset_refs")
            if not raw:
                continue
            try:
                arr = json.loads(raw) if isinstance(raw, str) else (raw if isinstance(raw, list) else [])
            except Exception:
                continue
            if not isinstance(arr, list):
                continue
            if stage_id:
                new = [x for x in arr
                       if not (isinstance(x, dict) and x.get("asset_id") == asset_id
                               and (x.get("stage_id") or None) == stage_id)]
            else:
                new = [x for x in arr
                       if not (isinstance(x, dict) and x.get("asset_id") == asset_id)]
            if len(new) != len(arr):
                conn.execute("UPDATE shots SET asset_refs=? WHERE shot_id=?",
                             (json.dumps(new, ensure_ascii=False), r["shot_id"]))
                cleaned_shots += 1
                if r.get("segment_id"):
                    cleaned_segments.add(r["segment_id"])
        conn.commit()
    finally:
        conn.close()
    return ok({"cleaned_segments": len(cleaned_segments), "cleaned_shots": cleaned_shots})


# --- delete_segment：修复逻辑反转（分镜编排删除空白分场报"片段不存在"） ---
# 旧编译产物写成 `if target: raise '片段不存在'`，即「片段存在反而报错」，导致删除任何真实
# 分场 / 空白分场都报"片段不存在"且删不掉；反之不存在的分场反而能"删成功"。此处删旧路由
# 并以修正实现重注册（`if not target: raise '片段不存在'`）。
_DELETE_SEG_PATH = "/projects/{project_id}/segments/{segment_id}"
_DELETE_SEG_FULL = (getattr(api, "prefix", "") or "") + _DELETE_SEG_PATH
for _i in range(len(api.routes) - 1, -1, -1):
    _rp = getattr(api.routes[_i], "path", None)
    _rm = getattr(api.routes[_i], "methods", None) or set()
    if _rp == _DELETE_SEG_FULL and "DELETE" in _rm:
        del api.routes[_i]


@api.delete(_DELETE_SEG_PATH)
async def delete_segment(project_id: str, segment_id: str):
    """覆盖编译产物中的 delete_segment，修正「片段存在反而报不存在」的逻辑反转（FIX）。"""
    conn = get_conn()
    try:
        segs = fetch_all(conn, 'SELECT * FROM segments WHERE project_id=? ORDER BY "index" ASC', (project_id,))
        if len(segs) <= 1:
            raise ApiError('INVALID_PARAMS', '至少保留一个片段，无法删除')
        target = fetch_one(conn, 'SELECT * FROM segments WHERE segment_id=?', (segment_id,))
        if not target:
            raise ApiError('INVALID_PARAMS', '片段不存在')
        conn.execute('DELETE FROM shots WHERE segment_id=?', (segment_id,))
        conn.execute('DELETE FROM segment_asset_refs WHERE segment_id=?', (segment_id,))
        conn.execute('DELETE FROM segments WHERE segment_id=?', (segment_id,))
        remaining = fetch_all(conn, 'SELECT * FROM segments WHERE project_id=? ORDER BY "index" ASC', (project_id,))
        for i, s in enumerate(remaining):
            conn.execute('UPDATE segments SET "index"=? WHERE segment_id=?', (i + 1, s['segment_id']))
        conn.commit()
    finally:
        conn.close()
    return ok({'deleted': segment_id, 'remaining': len(remaining)})
from realtime import publish as ws_publish  # noqa: E402
from director.scheduler import GlobalScheduler  # noqa: E402

# 进程内运行态表（骨架阶段：内存态，重启即丢；full 版可落 director_runs 表）
_DIRECTOR_RUNS = {}
_DIRECTOR_LOCK = threading.Lock()


def _director_on_progress(project_id, run_id, node_id, status, progress, info):
    """on_progress 回调：把节点进度经现有 WS 网关推送（§6 进度透出 / REDUN-01）。"""
    ws_publish("director:%s" % project_id, "progress", {
        "run_id": run_id, "node": node_id, "status": status,
        "progress": progress, "info": info,
    })
    # DirectorOrb v2：同一频道推送 orb_dag_state（悬浮球「正在执行」呼吸态数据源）
    ws_publish("director:%s" % project_id, "orb_dag_state", {
        "run_id": run_id, "node": node_id, "status": status,
        "progress": progress, "info": info,
    })


@api.post("/projects/{project_id}/director-run")
async def director_run(project_id: str, req: Request):
    """导演一站式生成入口（N01→N09 全链路编排）。

    请求体（均可选）：
      - story: 覆盖用剧本文本；缺省则从本项目已导入场次/分镜聚合（_build_project_story_text）
      - model_config: 透传给 ai_local（Ollama/ComfyUI/在线 本地或在线切换）
      - start_node: 断点续跑起点（默认 N01）
    返回：{ run_id, status: 'running', trace_id }；进度经 WS 频道 director:<project_id> 推送。
    """
    b = await _body(req)
    # 剧本：优先用请求体，否则聚合项目已导入场次/分镜
    story = (b.get("story") or "").strip()
    if not story:
        conn = get_conn()
        try:
            story = _build_project_story_text(conn, project_id)
        finally:
            conn.close()
    # 透传前端 Director 参数配置面板下发的全部生产参数（手册 §3.2/§3.3/§3.4）：
    # resolution/aspect_ratio/seed_strategy/enable_real_asset(N03)、enable_tail_frame/
    # priority_level(N04)、face_restore/enable_quality_check/target_*(N06/N08)、
    # tts/bgm/subtitle/transitions/post_process(N06/N08 合成)。
    # 禁止低配：原实现仅透传 story+model_config，导致全局参数被丢弃、N03/N04/N06 拿不到配置。
    params = dict(b) if isinstance(b, dict) else {}
    params["story"] = story
    if b.get("model_config"):
        params["model_config"] = b["model_config"]

    run_id = uid()
    trace_id = "DR-%s" % run_id  # 与 run_id 同源，便于关联

    def _worker():
        scheduler = GlobalScheduler()
        try:
            result = scheduler.run(
                project_id, user_id=SINGLE_USER_ID, params=params,
                start_node=b.get("start_node") or "N01",
                trace_id=trace_id,
                on_progress=lambda node_id, status, progress, info:
                    _director_on_progress(project_id, run_id, node_id, status, progress, info),
            )
            snap = result.to_dict()
            with _DIRECTOR_LOCK:
                _DIRECTOR_RUNS[run_id] = {
                    "status": "done" if result.ok else "failed",
                    "project_id": project_id, "trace_id": trace_id,
                    "final_output": result.final_output,
                    "snapshot": snap, "created_at": int(time.time()),
                }
            ws_publish("director:%s" % project_id, "completed", {
                "run_id": run_id, "ok": result.ok,
                "final_output": result.final_output,
                "node_status": snap.get("node_status"),
            })
        except Exception as e:  # 兜底：任何未捕获异常都收敛为 error，不静默吞（CLOSE-02）
            logger.exception("[director-run] 未捕获异常 run_id=%s", run_id)
            with _DIRECTOR_LOCK:
                _DIRECTOR_RUNS[run_id] = {
                    "status": "error", "project_id": project_id,
                    "trace_id": trace_id, "error": str(e),
                    "created_at": int(time.time()),
                }
            ws_publish("director:%s" % project_id, "error", {"run_id": run_id, "error": str(e)})

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    with _DIRECTOR_LOCK:
        _DIRECTOR_RUNS[run_id] = {
            "status": "running", "project_id": project_id,
            "trace_id": trace_id, "created_at": int(time.time()),
        }
    return ok({"run_id": run_id, "status": "running", "trace_id": trace_id})


@api.get("/projects/{project_id}/director-run")
async def director_runs_list(project_id: str):
    """列出该项目下的导演运行记录（内存态）。"""
    with _DIRECTOR_LOCK:
        items = [
            {"run_id": k, **v} for k, v in _DIRECTOR_RUNS.items()
            if v.get("project_id") == project_id
        ]
    return ok({"runs": items})


@api.get("/projects/{project_id}/director-run/{run_id}")
async def director_run_status(project_id: str, run_id: str):
    """查询单次导演运行的进度/结果。"""
    with _DIRECTOR_LOCK:
        r = _DIRECTOR_RUNS.get(run_id)
    if not r or r.get("project_id") != project_id:
        raise ApiError("NOT_FOUND", "run_id 不存在或不属于该项目")
    return ok(r)


# ======================================================================
# 真人资产 512 维身份特征向量：提取 / 状态查询（手册 §5.1 / §5.3）
# Layer 3 资产调用接口需向前端暴露「是否已提取 512 维系向量 + 触发预提取」，
# 以便用户确认真人资产化权限（缺引擎/无脸 → 诚实报错，不静默跳过身份锁定）。
# ======================================================================
FACE_VECTOR_DIM = 512
_OUTPUTS = os.path.join(os.path.dirname(_SERVER_DIR), "outputs")


def _resolve_asset_local_file(c):
    """把资产参考图 URL/路径解析为本地可读文件；找不到返回 None。"""
    if not c:
        return None
    if os.path.isfile(c):
        return c
    name = None
    if "name=" in c:
        from urllib.parse import parse_qs, urlparse
        name = (parse_qs(urlparse(c).query).get("name") or [None])[0]
    else:
        name = os.path.basename(c)
    if name:
        for base in (_OUTPUTS, os.path.join(_OUTPUTS, "assets"),
                     os.path.join(_OUTPUTS, "assets", "originals"),
                     # upload-image 等端点以 server/ 为 BASE 写入 server/outputs/（.pyc 行为）
                     os.path.join(_SERVER_DIR, "outputs"),
                     os.path.join(_SERVER_DIR, ".uploads")):
            p = os.path.join(base, os.path.basename(name))
            if os.path.isfile(p):
                return p
    return None


def _resolve_stage_ref_images(stage_id):
    """收集某阶段(含其姿势)的本地参考图路径列表，供 insightface 提取 512 维向量。"""
    conn = get_conn()
    try:
        rows = fetch_all(conn,
            "SELECT s.reference_image_url, a.asset_path, a.cover_path "
            "FROM asset_stages s JOIN assets a ON a.asset_id=s.asset_id "
            "WHERE s.stage_id=?", (stage_id,))
        s = rows[0] if rows else None
        urls = []
        if s:
            urls += [s.get("reference_image_url"), s.get("asset_path"), s.get("cover_path")]
        poses = fetch_all(conn, "SELECT reference_image_url FROM asset_poses WHERE stage_id=?", (stage_id,))
        for p in poses:
            urls.append(p.get("reference_image_url"))
    finally:
        conn.close()
    out = []
    for u in urls:
        fp = _resolve_asset_local_file(u)
        if fp:
            out.append(fp)
    return out


# ----------------------------------------------------------------------
# 导演 Agent 管家统筹 · 决策点 API（M2：手册 §3.2.4）
# ----------------------------------------------------------------------

@api.get("/projects/{project_id}/decisions")
async def list_project_decisions(project_id: str, status: str = None):
    """列出项目决策点（A 类待确认 / B 类自主）。status 可选 pending|resolved|skipped 过滤。"""
    from director.decision_engine import list_decisions
    decisions = list_decisions(project_id, status=status)
    return ok({
        "project_id": project_id,
        "decisions": [d.to_dict() for d in decisions],
        "count": len(decisions),
    })


@api.post("/projects/{project_id}/decisions/{decision_id}/resolve")
async def resolve_project_decision(project_id: str, decision_id: str, req: Request):
    """提交用户对某决策点的答案（手册 §3.2.4）。body: { answer: str }。"""
    from director.decision_engine import resolve_decision
    b = await _body(req)
    answer = (b.get("answer") if isinstance(b, dict) else None)
    if answer is None:
        raise ApiError("40001", "缺少 answer 字段")
    dp = resolve_decision(project_id, decision_id, str(answer))
    return ok({"decision": dp.to_dict()})


@api.get("/assets/{asset_id}/face-vectors")
async def get_asset_face_vectors(asset_id: str):
    """批量返回该角色资产下每个阶段的 512 维向量状态（前端一次拉取渲染徽标）。"""
    conn = get_conn()
    try:
        rows = fetch_all(conn,
            "SELECT stage_id, face_vector, reference_image_url FROM asset_stages WHERE asset_id=?", (asset_id,))
    finally:
        conn.close()
    import features
    vectors = {}
    for r in rows:
        has_fv = bool(r.get("face_vector"))
        # 基本校验：有向量但对应参考图缺失（跨机导入未带文件 / 半落库）→ 不得谎报已提取
        img_exists = features.reference_set.resolve_ref_local_path(r.get("reference_image_url") or "") is not None
        has_vector = has_fv and img_exists
        vectors[r["stage_id"]] = {
            "has_vector": has_vector,
            "dim": FACE_VECTOR_DIM if has_vector else 0,
            "image_missing": has_fv and not img_exists,
        }
    return ok({"asset_id": asset_id, "vectors": vectors})


@api.get("/assets/{asset_id}/stages/{stage_id}/face-vector")
async def get_stage_face_vector(asset_id: str, stage_id: str):
    """查询单个阶段的 512 维向量状态。"""
    try:
        import features
        vec = features.load_face_vector_by_stage(stage_id)
    except Exception:
        vec = None
    return ok({"stage_id": stage_id, "has_vector": vec is not None,
               "dim": FACE_VECTOR_DIM if vec is not None else 0})


@api.post("/assets/{asset_id}/stages/{stage_id}/face-vector/extract")
async def extract_stage_face_vector(asset_id: str, stage_id: str):
    """预提取并落库某阶段的 512 维身份特征向量（手册 §5.1）。

    缺引擎(insightface/onnxruntime)/无脸 → 诚实抛 FeatureUnavailable 错误码，
    由前端清晰告知用户需放入 buffalo_l 权重，禁止静默跳过身份锁定。
    """
    imgs = _resolve_stage_ref_images(stage_id)
    if not imgs:
        raise ApiError("FACE_NO_IMAGE",
                       "该阶段无可解析的参考图（请先在资产编辑中上传参考照）")
    try:
        import features
        vec = features.extract_face_vector(imgs)   # 多图取均值；无脸/缺引擎 → 抛错
        stored = features.store_face_vector(stage_id, vec)
    except Exception as e:
        code = getattr(e, "code", "FACE_EXTRACT_FAILED")
        raise ApiError(code, str(e))
    if not stored:
        raise ApiError("FACE_STORE_FAILED", "512 维向量提取成功但落库失败")
    return ok({"stage_id": stage_id, "has_vector": True, "dim": FACE_VECTOR_DIM})


@api.post("/assets/{asset_id}/generate-card")
async def generate_character_card_endpoint(asset_id: str, req: Request):
    """P1 角色卡 AI 生成（导演agent优化草稿 #1）：经意图翻译引擎产出首张定妆照。

    请求体（均可选）：
      {"attrs": {"name","age","gender","appearance":[...]},
       "style_tags": ["写实","电影感"],
       "generation_params": {"width":512,"height":768,"steps":28,"cfg":8.5},
       "negative_prompt": "..."}
    铁律 1.1/1.2：走 intent_engine/templates/character_card_gen.json，确定性 seed，绝不手搓节点。
    ComfyUI 不可用 → 诚实抛 COMFY_UNAVAILABLE（调用方清晰告知用户）。
    """
    try:
        body = await req.json()
    except Exception:
        body = {}
    attrs = body.get("attrs")
    style_tags = body.get("style_tags")
    generation_params = body.get("generation_params")
    negative_prompt = body.get("negative_prompt")
    try:
        import ai_local
        path = ai_local.generate_character_card(
            asset_id, attrs=attrs, style_tags=style_tags,
            generation_params=generation_params, negative_prompt=negative_prompt)
    except Exception as e:
        code = getattr(e, "code", "CHARACTER_CARD_FAILED")
        raise ApiError(code, str(e))
    return ok({"asset_id": asset_id, "cover_url": path})


# ----------------------------------------------------------------------
# P1 角色卡增强管线（M3 · 六步确定性管线）：产出定妆照并推送 translator/insight 到悬浮球
# 手册 §4.2「从剧本生成角色」入口后端落地；项目作用域，project_id 用于 WS 频道范围。
# ----------------------------------------------------------------------

@api.post("/projects/{project_id}/assets/{asset_id}/generate-card-v2")
async def generate_character_card_v2_endpoint(project_id: str, asset_id: str, req: Request):
    """六步确定性角色卡生成（设计 §8）：LLM 五要素 → 能力匹配 → 结构化 prompt
    → 确定性 seed → 多角度参考图 + 512 向量入库 → 品控回检。

    请求体（均可选）：{"style_tags":["写实","电影感"], "era":"民国",
                       "poses":["front","side"], "setting_text":"角色设定原文"}
    project_id 仅用于把 translator/insight 事件推到正确的悬浮球频道（director/translator:{pid}）。
    """
    try:
        body = await req.json()
    except Exception:
        body = {}
    style_tags = body.get("style_tags")
    era = body.get("era")
    poses = body.get("poses")
    setting_text = body.get("setting_text")
    # M3（手册 §3.2.3）：角色卡生成属 P1 资产初始化，攒批推送 A 类决策点（幂等）。
    try:
        from director.decision_engine import preflight_check
        preflight_check(project_id, "P1")
    except Exception as _e:
        logger.warning("[card-v2] preflight P1 失败（忽略）: %s", _e)
    try:
        import ai_local
        # M3 §4.1：防御式构建资源目录（离线注入静态 resource_catalog.json，不触网），
        # 传给六步管线以触发真实的「导演选型」可视化推送（catalog 构建失败则跳过，不影响出图）。
        catalog = None
        try:
            import json as _json
            from intent_engine.resource_catalog import ResourceCatalog
            # 资源目录静态文件位置：优先取本模块同级（server/，仓库实际落点），
            # 回退项目根目录——双候选避免「目录层级写死」导致选型可视化失效（黑洞）。
            _cat_candidates = [
                os.path.join(os.path.dirname(os.path.abspath(__file__)), "resource_catalog.json"),
                os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "resource_catalog.json"),
            ]
            _cat_path = next((p for p in _cat_candidates if os.path.exists(p)), None)
            if not _cat_path:
                raise FileNotFoundError("resource_catalog.json 未找到，候选: %s" % _cat_candidates)
            with open(_cat_path, "r", encoding="utf-8") as _f:
                _cat = _json.load(_f)
            catalog = ResourceCatalog(catalog=_cat)  # 离线注入：不触网，仅静态目录
        except Exception as _ce:
            logger.warning("[card-v2] 资源目录构建失败（选型可视化将跳过）: %s", _ce)
        res = ai_local.generate_character_card_v2(
            asset_id, setting_text=setting_text, era=era,
            style_tags=style_tags, poses=poses, catalog=catalog, project_id=project_id)
    except Exception as e:
        code = getattr(e, "code", "CHARACTER_CARD_V2_FAILED")
        raise ApiError(code, str(e))
    return ok({"asset_id": asset_id, "project_id": project_id, "result": res})


# ======================================================================
# P1 M1 角色身份系统（身份卡）：GET/PATCH /assets/{id}/identity-card
# 无创性：仅读写 assets 新增的 4 列 + 主阶段 face_vector，不影响既有资产行为。
# ======================================================================

@api.get("/assets/{asset_id}/identity-card")
async def get_identity_card(asset_id: str):
    """读取角色身份卡（含默认一致句兜底 + 主阶段 512 维向量状态）。"""
    import features
    conn = get_conn()
    try:
        card = features.get_identity_card(conn, asset_id)
    finally:
        conn.close()
    if not card:
        raise ApiError("ASSET_NOT_FOUND", "角色资产不存在: %s" % asset_id)
    return ok(card)


@api.patch("/assets/{asset_id}/identity-card")
async def patch_identity_card(asset_id: str, req: Request):
    """编辑身份卡字段（服装/发型/体型/一致句），持久化。"""
    import features
    try:
        body = await req.json()
    except Exception:
        body = {}
    allowed = ("outfit", "hairstyle", "body_type", "consistency_sentence",
               "age", "gender", "face_features")
    data = {k: body[k] for k in allowed if k in body}
    if not data:
        raise ApiError("EMPTY_PATCH", "未提供任何身份卡字段")
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT asset_id FROM assets WHERE asset_id=?", (asset_id,))
        if not row:
            raise ApiError("ASSET_NOT_FOUND", "角色资产不存在: %s" % asset_id)
        features.save_identity_card(conn, asset_id, data)
    finally:
        conn.close()
    recompute_asset_status(asset_id)
    return ok({"asset_id": asset_id, "updated": list(data.keys())})

# ======================================================================
# P1 角色音色（2026-09-18）：上传/清除参考音频，持久化到 outputs/，URL 存 assets.voice_url
# 无创性：仅写 assets.voice_url，不影响既有字段；/file 已按扩展名推断 mime，可回放 mp3/wav/m4a。
# ======================================================================

@api.post("/assets/{asset_id}/voice")
async def upload_asset_voice(asset_id: str, file: UploadFile = File(...)):
    """上传角色音色参考音频（持久化；替换旧音色，返回 /file?name= URL）。

    校验：仅 mp3 / wav / m4a / ogg / aac；空文件拒绝。写失败抛错（不静默）。
    """
    raw = file.file.read() if hasattr(file, "file") else file.read()
    if not raw:
        raise ApiError("VOICE_EMPTY", "音频文件为空")
    fn = file.filename or ""
    ext = fn.rsplit(".", 1)[-1].lower() if "." in fn else ""
    if ext not in ("mp3", "wav", "m4a", "ogg", "aac"):
        raise ApiError("VOICE_BAD_FORMAT", "仅支持 mp3 / wav / m4a / ogg / aac 音频")
    name = "voice_%s.%s" % (uuid.uuid4().hex[:12], ext)
    dst = os.path.join(OUTPUTS, name)
    with open(dst, "wb") as f:
        f.write(raw)
    url = "/file?name=" + name
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT asset_id FROM assets WHERE asset_id=?", (asset_id,))
        if not row:
            raise ApiError("ASSET_NOT_FOUND", "角色资产不存在: %s" % asset_id)
        conn.execute(
            "UPDATE assets SET voice_url=?, updated_at=strftime('%s','now') WHERE asset_id=?",
            (url, asset_id))
        conn.commit()
    finally:
        conn.close()
    return ok({"asset_id": asset_id, "voice_url": url})


@api.delete("/assets/{asset_id}/voice")
async def clear_asset_voice(asset_id: str):
    """清空角色音色引用（幂等；不物理删除 outputs 文件，仅解除引用）。"""
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT asset_id FROM assets WHERE asset_id=?", (asset_id,))
        if not row:
            raise ApiError("ASSET_NOT_FOUND", "角色资产不存在: %s" % asset_id)
        conn.execute(
            "UPDATE assets SET voice_url='', updated_at=strftime('%s','now') WHERE asset_id=?",
            (asset_id,))
        conn.commit()
    finally:
        conn.close()
    return ok({"asset_id": asset_id, "cleared": True})


# ======================================================================
# P1 M2 Lock 锁定阶段（标准肖像 + 参考图集）：POST generate / GET / regenerate
# 无创性：仅读写 asset_reference_set 表，不影响既有资产行为。
# 红线：ComfyUI / insightface 缺失时诚实抛错，绝不静默降级成"无锁脸"。
# ======================================================================

@api.post("/assets/{asset_id}/reference-set/generate")
async def generate_reference_set_endpoint(asset_id: str, req: Request):
    """一键生成角色参考图集：标准肖像（正面中性）+ 4 张参考图
    （front/three_quarter/expression/full_body，光线一致），每张提取 512 维向量落库。

    依赖缺失（ComfyUI 离线 / IP-Adapter 权重缺失 / insightface 缺失）时诚实抛错，
    绝不以"无锁脸"空图冒充成功。

    前置闸门（阶段⑤）：角色身份卡 outfit/hairstyle/body_type 全空时拒绝生成
    （无面目角色 → 一致性无法锚定）；请求体 {"force": true} 可显式越过（失败开放）。
    响应附 prompts：本次生成实际喂给图像模型的每张提示词（杜绝黑盒）。
    """
    import features
    b = await _body(req)
    force = bool(b.get("force"))
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT asset_id, type FROM assets WHERE asset_id=?", (asset_id,))
        if not row:
            raise ApiError("ASSET_NOT_FOUND", "角色资产不存在: %s" % asset_id)
        if not force and row.get("type") == "role":
            card = features.get_identity_card(conn, asset_id) or {}
            if not any((card.get(k) or "").strip() for k in ("outfit", "hairstyle", "body_type")):
                raise ApiError(
                    "IDENTITY_CARD_INCOMPLETE",
                    "角色身份卡不完整（服装/发型/体型均未填写）：提示词只剩角色名，无法锚定外观一致性。"
                    "请先在角色编辑弹窗填写身份卡（或用「AI 生成设定」），再生成参考图集；"
                    "如仍要强行生成，请传 force=true")
    finally:
        conn.close()
    # 引擎：在线优先（链式参考图全链路走在线模型图生图）；未配置在线 API Key 才回退本地
    _engine = "online"
    try:
        from online_img_gen import get_img_online_config
        if not ((get_img_online_config() or {}).get("apiKey") or "").strip():
            _engine = "local"
    except Exception:
        _engine = "local"
    try:
        # 2026-09-17 链式生成：基础设定图 → 定妆照 → 四视图（串行图生图，逐段以产物为参考）
        chain = await asyncio.to_thread(
            features.generate_reference_chain, asset_id, return_prompt=True, engine=_engine)
    except Exception as e:
        code = getattr(e, "code", "REFERENCE_SET_GEN_FAILED")
        raise ApiError(code, str(e))
    prompts = dict(chain.get("prompts") or {})
    _items = list(chain.get("items") or [])
    _portrait = next((it for it in _items if it.get("ref_kind") == "standard_portrait"), None)
    _plan = (chain.get("plans") or [None])[0]
    return ok({
        "asset_id": asset_id,
        # 兼容旧契约：standard_portrait = [ref_id, image_url, has_vector]
        "standard_portrait": ([_portrait.get("ref_id"), _portrait.get("image_url"),
                               _portrait.get("has_vector")] if _portrait else []),
        "standard_portrait_plan": _plan,
        # 参考图集 = 定妆照 + 四视图（基础设定图单独在 standard_portrait 透出）
        "reference_set": {"asset_id": asset_id,
                          "items": [it for it in _items if it.get("ref_kind") != "standard_portrait"],
                          "failed": chain.get("failed") or [],
                          "plans": chain.get("plans") or []},
        # 新增：链式全部产物（含 ref_id / ref_kind，供前端按新类型展示）
        "items": _items,
        "prompts": prompts,
    })


@api.get("/assets/{asset_id}/reference-set")
async def get_reference_set_endpoint(asset_id: str):
    """读取角色参考图集（标准肖像 + 4 张参考图 + 每张 512 维向量状态）+ 提示词预览。

    阶段⑤可见性：响应附 prompt_preview（按当前身份卡现场拼装的 5 种类型提示词），
    让用户在生成前后都能看到身份卡如何被消费；尚未生成时 items 为空列表（不再抛
    REFERENCE_SET_EMPTY，前端行为等价：空列表即"未生成"）。
    """
    import features
    conn = get_conn()
    try:
        items = features.get_reference_set(conn, asset_id)
    finally:
        conn.close()
    try:
        prompt_preview = features.reference_set.build_prompt_preview(asset_id)
    except Exception:
        prompt_preview = {}
    return ok({"asset_id": asset_id, "items": items or [], "prompt_preview": prompt_preview})


@api.post("/assets/{asset_id}/reference-set/{ref_kind}/regenerate")
async def regenerate_reference_endpoint(asset_id: str, ref_kind: str, req: Request):
    """重生成单张参考图 / 标准肖像（按 ref_kind 幂等覆盖）。

    2026-09-18：body 支持 img_cfg（{provider, model[, apiBase, apiKey]}）——
    与一键生成（generate-batch）一致，跟随顶部创作模型条选定的生图平台/模型，
    不再回退 modelSettings.img.online 旧键（曾导致 4-5 未开通模型 404 ModelNotOpen）。
    """
    import features
    b = await _body(req)
    img_cfg = b.get("img_cfg") if isinstance(b.get("img_cfg"), dict) else None
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT asset_id FROM assets WHERE asset_id=?", (asset_id,))
    finally:
        conn.close()
    if not row:
        raise ApiError("ASSET_NOT_FOUND", "角色资产不存在: %s" % asset_id)
    # 引擎：在线优先（未配置在线 API Key 才回退本地 ComfyUI）
    _engine = "online"
    try:
        from online_img_gen import get_img_online_config
        if not ((get_img_online_config() or {}).get("apiKey") or "").strip():
            _engine = "local"
    except Exception:
        _engine = "local"
    try:
        # 图生图类型（定妆照/四视图）由 regenerate_one 自动取对应上游产物作参考图
        item = await asyncio.to_thread(features.regenerate_one, asset_id, ref_kind,
                                       return_prompt=True, engine=_engine, img_cfg=img_cfg)
    except ValueError as e:
        raise ApiError("BAD_REF_KIND", str(e))
    except Exception as e:
        code = getattr(e, "code", "REFERENCE_REGEN_FAILED")
        raise ApiError(code, str(e))
    # item: (ref_id, image_url, has_vector, render_plan, prompt) —— 透出本张实际提示词与渲染计划（杜绝黑盒）
    payload = {"asset_id": asset_id, "item": item[:3]}
    if len(item) >= 5:
        payload["plan"] = item[3]
        payload["prompt"] = item[4]
    return ok(payload)


# ======================================================================
# P1 M4 复用阶段：角色卡跨项目深拷贝导入
# ----------------------------------------------------------------------
# 红线：禁止浅拷贝引用 —— 必须实体复制 512 维向量(asset_stages.face_vector)
#       + 身份卡(assets 四列) + 参考图集(asset_reference_set)，不可仅指向源。
# 同名幂等：同一 project 下已存在同名 role 资产则跳过，返回既有（不产生重复）。
# ======================================================================

def import_role_card(source_asset_id, target_project_id):
    """P1 M4 角色卡跨项目深拷贝（输入→处理→输出）。

    处理1：同名幂等（目标项目已有同名 role → 返回既有，skipped）
    处理2：复制 assets 行（新 uid() 主键，is_global=0）
    处理3：深拷贝 asset_stages(含 face_vector) / asset_reference_set(含 face_vector)
           —— 全部实体复制，主键重生成，杜绝浅拷贝 / 共享引用（红线）
    输出：{asset_id, name, imported, skipped}
    红线：非 role 资产 → ApiError(NOT_ROLE_ASSET)；源不存在 → ApiError(ASSET_NOT_FOUND)
    """
    conn = get_conn()
    try:
        # 源角色资产（含身份卡四列）；跨项目复用，不限 project
        src = fetch_one(conn,
            "SELECT asset_id, name, type, role_type, description, cover_url, tags, "
            "outfit, hairstyle, body_type, consistency_sentence "
            "FROM assets WHERE asset_id=?", (source_asset_id,))
        if not src:
            raise ApiError("ASSET_NOT_FOUND", "源资产不存在: %s" % source_asset_id)
        if (src.get("type") or "") != "role":
            raise ApiError("NOT_ROLE_ASSET", "仅支持角色卡导入，源资产类型=%s" % src.get("type"))
        name = src.get("name") or source_asset_id

        # 同名幂等：同一 project 下已存在同名 role 资产则跳过
        exist = fetch_one(conn,
            "SELECT asset_id, name FROM assets WHERE project_id=? AND is_global=0 "
            "AND type='role' AND name=?", (target_project_id, name))
        if exist:
            return {"asset_id": exist["asset_id"], "name": exist["name"],
                    "imported": False, "skipped": True}

        new_id = uid()
        now = int(time.time())
        params = {
            "asset_id": new_id, "user_id": SINGLE_USER_ID, "name": name, "type": "role",
            "description": src.get("description") or "", "cover_url": src.get("cover_url") or "",
            "tags": src.get("tags"), "is_global": 0, "project_id": target_project_id,
            "created_at": now, "updated_at": now,
            "outfit": src.get("outfit") or "", "hairstyle": src.get("hairstyle") or "",
            "body_type": src.get("body_type") or "",
            "consistency_sentence": src.get("consistency_sentence") or "",
        }
        if src.get("role_type"):
            params["role_type"] = src["role_type"]
        cols = list(params.keys())
        conn.execute("INSERT INTO assets (%s) VALUES (%s)" % (",".join(cols), ",".join("?" * len(cols))),
                     tuple(params.values()))

        # 深拷贝 asset_stages（含 512 维向量 face_vector 实体复制 + 参考图实体复制）
        import features
        stages = fetch_all(conn,
            "SELECT stage_id, stage_name, age, reference_image_url, face_vector, selected "
            "FROM asset_stages WHERE asset_id=?", (source_asset_id,))
        for i, st in enumerate(stages):
            src_img = st.get("reference_image_url") or ""
            new_img = features.reference_set.copy_ref_image_named(
                src_img, "stage-%s-%d.png" % (new_id, i)) if src_img else ""
            conn.execute(
                "INSERT INTO asset_stages (stage_id, asset_id, stage_name, age, "
                "reference_image_url, face_vector, selected, created_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (uid(), new_id, st.get("stage_name"), st.get("age") or 0,
                 new_img, st.get("face_vector"),
                 st.get("selected") or 0, now))

        # 深拷贝 asset_reference_set（参考图集 + 每张向量实体复制；图片同步实体复制到新资产名）
        refs = fetch_all(conn,
            "SELECT ref_kind, image_url, face_vector FROM asset_reference_set WHERE asset_id=?",
            (source_asset_id,))
        for rf in refs:
            new_url = features.reference_set.copy_ref_image_to_asset(
                rf.get("image_url") or "", new_id, rf.get("ref_kind"))
            conn.execute(
                "INSERT INTO asset_reference_set (ref_id, asset_id, ref_kind, image_url, face_vector, created_at) "
                "VALUES (?,?,?,?,?,?)",
                (uid(), new_id, rf.get("ref_kind"), new_url,
                 rf.get("face_vector"), now))

        # 深拷贝独立 identity_card 表（手册 M4 copy_identity_card，实体复制非共享引用）
        ic = fetch_one(conn,
            "SELECT face_vector, outfit, hairstyle, body_type, consistency_sentence "
            "FROM identity_card WHERE asset_id=?", (source_asset_id,))
        if ic:
            conn.execute(
                "INSERT INTO identity_card (asset_id, face_vector, outfit, hairstyle, body_type, consistency_sentence) "
                "VALUES (?,?,?,?,?,?)",
                (new_id, ic.get("face_vector"), ic.get("outfit") or "",
                 ic.get("hairstyle") or "", ic.get("body_type") or "",
                 ic.get("consistency_sentence") or ""))

        # 深拷贝独立 standard_portrait 表（图片同步实体复制到新资产名）
        sp = fetch_one(conn,
            "SELECT image_path, created_at FROM standard_portrait WHERE asset_id=?",
            (source_asset_id,))
        if sp:
            new_sp = features.reference_set.copy_ref_image_to_asset(
                sp.get("image_path") or "", new_id, "standard_portrait")
            conn.execute(
                "INSERT INTO standard_portrait (asset_id, image_path, created_at) VALUES (?,?,?)",
                (new_id, new_sp, sp.get("created_at")))

        conn.commit()
        log_operation(conn, "asset_import", object_type="asset", object_id=new_id,
                      object_name=name, diff={"type": "role", "source_asset_id": source_asset_id})
        return {"asset_id": new_id, "name": name, "imported": True, "skipped": False}
    except ApiError:
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        logger.exception("[assets/import] 角色卡深拷贝失败")
        raise ApiError("ROLE_IMPORT_FAILED", "角色卡导入失败：%s" % e)
    finally:
        conn.close()


@api.post("/projects/{project_id}/assets/import")
async def import_role_asset_endpoint(project_id: str, req: Request):
    """深拷贝一个历史角色卡到本项目（含 512 维向量 + 身份卡 + 参考图集）。

    请求体：{ asset_id: <源角色资产 id> }
    返回：{ asset:{asset_id,name,type}, imported:bool, skipped:bool }
    """
    b = await _body(req)
    src_id = str(b.get("asset_id") or "").strip()
    if not src_id:
        raise ApiError("INVALID_PARAMS", "缺少 asset_id")
    result = import_role_card(src_id, project_id)
    return ok({
        "asset": {"asset_id": result["asset_id"], "name": result["name"], "type": "role"},
        "imported": result["imported"], "skipped": result["skipped"],
    })


@api.get("/projects/{project_id}/assets/importable-roles")
async def importable_roles_endpoint(project_id: str):
    """列出可被导入的历史角色卡（其他项目 / 全局库中的 role 资产，排除本项目）。"""
    conn = get_conn()
    try:
        rows = fetch_all(conn,
            "SELECT a.asset_id, a.name, a.role_type, a.cover_url, a.project_id, "
            "p.name AS project_name "
            "FROM assets a LEFT JOIN projects p ON a.project_id=p.project_id "
            "WHERE a.type='role' AND a.project_id<>? AND a.is_global IN (0,1) "
            "ORDER BY a.created_at DESC LIMIT 200", (project_id,))
        # 排除本项目已有同名（幂等提示）
        exist_rows = fetch_all(conn,
            "SELECT name FROM assets WHERE project_id=? AND is_global=0 AND type='role'",
            (project_id,))
        exist_names = {r["name"] for r in exist_rows if r.get("name")}
        items = []
        for r in rows:
            nm = r.get("name") or r["asset_id"]
            items.append({
                "asset_id": r["asset_id"], "name": nm,
                "role_type": r.get("role_type"), "cover_url": r.get("cover_url") or "",
                "project_id": r.get("project_id"), "project_name": r.get("project_name") or "全局库",
                "already_imported": nm in exist_names,
            })
    finally:
        conn.close()
    return ok({"items": items})


@api.post("/projects/{project_id}/remember")
async def remember_project_endpoint(project_id: str):
    """沉淀当前项目资产（角色卡/风格锚点/LoRA）到 memory 表。"""
    n = _mem_remember(project_id, SINGLE_USER_ID)
    return ok({"remembered": n})


@api.post("/projects/{project_id}/import-memory")
async def import_memory_endpoint(project_id: str, req: Request):
    """从历史导入选中记忆项到目标项目（按类型分派：角色卡深拷贝 / 风格锚点复制 / LoRA 注册）。"""
    b = await _body(req)
    mids = b.get("memory_ids")
    if not isinstance(mids, list):
        raise ApiError("INVALID_PARAMS", "memory_ids 必须是数组")
    result = _mem_import(project_id, mids)
    return ok(result)


# ======================================================================
# 五阶段 P1/P2 业务改造（面向 WorkBuddy 设计文档 §3/§4/§5/§7）
# 无创性：全部为新增端点 / 新增持久化表，不改动编译基线既有路由与已交付逻辑。
# 机器判定：每个端点均配 server/tests/test_p1p2_*.py 断言（pytest 非零退出码）。
# ======================================================================

import concurrent.futures as _cf
import threading as _threading

# P1·3.3 参考图队列消费者（进程内守护线程 + 线程池，池上限=5 即文档「智能并行 ≤5」）
_ref_executor = _cf.ThreadPoolExecutor(max_workers=5)
_ref_dispatcher_running = False
_ref_dispatcher_lock = _threading.Lock()


def _director_review_asset(asset_id, script_text=None, llm_fn=None):
    """P1·3.4 导演逐张校验（输入→处理→输出）。

    检查：① 参考图集齐（2026-09-17 起为链式 6 张：基础设定图+定妆照+四视图）；
          ② 每张含 512 向量（总览图为合图，不参与向量校验）；
          ③ 剧本符合度（可选 llm_fn）；④ 多图一致性（退化为向量存在性）。
    输出：{passed, issues[], summary, checks}
    """
    from features.reference_set import CHAIN_KINDS, OVERVIEW_KIND
    conn = get_conn()
    try:
        _atype_row = fetch_one(conn, "SELECT type FROM assets WHERE asset_id=?", (asset_id,))
        _atype = ((_atype_row or {}).get("type") or "").strip().lower()
        rows = fetch_all(conn,
                         "SELECT ref_kind, face_vector FROM asset_reference_set WHERE asset_id=? "
                         "AND ref_kind <> ?",
                         (asset_id, OVERVIEW_KIND))
    finally:
        conn.close()
    issues = []
    if not rows or len(rows) < len(CHAIN_KINDS):
        issues.append("参考图集不齐（需基础设定图+定妆照+四视图共%d张，实际 %d 张）"
                      % (len(CHAIN_KINDS), len(rows)))
    # 512 向量仅对角色资产要求（P4 IPAdapter FaceID 人脸锁定）：
    #  - 场景/道具无清晰人脸，缺向量属预期，不做向量校验；
    #  - 角色 back_full（背面全身）无清晰人脸也属预期（背面镜头无需人脸锁定）；
    #  - 其余角色段缺向量才算待审问题。
    if _atype == "role":
        missing_vec = [r["ref_kind"] for r in rows
                       if not (r.get("face_vector")) and r["ref_kind"] != "back_full"]
        if missing_vec:
            issues.append("512 向量缺失：%s" % "、".join(missing_vec))
    if script_text and llm_fn:
        try:
            if not llm_fn(asset_id, script_text):
                issues.append("剧本符合度偏低")
        except Exception:
            pass
    if issues:
        return {"passed": False, "issues": issues, "summary": "；".join(issues),
                "checks": {"ref_count": len(rows)}}
    return {"passed": True, "issues": [], "summary": "全部校验通过",
            "checks": {"ref_count": len(rows)}}


def _resolve_ref_engines(engine):
    """参考图生成引擎降级顺序（REDUN-01 关键依赖降级链）。
    - local / online：单一引擎，无降级。
    - auto：本地优先；若 ComfyUI 明确不可用则直接先在线，省去一次失败等待。
    """
    if engine != "auto":
        return [engine]
    try:
        from ai_local import comfy_available
        if not comfy_available():
            return ["online", "local"]
    except Exception:
        pass
    return ["local", "online"]


def _is_comfy_unavailable_error(e):
    """判断是否属『本地 ComfyUI 不可用』类错误（可降级到在线引擎）。
    仅当错误信号指向 ComfyUI 连接/服务/超时（非业务逻辑）才 True；
    insightface 缺失、身份卡不完整、提示词为空等业务错误返回 False（不降级，诚实上报）。
    """
    s = str(e)
    s_low = s.lower()
    _comfy_markers = (
        "comfyui 未启动", "comfyui 请求失败", "comfyui 断联", "comfyui /prompt",
        "10061", "拒绝连接", "urlopen", "connection refused", "connectionrefused",
        "8188", "timeout", "超时", "time out", "断联", "comfyui",
    )
    if not any(m in s_low for m in _comfy_markers):
        return False
    # 命中 ComfyUI 信号但属本地业务/依赖缺失（在线引擎同样缺）则不降级
    _fatal = (
        "insightface", "retinaface", "face_vector", "向量", "face_detector",
        "identity card", "身份卡", "prompt is empty", "提示词为空", "unboundlocalerror",
    )
    if any(f in s_low for f in _fatal):
        return False
    return True


def _process_ref_task(task_id, asset_id, project_id):
    """队列任务实际处理：生成参考图集 → 导演校验 → 状态机回写 + 悬浮球。

    §4.2 步骤级进度：生成标准肖像 → 生成参考图集(4张) → 导演校验（完整性），
    经 WS task:{task_id} 推前端任务卡（与 asset_ref_tasks 队列进度并存，互不冲突）。
    """
    from progress import ProgressEmitter
    # 读取本任务的生成引擎（local=本地 ComfyUI / online=在线模型，缺省 local 兼容旧任务）
    _engine = "local"
    _img_cfg = None
    _conn0 = get_conn()
    try:
        _trow = fetch_one(_conn0, "SELECT engine, img_cfg FROM asset_ref_tasks WHERE task_id=?", (task_id,))
        if _trow:
            _engine = (_trow.get("engine") or "local")
            if _engine not in ("local", "online", "auto"):
                _engine = "local"
            try:
                _img_cfg = json.loads(_trow.get("img_cfg")) if _trow.get("img_cfg") else None
            except Exception:
                _img_cfg = None
    finally:
        _conn0.close()
    # auto：本地优先，不可用时降级在线（详见下方降级循环 REDUN-01）
    _engines = _resolve_ref_engines(_engine)
    _model_label = ("在线模型" if (_engine == "online" or (len(_engines) > 1 and _engines[0] == "online"))
                    else "ComfyUI")
    # LLM 调用全量日志（kind=refimage）：参考图任务的开始/步骤/降级/完成/失败
    # 全部经 emitter 日志实时转发到侧边栏（本地 ComfyUI 出图也记录，分类「参考图」）
    _ref_log_id = None
    try:
        from llm_logs import start_llm_log, update_llm_log, log_event
        _a_name = asset_id
        _c0 = get_conn()
        try:
            _arow = fetch_one(_c0, "SELECT name FROM assets WHERE asset_id=?", (asset_id,))
            if _arow and (_arow.get("name") or "").strip():
                _a_name = _arow["name"]
        finally:
            _c0.close()
        _chain_detail = []
        _ref_log_id = start_llm_log(
            kind="refimage", op_label="参考图 · " + str(_a_name)[:30],
            project_id=project_id, provider=_model_label, model=_model_label,
            prompt="一键生成参考图 · 计划 8 步：①基础设定图(文生图) ②定妆照(图生图) ③正面半身 ④正面全身 ⑤侧面全身 ⑥背面全身 ⑦导演校验 ⑧拼接设定总览图。引擎=%s。每段请求发出/完成/失败见「流程步骤」，真实 Prompt 见「各段生成明细」。" % _model_label,
            op_key="refimage|%s|参考图 · %s" % (project_id, str(_a_name)[:30]),
            meta={"chain": _chain_detail})
    except Exception as _le:
        logger.warning("[llm_logs] refimage start failed: %s", _le)
        _ref_log_id = None

    def _ref_on_log(level, msg):
        try:
            if _ref_log_id and msg:
                from llm_logs import log_event as _le2
                _le2(_ref_log_id, msg)
        except Exception:
            pass

    # 2026-09-17 链式生成：步骤名与 features.reference_set.CHAIN_KINDS 一一对应
    # （基础设定图 → 定妆照 → 四视图4张 → 导演校验 → 本地拼接总览图）
    from features.reference_set import REF_KIND_LABELS, CHAIN_KINDS
    _chain_steps = ["生成%s" % REF_KIND_LABELS.get(k, k) for k in CHAIN_KINDS]
    _emitter = ProgressEmitter(
        task_id, trace_id=str(uuid.uuid4().hex),
        steps=_chain_steps + ["导演校验（完整性）", "拼接设定总览图"],
        model=_model_label, on_log=_ref_on_log)
    _emitter.start()
    project_story = None
    try:
        conn = get_conn()
        r = fetch_one(conn, "SELECT story_text FROM projects WHERE project_id=?", (project_id,))
        project_story = (r or {}).get("story_text")
    finally:
        conn.close()
    try:
        import features
        # 防御性闸门（阶段⑤）：闸门前已入队的旧任务，执行时再校验一次角色身份卡；
        # 全空 → 诚实置 failed（进 except 分支：状态回写 + WS 通知），绝不生成"无面目角色"。
        conn = get_conn()
        try:
            arow = fetch_one(conn, "SELECT type FROM assets WHERE asset_id=?", (asset_id,))
            if arow and arow.get("type") == "role":
                card = features.get_identity_card(conn, asset_id) or {}
                if not any((card.get(k) or "").strip() for k in ("outfit", "hairstyle", "body_type")):
                    raise RuntimeError(
                        "角色身份卡不完整（服装/发型/体型均未填写），已阻止参考图生成："
                        "请先在角色卡填写身份卡后重新入队")
        finally:
            conn.close()
        from features import workflow_adapter as _wf_adapter
        # ---- 引擎降级生成循环（REDUN-01：本地/在线双通道自动降级）----
        # 降级以「整套参考图」为粒度（标准肖像 + 4 张图一起切引擎），
        # 避免同一资产混用两种引擎导致光线不一致。
        _sp = _rs = _plan = _used_engine = _last_err = None
        for _cur_eng in _engines:
            _model_label = "在线模型" if _cur_eng == "online" else "ComfyUI"
            try:
                # online 引擎：provider/apiBase/apiKey/model 缺省从设置 modelSettings.img.online 补全
                if _cur_eng == "online":
                    try:
                        from online_img_gen import get_img_online_config
                        _img_cfg_eff = {**get_img_online_config(), **(_img_cfg or {})}
                    except Exception:
                        _img_cfg_eff = _img_cfg or {}
                else:
                    _img_cfg_eff = _img_cfg
                # 在线引擎不依赖 ComfyUI 工作流（走 online_img_gen），仅本地引擎才读工作流模板
                _ref_workflow = None if _cur_eng == "online" else _wf_adapter.get_reference_workflow()
                # render_plan 持久化：本次实际使用的模板/模型/节点/参数写入队列卡，
                # 刷新后前台仍可可视化后台生成过程（WS meta 是瞬时的，这里是持久化面）。
                # 2026-09-17：不再「一次性并行 5 张」，改走串行图生图链
                # 基础设定图（文生图）→ 定妆照（图生图）→ 四视图 4 张（图生图，均以定妆照为参考）
                _chain = features.generate_reference_chain(
                    asset_id, emitter=_emitter, engine=_cur_eng, img_cfg=_img_cfg_eff)
                # 封面取基础设定图（角色卡缩略图）
                _portrait_url_chain = ""
                for _it in ((_chain or {}).get("items") or []):
                    if _it.get("ref_kind") == "standard_portrait":
                        _portrait_url_chain = _it.get("image_url") or ""
                        break
                _sp = (None, _portrait_url_chain)
                if (_chain or {}).get("plans"):
                    _plan = _chain["plans"][0]
                try:
                    _its = (_chain or {}).get("items") or []
                    _pls = (_chain or {}).get("plans") or []
                    _chain_detail = [{
                        "kind": _itx.get("ref_kind"),
                        "label": REF_KIND_LABELS.get(_itx.get("ref_kind"), _itx.get("ref_kind")),
                        "engine": (_plx or {}).get("engine") or "",
                        "model": (_plx or {}).get("model") or "",
                        "width": (_plx or {}).get("width"),
                        "height": (_plx or {}).get("height"),
                        "prompt": (_plx or {}).get("positive") or "",
                        "negative": (_plx or {}).get("negative") or "",
                    } for _itx, _plx in zip(_its, _pls)]
                except Exception:
                    _chain_detail = []
                conn = get_conn()
                try:
                    conn.execute(
                        "UPDATE asset_ref_tasks SET progress=0.85, render_plan=? WHERE task_id=?",
                        (json.dumps(_plan, ensure_ascii=False) if _plan else None, task_id))
                    conn.commit()
                finally:
                    conn.close()
                _used_engine = _cur_eng
                break
            except Exception as _ge:
                # 最后一个引擎也失败 → 不再降级
                if _cur_eng == _engines[-1]:
                    if _last_err is not None:
                        # 双引擎均失败：汇总两路错误，便于定位（先本地后在线）
                        raise RuntimeError(
                            "参考图生成双引擎均失败：%s（%s）；%s（%s）。"
                            "请检查 ComfyUI 是否启动，或到 设置→AI模型→图像生成 配置有效的在线 API Key。"
                            % (_engines[0], _last_err, _engines[1], _ge))
                    raise
                # 业务类错误（身份卡/提示词/权重缺失/insightface 缺失）不降级，直接抛出
                if not _is_comfy_unavailable_error(_ge):
                    raise
                logger.warning("参考图本地引擎不可用，自动降级到在线引擎 task_id=%s asset_id=%s: %s",
                               task_id, asset_id, _ge)
                _last_err = _ge
                if _ref_log_id:
                    try:
                        from llm_logs import mark_retry, log_event as _le3
                        mark_retry(_ref_log_id, "本地 ComfyUI 不可用，自动降级到在线引擎重试")
                    except Exception:
                        pass
                try:
                    if _emitter is not None:
                        _emitter.step(0, "本地 ComfyUI 不可用，自动切换在线引擎重试（整套参考图将统一用在线生成以保证光线一致）",
                                      model="在线模型")
                except Exception:
                    pass
                continue
        review = _director_review_asset(asset_id, script_text=project_story)
        # §4.2 导演校验步骤（链式 6 步之后 = 第 7 步）
        if _emitter is not None:
            _emitter.step(len(CHAIN_KINDS), "导演校验（完整性）", model=_model_label)
        conn = get_conn()
        if review["passed"]:
            # 用户要求：角色卡确认无问题后再拼总览图 —— 本地 Pillow 拼接，不调用模型、零额度消耗。
            # 属旁路：拼图失败不影响参考图已就绪（CLOSE-02 禁止静默吞，必须落日志）。
            try:
                if _emitter is not None:
                    _emitter.step(len(CHAIN_KINDS) + 1, "拼接设定总览图", model="本地 Pillow")
                _ov_url = features.build_overview_image(asset_id)
                logger.info("[REF-OVERVIEW] asset=%s 设定总览图已生成 %s", asset_id, _ov_url)
            except Exception as _ov_err:  # noqa: BLE001
                logger.warning("[REF-OVERVIEW] asset=%s 总览图拼接失败（参考图仍算就绪）: %s",
                               asset_id, _ov_err)
            if _ref_log_id:
                try:
                    from llm_logs import update_llm_log as _ul
                    _ul(_ref_log_id, status="done", output=review.get("summary") or "",
                        meta={"chain": _chain_detail})
                except Exception:
                    pass
            conn.execute(
                "UPDATE asset_ref_tasks SET status='succeeded', progress=1.0, result_summary=?, finished_at=? WHERE task_id=?",
                (review["summary"], int(time.time()), task_id))
            conn.execute("UPDATE assets SET status='ready' WHERE asset_id=?", (asset_id,))
            notice = "资产 %s 参考图校验通过，资产就绪" % asset_id
        else:
            conn.execute(
                "UPDATE asset_ref_tasks SET status='review', progress=1.0, result_summary=?, error_message=?, finished_at=? WHERE task_id=?",
                (review["summary"], review["summary"], int(time.time()), task_id))
            conn.execute("UPDATE assets SET status='review' WHERE asset_id=?", (asset_id,))
            # LLM 日志收尾（2026-09-18 根治）：review 分支此前漏 update_llm_log，
            # 导致参考图已生成但侧边栏该记录永久 running（本 case：back_full 缺 512 向量）。
            # 参考图已实际生成 → 记 done，output 带校验结论，侧边栏不再悬挂「进行中」。
            if _ref_log_id:
                try:
                    from llm_logs import update_llm_log as _ul
                    _ul(_ref_log_id, status="done", output=review.get("summary") or "",
                        meta={"chain": _chain_detail})
                except Exception:
                    pass
            notice = "资产 %s 参考图需人工校验：%s" % (asset_id, review["summary"])
        # 同步 assets.cover_url：前端资产卡缩略图读的正是该字段。
        # 此前两个分支都没写 cover_url，导致参考图生成成功后缩略图仍是旧图/占位图
        # （用户反馈：一键生成/重新生成成功后缩略图不会自动刷新）。
        # 校验通过与待校验两种情况图都已生成，都要同步。
        _portrait_url = ""
        try:
            if _sp and len(_sp) > 1:
                _portrait_url = _sp[1] or ""
        except Exception:
            _portrait_url = ""
        if _portrait_url:
            conn.execute("UPDATE assets SET cover_url=? WHERE asset_id=?",
                         (_portrait_url, asset_id))
        conn.commit()
        conn.close()
        if _emitter is not None:
            _emitter.done(result={"review": "passed" if review["passed"] else "needs_review"})
        try:
            from realtime import publish_director_notice, publish_director_review
            publish_director_notice(project_id, {"message": notice, "phase": "P1", "asset_id": asset_id})
            # 任何审核问题都同步推 director.review（risk=true）→ 悬浮球对话气泡 + 告警区双重提示
            if not review["passed"]:
                publish_director_review(project_id,
                                        {"message": notice, "risk": True, "reason": review["summary"],
                                         "asset_id": asset_id, "phase": "P1"})
        except Exception:
            pass
    except Exception as e:
        # CLOSE-02：禁止静默吞异常——失败必须落到日志文件，便于「看日志」定位，不能只写 DB/WS。
        logger.exception("参考图生成失败 task_id=%s asset_id=%s project_id=%s", task_id, asset_id, project_id)
        conn = get_conn()
        try:
            if _ref_log_id:
                try:
                    from llm_logs import update_llm_log as _ul
                    _ul(_ref_log_id, status="failed", error=str(e)[:500],
                        meta={"chain": _chain_detail})
                except Exception:
                    pass
            conn.execute("UPDATE asset_ref_tasks SET status='failed', error_message=? WHERE task_id=?",
                         (str(e), task_id))
            conn.execute("UPDATE assets SET status='failed' WHERE asset_id=?", (asset_id,))
            conn.commit()
        finally:
            conn.close()
        if _emitter is not None:
            _emitter.fail(str(e))
        try:
            from realtime import publish_director_notice, publish_director_review
            notice = "资产 %s 参考图生成失败：%s" % (asset_id, str(e))
            publish_director_notice(project_id, {"message": notice, "phase": "P1", "asset_id": asset_id})
            publish_director_review(project_id,
                                    {"message": notice, "risk": True, "reason": str(e),
                                     "asset_id": asset_id, "phase": "P1"})
        except Exception:
            pass


def _dispatch_ref_tasks():
    """按并行度从 queued 中取任务提交到线程池（queued→running 原子转移）。"""
    conn = get_conn()
    try:
        running = fetch_all(conn,
                            "SELECT task_id, parallelism FROM asset_ref_tasks WHERE status='running'")
        parallelism = max([int(r["parallelism"] or 1) for r in running], default=1)
        slots = max(0, parallelism - len(running))
        if slots > 0:
            queued = fetch_all(conn,
                               "SELECT task_id, asset_id, project_id FROM asset_ref_tasks "
                               "WHERE status='queued' ORDER BY created_at LIMIT ?", (slots,))
            now = int(time.time())
            for q in queued:
                conn.execute(
                    "UPDATE asset_ref_tasks SET status='running', started_at=? WHERE task_id=?",
                    (now, q["task_id"]))
                _ref_executor.submit(_process_ref_task, q["task_id"], q["asset_id"], q["project_id"])
        conn.commit()
    finally:
        conn.close()


def _ref_dispatcher_loop():
    while True:
        try:
            _dispatch_ref_tasks()
        except Exception:
            pass
        time.sleep(1)


def _ensure_ref_dispatcher():
    global _ref_dispatcher_running
    with _ref_dispatcher_lock:
        if not _ref_dispatcher_running:
            _t = _threading.Thread(target=_ref_dispatcher_loop, daemon=True)
            _t.start()
            _ref_dispatcher_running = True


# --- §3.1 / §4.1 剧本提交（保存 + 版本递增 + 导演过期提示） ---
# 说明：原 `PUT /projects/{id}/story` 在编译基线内且 projects.story_text 此前缺失；
# 此处新增独立 commit 端点供新剧本面板调用，非破坏既有路由。
_STORY_COMMIT_PATH = "/projects/{project_id}/story/commit"


@api.post(_STORY_COMMIT_PATH)
async def commit_story(project_id: str, req: Request):
    """P1 剧本面板保存：校验非空 → 存 story_text + story_version+1 → 悬浮球提示过期。"""
    b = await _body(req)
    story = (b.get("story") or "").strip()
    if not story:
        raise ApiError("INVALID_PARAMS", "剧本不能为空（禁止静默保存空剧本）")
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT project_id, story_version FROM projects WHERE project_id=?",
                        (project_id,))
        if not row:
            raise ApiError("PROJECT_NOT_FOUND", "项目不存在")
        old_v = int(row.get("story_version") or 1)
        new_v = old_v + 1
        conn.execute(
            "UPDATE projects SET story_text=?, story_version=?, updated_at=? WHERE project_id=?",
            (story, new_v, int(time.time()), project_id))
        conn.commit()
    finally:
        conn.close()
    try:
        from realtime import publish_director_notice
        publish_director_notice(project_id, {
            "message": "剧本已变更（v%d→v%d），已有资产/分镜基于 v%d，建议重新提取/拆解"
                       % (old_v, new_v, old_v),
            "phase": "P1", "kind": "story_version_bump",
            "old_version": old_v, "new_version": new_v,
        })
    except Exception:
        pass
    return ok({"story_version": new_v, "old_version": old_v})


@api.get("/projects/{project_id}/story/version")
async def get_story_version(project_id: str):
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT story_version, story_text FROM projects WHERE project_id=?",
                        (project_id,))
    finally:
        conn.close()
    if not row:
        raise ApiError("PROJECT_NOT_FOUND", "项目不存在")
    return ok({
        "story_version": int(row.get("story_version") or 1),
        "has_story": bool((row.get("story_text") or "").strip()),
        "story_snippet": (row.get("story_text") or "")[:200],
        "story_text": (row.get("story_text") or ""),
    })


# --- §4.1 / §5.1 P1 剧本扩写（设定总表 + 分场描述，落库 detailed_story）---
_EXPAND_PATH = "/projects/{project_id}/story/expand"


@api.post(_EXPAND_PATH)
async def expand_story_endpoint(project_id: str, req: Request):
    """P1 剧本扩写长任务：解析原文→生成设定总表→生成分场描述→导演校验。

    步骤级实时进度经 ProgressEmitter 推 WS task:{id}（§4.2）；结果写入
    projects.detailed_story（P2 直接引用，禁止重选文件，§5.2）。
    结束后跑 P1 导演一致性校验（p1_deviate / p1_extract_missing），命中推 director.review。
    """
    b = await _body(req)
    story = (b.get("story") or "").strip()
    if not story:
        conn = get_conn()
        try:
            row = fetch_one(conn, "SELECT story_text FROM projects WHERE project_id=?", (project_id,))
            story = (row or {}).get("story_text") or "" if row else ""
        finally:
            conn.close()
    if not story.strip():
        raise ApiError("NO_STORY", "项目中暂无剧本，请在请求体提供 story 文本或先在 P1 保存剧本")
    model_config = b.get("model_config") or {}
    revision_hints = b.get("revision_hints") or None  # 九域复评不合格域建议（[{key,name,advice}]）
    # 连续对话（追问）：上一版扩写全文 + 上轮扩写日志 id（parent 链，侧边栏按链展示）
    previous_output = b.get("previous_output") or None
    parent_log_id = b.get("parent_log_id") or None

    from progress import ProgressEmitter
    task_id = "expand-%s" % project_id
    trace_id = str(uuid.uuid4().hex)
    emitter = ProgressEmitter(
        task_id, trace_id=trace_id,
        steps=["解析原文", "生成设定总表", "生成分场描述", "导演校验"],
        model=(model_config.get("model") or "Ollama"))

    # LLM 调用全量日志：kind=expand，追问轮次体现在 op_label（#N），parent_id 串连续对话链
    try:
        from llm_logs import query_llm_logs as _qlogs
        _prev_expands = _qlogs(kind="expand", project_id=project_id, status=None, limit=50)
        _done_expands = [r for r in _prev_expands if r.get("status") in ("done", "failed")]
        _round = 1 + len(_done_expands)
        # parent 自动链：未显式传 parent_log_id 时，以上一轮扩写日志作为连续对话底稿来源
        if not parent_log_id and _done_expands:
            parent_log_id = _done_expands[0].get("id")
    except Exception:
        _round = 1
    _is_followup = bool(previous_output or parent_log_id)
    op_label = "剧本扩写" + (" · 按九域追问 #%d" % _round if _is_followup else "")
    llm_ctx = {"kind": "expand", "op_label": op_label, "project_id": project_id,
               "parent_id": parent_log_id,
               "op_key": "expand|%s|剧本扩写" % project_id}

    try:
        from ai_local import expand_story as _expand
        # 关键：用 asyncio.to_thread 把同步 LLM 调用丢到工作线程池，否则事件循环被
        # 卡死 60~120s，WS 进度事件全部攒到响应返回时一次性吐出（= 前端假进度，
        # §0.4/§9 红线；与 extract/split 端点同一修法，此前本端点漏配）。
        result = await asyncio.to_thread(
            _expand, story, model_config=model_config or None, emitter=emitter,
            revision_hints=revision_hints,
            previous_output=previous_output,
            llm_ctx=llm_ctx)
    except Exception as e:
        emitter.fail("剧本扩写失败：%s" % e)
        raise ApiError("EXPAND_LLM_FAILED", "剧本扩写模型调用失败：%s" % e)

    detailed = result.get("detailed_story")
    if not detailed:
        # expand_story 已在空剧本等场景自行 emitter.fail；此处仅做安全兜底
        emitter.fail("剧本扩写未产出有效详细剧本")
        raise ApiError("EXPAND_FAILED", "剧本扩写未产出有效详细剧本")

    conn = get_conn()
    identity_sync = {"synced": [], "skipped": [], "error": None}
    try:
        conn.execute(
            "UPDATE projects SET detailed_story=?, updated_at=? WHERE project_id=?",
            (json.dumps(detailed, ensure_ascii=False), int(time.time()), project_id))
        conn.commit()
        # 扩写后自动同步角色身份卡（2026-08-19 增量）：仅填充空卡，不覆盖已有数据。
        # 旁路增强：同步失败不阻断扩写主流程（detailed_story 已落库），但诚实记录错误并透出。
        try:
            import features
            identity_sync = features.sync_identity_cards_from_expansion(conn, project_id, detailed)
            if identity_sync.get("synced"):
                logger.info(
                    "[expand] 身份卡自动同步 project=%s synced=%d skipped=%d",
                    project_id, len(identity_sync["synced"]), len(identity_sync.get("skipped") or []))
        except Exception as sync_err:  # noqa: BLE001
            logger.warning("[expand] 身份卡自动同步失败（不阻断扩写）：%s", sync_err)
            identity_sync["error"] = str(sync_err)
    finally:
        conn.close()

    # 偏差3 §5.1：P1 资产初始化阶段，依据扩写设定（画风/年代/氛围）自动派生并持久化全局风格锚点
    try:
        _upsert_p1_style_anchor(project_id, (detailed.get("setting") or {}))
    except Exception as sae:  # noqa: BLE001
        logger.warning("[expand] P1 风格锚点派生失败（不阻断扩写主流程）：%s", sae)

    # ai_local.expand_story 内部已 emitter.done()；此处不再重复（避免双 completed 事件）

    # §6 P1 导演一致性校验：扩写偏离 / 提取完整性
    try:
        from director.review_engine import publish_review_if_risk
        setting = (detailed.get("setting") or {})
        char_names = [c.get("name") for c in (setting.get("characters") or []) if isinstance(c, dict)]
        deviated = bool(char_names) and not any(n and n in story for n in char_names)
        missing = [n for n in char_names if not (n and n in story)]
        publish_review_if_risk(project_id, "P1", {
            "story_deviated": deviated,
            "missing_assets": missing,
        }, operation="story_expand")
    except Exception:
        pass

    return ok({
        "task_id": task_id, "trace_id": trace_id,
        "detailed_story": detailed, "meta": result.get("meta"),
        "identity_sync": identity_sync,
    })


# --- §4.2 读取 P1 扩写产物（detailed_story，供前端展示 + P2 引用）---
@api.get("/projects/{project_id}/story/detailed")
async def get_detailed_story(project_id: str):
    """读取项目里 P1 扩写产出的 detailed_story（含设定总表 + 分场描述）。

    用于前端在 P1 资产页右侧主区展示扩写结果，避免「扩写完成后看不到产出」的体验缺口。
    无扩写产物时返回 has_detailed=false，前端据此隐藏展示面板（不报错）。
    """
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT detailed_story, updated_at FROM projects WHERE project_id=?",
                        (project_id,))
    finally:
        conn.close()
    if not row:
        raise ApiError("PROJECT_NOT_FOUND", "项目不存在")
    raw = row.get("detailed_story")
    detailed = None
    if raw:
        try:
            detailed = json.loads(raw) if isinstance(raw, str) else raw
        except (ValueError, TypeError):
            detailed = None
    if not detailed:
        return ok({"has_detailed": False, "detailed_story": None, "updated_at": row.get("updated_at")})
    setting = detailed.get("setting") or {}
    scenes = detailed.get("scenes") or []
    return ok({
        "has_detailed": True,
        "detailed_story": detailed,
        "summary": {
            "characters_count": len(setting.get("characters") or []),
            "scenes_in_setting_count": len(setting.get("scenes") or []),
            "scene_chapters_count": len(scenes),
            "tone": setting.get("tone") or "",
            "theme": setting.get("theme") or "",
            "conflict": setting.get("conflict") or "",
        },
        "updated_at": row.get("updated_at"),
    })


# --- §4.4 P1 扩写剧本「九域分析」（分析 detailed_story，落库 settings，2026-09-17 新增）---
_NINE_DOMAINS_PATH = "/projects/{project_id}/story/nine-domains"
_NINE_DOMAINS_KEYS = [  # 与 ai_local._NINE_DOMAINS 保持一致（手动补全端点校验用）
    "world", "character", "relation", "conflict", "hook",
    "pacing", "emotion", "theme", "commercial",
]


@api.post(_NINE_DOMAINS_PATH)
async def analyze_nine_domains_endpoint(project_id: str, req: Request):
    """对 P1 扩写产出的详细剧本做九域分析（世界观/人物/关系/冲突/钩子/节奏/情绪/主题/商业）。

    无扩写剧本时报 400；模型不可用 / 未产出有效结果时报 5xx（失败显式，不静默）。
    分析结果落库 settings key="nine_domains:{project_id}"，供 GET 读取（刷新不丢）。
    """
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT detailed_story FROM projects WHERE project_id=?", (project_id,))
    finally:
        conn.close()
    if not row:
        raise ApiError("PROJECT_NOT_FOUND", "项目不存在")
    raw = row.get("detailed_story")
    detailed = None
    if raw:
        try:
            detailed = json.loads(raw) if isinstance(raw, str) else raw
        except (ValueError, TypeError):
            detailed = None
    if not detailed:
        raise ApiError("NO_DETAILED_STORY", "项目中暂无扩写剧本，请先在 P1 完成剧本扩写后再做九域分析")

    b = await _body(req)
    model_config = b.get("model_config") or {}
    llm_ctx = {"kind": "nine", "op_label": "九域分析", "project_id": project_id,
               "op_key": "nine|%s|九域分析" % project_id}
    try:
        result = await asyncio.to_thread(
            analyze_nine_domains, detailed, model_config or None, None, llm_ctx)
    except Exception as e:
        raise ApiError("NINE_DOMAINS_LLM_FAILED", "九域分析模型调用失败：%s" % e)

    domains = result.get("domains") or []
    if not domains:
        raise ApiError("NINE_DOMAINS_FAILED", "九域分析未产出有效结果，请检查模型是否可用")

    conn = get_conn()
    try:
        set_setting(conn, "nine_domains:" + project_id, {
            "domains": domains,
            "model": (result.get("meta") or {}).get("model", ""),
            "updated_at": int(time.time()),
        })
    finally:
        conn.close()

    return ok({"domains": domains, "meta": result.get("meta")})


@api.get(_NINE_DOMAINS_PATH)
async def get_nine_domains(project_id: str):
    """读取项目已生成的九域分析结果；未生成返回 {has_result:false}（不报错）。"""
    conn = get_conn()
    try:
        stored = get_setting(conn, "nine_domains:" + project_id, None)
    finally:
        conn.close()
    if not stored or not stored.get("domains"):
        return ok({"has_result": False, "domains": None})
    return ok({
        "has_result": True,
        "domains": stored["domains"],
        "updated_at": stored.get("updated_at"),
        "model": stored.get("model") or "",
    })


@api.post(_NINE_DOMAINS_PATH + "/complete")
async def complete_nine_domain_endpoint(project_id: str, req: Request):
    """手动补全单个缺失的九域：对扩写剧本重新调用模型，仅补齐指定域并落库。

    body: {"key": "relation"}。key 不在九域定义内 → 400；
    模型不可用 / 未返回该域有效结果 → 5xx（失败显式，不清空已有结果）。
    """
    b = await _body(req)
    key = str((b or {}).get("key") or "").strip()
    if not key or key not in set(_NINE_DOMAINS_KEYS):
        raise ApiError("NINE_DOMAIN_KEY_INVALID", "无效的九域 key：%s" % (key or "（空）"))

    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT detailed_story FROM projects WHERE project_id=?", (project_id,))
        stored = get_setting(conn, "nine_domains:" + project_id, None)
    finally:
        conn.close()
    if not row:
        raise ApiError("PROJECT_NOT_FOUND", "项目不存在")
    raw = row.get("detailed_story")
    detailed = None
    if raw:
        try:
            detailed = json.loads(raw) if isinstance(raw, str) else raw
        except (ValueError, TypeError):
            detailed = None
    if not detailed:
        raise ApiError("NO_DETAILED_STORY", "项目中暂无扩写剧本，请先在 P1 完成剧本扩写")

    llm_ctx = {"kind": "nine", "op_label": "九域补全·%s" % key, "project_id": project_id,
               "op_key": "nine-complete|%s|%s" % (project_id, key)}
    try:
        res = await asyncio.to_thread(
            complete_single_nine_domain, detailed, key, (b or {}).get("model_config") or None, llm_ctx)
    except Exception as e:
        raise ApiError("NINE_DOMAINS_LLM_FAILED", "九域补全模型调用失败：%s" % e)
    domain = res.get("domain")
    if not domain:
        raise ApiError("NINE_DOMAIN_KEY_INVALID", "无效的九域 key：%s" % key)

    domains = list((stored or {}).get("domains") or [])
    replaced = False
    for i, d in enumerate(domains):
        if isinstance(d, dict) and d.get("key") == key:
            domains[i] = domain
            replaced = True
            break
    if not replaced:
        domains.append(domain)
    conn = get_conn()
    try:
        set_setting(conn, "nine_domains:" + project_id, {
            "domains": domains,
            "model": (stored or {}).get("model", ""),
            "updated_at": int(time.time()),
        })
    finally:
        conn.close()
    return ok({"domain": domain, "domains": domains})


# --- §4.3 项目全链路流程图（画布页 P5 节点图数据源） ---
_PIPELINE_PATH = "/projects/{project_id}/pipeline"


@api.get(_PIPELINE_PATH)
async def get_project_pipeline(project_id: str):
    """返回项目 P1-P5 全链路流程数据，供画布流程图展示（ComfyUI 风格节点图）。

    一次性返回项目创意/扩写剧本/片段拆解/分镜视频/合成全集/成片输出 7 个节点的完整数据，
    避免前端在画布页轮询多个端点。
    """
    conn = get_conn()
    try:
        # 1. 项目基本信息 + 初版小说 + 扩写剧本
        proj = fetch_one(
            conn,
            "SELECT name, story_text, story_version, detailed_story, created_at, updated_at "
            "FROM projects WHERE project_id=?",
            (project_id,),
        )
        if not proj:
            raise ApiError("PROJECT_NOT_FOUND", "项目不存在")

        # 解析 detailed_story（P1 扩写产物）
        detailed_raw = proj.get("detailed_story")
        detailed = None
        if detailed_raw:
            try:
                detailed = json.loads(detailed_raw) if isinstance(detailed_raw, str) else detailed_raw
            except Exception:
                detailed = None
        setting = (detailed or {}).get("setting") or {}
        scenes_list = (detailed or {}).get("scenes") or []

        # 2. 片段列表（P2 拆解产物）—— 真实字段：`"index"` / `shot_count` / `scene_description` / `duration` / `status`，
        # 用 AS 重命名避免与 SQL 保留字 index 冲突（前端用 seg_index 访问）。
        seg_rows = fetch_all(
            conn,
            'SELECT segment_id, "index" AS seg_index, title, scene_description AS prompt, '
            'status AS video_status, video_url, shot_count AS shots_count, duration AS duration_sec, '
            'created_at, updated_at '
            'FROM segments WHERE project_id=? ORDER BY "index"',
            (project_id,),
        )

        # 3. 合成全集任务（最新一次）—— gt.name 含「合成 N/M 段」可解析，
        # included_count / skipped_count 字段不存在，留空由前端在 UI 层处理。
        synth_row = fetch_one(
            conn,
            """
            SELECT gt.task_id, gt.status, gt.result_url, gt.thumbnail_url,
                   gt.created_at, gt.finished_at, gt.name
            FROM generation_tasks gt
            JOIN segments s ON s.segment_id = gt.segment_id
            WHERE s.project_id=? AND gt.task_type='synth'
            ORDER BY COALESCE(gt.finished_at, gt.created_at) DESC LIMIT 1
            """,
            (project_id,),
        )

        # 4. 统计
        seg_total = len(seg_rows)
        seg_with_video = sum(1 for s in seg_rows if (s.get("video_url") or "").strip())
        completion_rate = round(seg_with_video / max(seg_total, 1) * 100, 1)

        return ok({
            "project": {
                "name": proj.get("name") or "",
                "project_id": project_id,
                "created_at": proj.get("created_at"),
                "updated_at": proj.get("updated_at"),
                "story_version": proj.get("story_version") or 1,
            },
            "novel": {
                "text": proj.get("story_text") or "",
                "char_count": len(proj.get("story_text") or ""),
                "version": proj.get("story_version") or 1,
                "has_text": bool((proj.get("story_text") or "").strip()),
            },
            "script": {
                "detailed": detailed,
                "scenes_count": len(scenes_list),
                "characters_count": len(setting.get("characters") or []),
                "scenes_in_setting_count": len(setting.get("scenes") or []),
                "tone": setting.get("tone") or "",
                "theme": setting.get("theme") or "",
                "conflict": setting.get("conflict") or "",
                "has_detailed": bool(detailed),
            },
            "segments": [
                {
                    "segment_id": s.get("segment_id"),
                    "index": s.get("seg_index"),
                    "title": s.get("title") or "",
                    "prompt": s.get("prompt") or "",
                    "status": s.get("status") or "pending",
                    "video_url": s.get("video_url") or "",
                    "video_status": s.get("video_status") or "pending",
                    "shots_count": s.get("shots_count") or 0,
                    "duration_sec": s.get("duration_sec") or 0,
                    "created_at": s.get("created_at"),
                    "updated_at": s.get("updated_at"),
                }
                for s in seg_rows
            ],
            "synthesis": {
                "task_id": (synth_row or {}).get("task_id"),
                "status": (synth_row or {}).get("status"),
                "result_url": (synth_row or {}).get("result_url") or "",
                "thumbnail_url": (synth_row or {}).get("thumbnail_url") or "",
                "included_count": (synth_row or {}).get("included_count") or 0,
                "skipped_count": (synth_row or {}).get("skipped_count") or 0,
                "created_at": (synth_row or {}).get("created_at"),
                "finished_at": (synth_row or {}).get("finished_at"),
            },
            "stats": {
                "segments_total": seg_total,
                "segments_with_video": seg_with_video,
                "completion_rate": completion_rate,
            },
        })
    finally:
        conn.close()


# --- §3.3 一键生成参考图队列（批量 + 持久化 + 智能并行） ---
@api.get("/projects/{project_id}/assets/reference-status")
async def assets_reference_status(project_id: str):
    """返回本集每个资产的参考图链式完成度（2026-09-18 胶囊多选「已生成完整参考图」判定用）。

    complete = 链式 6 段（基础设定图/定妆照/正面半身/正面全身/侧面全身/背面全身）全部存在；
    部分生成（count < 6）不算 complete，一键生成会补齐缺失段。"""
    conn = get_conn()
    try:
        rows = fetch_all(conn,
                         "SELECT asset_id FROM assets WHERE project_id=? AND is_global=0",
                         (project_id,))
        import features
        from features.reference_set import CHAIN_KINDS
        chain_set = set(CHAIN_KINDS)
        out = []
        for r in rows:
            aid = r["asset_id"]
            refs = fetch_all(conn,
                             "SELECT DISTINCT ref_kind FROM asset_reference_set WHERE asset_id=?", (aid,))
            kinds = set((x.get("ref_kind") or "") for x in refs)
            has = [k for k in CHAIN_KINDS if k in kinds]
            out.append({"asset_id": aid, "count": len(kinds),
                        "chain_count": len(has), "complete": len(has) >= len(chain_set)})
        return ok({"items": out})
    finally:
        conn.close()

_BATCH_REF_PATH = "/projects/{project_id}/assets/reference-set/generate-batch"


@api.post(_BATCH_REF_PATH)
async def generate_reference_set_batch(project_id: str, req: Request):
    """把无参考图的资产（角色/场景/道具）排成右侧任务队列（持久化，刷新不丢），智能并行 ≤5。

    资产来源：前端显式传入 asset_ids（=「当前页面显示什么就生成什么」）；
    若未传，则自动挑选本项目下所有无参考图且未入队的资产（覆盖全部类型）。

    前置闸门（阶段⑤）：角色身份卡 outfit/hairstyle/body_type 全空 → 不入队，
    收集到 skipped_incomplete 返回（提示词只剩角色名，一致性无法锚定）；
    {"force": true} 可显式放行（失败开放）。
    """
    b = await _body(req)
    asset_ids = b.get("asset_ids") or []
    manual_parallelism = b.get("parallelism")
    force = bool(b.get("force"))
    engine = b.get("engine") or "local"
    # 2026-09-18：重新生成已有参考图的资产（胶囊多选「重新生成（覆盖）」）；
    # 只放行 has_ref 闸门，角色身份卡闸门照旧（已生成完整参考图的资产身份卡必已填，不会误伤新资产）
    regen_existing = bool(b.get("regen_existing"))
    if engine not in ("local", "online"):
        engine = "local"
    _img_cfg = b.get("img_cfg") or {}
    img_cfg_json = json.dumps(_img_cfg, ensure_ascii=False) if _img_cfg else None
    if not isinstance(asset_ids, list) or not asset_ids:
        conn = get_conn()
        try:
            rows = fetch_all(conn,
                             "SELECT asset_id FROM assets WHERE project_id=? "
                             "AND (status IS NULL OR status IN ('draft','review','failed'))",
                             (project_id,))
        finally:
            conn.close()
        asset_ids = [r["asset_id"] for r in rows]
    if not asset_ids:
        return ok({"queued": [], "count": 0, "resource": _resource_estimate(project_id)})

    parallelism = int(manual_parallelism) if manual_parallelism else 5
    created = []
    skipped_incomplete = []
    conn = get_conn()
    try:
        import features
        now = int(time.time())
        for aid in asset_ids:
            arow = fetch_one(conn, "SELECT type, name FROM assets WHERE asset_id=?", (aid,))
            if arow and arow.get("type") == "role" and not force:
                card = features.get_identity_card(conn, aid) or {}
                if not any((card.get(k) or "").strip() for k in ("outfit", "hairstyle", "body_type")):
                    skipped_incomplete.append({"asset_id": aid, "name": arow.get("name")})
                    continue
            has_ref = fetch_one(conn, "SELECT 1 FROM asset_reference_set WHERE asset_id=?", (aid,))
            active = fetch_one(conn,
                               "SELECT 1 FROM asset_ref_tasks WHERE asset_id=? "
                               "AND status IN ('queued','running')", (aid,))
            # force=true 同时跳过「已有参考图」（重新生成）和「身份卡不全」闸门（已有兜底）
            # 但仍跳过「正在排队/运行」的任务，避免重复入队
            if (has_ref and not (force or regen_existing)) or active:
                continue
            tid = uid()
            conn.execute(
                "INSERT INTO asset_ref_tasks (task_id, asset_id, project_id, status, parallelism, engine, img_cfg, created_at, updated_at) "
                "VALUES (?,?,?, 'queued', ?, ?, ?, ?, ?)",
                (tid, aid, project_id, parallelism, engine, img_cfg_json, now, now))
            created.append({"task_id": tid, "asset_id": aid, "engine": engine})
        conn.commit()
    finally:
        conn.close()

    est = _resource_estimate(project_id)
    if est["recommended_parallelism"] <= 1 and len(created) > 1:
        try:
            from realtime import publish_director_notice
            publish_director_notice(project_id, {
                "message": "资源不足（ComfyUI 不可用或已有运行任务），参考图将串行生成（≤1），不静默降级",
                "phase": "P1", "kind": "resource_low"})
        except Exception:
            pass
    _ensure_ref_dispatcher()
    return ok({"queued": created, "count": len(created), "resource": est,
               "skipped_incomplete": skipped_incomplete})


@api.get("/projects/{project_id}/assets/reference-set/queue")
async def get_reference_queue(project_id: str):
    """读取参考图队列（持久化，刷新可恢复）；透出 asset_name + render_plan（模板/模型/节点/参数）供前台可视化。

    展示过滤：同一资产最新一次成功之前的历史记录（失败/取消/旧成功）不再展示——
    重新生成成功后旧失败条目自然消失，队列只保留每个资产的「最新成功 + 其后新尝试」。
    """
    conn = get_conn()
    try:
        rows = fetch_all(conn,
                         "SELECT t.task_id, t.asset_id, a.name AS asset_name, t.status, t.progress, "
                         "t.result_summary, t.error_message, t.render_plan, "
                         "t.created_at, t.finished_at "
                         "FROM asset_ref_tasks t LEFT JOIN assets a ON a.asset_id=t.asset_id "
                         "WHERE t.project_id=? ORDER BY t.created_at",
                         (project_id,))
    finally:
        conn.close()
    tasks = []
    for r in rows:
        d = dict(r)
        rp = d.pop("render_plan", None)
        try:
            d["render_plan"] = json.loads(rp) if rp else None
        except Exception:
            d["render_plan"] = None
        tasks.append(d)
    # 每个资产的最新成功时间（rows 已按 created_at 升序，覆盖即最新）
    last_ok_ts = {}
    for d in tasks:
        if d.get("status") == "succeeded":
            last_ok_ts[d["asset_id"]] = d.get("created_at") or 0
    shown = [
        d for d in tasks
        if last_ok_ts.get(d["asset_id"]) is None
        or (d.get("created_at") or 0) >= last_ok_ts[d["asset_id"]]
    ]
    return ok({"tasks": shown, "count": len(shown)})


@api.delete("/projects/{project_id}/assets/reference-set/queue/{task_id}")
async def clear_reference_task(project_id: str, task_id: str):
    """手动清除单条参考图任务记录（仅终态：failed/cancelled/succeeded/review）。

    进行中（queued/running）的任务诚实拒绝，避免队列状态与 dispatcher 竞态。
    """
    conn = get_conn()
    try:
        row = fetch_one(conn,
                        "SELECT status FROM asset_ref_tasks WHERE task_id=? AND project_id=?",
                        (task_id, project_id))
        if not row:
            raise ApiError("TASK_NOT_FOUND", "队列任务不存在: %s" % task_id)
        if row["status"] in ("queued", "running"):
            raise ApiError("TASK_ACTIVE", "进行中的任务不可清除（status=%s）" % row["status"])
        conn.execute("DELETE FROM asset_ref_tasks WHERE task_id=?", (task_id,))
        conn.commit()
    finally:
        conn.close()
    return ok({"task_id": task_id, "cleared": True})


# --- §3.4 导演逐张校验结果回写（忽略/重试/确认） ---
_REVIEW_PATH = "/assets/{asset_id}/reference-set/review"


@api.post(_REVIEW_PATH)
async def review_reference_set(asset_id: str, req: Request):
    """导演校验结论回写：pass/ignore→ready；fail→review；retry→换 seed 重排（≤2）。"""
    b = await _body(req)
    verdict = (b.get("verdict") or "").strip().lower()
    issues = b.get("issues") or []
    if verdict not in ("pass", "ignore", "retry", "fail"):
        raise ApiError("INVALID_PARAMS", "verdict 必须是 pass/ignore/retry/fail")

    def _pid(aid):
        c = get_conn()
        try:
            r = fetch_one(c, "SELECT project_id FROM assets WHERE asset_id=?", (aid,))
        finally:
            c.close()
        return (r or {}).get("project_id")

    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT asset_id FROM assets WHERE asset_id=?", (asset_id,))
        if not row:
            raise ApiError("ASSET_NOT_FOUND", "角色资产不存在")
        if verdict in ("pass", "ignore"):
            # 不再盲目置 ready；最终态由产出校验（契约）驱动，满足 §3.1 硬规则
            conn.execute("UPDATE asset_ref_tasks SET status='succeeded' WHERE asset_id=? "
                         "AND status IN ('review','failed')", (asset_id,))
            reason = "导演确认通过" if verdict == "pass" else "用户忽略瑕疵"
            # 人工确认角色卡无问题后 → 本地拼 16:9 设定总览图（Pillow，不调用模型、零额度）。
            # 旁路：失败仅记日志，不推翻「已通过」结论。
            try:
                import features as _feat_ov
                _ov_url = _feat_ov.build_overview_image(asset_id)
                logger.info("[REF-OVERVIEW] 人工确认后拼接总览图 asset=%s %s", asset_id, _ov_url)
            except Exception as _ov_err:  # noqa: BLE001
                logger.warning("[REF-OVERVIEW] asset=%s 总览图拼接失败: %s", asset_id, _ov_err)
            log_operation(conn, "director_review", object_type="asset", object_id=asset_id,
                          object_name=asset_id, diff={"verdict": verdict, "issues": issues, "reason": reason})
        elif verdict == "fail":
            conn.execute("UPDATE assets SET status='review' WHERE asset_id=?", (asset_id,))
            conn.execute("UPDATE asset_ref_tasks SET status='review', error_message=? WHERE asset_id=?",
                         (asset_id, "; ".join(issues) if issues else "导演标记需人工"))
        elif verdict == "retry":
            old = fetch_one(conn,
                            "SELECT retry_count FROM asset_ref_tasks WHERE asset_id=? "
                            "ORDER BY rowid DESC LIMIT 1", (asset_id,))
            rc = int((old or {}).get("retry_count") or 0)
            if rc >= 2:
                conn.execute("UPDATE assets SET status='failed' WHERE asset_id=?", (asset_id,))
                conn.execute("UPDATE asset_ref_tasks SET status='failed', error_message='重试次数已达上限(2)' "
                             "WHERE asset_id=?", (asset_id,))
                log_operation(conn, "director_review", object_type="asset", object_id=asset_id,
                              object_name=asset_id, diff={"verdict": "retry_exhausted"})
                conn.commit()
                try:
                    from realtime import publish_director_notice
                    publish_director_notice(_pid(asset_id),
                                            {"message": "角色 %s 重试 2 次仍失败，已标记 failed" % asset_id,
                                             "phase": "P1"})
                except Exception:
                    pass
                return ok({"asset_id": asset_id, "verdict": verdict, "status": "failed", "retries": rc})
            tid = uid()
            now = int(time.time())
            conn.execute(
                "INSERT INTO asset_ref_tasks (task_id, asset_id, project_id, status, parallelism, retry_count, created_at, updated_at) "
                "VALUES (?,?, (SELECT project_id FROM assets WHERE asset_id=?), 'queued', 1, ?, ?, ?)",
                (tid, asset_id, asset_id, rc + 1, now, now))
            conn.execute("UPDATE assets SET status='draft' WHERE asset_id=?", (asset_id,))
        conn.commit()
    finally:
        conn.close()
    _ensure_ref_dispatcher()
    if verdict in ("pass", "ignore"):
        # §3.1：导演校验通过后，由契约产出校验决定最终态（必填齐全→ready，否则→draft）
        recompute_asset_status(asset_id)
        fc = get_conn()
        try:
            fr = fetch_one(fc, "SELECT status FROM assets WHERE asset_id=?", (asset_id,))
        finally:
            fc.close()
        final = (fr or {}).get("status") or "draft"
    else:
        final = "queued" if verdict == "retry" else "review"
    return ok({"asset_id": asset_id, "verdict": verdict, "status": final})


# --- §5.2 导演监督：删除资产前引用检查（轻量只读 + 命中即推 director.review 悬浮球） ---
@api.get("/assets/{asset_id}/ref-check")
async def asset_ref_check(asset_id: str, warn: bool = False):
    """删除资产前检查是否被分镜引用；命中且 warn=1 时推 director.review（悬浮球）。

    输入：asset_id + 可选 warn（前端删除意图标记）
    处理：① segment_asset_refs 归一化引用；② shots.asset_refs 文本列 @chip 引用；去重
    输出：{referenced, count, shots:[{shot_id, segment_id}]}；命中+warn → publish_director_review(risk)
    """
    import json as _json
    conn = get_conn()
    try:
        a = fetch_one(conn, "SELECT asset_id, name, project_id FROM assets WHERE asset_id=?", (asset_id,))
        if not a:
            raise ApiError("ASSET_NOT_FOUND", "资产不存在")
        name = a.get("name") or asset_id
        pid = a.get("project_id")
        rows1 = fetch_all(conn,
                          "SELECT shot_id, segment_id FROM segment_asset_refs WHERE asset_id=?",
                          (asset_id,))
        rows2 = fetch_all(conn,
                          "SELECT shot_id, segment_id, asset_refs FROM shots "
                          "WHERE asset_refs IS NOT NULL AND asset_refs<>''")
        refs = []
        seen = set()
        for r in rows1:
            sid = r.get("shot_id")
            if sid in seen:
                continue
            seen.add(sid)
            refs.append({"shot_id": sid, "segment_id": r.get("segment_id")})
        for r in rows2:
            raw = r.get("asset_refs") or ""
            try:
                arr = _json.loads(raw) if raw.startswith("[") else []
            except Exception:
                arr = []
            hit = any((isinstance(x, dict) and x.get("asset_id") == asset_id) or x == asset_id for x in arr)
            if hit:
                sid = r.get("shot_id")
                if sid not in seen:
                    seen.add(sid)
                    refs.append({"shot_id": sid, "segment_id": r.get("segment_id")})
    finally:
        conn.close()
    count = len(refs)
    if count > 0 and warn:
        try:
            from realtime import publish_director_review
            publish_director_review(pid, {
                "title": "删除资产风险",
                "message": "资产「%s」被 %d 个分镜引用，删除将级联清理这些引用，请确认" % (name, count),
                "risk": True, "asset_id": asset_id, "count": count,
                "shots": [x.get("shot_id") for x in refs],
            })
        except Exception:
            pass
    return ok({"referenced": count > 0, "count": count, "shots": refs})


# --- §4.3 / §4.4 资产匹配引擎 + 胶囊替换 ---
@api.post("/projects/{project_id}/match-assets")
async def match_assets_endpoint(project_id: str, req: Request):
    """四层匹配 + 胶囊替换（输入→处理→输出）。

    输入：shots=[{shot_id, text, refs?, scene?, entities?, context?}] + 可选 alias_map
    处理：每镜候选实体（refs/场景/显式）经 match_entity 四层匹配 → 替换命中者为 @[名]
    输出：每镜 {original, replaced, matches, unmatched} + 汇总；未匹配悬浮球提示
    """
    from asset_match import match_entity, replace_with_capsules, MatchResult
    b = await _body(req)
    shots = b.get("shots") or []
    alias_map = b.get("alias_map") or {}
    if not isinstance(shots, list):
        raise ApiError("INVALID_PARAMS", "shots 必须是数组")
    conn = get_conn()
    try:
        # §3.1 硬规则：P2 资产匹配引擎只匹配 ready 资产（契约必填齐全的资产）
        asset_rows = fetch_all(conn,
                               "SELECT asset_id, name, type, role_type, outfit, hairstyle, body_type, description "
                               "FROM assets WHERE (project_id=? OR is_global=1) AND status='ready'", (project_id,))
    finally:
        conn.close()
    assets = [dict(r) for r in asset_rows]

    results = []
    for sh in shots:
        if not isinstance(sh, dict):
            continue
        text = (sh.get("text") or "").strip()
        entities = list(sh.get("refs") or [])
        if sh.get("scene"):
            entities.append(sh.get("scene"))
        entities += list(sh.get("entities") or [])
        ctx = sh.get("context") or text
        matches = []
        for ent in entities:
            if not ent:
                continue
            m = match_entity(ent, assets, context=ctx, alias_map=alias_map)
            matches.append(m.to_dict())
        replaced = replace_with_capsules(text, [MatchResult(**m) for m in matches])
        results.append({
            "shot_id": sh.get("shot_id"),
            "original": text,
            "replaced": replaced,
            "matches": matches,
            "unmatched": [m["entity"] for m in matches if m["action"] == "skip"],
        })
    total = sum(len(r["matches"]) for r in results)
    bound = sum(1 for r in results for m in r["matches"] if m["action"] == "bind")
    unmatched = sum(1 for r in results for m in r["matches"] if m["action"] == "skip")
    if unmatched > 0:
        try:
            from realtime import publish_director_review
            sample = next((m["entity"] for r in results for m in r["matches"] if m["action"] == "skip"), "")
            publish_director_review(project_id, {
                "title": "资产匹配未覆盖",
                "message": "分镜匹配：%d 个实体未匹配资产库（如「%s」），已保留原文，建议补建或手动 @ 引用"
                           % (unmatched, sample),
                "risk": True, "phase": "P2", "kind": "match_unmatched"})
        except Exception:
            pass
    return ok({"shots": results, "summary": {"total": total, "bound": bound, "unmatched": unmatched}})


# ======================================================================
# 全五阶段业务连贯性 · 导演监督（设计文档 §6 P3 提交前检查）
# 增量旁路：不修改任何 pyc 既有端点；新增 P3 提交前检查，命中风险推 director.review。
# ======================================================================

# 修正：api 带 prefix="/api/v1"，此处不能再写 /api/v1 前缀（会双前缀 → 404）。
# 参考 line 89 注释 + line 2742(_STORY_COMMIT_PATH)/2794(_EXPAND_PATH) 的正确写法。
@api.post("/projects/{project_id}/p3-review")
async def p3_director_review(project_id: str):
    """§6 P3 提交前检查：评估【胶囊缺失 / 意图缺失】；命中则推 director.review（悬浮球提示），
    并返回 blocked + issues，前端据此拦截「提交生成」。

    读取项目下所有 shots 的 asset_refs / action_text / camera_movement / camera_angle：
      - 任一分镜未绑定角色胶囊 → unbound_shots（建议进 P4 前补绑）
      - 任一分镜缺动作且缺运镜/角度 → missing_intent_shots（建议补全意图）
    """
    conn = get_conn()
    try:
        rows = fetch_all(conn,
            '''SELECT s."index", s.asset_refs, s.action_text, s.camera_movement, s.camera_angle
               FROM shots s JOIN segments sg ON s.segment_id = sg.segment_id
               WHERE sg.project_id = ?''', (project_id,))
        unbound, missing_intent = [], []
        for r in rows:
            refs = r.get("asset_refs")
            try:
                refs = json.loads(refs) if isinstance(refs, str) else (refs or [])
            except Exception:
                refs = []
            role_bound = any(
                (a.get("asset_type") == "role" or a.get("type") == "role" or a.get("role"))
                for a in refs)
            if not role_bound:
                unbound.append(r.get("index"))
            act = (r.get("action_text") or "").strip()
            cam = (r.get("camera_movement") or "").strip() or (r.get("camera_angle") or "").strip()
            if not act and not cam:
                missing_intent.append(r.get("index"))
        from director.review_engine import publish_review_if_risk
        payload = {"unbound_shots": unbound, "missing_intent_shots": missing_intent}
        issues = publish_review_if_risk(project_id, "P3", payload, operation="p3_submit_check")
        return ok({"blocked": len(issues) > 0,
                   "issues": [i.to_dict() for i in issues],
                   "unbound_shots": unbound,
                   "missing_intent_shots": missing_intent})
    except Exception as e:
        return ok({"blocked": True, "error": "P3 导演审查失败：%s" % e})


# 覆盖 routers_compiled 中的 patch_project：增加 ai_model/engine 字段并修复空字段判断
@api.patch("/projects/{project_id}")
async def patch_project(project_id: str, req: Request):
    b = await _body(req)
    conn = get_conn()
    try:
        fields = []
        params = []
        for k in (
            "name", "description", "is_favorite", "tags", "ratio", "resolution",
            "preset_id", "first_frame_mode", "ai_model", "engine",
        ):
            if k in b:
                v = b[k]
                if k == "tags" and isinstance(v, (list, dict)):
                    v = json.dumps(v, ensure_ascii=False)
                if k == "is_favorite":
                    v = int(v)
                if k == "first_frame_mode" and v not in ("no_output", "output"):
                    raise ApiError("INVALID_PARAMS", "first_frame_mode 必须为 no_output/output")
                fields.append("%s=?" % k)
                params.append(v)

        if not fields:
            raise ApiError("INVALID_PARAMS", "无可更新字段")

        params.append(int(time.time()))
        params.append(project_id)
        conn.execute("UPDATE projects SET " + ",".join(fields) + ",updated_at=? WHERE project_id=?", params)
        conn.commit()
        return ok({"project": _clean("projects", fetch_one(conn, "SELECT * FROM projects WHERE project_id=?", (project_id,)))})
    finally:
        conn.close()


# ======================================================================
# 定点覆盖：get_project（优化 compute_current_phase）
# 原 routers_compiled.compute_current_phase 对每个项目发 6 条 COUNT（assets / segments 4 种状态 /
# generation_tasks JOIN），随分镜数增长变慢；此处合并为 2 条聚合查询（idx_segments_project 加速）。
# 同时修正原实现 `if done: idx; return` 笔误（恒返回 None）→ 返回真实阶段号 1-5。
_GET_PROJECT_PATH = "/projects/{project_id}"
_GET_PROJECT_FULL = (getattr(api, "prefix", "") or "") + _GET_PROJECT_PATH
for _i in range(len(api.routes) - 1, -1, -1):
    _r = api.routes[_i]
    if getattr(_r, "path", None) == _GET_PROJECT_FULL and "GET" in (getattr(_r, "methods", None) or set()):
        del api.routes[_i]


@api.get(_GET_PROJECT_PATH)
async def get_project(project_id: str):
    """项目详情（优化版）：合并 compute_current_phase 的 6 条 COUNT 为 2 条聚合查询。"""
    conn = get_conn()
    try:
        prj = _clean("projects", fetch_one(conn, "SELECT * FROM projects WHERE project_id=? AND deleted_at IS NULL", (project_id,)))
        if not prj:
            raise ApiError("INVALID_PARAMS", "项目不存在")

        segs = fetch_all(conn, 'SELECT * FROM segments WHERE project_id=? ORDER BY "index" ASC', (project_id,))
        prj["current_phase"] = _compute_current_phase_fast(conn, project_id)
    finally:
        conn.close()

    return ok({"project": prj, "segments": [_clean("segments", s) for s in segs]})


def _compute_current_phase_fast(conn, project_id):
    """等价 compute_current_phase，但用聚合查询把 6 条 COUNT 合并为 2 条。"""
    asset_cnt = fetch_one(conn, "SELECT COUNT(*) c FROM assets WHERE project_id=? AND is_global=0", (project_id,))["c"]
    p1 = (asset_cnt or 0) > 0
    agg = fetch_one(conn,
        "SELECT "
        "SUM(CASE WHEN scene_description IS NOT NULL AND TRIM(scene_description)<>? THEN 1 ELSE 0 END) AS p2, "
        "SUM(CASE WHEN status<>? THEN 1 ELSE 0 END) AS p3, "
        "SUM(CASE WHEN status=? THEN 1 ELSE 0 END) AS p4, "
        "SUM(CASE WHEN status IN (?,?,?,?,?) THEN 1 ELSE 0 END) AS pending "
        "FROM segments WHERE project_id=?",
        ("", "draft", "succeeded", "saved", "generating", "queued", "running", "retrying", project_id))
    p2 = (agg["p2"] or 0) > 0
    p3 = (agg["p3"] or 0) > 0
    p4 = (agg["p4"] or 0) > 0
    synth = fetch_one(conn,
        "SELECT COUNT(*) c FROM generation_tasks gt JOIN segments s ON gt.segment_id=s.segment_id "
        "WHERE s.project_id=? AND gt.model_id=? AND gt.status=?",
        (project_id, "synthesize", "succeeded"))
    p5 = (synth["c"] or 0) > 0
    for idx, done in enumerate([p1, p2, p3, p4, p5], start=1):
        if done:
            return idx
    return 5


# ======================================================================
# 定点覆盖：production（FIX #271）
# 旧编译产物 production_view 在循环里 `out.append({})`，只返回空字典，导致前端
# 8 个分镜段的 video_url/status 等字段全空、被误判为「全是无视频」。
# 此处删除旧路由并以正确实现重注册（返回 segment 全字段 + 最新生成任务）。
# ======================================================================
_PROD_PATH = "/projects/{project_id}/production"
_PROD_FULL = (getattr(api, "prefix", "") or "") + _PROD_PATH
for _i in range(len(api.routes) - 1, -1, -1):
    if getattr(api.routes[_i], "path", None) == _PROD_FULL:
        del api.routes[_i]


@api.get(_PROD_PATH)
async def production_view(project_id: str):
    """生成生产视图：返回项目元信息 + 每个分镜段全字段（含 video_url/thumbnail_url）
    及该段最新生成任务 latest_task，供前端渲染『参与合成 / 将被跳过』标记。
    FIX #271：旧编译产物返回 8 个空字典，video_url 全空。
    优化：原实现对每个分镜段各发一条 generation_tasks 查询（N+1），分镜多时随段数线性增长；
    改为一次 IN 批量拉取，再按 segment_id 取最新，消除 N+1（索引 idx_generation_tasks_segment 加速）。"""
    conn = get_conn()
    try:
        proj = fetch_one(conn, 'SELECT * FROM projects WHERE project_id=?', (project_id,))
        if not proj:
            raise ApiError('NOT_FOUND', '项目不存在')
        segs = fetch_all(conn,
            'SELECT segment_id,"index",title,status,duration,video_url,thumbnail_url,generation_task_id '
            'FROM segments WHERE project_id=? ORDER BY "index" ASC', (project_id,))
        # 批量拉取所有分镜段的最新生成任务，消除 N+1
        latest_map = {}
        if segs:
            _seg_ids = [s['segment_id'] for s in segs]
            _tasks = fetch_all(conn,
                'SELECT task_id,status,progress,result_url,error_message,created_at,segment_id '
                'FROM generation_tasks WHERE segment_id IN (%s)' % ','.join(['?'] * len(_seg_ids)),
                _seg_ids)
            for _t in sorted(_tasks, key=lambda x: (x.get('created_at') or 0), reverse=True):
                _sid = _t.get('segment_id')
                if _sid not in latest_map:
                    latest_map[_sid] = _t
        out = []
        for s in segs:
            row = row_to_dict(s)
            _lt = latest_map.get(s['segment_id'])
            row['latest_task'] = row_to_dict(_lt) if _lt else None
            out.append(row)
        return ok({'project': row_to_dict(proj), 'segments': out})
    finally:
        conn.close()

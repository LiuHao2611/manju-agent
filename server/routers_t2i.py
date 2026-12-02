# -*- coding: utf-8 -*-
"""文生图 / 图生图 / 模型 / 模板 / LoRA / LLM 相关路由。

从 server/routers.py 按功能拆出（2026-11-29）。
"""
from routers_core import (  # noqa: F401
    ApiError,
    BackgroundTasks,
    File,
    Form,
    ONLINE_IMAGE_PROVIDERS,
    OUTPUTS,
    Request,
    SINGLE_USER_ID,
    StreamingResponse,
    TABLES,
    UploadFile,
    aggregate_video_models,
    api,
    asyncio,
    comfy_available,
    count_rows,
    delete_reverse_record,
    face_restore,
    fetch_all,
    fetch_one,
    generate_comic,
    get_by_id,
    get_conn,
    get_img_online_config,
    get_online_img_models,
    get_online_video_models,
    get_reverse_record,
    get_setting,
    insert_row,
    io,
    json,
    list_reverse_history,
    list_reverse_models,
    list_rows,
    logger,
    ok,
    ollama_list_models,
    online_generate_image,
    os,
    paginate,
    queue,
    re,
    requests,
    reverse_two_stage_stream,
    row_to_dict,
    set_setting,
    shutil,
    subprocess,
    sys,
    threading,
    time,
    uid,
    uuid,
    zipfile,
)
from routers_core import (  # noqa: F401  core 私有 helper（星号导入带不出来）
    _SERVER_DIR,
    _body,
    _call_online_llm,
    _check_param_injection,
    _comfy_img2img,
    _comfy_img2img_custom,
    _comfy_img2img_with_controlnet,
    _comfy_img2img_with_ipadapter,
    _comfy_inpaint,
    _comfy_outpaint,
    _comfy_upscale,
    _first_image_url,
    _get_comfy_poll_timeout,
    _jload,
    _list_t2i_templates,
    _mem_recommend,
    _norm_err_msg,
    _normalize_t2i_template,
    _ollama_running_info,
    _resolve_t2i_size,
    _resolve_t2i_template_from_body,
    _stop_comfy_execution,
)



@api.get("/models/local")
async def list_local_models():
    """返回本地 Ollama 已加载模型列表，供「AI 自动分场」模型选择器使用。"""
    return ok({"models": ollama_list_models()})


@api.get("/ollama/status")
async def ollama_status():
    """返回 Ollama 当前已加载模型的 GPU/CPU 分布，供前端日志展示（避免误以为模型在 CPU 跑）。

    数据来自 ai_local._ollama_running_info（查询 /api/ps，按 size_vram/size 估算 GPU 占比）。
    """
    return ok(_ollama_running_info())


# --- 模型连接测试（Settings.vue 中「测试连接」按钮调用） ---
@api.post("/models/test")
async def test_model_connection(req: Request):
    """测试给定 AI 模型配置的连通性。

    body: { kind: 'create'|'planning'|'video'|'img', provider: 'local'|'online',
            local?: {baseUrl, model}, online?: {baseUrl, apiKey, model} }
    返回 data: { ok: bool, message: str }
    """
    b = await _body(req)
    kind = b.get("kind") or "create"
    provider = b.get("provider") or "local"
    local_cfg = b.get("local") or {}
    online_cfg = b.get("online") or {}

    if provider == "local":
        base_url = (local_cfg.get("baseUrl") or "").strip()
        model = (local_cfg.get("model") or "").strip()
        if not base_url:
            return ok({"ok": False, "message": "未填写本地服务地址"})
        if kind in ("create", "planning"):
            try:
                models = ollama_list_models(base_url)
                if not models:
                    return ok({"ok": False, "message": "无法从 %s 获取 Ollama 模型列表" % base_url})
                if model and model not in models:
                    return ok({"ok": False, "message": "目标模型 %s 未加载（可用：%s）" % (model, ", ".join(models[:10]))})
                return ok({"ok": True, "message": "Ollama 可用，已加载模型：%s" % ", ".join(models[:10])})
            except Exception as e:
                return ok({"ok": False, "message": "连接 Ollama 失败：%s" % e})
        else:  # video / img
            try:
                ok_flag = comfy_available(base_url)
                return ok({"ok": ok_flag, "message": "ComfyUI 连接%s" % ("成功" if ok_flag else "失败")})
            except Exception as e:
                return ok({"ok": False, "message": "连接 ComfyUI 失败：%s" % e})
    else:
        api_base = (online_cfg.get("baseUrl") or "").strip()
        api_key = (online_cfg.get("apiKey") or "").strip()
        model = (online_cfg.get("model") or "").strip()
        if not api_base:
            return ok({"ok": False, "message": "未填写在线 API 地址"})
        if kind in ("create", "planning"):
            if not model:
                return ok({"ok": False, "message": "未填写在线模型名"})
            raw, meta = _call_online_llm("hi", {"apiBase": api_base, "apiKey": api_key, "model": model},
                                          timeout=30)  # 连通性测试保留短超时，避免挂死
            if raw is None:
                return ok({"ok": False, "message": meta.get("error") or "在线模型无响应"})
            return ok({"ok": True, "message": "在线 LLM 响应正常（模型：%s）" % model})
        else:
            # 视频/图像在线 API：按 kind 分流到对应平台的 /models 接口。
            # kind='video' 调 get_online_video_models（火山走 /api/v3/models + 视频家族过滤）；
            # kind='img'   调 get_online_img_models（火山走 /api/v3/models 全部模型）。
            # 修复 BUG：旧实现无论 kind 都走 get_online_img_models + online_generate_image，
            #   导致视频模型（如 doubao-seedance-1-0-pro-fast-251015）被 POST 到
            #   /api/v3/images/generations，火山返回 400 InvalidParameter
            #   （image generation is only supported by certain models），
            #   或 401 AuthenticationError（key 暂时为空）。
            try:
                provider = online_cfg.get("provider") or "openai"
                api_base = (online_cfg.get("baseUrl") or "").strip()
                api_key = (online_cfg.get("apiKey") or "").strip()
                if kind == "video":
                    model_list = get_online_video_models(provider, api_base, api_key)
                else:
                    model_list = get_online_img_models(provider, api_base, api_key)
                if model_list["source"] == "remote":
                    models = model_list["models"]
                    if model and model not in models:
                        return ok({
                            "ok": False,
                            "message": "API 连接正常，但当前模型 %s 不在可用列表（可用：%s）" % (
                                model, ", ".join(models[:10])
                            ),
                        })
                    note = model_list.get("note")
                    extra = ("（%s）" % note) if note else ""
                    return ok({"ok": True, "message": "API 连接正常，可用模型 %d 个%s" % (len(models), extra)})
                # 兜底：/models 拉取失败或不支持。
                # 视频不发起实际生成任务（耗额度、耗时间，且生成需 30s~5min，与「联通测试秒级返回」语义冲突），
                # 直接把 note 当作失败原因抛出。
                if kind == "video":
                    note = (model_list.get("note") or "").strip() or "无法列出可用视频模型"
                    return ok({"ok": False, "message": "在线视频 API 探测失败：%s" % note[:300]})
                # 图像兜底：不支持列表的 provider 才回退到极小图试生成
                if not model:
                    return ok({"ok": False, "message": "未填写模型名"})
                test_params = {
                    "provider": provider,
                    "apiBase": api_base,
                    "apiKey": api_key,
                    "model": model,
                    "prompt": "white blank canvas",
                    "negative": "",
                    "width": 64,
                    "height": 64,
                    "count": 1,
                    "seed": 42,
                }
                result, err = online_generate_image(test_params)
                if err:
                    return ok({"ok": False, "message": "在线图像生成探测失败：%s" % err.get("error", "未知错误")})
                images = (result or {}).get("images") or []
                return ok({"ok": True, "message": "在线图像生成可用（模型：%s，返回 %d 张图）" % (model, len(images))})
            except Exception as e:
                return ok({"ok": False, "message": "在线探测异常：%s" % str(e)[:300]})


# --- 漫画创作：一键生成 4 格漫画（复用 Director N03 全局风格参考 + §5.2 角色一致性约束） ---
import base64 as _b64  # noqa: E402
import uuid as _uuid    # noqa: E402

_COMIC_TMP = os.path.join(os.path.dirname(_SERVER_DIR), ".tmp", "comic_refs")


def _decode_dataurl_to_png(dataurl):
    """把前端传来的 data URL（可选角色参考图）解码为本地 PNG（落 D 盘 .tmp，FS-03 合规）。"""
    if not dataurl or not isinstance(dataurl, str) or "base64," not in dataurl:
        return None
    try:
        _hdr, b64 = dataurl.split("base64,", 1)
        raw = _b64.b64decode(b64)
        os.makedirs(_COMIC_TMP, exist_ok=True)
        p = os.path.join(_COMIC_TMP, "ref_%s.png" % _uuid.uuid4().hex[:12])
        with open(p, "wb") as f:
            f.write(raw)
        return p
    except Exception as e:
        logger.warning("[comic] 角色参考图解码失败: %s" % e)
        return None


@api.post("/t2i/comic")
async def t2i_comic(req: Request):
    """一键生成 4 格漫画：复用导演 Agent 生图约束逻辑。

    复用点：
      - 分镜拆分：Ollama/在线结构化拆分（与导演「剧本→分镜」同源），调不通即报错；
      - 全局风格参考图（N03）：以漫画风格基调出一张参考图作为第二路 IP-Adapter 风格条件，
        统一 4 格色调/质感/光影；
      - 角色一致性（§5.2）：若提供角色参考图，走 IP-Adapter 身份路 + 风格路，跨格一致。
    单次请求完整生成全部 4 格（无分步交互），长任务经 asyncio.to_thread 不阻塞事件循环。
    """
    b = await _body(req)
    story = (b.get("story") or "").strip()
    if not story:
        raise ApiError("INVALID_PARAMS", "story 不能为空")
    char_refs = []
    for item in (b.get("character_refs") or []):
        p = _decode_dataurl_to_png(item)
        if p:
            char_refs.append(p)
    try:
        result = await asyncio.to_thread(
            generate_comic,
            story,
            b.get("style") or "日漫",
            b.get("negative") or "",
            b.get("resolution") or "1024",
            b.get("ratio") or "3:4",
            int(b.get("steps") or 28),
            int(b.get("seed") or 42),
            bool(b.get("enhance", True)),
            b.get("orchestrator") or "ollama",
            char_refs,
            int(b.get("panels") or 4),
            None,  # on_progress
            float(b.get("cfg") or 8.5),
        )
    except ApiError:
        raise
    except Exception as e:
        raise ApiError("GEN_FAILED", "漫画生成失败：%s" % str(e)[:200])

    # 持久化到 image_tasks，使漫画生成历史可跨会话保留、可分页查询
    try:
        conn = get_conn()
        try:
            insert_row(
                conn,
                TABLES["image_tasks"],
                {
                    "task_id": uid(),
                    "source": "comic",
                    "type": "comic",
                    "prompt": story,
                    "negative_prompt": (b.get("negative") or "") + ", " + "低质量, 无关物体, 文字",
                    "params": json.dumps(
                        {
                            "kind": "comic",
                            "style": b.get("style") or "日漫",
                            "panels": int(b.get("panels") or 4),
                            "resolution": b.get("resolution") or "1024",
                            "ratio": b.get("ratio") or "3:4",
                            "steps": int(b.get("steps") or 28),
                            "seed": int(b.get("seed") or 42),
                            "cfg": float(b.get("cfg") or 8.5),
                        },
                        ensure_ascii=False,
                    ),
                    "status": "succeeded",
                    "progress": 100,
                    "result": json.dumps(result, ensure_ascii=False),
                    "error_message": "",
                    "pre_auth_id": "",
                    "cost_credits": 0,
                    "priority": 0,
                    "retry_count": 0,
                    "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                },
            )
            conn.commit()
        finally:
            conn.close()
    except Exception as e:
        logger.warning("[comic] 保存 image_tasks 历史失败（不影响本次返回）: %s" % e)

    return ok(result)


def _progress_summary(detail):
    """把 image_tasks.progress_detail 精简为预览弹窗够用的摘要（避免列表返回 60 条完整节点数组）。

    progress_detail 是覆盖式快照（每阶段 UPDATE），成功任务的最后一帧里含
    model / sampler / scheduler / 节点总数等实时执行信息。
    """
    if not isinstance(detail, dict):
        return {}
    nodes = detail.get("nodes") or []
    return {
        "stage": detail.get("stage") or "",
        "model": detail.get("model") or "",
        "sampler": detail.get("sampler") or "",
        "scheduler": detail.get("scheduler") or "",
        "node_total": detail.get("node_total") or (len(nodes) or None),
        "done_count": detail.get("done_count") if detail.get("done_count") is not None else detail.get("node_index"),
    }


# --- 文生图/漫画历史列表：补充 params / result 原始对象，供漫画历史页正确识别 ---
_T2I_LIST_PATH = "/t2i/tasks"
_T2I_LIST_FULL = (getattr(api, "prefix", "") or "") + _T2I_LIST_PATH
for _i in range(len(api.routes) - 1, -1, -1):
    if getattr(api.routes[_i], "path", None) == _T2I_LIST_FULL:
        del api.routes[_i]


@api.get(_T2I_LIST_PATH)
async def t2i_tasks_list(page: int = 1, size: int = 60, status: str = "", deleted: int = 0, source: str = "", type: str = "", type_prefix: str = "", count_only: int = 0, search: str = "", template_id: str = "", order: str = ""):
    """返回 image_tasks 分页列表，包含 params / result 解析后的完整对象。

    兼容原实现字段（images / orchestrator_used / prompt_used），同时补充
    params（生成参数）、result（原始结果对象）、type（场景类型，供历史按页签精确区分）。
    deleted=1 时返回回收站（已软删除）记录，否则只返回未删除记录。

    场景过滤：
      - type        精确匹配，如 type=t2i_local / t2i_online / comic / i2i_upscale
      - type_prefix 前缀匹配，如 type_prefix=i2i 命中全部图生图任务
    取代此前前端按 params.kind 兜底过滤的脆弱做法（存量库已回填 type）。

    历史筛选（2026-09-21 新增，与 type 等既有过滤叠加组合）：
      - search      关键词模糊匹配 prompt / negative_prompt（LIKE %kw%，
                    转义 \\ % _ 通配符防误命中/注入）
      - template_id 按「生成时选用的工作流模板」过滤：params.template.id
                    或 result.template.id 任一命中即返回（json_valid 守护脏数据）
      - order       排序：仅接受 asc（created_at 升序），其余值一律默认降序
                    （白名单拼接，不进 SQL 字符串插值）

    性能选项：
      - count_only=1 时只 SELECT COUNT(*) 并返空 items，跳过 items 拉取与 JSON 解析，
        用于「页签角标预取」：onMounted 时拉一次只取数字，不浪费 60 条图片元数据带宽。
      - 非 count_only 时走 SQL LIMIT/OFFSET 分页（之前 list_rows 无 LIMIT 是隐患，
        全表拉到 Python 内存再 slice，5w 行就会卡；现改为按 size 真正分页）。
    """
    conn = get_conn()
    try:
        where = "1=1"
        params = []
        if status:
            where += " AND status=?"
            params.append(status)
        if deleted:
            where += " AND deleted_at IS NOT NULL"
        else:
            where += " AND deleted_at IS NULL"
        if source:
            where += " AND source=?"
            params.append(source)
        if type:
            where += " AND type=?"
            params.append(type)
        if type_prefix:
            where += " AND type LIKE ?"
            params.append(type_prefix + "%")
        if search:
            # 转义 LIKE 通配符，保证用户输入按字面匹配（ESCAPE '\'）
            kw = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_").strip()
            if kw:
                where += " AND (prompt LIKE ? ESCAPE '\\' OR negative_prompt LIKE ? ESCAPE '\\')"
                like = "%" + kw + "%"
                params.extend([like, like])
        if template_id:
            # 模板过滤：params.template.id 优先（生成时提交），result.template.id 兜底；
            # json_valid 守护 DB 中可能存在的非合法 JSON 脏数据（同 count_only 路径）。
            where += (
                " AND (CASE WHEN json_valid(params) THEN COALESCE(json_extract(params, '$.template.id'), '') = ? ELSE 0 END"
                " OR CASE WHEN json_valid(result) THEN COALESCE(json_extract(result, '$.template.id'), '') = ? ELSE 0 END)"
            )
            params.extend([template_id, template_id])
        # 排序白名单：只允许 asc 注入 order_by，其余（含空/乱传）一律默认降序
        order_by = "created_at ASC" if order.lower() == "asc" else "created_at DESC"

        # 只取数量：跳过 items 拉取与 JSON 解析（页签角标预取用，零图片数据带宽）。
        # 用 SQLite JSON1 数「result.images 非空数组」的行数，与旧 len(items) 语义一致——
        # failed/cancelled 等无图任务不计入角标。
        # 注：DB 里 result 字段有非合法 JSON 字符串（脏数据），须用 json_valid() 守护避免 malformed 抛错。
        if count_only:
            cur = conn.execute(
                f"SELECT COUNT(*) FROM image_tasks WHERE {where} "
                f"AND CASE WHEN json_valid(result) THEN "
                f"COALESCE(json_array_length(json_extract(result, '$.images')), 0) > 0 "
                f"ELSE 0 END",
                tuple(params)
            )
            total = cur.fetchone()[0]
            return ok({"items": [], "pagination": {
                "page": page, "page_size": size, "total": total,
                "total_pages": max(1, (total + size - 1) // size) if total else 0,
                "has_next": page * size < total, "has_prev": page > 1,
            }})

        # 正常分页：WHERE 直接带"含图"过滤，避免拉 limit 行后再过滤导致 page_items < size
        # （旧逻辑：list_rows 无 LIMIT 全表拉再 filter，5w 行性能隐患 + 后过滤分页错位）
        where_imgs = "CASE WHEN json_valid(result) THEN COALESCE(json_array_length(json_extract(result, '$.images')), 0) > 0 ELSE 0 END"
        where_full = where + " AND " + where_imgs
        # total：含图行数（与 count_only 路径同语义，failed/cancelled 不计入）
        cur = conn.execute(
            f"SELECT COUNT(*) FROM image_tasks WHERE {where_full}", tuple(params)
        )
        total = cur.fetchone()[0]
        # 拉当前页（SQL 已过滤含图，LIMIT 行数 = page_items 数）
        start = (page - 1) * size
        items_db = list_rows(
            conn, TABLES["image_tasks"], where=where_full, params=tuple(params),
            order_by=order_by, limit=size, offset=start,
        )
        all_items = []
        for row in items_db:
            parsed_params = {}
            try:
                parsed_params = json.loads(row.get("params") or "{}")
            except Exception:
                parsed_params = {}
            parsed_result = {}
            try:
                parsed_result = json.loads(row.get("result") or "{}")
            except Exception:
                parsed_result = {}
            _enrich_local_path(parsed_result)
            _parsed_detail = {}
            try:
                _parsed_detail = json.loads(row.get("progress_detail") or "{}")
            except Exception:
                _parsed_detail = {}
            images = parsed_result.get("images") or []
            prompt_used = parsed_result.get("prompt_used")
            item = {
                "task_id": row.get("task_id"),
                "prompt": row.get("prompt") or "",
                # 负面提示词原文（历史预览弹窗要展示正/负原文，此前列表接口缺该字段，
                # 导致点开历史图只能看到正面提示词）
                "negative_prompt": row.get("negative_prompt") or "",
                "status": row.get("status"),
                "progress_detail": _progress_summary(_parsed_detail),
                "source": row.get("source") or "local",
                "progress": row.get("progress") or 0,
                "created_at": row.get("created_at"),
                "started_at": row.get("started_at"),
                "finished_at": row.get("finished_at"),
                "deleted_at": row.get("deleted_at"),
                "images": images,
                "type": row.get("type") or "",
                "orchestrator_used": parsed_result.get("orchestrator_used"),
                "prompt_used": prompt_used,
                "params": parsed_params,
                "result": parsed_result,
            }
            all_items.append(item)
        # items = all_items（SQL 已过滤含图，无需再过滤）
        items = all_items
        return ok({"items": items, "pagination": {
            "page": page, "page_size": size, "total": total,
            "total_pages": max(1, (total + size - 1) // size) if total else 0,
            "has_next": page * size < total, "has_prev": page > 1,
        }})
    finally:
        conn.close()


# --- 文生图/漫画任务详情：补充 params / result 原始对象（保持与列表一致） ---
_T2I_DETAIL_PATH = "/t2i/tasks/{task_id}"
_T2I_DETAIL_FULL = (getattr(api, "prefix", "") or "") + _T2I_DETAIL_PATH
for _i in range(len(api.routes) - 1, -1, -1):
    if getattr(api.routes[_i], "path", None) == _T2I_DETAIL_FULL:
        del api.routes[_i]


@api.get(_T2I_DETAIL_PATH)
async def t2i_task_detail(task_id: str):
    """返回单个 image_tasks 记录，包含解析后的 params / result。"""
    conn = get_conn()
    try:
        row = get_by_id(conn, TABLES["image_tasks"], task_id, pk="task_id")
        if not row:
            raise ApiError("NOT_FOUND", "task_id 不存在")
        parsed_params = {}
        try:
            parsed_params = json.loads(row.get("params") or "{}")
        except Exception:
            parsed_params = {}
        parsed_result = {}
        try:
            parsed_result = json.loads(row.get("result") or "{}")
        except Exception:
            parsed_result = {}
        _enrich_local_path(parsed_result)
        parsed_detail = {}
        try:
            parsed_detail = json.loads(row.get("progress_detail") or "{}")
        except Exception:
            parsed_detail = {}
        return ok({"task": {
            "task_id": row.get("task_id"),
            "status": row.get("status"),
            "progress": row.get("progress") or 0,
            "progress_msg": row.get("progress_msg") or "",
            "prompt": row.get("prompt") or "",
            "negative_prompt": row.get("negative_prompt") or "",
            "params": parsed_params,
            "error_message": row.get("error_message") or "",
            "result": parsed_result,
            "progress_detail": parsed_detail,
            "created_at": row.get("created_at"),
            "finished_at": row.get("finished_at"),
        }})
    finally:
        conn.close()


# 页面刷新后恢复用：返回当前活跃（running）的文生图任务最新一条，含 progress_detail。
# 文生图资源独占（见 t2i_generate：同时最多 1 个本地任务 running/queued），
# 所以取最新一条足够。running 任务通常尚无图产物（result.images 为空），
# 因此不能复用 t2i_tasks_list 的"只保留有图"过滤——此处独立查询。
# 没活跃任务返回 {"task": null}，前端据此保持进度条隐藏。
@api.get("/t2i/active-task")
async def t2i_active_task(source: str = "local"):
    conn = get_conn()
    try:
        cur = conn.execute(
            "SELECT * FROM image_tasks WHERE status='running' AND source=? AND deleted_at IS NULL "
            "ORDER BY created_at DESC LIMIT 1",
            (source,),
        )
        row = cur.fetchone()
        if not row:
            return ok({"task": None})
        row = dict(row)
        parsed_params = {}
        try:
            parsed_params = json.loads(row.get("params") or "{}")
        except Exception:
            parsed_params = {}
        parsed_result = {}
        try:
            parsed_result = json.loads(row.get("result") or "{}")
        except Exception:
            parsed_result = {}
        _enrich_local_path(parsed_result)
        parsed_detail = {}
        try:
            parsed_detail = json.loads(row.get("progress_detail") or "{}")
        except Exception:
            parsed_detail = {}
        return ok({"task": {
            "task_id": row.get("task_id"),
            "status": row.get("status"),
            "progress": row.get("progress") or 0,
            "progress_msg": row.get("progress_msg") or "",
            "prompt": row.get("prompt") or "",
            "negative_prompt": row.get("negative_prompt") or "",
            "params": parsed_params,
            "error_message": row.get("error_message") or "",
            "result": parsed_result,
            "progress_detail": parsed_detail,
            "created_at": row.get("created_at"),
            "finished_at": row.get("finished_at"),
        }})
    finally:
        conn.close()


# ----------------------------------------------------------------------
# 图生图专业编辑：统一多模式编辑入口 + 提示词反推
# ----------------------------------------------------------------------
_EDIT_TMP = os.path.join(_SERVER_DIR, ".tmp", "edit_uploads")
os.makedirs(_EDIT_TMP, exist_ok=True)

_EDIT_MODES = ("img2img", "inpaint", "outpaint", "upscale", "facefix", "style", "controlnet")


def _save_upload(upl, suffix):
    """把上传文件落到项目内临时目录（遵守 C 盘零写入），返回本地路径；无上传返回 None。"""
    if not upl:
        return None
    fn = "%s_%s" % (uuid.uuid4().hex[:12], suffix)
    p = os.path.join(_EDIT_TMP, fn)
    with open(p, "wb") as f:
        f.write(upl.file.read() if hasattr(upl, "file") else upl.read())
    return p


def _update_image_task(task_id, **fields):
    """更新 image_tasks 指定字段（线程内独立连接，避免跨线程复用连接）。"""
    if not fields:
        return
    conn = get_conn()
    try:
        cols = ", ".join("%s=?" % k for k in fields)
        conn.execute(
            "UPDATE image_tasks SET %s WHERE task_id=?" % cols,
            list(fields.values()) + [task_id])
        conn.commit()
    finally:
        conn.close()


def _t2i_edit_on_tick(task_id):
    """构造 on_tick 回调：把 ComfyUI 节点实时进度写入 image_tasks（仅 custom 模板分支触发）。"""
    def cb(elapsed, node, percent, ws_latest=None):
        try:
            if isinstance(percent, (int, float)):
                pct = int(percent * 100)
            else:
                pct = 0
            pct = max(1, min(98, pct))
            msg = ("节点: %s" % node) if node else "模型推理中（ComfyUI 出图）…"
            _update_image_task(task_id, progress=pct, progress_msg=msg, status="running")
        except Exception:
            pass
    return cb


def _t2i_edit_run_async(task_id, body, timeout):
    """后台线程：执行图生图编辑，更新进度/结果；失败（OOM/超时）主动中断 ComfyUI 并卸载模型。

    - 进度心跳：非 custom 分支无 on_tick，按时间估算填充进度，保证前端持续显示“执行中”。
    - 失败兜底：标记 failed 后调用 _stop_comfy_execution() 中断 ComfyUI 执行并释放显存，
      避免后台 ComfyUI 因 OOM 卡死无限占用硬件（此前 300s 同步阻塞 + 甩手导致该问题）。
    """
    stop_ev = threading.Event()

    def _heartbeat():
        start = time.time()
        while not stop_ev.wait(3):
            elapsed = time.time() - start
            pct = min(95, int(elapsed / max(1, timeout) * 90))
            try:
                _update_image_task(task_id, progress=pct,
                                   progress_msg="模型推理中（ComfyUI 出图）…",
                                   status="running")
            except Exception:
                pass
    hb = threading.Thread(target=_heartbeat, daemon=True)
    hb.start()
    out = None
    try:
        mode = body["mode"]
        img_path = body["img_path"]
        mask_path = body.get("mask_path")
        ref_path = body.get("ref_path")
        prompt = body.get("prompt", "")
        negative = body.get("negative", "")
        strength = body.get("strength", 0.65)
        steps = body.get("steps", 20)
        cfg = body.get("cfg", 7.0)
        seed = body.get("seed", -1)
        sampler = body.get("sampler", "euler")
        scheduler = body.get("scheduler", "normal")
        denoise = body.get("denoise") or 0.0
        scale = body.get("scale", 2)
        upscale_model = body.get("upscale_model")
        left = body.get("left", 0)
        top = body.get("top", 0)
        right = body.get("right", 0)
        bottom = body.get("bottom", 0)
        feathering = body.get("feathering", 20)
        control_type = body.get("control_type", "canny")
        control_weight = body.get("control_weight", 1.0)
        ip_weight = body.get("ip_weight", 0.8)
        method = body.get("method", "GFPGAN")
        template_id = body.get("template_id", "")
        if template_id:
            tpl = _resolve_t2i_template_from_body({"template_id": template_id})
            if not tpl or not tpl.get("workflow"):
                raise RuntimeError("模板不存在或无工作流: %s" % template_id)
            out = _comfy_img2img_custom(tpl["workflow"], img_path, prompt, negative,
                float(strength), int(steps), float(cfg), int(seed), sampler, scheduler,
                float(denoise) if denoise else None, timeout, on_tick=_t2i_edit_on_tick(task_id),
                scale=scale)
        elif mode == "img2img":
            out = _comfy_img2img(img_path, prompt, float(strength), 1280, 720,
                                 int(steps), float(cfg), int(seed), timeout)
        elif mode == "inpaint":
            out = _comfy_inpaint(img_path, mask_path, prompt, negative, float(strength),
                                int(steps), float(cfg), int(seed), sampler, scheduler, timeout)
        elif mode == "outpaint":
            out = _comfy_outpaint(img_path, int(left), int(top), int(right), int(bottom),
                                 int(feathering), prompt, negative, float(strength), int(steps),
                                 float(cfg), int(seed), sampler, scheduler, timeout)
        elif mode == "upscale":
            out = _comfy_upscale(img_path, int(scale), upscale_model or None, float(denoise),
                                int(steps), float(cfg), prompt, negative, int(seed),
                                sampler, scheduler, timeout)
        elif mode == "facefix":
            out = face_restore(img_path, method)
        elif mode == "style":
            out = _comfy_img2img_with_ipadapter(img_path, ref_path, float(ip_weight),
                                               prompt, negative, float(strength), int(steps),
                                               float(cfg), int(seed), sampler, scheduler)
        else:  # controlnet
            out = _comfy_img2img_with_controlnet(img_path, prompt, negative, control_type,
                                                float(control_weight), float(strength), int(steps),
                                                float(cfg), int(seed), sampler, scheduler, timeout)
    except Exception as e:
        try:
            _update_image_task(task_id, status="failed",
                               error_message="图片编辑失败：%s" % str(e)[:500],
                               finished_at=time.strftime("%Y-%m-%d %H:%M:%S"))
        except Exception:
            pass
        try:
            _stop_comfy_execution()
        except Exception:
            pass
        return
    finally:
        stop_ev.set()
        try:
            hb.join(timeout=2)
        except Exception:
            pass
    # 成功：复制结果到 OUTPUTS 并落库
    try:
        dst_name = "edit_%s.png" % uuid.uuid4().hex[:12]
        dst = os.path.join(OUTPUTS, dst_name)
        shutil.copyfile(out, dst)
        url = "/file?name=" + dst_name
        result = json.dumps(
            {"url": url, "mode": mode, "images": [{"url": url, "local_path": out}]},
            ensure_ascii=False)
        _update_image_task(task_id, status="succeeded", progress=100,
                           progress_msg="编辑完成", result=result,
                           finished_at=time.strftime("%Y-%m-%d %H:%M:%S"))
    except Exception as e:
        try:
            _update_image_task(task_id, status="failed",
                               error_message="编辑结果保存失败：%s" % str(e)[:300],
                               finished_at=time.strftime("%Y-%m-%d %H:%M:%S"))
        except Exception:
            pass
        try:
            _stop_comfy_execution()
        except Exception:
            pass


@api.post("/i2i/check-params")
async def i2i_check_params(req: Request):
    """图生图预检：检测左侧参数栏是否有参数未注入 ComfyUI 工作流。

    不入队、不生成，仅返回 issues 列表供前端弹窗确认（确认即继续生成，取消即取消）。
    仅对 custom 模板（带 workflow）有效；内置预设路径无模板 workflow，参数全部代码内
    硬编码注入 → 返回 issues=[]。
    """
    body = await req.json()
    prompt = (body.get("prompt") or "").strip()
    negative = body.get("negative") or ""
    # denoise 优先用 denoise 字段；缺省用 strength（图生图降噪强度）
    denoise = body.get("denoise")
    if denoise is None:
        denoise = body.get("strength")
    try:
        steps = int(body.get("steps") or 20)
    except (TypeError, ValueError):
        steps = 20
    try:
        cfg = float(body.get("cfg") or 7.0)
    except (TypeError, ValueError):
        cfg = 7.0
    seed = body.get("seed")
    try:
        seed = int(seed) if seed not in (None, "", "random") else -1
    except (TypeError, ValueError):
        seed = -1
    # 解析模板：与 t2i 生成入口一致，通过 template_id 查找模板（复用 _resolve_t2i_template_from_body）
    tpl = _resolve_t2i_template_from_body(body)
    wf = None
    # 任何携带 workflow 的模板（custom / 内联导入 等）都走通用校验；
    # basic/builtin 无 workflow → 参数由代码硬编码注入 → 不校验。
    if tpl:
        _w = tpl.get("workflow")
        if isinstance(_w, str):
            try:
                _w = json.loads(_w)
            except Exception:
                _w = None
        if isinstance(_w, dict) and _w:
            wf = _w
    issues = []
    if wf is not None:
        try:
            check_args = {
                "prompt": prompt, "negative": negative,
                "steps": steps, "cfg": cfg,
                "seed": seed,
            }
            if denoise is not None:
                try:
                    check_args["denoise"] = float(denoise)
                except (TypeError, ValueError):
                    pass
            issues = _check_param_injection(wf, check_args)
        except Exception as e:
            logger.warning("[i2i_check_params] 校验异常（不阻断生成）: %s" % e)
    return ok({"issues": issues, "ok": not issues})


@api.post("/t2i/edit")
async def t2i_edit(
    image: UploadFile = File(...),
    mask: UploadFile = None,
    ref: UploadFile = None,
    mode: str = Form("img2img"),
    prompt: str = Form(""),
    negative: str = Form(""),
    strength: float = Form(0.65),
    steps: int = Form(20),
    cfg: float = Form(7.0),
    seed: int = Form(-1),
    sampler: str = Form("euler"),
    scheduler: str = Form("normal"),
    scale: int = Form(2),
    upscale_model: str = Form(""),
    denoise: float = Form(0.0),
    left: int = Form(0),
    top: int = Form(0),
    right: int = Form(0),
    bottom: int = Form(0),
    feathering: int = Form(20),
    control_type: str = Form("canny"),
    control_weight: float = Form(1.0),
    ip_weight: float = Form(0.8),
    method: str = Form("GFPGAN"),
    template_id: str = Form(""),
    timeout: int = Form(0),
):
    """图生图专业编辑统一入口（异步化）：立即入队 image_tasks 并返回 task_id，
    由后台线程执行 ComfyUI 工作流；前端轮询 /t2i/tasks/{task_id} 获取执行中/完成状态。

    超时（秒）：0 = 使用前端「推理监控」页设置的全局 ComfyUI 出图超时（settings.comfy.pollTimeout，
    默认 2400s）；>0 时作为本次任务的覆盖值。后台线程在任务失败（含 OOM / 超时）时主动中断
    ComfyUI 执行并卸载模型，释放显存，避免后台 ComfyUI 因 OOM 卡死无限占用硬件。
    """
    if timeout <= 0:
        timeout = _get_comfy_poll_timeout()  # 0 = 使用推理监控页设置的全局超时
    elif timeout > 18000:
        timeout = 18000  # 上限 5 小时，防误填
    img_path = _save_upload(image, "img.png")
    mask_path = _save_upload(mask, "mask.png")
    ref_path = _save_upload(ref, "ref.png")
    if mode not in _EDIT_MODES:
        raise ApiError("INVALID_PARAMS", "未知编辑模式: %s" % mode)
    if mode == "inpaint" and not mask_path:
        raise ApiError("INVALID_PARAMS", "局部重绘必须提供蒙版（mask）")
    if mode == "style" and not ref_path:
        raise ApiError("INVALID_PARAMS", "风格迁移必须提供风格参考图（ref）")
    task_id = uid()
    params = {
        "kind": "edit", "mode": mode, "strength": strength, "steps": steps,
        "cfg": cfg, "seed": seed, "control_type": control_type, "scale": scale,
        "timeout": timeout, "template_id": template_id,
    }
    try:
        conn = get_conn()
        try:
            insert_row(conn, TABLES["image_tasks"], {
                "task_id": task_id,
                "prompt": prompt or mode,
                "negative_prompt": negative,
                "params": json.dumps(params, ensure_ascii=False),
                "status": "running", "progress": 0,
                "progress_msg": "已提交，排队执行…",
                "result": "", "error_message": "", "source": "local",
                "type": "i2i_" + mode,
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            })
            conn.commit()
        finally:
            conn.close()
    except Exception as e:
        raise ApiError("GEN_FAILED", "编辑任务创建失败：%s" % str(e)[:300])
    body = {
        "img_path": img_path, "mask_path": mask_path, "ref_path": ref_path,
        "mode": mode, "prompt": prompt, "negative": negative,
        "strength": strength, "steps": steps, "cfg": cfg, "seed": seed,
        "sampler": sampler, "scheduler": scheduler, "scale": scale,
        "upscale_model": upscale_model, "denoise": denoise,
        "left": left, "top": top, "right": right, "bottom": bottom,
        "feathering": feathering, "control_type": control_type,
        "control_weight": control_weight, "ip_weight": ip_weight,
        "method": method, "template_id": template_id,
    }
    try:
        threading.Thread(
            target=_t2i_edit_run_async, args=(task_id, body, timeout), daemon=True).start()
    except Exception as e:
        try:
            _update_image_task(task_id, status="failed",
                               error_message="后台执行线程启动失败: %s" % str(e)[:300])
        except Exception:
            pass
        raise ApiError("GEN_FAILED", "编辑任务后台启动失败：%s" % str(e)[:300])
    return ok({"task_id": task_id, "mode": mode})


@api.post("/t2i/reverse")
async def t2i_reverse(image: UploadFile = File(...),
                      language: str = Form("zh"),
                      detail: str = Form("standard"),
                      style_preset: str = Form("general"),
                      vision_model: str = Form(""),
                      text_model: str = Form("")):
    """提示词反推（two-stage 在线）· 流式 SSE。

    入参：image（参考图）+ language/detail/style_preset + vision_model/text_model（覆盖）。
    响应：text/event-stream，逐事件 yield（stage_start / delta / reasoning / stage_done /
    result / done / error）。前端用 fetch + ReadableStream 解析，驱动「运行窗口/思考流」。

    【不准降级·不准本地】vision_model/text_model 缺省时回退设置页在线模型，绝不使用本地 Ollama。
    阶段失败经生成器显式 yield error，不在本层吞异常（CLOSE-02）。
    """
    data = await image.read()
    params = {
        "language": language, "detail": detail, "style_preset": style_preset,
        "vision_model": (vision_model or "").strip(),
        "text_model": (text_model or "").strip(),
    }
    q: "queue.Queue" = queue.Queue()

    def _run():
        try:
            for ev in reverse_two_stage_stream(data, params):
                q.put(ev)
        except Exception as e:
            logger.exception("[reverse] stream failed")
            q.put({"type": "error", "stage": 0, "message": "反推异常：" + str(e)[:300]})
        finally:
            q.put(None)

    threading.Thread(target=_run, daemon=True).start()

    async def _gen():
        loop = asyncio.get_event_loop()
        while True:
            item = await loop.run_in_executor(None, q.get)
            if item is None:
                break
            yield "data: " + json.dumps(item, ensure_ascii=False) + "\n\n"

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no",
                 "Connection": "keep-alive"},
    )


@api.get("/t2i/reverse/models")
async def t2i_reverse_models():
    """提示词反推·可用模型列表（阶段1 视觉 + 阶段2 文本）。

    模型来源：阶段2 文本模型取「在线模型」创作账号（create.online.model），
    阶段1 视觉模型取视觉理解模型框（img.online.visionModel）；apiKey/baseUrl 优先
    create.online（与 chat_stream 同源）。**绝不返回图像生成模型**。
    """
    try:
        return ok(list_reverse_models())
    except Exception as e:
        logger.exception("[reverse] list models failed")
        raise ApiError("MODEL_LIST_FAIL", "获取反推模型列表失败：%s" % str(e)[:300])


@api.get("/t2i/reverse/history")
async def t2i_reverse_history(limit: int = 50, offset: int = 0):
    """反推历史列表（落库全量，按时间倒序）。"""
    return ok({"items": list_reverse_history(limit=limit, offset=offset)})


@api.get("/t2i/reverse/history/{rid}")
async def t2i_reverse_record(rid: str):
    """反推单条完整记录（draft vs final + 结构化字段 + 源图路径）。"""
    rec = get_reverse_record(rid)
    if not rec:
        raise ApiError("NOT_FOUND", "反推记录不存在")
    return ok(rec)


@api.delete("/t2i/reverse/history/{rid}")
async def t2i_reverse_delete(rid: str):
    """删除反推记录（含源图文件，幂等）。"""
    return ok({"deleted": delete_reverse_record(rid)})


# ======================================================================
# 文生图模板化（重建 /t2i/generate + 新增 /t2i/templates）
# 目标：打破「固定模型/固定流程」，文生图模型与流程由模板驱动；
# 模板库存于 settings 表 key=t2iTemplates（兼容「设置中的模板配置」），
# 并支持文生图页导入自定义 ComfyUI 工作流（mode=custom），达成最优且多风格出图。
# ======================================================================

# --- /t2i/generate：删除 .pyc 中的占位端点，以真实入队实现重新注册 ---
_T2I_GEN_PATH = "/t2i/generate"
_T2I_GEN_FULL = (getattr(api, "prefix", "") or "") + _T2I_GEN_PATH
for _i in range(len(api.routes) - 1, -1, -1):
    if getattr(api.routes[_i], "path", None) == _T2I_GEN_FULL:
        del api.routes[_i]


@api.post("/t2i/check-params")
async def t2i_check_params(req: Request):
    """文生图预检：检测左侧参数栏是否有参数未注入 ComfyUI 工作流。

    不入队、不生成，仅返回 issues 列表供前端弹窗确认（确认即继续生成，取消即取消）。
    仅对 custom 模板（带 workflow）有效；内置预设路径无模板 workflow，参数全部代码内
    硬编码注入 → 返回 issues=[]。
    """
    body = await req.json()
    prompt = (body.get("prompt") or "").strip()
    negative = body.get("negative") or ""
    width, height = _resolve_t2i_size(body)
    try:
        steps = int(body.get("steps") or 20)
    except (TypeError, ValueError):
        steps = 20
    try:
        cfg = float(body.get("cfg") or 7.0)
    except (TypeError, ValueError):
        cfg = 7.0
    seed = body.get("seed")
    try:
        seed = int(seed) if seed not in (None, "", "random") else -1
    except (TypeError, ValueError):
        seed = -1
    # 解析模板（与 t2i_generate 同样的解析路径，保证检测与生成一致）
    tpl = _resolve_t2i_template_from_body(body)
    wf = None
    # 任何携带 workflow 的模板（custom / 内联导入 等）都走通用校验；
    # basic/builtin 无 workflow → 参数由代码硬编码注入 → 不校验。
    if tpl:
        _w = tpl.get("workflow")
        if isinstance(_w, str):
            try:
                _w = json.loads(_w)
            except Exception:
                _w = None
        if isinstance(_w, dict) and _w:
            wf = _w
    issues = []
    if wf is not None:
        try:
            issues = _check_param_injection(wf, {
                "prompt": prompt, "negative": negative,
                "width": width, "height": height,
                "steps": steps, "cfg": cfg,
                "seed": seed,
            })
        except Exception as e:
            logger.warning("[t2i_check_params] 校验异常（不阻断生成）: %s" % e)
    return ok({"issues": issues, "ok": not issues})


@api.post(_T2I_GEN_PATH)
async def t2i_generate(req: Request):
    """文生图：入队 image_tasks（worker 消费 → txt2img_generate → ComfyUI），支持模板驱动。"""
    body = await req.json()
    prompt = (body.get("prompt") or "").strip()
    if not prompt:
        return ok(None, message="提示词不能为空")
    negative = body.get("negative") or ""
    width, height = _resolve_t2i_size(body)
    steps = int(body.get("steps") or 20)
    cfg = float(body.get("cfg") or 7.0)
    count = int(body.get("count") or 4)
    seed = body.get("seed")
    seed = int(seed) if seed not in (None, "", "random") else -1
    enhance = bool(body.get("enhance", True))
    orchestrator = body.get("orchestrator") or "ollama"
    style = body.get("style") or "写实"
    polish = bool(body.get("polish", False))

    tpl = _resolve_t2i_template_from_body(body)
    if tpl:
        # 模板尺寸/步数作为缺省：仅当前端未显式指定时才采用，保证用户手动调整优先。
        # 前端显式指定尺寸有三种形态（_resolve_t2i_size 均能正确解析）：
        #   1) width + height
        #   2) resolution = "WxH"
        #   3) resolution = 长边数字 + ratio = 比例   ← 本地文生图实际走的形态
        # 旧实现只认前两种，漏掉第 3 种 → 用户选的分辨率/比例被模板默认尺寸(1024x576)覆盖。
        bw, bh, res = body.get("width"), body.get("height"), body.get("resolution") or ""
        ratio = body.get("ratio") or ""
        explicit_size = (
            bool(bw and bh and int(bw) > 0 and int(bh) > 0)
            or bool(re.match(r"\d+\s*[xX]\s*\d+", str(res)))
            or (bool(str(res).strip()) and bool(str(ratio).strip()))
        )
        if not explicit_size:
            width = int(tpl.get("width") or width)
            height = int(tpl.get("height") or height)
        if int(body.get("steps") or 0) <= 0:
            steps = int(tpl.get("steps") or steps)
        # cfg 与 steps 对齐：前端未显式指定（未传或传 0）时采用模板值。
        # 自定义工作流（如 Z-Image 蒸馏模型 cfg=1）不能套用前端默认 7.0，否则采样发散/卡死。
        if float(body.get("cfg") or 0) <= 0:
            cfg = float(tpl.get("cfg") or cfg)

    task_id = uid()
    params = json.dumps({
        "width": width, "height": height, "steps": steps, "cfg": cfg,
        "count": count, "seed": seed, "enhance": enhance,
        "orchestrator": orchestrator, "style": style,
        "template": tpl, "polish": polish,
        "res_selector": body.get("res_selector") or None,
        # 用户在页面选择的长边/比例原样留存：历史预览与「一键复用提示词」
        # 需要还原当时所选的分辨率与比例（否则复用后尺寸会跳回默认值）
        "resolution": body.get("resolution") or "",
        "ratio": (body.get("ratio") or "").replace("：", ":"),
    }, ensure_ascii=False)
    body = await req.json()
    prompt = (body.get("prompt") or "").strip()
    if not prompt:
        return ok(None, message="提示词不能为空")
    negative = body.get("negative") or ""
    width, height = _resolve_t2i_size(body)
    steps = int(body.get("steps") or 20)
    cfg = float(body.get("cfg") or 7.0)
    count = int(body.get("count") or 4)
    seed = body.get("seed")
    seed = int(seed) if seed not in (None, "", "random") else -1
    enhance = bool(body.get("enhance", True))
    orchestrator = body.get("orchestrator") or "ollama"
    style = body.get("style") or "写实"
    polish = bool(body.get("polish", False))

    tpl = _resolve_t2i_template_from_body(body)
    if tpl:
        # 模板尺寸/步数作为缺省：仅当前端未显式指定时才采用，保证用户手动调整优先。
        # 前端显式指定尺寸有三种形态（_resolve_t2i_size 均能正确解析）：
        #   1) width + height
        #   2) resolution = "WxH"
        #   3) resolution = 长边数字 + ratio = 比例   ← 本地文生图实际走的形态
        # 旧实现只认前两种，漏掉第 3 种 → 用户选的分辨率/比例被模板默认尺寸(1024x576)覆盖。
        bw, bh, res = body.get("width"), body.get("height"), body.get("resolution") or ""
        ratio = body.get("ratio") or ""
        explicit_size = (
            bool(bw and bh and int(bw) > 0 and int(bh) > 0)
            or bool(re.match(r"\d+\s*[xX]\s*\d+", str(res)))
            or (bool(str(res).strip()) and bool(str(ratio).strip()))
        )
        if not explicit_size:
            width = int(tpl.get("width") or width)
            height = int(tpl.get("height") or height)
        if int(body.get("steps") or 0) <= 0:
            steps = int(tpl.get("steps") or steps)
        # cfg 与 steps 对齐：前端未显式指定（未传或传 0）时采用模板值。
        # 自定义工作流（如 Z-Image 蒸馏模型 cfg=1）不能套用前端默认 7.0，否则采样发散/卡死。
        if float(body.get("cfg") or 0) <= 0:
            cfg = float(tpl.get("cfg") or cfg)

    task_id = uid()
    params = json.dumps({
        "width": width, "height": height, "steps": steps, "cfg": cfg,
        "count": count, "seed": seed, "enhance": enhance,
        "orchestrator": orchestrator, "style": style,
        "template": tpl, "polish": polish,
        "res_selector": body.get("res_selector") or None,
        # 用户在页面选择的长边/比例原样留存：历史预览与「一键复用提示词」
        # 需要还原当时所选的分辨率与比例（否则复用后尺寸会跳回默认值）
        "resolution": body.get("resolution") or "",
        "ratio": (body.get("ratio") or "").replace("：", ":"),
    }, ensure_ascii=False)

    # 资源独占保证：生图前先取消/停止任何进行中或排队中的旧文生图任务，
    # 并中断 ComfyUI 当前执行 + 卸载模型，确保「只执行当前任务」，后台不存在新旧任务并发。
    conn = get_conn()
    try:
        conn.execute(
            "UPDATE image_tasks SET status='cancelled', error_message='已被新任务取代' "
            "WHERE status IN ('queued','running','processing') AND task_id<>?",
            (task_id,))
        conn.commit()
    finally:
        conn.close()
    try:
        _stop_comfy_execution()
    except Exception:
        pass

    now = int(time.time())
    conn = get_conn()
    conn.execute(
        "INSERT INTO image_tasks(task_id, prompt, negative_prompt, params, source, status, type, created_at, next_attempt_at) "
        "VALUES(?,?,?,?,'local','queued','t2i_local',?,?)",
        (task_id, prompt, negative, params, now, now))
    conn.commit()
    conn.close()
    return ok({"task_id": task_id})


@api.post("/t2i/tasks/{task_id}/stop")
async def t2i_task_stop(task_id: str):
    """停止文生图任务：中断 ComfyUI 当前执行并卸载模型（释放显存/内存），避免硬件资源被后台无限占用。

    同时把任务标记为 cancelled，worker 在取消检查点会终止当前任务。
    """
    conn = get_conn()
    try:
        conn.execute(
            "UPDATE image_tasks SET status='cancelled', error_message='用户手动停止并卸载模型' "
            "WHERE task_id=? AND status IN ('queued','running','processing','pending')",
            (task_id,))
        conn.commit()
    finally:
        conn.close()
    # 中断执行 + 卸载模型：从显存和内存中卸载，释放硬件资源
    try:
        _stop_comfy_execution()
    except Exception:
        pass
    return ok({"task_id": task_id, "stopped": True})


# --- 覆盖 routers_compiled 的 /t2i/tasks/{task_id}/cancel：取消同样必须释放硬件资源 ---
# 编译基线实现只把 image_tasks.status 置为 cancelled，既不中断 ComfyUI 也不卸载模型；
# 而前端文生图「暂停」按钮正是调本端点（src/api.js t2iCancel → useT2i.js cancelGenerate），
# 于是出现「点了暂停，后台采样照跑、显存/内存不释放，电脑依旧卡」的体感缺陷。
# 这里与 /stop 端点对齐：取消时同样 interrupt + free_memory，把模型从显存/内存卸载。
_T2I_CANCEL_PATH = "/t2i/tasks/{task_id}/cancel"
_T2I_CANCEL_FULL = (getattr(api, "prefix", "") or "") + _T2I_CANCEL_PATH
for _i in range(len(api.routes) - 1, -1, -1):
    if getattr(api.routes[_i], "path", None) == _T2I_CANCEL_FULL:
        del api.routes[_i]


@api.post(_T2I_CANCEL_PATH)
async def t2i_task_cancel(task_id: str):
    """取消/暂停文生图任务：标记 cancelled + 中断 ComfyUI 执行并卸载模型（释放显存/内存）。

    与 POST /t2i/tasks/{task_id}/stop 行为一致（前端「暂停」按钮走本端点），
    保证用户点暂停后后台不再占用 GPU/显存。卸载为尽力而为，异常不影响返回。
    """
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT status FROM image_tasks WHERE task_id=?", (task_id,))
        if row is None:
            raise ApiError("NOT_FOUND", "任务不存在")
        status = row.get("status") or ""
        if status in ("succeeded", "failed", "cancelled"):
            return ok({"task_id": task_id, "status": status,
                       "cancelled": False, "message": "任务已结束，无需取消"})
        conn.execute(
            "UPDATE image_tasks SET status='cancelled', error_message='用户手动取消', finished_at=? "
            "WHERE task_id=?", (int(time.time()), task_id))
        conn.commit()
    finally:
        conn.close()
    # 中断执行 + 卸载模型：与 /stop 对齐，点暂停即释放显存/内存
    try:
        _stop_comfy_execution()
    except Exception:
        pass
    return ok({"task_id": task_id, "status": "cancelled", "cancelled": True,
               "message": "已取消并卸载模型"})


# --- 文生图历史：删除（软删进回收站）/ 批量删除 / 恢复 / 彻底删除 / 导出 ---
def _image_name_from_url(url):
    """从 /file?name=xxx 提取文件名。"""
    if not url:
        return None
    if "name=" in url:
        return url.split("name=")[-1].split("&")[0]
    return os.path.basename(url)


def _find_image_path(name):
    """在 manju outputs / server outputs / references 目录查找图片文件。

    2026-09-06 修复：导入的 ComfyUI 自定义工作流（i2i 高清放大等）结果图会落到
    ComfyUI 自带的 <root>/output 目录（不在本应用 outputs/），文件名也常含
    ComfyUI 占位符字面量（如 perfect%date:yyyyMMddhhmmss%_..._.png）——
    仅查 manju 自家 3 个目录会导致「打开文件路径」返回 404 误报图片丢失。
    现增加 ComfyUI output 候选（用 comfy_env.get_comfy_output_dir()，
    lazy import 防启动顺序问题）。

    注意：传入的 name 必须只是文件名（basename 已剥），绝不允许绝对路径或
    相对路径含 ..，否则可被目录穿越攻击读取服务器任意文件。
    """
    if not name:
        return None
    safe = os.path.basename(name)
    candidates = [
        os.path.join(OUTPUTS, safe),
        os.path.join(_SERVER_DIR, "outputs", safe),
        os.path.join(_SERVER_DIR, "outputs", "references", safe),
    ]
    # 追加 ComfyUI 输出目录（用于导入的自定义工作流产物）。
    # comfy_env 未配置 MANJU_COMFY_ROOT / settings.comfy.root 时 get_comfy_output_dir 会抛，
    # 这里 try/except 静默跳过——保持向后兼容（找不到时仍返回 None 让上层报 NOT_FOUND）。
    try:
        from comfy_env import get_comfy_output_dir
        comfy_out = get_comfy_output_dir()
        if comfy_out and os.path.isdir(comfy_out):
            candidates.append(os.path.join(comfy_out, safe))
    except Exception:
        pass
    for p in candidates:
        if os.path.isfile(p):
            return p
    return None


def _enrich_local_path(result):
    """给 result.images 补 local_path / size_bytes / mtime：从 /file?name= 推导真实绝对路径
    （覆盖 outputs/server-outputs），并读取文件字节大小与修改时间。

    用途：历史与预览弹窗要展示「文件大小 / 文件日期 / 本地路径」。这些是文件系统的
    实时事实，不入 DB（图片可能被压缩/替换），无需迁移 DB —— 已存任务即时生效。
    幂等：已有 local_path 的图不再改路径，但仍会刷新 size_bytes/mtime。
    """
    if not isinstance(result, dict):
        return result
    imgs = result.get("images")
    if not isinstance(imgs, list):
        return result
    for im in imgs:
        if not isinstance(im, dict):
            continue
        p = im.get("local_path")
        if not p:
            url = im.get("url") or ""
            if "name=" not in url:
                continue
            nm = url.split("name=")[-1].split("&")[0]
            p = _find_image_path(nm)
            if p:
                im["local_path"] = p
        if not p:
            continue
        try:
            st = os.stat(p)
            im["size_bytes"] = st.st_size
            im["mtime"] = int(st.st_mtime)
        except Exception:
            pass
    return result


def _fetch_remote_image(url, default_name="image.png"):
    """下载远程图片（在线生成结果）用于导出/打包，保证与本地任务体验一致。"""
    if not url or not (url.startswith("http://") or url.startswith("https://")):
        return None
    try:
        r = requests.get(url, timeout=30)
        if r.status_code == 200 and r.content:
            name = default_name or "image.png"
            if "." not in os.path.basename(name):
                name += ".png"
            return r.content, name
    except Exception:
        pass
    return None


def _persist_online_images(images, task_id):
    """把在线生图返回的公网 http(s) url 下载到 server/outputs/，url 改为 /file?name=...
    使历史图片永久可加载（火山 TOS 预签名 URL 24h 后过期）。下载失败保留原 url。
    """
    if not images:
        return images
    try:
        out_dir = os.path.join(_SERVER_DIR, "outputs")
        os.makedirs(out_dir, exist_ok=True)
    except Exception as e:
        logger.warning("[ONLINE_PERSIST] mkdir failed dir=%s err=%s" % (out_dir, e))
        return images
    for i, img in enumerate(images):
        if not isinstance(img, dict):
            continue
        url = img.get("url") or ""
        if not (url.startswith("http://") or url.startswith("https://")):
            continue
        ext = ".jpg"
        try:
            from urllib.parse import urlparse
            p = urlparse(url).path
            if "." in p:
                e = "." + p.rsplit(".", 1)[-1].split("?")[0].split("&")[0].lower()
                if e in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
                    ext = e
        except Exception:
            pass
        name = "online_%s_%d%s" % (task_id, i, ext)
        if _find_image_path(name):
            img["url"] = "/file?name=%s" % name
            img["local_path"] = os.path.join(out_dir, name)
            continue
        r = _fetch_remote_image(url, default_name=name)
        if not r:
            logger.warning("[ONLINE_PERSIST] download failed task_id=%s idx=%d url=%s" % (task_id, i, url[:120]))
            continue
        content, _ = r
        try:
            with open(os.path.join(out_dir, name), "wb") as f:
                f.write(content)
            img["url"] = "/file?name=%s" % name
            img["local_path"] = os.path.join(out_dir, name)
            logger.info("[ONLINE_PERSIST] ok task_id=%s idx=%d name=%s bytes=%d local_path=%s" % (task_id, i, name, len(content), img["local_path"]))
        except Exception as e:
            logger.warning("[ONLINE_PERSIST] write failed task_id=%s name=%s err=%s" % (task_id, name, e))
    return images


@api.delete("/t2i/tasks/{task_id}")
async def t2i_task_delete(task_id: str, permanent: int = 0):
    """软删除文生图任务（进回收站）；permanent=1 时彻底删除（含图片文件）。"""
    conn = get_conn()
    try:
        if permanent:
            row = fetch_one(conn, "SELECT result FROM image_tasks WHERE task_id=?", (task_id,))
            if row and row.get("result"):
                try:
                    res = json.loads(row["result"])
                    for im in (res.get("images") or []):
                        p = _find_image_path(_image_name_from_url(im.get("url")))
                        if p:
                            try:
                                os.remove(p)
                            except Exception:
                                pass
                except Exception:
                    pass
            conn.execute("DELETE FROM image_tasks WHERE task_id=?", (task_id,))
        else:
            conn.execute("UPDATE image_tasks SET deleted_at=? WHERE task_id=?",
                         (int(time.time()), task_id))
        conn.commit()
        return ok({"task_id": task_id, "deleted": True, "permanent": bool(permanent)})
    finally:
        conn.close()


@api.post("/t2i/tasks/batch-delete")
async def t2i_tasks_batch_delete(req: Request):
    """批量软删除（进回收站）。body: {task_ids: [...]}"""
    b = await _body(req)
    ids = [str(x) for x in (b.get("task_ids") or []) if x]
    if not ids:
        return ok(None, message="缺少 task_ids")
    conn = get_conn()
    try:
        marks = ",".join("?" for _ in ids)
        conn.execute("UPDATE image_tasks SET deleted_at=? WHERE task_id IN (%s)" % marks,
                     (int(time.time()), *ids))
        conn.commit()
        return ok({"deleted": len(ids)})
    finally:
        conn.close()


@api.post("/t2i/tasks/{task_id}/restore")
async def t2i_task_restore(task_id: str):
    """从回收站恢复（清空 deleted_at）。"""
    conn = get_conn()
    try:
        conn.execute("UPDATE image_tasks SET deleted_at=NULL WHERE task_id=?", (task_id,))
        conn.commit()
        return ok({"task_id": task_id, "restored": True})
    finally:
        conn.close()


@api.get("/t2i/tasks/{task_id}/export")
async def t2i_task_export(task_id: str):
    """导出任务图片：单张直接下载，多张打包 zip。"""
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT result FROM image_tasks WHERE task_id=?", (task_id,))
        if not row:
            raise ApiError("NOT_FOUND", "任务不存在")
        res = json.loads(row.get("result") or "{}")
        data_list = []  # (bytes, filename)
        for im in (res.get("images") or []):
            url = im.get("url")
            p = _find_image_path(_image_name_from_url(url)) if url else None
            if p and os.path.isfile(p):
                with open(p, "rb") as f:
                    data_list.append((f.read(), os.path.basename(p)))
            else:
                remote = _fetch_remote_image(url, os.path.basename(_image_name_from_url(url) or "image.png"))
                if remote:
                    data_list.append(remote)
        if not data_list:
            raise ApiError("NO_FILE", "无可导出的图片文件")
        if len(data_list) == 1:
            name = data_list[0][1]
            mt = "image/png"
            low = name.lower()
            if low.endswith((".jpg", ".jpeg")):
                mt = "image/jpeg"
            elif low.endswith(".webp"):
                mt = "image/webp"
            elif low.endswith(".gif"):
                mt = "image/gif"
            return StreamingResponse(io.BytesIO(data_list[0][0]), media_type=mt,
                                     headers={"Content-Disposition":
                                              "attachment; filename=%s" % name})
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for data, name in data_list:
                zf.writestr(name, data)
        buf.seek(0)
        return StreamingResponse(buf, media_type="application/zip",
                                 headers={"Content-Disposition":
                                          "attachment; filename=t2i_%s.zip" % task_id[:8]})
    finally:
        conn.close()


# --- /t2i/templates：模板库增删改查（设置中的模板配置 / 页面导入自定义配置）---
@api.get("/t2i/templates")
async def t2i_templates_list(scene: str = None):
    """列出文生图模板（内置多风格预设 + 用户自定义/导入）。

    可选 ?scene=t2i|i2i 过滤：
      - scene=i2i：仅返回含 LoadImage 节点的工作流（图生图页面下拉用）
      - scene=t2i：仅返回不含 LoadImage 节点的工作流（文生图页面下拉用）
      - 不传 / 其他值：返回全部（向后兼容旧调用方）
    """
    templates = _list_t2i_templates()
    if scene in ("t2i", "i2i"):
        templates = [t for t in templates if (t.get("scene") == scene)]
    return ok({"templates": templates})


@api.post("/t2i/templates")
async def t2i_templates_create(req: Request):
    """新增文生图模板（含导入自定义 ComfyUI 工作流，mode=custom）。"""
    body = await req.json()
    tpl = _normalize_t2i_template(body)
    # 标记工作流是否含 ResolutionSelector 节点（文生图页据此切换分辨率控件）
    try:
        _wf = tpl.get("workflow")
        if isinstance(_wf, str):
            _wf = json.loads(_wf)
        _has_rs = False
        if isinstance(_wf, dict):
            if isinstance(_wf.get("nodes"), list):
                _has_rs = any((n.get("type") == "ResolutionSelector") for n in _wf["nodes"])
            else:
                _has_rs = any((n.get("class_type") == "ResolutionSelector") for n in _wf.values())
        tpl["has_resolution_selector"] = _has_rs
    except Exception:
        pass
    if tpl.get("mode") == "custom" and not tpl.get("workflow"):
        return ok(None, message="自定义工作流模板必须提供 workflow（ComfyUI API JSON）")
    conn = get_conn()
    try:
        lst = get_setting(conn, "t2iTemplates") or []
        # 避免 id 重复
        lst = [t for t in lst if t.get("id") != tpl["id"]]
        lst.append(tpl)
        set_setting(conn, "t2iTemplates", lst)
    finally:
        conn.close()
    return ok({"template": tpl})


@api.put("/t2i/templates")
async def t2i_templates_update(req: Request):
    """更新文生图模板（按 id 全量覆盖）。"""
    body = await req.json()
    tid = body.get("id")
    if not tid:
        return ok(None, message="缺少 id")
    tpl = _normalize_t2i_template(body)
    # 标记工作流是否含 ResolutionSelector 节点（文生图页据此切换分辨率控件）
    try:
        _wf = tpl.get("workflow")
        if isinstance(_wf, str):
            _wf = json.loads(_wf)
        _has_rs = False
        if isinstance(_wf, dict):
            if isinstance(_wf.get("nodes"), list):
                _has_rs = any((n.get("type") == "ResolutionSelector") for n in _wf["nodes"])
            else:
                _has_rs = any((n.get("class_type") == "ResolutionSelector") for n in _wf.values())
        tpl["has_resolution_selector"] = _has_rs
    except Exception:
        pass
    conn = get_conn()
    try:
        lst = get_setting(conn, "t2iTemplates") or []
        found = False
        for i, t in enumerate(lst):
            if t.get("id") == tid:
                lst[i] = tpl
                found = True
                break
        if not found:
            return ok(None, message="模板不存在：%s" % tid)
        set_setting(conn, "t2iTemplates", lst)
    finally:
        conn.close()
    return ok({"template": tpl})


@api.delete("/t2i/templates")
async def t2i_templates_delete(req: Request):
    """删除文生图模板（按 id）。"""
    try:
        body = await req.json()
        tid = body.get("id")
    except Exception:
        tid = None
    if not tid:
        tid = req.query_params.get("id")
    if not tid:
        return ok(None, message="缺少 id")
    conn = get_conn()
    try:
        lst = get_setting(conn, "t2iTemplates") or []
        new_lst = [t for t in lst if t.get("id") != tid]
        set_setting(conn, "t2iTemplates", new_lst)
    finally:
        conn.close()
    return ok({"deleted": tid})


# --- 图生图源图持久化（增量端点，不改动 routers_compiled 中的 /t2i/edit 逻辑）---
# 把编辑时的源图落盘到 OUTPUTS，并写入任务 params/result 的 source_url，
# 使「历史记录」也能做原图对比（前端预览弹窗需要 source_url）。
@api.post("/t2i/edit-source/{task_id}")
async def t2i_edit_source(task_id: str, image: UploadFile = File(...)):
    ext = ".png"
    if image.filename and "." in image.filename:
        e = image.filename.rsplit(".", 1)[-1].lower()
        if e in ("png", "jpg", "jpeg", "webp", "gif", "bmp"):
            ext = "." + e
    name = "src_%s%s" % (task_id, ext)
    dst = os.path.join(OUTPUTS, name)
    try:
        data = await image.read()
        with open(dst, "wb") as f:
            f.write(data)
    except Exception as e:
        raise ApiError("GEN_FAILED", "源图保存失败：%s" % str(e)[:200])
    url = "/file?name=" + name
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT params, result FROM image_tasks WHERE task_id=?", (task_id,))
        if not row:
            raise ApiError("NOT_FOUND", "编辑任务不存在：%s" % task_id)
        params = {}
        try:
            params = json.loads(row.get("params") or "{}")
        except Exception:
            params = {}
        params["source_url"] = url
        result = {}
        try:
            result = json.loads(row.get("result") or "{}")
        except Exception:
            result = {}
        result["source_url"] = url
        conn.execute(
            "UPDATE image_tasks SET params=?, result=? WHERE task_id=?",
            (json.dumps(params, ensure_ascii=False), json.dumps(result, ensure_ascii=False), task_id),
        )
        conn.commit()
    finally:
        conn.close()
    return ok({"source_url": url})


# ======================================================================
# P1 M3/M5 权重前置诚实探测：GET /consistency/readiness
# 返回四杠杆所需权重（ipadapter / clip_vision / controlnet / insightface）就绪状态；
# 缺失时列出缺失项 + 错误明细，供设置页红色"缺失"提示与生成时诚实报错。
# ======================================================================

@api.get("/consistency/readiness")
async def consistency_readiness_endpoint():
    """探测 Lock-Then-Animate 四杠杆所需权重是否就绪（诚实，绝不假装可用）。"""
    from capabilities.consistency import ConsistencyCapability
    cap = ConsistencyCapability()
    try:
        readiness = cap.probe_readiness()
    except Exception as e:
        raise ApiError("READINESS_PROBE_FAILED", str(e))
    return ok(readiness)


@api.get("/video/readiness")
async def video_readiness_endpoint():
    """视频生成前置就绪闸门（无创性：不改动现有 /generate 端点，仅前置探测）。

    前端在调用 generateSegment / regenerateSegment / synthesizeProject 之前先读此接口；
    不可行（feasible=False）时诚实提示原因，避免用户等待 30 分钟后才 OOM 失败。
    返回 { feasible, reason, device }。
    """
    from capabilities.device import detect_device
    d = detect_device()
    return ok({
        "feasible": d["capabilities"]["video_generation"],
        "reason": d["video_gen_reason"],
        "device": {
            "cuda_available": d["cuda_available"],
            "gpu_name": d["gpu_name"],
            "vram_total_mb": d["vram_total_mb"],
            "vram_total_gb": d["vram_total_gb"],
        },
        "recommendation": d["recommendation"],
    })


# ======================================================================
# DirectorOrb v2（悬浮球化身）路由挂载
# ----------------------------------------------------------------------
# 设计（方案 §二）：悬浮球 = 导演 Agent 的前台人格化化身，只聚合既有数据，
# 不新增独立检测。全部接口挂在既有 api（prefix=/api/v1）下，受
# module_flags.director_orb_v2 灰度开关保护（默认关闭）。
# ======================================================================
from orb.routes import register_orb_routes  # noqa: E402
register_orb_routes(api)


# ======================================================================
# LoRA 训练模块端点（手册 §8 / 设计思路 §8）
# ----------------------------------------------------------------------
# 信封 {code,data,message,request_id,timestamp}；列表 {items,pagination}。
# 引擎缺失 / 打标缺失 / ComfyUI 离线均诚实抛错（ApiError），禁止静默失败（手册 §3.1/§11.4）。
# ======================================================================
from typing import List  # noqa: E402
from lora import (  # noqa: E402
    engine as _lora_engine, dataset as _lora_dataset,
    register as _lora_register, task_runner as _lora_runner,
    preset as _lora_preset, captioner as _lora_captioner,
)
from lora.engine import FeatureUnavailable as _LoraFeatureUnavailable  # noqa: E402


@api.get("/lora/presets")
async def lora_presets():
    """前端初始化：预设清单 + 训练引擎可用性（引擎缺失时前端据此提示安装）。"""
    return ok({"presets": _lora_preset.list_presets(), "engine": _lora_engine.detect_engine()})


@api.post("/lora/train")
async def lora_create_train(request: Request):
    """创建训练任务（手册 §5.1 / §8）。

    入参：name, lora_type(character|style), base_model, trigger_word,
          dataset_dir(或 asset_id), preset, project_id(可选), seed(可选)。
    角色 LoRA 必须提供 trigger_word；数据集不足显式报错（不静默放行）。
    """
    body = await request.json()
    name = (body.get("name") or "").strip()
    lora_type = body.get("lora_type")
    if lora_type not in ("character", "style"):
        raise ApiError("INVALID_PARAMS", "lora_type 必须为 character 或 style")
    if not name:
        raise ApiError("MISSING_FIELD", "缺少 name")
    trigger_word = (body.get("trigger_word") or "").strip()
    if lora_type == "character" and not trigger_word:
        raise ApiError("MISSING_FIELD", "角色 LoRA 必须提供 trigger_word（LoRA 激活开关）")
    preset_key = body.get("preset") or _lora_preset.DEFAULT_PRESET
    asset_id = body.get("asset_id")
    dataset_dir = body.get("dataset_dir")

    if asset_id:
        dataset_dir = _lora_dataset.new_dataset_dir()
        try:
            _lora_dataset.import_from_assets(asset_id, dataset_dir)
        except Exception as e:
            raise ApiError("INVALID_PARAMS", "从资产库导入参考图失败：%s" % str(e)[:160])
    if not dataset_dir or not os.path.isdir(dataset_dir):
        raise ApiError("MISSING_FIELD", "缺少 dataset_dir（或 asset_id 导入失败）")
    vd = _lora_dataset.validate_dataset(dataset_dir, lora_type)
    if not vd["ok"]:
        raise ApiError("INVALID_PARAMS", vd["message"])

    trace_id = uid()
    task = {
        "id": uid(), "project_id": body.get("project_id"),
        "name": name, "lora_type": lora_type,
        "base_model": body.get("base_model") or "",
        "trigger_word": trigger_word, "dataset_dir": dataset_dir,
        "caption_status": "none",
        "params": json.dumps({"preset": preset_key, "seed": body.get("seed", 42)}),
        "status": "queued", "progress": 0, "current_step": 0, "total_steps": 0,
        "loss_log": "[]", "associated_asset_id": asset_id, "trace_id": trace_id,
    }
    conn = get_conn()
    try:
        insert_row(conn, "lora_train_tasks", task)
        conn.commit()
    finally:
        conn.close()
    # 诚实告知引擎可用性（缺失时任务仍入队，由 Worker 执行时显式失败并提示安装路径）
    eng = _lora_engine.detect_engine()
    return ok({"task": task, "engine": eng})


@api.get("/lora/train")
async def lora_list_train(page: int = 1, size: int = 20):
    conn = get_conn()
    try:
        total = count_rows(conn, "lora_train_tasks")
        rows = list_rows(conn, "lora_train_tasks", order_by="created_at DESC",
                         limit=size, offset=(page - 1) * size)
    finally:
        conn.close()
    return ok(paginate([dict(r) for r in rows], total, page, size))


@api.get("/lora/train/{task_id}")
async def lora_get_train(task_id: str):
    conn = get_conn()
    try:
        row = get_by_id(conn, "lora_train_tasks", task_id)
    finally:
        conn.close()
    if not row:
        raise ApiError("NOT_FOUND", "训练任务不存在")
    return ok(dict(row))


@api.post("/lora/train/{task_id}/cancel")
async def lora_cancel_train(task_id: str):
    _lora_runner.cancel_training(task_id)
    return ok({"task_id": task_id, "status": "cancelled"})


@api.post("/lora/caption")
async def lora_caption(request: Request):
    """对数据集自动打标（手册 §4.2 / §8）。引擎/打标脚本缺失诚实报错。"""
    body = await request.json()
    dataset_dir = body.get("dataset_dir")
    lora_type = body.get("lora_type")
    trigger_word = body.get("trigger_word") or ""
    if not dataset_dir:
        raise ApiError("MISSING_FIELD", "缺少 dataset_dir")
    if lora_type not in ("character", "style"):
        raise ApiError("INVALID_PARAMS", "lora_type 必须为 character 或 style")
    try:
        res = _lora_captioner.caption_dataset(dataset_dir, lora_type, trigger_word)
    except _LoraFeatureUnavailable as e:
        raise ApiError("AI_PROVIDER_TIMEOUT", e.reason)
    return ok(res)


@api.post("/lora/dataset/upload")
async def lora_upload_dataset(files: List[UploadFile] = File(...), lora_type: str = Form("style")):
    """上传图片构建数据集（手册 §4.1）。校验格式 + 数量，返回 dataset_dir 与校验结果。"""
    if lora_type not in ("character", "style"):
        raise ApiError("INVALID_PARAMS", "lora_type 必须为 character 或 style")
    ds = _lora_dataset.new_dataset_dir()
    saved = [(f.filename, await f.read()) for f in files]
    try:
        res = _lora_dataset.upload_dataset(saved, ds)
    except ValueError as e:
        raise ApiError("INVALID_PARAMS", str(e))
    vd = _lora_dataset.validate_dataset(ds, lora_type)
    return ok({"dataset_dir": ds, "count": res["count"],
               "rejected": res.get("rejected", []), "validation": vd})


@api.get("/lora/models")
async def lora_list_models(page: int = 1, size: int = 50):
    conn = get_conn()
    try:
        total = count_rows(conn, "lora_models")
        rows = list_rows(conn, "lora_models", order_by="created_at DESC",
                         limit=size, offset=(page - 1) * size)
    finally:
        conn.close()
    return ok(paginate([dict(r) for r in rows], total, page, size))


@api.post("/lora/models/{model_id}/register")
async def lora_register_model(model_id: str):
    """手动（重）注册训练 LoRA 到 catalog（手册 §8）。"""
    try:
        row = _lora_register.manual_register(model_id)
    except ValueError as e:
        raise ApiError("NOT_FOUND", str(e))
    return ok(dict(row))


@api.post("/lora/models/{model_id}/enable")
async def lora_enable_model(model_id: str):
    _lora_register.set_model_status(model_id, "active")
    return ok({"model_id": model_id, "status": "active"})


@api.post("/lora/models/{model_id}/disable")
async def lora_disable_model(model_id: str):
    _lora_register.set_model_status(model_id, "disabled")
    return ok({"model_id": model_id, "status": "disabled"})


@api.delete("/lora/models/{model_id}")
async def lora_delete_model(model_id: str):
    try:
        _lora_register.delete_model(model_id)
    except ValueError as e:
        raise ApiError("NOT_FOUND", str(e))
    return ok({"model_id": model_id, "deleted": True})


@api.post("/lora/models/{model_id}/validate")
async def lora_validate_model(model_id: str):
    """生成「有 LoRA vs 无 LoRA」验证对比图（手册 §9）。依赖本地 ComfyUI + LoRA 可被加载。"""
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM lora_models WHERE id=?", (model_id,)).fetchone()
    finally:
        conn.close()
    if not row:
        raise ApiError("NOT_FOUND", "LoRA 模型不存在")
    try:
        urls = _lora_runner.generate_validation_pair(dict(row))
    except _LoraFeatureUnavailable as e:
        raise ApiError("AI_PROVIDER_TIMEOUT", e.reason)
    except Exception as e:
        raise ApiError("INTERNAL_ERROR", "验证生成失败：%s" % str(e)[:200])
    return ok(urls)


# ======================================================================
# P3 M1 Skills 技能库（编排层可插拔）
# ----------------------------------------------------------------------
# 衔接（手册 §0.3）：技能执行 = fill_template → 组装 P0 M4 ProductionIntent
#                   → 调 P0 M3 translator.translate（真调，非返回固定文本）。
# 红线（§5）：禁空壳、禁 intent_template 不符 ProductionIntent 结构、禁 hash() 生成 ID。
# ======================================================================
from skills import (  # noqa: E402
    load_skills as _sk_load_skills,
    get_skill as _sk_get_skill,
    fill_template as _sk_fill_template,
    run_skill as _sk_run_skill,
    create_skill as _sk_create_skill,
    update_skill as _sk_update_skill,
    delete_skill as _sk_delete_skill,
)


@api.get("/skills")
async def list_skills_endpoint(req: Request):
    """列出技能库：内置技能（builtin/*.json）+ 我的技能（skills 表）。"""
    skills = _sk_load_skills(SINGLE_USER_ID)
    return ok({"skills": skills})


@api.post("/skills")
async def create_skill_endpoint(req: Request):
    """保存自定义技能。入参：name, intent_template(dict, 须符合 ProductionIntent 结构), params(可选)。"""
    b = await _body(req)
    name = str(b.get("name") or "").strip()
    intent_template = b.get("intent_template")
    if not name or not isinstance(intent_template, dict):
        raise ApiError("INVALID_PARAMS", "name 与 intent_template(dict) 必填")
    if not intent_template.get("task_type"):
        raise ApiError("INVALID_PARAMS", "intent_template.task_type 必填")
    sid = _sk_create_skill(name, intent_template, b.get("params") or {}, SINGLE_USER_ID)
    return ok({"skill_id": sid})


@api.get("/skills/{skill_id}")
async def get_skill_endpoint(skill_id: str):
    s = _sk_get_skill(skill_id)
    if not s:
        raise ApiError("SKILL_NOT_FOUND", "技能不存在: %s" % skill_id)
    return ok({"skill": s})


@api.put("/skills/{skill_id}")
async def update_skill_endpoint(skill_id: str, req: Request):
    b = await _body(req)
    ok_ = _sk_update_skill(
        skill_id,
        name=b.get("name"),
        intent_template=b.get("intent_template"),
        params=b.get("params"),
    )
    if not ok_:
        raise ApiError("SKILL_NOT_FOUND", "技能不存在: %s" % skill_id)
    return ok({"updated": True})


@api.delete("/skills/{skill_id}")
async def delete_skill_endpoint(skill_id: str):
    ok_ = _sk_delete_skill(skill_id)
    if not ok_:
        raise ApiError("SKILL_NOT_FOUND", "技能不存在: %s" % skill_id)
    return ok({"deleted": True})


@api.post("/skills/{skill_id}/run")
async def run_skill_endpoint(skill_id: str, req: Request):
    """拖拽执行技能：填占位符 → 组装 ProductionIntent → 真调 P0 translator → 返回 workflow。

    入参：user_input(用户输入/运镜描述), context{subject_asset_id, style_lighting, ...}
    输出：translate 出的 ComfyUI workflow dict（由 ComfyUI 服务实际出图）。
    """
    b = await _body(req)
    user_input = b.get("user_input")
    context = b.get("context") or {}
    if not isinstance(context, dict):
        context = {}
    workflow = await _sk_run_skill(skill_id, user_input, context)
    return ok({"workflow": workflow})


# ======================================================================
# P3 M2 用户自定义模板 + 可视化编辑器（编排层可插拔）
# ----------------------------------------------------------------------
# 衔接（手册 §0.3）：自定义模板注册进 P0 M3 task_type→template_id 映射
#   = 写 intent_engine/templates/user_custom/{task_type}.json（同名覆盖系统模板，director 自动选用）。
# 红线（§5）：禁原样存 JSON 不解析；禁 hash() 生成 ID。
# ======================================================================
from features.user_templates import (  # noqa: E402
    import_workflow as _tmpl_import,
    register_user_template as _tmpl_register,
    list_user_templates as _tmpl_list,
    test_user_template as _tmpl_test,
)


@api.post("/templates/import")
async def template_import_endpoint(req: Request):
    """导入 ComfyUI workflow → 占位符识别 → 语义模板 → 注册进 P0 映射（user_custom 同名覆盖）。

    入参：task_type(须为合法 task_type), comfy_json(ComfyUI workflow {node_id:{class_type,inputs}})
    输出：{registered, template_id, path, usable_by_director, detected_placeholders}
    """
    b = await _body(req)
    task_type = str(b.get("task_type") or "").strip()
    comfy_json = b.get("comfy_json")
    if not task_type or not isinstance(comfy_json, dict):
        raise ApiError("INVALID_PARAMS", "task_type 与 comfy_json(dict) 必填")
    semantic = _tmpl_import(comfy_json)
    try:
        # raw=原始工作流 JSON：一并保存，使导入的模板也可直接作为参考图生成工作流使用
        result = _tmpl_register(task_type, semantic, raw=comfy_json)
    except ValueError as e:
        raise ApiError("INVALID_TASK_TYPE", str(e))
    result["detected_placeholders"] = semantic["detected_placeholders"]
    return ok(result)


@api.get("/user-templates")
async def template_list_endpoint(req: Request):
    """列出已注册的用户自定义模板（user_custom）。

    注意：/templates 及其 /templates/{id} 子树已被 routers_compiled 中的旧「项目模板」
    子系统占用（GET/PATCH/DELETE /templates/{id}、POST /templates/{id}/apply），
    为避免冲突与破坏既有业务，P3 M2 用户自定义语义模板列表使用顶层 /user-templates。
    """
    return ok({"templates": _tmpl_list()})


@api.post("/templates/{template_id}/test")
async def template_test_endpoint(template_id: str):
    """验证模板已注册进 P0 映射且 director 可选用（TemplateEngine 可加载）。"""
    try:
        res = _tmpl_test(template_id)
    except Exception as e:
        raise ApiError("TEMPLATE_TEST_FAILED", "模板不可用：%s" % e)
    return ok(res)


@api.get("/memory/recommend")
async def memory_recommend_endpoint(req: Request):
    """新项目一键复用：推荐历史角色卡/风格锚点/LoRA。"""
    items = _mem_recommend(SINGLE_USER_ID)
    return ok({"items": items})


# ======================================================================
# P4 M1 新模型零代码接入（手册 §2 M1）
# ----------------------------------------------------------------------
# 衔接（手册 §0.3）：节点自动发现复用 P0 M2 三层推导（detect_capability_dimensions /
#   _frame_anchor_grade / _annotate_entry）；模板自动匹配查 P0 M3
#   TemplateEngine.discover_templates()（task_type→template 映射）。
# 红线（§5）：禁假零代码（必须节点发现 + 模板匹配）；禁全新族假装已接入（诚实引导 P3 M2）。
# ======================================================================
from features.model_plug import (  # noqa: E402
    detect_new_models as _mdetect,
    discover_node_family as _mdiscover,
    match_template as _mmatch,
    register_model as _mregister,
    list_model_declarations as _mlist,
)
from intent_engine.resource_catalog import ResourceCatalog as _ModelPlugRC  # noqa: E402


def _mp_refresh_object_info():
    """同步刷新 ComfyUI object_info（在线推导用；失败返回 None，走注册表兜底）。"""
    rc = _ModelPlugRC()
    try:
        _loop = asyncio.new_event_loop()
        try:
            _loop.run_until_complete(rc.refresh())
        finally:
            _loop.close()
    except Exception as e:
        logger.warning("[M1] 在线 object_info 探测失败（走注册表兜底）：%s", e)
        return None
    return rc


# 覆盖（手册 §0.3 / 项目约定：与 split_story 同策略）：routers_compiled 权威 .pyc 中
# 已冻结了一份 P4 M1 实现（含内联 model_plug 函数）。为恢复「可编辑性 + 单测覆盖」，
# 先删除 .pyc 中的 4 个 P4 M1 路由，再以本文件源码版本（import features.model_plug）重新注册。
# 注意：/models/local 与 /models/test 是 Ollama 模型选择器/连通性测试路由，属不同功能，不删除。
_MP_PATHS = {
    (getattr(api, "prefix", "") or "") + p for p in (
        "/models", "/models/scan", "/models/register", "/models/{name}/discover",
    )
}
for _i in range(len(api.routes) - 1, -1, -1):
    if getattr(api.routes[_i], "path", None) in _MP_PATHS:
        del api.routes[_i]


@api.get("/models/scan")
async def models_scan_endpoint(req: Request):
    """扫描 ComfyUI 模型目录，返回尚未声明的「新模型」清单（零代码接入第一步）。

    离线/ComfyUI 未安装：返回空清单（诚实告知需先启动 ComfyUI，不静默假装无新模型）。
    """
    try:
        new = _mdetect()
    except Exception as e:
        raise ApiError("MODEL_SCAN_FAILED", "模型扫描失败：%s" % e)
    return ok({"models": new, "count": len(new)})


@api.get("/models/{name}/discover")
async def models_discover_endpoint(name: str):
    """自动发现某模型节点族 + 能力维度（复用 P0 M2 三层推导）+ 模板匹配。

    name 为模型文件名（如 wan-3.0）。在线时真正跑 detect_capability_dimensions；
    离线时走注册表兜底（仍用 _frame_anchor_grade 层2 签名推导）。
    """
    object_info = None
    try:
        rc = await asyncio.to_thread(_mp_refresh_object_info)
        if rc is not None:
            object_info = rc.object_info
    except Exception as e:
        logger.warning("[M1] 节点自动发现在线推导失败（注册表兜底）：%s", e)
    result = _mdiscover(name, object_info)
    result["template"] = _mmatch(result["node_family"], result["type"])
    return ok(result)


@api.post("/models/register")
async def models_register_endpoint(req: Request):
    """合并自动发现 + 用户补声明 → 写 catalog 热加载（无需重启即生效）。"""
    b = await _body(req)
    name = str(b.get("name") or "").strip()
    if not name:
        raise ApiError("INVALID_PARAMS", "name 必填")
    try:
        rec = _mregister(b)
    except ValueError as e:
        raise ApiError("INVALID_PARAMS", str(e))
    except Exception as e:
        raise ApiError("MODEL_REGISTER_FAILED", "模型注册失败：%s" % e)
    return ok(rec)


@api.get("/models")
async def models_list_endpoint(req: Request):
    """列出已声明模型（热加载视图）。?status=active 可按状态过滤。"""
    status = req.query_params.get("status")
    models = _mlist(status)
    return ok({"models": models, "count": len(models)})


@api.get("/llm-logs")
async def list_llm_logs(kind: str = "", project_id: str = "", status: str = "",
                        limit: int = 50, offset: int = 0):
    """LLM 调用全量日志列表（时间倒序）。侧边栏刷新恢复 + 历史浏览。

    kind: expand/nine/refine/inspire/inspire_image/story_from_image/refimage/other
    status: running/done/failed；limit 上限 200。
    """
    from llm_logs import query_llm_logs
    logs = query_llm_logs(
        kind=kind.strip() or None,
        project_id=project_id.strip() or None,
        status=status.strip() or None,
        limit=max(1, min(int(limit or 50), 200)),
        offset=max(0, int(offset or 0)))
    return ok({"logs": logs, "count": len(logs)})


@api.get("/llm-logs/{log_id}")
async def get_llm_log_detail(log_id: str):
    """单条 LLM 调用日志详情（含完整 prompt/输出/思考/错误）。"""
    from llm_logs import get_llm_log
    row = get_llm_log(log_id)
    if not row:
        raise ApiError("NOT_FOUND", "LLM 调用日志不存在")
    return ok({"log": row})


# --- §3.3 参考图生成工作流（可自定义 / 可切换 / 兼容 T2I·I2I·checkpoint·unet·LoRA）---
@api.get("/reference/workflows")
async def list_reference_workflows():
    """列出可选作「参考图生成工作流」的来源：内置默认 + 已导入模板（带 raw 才可一键选用）。"""
    from features import workflow_adapter as _wf
    from features.user_templates import list_user_templates, get_user_template_raw
    options = [{
        "id": "builtin", "source": "builtin",
        "name": "内置 SD1.5 文生图", "has_raw": True,
    }]
    for t in list_user_templates():
        tid = t["template_id"]
        options.append({
            "id": tid, "source": "template", "name": tid,
            "has_raw": get_user_template_raw(tid) is not None,
            "class_types": t.get("class_types", []),
            "placeholders": t.get("placeholders", []),
        })
    current = _read_reference_workflow_setting()
    return ok({"options": options, "current": current})


@api.get("/reference/workflow")
async def get_reference_workflow_endpoint():
    """读取当前选定的参考图工作流 + 实际可用分析(render_plan：模板/模型/节点/参数)。"""
    from features import workflow_adapter as _wf
    sel = _read_reference_workflow_setting()
    try:
        analysis = _wf.analyze_reference_workflow()
    except Exception as e:
        analysis = {"error": str(e)}
    return ok({"selection": sel, "analysis": analysis})


@api.post("/reference/workflow/preview")
async def preview_reference_workflow(req: Request):
    """预览任意传入的 ComfyUI 工作流(API 格式)能否被参考图生成识别并可用。

    入参：{workflow: <raw JSON>}  输出：{ok, analysis|error}
    analysis 含 model/mode/sampler/size/loras/nodes（前台据此可视化后台将如何使用该工作流）。
    """
    from features import workflow_adapter as _wf
    b = await _body(req)
    wf = b.get("workflow")
    if not isinstance(wf, dict):
        raise ApiError("INVALID_PARAMS", "workflow(API 格式 JSON) 必填")
    try:
        analysis = _wf.analyze_reference_workflow(wf, template_name="预览工作流")
        return ok({"ok": True, "analysis": analysis})
    except Exception as e:
        raise ApiError("WORKFLOW_UNUSABLE", "该工作流无法被参考图生成识别：%s" % e)


def _read_reference_workflow_setting():
    """读 settings.reference.workflow（{source,template_id?}），缺省视为 builtin。"""
    try:
        conn = get_conn()
        try:
            row = fetch_one(conn, "SELECT value FROM settings WHERE key=?", ("reference.workflow",))
        finally:
            conn.close()
        if row and row.get("value"):
            try:
                data = json.loads(row["value"])
                # 容错双重编码：解出字符串再试一次
                if isinstance(data, str):
                    try:
                        data = json.loads(data)
                    except Exception:
                        pass
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
    except Exception:
        pass
    return {"source": "builtin"}


# ======================================================================
# 在线图像生成端点（国内主流平台统一入口）
# ======================================================================

@api.get("/t2i/online/providers")
async def t2i_online_providers():
    """返回可用在线平台列表及其配置提示。"""
    return ok({
        "providers": [
            {
                "key": k,
                "name": v["name"],
                "format": v.get("format", "openai"),
                "note": v.get("note", ""),
            }
            for k, v in ONLINE_IMAGE_PROVIDERS.items()
        ]
    })


@api.post("/t2i/online/models")
async def t2i_online_models(req: Request):
    """获取指定在线图像平台的可用模型列表。

    body: { provider, apiBase?, apiKey? }
    返回: { models: [...], source: "remote"|"fallback", note? }
    """
    b = await _body(req)
    provider = (b.get("provider") or "").strip()
    api_base = (b.get("apiBase") or b.get("api_base") or b.get("baseUrl") or "").strip()
    api_key = (b.get("apiKey") or b.get("api_key") or "").strip()
    if not provider:
        return ok({"models": [], "source": "fallback", "note": "未指定平台"})
    # Txt2Img 页面不传 apiBase/apiKey，使用 settings 中默认配置
    if not api_base or not api_key:
        cfg = get_img_online_config()
        api_base = api_base or cfg.get("apiBase", "").strip()
        api_key = api_key or cfg.get("apiKey", "").strip()
    return ok(get_online_img_models(provider, api_base, api_key))


@api.post("/llm/online/models")
async def llm_online_models(req: Request):
    """获取在线 LLM（文本对话）平台的可用模型列表。

    body: { provider, apiBase?, apiKey? }
    返回: { models: [...], source: "remote"|"fallback", note? }

    与 /t2i/online/models（图像）的区别：本端点只返回**文本对话**模型，
    图像/视频/音频/向量模型一律剔除。
    背景（用户实测踩坑）：项目中心顶部的 LLM 模型选择器此前复用图像端点，
    下拉框混进 doubao-seedream-* 等图像模型，用户选中后调 chat/completions
    被平台拒绝（"does not support this api"）。
    """
    b = await _body(req)
    provider = (b.get("provider") or "").strip()
    api_base = (b.get("apiBase") or b.get("api_base") or b.get("baseUrl") or "").strip()
    api_key = (b.get("apiKey") or b.get("api_key") or "").strip()
    if not provider:
        return ok({"models": [], "source": "fallback", "note": "未指定平台"})
    # 未传 apiBase/apiKey 时，回退到 settings 中 create 段的在线配置
    if not api_base or not api_key:
        try:
            from ai_local import _get_llm_model_config
            cfg = _get_llm_model_config("create")
            api_base = api_base or (cfg.get("apiBase") or "").strip()
            api_key = api_key or (cfg.get("apiKey") or "").strip()
        except Exception:
            pass
    from ai_local import get_online_llm_models
    return ok(get_online_llm_models(provider, api_base, api_key))


@api.post("/video/online/models")
async def video_online_models(req: Request):
    """获取在线视频平台可用模型列表。

    body: { provider, baseUrl?, apiKey? }
    返回: { models: [...], source: "remote"|"fallback", note? }
    """
    b = await _body(req)
    provider = (b.get("provider") or "").strip()
    api_base = (b.get("apiBase") or b.get("api_base") or b.get("baseUrl") or "").strip()
    api_key = (b.get("apiKey") or b.get("api_key") or "").strip()
    if not provider:
        return ok({"models": [], "source": "fallback", "note": "未指定平台"})
    return ok(get_online_video_models(provider, api_base, api_key))


@api.post("/video/online/models/aggregate")
async def video_online_models_aggregate(req: Request):
    """聚合多个在线视频账号（链接 + Key）的模型列表，整合返回。

    body: { providers: [ { name?, provider, baseUrl?, apiKey } , ... ] }
    返回: { models: [ {id, source} ], source: "remote"|"fallback", note? }
    - 多个 provider 模型合并去重；重复 model 的 source 用 "/" 拼接（如 "火山主号/火山备用"）。
    - 缺 provider/baseUrl/apiKey 的条目自动跳过；单账号失败不影响其他账号。
    """
    b = await _body(req)
    providers = b.get("providers") or []
    return ok(aggregate_video_models(providers))


@api.post("/t2i/online/generate")
async def t2i_online_generate(req: Request):
    """在线图像生成统一入口。

    请求体：{
        provider?, apiBase?, apiKey?, model?,
        prompt, negative?, width?, height?, count?, seed?
    }
    若未传 apiBase/apiKey/model，从 settings 的 img.online 配置读取。

    返回：{task_id, images, elapsed_ms, provider, model}
    任务写入 image_tasks 表持久化（kind='online'）。
    """
    b = await _body(req)

    # 合并参数：请求体覆盖 settings 默认值
    config = get_img_online_config()
    provider = b.get("provider") or config.get("provider") or "openai"
    api_base = (b.get("apiBase") or b.get("api_base") or config.get("apiBase") or "").strip()
    api_key = (b.get("apiKey") or b.get("api_key") or config.get("apiKey") or "").strip()
    model = (b.get("model") or config.get("model") or "").strip()

    if not api_key:
        return ok({"error": "未配置API Key，请在设置→AI模型→图像生成→在线中填写"}, code=400)
    if not model:
        return ok({"error": "未指定在线模型名"}, code=400)

    prompt = (b.get("prompt") or "").strip()
    if not prompt:
        return ok({"error": "提示词不能为空"}, code=400)

    negative = (b.get("negative") or "").strip()
    width = b.get("width") or 1024
    height = b.get("height") or 1024
    count = b.get("count") or 1

    # 在线生成可选扩展参数（火山尺寸预设、水印等），仅透传有值项
    extra = {}
    size_preset = (b.get("sizePreset") or "").strip()
    if size_preset:
        extra["size_preset"] = size_preset
    if b.get("watermark") not in (None, ""):
        extra["watermark"] = b.get("watermark")

    params = {
        "provider": provider,
        "apiBase": api_base,
        "apiKey": api_key,
        "model": model,
        "prompt": prompt,
        "negative": negative,
        "width": width,
        "height": height,
        "count": count,
        "seed": b.get("seed") if b.get("seed") is not None else -1,
        "extra": extra,
    }

    # 生成任务ID并写入 image_tasks（持久化）
    task_id = "online_" + uuid.uuid4().hex[:12]
    conn = get_conn()
    try:
        insert_row(conn, TABLES.get("image_tasks", "image_tasks"), {
            "task_id": task_id,
            "source": "online",
            "type": "t2i_online",
            "prompt": prompt,
            "negative_prompt": negative,
            "status": "running",
            "params": json.dumps({"kind": "online", **params}, ensure_ascii=False),
            "created_at": int(time.time()),
        })
        conn.commit()
    finally:
        conn.close()

    # 调用在线生成（同步，但在线API一般几秒内返回）
    result, err = online_generate_image(params)

    # 把在线结果的公网 url 持久化到本地，避免 TOS 预签名 24h 过期后历史图片全失效
    if result and result.get("images"):
        _persist_online_images(result["images"], task_id)

    conn = get_conn()
    try:
        if err:
            insert_row(conn, TABLES.get("image_tasks", "image_tasks"), {
                "task_id": task_id + "_err",
                "source": "online",
                "prompt": prompt,
                "negative_prompt": negative,
                "status": "failed",
                "params": json.dumps({"kind": "online", **params}, ensure_ascii=False),
                "error_message": err.get("error", "未知错误"),
                "created_at": int(time.time()),
            })
        else:
            # 更新任务状态为 succeeded
            from db import update_row
            update_row(conn, TABLES.get("image_tasks", "image_tasks"), task_id,
                       {"status": "succeeded",
                        "result": json.dumps(result, ensure_ascii=False)},
                       pk="task_id")
        conn.commit()
    finally:
        conn.close()

    if err:
        return ok({"error": err.get("error", "未知错误"),
                   "elapsed_ms": err.get("duration_ms", 0),
                   "provider": provider,
                   "model": model}, code=500)

    return ok({
        "task_id": task_id,
        "images": result.get("images", []),
        "elapsed_ms": result.get("elapsed_ms", 0),
        "provider": result.get("provider", provider),
        "model": result.get("model", model),
    })


@api.post("/t2i/online/edit")
async def t2i_online_edit(
    image: UploadFile = File(...),
    mask: UploadFile = None,
    prompt: str = Form(""),
    negative: str = Form(""),
    provider: str = Form(""),
    model: str = Form(""),
    width: int = Form(1024),
    height: int = Form(1024),
    count: int = Form(1),
    seed: int = Form(-1),
    strength: float = Form(0.65),
    size_preset: str = Form(""),
    watermark: str = Form(""),
):
    """在线图生图（img2img）统一入口。

    与 /t2i/online/generate 共享 settings 的 img.online 配置（API Key/默认模型）。
    传入源图（image）时进入 img2img 编辑模式，底层 online_generate_image 按平台适配：
      - 火山 Seedream：generate_type=image2image + image + strength（重绘幅度）
      - 硅基流动 FLUX：image 字段直传
      - 阿里通义万相：image2image 端点 + input.image
      - OpenAI 原生 / 腾讯混元：暂未适配，返回明确错误（诚实，不假装出图）
    """
    import base64
    config = get_img_online_config()
    provider = (provider or config.get("provider") or "openai").strip()
    api_base = (config.get("apiBase") or "").strip()
    api_key = (config.get("apiKey") or "").strip()
    model = (model or config.get("model") or "").strip()

    if not api_key:
        return ok({"error": "未配置API Key，请在设置→AI模型→图像生成→在线中填写"}, code=400)
    if not model:
        return ok({"error": "未指定在线模型名"}, code=400)
    if not image or not getattr(image, "filename", None):
        return ok({"error": "请上传源图"}, code=400)

    img_bytes = await image.read()
    if not img_bytes:
        return ok({"error": "源图为空"}, code=400)
    ct = getattr(image, "content_type", None) or "image/png"
    img_b64 = base64.b64encode(img_bytes).decode("utf-8")
    image_data_url = "data:%s;base64,%s" % (ct, img_b64)

    extra = {}
    if size_preset:
        extra["size_preset"] = size_preset
    if watermark:
        extra["watermark"] = watermark
    # 重绘幅度（0-1）透传给各平台作为 img2img strength
    extra["strength"] = strength

    params = {
        "provider": provider,
        "apiBase": api_base,
        "apiKey": api_key,
        "model": model,
        "image": image_data_url,
        "prompt": prompt,
        "negative": negative,
        "width": width,
        "height": height,
        "count": count,
        "seed": seed,
        "extra": extra,
    }

    # 任务持久化（kind=online, mode=edit），与 /t2i/online/generate 一致
    task_id = "online_edit_" + uuid.uuid4().hex[:12]
    # 源图落盘：供「原图对比」使用（前端预览弹窗依赖 params/result.source_url）
    _src_ext = ".png"
    if image.filename and "." in image.filename:
        _e = image.filename.rsplit(".", 1)[-1].lower()
        if _e in ("png", "jpg", "jpeg", "webp", "gif", "bmp"):
            _src_ext = "." + _e
    _src_name = "src_" + task_id + _src_ext
    src_url = "/file?name=" + _src_name
    try:
        with open(os.path.join(OUTPUTS, _src_name), "wb") as _f:
            _f.write(img_bytes)
    except Exception as _e:
        logger.warning("[t2i_online_edit] 源图落盘失败：%s", _e)
    conn = get_conn()
    try:
        insert_row(conn, TABLES.get("image_tasks", "image_tasks"), {
            "task_id": task_id,
            "source": "online",
            "type": "t2i_online",
            "prompt": prompt,
            "negative_prompt": negative,
            "status": "running",
            "params": json.dumps({"kind": "online", "mode": "edit", "source_url": src_url, **params}, ensure_ascii=False),
            "created_at": int(time.time()),
        })
        conn.commit()
    finally:
        conn.close()

    result, err = online_generate_image(params)

    # 把在线结果的公网 url 持久化到本地，避免 TOS 预签名 24h 过期后历史图片全失效
    if result and result.get("images"):
        _persist_online_images(result["images"], task_id)

    conn = get_conn()
    try:
        if err:
            insert_row(conn, TABLES.get("image_tasks", "image_tasks"), {
                "task_id": task_id + "_err",
                "source": "online",
                "prompt": prompt,
                "negative_prompt": negative,
                "status": "failed",
                "params": json.dumps({"kind": "online", "mode": "edit", "source_url": src_url, **params}, ensure_ascii=False),
                "error_message": err.get("error", "未知错误"),
                "created_at": int(time.time()),
            })
        else:
            from db import update_row
            _result = dict(result or {})
            _result["source_url"] = src_url
            update_row(conn, TABLES.get("image_tasks", "image_tasks"), task_id,
                       {"status": "succeeded",
                        "result": json.dumps(_result, ensure_ascii=False)},
                       pk="task_id")
        conn.commit()
    finally:
        conn.close()

    if err:
        return ok({"error": err.get("error", "未知错误"),
                   "elapsed_ms": err.get("duration_ms", 0),
                   "provider": provider,
                   "model": model}, code=500)

    return ok({
        "images": result.get("images", []),
        "elapsed_ms": result.get("elapsed_ms", 0),
        "provider": result.get("provider", provider),
        "model": result.get("model", model),
    })


@api.post("/t2i/online/redownload")
async def t2i_online_redownload(only_failed: int = 1):
    """一次性迁移：把所有 source='online' & status='succeeded' 任务的公网 url
    下载到 server/outputs/ 并 UPDATE result。已过期 url 会失败（保留原 url）。
    only_failed=1 时只处理 url 仍是 http(s) 的（跳过已是 /file? 的）。"""
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT task_id, result FROM image_tasks "
            "WHERE source='online' AND status='succeeded' AND result IS NOT NULL"
        ).fetchall()
        scanned = len(rows)
        persisted = failed = skipped = 0
        for r in rows:
            try:
                res = json.loads(r["result"] or "{}")
                imgs = res.get("images") or []
                if not imgs:
                    skipped += 1
                    continue
                has_http = any(
                    isinstance(im, dict) and (im.get("url") or "").startswith(("http://", "https://"))
                    for im in imgs
                )
                if only_failed and not has_http:
                    skipped += 1
                    continue
                before_urls = [im.get("url") for im in imgs if isinstance(im, dict)]
                _persist_online_images(imgs, r["task_id"])
                after_urls = [im.get("url") for im in imgs if isinstance(im, dict)]
                if before_urls != after_urls:
                    conn.execute(
                        "UPDATE image_tasks SET result=? WHERE task_id=?",
                        (json.dumps(res, ensure_ascii=False), r["task_id"]),
                    )
                    persisted += 1
                else:
                    failed += 1
            except Exception as e:
                failed += 1
                logger.warning("[ONLINE_REDOWNLOAD] task=%s err=%s" % (r["task_id"], e))
        conn.commit()
        return ok({"scanned": scanned, "persisted": persisted, "failed": failed, "skipped": skipped})
    finally:
        conn.close()


@api.get("/t2i/open-local")
async def t2i_open_local(name: str = ""):
    """在系统文件管理器中定位打开本地图片（仅允许 outputs / server/outputs / references / ComfyUI output 下的文件，防目录穿越）。

    信封规范（2026-09-06 修复）：原本用 ok({"error":...}, code=xxx) 返回错误，
    前端 _fetchJson 检测 envelope.code !== 0 会抛 ApiError 触发 .catch，与正常返回
    ok 的行为虽结果相同，但 HTTP 状态码错误（400/404/500 错发为 200），不符合 REST
    规范；改用 raise ApiError 让 HTTP 状态码与 envelope code 一致、更标准。
    """
    if not name:
        raise ApiError("MISSING_FIELD", "name 必填")
    real = _find_image_path(name)
    if not real or not os.path.isfile(real):
        raise ApiError("NOT_FOUND", "文件不存在或无权限访问")
    try:
        if sys.platform.startswith("win"):
            subprocess.run(["explorer", "/select,", real], check=False, shell=False)
        elif sys.platform.startswith("darwin"):
            subprocess.run(["open", "-R", real], check=False)
        else:
            subprocess.run(["xdg-open", os.path.dirname(real)], check=False)
        logger.info("[OPEN_LOCAL] opened path=%s" % real)
        return ok({"opened": real})
    except Exception as e:
        logger.exception("[OPEN_LOCAL] explorer spawn failed for %s" % real)
        raise ApiError("INTERNAL_ERROR", "打开文件管理器失败：%s" % str(e)[:200])


@api.post("/t2i/online/regenerate-history")
async def t2i_online_regenerate_history(background_tasks: BackgroundTasks):
    """批量重新生成所有“在线平台且成功”的历史任务：用其 prompt+params 逐个重新调用在线生成，
    结果落本地（_persist_online_images），并写入新的 image_tasks 记录（regenerated_from 标记原任务）。
    失败的任务仅记日志、不影响其它。后台执行，立即返回 accepted。"""
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT task_id, prompt, params FROM image_tasks "
            "WHERE source='online' AND status='succeeded'"
        ).fetchall()
    finally:
        conn.close()
    jobs = []
    for r in rows:
        try:
            p = json.loads(r["params"] or "{}")
        except Exception:
            p = {}
        prompt = (r["prompt"] or p.get("prompt") or "").strip()
        if not prompt:
            continue
        jobs.append({"old_task_id": r["task_id"], "prompt": prompt, "params": p})
    total = len(jobs)

    def _int(v, d):
        try:
            return int(v)
        except Exception:
            return d

    def _worker(job_list):
        for job in job_list:
            try:
                p = job["params"]
                seed_raw = p.get("seed")
                seed = _int(seed_raw, -1) if seed_raw is not None else -1
                params = {
                    "provider": p.get("provider") or "openai",
                    "apiBase": p.get("apiBase") or "",
                    "apiKey": p.get("apiKey") or "",
                    "model": p.get("model") or "",
                    "prompt": job["prompt"],
                    "negative": p.get("negative") or "",
                    "width": _int(p.get("width"), 1024),
                    "height": _int(p.get("height"), 1024),
                    "count": _int(p.get("count"), 1),
                    "seed": seed,
                }
                result, err = online_generate_image(params)
                if result and result.get("images"):
                    new_tid = "online_" + uuid.uuid4().hex[:12]
                    _persist_online_images(result["images"], new_tid)
                    c2 = get_conn()
                    try:
                        insert_row(c2, TABLES.get("image_tasks", "image_tasks"), {
                            "task_id": new_tid,
                            "source": "online",
                            "type": "t2i_online",
                            "prompt": job["prompt"],
                            "negative_prompt": params["negative"],
                            "status": "succeeded",
                            "params": json.dumps({"kind": "online", "regenerated_from": job["old_task_id"], **params}, ensure_ascii=False),
                            "result": json.dumps(result, ensure_ascii=False),
                            "created_at": int(time.time()),
                        })
                        c2.commit()
                    finally:
                        c2.close()
                    logger.info("[ONLINE_REGEN] ok old=%s new=%s" % (job["old_task_id"], new_tid))
                else:
                    logger.warning("[ONLINE_REGEN] failed old=%s err=%s" % (job["old_task_id"], (err or {}).get("error")))
            except Exception as e:
                logger.warning("[ONLINE_REGEN] exception old=%s err=%s" % (job.get("old_task_id"), e))

    background_tasks.add_task(_worker, jobs)
    return ok({"accepted": True, "total": total,
               "message": "已提交 %d 个在线历史任务的重新生成，完成后刷新历史即可看到新图（已自动落本地）" % total})


@api.get("/t2i/online/tasks/{task_id}")
async def t2i_online_task(task_id: str):
    """查询在线生成任务状态（从 image_tasks 表读取）。"""
    conn = get_conn()
    try:
        row = fetch_one(conn,
            "SELECT task_id, status, params, result, error_message, created_at "
            "FROM image_tasks WHERE task_id=? OR task_id=?",
            (task_id, task_id + "_err"))
        if not row:
            return ok({"error": "任务不存在"}, code=404)

        params = row.get("params")
        if isinstance(params, str):
            try:
                params = json.loads(params)
            except Exception:
                params = {}
        result = row.get("result")
        if isinstance(result, str):
            try:
                result = json.loads(result)
            except Exception:
                result = {}

        return ok({
            "task_id": row["task_id"],
            "status": row["status"],
            "params": params,
            "result": result,
            "error_message": row.get("error_message") or "",
        })
    finally:
        conn.close()


# ======================================================================
# GET /t2i/templates/{tid}：单条模板详情（供前端「预览」弹窗使用）
# 字段：完整规范化记录 + 节点摘要（id + class_type + title）+ 场景判定
# ======================================================================
@api.get("/t2i/templates/{tid}")
async def t2i_template_detail(tid: str):
    """按 id 获取单条模板详情；未找到返回 code≠0。"""
    for t in _list_t2i_templates():
        if t.get("id") == tid:
            return ok({"template": t})
    return ok(None, message="模板不存在：%s" % tid)


# ======================================================================
# 推理监控重构 & 生图计划批量下发（设计文档 §5 · 评审修订版 2026-09-11）
# ----------------------------------------------------------------------
# 端点（全部 @api.*；BATCH_* 错误码已在 common.ERROR_CODES 登记）：
#   GET  /tasks/unified                 统一任务列表（generation_tasks ∪ image_tasks）
#   GET  /tasks/stats                   监控页 KPI 统计
#   POST /t2i/batch-generate            批量计划入队（**不做 /t2i/generate 的资源独占取消**）
#   GET  /t2i/batch/{batch_id}          计划进度聚合
#   POST /t2i/batch/{batch_id}/pause    计划级暂停（剩余 queued → cancelled）
#   POST /t2i/batch/{batch_id}/resume   计划级恢复
# 红线遵守：错误一律 raise ApiError（禁止 ok 包错误）；worker 主循环零改动。
# ======================================================================

_BATCH_MAX_ITEMS = 500
_BATCH_PAUSE_MARK = "计划暂停"


@api.post("/t2i/batch-generate")
async def t2i_batch_generate(req: Request):
    """批量生图计划入队（文档 §5.2）。

    与 /t2i/generate 的关键差异：**不执行资源独占取消、不 interrupt ComfyUI**
    （routers.py:2331 的互斥 UPDATE 会把前 N-1 条批量任务全部取消，故绝不能循环调它）。
    串行性由 worker 既有 `ORDER BY priority DESC, created_at ASC LIMIT 1` 单线程消费保证。
    """
    try:
        body = await req.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    plan = body.get("plan")
    if not isinstance(plan, dict):
        raise ApiError("BATCH_PLAN_INVALID", "plan 必须是对象")
    if (plan.get("plan_type") or "") != "t2i":
        raise ApiError("BATCH_PLAN_INVALID",
                       "暂只支持 plan_type='t2i'（当前：%s）" % (plan.get("plan_type") or "空"))
    plan_name = (plan.get("plan_name") or "").strip()
    if not plan_name:
        raise ApiError("BATCH_PLAN_INVALID", "plan_name 必填")
    raw_tasks = plan.get("tasks")
    if not isinstance(raw_tasks, list) or not raw_tasks:
        raise ApiError("BATCH_PLAN_EMPTY", "批量计划没有任务条目")
    if len(raw_tasks) > _BATCH_MAX_ITEMS:
        raise ApiError("BATCH_PLAN_TOO_LARGE",
                       "批量计划超过 %d 条上限（当前 %d 条）" % (_BATCH_MAX_ITEMS, len(raw_tasks)))

    defaults = plan.get("defaults") if isinstance(plan.get("defaults"), dict) else {}
    on_failure = plan.get("on_failure") or "continue"
    client_token = (body.get("client_token") or "").strip()

    # 幂等（CLOSE-02）：判重走独立列 client_token（+ 索引），
    # 不放 params 内 —— 否则要 json_extract 全表扫（与 D2 裁决一致）。
    if client_token:
        conn = get_conn()
        try:
            dup = fetch_one(conn, "SELECT batch_id FROM image_tasks "
                            "WHERE client_token=? AND batch_id IS NOT NULL LIMIT 1", (client_token,))
        finally:
            conn.close()
        if dup and dup.get("batch_id"):
            bid = dup["batch_id"]
            conn = get_conn()
            try:
                c = fetch_one(conn, "SELECT COUNT(*) c FROM image_tasks WHERE batch_id=? AND deleted_at IS NULL",
                              (bid,))
            finally:
                conn.close()
            logger.info("[batch] idempotent hit client_token=%s batch_id=%s", client_token[:16], bid)
            return ok({"batch_id": bid, "plan_name": plan_name,
                       "total": (c or {}).get("c", 0) or 0, "queued": 0, "idempotent": True})

    # 模板存在性：一次性拉取模板库，计划内所有 template_id 逐个校验
    tpl_ids = set()
    for d in [defaults] + [t for t in raw_tasks if isinstance(t, dict)]:
        tid = (d.get("template_id") or "").strip()
        if tid:
            tpl_ids.add(tid)
    tpl_map = {}
    if tpl_ids:
        for t in _list_t2i_templates():
            if (t.get("id") or "") in tpl_ids:
                tpl_map[t["id"]] = t

    errors, normalized = [], []
    suffix = (defaults.get("prompt_suffix") or "").strip()
    for idx, raw in enumerate(raw_tasks):
        if not isinstance(raw, dict):
            errors.append({"index": idx, "field": "task", "reason": "必须是对象"})
            continue
        mg = dict(defaults)
        mg.update({k: v for k, v in raw.items() if v is not None})

        prompt = (mg.get("prompt") or "").strip()
        if suffix:
            prompt = (prompt + suffix).strip()
        if not prompt:
            errors.append({"index": idx, "field": "prompt", "reason": "提示词不能为空"})
            continue
        if len(prompt) > 4000:
            errors.append({"index": idx, "field": "prompt", "reason": "提示词超过 4000 字"})
            continue
        name = (mg.get("name") or "").strip() or ("任务%d" % (idx + 1))
        if len(name) > 60:
            errors.append({"index": idx, "field": "name", "reason": "名称超过 60 字"})
            continue

        tid = (mg.get("template_id") or "").strip()
        tpl = None
        if tid:
            tpl = tpl_map.get(tid)
            if not tpl:
                errors.append({"index": idx, "field": "template_id", "reason": "模板不存在：%s" % tid})
                continue

        try:
            steps = int(mg.get("steps") or 0)
        except Exception:
            steps = 0
        try:
            cfg = float(mg.get("cfg") or 0)
        except Exception:
            cfg = 0.0
        try:
            width, height = _resolve_t2i_size(mg)
        except Exception:
            width, height = 1024, 576
        # 模板缺省值（与 /t2i/generate 同款语义：仅当用户未显式指定时才采用模板值）
        if tpl:
            if steps <= 0:
                steps = int(tpl.get("steps") or 20)
            if cfg <= 0:
                cfg = float(tpl.get("cfg") or 7.0)
            bw, bh = mg.get("width"), mg.get("height")
            res = str(mg.get("resolution") or "")
            ratio = str(mg.get("ratio") or "")
            explicit = (bool(bw and bh and int(bw or 0) > 0 and int(bh or 0) > 0)
                        or bool(re.match(r"\d+\s*[xX]\s*\d+", res))
                        or (bool(res.strip()) and bool(ratio.strip())))
            if not explicit and tpl.get("width") and tpl.get("height"):
                width, height = int(tpl["width"]), int(tpl["height"])
        if steps <= 0:
            steps = 20
        if cfg <= 0:
            cfg = 7.0

        try:
            count = int(mg.get("count") or 1)
        except Exception:
            count = -1
        sd = mg.get("seed")
        try:
            seed = int(sd) if sd not in (None, "", "random") else -1
        except Exception:
            seed = -2

        if not (1 <= steps <= 150):
            errors.append({"index": idx, "field": "steps", "reason": "步数需在 1~150"})
            continue
        if not (0 < cfg <= 30):
            errors.append({"index": idx, "field": "cfg", "reason": "cfg 需在 (0,30]"})
            continue
        if not (1 <= count <= 8):
            errors.append({"index": idx, "field": "count", "reason": "张数需在 1~8"})
            continue
        if seed < -1:
            errors.append({"index": idx, "field": "seed", "reason": "seed 需为 -1（随机）或 >= 0"})
            continue
        if not (64 <= int(width) <= 4096) or not (64 <= int(height) <= 4096):
            errors.append({"index": idx, "field": "size", "reason": "宽高需在 64~4096"})
            continue
        if width % 8 or height % 8:
            width, height = (int(width) // 8) * 8, (int(height) // 8) * 8

        normalized.append({
            "index": idx, "name": name, "prompt": prompt,
            "negative": mg.get("negative") or "",
            "width": int(width), "height": int(height),
            "steps": steps, "cfg": cfg, "count": count, "seed": seed,
            "style": mg.get("style") or "写实",
            "enhance": bool(mg.get("enhance", True)),
            "orchestrator": mg.get("orchestrator") or "ollama",
            "polish": bool(mg.get("polish", False)),
            "template": tpl,
            "resolution": mg.get("resolution") or "",
            "ratio": str(mg.get("ratio") or "").replace("：", ":"),
        })

    if errors:
        head = "；".join("第%d条 %s：%s" % (e["index"] + 1, e["field"], e["reason"]) for e in errors[:5])
        more = " …等共 %d 条" % len(errors) if len(errors) > 5 else ""
        logger.warning("[batch] plan invalid errors=%s", json.dumps(errors[:50], ensure_ascii=False))
        raise ApiError("BATCH_PLAN_ITEMS_INVALID", "计划存在 %d 条校验失败任务：%s%s"
                       % (len(errors), head, more))

    batch_id = uid()
    base_sec = int(time.time())
    conn = get_conn()
    try:
        for it in normalized:
            p = json.dumps({
                "width": it["width"], "height": it["height"], "steps": it["steps"],
                "cfg": it["cfg"], "count": it["count"], "seed": it["seed"],
                "enhance": it["enhance"], "orchestrator": it["orchestrator"],
                "style": it["style"], "template": it["template"], "polish": it["polish"],
                "resolution": it["resolution"], "ratio": it["ratio"],
                "batch": {"id": batch_id, "name": plan_name, "on_failure": on_failure,
                          "index": it["index"], "total": len(normalized)},
            }, ensure_ascii=False)
            # created_at = base_sec + index*0.001（**浮点秒**）：
            #  · worker 消费 SQL 只读 created_at（ORDER BY priority DESC, created_at ASC），
            #    不解析 params → 计划内顺序只能靠 created_at 表达；
            #  · 严禁写毫秒时间戳（前端 fmtTime(created_at*1000) 会显示成错乱日期）。
            conn.execute(
                "INSERT INTO image_tasks(task_id, prompt, negative_prompt, params, source, status, type, "
                "created_at, next_attempt_at, batch_id, batch_name, client_token) "
                "VALUES(?,?,?,?,'local','queued','t2i_local',?,?,?,?,?)",
                (uid(), it["prompt"], it["negative"], p,
                 base_sec + it["index"] * 0.001, base_sec,
                 batch_id, plan_name, client_token or None))
        conn.commit()
    finally:
        conn.close()

    logger.info("[batch] enqueued batch_id=%s plan=%s total=%d on_failure=%s"
                % (batch_id, plan_name, len(normalized), on_failure))
    return ok({"batch_id": batch_id, "plan_name": plan_name,
               "total": len(normalized), "queued": len(normalized), "idempotent": False})


@api.get("/t2i/batch/{batch_id}")
async def t2i_batch_status(batch_id: str):
    """计划进度聚合（文档 §5.3）：counts + items（按 params.batch.index 排序 = JSON 顺序）。"""
    conn = get_conn()
    try:
        rows = fetch_all(conn, "SELECT * FROM image_tasks WHERE batch_id=? AND deleted_at IS NULL "
                         "ORDER BY created_at ASC", (batch_id,))
    finally:
        conn.close()
    rows = [row_to_dict(r) for r in (rows or [])]
    if not rows:
        raise ApiError("BATCH_NOT_FOUND", "批量计划不存在：%s" % batch_id)

    counts = {"queued": 0, "running": 0, "succeeded": 0, "failed": 0, "cancelled": 0}
    items = []
    for r in rows:
        st = r.get("status") or "queued"
        key = "running" if st in ("retrying", "processing") else st
        if key in counts:
            counts[key] += 1
        p = _jload(r.get("params"))
        bmeta = p.get("batch") or {}
        res = _jload(r.get("result"))
        img = _first_image_url(res.get("images"))
        items.append({
            "task_id": r.get("task_id"),
            "index": bmeta.get("index"),
            "name": bmeta.get("name") or r.get("batch_name") or "",
            "status": st,
            "progress": r.get("progress") or 0,
            "error_message": _norm_err_msg(r.get("error_message")),
            "result_url": img,
            "thumbnail_url": img,
            "created_at": r.get("created_at"),
            "started_at": r.get("started_at"),
            "finished_at": r.get("finished_at"),
        })
    items.sort(key=lambda d: d["index"] if isinstance(d["index"], int) else (1 << 30))

    fp = _jload(rows[0].get("params"))
    fb = fp.get("batch") or {}
    return ok({
        "batch_id": batch_id,
        "plan_name": rows[0].get("batch_name") or fb.get("name") or "",
        "on_failure": fb.get("on_failure") or "continue",
        "total": len(rows),
        "counts": counts,
        "items": items,
        "created_at": rows[0].get("created_at"),
    })


@api.post("/t2i/batch/{batch_id}/pause")
async def t2i_batch_pause(batch_id: str):
    """计划级暂停：剩余 queued → cancelled（running 不动，跑完当前这条）。

    幂等：重复调用 0 行受影响仍返回 ok。
    """
    conn = get_conn()
    try:
        exists = fetch_one(conn, "SELECT 1 FROM image_tasks WHERE batch_id=? LIMIT 1", (batch_id,))
        if not exists:
            raise ApiError("BATCH_NOT_FOUND", "批量计划不存在：%s" % batch_id)
        cur = conn.execute(
            "UPDATE image_tasks SET status='cancelled', error_message=? "
            "WHERE batch_id=? AND status='queued'", (_BATCH_PAUSE_MARK, batch_id))
        conn.commit()
        n = cur.rowcount if cur is not None else 0
    finally:
        conn.close()
    logger.info("[batch] pause batch_id=%s cancelled=%s", batch_id, n)
    return ok({"batch_id": batch_id, "paused": n})


@api.post("/t2i/batch/{batch_id}/resume")
async def t2i_batch_resume(batch_id: str):
    """计划级恢复：只复活「因暂停被取消」的条目，不误捞用户手动取消的。

    幂等：重复调用 0 行受影响仍返回 ok。
    """
    conn = get_conn()
    try:
        exists = fetch_one(conn, "SELECT 1 FROM image_tasks WHERE batch_id=? LIMIT 1", (batch_id,))
        if not exists:
            raise ApiError("BATCH_NOT_FOUND", "批量计划不存在：%s" % batch_id)
        cur = conn.execute(
            "UPDATE image_tasks SET status='queued', error_message=NULL, next_attempt_at=? "
            "WHERE batch_id=? AND status='cancelled' AND error_message=?",
            (int(time.time()), batch_id, _BATCH_PAUSE_MARK))
        conn.commit()
        n = cur.rowcount if cur is not None else 0
    finally:
        conn.close()
    logger.info("[batch] resume batch_id=%s restored=%s", batch_id, n)
    return ok({"batch_id": batch_id, "resumed": n})


@api.post("/translate")
async def translate_endpoint(req: Request):
    """多引擎提示词翻译（中↔英），供前端弹窗/编辑栏翻译对照。

    2026-09-21 重做：降级链 ollama(本地LLM, SD提示词感知) → argos(可选离线NMT)
    → dict(内置词库逐tag) → mymemory(网络兜底)，引擎与耗时随响应返回（前端徽标展示）。
    输入：{text, target?}  target: 'zh'(英→中，默认) / 'en'(中→英)。
    输出：{translated, engine, took_ms, cached, errors}。
    翻译是辅助功能：全链失败返回原文（不抛 4xx），errors 列明各引擎失败原因（不静默）。
    """
    try:
        b = await req.json()
    except Exception:
        b = {}
    text = (b.get("text") or "").strip()
    if not text:
        return ok({"translated": "", "engine": "none", "took_ms": 0, "cached": False, "errors": []})
    if len(text) > 2000:
        return ok({"translated": text, "engine": "none", "took_ms": 0, "cached": False,
                   "errors": ["text 超长（>2000 字符），已原样返回"]})
    target = (b.get("target") or "zh").strip().lower()
    if target not in ("zh", "en"):
        target = "zh"
    from features.prompt_translator import translate_prompt
    result = translate_prompt(text, target)
    return ok(result)

# -*- coding: utf-8 -*-
"""LLM 调用全量日志（旁路，绝不阻断模型调用主流程）。

设计契约（2026-09-17 新增，对应 P1 侧边栏「模型调用」诉求）：
  - 每次模型调用（在线 _call_online_llm / 本地 ollama_chat / 创意工坊 creative.llm）
    从开始到结束**一字不漏**记录：完整 prompt、思考过程、完整输出、错误、重试。
  - 落库 llm_call_logs（db.py ⑨号表）+ 全局 WS 频道 `llm-logs` 实时广播，
    前端右侧侧边栏订阅该频道实现「后端执行、前端实时可视化」，刷新后从
    GET /api/v1/llm-logs 拉历史恢复。
  - 旁路原则：本模块任何异常只 logger.warning 降级，绝不影响模型调用返回值
    （与能耗采样旁路同纪律）。
  - 流式 token 按 ~500ms 时间窗批量广播 + 落库，避免刷屏与高频写库。
  - parent_id 关联连续对话链（九域不合格 → 按建议追问重扩写）。
"""
import io
import json
import logging
import os
import time
import uuid

logger = logging.getLogger("manju.llm_logs")

_WS_CHANNEL = "llm-logs"

# 内存缓冲：log_id -> {"reasoning": [...], "content": [...], "_last_flush": ts}
_BUFFER = {}
_BUFFER_LOCK = __import__("threading").Lock()
_FLUSH_INTERVAL = 0.5  # 秒


def _uid():
    return uuid.uuid4().hex


def _broadcast(event, data):
    """向全局 llm-logs 频道广播（线程安全；失败只告警不阻断）。"""
    try:
        from realtime import publish
        publish(_WS_CHANNEL, event, data or {})
    except Exception as e:
        logger.warning("[llm_logs] WS broadcast failed event=%s err=%s", event, e)


def _persist(conn, sql, params):
    try:
        conn.execute(sql, params)
        conn.commit()
    except Exception as e:
        logger.warning("[llm_logs] db persist failed: %s", e)


def _flush_tokens(log_id):
    """把内存缓冲中的流式 token 批量落库（幂等：取走即清）。"""
    with _BUFFER_LOCK:
        buf = _BUFFER.get(log_id)
        if not buf:
            return
        reasoning = "".join(buf["reasoning"])
        content = "".join(buf["content"])
        buf["reasoning"] = []
        buf["content"] = []
        buf["_last_flush"] = time.time()
    try:
        from db import get_conn
        conn = get_conn()
        try:
            conn.execute(
                "UPDATE llm_call_logs SET reasoning_text = COALESCE(reasoning_text,'') || ?, "
                "output_text = COALESCE(output_text,'') || ?, updated_at=? WHERE id=?",
                (reasoning, content, int(time.time()), log_id))
            conn.commit()
        finally:
            conn.close()
    except Exception as e:
        logger.warning("[llm_logs] token flush failed: %s", e)


def start_llm_log(kind, op_label, project_id=None, parent_id=None, provider=None,
                  model=None, prompt="", op_key=None, meta=None):
    """开始一次模型调用：落库 running + WS 广播 start。返回 log_id；失败返回 None（不阻断）。"""
    log_id = _uid()
    now = int(time.time())
    base = (op_label or kind or "模型调用")
    # op_key 用于前端识别「重试/追问」同族记录：kind|project|去 #N 的标签
    if not op_key:
        import re as _re
        base_clean = _re.sub(r"#\d+", "", base).strip()
        op_key = "%s|%s|%s" % (kind or "other", project_id or "-", base_clean)
    try:
        from db import get_conn
        conn = get_conn()
        try:
            conn.execute(
                "INSERT INTO llm_call_logs (id, trace_id, kind, op_label, op_key, project_id, parent_id, "
                "provider, model, status, retry_count, prompt_text, meta_json, started_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,0,?,?,?,?)",
                (log_id, _uid(), kind or "other", base, op_key, project_id, parent_id,
                 provider, model, "running", prompt or "",
                 json.dumps(meta, ensure_ascii=False) if meta is not None else None, now, now))
            conn.commit()
        finally:
            conn.close()
    except Exception as e:
        logger.warning("[llm_logs] start persist failed: %s", e)
    _broadcast("start", {
        "id": log_id, "kind": kind or "other", "op_label": base, "op_key": op_key,
        "project_id": project_id, "parent_id": parent_id, "provider": provider,
        "model": model, "status": "running", "started_at": now,
    })
    with _BUFFER_LOCK:
        _BUFFER[log_id] = {"reasoning": [], "content": [], "_last_flush": time.time()}
    return log_id


def append_token(log_id, kind, text):
    """流式 token 追加：kind ∈ {'reasoning','content'}。缓冲 + 批量广播 + 落库。"""
    if not log_id or not text:
        return
    now = time.time()
    with _BUFFER_LOCK:
        buf = _BUFFER.get(log_id)
        if buf is None:
            return
        buf[kind].append(text)
        due = (now - buf["_last_flush"]) >= _FLUSH_INTERVAL
    # 批量广播（合并自上次广播以来的增量）
    _broadcast("token", {"id": log_id, "kind": kind, "text": text})
    if due:
        _flush_tokens(log_id)


def _emit_update(log_id, **fields):
    _broadcast("update", {"id": log_id, **fields})


def update_llm_log(log_id, status=None, error=None, model=None, duration_ms=None,
                   output=None, reasoning=None, provider=None, steps=None, meta=None):
    """结束/状态更新：落库 + WS 广播。output/reasoning 显式给则整体覆盖（非流式场景）。"""
    if not log_id:
        return
    try:
        from db import get_conn
        conn = get_conn()
        try:
            sets = []
            params = []
            if status:
                sets.append("status=?")
                params.append(status)
            if error is not None:
                sets.append("error_text=?")
                params.append(error)
            if model is not None:
                sets.append("model=?")
                params.append(model)
            if provider is not None:
                sets.append("provider=?")
                params.append(provider)
            if duration_ms is not None:
                sets.append("duration_ms=?")
                params.append(duration_ms)
            if output is not None:
                sets.append("output_text=?")
                params.append(output)
            if reasoning is not None:
                sets.append("reasoning_text=?")
                params.append(reasoning)
            if steps is not None:
                sets.append("steps_json=?")
                params.append(json.dumps(steps, ensure_ascii=False))
            if meta is not None:
                sets.append("meta_json=?")
                params.append(json.dumps(meta, ensure_ascii=False))
            if status in ("done", "failed"):
                sets.append("ended_at=?")
                params.append(int(time.time()))
            sets.append("updated_at=?")
            params.append(int(time.time()))
            params.append(log_id)
            conn.execute("UPDATE llm_call_logs SET " + ",".join(sets) + " WHERE id=?", params)
            conn.commit()
        finally:
            conn.close()
    except Exception as e:
        logger.warning("[llm_logs] update persist failed: %s", e)
    _emit_update(log_id, status=status, error=error, model=model, duration_ms=duration_ms,
                 provider=provider, meta=meta)
    if status in ("done", "failed"):
        # 终态前先 flush 内存缓冲中的流式 token，避免 500ms 窗口未到导致 token 丢失
        try:
            _flush_tokens(log_id)
        except Exception:
            pass
    if status == "done":
        _broadcast("done", {"id": log_id})
    elif status == "failed":
        _broadcast("failed", {"id": log_id, "error": error})


def mark_retry(log_id, msg=""):
    """标记一次重试（如引擎降级/指数退避重试）。retry_count+1 + WS 广播 retry。"""
    if not log_id:
        return
    try:
        from db import get_conn
        conn = get_conn()
        try:
            conn.execute(
                "UPDATE llm_call_logs SET retry_count = retry_count + 1, updated_at=? WHERE id=?",
                (int(time.time()), log_id))
            conn.commit()
            row = conn.execute("SELECT retry_count FROM llm_call_logs WHERE id=?", (log_id,)).fetchone()
            n = row["retry_count"] if row else 1
        finally:
            conn.close()
    except Exception as e:
        logger.warning("[llm_logs] retry persist failed: %s", e)
        n = 1
    _broadcast("retry", {"id": log_id, "retry_count": n, "msg": msg or ""})


# 步骤日志落库锁：log_event 可能被心跳线程/主线程并发调用，读改写需串行
_STEPS_LOCK = __import__("threading").Lock()


def _persist_steps(log_id, msg):
    """把一条业务步骤日志追加写入 llm_call_logs.steps_json（JSON 字符串数组）。

    2026-09-18 根治：此前 log_event 只 WS 广播不落库，刷新后 steps_json 恒空、
    侧边栏详情丢失全部后台执行步骤。旁路纪律：任何异常只 warning，不阻断。
    """
    try:
        from db import get_conn
        conn = get_conn()
        try:
            with _STEPS_LOCK:
                row = conn.execute(
                    "SELECT steps_json FROM llm_call_logs WHERE id=?", (log_id,)).fetchone()
                arr = []
                if row and row["steps_json"]:
                    try:
                        _parsed = json.loads(row["steps_json"])
                        arr = _parsed if isinstance(_parsed, list) else []
                    except Exception:
                        arr = []
                arr.append(msg)
                conn.execute(
                    "UPDATE llm_call_logs SET steps_json=?, updated_at=? WHERE id=?",
                    (json.dumps(arr, ensure_ascii=False), int(time.time()), log_id))
                conn.commit()
        finally:
            conn.close()
    except Exception as e:
        logger.warning("[llm_logs] log_event persist failed: %s", e)


def log_event(log_id, msg):
    """业务步骤日志（非 token 的结构化事件，如「开始生成设定总表」）。"""
    if not log_id:
        return
    _broadcast("log", {"id": log_id, "msg": msg})
    _persist_steps(log_id, msg)


def get_llm_log(log_id):
    try:
        from db import get_conn
        conn = get_conn()
        try:
            row = conn.execute(
                "SELECT * FROM llm_call_logs WHERE id=?", (log_id,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()
    except Exception as e:
        logger.warning("[llm_logs] get failed: %s", e)
        return None


def query_llm_logs(kind=None, project_id=None, status=None, parent_id=None,
                   limit=50, offset=0):
    """查询日志列表（时间倒序）。返回 [dict,...]；失败返回 []（不阻断）。"""
    try:
        from db import get_conn
        conn = get_conn()
        try:
            where = []
            params = []
            if kind:
                where.append("kind=?")
                params.append(kind)
            if project_id:
                where.append("project_id=?")
                params.append(project_id)
            if status:
                where.append("status=?")
                params.append(status)
            if parent_id:
                where.append("parent_id=?")
                params.append(parent_id)
            sql = "SELECT * FROM llm_call_logs"
            if where:
                sql += " WHERE " + " AND ".join(where)
            sql += " ORDER BY started_at DESC LIMIT ? OFFSET ?"
            params += [int(limit), int(offset)]
            rows = conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()
    except Exception as e:
        logger.warning("[llm_logs] query failed: %s", e)
        return []


def get_running_by_project(project_id, kinds=None):
    """当前项目进行中的调用（前端刷新恢复用）。"""
    kinds = kinds or []
    try:
        from db import get_conn
        conn = get_conn()
        try:
            where = ["project_id=?", "status='running'"]
            params = [project_id]
            if kinds:
                marks = ",".join("?" * len(kinds))
                where.append("kind IN (" + marks + ")")
                params += kinds
            rows = conn.execute(
                "SELECT * FROM llm_call_logs WHERE " + " AND ".join(where)
                + " ORDER BY started_at DESC", params).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()
    except Exception as e:
        logger.warning("[llm_logs] running query failed: %s", e)
        return []


def cleanup_orphan_buffers(keep_ids):
    """清理内存缓冲中已不在 keep_ids 的条目（防泄漏）。"""
    with _BUFFER_LOCK:
        for k in list(_BUFFER.keys()):
            if k not in keep_ids:
                _BUFFER.pop(k, None)

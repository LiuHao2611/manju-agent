# -*- coding: utf-8 -*-
"""步骤级实时进度发射器（设计文档 §4.2 统一规范落点）。

统一规范（§4.2）：
① 每个长任务唯一 trace_id（贯穿日志/WS/前端）
② 后端每完成一步，WS 推 task:{id}：{step, step_name, progress(0-1), model, log}
③ 前端任务卡：步骤列表(当前步高亮+已完成打勾) + 进度条(真实 progress) + 当前模型名 + 耗时 + 日志区
④ 任务结束：success/failed 明确状态 + 失败原因（不静默）

本模块为「单一事实来源」的进度引擎，纯函数、零业务依赖、线程安全：
- 通过 realtime.publish() 推 WS 事件（WS 不可用时自动 no-op，不破坏调用方逻辑）
- 可选把步骤快照持久化到 generation_tasks.steps_json（供前端轮询回显，避免 WS 丢帧缺进度）
- 支持注入 publish_fn 便于单测（机器判定，非零退出码）

REDUN-01：WS 不可用前端回退轮询；本引擎持久化 steps_json 即轮询回显数据源。
OPS：_persist 失败静默（不阻断主流程），符合「临时资源请求内释放/不阻断业务」。
"""
import json
import time
import uuid


def _default_publish(channel, event, data):
    # 延迟导入，避免 realtime 模块在极早期 import 时的循环依赖
    from realtime import publish
    publish(channel, event, data)


class ProgressEmitter:
    """统一步骤级进度发射器。

    :param task_id: 任务唯一 ID（关联 generation_tasks.task_id）
    :param channel: WS 通道，默认 task:{task_id}
    :param trace_id: 贯穿日志/WS/前端的链路 ID；缺省自动生成（uuid4，禁 hash）
    :param steps: 步骤名列表（顺序即推进顺序），如 ["组装 workflow","提交 ComfyUI","生成中","品控"]
    :param model: 当前调用模型名（可在 step() 中动态覆盖）
    :param db_persist: 是否把步骤快照持久化到 generation_tasks.steps_json
    :param publish_fn: 事件发送函数（测试可注入 fake 收集器）
    """

    def __init__(self, task_id, channel=None, trace_id=None, steps=None, model=None,
                 db_persist=True, publish_fn=None, on_log=None):
        self.task_id = task_id
        self.channel = channel or ("task:%s" % task_id)
        # 铁律：ID 用 uuid4，禁 hash()/random 生成链路 ID
        self.trace_id = trace_id or uuid.uuid4().hex
        self.model = model
        self.db_persist = db_persist
        self._publish = publish_fn or _default_publish
        # FIX #276：可选 on_log 回调。worker 注入后会把步骤/日志事件同时落到 generation_logs，
        # TaskCenter「实时日志」面板 + 后端日志都能看到每一步在做什么、是否报错。
        self.on_log = on_log
        self.steps = list(steps or [])
        self._cursor = -1          # 当前已完成/进行中的步骤索引
        self._progress_val = None  # 显式进度覆盖（None=按 cursor 自动算）
        self.log_lines = []
        self.status = "running"    # running / done / failed
        self.final_reason = None
        self.result = None
        self._started_at = int(time.time())
        self._ended_at = None

    # ---- 进度计算（0-1，真实来自后端推进，禁止前端假动画）----
    @property
    def progress(self):
        if self.status == "done":
            return 1.0
        if self._progress_val is not None:
            return round(max(0.0, min(1.0, float(self._progress_val))), 4)
        n = len(self.steps)
        if n == 0:
            return 0.0
        return round(max(0.0, min(1.0, (self._cursor + 1) / n)), 4)

    @property
    def elapsed_ms(self):
        end = self._ended_at or int(time.time())
        return int((end - self._started_at) * 1000)

    # ---- 内部：构造 payload 并推送 ----
    def _payload(self, event, log=""):
        return {
            "trace_id": self.trace_id,
            "task_id": self.task_id,
            "step": self._cursor,
            "step_name": self.steps[self._cursor] if 0 <= self._cursor < len(self.steps) else None,
            "steps": list(self.steps),
            "progress": self.progress,
            "model": self.model,
            "log": log,
            "meta": getattr(self, "_last_meta", None),
            "status": self.status,
            # CLOSE/UI 一致性：done() 时已写入 self.result（产物链接），必须透出给前端，
            # 否则前端 onEvent('completed') 收到 data.result_url 为空会误判「产物缺失」→ 假失败。
            "result": self.result,
            "result_url": self.result,
            "elapsed_ms": self.elapsed_ms,
            "ts": int(time.time()),
        }

    def _emit(self, event, log=""):
        try:
            self._publish(self.channel, event, self._payload(event, log=log))
        except Exception:
            # WS 不可用 / publish 异常：绝不阻断主流程（REDUN/OPS）
            pass

    def _persist(self):
        if not self.db_persist:
            return
        try:
            import db as _db
            conn = _db.get_conn()
            try:
                conn.execute(
                    "UPDATE generation_tasks SET steps_json=? WHERE task_id=?",
                    (json.dumps({
                        "cursor": self._cursor,
                        "steps": self.steps,
                        "status": self.status,
                        "progress": self.progress,
                        "model": self.model,
                        "log": self.log_lines[-30:],
                        "trace_id": self.trace_id,
                        "reason": self.final_reason,
                    }, ensure_ascii=False), self.task_id))
                conn.commit()
            finally:
                conn.close()
        except Exception:
            # 持久化失败静默（不阻断业务）
            pass

    # FIX #276：可选把步骤/日志事件同时落到 generation_logs（worker 注入 on_log 回调即可启用）。
    # 写库失败/无回调均静默，不阻断主流程（OPS 原则）。
    def _write_log(self, level, msg):
        if not msg or not self.on_log:
            return
        try:
            self.on_log(level, msg)
        except Exception:
            pass

    # ---- 公开 API ----
    def start(self, log="任务开始"):
        """任务开始：推送 start 事件 + 持久化。"""
        self.status = "running"
        self._started_at = int(time.time())
        self._write_log("info", log)
        self._emit("start", log=log)
        self._persist()
        return self

    def step(self, index=None, name=None, model=None, log="", progress=None, meta=None):
        """推进到一步（步骤级真实进度）。

        :param index: 指定步索引；缺省=下一步（cursor+1）
        :param name: 动态重命名当前步（允许运行时决定步名）
        :param model: 当前步调用的模型名（覆盖默认 model）
        :param log: 该步日志（进入日志区）
        :param progress: 显式进度覆盖（0-1）；缺省按 cursor 自动算
        :param meta: 该步附加结构化信息（如本次实际使用的模板/模型/节点/参数 render_plan），
                     随 step 事件透出，供前台可视化后台生成过程。
        """
        if index is not None:
            self._cursor = int(index)
        else:
            self._cursor += 1
        if name and 0 <= self._cursor < len(self.steps):
            self.steps[self._cursor] = name
        if model:
            self.model = model
        if progress is not None:
            self._progress_val = progress
        if log:
            self.log_lines.append(log)
        if meta is not None:
            self._last_meta = meta
        # FIX #276：步骤事件落库（无论 log 是否为空都写一行步骤标签，用户能看到「步骤 1/4 组装 workflow」）
        step_label = self.steps[self._cursor] if 0 <= self._cursor < len(self.steps) else (name or "步骤")
        step_msg = log if log else "步骤 %d/%d：%s" % (self._cursor + 1, len(self.steps), step_label)
        self._write_log("info", step_msg)
        self._emit("step", log=log)
        self._persist()
        return self

    def step_by_name(self, name, model=None, log="", progress=None):
        """按步名推进（步名须在 self.steps 内；不在则 no-op）。

        用于「条件性后期」场景（如 P5 合成仅在开启 TTS/BGM/字幕时才列入步骤）：
        调用方无需关心动态步骤列表的索引，避免硬编码索引错位导致的假进度（§9 红线）。
        """
        if name not in self.steps:
            return self
        return self.step(index=self.steps.index(name), name=name,
                         model=model, log=log, progress=progress)

    def log(self, msg):
        """追加一条日志（推 log 事件，不入步骤计数）。"""
        self.log_lines.append(msg)
        self._write_log("info", msg)
        self._emit("log", log=msg)
        return self

    def done(self, result=None, log="任务完成"):
        """任务成功：推送 completed 事件 + 进度置 1。"""
        self.status = "done"
        self.result = result
        self._ended_at = int(time.time())
        self._progress_val = 1.0
        self._write_log("info", log)
        self._emit("completed", log=log)
        self._persist()
        return self

    def fail(self, reason, log=None):
        """任务失败：推送 failed 事件 + 失败原因（不静默，CLOSE-04 精神）。"""
        self.status = "failed"
        self.final_reason = reason
        self._ended_at = int(time.time())
        msg = log or ("失败：%s" % reason)
        self.log_lines.append(msg)
        self._write_log("error", msg)
        self._emit("failed", log=msg)
        self._persist()
        return self

    def snapshot(self):
        """当前步骤快照（供前端轮询/调试读取）。"""
        return {
            "trace_id": self.trace_id,
            "task_id": self.task_id,
            "steps": list(self.steps),
            "cursor": self._cursor,
            "progress": self.progress,
            "model": self.model,
            "status": self.status,
            "log": list(self.log_lines[-30:]),
            "reason": self.final_reason,
            "elapsed_ms": self.elapsed_ms,
        }

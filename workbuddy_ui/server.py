# -*- coding: utf-8 -*-
"""
WorkBuddy 本地版 server —— 静态前端 + playbook/专家静态数据 + 官方协议 API stub

2026-10-18 迁移至主项目 workbuddy_ui/：
  - 静态前端根目录 = workbuddy_ui/app（原 .tmp/refs/workbuddy_web/local）
  - stub 数据 = workbuddy_ui/stub_data；日志 = workbuddy_ui/logs/
  - 由 web_app.py（8099）自动拉起，创意工坊「创作工作台」Tab 以 iframe 嵌入
启动：python workbuddy_ui/server.py  （默认端口 8900，WB_LOCAL_PORT 可覆盖）
"""
import os
import io
import json
import re
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, unquote, parse_qs, quote
import urllib.request

_acp_extra = {}  # cid -> 待推送给活跃 SSE 连接的新事件列表（POST 发送消息后追加 AI 回复）
_last_active_cid = ""  # 最近一次活动的会话 cid（根路径文件系统 RPC 无 cid 时回退用）
_ark_last = {}  # cid -> 最近一次已提交 ark 的用户消息（去重防重复调用）
_acp_session_load_seen = {}  # cid -> threading.Event（POST session/load 时置位；历史 SSE 等它再推，避免事件早于前端 history replay 被丢弃）
_ark_inflight = {}  # cid -> True（ark 调用进行中，SSE GET 需要保持长连接等回复实时推送）
_acp_hist_fresh = {}  # cid -> time.time()（POST session/load 置位：首次 GET 才推全量历史，轮询不重复推）
_acp_pushed_count = {}  # cid -> 已推给前端的 assistant 消息数（轮询 GET 只推增量，避免历史重复渲染）
_acp_pushed_ts = {}  # cid -> 最近一次推 assistant 的时间（重推兜底用：extra 丢失/pushed 虚高时 30s 间隔重推全量）
_acp_sent_ok = {}  # cid -> 最近一次 SSE 事件成功写出时间（30s 兜底重推判断用：已成功推过且 <60s 不重推，
                   # 避免前端已渲染后重推 replay 双路径重复渲染——实测 reload 后"赛跑赛跑"重复根因）
_acp_last_post = {}  # cid -> 最近一次 session/prompt 时间（GET 分支区分"POST 后轮询"与"URL 直开/reload"）
_ark_wd_fired = {}  # cid -> True（watchdog 已推超时错误并落库；POST 线程见它即放弃正常回复，避免错误被覆盖）

# ===== 实时回合状态（前端 wbLiveStream 补丁经 /_wb/live/<cid> 轮询消费）=====
# 背景：官方 ACP 渲染管线在本离线复刻里未被激活（打开会话不发 session/load → 适配器未绑定 →
# agent_thought_chunk / agent_message_chunk 全部无人消费，界面只剩"已处理 Ns / 等待云端响应…"）。
# 因此把同一份流式增量并行镜像到这里，前端按官方 DOM 结构（.cr-reasoning / .cr-collapse）渲染。
_live_turn = {}  # cid -> {"thought": str, "answer": str, "done": bool, "msgId", "requestId", "ts"}


def _live_append(cid, kind, txt):
    """把流式增量镜像到实时回合状态（与 ACP 事件同源同序，供前端轮询渲染）。"""
    try:
        t = _live_turn.get(cid)
        if not isinstance(t, dict):
            t = {"thought": "", "answer": "", "done": False, "msgId": "", "requestId": "", "ts": time.time()}
            _live_turn[cid] = t
        t[kind] = (t.get(kind) or "") + txt
        t["ts"] = time.time()
    except Exception:
        pass


def _live_finish(cid):
    try:
        t = _live_turn.get(cid)
        if isinstance(t, dict):
            t["done"] = True
            t["ts"] = time.time()
    except Exception:
        pass


def _wb_replay_hist_after_load(cid):
    """session/load 之后补推历史（刷新/直开页面"暂无对话记录"的根因修复）。

    实测时序（acp_debug.log）：刷新会话时前端先建 SSE GET，再发 initialize，再发 session/load，
    **此后不再发起新的 GET**（连接被 keepalive 持有）。而历史只在 GET 分支推送，那次 GET 早于
    session/load，前端 sessionConfigs 尚未绑定（listener 未装上），重放事件全被丢弃，且
    _acp_pushed_count 已判"推过"→ 之后不再重推 → 页面永远空白。

    这里在 session/load 响应发出后把历史重放进 _acp_extra，由正在 hold 的 SSE 连接立刻 flush；
    重放事件的 messageId 与 stub json 一致（幂等），重复重放不会重复渲染。

    发送流程也会发 session/load（initialize→session/load→session/new→prompt），那种情况历史由
    常规增量通道处理，本次跳过，避免与新回合事件交错（用 _acp_last_post 时间窗判定）。
    """
    try:
        if time.time() - (_acp_last_post.get(cid) or 0) < 0.3:
            return
        with open(os.path.join(ROOT, "stub_chat", cid + ".json"), encoding="utf-8") as fh:
            msgs = (json.load(fh) or {}).get("messages") or []
        if not msgs:
            return
        evs = Handler._acp_replay_events(None, cid, msgs, int(time.time() * 1000))
        if not evs:
            return
        # 注：不再把历史回填进 _acp_extra——GET SSE 分支已对每条连接确定性全量重放历史，
        # 回填会在 _send_sse_events 的 hold 循环里被二次 flush 造成整段历史双渲染；实时回复
        # 由 _push_ark_reply 写入 _acp_extra 并经 hold 循环增量下发，互不干扰。
        _acp_pushed_count[cid] = sum(1 for m in msgs if m.get("role") == "assistant")
        _acp_pushed_ts[cid] = time.time()
    except Exception:
        pass


# ============ ACP 实时流事件构造（流式推送与一次性推送共用同一套结构）============
# 【关键·深度思考卡不碎片化】同一段（reasoning/text）的每个增量 chunk 必须用**同一个 messageId**：
# 前端 appendAgentContentChunk 以 writer 表 p.get(type, messageId) 定位合并段落索引 s，仅 s>=0 时
# A$n 才 text+=n 合并，否则 push 新建段（=新增一张"深度思考"卡）。messageId 每块都不同 → 每块一张卡
# （用户截图碎片化根因）。故同一段固定用 msg_id，不同段靠 type（reasoning/text）区分。
def _acp_emit(cid, evs):
    """把新事件追加到该会话待推送队列（SSE GET 轮询/长连接据此下发）。"""
    if not evs:
        return
    obj = _acp_extra.setdefault(cid, {"ts": time.time(), "events": []})
    if not isinstance(obj, dict) or "events" not in obj:
        obj = {"ts": time.time(), "events": list(obj) if isinstance(obj, list) else []}
        _acp_extra[cid] = obj
    obj["ts"] = time.time()
    obj["events"].extend(evs)


def _acp_open_events(cid, rid, u_id, user_text, skill_refs, ts):
    """回合开启：session_info_update(planning) + user_message_chunk(isMeta，建立 currentRequest)。"""
    evs = [
        {"jsonrpc": "2.0", "method": "session/update", "params": {
            "sessionId": cid,
            "update": {"sessionUpdate": "session_info_update",
                       "_meta": {"codebuddy.ai": {"mode": "stream", "status": "planning"}}},
            "_meta": {"timestamp": ts - 2000}}},
        {"jsonrpc": "2.0", "method": "session/update", "params": {
            "sessionId": cid,
            "update": {"sessionUpdate": "user_message_chunk",
                       "content": {"type": "text", "text": user_text},
                       "messageId": u_id or rid,
                       "status": "completed",
                       "_meta": {"codebuddy.ai": {"requestId": rid, "messageId": u_id or rid,
                                                  "conversationRequestId": u_id or rid, "isMeta": True}}},
            "_meta": {"timestamp": ts - 1500}}},
    ]
    if skill_refs:
        evs.extend(_skill_tool_events(cid, rid, skill_refs, ts - 1000))
    return evs


def _acp_close_events(cid, rid, ts):
    """回合收尾：usage_update + 顶层 session/endTurn + session_info_update(completed)。"""
    return [
        {"jsonrpc": "2.0", "method": "session/update", "params": {
            "sessionId": cid,
            "update": {"sessionUpdate": "usage_update", "size": 16384, "used": 512},
            "_meta": {"timestamp": ts + 9000}}},
        {"jsonrpc": "2.0", "method": "session/endTurn", "params": {
            "sessionId": cid, "stopReason": "end_turn",
            "_meta": {"codebuddy.ai": {"requestId": rid}}}},
        {"jsonrpc": "2.0", "method": "session/update", "params": {
            "sessionId": cid,
            "update": {"sessionUpdate": "session_info_update",
                       "_meta": {"codebuddy.ai": {"status": "completed"}}},
            "_meta": {"timestamp": ts + 9200}}},
    ]


def _acp_thought_ev(cid, text, msg_id, rid, ts):
    """一段"深度思考"增量（messageId 恒定 → 合并进同一折叠卡）。"""
    return {"jsonrpc": "2.0", "method": "session/update", "params": {
        "sessionId": cid,
        "update": {"sessionUpdate": "agent_thought_chunk",
                   "content": {"type": "text", "text": text},
                   "messageId": msg_id,
                   "_meta": {"codebuddy.ai": {"requestId": rid}}},
        "_meta": {"timestamp": ts}}}


def _acp_message_ev(cid, text, msg_id, rid, ts):
    """一段正文增量（messageId 恒定 → 合并进同一条助手正文）。"""
    return {"jsonrpc": "2.0", "method": "session/update", "params": {
        "sessionId": cid,
        "update": {"sessionUpdate": "agent_message_chunk",
                   "content": {"type": "text", "text": text},
                   "messageId": msg_id,
                   "_meta": {"codebuddy.ai": {"requestId": rid}}},
        "_meta": {"timestamp": ts}}}


def _push_ark_reply(cid, reply, msg_id=None, u_id=None, user_text="", reasoning="", skill_refs=None):
    ts = int(time.time() * 1000)
    # 回复 messageId 与 json 持久化一致（cid-ark-reply-<ts>）：前端按 messageId 幂等渲染，
    # 同一条回复在"历史渲染(json)"与"extra 实时推送"两条路径下不重复显示、不被旧值覆盖
    msg_id = msg_id or (cid + "-ark-reply-" + str(ts))
    extra_obj = _acp_extra.setdefault(cid, {"ts": time.time(), "events": []})
    if not isinstance(extra_obj, dict) or "events" not in extra_obj:
        extra_obj = {"ts": time.time(), "events": list(extra_obj) if isinstance(extra_obj, list) else []}
        _acp_extra[cid] = extra_obj
    extra_obj["ts"] = time.time()
    extra = extra_obj["events"]
    # 注意：不推 user_message_chunk —— 实测推了它会让前端进入"按 id 关联等待"状态，
    # 回复（agent_message_chunk）因 id 无法关联而一直不渲染（页面停留在"思考中"）。
    # 用户消息由前端发送时乐观渲染，历史/轮询不重复推 user 事件；重复渲染由 index.html 去重补丁兜底。
    # content：官方协议（acp-Chn_in5q.js J schema）content 是单对象联合（text/image/audio/
    # resource_link/resource），**不含 reasoning 类型、不是数组**——数组或 reasoning type 会让
    # 前端 SDK Zod 校验失败（console "Error handling notification"），事件被丢弃（思考区不渲染）。
    # reasoning 走 ACP 独立的 agent_thought_chunk 事件（content 单 text 块，文本=思考内容，
    # 官方 schema：gi 联合含 agent_thought_chunk，前端 accumulator 渲染"深度思考"折叠区）。
    reasoning = (reasoning or "").strip()
    # requestId 统一用 u_id（用户消息 id，与 POST session/prompt 响应 messageId 一致）：
    # 前端 currentRequest 由 POST 响应的 messageId（=conv_req_id=u_msg_id）建立，后续事件
    # （thought/message/endTurn）的 requestId 必须与其一致才能 complete-request 完成该轮——
    # 不一致时新会话首条消息永久"等待云端响应"（实测 1m42s 卡死，回复已落库但前端不渲染）。
    rid = u_id or msg_id or (cid + "-rid")
    # 回合开启信号（对齐 delta 已验证成功序列 L1128）：前端在 mode=cloud 下显示"等待云端响应…"，
    # 必须收到 session_info_update{mode:stream,status:planning} 才进入实时流处理（渲染后续事件）；
    # extra 缺它 → 新会话首条消息永久"等待云端响应"（实测 37s/1m42s 卡死，回复已落库不渲染）。
    # 幂等：turn 开启信号对已有会话无副作用（前端按状态机幂等处理）。
    # 回合开启：planning + user_message_chunk(isMeta 建立 currentRequest) + 可选技能卡（复用统一构造）。
    extra.extend(_acp_open_events(cid, rid, u_id, user_text, skill_refs, ts))
    # 思考过程折叠卡（官方 reasoning 折叠组件，用户截图"深度思考/思考内容与结果分开折叠"同款 UI）：
    # agent_thought_chunk 事件（content 单 text 块，文本=模型真实 reasoning）→ 前端
    # appendAgentContentChunk("reasoning") 渲染 cr-reasoning 折叠卡（标题"深度思考"，
    # 展开显示完整推理文本）。经逆向 main-BydZbC0-.js 核对官方实际行为（2026-10-19 复核）：
    # ① thought 置于 message 之前（本实现顺序）官方可用。request 关联由前序 user_message_chunk
    #   （isMeta+requestId）经 bindProtocolRequestId 把 requestId→currentRequestId 建立，thought/
    #   message 同带该 requestId 即命中同一 request（顺序无关）；且 appendAgentContentChunk
    #   （L4355004）在首个 agent 事件即 a.assistantMessage||={...} 创建助手消息，reasoning/text
    #   段均追加进同一 content 数组 → 思考卡正确渲染且有内容。旧注释"thought 须在 message 之后"
    #   与官方实际行为不符，已据 bundle 源码更正。
    # ② tool_call(kind=think) 也能渲染卡（标题"深度思考"）但 content 数组不被 appendToolCall
    #    转为正文文本 → 卡内容空（实测 TEXT_LEN=4）；故实时路径弃 tool_call、改推 agent_thought_chunk。
    # ③ 历史 replay 不推 thought（官方历史会话打开时无"深度思考"折叠区，实测官方旧会话
    #    2111333733399867392 仅 cr-agent 正文 + cr-collapse"已完成 Ns"过程卡）——思考区仅
    #    实时路径保留。
    # 已加载技能 markdown 通告（前台可见兜底）：离线重建前端 cr-agent__content 无工具卡槽，
    # use_skill 工具卡无法渲染（Playwright 抓 DOM 已证实），故把「已加载技能 + 描述」前置进
    # 助手正文 markdown（引用块），保证前台可见、语义对齐官方"已加载xx技能，等描述"截图。
    # 注意：仅作用于本次渲染的 content 块，不污染入参 reply（存储的 reply 保持干净，历史重放
    # 由 _acp_replay_events / JSONL 各自再次注入，避免重复）。
    _notice = _skill_notice_md(skill_refs) if skill_refs else ""
    full_text = (_notice + reply) if _notice else reply

    # ===== 流式推送：思考(thinking)先、正文(answer)后，均按 chunk 增量推送 =====
    # 官方前端 applyUpdate 对 agent_thought_chunk 调 appendAgentContentChunk("reasoning",chunk)、
    # 对 agent_message_chunk 调 appendAgentContentChunk("text",chunk)，逐块把 content.text 累加进
    # 同一 segment（A$n 合并：a.text+=n；合并条件 lps(_meta) 为 undefined——本推送 _meta 仅含
    # codebuddy.ai.requestId、无 contentFilterNotice，故 lps 返回 undefined，mps(prev,undefined)
    # 恒为 true → 同类型 chunk 持续合并成单段），前端逐字渲染"深度思考"卡与正文。
    # 每个 chunk 携带一致 requestId=rid，经 bindProtocolRequestId 绑定到 user_message_chunk
    # （isMeta+requestId 已建立 currentRequest）创建的当前请求；thought/message 顺序不影响绑定
    # （currentRequestId 在 user chunk 时已就绪）。采用官方顺序：先 thought 流式填充、后 message
    # 流式填充。可见流式由 _send_sse_events 的「逐事件 flush + 30ms 间隔」天然提供（一次 GET
    # 拿到全部 chunk 即按 30ms 间隔逐条推前端），后端无需 sleep 制造延迟。
    def _chunkify(text, size=10):
        text = text or ""
        return [text[i:i + size] for i in range(0, len(text), size)] if text else []

    thought_parts = _chunkify(reasoning)      # 推理：先
    answer_parts = _chunkify(full_text)        # 正文：后
    # ★ 关键（修复"深度思考"碎片化成 N 张卡）：同一段的每个 chunk 必须用**同一个 messageId**。
    # 前端 appendAgentContentChunk 用 writer 表 p.get(type, messageId) 定位要合并的段落索引 s；
    # 仅当 s>=0 时 A$n 才 a.text+=n 合并，否则 i.push() 新建段（=新卡）。messageId 每个 chunk 都不同
    # → s 恒 -1 → 每个 chunk 一张"深度思考"卡（用户截图碎片化根因）。故 thought 全用 msg_id、
    # 正文全用 msg_id（同段同 id，A$n 合并条件 mps 通过）；thought/message 类型不同 → 各自成段，
    # 最终一条助手消息 = 一张"深度思考"卡 + 一段正文。
    for i, ch in enumerate(thought_parts):
        extra.append(_acp_thought_ev(cid, ch, msg_id, rid, ts + 100 + i * 10))
    # 正文（结果）流式
    for i, ch in enumerate(answer_parts):
        extra.append(_acp_message_ev(cid, ch, msg_id, rid, ts + 1000 + i * 10))
    # usage + 轮次结束（complete-request 收尾：推理段与正文段封口）
    extra.extend(_acp_close_events(cid, rid, ts))


_ark_watchdog_started = False
_ark_wd_lock = threading.Lock()

def _ark_watchdog():
    """ark 调用兜底 watchdog：超过 130s 未返回则强制推错误，避免前端无限"等待云端响应"。
    130s 与 ark_config timeout=110 配套：复杂问题模型深度思考/长生成需要充足时间（官方实测 2m18s），
    超时才报错，绝不无限等待。"""
    while True:
        time.sleep(5)
        now = time.time()
        _cfg_t = int((_load_stub("ark_config") or {}).get("timeout") or 110)
        for cid, start in list(_ark_inflight.items()):
            if now - start > _cfg_t + 15:
                _ark_wd_fired[cid] = True
                try:
                    _push_ark_reply(cid, "在线模型调用超时（>%ds），已中断，请稍后重试。" % _cfg_t)
                except Exception:
                    pass
                # 兜底持久化：SSE 可能断连，错误写进 json 供前端轮询 GET 渲染（杜绝无限等待）
                try:
                    _now_ms = int(time.time() * 1000)
                    _sp = os.path.join(ROOT, "stub_chat", cid + ".json")
                    if os.path.exists(_sp):
                        with open(_sp, encoding="utf-8") as _fh:
                            _ch = json.load(_fh)
                        _ms = _ch.setdefault("messages", [])
                        _err_txt = "在线模型调用超时（>%ds），已中断，请稍后重试。" % _cfg_t
                        _has_err = any((m.get("content") or "").startswith("在线模型调用超时")
                                       for m in _ms if m.get("role") == "assistant")
                        if not _has_err:
                            _ms.append({"role": "assistant",
                                        "content": _err_txt,
                                        "ts": _now_ms, "id": cid + "-wd-err",
                                        "requestId": cid + "-u-wd"})
                            with open(_sp, "w", encoding="utf-8") as _fh:
                                json.dump(_ch, _fh, ensure_ascii=False, indent=1)
                except Exception:
                    pass
                try:
                    with open(os.path.join(LOG_DIR, "acp_debug.log"), "a", encoding="utf-8") as _df:
                        _df.write(time.strftime("%H:%M:%S") + " WATCHDOG_FIRE cid=%s elapsed=%.0f cfg_timeout=%s\n" % (
                            cid, now - start, _cfg_t))
                except Exception:
                    pass
                try:
                    _ark_inflight.pop(cid, None)
                except Exception:
                    pass

def _ensure_ark_watchdog():
    global _ark_watchdog_started
    with _ark_wd_lock:
        if not _ark_watchdog_started:
            _ark_watchdog_started = True
            threading.Thread(target=_ark_watchdog, daemon=True).start()

def _call_ark(cid, user_text, u_msg_id=None, skill_refs=None):
    """调用在线大模型（Volces ark Responses API），生成 AI 回复并推送给活跃 SSE 连接。"""
    _ensure_ark_watchdog()
    _ark_inflight[cid] = time.time()
    try:
        return _call_ark_inner(cid, user_text, u_msg_id, skill_refs)
    finally:
        _ark_inflight.pop(cid, None)


_FENCE_RE = re.compile(r"```([^\n`]*)[ \t]*\r?\n(.*?)\r?\n?```", re.S)
_FILE_REQ_RE = re.compile(
    r"(输出|导出|生成|保存|写成|另存|下载|存成|弄成|做成|给\s*我|发\s*我)[^。！？\n]{0,16}?"
    r"(文件|文本文档|文本|txt|md|csv|json|MD|TXT)", re.I)
_FNAME_RE = re.compile(r"([\w\u4e00-\u9fa5\-]+\.(?:txt|md|csv|json|py|js|html))", re.I)
# 模型"自我免责"与"请你自己保存"的元信息行：落盘前剔除，避免写进成品文件。
# 实测样本（会话 20835792583812173）：
#   "由于当前聊天环境无法直接发送文件，我为你生成了完整小说内容。你可以复制下方文字，
#    粘贴到记事本中，保存为 `.txt` 文件即可。"
# 以及结尾 "以上约 780 字，如需我调整情节、风格或字数，随时告诉我。"
_META_LINE_RE = re.compile(
    r"(无法[^\n]{0,40}(发送|上传|附件|下载))"
    r"|((复制|粘贴)[^\n]{0,30}(记事本|保存为|文本文件))"
    r"|(聊天环境[^\n]{0,30}(不支持|无法))"
    r"|(^以上[^\n]{0,200}(如需|随时|需要))"
    r"|(^全文[^\n]{0,200}(如需|随时))", re.M)
_TITLE_RE = re.compile(r"《([^》]{1,40})》")


def _pick_ext(user_text, default=".txt"):
    """从用户原话里挑目标扩展名（"最终输出txt文件给我" → .txt；"导出csv" → .csv）。"""
    low = (user_text or "").lower()
    for key, ext in (("markdown", ".md"), ("csv", ".csv"), ("json", ".json"),
                     ("md", ".md"), ("txt", ".txt"), ("文本", ".txt")):
        if key in low:
            return ext
    return default


def _fmt_size(n):
    """字节数 → 人类可读（12.6 KB）。用于产物链接后缀，让用户确认"文件真的有内容"。"""
    try:
        n = float(n)
    except Exception:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (int(n), unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0
    return ""


# 旧版纯文本落盘提示（历史数据里已存在）。仅匹配位于正文末尾的那一条。
_OLD_NOTE_RE = re.compile(
    r"\n*（已为你写入文件：([^）]+?)，可在「本次会话产物」面板打开或下载）\s*$")


def _file_note_md(cid, files):
    """生成「已生成文件」提示（markdown 真链接），替代原纯文本提示。

    背景（实测用户反馈"没看到文件啊"，会话 20835792586250365）：原提示是纯文本
    "...可在「本次会话产物」面板打开或下载"，但右侧面板默认停在「新建标签页」落地页
    （只有「打开浏览器 / 查看工作空间」两个入口），用户不点进去就什么都看不到 →
    体感"文件消失"。这里改成真正的 <a> 链接：指向 download 路由（附件响应
    Content-Disposition: attachment，点击即下载、页面不跳转），正文里立刻可见可点。
    """
    if not files:
        return ""
    rows = []
    for n in files:
        rel = str(n or "").strip().lstrip("/")
        if rel.startswith("workspace/"):
            rel = rel[len("workspace/"):]
        if not rel:
            continue
        name = rel.rsplit("/", 1)[-1]
        url = "/api/session/artifacts/download?sessionId=%s&path=%s" % (
            quote(cid or ""), quote(rel))
        try:
            size = _fmt_size(os.path.getsize(_fs_map_path(cid, rel)))
        except Exception:
            size = ""
        rows.append("- 📄 [%s](%s)%s" % (name, url, ("　`%s`" % size) if size else ""))
    if not rows:
        return ""
    return ("\n\n---\n\n📎 **以下文件已保存到工作区（点击文件名下载）**\n\n"
            + "\n".join(rows)
            + "\n\n> 也可点右上角「查看工作空间」在线查看文件内容。")


def _strip_file_fences(text, streaming=False):
    """剔除回复正文里"整份文件内容"的 ```围栏块——官方设计不在对话流里内联展开整份文件。

    识别规则：围栏 info 串（``` 与首个换行之间）含带扩展名的文件名（_FNAME_RE 命中）即视为
    "落盘文件的完整内容"块，整块移除；纯代码示例围栏（info 无文件名，如 ```python）保留。
    文件本体已由 _materialize_file_blocks 落盘 + tool_call(edit) 登记产物面板，对话里只保留摘要
    正文 + 末尾紧凑文件链接（_file_note_md）/ 官方内联文件 chip，对齐官方"小卡片引用文件"而非
    "把整份 md 摊成 .cr-code-like-box 占版"（用户截图 6353 字占版根因）。

    streaming=True 时不做空行收敛/首尾 strip，保证 clean 文本前缀稳定、可增量下发（流式路径用）。
    """
    if not text or "```" not in text:
        return text
    out = []
    last = 0
    for m in _FENCE_RE.finditer(text):
        info = (m.group(1) or "")
        if _FNAME_RE.search(info):
            out.append(text[last:m.start()])
            last = m.end()
    out.append(text[last:])
    result = "".join(out)
    # 处理未闭合的文件围栏（流式中围栏还没收到结尾 ```）：从最后一个"```<文件名>\n"起到末尾剔除
    if "```" in result:
        _tail = None
        for m in re.finditer(r"```([^\n`]*)[ \t]*\r?\n", result):
            if _FNAME_RE.search(m.group(1) or ""):
                _tail = m.start()
        if _tail is not None:
            result = result[:_tail]
    if streaming:
        return result
    return re.sub(r"\n{3,}", "\n\n", result).strip()


def _normalize_note_md(cid, content, files=None):
    """把历史数据里的纯文本落盘提示改写为可点击链接（幂等；历史重放/迁移共用）。

    三种情形：
      ① 末尾是旧版纯文本提示 → 用 _file_note_md 重建为链接；
      ② 没有提示但消息登记了 files → 追加链接（老会话补链）；
      ③ 已经是新版链接（含 download 关键字）→ 原样返回，避免重复追加。
    """
    if not content:
        return content
    # 先剔除"整份文件内容"围栏块：官方不在对话里内联展开整份文件（.cr-code-like-box 占版），
    # 只留摘要正文 + 末尾紧凑文件链接。存储的 content 保留原样，仅展示层清洗。
    content = _strip_file_fences(content)
    if not content:
        # 正文全是文件围栏被清空 → 至少保留紧凑文件链接，避免出现空回复
        return _file_note_md(cid, files) if files else content
    m = _OLD_NOTE_RE.search(content)
    if m:
        names = [p.strip() for p in m.group(1).split("、") if p.strip()]
        rels = [n[len("/workspace/"):] if n.startswith("/workspace/") else n for n in names]
        return content[:m.start()] + _file_note_md(cid, rels)
    if files and "/api/session/artifacts/download" not in content:
        return content + _file_note_md(cid, files)
    return content


def _normalize_content_obj(cid, content):
    """对 jsonl 快照里的 message content 归一化落盘提示（无变更时原样返回同一对象）。

    content 两种形态（实证 jsonl）：
      dict  {"type":"text","text":...}                              —— 纯正文消息
      list  [{"contentType":"reasoning",...},{"contentType":"text"} —— 带深度思考的消息
    只改写 text 块，reasoning 块不动。
    """
    if isinstance(content, dict):
        txt = content.get("text")
        if isinstance(txt, str) and (content.get("type") == "text"
                                     or content.get("contentType") == "text"):
            nt = _normalize_note_md(cid, txt)
            if nt != txt:
                d = dict(content)
                d["text"] = nt
                return d
        return content
    if isinstance(content, list):
        out = []
        changed = False
        for b in content:
            nb = _normalize_content_obj(cid, b)
            if nb is not b:
                changed = True
            out.append(nb)
        return out if changed else content
    return content


def _materialize_file_blocks(cid, user_text, reply):
    """把模型回复里"本该落成文件"的内容真正写进 workspace（后端落盘 + 产物面板登记）。

    背景（实测会话 20835792423635446 / 20835792583812173）：用户要求"最终输出txt文件给我"，
    但 stub_data/ark_config.json 里 use_tools=False / tools=[] —— 模型手上没有任何写文件工具；
    核查 app/stub_chat/<cid>/workspace 实测为**空目录（0 个文件）**，用户永远拿不到文件。

    两条路径：
      ① 回复里有 ```围栏代码块 → 每块落一个文件（沿用原逻辑）。
      ② 回复是**纯段落文本、没有围栏**（实测 20835792583812173 就是这样：892 字小说正文，
         行内只有 `**《时光里的告白》**` 强调）→ 原实现直接 return []，一个文件都不写。
         这里补第二条路径：剔除模型的免责/客套行后，把整段正文落成单个文件，
         文件名优先取用户指定名 → 正文《标题》 → output.<ext>。
    两条路径都复用官方 WriteFile 链路（_handle_fs_rpc），落盘 + 下发 tool_call(edit) 事件。
    """
    if not reply:
        return []
    if not _FILE_REQ_RE.search(user_text or ""):
        return []
    blocks = _FENCE_RE.findall(reply or "")
    _name_from_user = None
    _mu = _FNAME_RE.search(user_text or "")
    if _mu:
        _name_from_user = _mu.group(1)
    written = []
    if not blocks:
        # ② 无围栏：整段正文落盘。先剔除"无法发送文件/请复制保存"这类元信息行。
        _kept = [ln for ln in (reply or "").split("\n") if not _META_LINE_RE.search(ln)]
        _body = "\n".join(_kept).strip()
        if len(_body) < 20:
            return []
        _ext = _pick_ext(user_text)
        if _name_from_user:
            _fname = _name_from_user
        else:
            _mt = _TITLE_RE.search(_body) or _TITLE_RE.search(reply or "")
            if _mt:
                _base = re.sub(r'[\\/:*?"<>|\s]+', "", _mt.group(1))[:40]
                _fname = (_base or "output") + _ext
            else:
                _fname = "output" + _ext
        if _fname.lower().endswith(".txt"):
            # 纯文本成品里不应残留 markdown 强调符号与分隔线
            _body = _body.replace("**", "")
            _body = "\n".join(ln for ln in _body.split("\n") if ln.strip() not in ("---", "***", "___"))
            _body = _body.strip()
        try:
            _handle_fs_rpc(cid, "WriteFile", {"path": _fname, "content": _body + "\n"})
            written.append(_fname)
        except Exception as _we:
            try:
                with open(os.path.join(LOG_DIR, "acp_debug.log"), "a", encoding="utf-8") as _df:
                    _df.write(time.strftime("%H:%M:%S") + " FILE_MATERIALIZE_ERR cid=%s name=%s err=%s\n" % (
                        cid, _fname, str(_we)[:120]))
            except Exception:
                pass
        blocks = []
    for _idx, (_info, _body) in enumerate(blocks):
        if len((_body or "").strip()) < 2:
            continue
        fname = None
        _mf = _FNAME_RE.search(_info or "")
        if _mf:
            fname = _mf.group(1)
        elif _name_from_user:
            if len(blocks) == 1:
                fname = _name_from_user
            else:
                fname = _name_from_user.rsplit(".", 1)[0] + "-" + str(_idx + 1) + "." + _name_from_user.rsplit(".", 1)[1]
        else:
            _ext = ".md" if (_info or "").strip().lower() in ("md", "markdown") else ".txt"
            fname = ("output-" + str(_idx + 1) if len(blocks) > 1 else "output") + _ext
        try:
            _handle_fs_rpc(cid, "WriteFile", {"path": fname, "content": (_body or "").rstrip() + "\n"})
            written.append(fname)
        except Exception as _we:
            try:
                with open(os.path.join(LOG_DIR, "acp_debug.log"), "a", encoding="utf-8") as _df:
                    _df.write(time.strftime("%H:%M:%S") + " FILE_MATERIALIZE_ERR cid=%s name=%s err=%s\n" % (
                        cid, fname, str(_we)[:120]))
            except Exception:
                pass
    if written:
        try:
            with open(os.path.join(LOG_DIR, "acp_debug.log"), "a", encoding="utf-8") as _df:
                _df.write(time.strftime("%H:%M:%S") + " FILE_MATERIALIZE cid=%s files=%s\n" % (cid, ",".join(written)))
        except Exception:
            pass
    return written


def _call_ark_inner(cid, user_text, u_msg_id=None, skill_refs=None):
    # socket 级硬超时兜底：urllib timeout 只作用于单次 socket 读操作，若上游长时间
    # 不返回字节（TCP 挂起），read 阶段可无限阻塞；这里用全局 socket 默认超时保证
    # 任何网络调用在超时阈值内必然抛异常（watchdog 130s 是第二道保险）。
    try:
        import socket as _socket
        _socket.setdefaulttimeout(int((_load_stub("ark_config") or {}).get("timeout") or 110))
    except Exception:
        pass
    cfg = _load_stub("ark_config") or {}
    api_key = (cfg.get("api_key") or "").strip()
    endpoint = cfg.get("endpoint") or "https://ark.cn-beijing.volces.com/api/v3/responses"
    model = (cfg.get("model") or "").strip()
    timeout = int(cfg.get("timeout") or 60)
    if not api_key or not model:
        _push_ark_reply(cid, "在线模型未配置（stub_data/ark_config.json），请检查 api_key 与 model。")
        return
    # 多轮上下文：历史消息（最近 12 条）+ 本次用户消息
    chat = {"messages": []}
    stub_path = os.path.join(ROOT, "stub_chat", cid + ".json")
    try:
        with open(stub_path, encoding="utf-8") as fh:
            chat = json.load(fh)
    except OSError:
        chat = {"messages": []}
    # 兜底（2026-10-18）：补发/重试路径可能不传 u_msg_id，若直接生成新 id，assistant 的
    # requestId 会与用户消息不一致 → 历史 replay 无法配对，页面停在骨架屏（实测）。
    # 正常 POST session/prompt 会带 u_msg_id，此处仅兜底取最近一条用户消息的 requestId。
    if not u_msg_id:
        for _m in reversed(chat.get("messages") or []):
            if _m.get("role") != "assistant":
                u_msg_id = _m.get("requestId") or _m.get("id")
                break
    # 清洗：前端虚拟列表把新用户消息与历史消息合并渲染在同一节点，
    # 补丁提取的 user_text 可能拼接了末尾的历史 user 消息文本，这里去掉该后缀
    hist_user_texts = [str(m.get("content") or "").strip() for m in (chat.get("messages") or [])
                       if m.get("role") != "assistant" and str(m.get("content") or "").strip()]
    cleaned = user_text
    for h in sorted(hist_user_texts, key=len, reverse=True):
        if len(h) >= 6 and cleaned.endswith(h) and len(cleaned) > len(h) + 1:
            cleaned = cleaned[:-len(h)].strip()
            break
    user_text = cleaned or user_text
    input_blocks = []
    # 技能上下文（对齐官方）：把本次 @引用 的技能说明并入 system 提示，模型据此响应
    _sys_text = cfg.get("system_prompt") or ""
    if skill_refs:
        try:
            _sk_ctx = _build_skill_context(skill_refs)
        except Exception:
            _sk_ctx = ""
        if _sk_ctx:
            _sys_text = (_sys_text + "\n\n" + _sk_ctx).strip()
    if _sys_text:
        input_blocks.append({"type": "message", "role": "system",
                             "content": [{"type": "input_text", "text": _sys_text}]})
    for m in (chat.get("messages") or [])[-12:]:
        role = "assistant" if m.get("role") == "assistant" else "user"
        text = (m.get("content") or "").strip()
        if not text:
            continue
        ctype = "output_text" if role == "assistant" else "input_text"
        input_blocks.append({"type": "message", "role": role, "content": [{"type": ctype, "text": text}]})
    input_blocks.append({"type": "message", "role": "user", "content": [{"type": "input_text", "text": user_text}]})
    # ===== 提前计算消息 id / requestId（流式推送与持久化共用同一 id，避免 messageId 不一致）=====
    _now0 = int(time.time() * 1000)
    msg_id = cid + "-ark-reply-" + str(_now0)
    u_id = u_msg_id or (cid + "-u-" + str(_now0))
    rid = u_id
    # 本回合实时状态（供前端 /_wb/live/<cid> 轮询渲染"深度思考 + 正文"；官方渲染管线在
    # 本离线复刻里未被激活，详见 index.html wbLiveStream 补丁注释）。新回合开始即重置。
    _live_turn[cid] = {"thought": "", "answer": "", "done": False,
                       "msgId": msg_id, "requestId": rid, "ts": time.time()}
    # 回合开启事件先推：前端据此建立当前请求（user_message_chunk isMeta）并进入实时流；
    # 随后每个 ark 增量即时推送 → 思考/正文都"边生成边显示"，而非等模型全部生成后一次性蹦出。
    _acp_emit(cid, _acp_open_events(cid, rid, u_id, user_text, skill_refs, _now0))

    body = {"model": model, "stream": True, "input": input_blocks}
    if cfg.get("use_tools") and cfg.get("tools"):
        body["tools"] = cfg["tools"]
    # reply/reasoning 必须在 try 之前初始化（异常路径也要能落库）。
    reply = ""
    reasoning = ""
    # ===== 增量聚合（节流）=====
    # 实测 ark 每秒下发 50~80 条 delta（一次长回复 4000+ 条）。若"1 条 delta = 1 条 ACP 事件"，
    # 下发循环每事件 sleep 会直接把吞吐压到 ~100 条/s 以下，前端看到的就是"憋到最后一股脑蹦出"。
    # 官方观感是"逐字打字机"，按 70ms/48 字聚合下发即可：事件量降 5~10 倍，视觉上仍是连续流式。
    _tp_buf = []
    _mp_buf = []
    _t_flush = [0.0]
    _m_flush = [0.0]
    _m_clean_len = [0]  # 已下发的"清洗后正文"长度：正文按 _clean_stream(reply) 增量下发，剔除文件内容围栏块
    _FLUSH_GAP = 0.07
    _FLUSH_CHARS = 48

    def _flush_dbg(kind, n):
        """诊断：记录每次增量下发的时刻/类型/字数，用于判定"一次性蹦出"是模型吐字分布
        还是服务端攒批（前端 300ms 采样实测 body 会在某一点一次性跳到全量）。"""
        try:
            with open(os.path.join(LOG_DIR, "ark_delta.log"), "a", encoding="utf-8") as _dfh:
                _dfh.write("%.3f cid=%s kind=%s n=%d inflight=%s\n" % (
                    time.time(), cid, kind, n, bool(_ark_inflight.get(cid))))
        except Exception:
            pass

    def _flush_buf(kind, force=False):
        _now_f = time.time()
        if kind == "t":
            if not _tp_buf:
                return
            if not force and _now_f - _t_flush[0] < _FLUSH_GAP and sum(len(x) for x in _tp_buf) < _FLUSH_CHARS:
                return
            _txt = "".join(_tp_buf)
            _tp_buf[:] = []
            _t_flush[0] = _now_f
            if _txt:
                _flush_dbg("thought", len(_txt))
                _live_append(cid, "thought", _txt)
                _acp_emit(cid, [_acp_thought_ev(cid, _txt, msg_id, rid, int(_now_f * 1000))])
        else:
            if not _mp_buf:
                return
            if not force and _now_f - _m_flush[0] < _FLUSH_GAP and sum(len(x) for x in _mp_buf) < _FLUSH_CHARS:
                return
            _mp_buf[:] = []
            _m_flush[0] = _now_f
            # 正文按"剔除文件内容围栏后的清洗文本"增量下发：模型把整份文件塞进 ```文件名 围栏时，
            # 不在对话里逐字展开成大代码块（官方为紧凑文件引用）。_clean_stream 前缀稳定，按
            # _m_clean_len 记录已下发长度，只推新增后缀；围栏闭合后再推其后正文，不丢字。
            _clean = _strip_file_fences(reply, streaming=True)
            _delta = _clean[_m_clean_len[0]:]
            if _delta:
                _flush_dbg("answer", len(_delta))
                _live_append(cid, "answer", _delta)
                _acp_emit(cid, [_acp_message_ev(cid, _delta, msg_id, rid, int(_now_f * 1000))])
                _m_clean_len[0] = len(_clean)

    try:
        req = urllib.request.Request(endpoint, data=json.dumps(body).encode("utf-8"),
                                     headers={"Authorization": "Bearer " + api_key,
                                              "Content-Type": "application/json",
                                              "Accept": "text/event-stream"},
                                     method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            # 流式读 ark SSE（已实测事件名）：
            #   response.reasoning_summary_text.delta → 思考增量（push agent_thought_chunk）
            #   response.output_text.delta          → 正文增量（push agent_message_chunk）
            # 每读到一个增量立即 emit：SSE 长连接（_send_sse_events 增量 flush）实时下发给前端，
            # 真·逐字流式（不是等模型全部生成再切块）。总时长 deadline 兜底防挂起。
            _dl = time.time() + timeout
            for _raw in resp:
                if time.time() > _dl:
                    raise _socket.timeout("ark total timeout (>%ss)" % timeout)
                _line = _raw.decode("utf-8", "replace").strip()
                if not _line.startswith("data:"):
                    continue
                _d = _line[5:].strip()
                if not _d:
                    continue
                if _d == "[DONE]":
                    break
                try:
                    _j = json.loads(_d)
                except Exception:
                    continue
                _t = _j.get("type") or ""
                if _t == "response.reasoning_summary_text.delta":
                    _delta = _j.get("delta") or ""
                    if _delta:
                        reasoning += _delta
                        _tp_buf.append(_delta)
                        _flush_buf("t")
                elif _t == "response.output_text.delta":
                    _delta = _j.get("delta") or ""
                    if _delta:
                        _flush_buf("t", True)  # 正文开始前先推走思考尾巴，保证"先思考后正文"顺序
                        reply += _delta
                        _mp_buf.append(_delta)
                        _flush_buf("m")
                elif _t == "response.completed":
                    break
        # 收尾：把缓冲里剩下的增量全部推走（否则末尾几个字要等下一次连接才显示）
        _flush_buf("t", True)
        _flush_buf("m", True)
        reply = (reply or "").strip() or "（模型未返回内容）"
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode("utf-8", "ignore")[:300]
        except Exception:
            detail = ""
        reply = "在线模型调用失败（HTTP " + str(e.code) + "）：" + (detail or str(e))[:200]
        _flush_buf("t", True)
        _flush_buf("m", True)
        _acp_emit(cid, [_acp_message_ev(cid, reply, msg_id, rid, int(time.time() * 1000))])
    except Exception as e:
        reply = "在线模型调用失败：" + str(e)[:200]
        _flush_buf("t", True)
        _flush_buf("m", True)
        _acp_emit(cid, [_acp_message_ev(cid, reply, msg_id, rid, int(time.time() * 1000))])
    # 双保险：清洗后的 user_text 若已在该会话历史中（重发/拼接还原），跳过持久化与推送。
    # 注意：不能用线程开头的 chat 快照判断——ark 调用耗时期间 json 可能已被其他线程写入
    # （实测并发下拼接消息"你好三标签测试"清洗为"你好"后仍重复落库），必须重读最新 json。
    # POST 分支已立即落库用户消息：这里检测到 existing 时只跳过 user 追加（不 return——
    # 若 return 会让 ark 回复不落库，复杂问题 ark 慢期间 watchdog 已写错误、正常回复丢失）。
    user_persisted = False
    try:
        with open(stub_path, encoding="utf-8") as _fh:
            _latest = json.load(_fh)
        existing_users = [str(m.get("content") or "").strip() for m in (_latest.get("messages") or [])
                          if m.get("role") != "assistant" and str(m.get("content") or "").strip()]
        if user_text in existing_users:
            user_persisted = True
    except Exception:
        pass
    # watchdog 已判超时并推错误（_ark_wd_fired 置位）→ 放弃本次正常回复，避免错误后被正常回复覆盖。
    # 注意：不能再用 "cid not in _ark_inflight" 判断——ark 自身超时/异常时 _call_ark 的 finally
    # 会清 inflight（watchdog 未必触发），此时失败回复必须照常落库，否则前端"已完成但无内容"
    # （实测 20835792252126522：ark 466s 未返回、watchdog 0 次触发、回复不落库只留 user 消息）。
    if _ark_wd_fired.get(cid):
        return
    _ark_wd_fired.pop(cid, None)
    # 用户要"输出文件"但模型无写文件工具（use_tools=False）→ 把回复里的文件块真正落盘，
    # 复写 reply 追加提示（流式 chunk 与落库正文保持一致，重载后不串味）。
    try:
        _written_files = _materialize_file_blocks(cid, user_text, reply)
    except Exception:
        _written_files = []
    if _written_files:
        _note = _file_note_md(cid, _written_files)
        reply = reply + _note
        _acp_emit(cid, [_acp_message_ev(cid, _note, msg_id, rid, int(time.time() * 1000))])
    # 关键时序修复：先持久化（历史渲染数据源），再清空本 cid 的 extra 缓存，最后才推最新回复。
    # 原实现 extra 缓存 300s 且 messageId 固定 → 新连接 poll extra 会把旧回复事件推给前端，
    # 前端按 messageId 幂等后仍显示旧内容（实测"复读机"：两次"你好"都显示 09:18 旧回复）。
    # 清空后 extra 只含本次回复；新连接历史渲染（json 全量）与 extra 用同一 messageId（前端幂等，不重复）。
    # msg_id/u_id/now_ms 已在前方计算（流式推送与持久化共用同一 id；此处不再重算，避免
    # 流式 chunk 的 messageId 与落库 assistant.id 不一致 → 重载后重复/错位）。
    now_ms = _now0
    try:
        try:
            with open(stub_path, encoding="utf-8") as _fh:
                chat = json.load(_fh)
        except OSError:
            # 新会话：stub_chat/*.json 尚不存在（会话由 POST /console/as/conversations/ 创建），
            # 直接新建消息数组；原实现把 FileNotFoundError 一并吞掉导致新会话消息永不落库
            # （前端只有乐观消息 + thinking，SSE 无历史可推 → "思考中"永不结束）
            chat = {"messages": []}
        msgs = chat.setdefault("messages", [])
        if not user_persisted:
            _um = {"role": "user", "content": user_text, "ts": now_ms, "id": u_id,
                   "requestId": u_id}
            if skill_refs:
                _um["skills"] = [[s, n] for s, n in skill_refs]
            msgs.append(_um)
        # doneTs：回复**结束**时刻。ts 记的是开始时刻（user.ts+1），只写 ts 会让历史重放算不出
        # 真实耗时——实测刷新后状态行显示"已完成 2m26s"（= 重放时刻 - 原始开始时刻）。
        msgs.append({"role": "assistant", "content": reply, "ts": now_ms + 1,
                     "doneTs": int(time.time() * 1000), "id": msg_id,
                     "requestId": u_id, "reasoning": reasoning or None,
                     # 本轮落盘的文件（相对 workspace）。历史重放据它补发 tool_call(edit)，
                     # 否则刷新后「本次会话产物」面板会清空（artifactRepo 只在实时事件里登记）。
                     "files": _written_files or None})
        with open(stub_path, "w", encoding="utf-8") as fh:
            json.dump(chat, fh, ensure_ascii=False, indent=1)
        # 同步写 JSONL 快照（前端打开会话走 /v2/as/netdrive/cloudagent-config/download 下载渲染）。
        # 思考区：官方 converter（VG builtin:reasoning）按 contentType:"reasoning" 块转换 →
        # collapse 折叠组件（title="深度思考"，默认折叠）——jsonl 的 assistant 消息 content 必须为
        # 数组（[reasoning 块, text 块]），converter 才渲染折叠区；独立 thought 事件行在快照路径
        # 不被 converter 识别（实测 reload 无思考区根因）。
        jl_path = stub_path[:-5] + ".jsonl"
        rows = []
        for i, m in enumerate(msgs):
            kind = "user_message_chunk" if m.get("role") != "assistant" else "agent_message_chunk"
            _c = m.get("content", "")
            # 落盘提示 → 可点击文件链接（历史渲染走 jsonl 快照，这里必须同样归一化，
            # 否则刷新后仍显示不可点的旧纯文本提示）
            if m.get("role") == "assistant" and (m.get("files") or "已为你写入文件" in str(_c)):
                _c = _normalize_note_md(cid, _c, m.get("files"))
            _rs = m.get("reasoning")
            # 已加载技能 markdown 通告（前台可见兜底，同 _push_ark_reply / _acp_replay_events）：
            # 离线重建前端 cr-agent__content 无工具卡槽，use_skill 卡不渲染，故前置进助手正文
            # markdown。技能引用挂在紧邻的用户消息 skills 字段上，此处取前一条 user 消息注入。
            if m.get("role") == "assistant" and i > 0:
                _prev_skills = (msgs[i - 1] or {}).get("skills") or []
                if _prev_skills:
                    _prev_notice = _skill_notice_md(_prev_skills)
                    if _prev_notice:
                        _c = _prev_notice + (_c or "")
            if m.get("role") == "assistant" and _rs:
                _c_block = [{"contentType": "reasoning", "text": _rs},
                            {"contentType": "text", "text": _c}]
            else:
                _c_block = {"type": "text", "text": _c}
            rows.append({"jsonrpc": "2.0", "method": "session/update", "params": {
                "sessionId": cid,
                "update": {"sessionUpdate": kind,
                           "content": _c_block,
                           "messageId": m.get("id") or (cid + "-m" + str(i)), "status": "completed"},
                "_meta": {"timestamp": m.get("ts", now_ms)}}})
            # 技能卡片（jsonl 快照/下载渲染路径）：用户消息带技能引用时，紧随其后写 use_skill 行
            if m.get("role") != "assistant" and m.get("skills"):
                rows.extend(_skill_tool_events(cid, m.get("id") or (cid + "-m" + str(i)),
                                               m.get("skills"), m.get("ts", now_ms)))
        rows.append({"jsonrpc": "2.0", "method": "session/endTurn", "params": {
            "sessionId": cid,
            "stopReason": "end_turn",
            "_meta": {"codebuddy.ai": {"requestId": cid + "-end"}},
            "id": cid + "-end"}})
        with open(jl_path, "w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass
    # 回合收尾（usage + endTurn + completed）：正文/思考已在流式过程中逐块推送，这里只补收尾信号。
    # 不 pop extra——未被前端消费的增量由后续 GET 继续下发（messageId 幂等合并，不重复），
    # 避免前端未连上 SSE 时丢失流式内容。
    _acp_emit(cid, _acp_close_events(cid, rid, _now0))
    # 实时回合状态收尾（前端补丁据此把"深度思考"折叠卡切到 completed/collapsed，与官方一致）
    _live_finish(cid)


# ── E2B 文件系统 RPC（本地落盘实现）────────────────────────────────────────
# 产出来源：agent 通过 filesystem.Filesystem/WriteFile 把生成文件写进 /workspace，
# 前端 artifactRepo 据 tool_call(edit) 事件把该文件登记为「本次会话产物」。
# 原实现把除 ListDir 外的 RPC 全部返回 {}（静默吞写 → 文件从不落盘）。
# 本实现把 /workspace 映射到 stub_chat/<cid>/workspace/ 真实写入磁盘（后端落盘），
# 并在 WriteFile 时下发 tool_call(edit) 事件让前端口产物面板正常展示。
def _ws_dir(cid):
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", cid or "x")
    d = os.path.join(ROOT, "stub_chat", safe, "workspace")
    os.makedirs(d, exist_ok=True)
    return d


def _fs_map_path(cid, p):
    """把 /workspace/foo 或 /workspace 安全映射到 stub_chat/<cid>/workspace/foo（_ws_dir 已含 workspace）。"""
    p = (p or "").lstrip("/")
    # E2B 工作区根恒为 /workspace：_ws_dir 已指向 .../workspace，故前导 "workspace/" 或
    # 裸 "workspace" 都当作根去掉（裸 "workspace" 表示工作区根目录本身）。
    if p == "workspace" or p.startswith("workspace/"):
        p = p[len("workspace"):].lstrip("/")
    target = os.path.normpath(os.path.join(_ws_dir(cid), p))
    base = os.path.realpath(_ws_dir(cid))
    rp = os.path.realpath(target)
    if rp != base and not rp.startswith(base + os.sep):
        raise ValueError("path escapes workspace: " + str(p))
    return target


def _artifact_ctypes(ext):
    """扩展名 → artifact contentType（前端 dds() 依据 contentType/扩展名判定展示形态）。"""
    ext = (ext or "").lower()
    if ext in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg"):
        return "image"
    if ext in (".txt", ".md", ".markdown", ".csv", ".tsv", ".log", ".json", ".yml", ".yaml"):
        return "text"
    if ext in (".py", ".js", ".ts", ".html", ".htm", ".css", ".sh", ".sql", ".xml", ".toml"):
        return "code"
    return "file"


_ART_TEXT_EXT = {".txt", ".md", ".markdown", ".csv", ".tsv", ".log", ".json", ".yml",
                 ".yaml", ".py", ".js", ".ts", ".html", ".htm", ".css", ".sh", ".sql",
                 ".xml", ".toml", ".ini", ".conf"}


def _ws_list_files(cid):
    """递归列出会话 workspace 下的真实文件：[(相对路径, 绝对路径, 字节数, mtime_ms)]。

    产物面板（右侧「本次会话产物」）的唯一数据源就是磁盘上的 workspace —— 这里读盘而非
    读内存登记表，保证"面板里看到的 = 磁盘上真实存在的"，不会出现虚报产物。
    """
    base = _ws_dir(cid)
    out = []
    for root, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(files):
            if name.startswith("."):
                continue
            fp = os.path.join(root, name)
            try:
                st = os.stat(fp)
            except OSError:
                continue
            rel = os.path.relpath(fp, base).replace(os.sep, "/")
            out.append((rel, fp, st.st_size, int(st.st_mtime * 1000)))
    out.sort(key=lambda x: x[3])
    return out


def _artifact_items(cid):
    """把 workspace 文件投影成前端 artifactRepo / CloudFileManager 要求的 artifact 结构。

    结构契约（app/assets/main-*.js 实证，NKe/JFn/dds）：
      type(非空串) + uri(非空串，/workspace/xxx 可被 XFn 归一为 agent://workspace/xxx)
      + title|name + size(number) + contentType + text(可选内容) + createdAt/updatedAt(number ms)
    任一必填缺失 → JFn 返回 null → 前端把该项丢弃（面板依旧空白）。
    """
    items = []
    for rel, fp, size, mtime in _ws_list_files(cid):
        name = rel.rsplit("/", 1)[-1]
        ext = os.path.splitext(name)[1].lower()
        text = ""
        if ext in _ART_TEXT_EXT and size <= 400000:
            try:
                with open(fp, encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
            except OSError:
                text = ""
        try:
            import mimetypes
            mime = mimetypes.guess_type(name)[0] or "text/plain"
        except Exception:
            mime = "text/plain"
        items.append({
            "type": "file",
            "uri": "/workspace/" + rel,
            "name": name,
            "title": name,
            "size": size,
            "contentType": _artifact_ctypes(ext),
            "mimeType": mime,
            "text": text,
            "createdAt": mtime,
            "updatedAt": mtime,
            "url": "/api/session/artifacts/download?sessionId=%s&path=%s" % (quote(cid or ""), quote(rel)),
            "_meta": {"codebuddy.ai": {"sourceTool": "write_to_file", "toolName": "write_to_file"}},
        })
    return items


def _artifact_tool_ev(cid, rid, rel, ts, idx=0, prefix="file"):
    """构造 artifactRepo 可登记的 tool_call(edit) 事件（历史重放路径专用）。

    前端 ingestUpdate 契约（app/assets/main-*.js 实证）：
      sessionUpdate 必须是 tool_call / tool_call_update；toolCallId 非空；
      toolName 取 _meta["codebuddy.ai/toolName"] 或 title 首词；
      filePath 取 rawInput.file_path；且 (toolName ∈ 写文件工具集 或 kind==="edit")；
      status === "completed" 时才 recordFile()。缺任一项 → 产物面板不登记。
    """
    wspath = str(rel)
    if not wspath.startswith("/workspace"):
        wspath = "/workspace/" + wspath.lstrip("/")
    return {"jsonrpc": "2.0", "method": "session/update", "params": {
        "sessionId": cid,
        "update": {
            "sessionUpdate": "tool_call",
            "toolCallId": "artifact-%s-%s-%d" % (cid, prefix, idx),
            "title": "write_to_file",
            "name": "write_to_file",
            "toolName": "write_to_file",
            "kind": "edit",
            "status": "completed",
            "rawInput": {"file_path": wspath},
            "_meta": {"codebuddy.ai": {"toolName": "write_to_file",
                                       "requestId": rid or (cid + "-artifact")}},
        },
        "_meta": {"timestamp": ts}}}


def _handle_fs_rpc(cid, method, body):
    try:
        b = json.loads(body.decode("utf-8", "ignore") or "{}") if isinstance(body, (bytes, bytearray)) else (body or {})
    except Exception:
        b = {}
    if method in ("ListDir", "List"):
        if cid == "20835792403794032":
            try:
                with open(os.path.join(LOG_DIR, "art_e2e.log"), "a") as _f:
                    _f.write(time.strftime("%H:%M:%S") + " LISTDIR cid=%s path=%s\n" % (cid, b.get("path") or b.get("directory") or "/workspace"))
            except Exception:
                pass
        p = b.get("path") or b.get("directory") or "/workspace" or "/"
        target = _fs_map_path(cid, p)
        base = os.path.realpath(_ws_dir(cid))
        entries = []
        if os.path.isdir(target):
            for name in sorted(os.listdir(target)):
                fp = os.path.join(target, name)
                # 前端 CloudFileManager/E2B list 需要 type 为枚举字符串或数字：
                # FILE_TYPE_FILE(=1) / FILE_TYPE_DIR(=2) / FILE_TYPE_DIRECTORY；小写 "file"/"directory" 不被识别会被丢弃。
                ftype = "FILE_TYPE_DIRECTORY" if os.path.isdir(fp) else "FILE_TYPE_FILE"
                rel = os.path.relpath(os.path.realpath(fp), base).replace(os.sep, "/")
                full = ("/workspace/" + rel) if rel not in (".", "") else "/workspace"
                entries.append({"name": name, "type": ftype, "path": full,
                                "size": os.path.getsize(fp) if os.path.isfile(fp) else 0})
        return {"entries": entries}
    if method in ("WriteFile", "Write"):
        p = b.get("path") or b.get("file_path") or ""
        if not p:
            return {"error": "missing path"}
        content = b.get("content") or ""
        enc = (b.get("encoding") or "utf-8").lower()
        if enc in ("base64",):
            import base64
            data = base64.b64decode(content)
        else:
            data = content.encode("utf-8")
        fp = _fs_map_path(cid, p)
        os.makedirs(os.path.dirname(fp) or _ws_dir(cid), exist_ok=True)
        with open(fp, "wb") as fh:
            fh.write(data)
        # 下发 tool_call(edit) 事件 → 前端 artifactRepo.ingestUpdate 记录为「本次会话产物」
        ts = int(time.time() * 1000)
        wspath = p if p.startswith("/workspace") else "/workspace/" + p.lstrip("/")
        ev = {"jsonrpc": "2.0", "method": "session/update", "params": {
            "sessionId": cid,
            "update": {
                "sessionUpdate": "tool_call",
                "toolCallId": "artifact-" + cid + "-" + str(ts),
                "title": "write_to_file",
                "name": "write_to_file",
                "toolName": "write_to_file",
                "kind": "edit",
                "status": "completed",
                "rawInput": {"file_path": wspath},
                "_meta": {"codebuddy.ai": {"toolName": "write_to_file", "requestId": cid + "-artifact"}},
            },
            "_meta": {"timestamp": ts}}}
        _extra = _acp_extra.setdefault(cid, {"ts": time.time(), "events": []})
        if not isinstance(_extra, dict):
            _extra = {"ts": time.time(), "events": list(_extra) if isinstance(_extra, list) else []}
            _acp_extra[cid] = _extra
        _extra["events"].append(ev)
        _extra["ts"] = time.time()
        if cid == "20835792403794032":
            try:
                with open(os.path.join(LOG_DIR, "art_e2e.log"), "a") as _f:
                    _f.write(time.strftime("%H:%M:%S") + " WRITE cid=%s events=%d tcid=%s\n" % (cid, len(_extra["events"]), ev["params"]["update"]["toolCallId"]))
            except Exception:
                pass
        return {"bytesWritten": len(data)}
    if method in ("ReadFile", "Read"):
        p = b.get("path") or b.get("file_path") or ""
        fp = _fs_map_path(cid, p)
        if os.path.isfile(fp):
            with open(fp, "rb") as fh:
                data = fh.read()
            import base64
            return {"content": base64.b64encode(data).decode("ascii"), "encoding": "base64"}
        return {"content": "", "encoding": "utf-8"}
    if method in ("Remove", "RemoveFile", "Delete", "RemoveDir"):
        p = b.get("path") or b.get("file_path") or ""
        fp = _fs_map_path(cid, p)
        if os.path.isfile(fp):
            os.remove(fp)
        elif os.path.isdir(fp):
            import shutil
            shutil.rmtree(fp, ignore_errors=True)
        return {}
    if method in ("MakeDir", "Mkdir"):
        p = b.get("path") or b.get("file_path") or ""
        os.makedirs(_fs_map_path(cid, p), exist_ok=True)
        return {}
    if method in ("Rename", "Move", "RenameFile", "RenameDir"):
        src = _fs_map_path(cid, b.get("oldPath") or b.get("source") or b.get("src") or "")
        dst = _fs_map_path(cid, b.get("newPath") or b.get("destination") or b.get("target") or b.get("dst") or "")
        if os.path.exists(src):
            os.makedirs(os.path.dirname(dst) or _ws_dir(cid), exist_ok=True)
            os.replace(src, dst)
        return {}
    return {}


BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(BASE, "app")          # 2026-10-18 迁移：静态前端由 local/ 改名 app/
STUB_DIR = os.path.join(BASE, "stub_data")
LOG_DIR = os.path.join(BASE, "logs")
try:
    os.makedirs(LOG_DIR, exist_ok=True)
except Exception:
    pass
PORT = int(os.environ.get("WB_LOCAL_PORT", "8900"))

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".eot": "application/vnd.ms-fontobject",
    ".md": "text/markdown; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".mp4": "video/mp4",
    ".map": "application/json",
}

# API stub 真实数据（键=归一化 path 末段）
_STUB_CACHE = {}

# 显式路由映射：请求路径（正则，不含 query）→ stub 文件名
ROUTE_MAP = [
    (r"^/console/accounts$", "accounts"),
    (r"^/console/as/projects", "projects"),
    (r"^/console/as/conversations", "conversations"),
    (r"^/console/as/tasks", "tasks"),
    (r"^/console/as/marketplace/sources", "plugins_sources"),
    (r"^/console/as/user/plugins/installed", "plugins_installed"),
    (r"^/console/as/connector/user", "connector_user"),
    (r"^/console/as/connector/registry2c/list", "connector_registry"),
    (r"^/v2/user-asset/skill/get-list", "skills_installed"),
    (r"^/v2/user-asset/custom-skills", "custom_skills"),
    (r"^/v2/user/cloudagent/entitlement", "entitlement"),
    (r"^/v2/user/cloudagent/quota", "quota"),
    (r"^/console/user/cloudagent/entitlement", "entitlement"),
    (r"^/console/user/cloudagent/quota", "quota"),
    (r"^/v2/as/support/scenes", "support_scenes"),
    (r"^/console/as/support/scenes", "support_scenes"),
    (r"^/portal/operation-platform/market/expert-categories", "expert_categories"),
    (r"^/portal/operation-platform/market/categories", "skill_categories"),
    (r"^/portal/operation-platform/market/skill/list", "skill_list"),
    (r"^/billing/meter/get-user-resource-summary", "billing_meter_get-user-resource-summary"),
    (r"^/billing/meter/checkin-status", "billing_meter_checkin-status"),
    (r"^/billing/meter/get-user-resource-paid-packages", "billing_meter_paid_packages"),
    (r"^/billing/meter/get-user-resource-free-packages", "billing_meter_free_packages"),
    (r"^/portal/msg-center/message/summary", "msg_summary"),
    (r"^/portal/msg-center/message", "msg_list"),
    (r"^/console/enterprises/personal/models", "console_enterprises_personal_models"),
    (r"^/console/feature-flag/api/feature-flags/check", "console_feature-flag_api_feature-flags_check"),
    (r"^/console/activity/ambassador/status", "console_activity_ambassador_status"),
    (r"^/activity/growth/buddy/info", "activity_growth_buddy_info"),
    # 资料库独立应用（/space 页面路由在 do_GET 前置分支；API 走 stub）
    (r"^/space/api/view/query/spaces", "space_spaces"),
    (r"^/space/api/view/query/noticesUnread", "space_notices"),
    (r"^/space/api/view/user-state/dismissed", "space_dismissed"),
    (r"^/space/api/drive/space/capacity", "space_capacity"),
    (r"^/space/api/view/query/records", "space_records"),
    (r"^/space/api/view/query/recent", "space_recent"),
    (r"^/space/api/user/multiple-identity", "space_user_multi"),
    (r"^/space/api/user/batch/get", "space_user_batch"),
    (r"^/space/collab/api/token/connect", "space_collab_connect"),
    (r"^/space/api/profile/list", "space_profile_list"),
    (r"^/console/accounts", "console_accounts"),
]

# API 前缀：未命中 stub 也绝不 fallback 到 HTML（返回 401 JSON，与个人账号真实失败行为一致）
API_PREFIX_RE = re.compile(
    r"^/(console|v1|v2|portal|billing|activity|space|api|spapi|user|agenttool|expert|task|auth|openapi)(/|$)"
)

def _load_stub(key):
    if key in _STUB_CACHE:
        return _STUB_CACHE[key]
    p = os.path.join(STUB_DIR, key + ".json")
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                _STUB_CACHE[key] = json.load(f)
            return _STUB_CACHE[key]
        except Exception:
            return None
    return None

def _match_stub(path):
    for pat, key in ROUTE_MAP:
        if re.match(pat, path):
            return key
    return None

# ============ 专家市场动态 stub（官方协议：POST expert/list） ============
_EXPERT_ALL = None
_ICON_MAP = None

def _load_expert_all():
    global _EXPERT_ALL
    if _EXPERT_ALL is None:
        p = os.path.join(STUB_DIR, "expert_all.json")
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    _EXPERT_ALL = json.load(f)
            except Exception:
                _EXPERT_ALL = []
        else:
            _EXPERT_ALL = []
    return _EXPERT_ALL

def _load_icon_map():
    global _ICON_MAP
    if _ICON_MAP is None:
        p = os.path.join(STUB_DIR, "expert_icon_map.json")
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    _ICON_MAP = json.load(f)
            except Exception:
                _ICON_MAP = {}
        else:
            _ICON_MAP = {}
    return _ICON_MAP

def _local_icon(url):
    """openplatform-cdn 头像 → 本地 /expert-marketplace/avatars/all/<hash>。
    映射命中且文件存在 → 本地路径；映射命中但缺失 → 按需下载后本地化；
    无映射 → 返回官方 CDN 原 URL（保证图标可见）。"""
    if not url:
        return url
    m = _load_icon_map()
    fname = m.get(url)
    if fname:
        lp = os.path.join(ROOT, "expert-marketplace", "avatars", "all", fname)
        if os.path.exists(lp):
            return "/expert-marketplace/avatars/all/" + fname
        _download_icon(url, lp)
        if os.path.exists(lp):
            return "/expert-marketplace/avatars/all/" + fname
    return url

def _download_icon(url, dst):
    """按需下载官方 CDN 图标到本地（失败静默，回退官方直链）。"""
    try:
        import urllib.request
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = resp.read()
        if data and len(data) > 100:
            d = os.path.dirname(dst)
            if d:
                os.makedirs(d, exist_ok=True)
            with open(dst, "wb") as f:
                f.write(data)
    except Exception:
        pass

def _handle_expert_list(body):
    """官方协议：POST /portal/operation-platform/market/expert/list
    body: {page, page_size, keyword?, expert_type?, categories?, sort_by?, sort_order?}
    响应: {code:0, msg, data:{total_count, experts:[...]}}（对齐线上字段）"""
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except Exception:
            body = {}
    if not isinstance(body, dict):
        body = {}
    page = int(body.get("page") or 1)
    page_size = int(body.get("page_size") or 100)
    keyword = (body.get("keyword") or "").strip().lower()
    expert_type = body.get("expert_type")
    categories = body.get("categories") or []
    sort_by = body.get("sort_by") or "reco_rank"
    sort_order = (body.get("sort_order") or "desc").lower()

    experts = _load_expert_all()
    # 过滤
    if keyword:
        kw = keyword
        experts = [e for e in experts if
                   kw in (e.get("display_name_zh") or "").lower() or
                   kw in (e.get("display_name_en") or "").lower() or
                   kw in (e.get("profession_zh") or "").lower() or
                   kw in (e.get("profession_en") or "").lower() or
                   kw in (e.get("agent_name") or "").lower() or
                   kw in (e.get("description_zh") or "").lower() or
                   kw in (e.get("tags_zh") or "").lower()]
    if expert_type:
        experts = [e for e in experts if e.get("expert_type") == expert_type]
    if categories:
        cset = set(categories)
        experts = [e for e in experts if cset & set(e.get("categories") or [])]
    # 排序（reco_rank 默认；其余按字段名）
    if sort_by == "reco_rank":
        experts.sort(key=lambda e: float(e.get("reco_rank") or 0), reverse=(sort_order != "asc"))
    elif sort_by == "use_count":
        experts.sort(key=lambda e: float(e.get("use_count") or 0), reverse=(sort_order != "asc"))
    elif sort_by in ("display_name_zh", "display_name_en", "agent_name", "updated_at"):
        experts.sort(key=lambda e: e.get(sort_by) or "", reverse=(sort_order != "asc"))
    total = len(experts)
    # 分页（线上 page_size 上限 100，超出按 100）
    page_size = min(max(page_size, 1), 100)
    start = (page - 1) * page_size
    page_items = experts[start:start + page_size]
    # icon 本地化（同时补 avatar 字段：官方前端卡组件读 expert.avatar 渲染头像）
    for e in page_items:
        if e.get("icon"):
            loc = _local_icon(e["icon"])
            if loc.startswith("/"):
                loc = "http://127.0.0.1:%d%s" % (PORT, loc)
            e["icon"] = loc
            e["avatar"] = loc
    return {"code": 0, "msg": "OK", "data": {
        "total_count": total,
        "experts": page_items,
        "total": total,
        "page": page,
        "page_size": page_size,
    }}

_SKILL_ALL = None
_SKILL_ICON_MAP = None

def _load_skill_all():
    global _SKILL_ALL
    if _SKILL_ALL is None:
        p = os.path.join(STUB_DIR, "skill_all.json")
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    _SKILL_ALL = json.load(f)
            except Exception:
                _SKILL_ALL = []
        else:
            _SKILL_ALL = []
    return _SKILL_ALL

def _load_skill_icon_map():
    global _SKILL_ICON_MAP
    if _SKILL_ICON_MAP is None:
        p = os.path.join(STUB_DIR, "skill_icon_map.json")
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    _SKILL_ICON_MAP = json.load(f)
            except Exception:
                _SKILL_ICON_MAP = {}
        else:
            _SKILL_ICON_MAP = {}
    return _SKILL_ICON_MAP

def _local_skill_icon(url):
    if not url:
        return url
    m = _load_skill_icon_map()
    fname = m.get(url)
    if fname:
        lp = os.path.join(ROOT, "expert-marketplace", "avatars", "skill", fname)
        if os.path.exists(lp):
            return "/expert-marketplace/avatars/skill/" + fname
        _download_icon(url, lp)
        if os.path.exists(lp):
            return "/expert-marketplace/avatars/skill/" + fname
    return url

def _handle_skill_list(body):
    """官方协议：POST /portal/operation-platform/market/skill/list
    body: {page, page_size?, source?, categories?, keyword?, filter_ids?, featured?}
    响应: {code:0,msg,data:{total_count,skills:[...]}}（对齐线上结构）"""
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except Exception:
            body = {}
    if not isinstance(body, dict):
        body = {}
    page = int(body.get("page") or 1)
    page_size = int(body.get("page_size") or 20)
    keyword = (body.get("keyword") or "").strip().lower()
    categories = body.get("categories") or []
    source = body.get("source")
    filter_ids = body.get("filter_ids") or []
    featured = body.get("featured") or []

    skills = _load_skill_all()
    # 过滤
    if keyword:
        skills = [s for s in skills if
                  kw in (s.get("display_name_zh") or "").lower() or
                  kw in (s.get("display_name_en") or "").lower() or
                  kw in (s.get("description_zh") or "").lower() or
                  kw in (s.get("name") or "").lower() or
                  kw in (" ".join(s.get("categories") or []).lower())]
    if categories:
        cset = set(categories)
        skills = [s for s in skills if cset & set(s.get("categories") or [])]
    if source:
        skills = [s for s in skills if (s.get("source") or "") == source]
    if filter_ids:
        idset = set(filter_ids)
        skills = [s for s in skills if (s.get("skill_id") in idset or s.get("id") in idset)]
    if featured:
        fset = set(featured)
        skills = [s for s in skills if (s.get("featured") or "") in fset or (s.get("featured") is True)]
    total = len(skills)
    page_size = max(min(page_size, 100), 1)
    start = (page - 1) * page_size
    page_items = skills[start:start + page_size]
    for s in page_items:
        if s.get("icon"):
            loc = _local_skill_icon(s["icon"])
            if loc.startswith("/"):
                loc = "http://127.0.0.1:%d%s" % (PORT, loc)
            s["icon"] = loc
            s["avatar"] = loc
    return {"code": 0, "msg": "OK", "requestId": "local", "data": {
        "total_count": total,
        "skills": page_items,
    }}

# ============ 个人技能库（custom-skills）· 跳过安全检测，仅按技能规范校验 ============
# 需求（2026-10-19 用户反馈）：Web 端「上传技能至个人技能库」卡在「安全检测中…」。
# 根因：前端 uploadCustomSkill 后轮询 GET /v2/user-asset/custom-skills/{uid}，只有
# status==="ready" 才结束（b9i=2000ms × w9i=210 ≈ 7 分钟才超时）；本地 stub 对 POST/GET
# 都返回空 custom_skills.json（无 skillUid/status）→ 永远 checking。
# 处置：本地无云端安全检测服务，按官方技能规范校验（zip 含 SKILL.md 且 frontmatter 有 name）
# 通过即落盘并直接返回 status="ready"（跳过安全检测）；不合规则 status="invalid" 并给出原因。
CUSTOM_SKILLS_DB = os.path.join(STUB_DIR, "custom_skills_db.json")


def _load_custom_skills():
    try:
        if os.path.exists(CUSTOM_SKILLS_DB):
            with open(CUSTOM_SKILLS_DB, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                return list(d.get("skills") or [])
            if isinstance(d, list):
                return d
    except Exception:
        pass
    return []


def _save_custom_skills(items):
    try:
        tmp = CUSTOM_SKILLS_DB + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"skills": items}, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CUSTOM_SKILLS_DB)
    except Exception:
        pass


def _parse_multipart(body, content_type):
    """极简 multipart/form-data 解析（Py3.13 已移除 cgi 模块，手写实现）。
    返回 (fields: dict[str,str], files: dict[str, (filename, bytes)])。"""
    fields, files = {}, {}
    if not body:
        return fields, files
    m = re.search(r'boundary="?([^";]+)"?', content_type or "", re.I)
    if not m:
        return fields, files
    boundary = ("--" + m.group(1)).encode("utf-8")
    for part in body.split(boundary):
        if not part:
            continue
        part = part.lstrip(b"\r\n")
        if not part or part.startswith(b"--"):
            continue
        head_end = part.find(b"\r\n\r\n")
        if head_end < 0:
            continue
        raw_head = part[:head_end].decode("utf-8", errors="replace")
        data = part[head_end + 4:]
        if data.endswith(b"\r\n"):
            data = data[:-2]
        name_m = re.search(r'name="([^"]*)"', raw_head, re.I)
        if not name_m:
            continue
        name = name_m.group(1)
        fn_m = re.search(r'filename="([^"]*)"', raw_head, re.I)
        if fn_m:
            files[name] = (fn_m.group(1) or name, data)
        else:
            fields[name] = data.decode("utf-8", errors="replace")
    return fields, files


def _validate_skill_package(filename, data):
    """按官方技能规范校验（不含安全检测）。
    zip/.skill → 必须含 SKILL.md；SKILL.md 必须有 YAML frontmatter 且 name 非空。
    返回 (ok, error, meta_name, meta_desc)。"""
    fn = (filename or "").lower()
    if fn.endswith((".zip", ".skill")) or data[:2] == b"PK":
        try:
            import io as _io
            import zipfile
            with zipfile.ZipFile(_io.BytesIO(data)) as zf:
                cand = None
                for n in zf.namelist():
                    if n.replace("\\", "/").rstrip("/").split("/")[-1].lower() == "skill.md":
                        cand = n
                        break
                if not cand:
                    return False, "技能包内缺少 SKILL.md（不符合技能规范）", None, None
                md = zf.read(cand).decode("utf-8", errors="replace")
        except Exception as e:
            return False, "技能包无法解压：%s" % e, None, None
    else:
        md = data.decode("utf-8", errors="replace")
        if not md.strip():
            return False, "技能内容为空（不符合技能规范）", None, None
    fm_m = re.search(r"^---\s*\n(.*?)\n---", md, re.S)
    if not fm_m:
        return False, "SKILL.md 缺少 YAML frontmatter（name/description）", None, None
    fm = fm_m.group(1)
    mn = re.search(r"^name\s*:\s*(.+)$", fm, re.M)
    mdesc = re.search(r"^description\s*:\s*(.+)$", fm, re.M)
    name = mn.group(1).strip().strip("\"'") if mn else None
    desc = mdesc.group(1).strip().strip("\"'") if mdesc else None
    if not name:
        return False, "SKILL.md frontmatter 缺少 name 字段", None, None
    return True, None, name, desc


def _handle_custom_skill_upload(fields, files):
    """POST /v2/user-asset/custom-skills：规范校验通过即落盘 + status=ready（跳过安全检测）。"""
    fname, fdata = "", b""
    for _k, _v in files.items():
        fname, fdata = _v
        break
    ok, err, meta_name, meta_desc = _validate_skill_package(fname, fdata)
    name = (fields.get("name") or meta_name or os.path.splitext(fname)[0] or "custom-skill").strip()
    title = (fields.get("title") or meta_name or name).strip()
    desc = (fields.get("description") or meta_desc or "").strip()
    version = (fields.get("version") or "1.0.0").strip()
    uid = "custom-" + str(int(time.time() * 1000))
    if not ok:
        return {"code": 0, "msg": "ok", "requestId": "local",
                "data": {"skillUid": uid, "status": "invalid", "checkError": err,
                         "name": name, "title": title, "description": desc, "version": version}}
    rec = {"skillUid": uid, "name": name, "title": title, "description": desc,
           "version": version, "status": "ready", "checkError": None,
           "source": "custom", "enabled": 1,
           "createdAt": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
           "fileName": fname, "fileSize": len(fdata)}
    # 关键：把技能包解压落盘（含 SKILL.md 正文），供后续 @引用 时加载注入上下文
    _store_skill_files(uid, fdata)
    items = _load_custom_skills()
    items.append(rec)
    _save_custom_skills(items)
    return {"code": 0, "msg": "ok", "requestId": "local", "data": rec}


# ============ 技能引用解析与注入（对齐官方 @skill 机制）============
# 官方前端把「@技能」序列化为 ACP content 块 resource_link：uri="skill://<skillId>"、
# _meta.mentionType="skill"、title="Use skill <name>. "（见 app bundle）。官方后端按 skill:// 里的
# id 加载该技能注入上下文。本地 _serve_acp 原实现只取 type=="text" 块，直接丢弃引用块 →
# 模型拿不到技能 → 用户引用 @zimage-yaoguang 却被当普通问题回答（本次用户反馈根因）。
# 下面补齐：① 从 prompt 块收集 skill:// 引用；② 按 id/name 解析技能正文（上传落盘 / 项目技能目录 / 市场）；
# ③ 渲染成 system 上下文注入 ark 请求；④ 上传时把 SKILL.md 正文落盘供后续解析。
SKILLS_ROOT = os.path.join(BASE, "..", ".workbuddy", "skills")
CUSTOM_SKILL_FILES = os.path.join(STUB_DIR, "custom_skill_files")


def _parse_skill_md_meta(body):
    """从 SKILL.md 的 YAML frontmatter 解析 (name, description)。"""
    m = re.search(r"^---\s*\n(.*?)\n---", body or "", re.S)
    if not m:
        return None, None
    fm = m.group(1)
    nm = re.search(r"^name\s*:\s*(.+)$", fm, re.M)
    de = re.search(r"^description\s*:\s*(.+)$", fm, re.M)
    return (nm.group(1).strip().strip("\"'") if nm else None,
            de.group(1).strip().strip("\"'") if de else None)


def _find_skill_md(dirpath):
    """在目录内（含子目录）查找 SKILL.md，返回绝对路径或 None。"""
    if not dirpath or not os.path.isdir(dirpath):
        return None
    direct = os.path.join(dirpath, "SKILL.md")
    if os.path.exists(direct):
        return direct
    for root, _dirs, files in os.walk(dirpath):
        for fn in files:
            if fn.lower() == "skill.md":
                return os.path.join(root, fn)
    return None


def _collect_skill_refs(prompt_blocks):
    """从 ACP prompt 块中提取技能引用 → [(skill_id, display_name), ...]（去重保序）。
    覆盖官方 resource_link(uri=skill://<id>) 与 _meta.mentionType=="skill" 两种形态。"""
    refs, seen = [], set()

    def _add(sid, name=None):
        sid = str(sid or "").strip()
        if not sid or sid in seen:
            return
        seen.add(sid)
        refs.append((sid, str(name).strip() if name else None))

    if isinstance(prompt_blocks, dict):
        prompt_blocks = [prompt_blocks]
    if not isinstance(prompt_blocks, list):
        return refs
    for blk in prompt_blocks:
        if not isinstance(blk, dict):
            continue
        meta = blk.get("_meta") if isinstance(blk.get("_meta"), dict) else {}
        uri = blk.get("uri")
        typ = blk.get("type")
        mtype = meta.get("mentionType") or blk.get("mentionType")
        name = meta.get("skillName") or blk.get("skillName") or blk.get("label")
        if isinstance(uri, str) and uri.startswith("skill://"):
            _add(uri[8:], name or blk.get("name"))
        elif mtype == "skill" or typ == "skill":
            _add(meta.get("skillId") or meta.get("skillUid") or blk.get("skillId")
                 or blk.get("skillUid") or blk.get("id"), name or blk.get("name"))
    return refs


def _resolve_skill(sid, display_name=None):
    """按技能 id/name 解析为 {name, description, content, ref, source}。
    优先级：上传落盘正文 → 项目技能目录 .workbuddy/skills/<name> → 市场技能 → 自定义记录元数据。"""
    sid = str(sid or "").strip()
    rec = None
    for r in _load_custom_skills():
        if r.get("skillUid") == sid or r.get("name") == sid:
            rec = r
            break
    cands, _seen = [], set()
    for c in ([rec.get("name")] if rec else []) + [display_name, sid]:
        c = str(c).strip() if c else ""
        if c and c not in _seen:
            _seen.add(c)
            cands.append(c)
    # 1) 上传时落盘的文件（custom_skill_files/<uid>/...，递归找 SKILL.md）
    dir_keys = ([rec.get("skillUid")] if rec and rec.get("skillUid") else []) + cands
    for k in dir_keys:
        md = _find_skill_md(os.path.join(CUSTOM_SKILL_FILES, str(k)))
        if md:
            try:
                body = open(md, encoding="utf-8").read()
            except Exception:
                body = ""
            nm, desc = _parse_skill_md_meta(body)
            return {"name": (rec or {}).get("name") or nm or display_name or sid,
                    "description": (rec or {}).get("description") or desc or "",
                    "content": body, "ref": sid, "source": "custom_file"}
    # 2) 项目技能目录 .workbuddy/skills/<name>/SKILL.md
    for nm in cands:
        md = os.path.join(SKILLS_ROOT, nm, "SKILL.md")
        if os.path.exists(md):
            try:
                body = open(md, encoding="utf-8").read()
            except Exception:
                body = ""
            n2, d2 = _parse_skill_md_meta(body)
            return {"name": (rec or {}).get("name") or n2 or nm,
                    "description": (rec or {}).get("description") or d2 or "",
                    "content": body, "ref": sid, "source": "project_dir"}
    # 3) 市场技能（仅名称/描述，无正文）
    try:
        for s in _load_skill_all():
            if s.get("skill_id") == sid or s.get("name") == sid or (display_name and s.get("name") == display_name):
                return {"name": s.get("name") or display_name or sid,
                        "description": s.get("description_zh") or s.get("description") or "",
                        "content": "", "ref": sid, "source": "marketplace"}
    except Exception:
        pass
    # 4) 自定义记录兜底（无正文）
    if rec:
        return {"name": rec.get("name"), "description": rec.get("description") or "",
                "content": "", "ref": sid, "source": "custom_meta"}
    return None


def _build_skill_context(refs):
    """把引用技能渲染为注入 system 的上下文文本（模拟官方 skill 激活）。"""
    if not refs:
        return ""
    parts = ["【本轮用户通过 @ 引用了以下技能，已为你激活。请严格依据技能说明（SKILL.md 指令）"
             "来回答或执行，不要忽略，也不要再问用户该技能是什么。】"]
    for sid, nm in refs:
        sk = _resolve_skill(sid, nm)
        if not sk:
            parts.append("· 技能 `%s`：未找到该技能内容。" % (nm or sid))
            continue
        head = "· 技能【%s】" % sk["name"] + (("：" + sk["description"]) if sk.get("description") else "")
        parts.append(head)
        if sk.get("content"):
            parts.append("该技能的 SKILL.md 指令原文如下：\n<<<SKILL\n%s\nSKILL>>>" % sk["content"])
        else:
            parts.append("（未取到该技能正文，请依据技能名称与说明回应。）")
    return "\n".join(parts)


def _skill_tool_events(cid, rid, refs, ts):
    """构造官方 use_skill 工具卡事件（实时 / 历史重放 / jsonl 快照三路共用）。
    对齐 main-BydZbC0-.js 的 tool_call 归一化 + genie-chat-ui SkillRenderer：
      toolName="use_skill"（D5e: Skill→use_skill；hgt 读 args.command 作 skillName；
      ggt=Hc(toolName) 得标签"技能"→ 卡片标题渲染为「技能: <name>」）；
      kind="other"（ACP Zod kind 枚举无 skill，写 skill 会校验失败丢事件）；
      status="completed"；rawInput.command=<name>；_meta.codebuddy.ai.requestId 关联当前轮。"""
    out = []
    for i, pair in enumerate(refs or []):
        if isinstance(pair, (list, tuple)) and len(pair) >= 2:
            sid, nm = pair[0], pair[1]
        else:
            sid, nm = (pair if isinstance(pair, str) else ""), None
        try:
            sk = _resolve_skill(sid, nm) or {}
        except Exception:
            sk = {}
        disp = sk.get("name") or nm or sid
        if not disp:
            continue
        out.append({"jsonrpc": "2.0", "method": "session/update", "params": {
            "sessionId": cid,
            "update": {"sessionUpdate": "tool_call",
                       "toolCallId": "skill-%s-%d" % (cid, i),
                       "title": "use_skill",
                       "name": "use_skill",
                       "toolName": "use_skill",
                       "kind": "other",
                       "status": "completed",
                       "locations": [],
                       "rawInput": {"command": disp,
                                    "description": sk.get("description") or ""},
                       "_meta": {"codebuddy.ai": {"requestId": rid, "toolName": "use_skill"}}},
            "_meta": {"timestamp": ts}}})
    return out


def _skill_notice_md(refs):
    """生成「已加载技能：<name> — <描述>」卡片式 markdown（助手回复前置展示）。
    背景（2026-10-19 实测结论）：官方 @skill 前台展示本质是 use_skill 工具卡，但本地离线重建
    的助手消息渲染槽仅 [状态折叠][markdown]（cr-agent__content 无工具卡块渲染器），工具卡在
    本 build 的助手轮无法渲染（已用 Playwright 抓 DOM 证实：tool_call 事件已正确下发 evs 但
    cr-agent__content 只出 collapse+markdown，无 skill-compact）。故以 markdown 引用块承载
    「已加载技能 + 描述」，保证前台可见且语义与官方一致（对齐用户截图"已加载xx技能，等描述"）。"""
    lines = []
    for pair in (refs or []):
        if isinstance(pair, (list, tuple)) and len(pair) >= 2:
            sid, nm = pair[0], pair[1]
        else:
            sid, nm = (pair if isinstance(pair, str) else ""), None
        try:
            sk = _resolve_skill(sid, nm) or {}
        except Exception:
            sk = {}
        name = sk.get("name") or nm or sid
        if not name:
            continue
        desc = " ".join((sk.get("description") or "").split())
        if len(desc) > 90:
            desc = desc[:90].rstrip() + "…"
        block = "> 🧩 **已加载技能** · `%s`" % name
        if desc:
            block += "\n> \n> " + desc
        lines.append(block)
    return ("\n>\n".join(lines) + "\n\n") if lines else ""


def _store_skill_files(uid, data):
    """把上传的技能包解压落盘到 custom_skill_files/<uid>/，供后续 @引用 时加载 SKILL.md。"""
    if not data or data[:2] != b"PK":
        return
    try:
        import zipfile
        d = os.path.join(CUSTOM_SKILL_FILES, str(uid))
        os.makedirs(d, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for n in zf.namelist():
                safe = n.replace("\\", "/").lstrip("/")
                parts = [p for p in safe.split("/") if p not in ("", ".", "..")]
                if not parts or n.endswith("/"):
                    continue
                out = os.path.join(d, *parts)
                os.makedirs(os.path.dirname(out), exist_ok=True)
                with open(out, "wb") as f:
                    f.write(zf.read(n))
    except Exception:
        pass


def _handle_featured():
    """POST /api/v2/open-platform/featured → {code, data:{scenes:[...]}}（线上真实值）"""
    d = _load_stub("open_platform_featured")
    if d is not None:
        return d
    return {"code": 0, "msg": "OK", "data": {"scenes": []}}


def _load_summary():
    d = _load_stub("billing_meter_get-user-resource-summary")
    return d if isinstance(d, dict) else {}

def _handle_billing_packages(path, body):
    """官方协议：POST /billing/meter/get-user-resource-{paid,free}-packages
    body: {PageNumber, PageSize, PackageCodes[], Status?, IsDisplayTotalInfo?, ...}
    响应: {code:0, msg, data:{Accounts:[...], TotalCount, HasMore}}（对齐线上结构）
    数据源：get-user-resource-summary 的 Packages（本地无付费/免费细分，按包码返回对应包）"""
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except Exception:
            body = {}
    if not isinstance(body, dict):
        body = {}
    page_number = max(1, int(body.get("PageNumber") or 1))
    page_size = max(1, min(int(body.get("PageSize") or 200), 200))
    package_codes = body.get("PackageCodes") or []
    summary = _load_summary()
    pkgs = (summary.get("data") or {}).get("Packages") or []
    matched = [p for p in pkgs if not package_codes or p.get("PackageCode") in package_codes]
    start = (page_number - 1) * page_size
    page = matched[start:start + page_size]
    # 构造前端消费的 Accounts 字段（ResourceId/PackageCode/PackageName/Capacity*/周期/Deduction 等）
    accounts = []
    for p in page:
        code = p.get("PackageCode") or ""
        accounts.append({
            "ResourceId": "local-" + code,
            "PackageCode": code,
            "PackageName": p.get("PackageName") or "",
            "CapacityType": p.get("CapacityUnit") or "credits",
            "CycleTotalCapacity": p.get("CycleTotalCapacity") or "0",
            "CycleRemainCapacity": p.get("CycleRemainCapacity") or "0",
            "CycleUsedCapacity": p.get("CycleUsedCapacity") or "0",
            "CycleFrozenCapacity": p.get("CycleFrozenCapacity") or "0",
            "CycleStartTime": "2026-10-01 00:00:00",
            "CycleEndTime": "2026-11-01 00:00:00",
            "DeductionStartTime": "",
            "DeductionEndTime": "",
            "TotalCount": int(p.get("TotalCount") or 1),
            "IsRenewInfo": False,
            "RenewInfo": None,
        })
    return {"code": 0, "msg": "OK", "requestId": "local", "data": {
        "Accounts": accounts,
        "TotalCount": len(matched),
        "HasMore": (page_number * page_size) < len(matched),
    }}


    for pat, key in ROUTE_MAP:
        if re.match(pat, path):
            return key
    return None

# 默认 401 响应（对齐官方 {code,msg} 包裹）
def _unauth(msg="Unauthorized"):
    return {"code": 401, "msg": msg, "data": None}

# ===== 本地沙箱数据端点（/sbx/<cid>/files）=====
# 前端 CredentialSandboxFileIo 经 yfr() 构造 /files URL；离线复刻里会话 link 为本地 /_acp/<cid>，
# 已在前端 yfr() 改为直连 http://127.0.0.1:8900/sbx/<cid>/files（不再走真实 e2b.dev 导致 502）。
# 本路由把 /sbx/<cid>/files?path=<workspace 路径> 映射到 stub_chat/<cid>/workspace/<rel>：
#   GET  -> 返回文件原始字节（前端文件面板加载/预览）
#   POST -> 接收 multipart/form-data（字段名 file）落盘（前端编辑后保存）
_TEXT_EXT = {".md", ".markdown", ".txt", ".text", ".json", ".jsonl", ".csv", ".tsv", ".log",
             ".py", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".java", ".c", ".h", ".cpp", ".cc", ".hpp",
             ".go", ".rs", ".rb", ".php", ".sh", ".bash", ".yml", ".yaml", ".toml", ".ini", ".cfg",
             ".conf", ".xml", ".html", ".htm", ".css", ".sql", ".r", ".pl", ".lua", ".dart",
             ".swift", ".kt", ".scala", ".svg"}


def _sandbox_file_ctype(fspath):
    ext = os.path.splitext(fspath)[1].lower()
    if ext in _TEXT_EXT:
        return "text/plain; charset=utf-8"
    import mimetypes
    mt = mimetypes.guess_type(fspath)[0]
    return mt or "application/octet-stream"


def _parse_multipart_file(body, content_type):
    """从 multipart/form-data 体中解析字段名 file 的内容，返回 (filename, bytes) 或 (None, None)。"""
    if not body:
        return None, None
    cm = re.search(r"boundary=([^;]+)", content_type or "")
    if not cm:
        return None, None
    boundary = cm.group(1).strip().strip('"')
    delim = ("--" + boundary).encode("utf-8")
    for part in body.split(delim)[1:]:
        if part in (b"--\r\n", b"--", b""):
            continue
        if part.startswith(b"\r\n"):
            part = part[2:]
        hend = part.find(b"\r\n\r\n")
        if hend < 0:
            continue
        headers = part[:hend].decode("utf-8", "replace")
        content = part[hend + 4:]
        if content.endswith(b"\r\n"):
            content = content[:-2]
        if 'name="file"' in headers:
            fm = re.search(r'filename="([^"]*)"', headers)
            return (fm.group(1) if fm else "file"), content
    return None, None


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        try:
            p = self.path or ""
            if "/conversations/undefined" in p or "/conversations/null" in p or "/conversations/NaN" in p:
                return
            with open(os.path.join(LOG_DIR, "server_access.log"), "a", encoding="utf-8") as f:
                f.write("%s %s\n" % (self.command, self.path))
        except Exception:
            pass

    def _send(self, code, body, ctype):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        # 本地版开发期禁止一切缓存（避免旧版 main.js 干扰）
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _serve_file(self, fspath):
        ext = os.path.splitext(fspath)[1].lower()
        ctype = CONTENT_TYPES.get(ext, "application/octet-stream")
        try:
            with open(fspath, "rb") as f:
                data = f.read()
        except OSError:
            return False
        self._send(200, data, ctype)
        return True

    def _handle_sandbox_files(self, method, parsed):
        """本地沙箱数据端点 GET/POST /sbx/<cid>/files?path=<workspace 路径>。
        与 /api/session/artifacts/download 共用 _fs_map_path，保证落盘位置完全一致。"""
        _m = re.match(r"^/sbx/([^/]+)/files$", parsed.path)
        if not _m:
            return False
        _cid = _m.group(1)
        _qs = parse_qs(parsed.query)
        _raw = (_qs.get("path") or _qs.get("file") or [""])[0]
        if not _raw:
            self._send(400, {"error": "missing path"}, "application/json; charset=utf-8")
            return True
        try:
            _abs = _fs_map_path(_cid, _raw)
        except ValueError as _ve:
            self._send(400, {"error": str(_ve)}, "application/json; charset=utf-8")
            return True
        if method == "GET":
            if not os.path.isfile(_abs):
                self._send(404, {"error": "file not found", "path": _raw}, "application/json; charset=utf-8")
                return True
            try:
                with open(_abs, "rb") as _fh:
                    _data = _fh.read()
            except OSError as _oe:
                self._send(500, {"error": "read failed: %s" % _oe}, "application/json; charset=utf-8")
                return True
            self.send_response(200)
            self.send_header("Content-Type", _sandbox_file_ctype(_abs))
            self.send_header("Content-Length", str(len(_data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(_data)
            except (BrokenPipeError, ConnectionResetError):
                pass
            return True
        # POST：multipart/form-data 字段 file 落盘
        _len = int(self.headers.get("Content-Length") or 0)
        _body = self.rfile.read(_len) if _len else b""
        _ct = self.headers.get("Content-Type") or ""
        _fn, _fdata = _parse_multipart_file(_body, _ct)
        if _fdata is None:
            self._send(400, {"error": "no file part"}, "application/json; charset=utf-8")
            return True
        try:
            os.makedirs(os.path.dirname(_abs) or _ws_dir(_cid), exist_ok=True)
            with open(_abs, "wb") as _fh:
                _fh.write(_fdata)
        except OSError as _oe:
            self._send(500, {"error": "write failed: %s" % _oe}, "application/json; charset=utf-8")
            return True
        self._send(200, {"ok": True, "path": _raw, "bytes": len(_fdata)}, "application/json; charset=utf-8")
        return True

    def _handle_api(self, path):
        """API stub：命中真实数据则返回，否则 401 错误分支（与个人账号真实行为一致）。"""
        # conversations 详情（单对象）与 session 凭证（动态，官方协议 GET）
        if path.startswith("/console/as/conversations/"):
            rest = path[len("/console/as/conversations/"):]
            # 列表请求（rest 为空，如 /console/as/conversations/）：返回会话列表 stub（合并动态创建的新会话）
            if not rest:
                lst = _load_stub("conversations")
                if lst is not None:
                    data = lst.get("data") or {}
                    convs = list(data.get("conversations") or [])
                    # ★ 关键契约（前端 bundle 实证）：会话列表项必须带 cwd。
                    #   前端启动路径 const{conversationId:te,cwd:ne}=adapter.initialConfig;
                    #   if(!te||!ne){ "Initial session load skipped: missing conversationId or cwd"; return }
                    #   → cwd 缺失时**根本不发 session/load** → CloudAgentAdapter.loadSession 不执行 →
                    #   sessionConfigs/listeners 不绑定 → 历史不渲染（"暂无对话记录"）、
                    #   agent_thought_chunk / agent_message_chunk 全部无人消费 → 界面只剩
                    #   "已处理 Ns / 等待云端响应…"（用户反复反馈的"思考时只有倒计时"根因）。
                    #   实测修复前 95 条会话 cwd 覆盖率 = 0。space 一并补齐（部分分支读 info.space.cwd）。
                    for _c in convs:
                        if isinstance(_c, dict):
                            _c.setdefault("cwd", "/workspace")
                            _c.setdefault("space", {"cwd": "/workspace", "id": _c.get("id")})
                    known = {c.get("id") for c in convs}
                    # 动态创建/有持久化聊天的会话（stub_chat/*.json 存在）合并进列表，保证前端按列表身份渲染历史
                    try:
                        sd = os.path.join(ROOT, "stub_chat")
                        for fn in os.listdir(sd):
                            if not (fn.endswith(".json") and fn[:-5].isdigit()):
                                continue
                            cid0 = fn[:-5]
                            if cid0 in known:
                                continue
                            # 会话列表时间戳：用该会话最后一条消息的时间（json ts）→ 前端相对时间
                            # 显示"X分钟前/小时前"，不再是全"刚刚"（原实现全 now_iso）
                            _ts_iso = time.strftime("%Y-%m-%dT%H:%M:%S+08:00")
                            try:
                                with open(os.path.join(sd, fn), encoding="utf-8") as _fh:
                                    _c0 = json.load(_fh)
                                _ms0 = _c0.get("messages") or []
                                if _ms0:
                                    _lt = (_ms0[-1].get("ts") or 0) / 1000.0
                                    if _lt > 1e9:
                                        _ts_iso = time.strftime("%Y-%m-%dT%H:%M:%S+08:00",
                                                                time.localtime(_lt))
                            except Exception:
                                pass
                            # 会话标题对齐官方：官方左侧列表标题 = AI 生成的会话名（多为首条用户消息
                            # 语义摘要，如"用一句话形容春天的早晨"）；本地无 AI 摘要服务，用首条用户
                            # 消息截断 20 字生成（官方新会话未命名时显示"New Conversation"）
                            _title = "New Conversation"
                            try:
                                _t0 = ""
                                for _m in (_c0.get("messages") or []):
                                    if _m.get("role") == "user":
                                        _t0 = _m.get("content") or ""
                                        break
                                _t0 = " ".join(_t0.split())
                                if _t0:
                                    _title = _t0 if len(_t0) <= 20 else _t0[:20] + "…"
                            except Exception:
                                pass
                            convs.insert(0, {
                                "id": cid0, "userId": "e4a4f66c-f0ff-47b9-9c3c-9b3b294ec51c",
                                "name": _title, "status": "completed", "sources": None,
                                "visibility": "PRIVATE", "extraInfo": {"metadata": {}},
                                "createdAt": _ts_iso, "updatedAt": _ts_iso,
                                "sessionId": cid0, "asConversationId": cid0, "isPlayground": 1,
                                "sessionStatus": "completed",
                                "conversationOrigin": "agents", "isUserDefinedTitle": 2,
                                "link": "/_acp/" + cid0,
                                "sandboxLink": "http://127.0.0.1:8900/v2/agentos/links/runtimes/" + cid0,
                                "sandboxDataLink": "http://127.0.0.1:8900",
                                "currentVersionId": 0, "sandboxHostTemplate": "%d-" + cid0 + ".127.0.0.1",
                                "acpBackend": "sandbox_gateway", "runtimeId": cid0,
                                "agentDirty": False, "lastActivityAt": _ts_iso,
                                "type": "cloud",
                                # cwd/space 必填：缺 cwd 前端会跳过 session/load（历史空 + 实时 chunk 全丢）
                                "cwd": "/workspace",
                                "space": {"cwd": "/workspace", "id": cid0},
                            })
                            known.add(cid0)
                    except Exception:
                        pass
                    data = dict(data)
                    data["conversations"] = convs
                    lst = dict(lst)
                    lst["data"] = data
                    self._send(200, lst, "application/json; charset=utf-8")
                    return
                self._send(404, {"code": 404, "msg": "conversation not found", "data": None},
                           "application/json; charset=utf-8")
                return
            cid0 = rest[:-len("/session")] if rest.endswith("/session") else rest
            if not (cid0 and cid0.isdigit()):
                self._send(404, {"code": 404, "msg": "conversation not found", "data": None},
                           "application/json; charset=utf-8")
                return
            lst = _load_stub("conversations") or {}
            conv = None
            if cid0 and "/" not in cid0:
                conv = next((c for c in (lst.get("data") or {}).get("conversations") or []
                             if c.get("id") == cid0 or c.get("asConversationId") == cid0), None)
            # 动态创建的新会话不在静态列表：按官方结构构造（避免 fall through 返回整个列表致前端崩溃）
            if conv is None and cid0.startswith("20835") and len(cid0) == 17:
                # 详情时间戳：用该会话最后消息时间（同列表逻辑，前端相对时间不再全"刚刚"）
                now_iso = time.strftime("%Y-%m-%dT%H:%M:%S+08:00")
                try:
                    with open(os.path.join(ROOT, "stub_chat", cid0 + ".json"), encoding="utf-8") as _fh:
                        _c1 = json.load(_fh)
                    _ms1 = _c1.get("messages") or []
                    if _ms1:
                        _lt1 = (_ms1[-1].get("ts") or 0) / 1000.0
                        if _lt1 > 1e9:
                            now_iso = time.strftime("%Y-%m-%dT%H:%M:%S+08:00", time.localtime(_lt1))
                except Exception:
                    pass
                # 标题对齐官方（同列表逻辑）：首条用户消息截断 20 字
                _title1 = "New Conversation"
                try:
                    _t1 = ""
                    for _m in (_c1.get("messages") or []):
                        if _m.get("role") == "user":
                            _t1 = _m.get("content") or ""
                            break
                    _t1 = " ".join(_t1.split())
                    if _t1:
                        _title1 = _t1 if len(_t1) <= 20 else _t1[:20] + "…"
                except Exception:
                    pass
                uid = "e4a4f66c-f0ff-47b9-9c3c-9b3b294ec51c"
                conv = {
                    "id": cid0, "userId": uid,
                    "name": _title1, "status": "completed", "sources": None,
                    "visibility": "PRIVATE", "extraInfo": {"metadata": {}},
                    "createdAt": now_iso, "updatedAt": now_iso,
                    "sessionId": cid0, "asConversationId": cid0, "isPlayground": 1,
                    "sessionStatus": "completed",
                    "conversationOrigin": "agents",
                    "isUserDefinedTitle": 2,
                    "link": "/_acp/" + cid0,
                    "sandboxLink": "http://127.0.0.1:8900/v2/agentos/links/runtimes/" + cid0,
                    "sandboxDataLink": "http://127.0.0.1:8900",
                    "currentVersionId": 0,
                    "sandboxHostTemplate": "%d-" + cid0 + ".127.0.0.1",
                    "acpBackend": "sandbox_gateway",
                    "runtimeId": cid0,
                    "cwd": "/workspace",
                    "agentDirty": False,
                    "lastActivityAt": now_iso,
                    "type": "cloud",
                    "manifest": {
                        "envs": [
                            {"key": "ACC_USER_ID", "value": uid},
                            {"key": "ACC_USER_NICKNAME", "value": "AAA建材批发-王"},
                            {"key": "CLIENT_INFO_IDE_TYPE", "value": "WorkBuddy_Web"},
                            {"key": "CLIENT_INFO_PLATFORM", "value": "web_agents"},
                            {"key": "CLIENT_INFO_USER_AGENT_EXTENSION", "value": "agents"},
                            {"key": "CODEBUDDY_REMOTE_AGENTS_URL",
                             "value": "http://a2a.agent-gateway.auth-proxy.local/agent-registry/v1/a2a/cards/cloud/self"},
                            {"key": "CODEBUDDY_A2A_OUTBOUND_ENABLED", "value": "1"},
                        ],
                        "id": "default-codebuddy-agent",
                        "manifestVersion": "1.0",
                        "mcp": [{
                            "mcpJson": {"mcpServers": {"space-library": {
                                "builtin_tools": ["library_search"], "transparent_proxy": True,
                                "type": "http",
                                "url": "http://spaceengine.agent-gateway.auth-proxy.local/_internal/spaceengine/space/api/agent/v1/mcp"}}},
                            "name": "space-library", "scope": "USER", "type": "http",
                            "url": "http://spaceengine.agent-gateway.auth-proxy.local/_internal/spaceengine/space/api/agent/v1/mcp"}],
                        "memory": {"content": "***", "enable": True},
                        "name": "CodeBuddy Agent",
                        "plugins": [
                            {"downloadUrl": "file:///opt/sandbox-prefetched/__prebaked_only__/tencent-docs-plugin.tar.gz",
                             "id": "workbuddy-sheetagent", "marketplace": "workbuddy-sheetagent",
                             "name": "workbuddy-sheetagent", "version": "latest"},
                            {"downloadUrl": "file:///opt/sandbox-prefetched/__prebaked_only__/tencent-docs-plugin.tar.gz",
                             "id": "workbuddy-pptx", "marketplace": "workbuddy-pptx",
                             "name": "workbuddy-pptx", "version": "latest"},
                            {"downloadUrl": "file:///opt/sandbox-prefetched/__prebaked_only__/tencent-docs-plugin.tar.gz",
                             "id": "workbuddy-docx", "marketplace": "workbuddy-docx",
                             "name": "workbuddy-docx", "version": "latest"}],
                        "secrets": [{"key": "CODEBUDDY_API_KEY", "value": "***"}],
                        "skills": [
                            {"id": "library", "name": "library", "scope": "USER", "version": "latest"},
                            {"id": "workbuddy-office-routing", "name": "workbuddy-office-routing",
                             "scope": "USER", "version": "latest"}],
                    },
                }
            if conv is not None:
                if rest.endswith("/session") and "/" in rest:
                    now_iso = time.strftime("%Y-%m-%dT%H:%M:%S+08:00")
                    cred = {
                        "id": cid0,
                        "sessionId": cid0,
                        "sessionStatus": "ACTIVE",
                        "sandboxId": cid0,
                        "e2bEndpoint": "http://127.0.0.1:8900/v2/agentos/links/runtimes/" + cid0,
                        "e2bDataEndpoint": "http://127.0.0.1:8900",
                        "link": "/_acp/" + cid0,
                        "boxUrl": "http://127.0.0.1:8900",
                        "token": "local-token",
                        "cwd": "/workspace",
                        "expireAt": int(time.time()) + 3600,
                        "sessions": [{"sessionId": cid0, "sessionName": "new-session",
                                      "sessionStatus": "ACTIVE",
                                      "createdAt": now_iso, "updatedAt": now_iso}],
                        "acpBackend": "sandbox_gateway",
                        "runtimeId": cid0,
                        "name": conv.get("name") or "New Conversation",
                        "status": "completed",
                        "visibility": "PRIVATE",
                        "conversationOrigin": "agents",
                        "createdAt": now_iso,
                        "type": "cloud",
                        "isPlayground": 1,
                    }
                    self._send(200, {"code": 0, "msg": "OK", "requestId": "local", "data": cred}, "application/json; charset=utf-8")
                    return
                if isinstance(conv, dict) and (not conv.get("cwd") or not conv.get("space")):
                    conv = dict(conv)
                    conv.setdefault("cwd", "/workspace")
                    conv.setdefault("space", {"cwd": conv.get("cwd") or "/workspace", "id": cid0})
                self._send(200, {"code": 0, "msg": "OK", "requestId": "local", "data": conv}, "application/json; charset=utf-8")
                return
            self._send(404, {"code": 404, "msg": "conversation not found", "data": None},
                       "application/json; charset=utf-8")
            return
        # 个人技能库：单条（轮询判定用）/ 列表 —— 返回 status=ready，跳过安全检测等待
        _cs_m = re.match(r"^/v2/user-asset/custom-skills/?([^/]*)$", path)
        if _cs_m:
            _uid = _cs_m.group(1)
            _items = _load_custom_skills()
            if not _uid:
                self._send(200, {"code": 0, "msg": "ok", "requestId": "local",
                                 "data": {"total": len(_items), "items": _items}},
                           "application/json; charset=utf-8")
                return
            _rec = next((x for x in _items if x.get("skillUid") == _uid), None)
            if _rec is None:
                _rec = {"skillUid": _uid, "status": "ready", "name": _uid}
            self._send(200, {"code": 0, "msg": "ok", "requestId": "local", "data": _rec},
                       "application/json; charset=utf-8")
            return
        # 个人技能库列表（/v2/user-asset/skill/get-list）合并自定义技能，上传后立刻可见可用
        if path.startswith("/v2/user-asset/skill/get-list"):
            _base = _load_stub("skills_installed") or {}
            _data = dict(_base.get("data") or {})
            _its = list(_data.get("items") or [])
            for _cs in _load_custom_skills():
                _its.append({
                    "asset_id": _cs.get("skillUid"), "skill_id": _cs.get("skillUid"),
                    "name": _cs.get("skillUid"),
                    "display_name_zh": _cs.get("title") or _cs.get("name"),
                    "display_name": _cs.get("title") or _cs.get("name"),
                    "description_zh": _cs.get("description") or "",
                    "source": "custom", "enabled": 1,
                    "submitted_at": _cs.get("createdAt"),
                    "latest_published_version": _cs.get("version") or "1.0.0",
                })
            _data["items"] = _its
            _data["total"] = len(_its)
            self._send(200, {"code": 0, "msg": "ok", "requestId": "local", "data": _data},
                       "application/json; charset=utf-8")
            return
        key = _match_stub(path)
        data = _load_stub(key) if key else None
        if data is not None:
            self._send(200, data, "application/json; charset=utf-8")
            return
        # 首页提示词推荐（官方协议 GET /api/v1/artifact-recommend/v1/home/queries，2026-10-17 官方实测抓包）
        if path.startswith("/api/v1/artifact-recommend/v1/home/queries"):
            d = _load_stub("artifact_recommend_home_queries")
            if d is not None:
                self._send(200, d, "application/json; charset=utf-8")
                return
        # 已知个人账号 401/404 的接口保持失败分支
        self._send(401, _unauth(), "application/json; charset=utf-8")

    def _acp_events(self, cid, msgs, now):
        """生成 ACP 历史消息事件列表（含 end_turn 结束信号）"""
        acp_msgs = []
        for i, m in enumerate(msgs):
            role = "assistant" if m.get("role") == "assistant" else "user"
            _req_id = m.get("requestId") or (cid + "-r" + str(i // 2))
            acp_msgs.append({
                "id": cid + "-m" + str(i),
                "role": role,
                "content": m.get("content", ""),
                "createdAt": now - (len(msgs) - i) * 60000,
                "sessionId": cid,
                "state": "completed",
                "requestId": _req_id,
            })
        # 官方对齐：新会话无历史消息时不注入任何兜底文案（空会话干净展示）
        evs = []
        def ev(method, params):
            evs.append({"jsonrpc": "2.0", "method": method, "params": params})
        # 会话信息更新（对齐线上真实事件：session_info_update）
        # mode:"history" 让前端把本会话识别为历史模式（J9o 读 _meta.codebuddy.ai.mode）：
        # 历史模式消息渲染不带 with-status/processing 计时，全部直接显示"已完成"
        ev("session/update", {
            "sessionId": cid,
            "update": {
                "sessionUpdate": "session_info_update",
                "_meta": {"codebuddy.ai": {"isSnapshot": True, "status": "completed",
                                           "mode": "history"}},
            },
        })
        for i, m in enumerate(acp_msgs):
            kind = "user_message_chunk" if m.get("role") == "user" else "agent_message_chunk"
            rid = m.get("requestId") or (cid + "-r" + str(i // 2))
            is_last_agent = kind == "agent_message_chunk" and i == len(acp_msgs) - 1
            if is_last_agent:
                # 最后一条消息：前端 replayingHistory 在此处退出，后续按"实时流"处理
                # （startIncomingRequest 以 protocolRequestId=rid 创建当前请求，currentId=rid）。
                # endTurn requestId 必须=rid 才能 complete-request 定位该轮；按官方实时流
                # 顺序 endTurn 先于 message；message 带 completed 状态
                ev("session/endTurn", {
                    "sessionId": cid,
                    "stopReason": "end_turn",
                    "_meta": {"codebuddy.ai": {"requestId": rid}},
                })
            else:
                ev("session/endTurn", {
                    "sessionId": cid,
                    "stopReason": "end_turn",
                    "_meta": {"codebuddy.ai": {"requestId": rid}},
                })
            ev("session/update", {
                "sessionId": cid,
                "update": {
                    "sessionUpdate": kind,
                    "content": {"type": "text", "text": m.get("content", "")},
                    "messageId": m.get("id", ""),
                    "status": "completed",
                    # user chunk 的 codebuddy.ai.messageId 用于 e6o 关联（startIncomingRequest 的
                    # currentId 来源）；endTurn requestId 与其一致才能 complete-request 定位最后一条；
                    # conversationRequestId 供 isMeta 分支建立 currentRequestId（thought 折叠卡依赖）
                    "_meta": {"codebuddy.ai": {"requestId": rid,
                                               "messageId": rid if kind == "user_message_chunk" else m.get("id", ""),
                                               "conversationRequestId": rid if kind == "user_message_chunk" else None,
                                               "isMeta": True if kind == "user_message_chunk" else None}},
                },
            })
            if kind == "agent_message_chunk":
                # 思考折叠卡（官方"深度思考"）：thought 必须置于正文（agent_message_chunk）之后——
                # 正文 append 经 resolveHookBlockedTargetRequest 建立 request 关联，thought 的
                # appendAgentContentChunk("reasoning") 走 targetRequest() 复用 currentRequestId
                # 命中（实时路径实测渲染完整内容）；置于正文之前（旧序）渲染失败（空卡/无卡）。
                # tool_call(kind=think) 同样只渲染标题、content 数组不转文本（空卡），已弃用。
                _rs2 = (m.get("reasoning") or "").strip()
                if _rs2:
                    ev("session/update", {
                        "sessionId": cid,
                        "update": {"sessionUpdate": "agent_thought_chunk",
                                   "content": {"type": "text", "text": _rs2},
                                   # messageId 与正文一致（实时同构）；"<id>-thought" 会新建段落，
                                   # 前端 writer 表按 (type,messageId) 定位不到 → 空卡
                                   "messageId": m.get("id", ""),
                                   "status": "completed",
                                # 不能带 isMeta:True —— 前端把 isMeta 块当"元数据"处理、不渲染内容
                           # （与历史用户气泡消失同源根因，见上方 user_message_chunk 注释）。
                           # 实测带 isMeta 时刷新后「深度思考」卡展开为空白（inner 长度 0）。
                           # 这里与实时路径 _acp_thought_ev 保持完全一致的结构。
                           "_meta": {"codebuddy.ai": {"requestId": rid,
                                                      "conversationRequestId": rid}}},
                    })
                if is_last_agent:
                    # 官方实时流：phase:writeEndBegin 标记消息写入结束
                    ev("session/update", {
                        "sessionId": cid,
                        "update": {"sessionUpdate": "session_info_update",
                                   "_meta": {"codebuddy.ai": {"phase": "writeEndBegin"}}},
                    })
                else:
                    # 对齐官方协议：轮次结束信号用顶层 session/endTurn（官方事件标准；前端 SDK 的
                    # session/update schema 联合不含 end_turn，session/update 型会被校验拒绝）
                    ev("session/endTurn", {
                        "sessionId": cid,
                        "stopReason": "end_turn",
                        "_meta": {"codebuddy.ai": {"requestId": rid}},
                    })
                    # 完成兜底：历史重放中 user_message_chunk 不触发 startIncomingRequest（currentRequestId
                    # 不更新），endTurn 的 complete-request 只能命中首条；session_info_update(status:completed
                    # 且非 isSnapshot) 走 handleSessionUpdate 完成分支（completeAssistantStream）逐条收尾
                    ev("session/update", {
                        "sessionId": cid,
                        "update": {"sessionUpdate": "session_info_update",
                                   "_meta": {"codebuddy.ai": {"status": "completed",
                                                               "mode": "history"}}},
                    })
        # 官方对齐：历史加载不追加任何衔接文案（线上 ACP 仅推 session_info_update 快照 + 真实消息事件）
        # 会话用量总结（合法 session/update 类型，触发前端完成本会话消息渲染）
        ev("session/update", {
            "sessionId": cid,
            "update": {"sessionUpdate": "usage_update", "size": 16384, "used": 128},
        })
        # 整体收尾：最后一条消息被前端识别为"当前轮"（实时流模式，with-status+processing 计时），
        # 其完成依赖完整实时轮结束信号（endTurn 匹配 currentId 等），本地重放无法触发。
        # 方案：推送官方"新轮开始"信号（mode:stream+planning）让最后一条脱离当前轮，
        # 再推 status:completed 把会话置回空闲（官方实时流 event[5] mode:stream/status:planning 参照）
        ev("session/update", {
            "sessionId": cid,
            "update": {"sessionUpdate": "session_info_update",
                       "_meta": {"codebuddy.ai": {"mode": "stream", "status": "planning"}}},
        })
        ev("session/update", {
            "sessionId": cid,
            "update": {"sessionUpdate": "session_info_update",
                       "_meta": {"codebuddy.ai": {"status": "completed"}}},
        })
        return evs

    def _acp_replay_events(self, cid, msgs, now):
        """历史全量重放：与实时 delta/extra 完全一致的逐轮序列（planning → user_message_chunk →
        thought? → endTurn → agent_message_chunk → writeEndBegin → completed → usage）。
        前端对 isSnapshot/mode:history 快照分支渲染不可靠（实测历史刷新消息区空白），
        统一走实时流路径逐轮重放，渲染效果一致且 completion 状态正确（"已完成"）。
        消息 id 与 json 一致 → 幂等（重复重放不重复渲染）。"""
        # 逐轮配对：assistant 消息与其前一条最近 user 消息
        rounds = []
        last_user = None
        for m in msgs:
            if m.get("role") != "assistant":
                last_user = m
            else:
                rounds.append((last_user, m))
                last_user = None
        evs = []
        _last_a_ts = None
        # 已重放登记过的产物文件（相对 workspace 的路径），末尾用于补齐"老会话"产物
        _claimed_files = set()
        for (u, a) in rounds:
            uid = (u or {}).get("id") or a.get("requestId") or (cid + "-rid")
            u_text = str((u or {}).get("content") or "")
            rid = uid
            # 真实时间戳（2026-10-19 修复：刷新后耗时显示"<1s"不对）：前端 turn 耗时由事件级
            # _meta.timestamp 的「起点→终点」差值经 J7(ms) 格式化（<1000→"<1s"，否则 N s）。
            # 旧 replay 事件全部不带 timestamp → 差值≈0 → 恒"<1s"。现：起手事件（planning/
            # user chunk）用该轮用户消息 ts，收尾事件（agent chunk/thought/writeEndBegin/completed/
            # usage）用该轮助手消息 ts → 每轮 fold 耗时 = a.ts - u.ts = 真实耗时（如 3.2s→"3s"），
            # 与未刷新前一致。注意 timestamp 必须落在 params._meta.timestamp（与 update 同级的
            # params 内）——前端 ACP SDK 将其提升为事件顶层 timestamp 供 VHe 计算耗时；放事件顶层
            # _meta 不会被提升（旧错放位置根因）。session/endTurn 不携带 timestamp（对齐实时路径）。
            u_ts = int((u or {}).get("ts") or a.get("ts") or (int(time.time() * 1000)))
            # 终点用 doneTs（回复结束时刻）；老数据无 doneTs 时退回 ts（开始时刻，耗时会偏小但不失真）
            a_ts = int(a.get("doneTs") or a.get("ts") or u_ts)
            _last_a_ts = a_ts
            evs.append({"jsonrpc": "2.0", "method": "session/update", "params": {
                "sessionId": cid,
                "update": {"sessionUpdate": "session_info_update",
                           "_meta": {"codebuddy.ai": {"mode": "stream", "status": "planning"}}},
                "_meta": {"timestamp": u_ts}}})
            if u is not None:
                # 关键修复（2026-10-19）：历史/replay 打开已有会话时用户消息气泡不渲染。
                # 旧实现 user_message_chunk 带 isMeta:True —— 仅用于 startIncomingRequest 的
                # isMeta 分支建立 currentRequestId（请求关联），前端 SDK 会把它当"元数据"、
                # 不渲染成用户气泡 → 打开历史会话只剩 assistant 帧（截图"上一条消息消失"真因）。
                # 历史 replay 不存在"乐观渲染"（实时 POST 才有），必须靠该事件渲染用户气泡。
                # 改为非 meta 真实消息：startIncomingRequest 同时 ① 渲染用户气泡 ② 以 requestId=rid
                # 建立当前请求；后续 endTurn(requestId=rid) + agent_message_chunk(requestId=rid) 同源
                # 关联（rid=uid，与 assistant 的 requestId 一致），回复照常渲染。且此处建立的
                # currentRequestId 正是下方 thought 的 targetRequest() 能命中、卡渲染出内容的前提。
                evs.append({"jsonrpc": "2.0", "method": "session/update", "params": {
                    "sessionId": cid,
                    "update": {"sessionUpdate": "user_message_chunk",
                               "content": {"type": "text", "text": u_text},
                               "messageId": uid,
                               "status": "completed",
                               "_meta": {"codebuddy.ai": {"requestId": rid, "messageId": rid,
                                                          "conversationRequestId": uid}}},
                "_meta": {"timestamp": u_ts}}})
            _rs = (a.get("reasoning") or "").strip()
            # 历史 replay 推 thought（2026-10-19 修复：刷新后思考内容丢失、展开空白）：
            # 旧实现刻意不推 thought（担心 replay 下 targetRequest() 取不到 request → 空卡）。
            # 现用户消息已改为非 meta 真实消息并建立 currentRequestId，thought 可命中 →
            # 卡有内容。顺序对齐实时路径：thought 置于 agent_message_chunk 之后
            # （正文先经 resolveHookBlockedTargetRequest 建立 request 关联）。
            evs.append({"jsonrpc": "2.0", "method": "session/endTurn", "params": {
                "sessionId": cid,
                "stopReason": "end_turn",
                "_meta": {"codebuddy.ai": {"requestId": rid}}},
            })
            # 已加载技能 markdown 通告（前台可见兜底，同 _push_ark_reply 说明）：
            # 本 build cr-agent__content 无工具卡槽，use_skill 卡不渲染，故前置进助手正文 markdown。
            _u_skills = (u or {}).get("skills") or []
            _a_notice = _skill_notice_md(_u_skills) if _u_skills else ""
            _a_text = _normalize_note_md(cid, a.get("content", ""), a.get("files"))
            if _a_notice:
                _a_text = _a_notice + _a_text
            evs.append({"jsonrpc": "2.0", "method": "session/update", "params": {
                "sessionId": cid,
                "update": {"sessionUpdate": "agent_message_chunk",
                           "content": {"type": "text", "text": _a_text},
                           "messageId": a.get("id", ""),
                           "status": "completed",
                           "_meta": {"codebuddy.ai": {"requestId": rid}}},
                "_meta": {"timestamp": a_ts}}})
            if _rs:
                evs.append({"jsonrpc": "2.0", "method": "session/update", "params": {
                    "sessionId": cid,
                    "update": {"sessionUpdate": "agent_thought_chunk",
                               "content": {"type": "text", "text": _rs},
                               # messageId 必须与实时路径一致（= 助手消息 id，靠 content 的
                               # reasoning/text 区分段落）。旧实现用 "<id>-thought" 新建了一段，
                               # 前端 agent_thought_chunk 的 writer 表按 (type,messageId) 定位段落，
                               # 对不上 → 刷新后「深度思考」卡展开为空白（实测 inner 长度 0）。
                               "messageId": a.get("id", ""),
                               # 不带 status:completed —— 与实时 _acp_thought_ev 完全同构；
                               # 带 completed 会走"已完成消息段"分支而不进 reasoning 折叠卡。
                               # 也不带 isMeta:True —— isMeta 块被前端当"元数据"、不渲染内容。
                               "_meta": {"codebuddy.ai": {"requestId": rid,
                                                          "conversationRequestId": rid}}},
                    "_meta": {"timestamp": a_ts}}})
            # 技能卡片（历史重放）：用户消息带技能引用时，在助手消息建立后（agent_message_chunk
            # 之后）重放 use_skill 工具卡。关键顺序修复：前端 ACP SDK 把 tool_call 块 push 进
            # "当前消息"的 blocks（main cLr 处理分支 r.set(id,n.length),n.push(u)），若 tool_call
            # 排在 agent_message_chunk 之前，当前消息仍是 user 消息 → 块被丢弃/不渲染（实测卡片不出现）。
            # 排在助手消息之后，当前消息=助手消息 → 块正确挂载 → SkillCompactRenderer 渲染
            # 「技能: <name> / 执行成功」卡（对齐官方"已加载xx技能"前台展示）。
            # 产物卡片（历史重放）：artifactRepo 只从 tool_call(kind=edit,status=completed,
            # rawInput.file_path) 事件登记「本次会话产物」。重放若不带这类事件 → 刷新/重开
            # 后右侧产物面板清空（实测：磁盘 workspace 有 时光里的告白.txt，刷新后面板 0 项）。
            # recordFile 按 path 去重，重复下发无副作用。
            for _fi, _fp in enumerate(a.get("files") or []):
                _claimed_files.add(str(_fp))
                evs.append(_artifact_tool_ev(cid, rid, _fp, a_ts, _fi, prefix="turn"))
            if _u_skills:
                evs.extend(_skill_tool_events(cid, rid, _u_skills, a_ts))
            evs.append({"jsonrpc": "2.0", "method": "session/update", "params": {
                "sessionId": cid,
                "update": {"sessionUpdate": "session_info_update",
                           "_meta": {"codebuddy.ai": {"phase": "writeEndBegin"}}},
                "_meta": {"timestamp": a_ts}}})
            # 注意：中间轮次不推 session_info(status:completed)——实测每轮 completed 会触发前端
            # completeAssistantStream 把已渲染消息的 content 再次写回（同一条回复文本拼接 ×2，
            # 如"赛跑赛跑"），重复渲染根因。中间轮次消息完成态由 message 自带 status:completed 渲染
            # （前端显示"已完成"）；会话级收尾只由末尾一个 completed 承担。
        # 最后一条收尾：重放时最后一条消息被前端识别为"当前轮"（实时流模式，with-status+processing
        # 计时），仅靠每轮内的 completed 可能不生效（实测多轮重放最后一条卡"已处理 Ns 深度思考"，
        # completed+requestId 仍未完成；末尾 planning→completed 会把当前请求替换成空请求、孤立最后一条）。
        # 方案：末尾对最后一条再推一次顶层 endTurn（requestId=最后 rid，与 message 前那次同 rid，
        # 前端 complete-request 幂等/重复定位当前请求），随后 completed 置空闲（幂等无副作用）
        _last_rid = None
        for m in reversed(msgs):
            if m.get("role") != "assistant":
                _last_rid = m.get("id") or None
                break
        _tail_ts = _last_a_ts or int(time.time() * 1000)
        # 老会话补齐：早期版本的 assistant 消息没有 files 字段（落盘文件只留在磁盘上），
        # 这里按 workspace 实际文件补发 tool_call(edit)，让产物面板与磁盘保持一致。
        try:
            _leftover = [rel for rel, _f, _s, _m in _ws_list_files(cid) if rel not in _claimed_files]
        except Exception:
            _leftover = []
        for _fi, _fp in enumerate(_leftover):
            evs.append(_artifact_tool_ev(cid, _last_rid or "", _fp, _tail_ts, _fi, prefix="ws"))
        if _last_rid:
            evs.append({"jsonrpc": "2.0", "method": "session/endTurn", "params": {
                "sessionId": cid,
                "stopReason": "end_turn",
                "_meta": {"codebuddy.ai": {"requestId": _last_rid}}},
            })
        evs.append({"jsonrpc": "2.0", "method": "session/update", "params": {
            "sessionId": cid,
            "update": {"sessionUpdate": "session_info_update",
                       "_meta": {"codebuddy.ai": {"status": "completed"}}},
            "_meta": {"timestamp": _tail_ts}}})
        evs.append({"jsonrpc": "2.0", "method": "session/update", "params": {
            "sessionId": cid,
            "update": {"sessionUpdate": "usage_update", "size": 16384, "used": 128},
            "_meta": {"timestamp": _tail_ts}}})
        return evs

    def _acp_delta_events(self, cid, msgs, now):
        """轮询 GET：只推新增的 assistant 回复（增量）——历史消息已在会话加载时渲染过，
        重复推全量会让前端每次轮询追加一份（消息/回复渲染 N 次）。
        对齐官方实时协议：官方每次回复都先推 user_message_chunk（前端 SDK 依赖它建立
        currentRequestId / user->assistant 消息关联），delta 必须同步补推，否则新版
        genie-chat-ui 收不到回复挂载点，assistant 消息停留在"思考中"不渲染。"""
        asst = [m for m in msgs if m.get("role") == "assistant"]
        start = _acp_pushed_count.get(cid, 0)
        new = asst[start:]
        _acp_pushed_count[cid] = len(asst)
        if not new:
            return []
        evs = []
        for m in new:
            # 统一 requestId=uid（官方协议中 requestId 与用户消息 id 一致；前端 startIncomingRequest
            # 先按 userMessageId 匹配现有请求，再按 requestId 关联后续消息，二者一致才能把
            # 真实回复绑定到该轮并替换 pending）
            # 先找出与该回复同轮的 user 消息（msgs 中该 assistant 消息之前最近一条非 assistant）
            uid = None
            u_text = ""
            try:
                idx = next(i for i, x in enumerate(msgs) if x.get("id") == m.get("id"))
                for x in reversed(msgs[:idx]):
                    if x.get("role") != "assistant":
                        uid = x.get("id")
                        u_text = str(x.get("content") or "")
                        break
            except Exception:
                pass
            rid = uid or (m.get("id") or (cid + "-r"))
            if uid:
                # 回合开始信号：官方实时流 turn 开启 = session_info_update{mode:stream,status:planning}
                # （#11 假计时修复实证的官方事件；前端收到才从"等待云端响应"进入"思考中"，缺它则
                # 后续消息事件全部不渲染——实测 delta 直接推 user_message_chunk 前端忽略）
                evs.append({"jsonrpc": "2.0", "method": "session/update", "params": {
                    "sessionId": cid,
                    "update": {"sessionUpdate": "session_info_update",
                               "_meta": {"codebuddy.ai": {"mode": "stream", "status": "planning"}}},
                }})
                evs.append({"jsonrpc": "2.0", "method": "session/update", "params": {
                    "sessionId": cid,
                    "update": {"sessionUpdate": "user_message_chunk",
                               "content": {"type": "text", "text": u_text},
                               "messageId": uid,
                               "status": "completed",
                               # isMeta:true 让 startIncomingRequest 的 isMeta 分支命中
                               # （E$n=QKe 检查 _meta.codebuddy.ai.isMeta）→ protocolRequestIds 定位
                               # → currentRequestId 建立 → thought/tool_call 的 targetRequest() 才渲染
                               "_meta": {"codebuddy.ai": {"requestId": rid, "messageId": rid,
                                                          "conversationRequestId": uid,
                                                          "isMeta": True}}},
                }})
            # 思考折叠卡（官方"深度思考"）：thought 置于正文（agent_message_chunk）之后——
            # 正文 append 经 resolveHookBlockedTargetRequest 建立 request 关联，thought 的
            # appendAgentContentChunk("reasoning") 走 targetRequest() 复用 currentRequestId
            # 命中（实时路径实测渲染完整内容）；tool_call(kind=think) 只渲染标题不转内容，已弃用。
            _rs = (m.get("reasoning") or "").strip()
            # 对齐历史重放（_acp_events）成功序列：endTurn 先于 message、message 后 phase:writeEndBegin
            # （实测 delta 在 message 后才 endTurn 时前端停在"思考中"不渲染回复——事件顺序敏感）
            evs.append({"jsonrpc": "2.0", "method": "session/endTurn", "params": {
                "sessionId": cid,
                "stopReason": "end_turn",
                "_meta": {"codebuddy.ai": {"requestId": rid}},
            }})
            evs.append({"jsonrpc": "2.0", "method": "session/update", "params": {
                "sessionId": cid,
                "update": {"sessionUpdate": "agent_message_chunk",
                           "content": {"type": "text", "text": m.get("content", "")},
                           "messageId": m.get("id", ""),
                           "status": "completed",
                           "_meta": {"codebuddy.ai": {"requestId": rid}}},
            }})
            if _rs:
                evs.append({"jsonrpc": "2.0", "method": "session/update", "params": {
                    "sessionId": cid,
                    "update": {"sessionUpdate": "agent_thought_chunk",
                               "content": {"type": "text", "text": _rs},
                               # messageId 与正文一致（实时同构）；isMeta 会让前端当元数据不渲染
                               "messageId": m.get("id", ""),
                               "status": "completed",
                               "_meta": {"codebuddy.ai": {"requestId": rid,
                                                          "conversationRequestId": rid}}},
                }})
            evs.append({"jsonrpc": "2.0", "method": "session/update", "params": {
                "sessionId": cid,
                "update": {"sessionUpdate": "session_info_update",
                           "_meta": {"codebuddy.ai": {"phase": "writeEndBegin"}}},
            }})
            # 完成兜底（同实时 extra）：实时路径无 user_message_chunk → currentRequestId 未建立，
            # 顶层 endTurn 可能无法定位消息；session_info_update(status:completed) 触发官方同款完成分支
            evs.append({"jsonrpc": "2.0", "method": "session/update", "params": {
                "sessionId": cid,
                "update": {"sessionUpdate": "session_info_update",
                           "_meta": {"codebuddy.ai": {"status": "completed"}}},
            }})
        evs.append({"jsonrpc": "2.0", "method": "session/update", "params": {
            "sessionId": cid,
            "update": {"sessionUpdate": "usage_update", "size": 16384, "used": 128},
        }})
        return evs

    def _sse_begin(self, cid):
        """★立即发送 SSE 响应头 + 首个 teams 帧并 flush（必须在任何阻塞等待之前调用）。

        前端 ACP 传输层 `connect()` 的第一步就是开这条 GET SSE 流，并等待首字节/首帧；
        若服务端在 `end_headers()` 之前先 wait（例如等 session/load 的 3s），connect 会因
        connectionTimeout 失败 → **initialize 根本不会发出** → 之后 session/load、sessionConfigs
        绑定、setupSessionEventListeners 全部不成立 → 收到的 agent_thought_chunk /
        agent_message_chunk 无人消费，界面只剩"已处理 Ns / 等待云端响应…"。
        实测证据：GET /_acp/<cid> 2.9s 发起、5.9s 才有响应头（正好等于 wait(3)），
        而整场没有任何 initialize POST。
        """
        if getattr(self, "_sse_conn_id", None):
            return self._sse_conn_id
        conn_id = "local-acp-" + uuid.uuid4().hex[:12]
        self._sse_conn_id = conn_id
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store")
        self.send_header("Connection", "close")
        self.send_header("Acp-Connection-Id", conn_id)
        # 会话级 cid cookie：前端 dBn 以绝对路径拼接到 e2bEndpoint 的 origin，导致根路径
        # /filesystem.Filesystem/{Method} 请求丢失 cid；用 wb_cid 回传会话 id，供根路径 RPC 恢复。
        if cid:
            try:
                self.send_header("Set-Cookie", "wb_cid=" + str(cid) + "; Path=/; Max-Age=7200; SameSite=Lax")
                global _last_active_cid
                _last_active_cid = cid
            except Exception:
                pass
        self.end_headers()
        # 官方 ACP SSE 首事件：_codebuddy.ai/teams（环境/成员就绪信号）
        teams_ev = {"jsonrpc": "2.0", "method": "_codebuddy.ai/teams", "params": {
            "sessionId": cid or "",
            "type": "user_joined",
            "userId": "e4a4f66c-f0ff-47b9-9c3c-9b3b294ec51c",
            "teamId": cid or "",
        }}
        try:
            self.wfile.write(("event: message\ndata: " + json.dumps(teams_ev, ensure_ascii=False) + "\n\n").encode("utf-8"))
            self.wfile.flush()
        except (BrokenPipeError, OSError):
            pass
        return conn_id

    def _send_sse_events(self, evs, hold_extra=None):
        # 响应头与首帧已由 _sse_begin 立即发出（供 connect() 判定流已建立）；此处只在未发时补发。
        self._sse_begin(hold_extra)
        out = []
        for ev in evs:
            out.append("event: message")
            out.append("data: " + json.dumps(ev, ensure_ascii=False))
            out.append("")
        payload = "\n".join(out) + "\n"
        try:
            # 分块写 + 事件间小延迟：前端 React 对同批事件批量处理后统一渲染，收尾事件
            # （endTurn/session_info_update/isFinalStop）会先于消息 DOM 渲染被消费，导致最后一条
            # 消息永远停留在"已处理/思考中"（processing）。逐事件 flush 让消息先渲染再收尾。
            if len(evs) > 2:
                for ev in evs:
                    blk = "event: message\ndata: " + json.dumps(ev, ensure_ascii=False) + "\n\n"
                    self.wfile.write(blk.encode("utf-8"))
                    self.wfile.flush()
                    time.sleep(0.03)
            else:
                self.wfile.write(payload.encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, OSError):
            return
        # 成功写出标记：30s 兜底重推判断用（已成功推过且 <60s 不重推，避免前端已渲染后重推
        # replay 双路径重复渲染——实测 reload 后"赛跑赛跑"重复根因）
        try:
            _acp_sent_ok[hold_extra or cid] = time.time()
        except Exception:
            pass
        # 动态 hold：仅当该会话有进行中的 ark 调用时才保持长连接（最多 60s，等回复实时推送）。
        # 无发送时保持 1s 后关闭——hold 0（立即关）会让前端认为 SSE 连接异常而重新 initialize
        # （会话状态重置、已发消息挂起"思考中"）；1s 属于正常轮询节奏，前端不触发重连，
        # 且大幅缩短新会话初始化总耗时（前端每个 POST 等上一条 SSE GET 流 EOF 才发下一个
        # 初始化 RPC——hold 3s × 10 步 = 30s 实测初始化 41s 的根因，1s 后初始化 ~10s）。
        # 注意 hold 不能固定过长（原 20s/300s）；回复由 _acp_extra 缓存 + 前端轮询 GET 补推
        # （messageId 幂等不重复）。
        if hold_extra:
            # 入口快照 evs 已在上方下发。历史/重放分支会把同一份快照回填进 _acp_extra；若如此则丢弃，
            # 避免重复下发（agent_message_chunk 对同 messageId 是"追加"语义，重发会双写正文）。
            _ex0 = _acp_extra.get(hold_extra)
            if isinstance(_ex0, dict) and _ex0.get("events") is evs:
                _acp_extra.pop(hold_extra, None)
            _was_active = bool(_ark_inflight.get(hold_extra))
            # ★ 统一实时下发循环：只要 _acp_extra 有新事件就 flush（思考/正文边生成边显示）；
            # ark 仍在跑就一直等；ark 结束后再留一小段空闲窗口收尾（endTurn/completed 可能紧随
            # 最后一条正文），确认无新增量后才关闭。这样既不会丢掉收尾事件，也不会把增量憋到
            # 连接关闭才一次性下发（用户之前只看到倒计时/一次性蹦出的根因）。
            _deadline = time.time() + 300
            _idle = None
            _t0 = time.time()
            _reason = "deadline"
            _flushed = 0
            _last_ka = time.time()
            try:
                with open(os.path.join(LOG_DIR, "sse_hold.log"), "a", encoding="utf-8") as _hf:
                    _hf.write(time.strftime("%H:%M:%S") + " HOLD_START cid=%s inflight=%s evs=%d\n" % (
                        hold_extra, _was_active, len(evs or [])))
            except Exception:
                pass
            try:
                while time.time() < _deadline:
                    _ex = _acp_extra.get(hold_extra)
                    if isinstance(_ex, dict) and _ex.get("events"):
                        _batch = list(_ex.get("events") or [])
                        # 先清空队列；只把"真正写出成功"的事件视为已消费。写失败时把未写出
                        # 的部分回填队首 —— 前端 SSE GET 有 30s AbortController 上限、刷新/断网
                        # 都会中途掐断连接，原实现"先 pop 再写"会把已 pop 未写出的增量永久丢失
                        # （实测回复被截断、末尾只剩一小段）。
                        try:
                            del _ex["events"][:]
                        except Exception:
                            pass
                        _sent = 0
                        try:
                            for _i, _ev in enumerate(_batch):
                                self.wfile.write(("event: message\ndata: " + json.dumps(_ev, ensure_ascii=False) + "\n\n").encode("utf-8"))
                                self.wfile.flush()
                                _sent = _i + 1
                                if _i % 4 == 3:
                                    time.sleep(0.004)  # 让 React 有机会渲染，但不拖慢整体吞吐
                        except (BrokenPipeError, OSError):
                            try:
                                _rest = _batch[_sent:]
                                if _rest:
                                    _e2 = _acp_extra.get(hold_extra)
                                    if not isinstance(_e2, dict):
                                        _e2 = {"ts": time.time(), "events": []}
                                        _acp_extra[hold_extra] = _e2
                                    _e2["ts"] = time.time()
                                    _e2["events"][:0] = _rest
                            except Exception:
                                pass
                            _reason = "brokenpipe(kept=%d)" % (len(_batch) - _sent)
                            raise
                        _flushed += _sent
                        _idle = None
                        continue
                    if not _ark_inflight.get(hold_extra):
                        # ark 空闲也**不要关闭连接**：官方 ACP SSE 是长连接。实测（Playwright +
                        # 逐帧抓包）空闲 1s 就关会让前端每 ~2s 重连一次并重新 initialize（发消息前
                        # 已出现 6 次 initialize），每次重连建立新的连接版本 → 前端 AgentNewAdapter
                        # 的 sessionConfigs 里没有该会话 → setupSessionEventListeners() 从不执行
                        # → 收到的 agent_thought_chunk / agent_message_chunk 全部无人消费，
                        # 界面只剩"已处理 Ns / 等待云端响应…"（即用户反复反馈的现象）。
                        # 因此这里改为长时间持有 + 15s 心跳注释帧保活，仅在写失败或到期时退出。
                        _now_ka = time.time()
                        if _was_active and _idle is None:
                            _idle = _now_ka
                        if _now_ka - _last_ka > 15:
                            try:
                                self.wfile.write(b": keepalive\n\n")
                                self.wfile.flush()
                                _last_ka = _now_ka
                            except (BrokenPipeError, OSError):
                                _reason = "brokenpipe(keepalive)"
                                raise
                    else:
                        _idle = None
                    time.sleep(0.02)
            except (BrokenPipeError, OSError):
                _reason = _reason if _reason != "deadline" else "brokenpipe"
            except Exception as _he:
                _reason = "exc:" + str(_he)[:80]
            try:
                with open(os.path.join(LOG_DIR, "sse_hold.log"), "a", encoding="utf-8") as _hf:
                    _hf.write(time.strftime("%H:%M:%S") + " HOLD_EXIT cid=%s reason=%s held=%.1fs flushed=%d\n" % (
                        hold_extra, _reason, time.time() - _t0, _flushed))
            except Exception:
                pass

    def _serve_acp(self, path, cid, is_post=False):
        """本地假 ACP：SSE 推 session/update 消息事件 / POST 返回 JSON-RPC 最小 result / queue 端点推历史事件"""
        if not cid:
            self._send(404, {"error": "not found"}, "application/json; charset=utf-8")
            return
        # queue 端点：/_acp/{cid}/tasks/{cid}/queue（前端 CloudQueueManager 期望 JSON 队列负载）
        if "/tasks/" in path and path.rstrip("/").endswith("/queue"):
            if is_post:
                try:
                    body_len = int(self.headers.get("Content-Length") or 0)
                    self.rfile.read(body_len) if body_len else None
                except Exception:
                    pass
            self._send(200, {"code": 0, "msg": "OK", "requestId": "local",
                             "data": {"items": [], "queueVersion": 1}},
                       "application/json; charset=utf-8")
            return
        # 读该会话的本地聊天 stub
        chat = {}
        stub_path = os.path.join(ROOT, "stub_chat", cid + ".json")
        try:
            with open(stub_path, encoding="utf-8") as fh:
                chat = json.load(fh)
        except OSError:
            chat = {"messages": []}
        msgs = chat.get("messages") or []
        now = int(time.time() * 1000)
        acp_msgs = []
        for i, m in enumerate(msgs):
            role = "assistant" if m.get("role") == "assistant" else "user"
            acp_msgs.append({
                "id": cid + "-m" + str(i),
                "role": role,
                "content": m.get("content", ""),
                "createdAt": now - (len(msgs) - i) * 60000,
                "sessionId": cid,
                "state": "completed",
            })
        if is_post:
            # POST：JSON-RPC（initialize/session/prompt 等）返回最小 result；
            # 发送消息后向活跃 SSE 连接追加 AI 回复事件（官方组件渲染）
            try:
                body_len = int(self.headers.get("Content-Length") or 0)
                req = json.loads(self.rfile.read(body_len) or b"{}") if body_len else {}
            except Exception:
                req = {}
            method = req.get("method") or ""
            rid = req.get("id") or ""
            # ____ backend 扩展请求（产物模块文件树需要 cwd）____
            # 前端 ACP 客户端经 callMethod("__backend__", {type:"backend", params:{type:"backend:get-session-request", params:{sessionId}}})
            # 读取 result.data.session.cwd 填充 sessionCwdMap，进而驱动 currentConversationCwd。
            # 若不回 cwd，实时会话（非 reload 直开）点开「查看工作空间」会因 cwd 为空而显示"空目录"。
            if method == "__backend__":
                _bp = req.get("params") or {}
                _inner = _bp.get("params") or {}
                _btype = _inner.get("type") or ""
                if _btype == "backend:get-session-request":
                    _bsid = _inner.get("sessionId") or cid
                    _now_iso = time.strftime("%Y-%m-%dT%H:%M:%S+08:00")
                    _sess = {
                        "sessionId": _bsid, "status": "active", "cwd": "/workspace",
                        "name": "new-session", "createdAt": _now_iso, "updatedAt": _now_iso,
                        "type": "local",
                    }
                    self._send(200, {"jsonrpc": "2.0", "id": rid,
                                     "result": {"data": {"session": _sess}}},
                               "application/json; charset=utf-8")
                    return
                # 其余 backend 请求（list/delete/rename 等）返回空 data，避免前端 Promise 卡死
                self._send(200, {"jsonrpc": "2.0", "id": rid, "result": {"data": {}}},
                           "application/json; charset=utf-8")
                return
            # 前端 history replay 以 session/load 为起点：置位让历史 SSE 流等待后再推（防事件早到被丢弃）
            if method == "session/load":
                _acp_session_load_seen.setdefault(cid, threading.Event()).set()
                _acp_hist_fresh[cid] = time.time()
                # 刷新/直开：session/load 之后不会再有新 GET，必须主动补推历史（否则"暂无对话记录"）
                try:
                    threading.Timer(0.35, _wb_replay_hist_after_load, args=(cid,)).start()
                except Exception:
                    pass
            # 记录最近一次发消息时间：GET 分支据此区分"POST 后的轮询（增量）"与"URL 直开/reload（推历史）"
            if method in ("session/prompt", "session/resume", "session/new"):
                _acp_last_post[cid] = time.time()
            # 调试日志：诊断前端重复 POST 与 ark 触发
            try:
                with open(os.path.join(LOG_DIR, "acp_debug.log"), "a", encoding="utf-8") as _df:
                    _df.write(time.strftime("%H:%M:%S") + " POST cid=%s method=%s rid=%s body=%s\n" % (
                        cid, method, str(rid)[:40], json.dumps(req, ensure_ascii=False)[:900]))
            except Exception:
                pass
            if method in ("session/prompt", "session/resume", "session/new"):
                # 提取本次用户消息文本（前端补丁按官方 ACP prompt 协议提交）
                user_text = ""
                skill_refs = []
                params = req.get("params") or {}
                if isinstance(params, dict):
                    p = params.get("prompt") or {}
                    # 官方 ACP 协议：prompt 是数组 [{"type":"text","text":...}]（浏览器真实发送格式）
                    if isinstance(p, list):
                        for blk in p:
                            if isinstance(blk, dict) and blk.get("type") == "text" and isinstance(blk.get("text"), str):
                                user_text = blk.get("text") or ""
                                break
                    elif isinstance(p, dict) and isinstance(p.get("text"), str):
                        user_text = p.get("text")
                    elif isinstance(params.get("input"), list):
                        for blk in params["input"]:
                            if isinstance(blk, dict) and blk.get("role") == "user":
                                for c in (blk.get("content") or []):
                                    if isinstance(c, dict) and c.get("type") == "input_text":
                                        user_text = (c.get("text") or "")
                    # 技能引用：从 prompt 块提取 skill://（对齐官方 @skill → resource_link 机制）
                    skill_refs = _collect_skill_refs(p if isinstance(p, list) else ([p] if isinstance(p, dict) else []))
                    # 原始 prompt 转储：诊断真实结构（resource_link / _meta.mentionType 等）
                    try:
                        with open(os.path.join(LOG_DIR, "prompt_dump.log"), "a", encoding="utf-8") as _pf:
                            _pf.write(time.strftime("%H:%M:%S") + " cid=%s prompt=%s\n" % (
                                cid, json.dumps(p, ensure_ascii=False)[:2500]))
                    except Exception:
                        pass
                user_text = (user_text or "").strip()
                # 只 @技能、没打字时也触发一次（否则整段被跳过，技能永远不响应）
                if not user_text and skill_refs:
                    user_text = "（用户引用了技能 %s，请按其技能说明响应）" % "、".join(
                        [(n or s) for s, n in skill_refs])
                if user_text:
                    # 清洗：前端虚拟列表把新消息与历史 user 消息合并渲染在同一节点，
                    # wbArkWatch 轮询取到的是拼接文本，这里去掉历史 user 文本后缀还原真实新消息
                    hist_user_texts = []
                    try:
                        with open(os.path.join(ROOT, "stub_chat", cid + ".json"), encoding="utf-8") as _fh:
                            _chat0 = json.load(_fh)
                        hist_user_texts = [str(m.get("content") or "").strip() for m in (_chat0.get("messages") or [])
                                           if m.get("role") != "assistant" and str(m.get("content") or "").strip()]
                    except OSError:
                        pass
                    cleaned = user_text
                    for h in sorted(hist_user_texts, key=len, reverse=True):
                        if len(h) >= 6 and cleaned.endswith(h) and len(cleaned) > len(h) + 1:
                            cleaned = cleaned[:-len(h)].strip()
                            break
                    user_text = cleaned or user_text
                    # 去重：① 重发历史消息（wbArkWatch 基线不全）或拼接还原后已存在 → 不调 ark；
                    # ② 同 cid 短窗口（5s，覆盖 wbArkWatch 2s 轮询重复发送）内相同/拼接递增文本只调一次 ark。
                    # 注意窗口不能过长（原 60s）：用户真实连发相同消息（>5s）应得到独立回复，不能误伤。
                    last = _ark_last.get(cid)
                    now_t = time.time()
                    dup = user_text in hist_user_texts
                    if not dup and last:
                        same = user_text == last["text"]
                        incr = user_text.endswith(last["text"]) and now_t - last["ts"] < 5
                        dup = same or incr
                    try:
                        with open(os.path.join(LOG_DIR, "acp_debug.log"), "a", encoding="utf-8") as _df:
                            _df.write(time.strftime("%H:%M:%S") + "  prompt cid=%s text=%s dup=%s last=%s\n" % (
                                cid, user_text[:60], dup, json.dumps(last, ensure_ascii=False)[:80]))
                    except Exception:
                        pass
                    if not dup:
                        _ark_last[cid] = {"text": user_text, "ts": now_t}
                        # 同步置位：前端在发送后建立的 SSE GET 轮询看到 inflight 才保持长连接等回复
                        # 必须用时间戳（watchdog 按 now-start>130 判断超时）；布尔 True 在 Python 中
                        # 被当作 1，虽然 now-1 也 >130，但与其他线程写入的时间戳语义混用易出边界问题。
                        _ark_inflight[cid] = time.time()
                        # 预生成用户消息 id（POST 响应与持久化线程用同一 id：前端乐观消息对齐服务端 id，
                        # historyMode 渲染时同 id 幂等替换，避免同一消息显示两次）。
                        # 关键：官方前端在 prompt params._meta["codebuddy.ai/conversationRequestId"] 携带
                        # 乐观 requestId（UUID），官方后端以它作为消息 id 回传，前端才能把乐观消息与
                        # 服务端消息对齐（否则同一消息显示两次、回复挂错轮次——实测）。必须优先用它。
                        _params_meta = (req.get("params") or {}).get("_meta") or {}
                        conv_req_id = (_params_meta.get("codebuddy.ai/conversationRequestId") or "").strip()
                        u_msg_id = conv_req_id or (cid + "-u-" + str(int(now_t * 1000)))
                        # 立即落库用户消息（不等 ark 返回）：前端刷新/重连时用户消息不丢；
                        # ark 慢（复杂问题）期间 json 已含 user，watchdog 兜底写错误也能持久化（杜绝空会话）。
                        try:
                            _upath = os.path.join(ROOT, "stub_chat", cid + ".json")
                            try:
                                with open(_upath, encoding="utf-8") as _ufh:
                                    _uchat = json.load(_ufh)
                            except OSError:
                                _uchat = {"messages": []}
                            _ums = _uchat.setdefault("messages", [])
                            _uexist = [str(m.get("content") or "").strip() for m in _ums
                                       if m.get("role") != "assistant" and str(m.get("content") or "").strip()]
                            if user_text not in _uexist:
                                _um0 = {"role": "user", "content": user_text,
                                        "ts": int(now_t * 1000), "id": u_msg_id, "requestId": u_msg_id}
                                if skill_refs:
                                    _um0["skills"] = [[s, n] for s, n in skill_refs]
                                _ums.append(_um0)
                                with open(_upath, "w", encoding="utf-8") as _ufh:
                                    json.dump(_uchat, _ufh, ensure_ascii=False, indent=1)
                        except Exception:
                            pass
                        threading.Thread(target=_call_ark, args=(cid, user_text, u_msg_id, skill_refs), daemon=True).start()
                    else:
                        # dup 拦截：从 json 取该消息的 id 返回（前端 pending 消息对齐）
                        u_msg_id = None
                        try:
                            with open(os.path.join(ROOT, "stub_chat", cid + ".json"), encoding="utf-8") as _fh2:
                                _chat2 = json.load(_fh2)
                            for _m in (_chat2.get("messages") or []):
                                if _m.get("role") != "assistant" and str(_m.get("content") or "").strip() == user_text:
                                    u_msg_id = _m.get("id")
                                    break
                        except Exception:
                            pass
                        if not u_msg_id:
                            u_msg_id = cid + "-u-" + str(int(now_t * 1000))
            rid = req.get("id")
            if rid is not None:
                if method == "initialize":
                    # 前端 URL 直开/重载：先 GET 建立 SSE（推了历史），随后 initialize 会重置前端状态
                    # 丢弃早到事件 → 重置 pushed 让 initialize 后的 GET 重新推历史（否则页面空会话）
                    _acp_pushed_count[cid] = 0
                if method in ("session/new", "session/load", "session/resume"):
                    # ★ 关键契约（前端 bundle 实证，缺一不可）：
                    #   buildActiveSession(): session.setModes(t.modes?.availableModes, t.modes?.currentModeId)
                    #                         const a=extractAvailableModels(t) → t.models?._meta?.["codebuddy.ai"]?.availableModels
                    #   随后 CloudAgentAdapter.resolveAndSetMode/Model 在 availableModes/availableModels 为空时
                    #   **直接 throw**（"availableModes is empty, cannot set mode: craft"）→ createNewSession /
                    #   loadSession 失败 → setupSessionEventListeners() 从未执行 → 所有 agent_thought_chunk /
                    #   agent_message_chunk 无人消费，界面只剩"已处理 Ns / 等待云端响应…"（用户反复反馈的现象）。
                    # 因此 session/new 与 session/load 必须回 modes + models（官方 NewSessionResponse 形状）。
                    _models_list = [
                        {"id": "fast-model", "name": "快速", "description": "快速响应", "isDefault": True},
                        {"id": "auto", "name": "自动", "description": "自动选择"},
                        {"id": "hy4-preview", "name": "Hy4", "description": "Hy4 预览"},
                        {"id": "deepseek-v4-pro", "name": "DeepSeek V4 Pro", "description": "深度推理"},
                    ]
                    _cur_model = "fast-model"
                    self._send(200, {"jsonrpc": "2.0", "id": rid, "result": {
                        "protocolVersion": 1,
                        "sessionId": cid,
                        "modes": {
                            "availableModes": [
                                {"id": "default", "name": "Default", "description": "默认模式"},
                                {"id": "craft", "name": "Craft", "description": "编码/执行模式"},
                                {"id": "ask", "name": "Ask", "description": "问答模式"},
                                {"id": "plan", "name": "Plan", "description": "规划模式"},
                            ],
                            "currentModeId": "default",
                            "_meta": {},
                        },
                        "models": {
                            "currentModelId": _cur_model,
                            "availableModels": _models_list,
                            "_meta": {"codebuddy.ai": {"availableModels": _models_list,
                                                       "currentModelId": _cur_model}},
                        },
                        "configOptions": [
                            {"id": "language", "name": "语言", "currentValue": "简体中文",
                             "options": [{"value": "简体中文", "name": "简体中文"},
                                         {"value": "English", "name": "English"}]},
                        ],
                        "_meta": {"codebuddy.ai": {"cwd": "/workspace"}},
                    }}, "application/json; charset=utf-8")
                elif method in ("session/prompt", "session/resume") and user_text:
                    # prompt 响应带 messageId（与持久化/extra 推送一致）：前端乐观消息按 id 对齐，
                    # historyMode 渲染时替换而非重复；无 messageId 时前端会保留本地临时 id 导致同一消息显示两次。
                    # 多字段冗余：前端 SDK 对齐乐观消息可能读 result.messageId / requestId / turnId /
                    # message[0].id 任一（实测单 messageId 时新会话首条乐观 id 仍为前端 UUID，delta 推的
                    # user_message_chunk 无法关联 → 回复挂错轮次）；全部给出统一 u_msg_id 提高命中。
                    _send_obj = {
                        "messageId": u_msg_id,
                        "requestId": u_msg_id,
                        "turnId": u_msg_id,
                        "id": u_msg_id,
                        "protocolRequestId": u_msg_id,
                        "accepted": True,
                        "status": "completed",
                        "sessionId": cid,
                        "protocolVersion": 1,
                        "message": {"id": u_msg_id, "role": "user",
                                    "content": [{"type": "text", "text": user_text}],
                                    "sessionId": cid, "state": "completed",
                                    "requestId": u_msg_id},
                    }
                    self._send(200, {"jsonrpc": "2.0", "id": rid, "result": _send_obj}, "application/json; charset=utf-8")
                else:
                    # 对齐线上真实 initialize 响应：result 含 agentCapabilities.loadSession 等（前端历史加载依赖）。
                    # agentCapabilities 补全 promptCapabilities/mcpCapabilities（前端 ACP 客户端 connect 后
                    # 据此进入 session/load 流程——缺失会导致整页加载场景不发 session/load、历史不渲染）
                    self._send(200, {"jsonrpc": "2.0", "id": rid, "result": {
                        "protocolVersion": 1,
                        "sessionId": cid,
                        "agentId": "default-codebuddy-agent",
                        "agentDisplayName": "WorkBuddy",
                        "agentCapabilities": {
                            # loadSession=true：历史会话经 ACP session/load + 事件流渲染（实测可靠）；
                            # loadSession=false 会让前端尝试 CloudHistory download（jsonl），
                            # 但 download 仅服务"云端历史"功能，不用于消息渲染，且 schema 拒绝 content
                            # 数组（Zs 单对象），故维持 true。
                            "loadSession": True,
                            "promptCapabilities": {"image": True, "audio": False, "embeddedContext": True},
                            "mcpCapabilities": {"http": True, "sse": True},
                            "elicitation": {"form": True, "url": True},
                            "extensions": ["session/steer"],
                            "_meta": {"codebuddy.ai": {"telemetryClientInfo": {"fields": []}}},
                        },
                        # 2026-10-17：补齐 initialize 响应 schema（acp SDK Zs）字段 agentInfo/authMethods，
                        # 前端 ACP 客户端 connect 完成后读取 agentInfo 驱动 session/load 流程。
                        "agentInfo": {
                            "id": "default-codebuddy-agent",
                            "name": "WorkBuddy",
                            "description": "WorkBuddy AI Agent",
                            "version": "1.0.0",
                            "organization": "WorkBuddy",
                        },
                        "authMethods": [],
                        "clientCapabilities": {},
                    }}, "application/json; charset=utf-8")
            else:
                self._send(200, {"jsonrpc": "2.0", "result": {}}, "application/json; charset=utf-8")
            return
        # GET：SSE 流（实时路径）
        # 历史消息只在"会话加载"（POST session/load 后首次 GET）推送一次；轮询 GET 不重复推历史，
        # 否则前端每次轮询都追加一份历史（同 id 消息不幂等）→ 回复文本渲染 N 次（实测 5 次）。
        # 发送后的回复由 _acp_extra 缓存实时推送（messageId 幂等），新消息靠前端乐观渲染兜底。
        # ★ 先建流：响应头 + 首帧立即 flush。必须在任何 wait/阻塞之前——
        #   前端 ACP transport.connect() 以"SSE 流已建立"为前提才 POST initialize；
        #   这里若先等 session/load（原实现 wait(3)），connect 会超时 → 整个会话永不绑定。
        try:
            self._sse_begin(cid)
        except (BrokenPipeError, OSError):
            return
        # ★ 修复（2026-10-21）：每次新建 SSE 连接（打开/刷新/直开会话）都把该 cid 的
        #   _acp_pushed_count / _acp_pushed_ts 归零。否则同一会话被加载过一次后，内存里残留
        #   pushed=1，下次打开时重放逻辑判定"已推过" → 跳过同步重放，历史只能走异步 _acp_extra
        #   通道；而该通道对部分会话前端不渲染 → 时间线显示「暂无对话记录」。归零后首次 GET 必走
        #   `if pushed < need` 的同步重放分支（evs>0，已验证好会话即此路径），前端可靠渲染历史。
        #   幂等性由 messageId 保证，重复重放不会双写正文。
        _acp_pushed_count[cid] = 0
        _acp_pushed_ts.pop(cid, None)
        if len(msgs) > 0:
            # 等待本次打开对应的 session/load（POST 把 _acp_hist_fresh 置为当前时间戳）完成——它驱动
            # 前端 ACP 客户端连接 sessionConfigs 并装载事件监听器；监听器就位前 dump 重放事件会被丢弃
            # （旧版空白根因）。判定条件用"时间戳 >= 本次 GET 起始时刻"，避免命中上一次打开遗留的陈旧
            # hist_fresh：快速重开同一会话时旧 flag 已置位 → 不等新 session/load 就提前 dump → 前端监听器
            # 未就绪 → 第二次打开仍空白。等待期间每 0.5s 发一条 SSE 注释保活；上限 6s（session/load 迟到/
            # 缺失时仍按全量重放兜底，不会饿死 SSE）。
            _t0 = time.time()
            _deadline = _t0 + 6
            while time.time() < _deadline:
                if (_acp_hist_fresh.get(cid) or 0) >= _t0:
                    break
                try:
                    self.wfile.write(b": keepalive\n\n"); self.wfile.flush()
                except (BrokenPipeError, OSError):
                    return
                time.sleep(0.5)
        try:
            # ★ 鲁棒交付（2026-10-21 收口）：凡会话含消息，每条新建 SSE 连接都确定性地全量重放历史。
            # 旧实现靠 _acp_hist_fresh 时序判定"是否首帧"，前端 initialize 重连/组件重挂载会产生多条
            # SSE 连接，竞态下前端最终绑定的那条常错过 hist_fresh → evs=0 → 「暂无对话记录」（实测偶发空白）。
            # 现改为：每条连接独立重放全量历史（messageId 幂等，前端不重复渲染）；实时回复经下方
            # _send_sse_events 的 hold 循环按 _acp_extra 增量下发，与历史重放互不干扰——重放后
            # _acp_extra 同源对象被 pop（见 _send_sse_events 行 2803），避免同一连接二次下发造成双渲染。
            if len(msgs) > 0:
                try:
                    # 未绑定形式调用（与 _wb_replay_hist_after_load 定时器一致，已验证稳定返回全量事件）；
                    # 绑定实例调用 self._acp_replay_events(cid, msgs, now) 在多线程下偶发返回 0，故统一走此形式。
                    evs = Handler._acp_replay_events(None, cid, msgs, now)
                except Exception:
                    evs = []
                _acp_pushed_count[cid] = sum(1 for m in msgs if m.get("role") == "assistant")
                _acp_pushed_ts[cid] = time.time()
                _acp_extra[cid] = {"ts": time.time(), "events": evs}
            else:
                evs = []
        except Exception:
            evs = []
        if evs:
            # 已推回复：extra 保留 TTL（120s）供重连后的 GET 兜底重推（messageId 幂等不重复渲染），
            # 不在此立即 pop——原实现推送即清，若该次 SSE 连接在前端侧断开，后续轮询 delta 恒空
            # 且 extra 已清 → 前端永久"等待云端响应"（实测 11m57s 卡死）。TTL 到期自然过期。
            _acp_extra.setdefault(cid, {"ts": time.time(), "events": []})
        try:
            self._send_sse_events(evs, hold_extra=cid)
        except Exception:
            pass

    def do_GET(self):
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        # 本地沙箱数据端点（/sbx/<cid>/files）：前端文件面板走本地磁盘而非 e2b.dev
        if self._handle_sandbox_files("GET", parsed):
            return
        if path == "/":
            path = "/index.html"

        # 0) 资料库独立应用页面路由（SPA：/space/home 等服务 local/space.html）
        #    排除 API 形态路径（/space/api/*、/space/collab/* 走 API/stub 分支）
        if path.startswith("/space/") and not path.startswith("/space/api/") and not path.startswith("/space/collab/"):
            if os.path.exists(os.path.join(ROOT, "space.html")):
                self._serve_file(os.path.join(ROOT, "space.html"))
                return

        # 0) 本地假 ACP 端点
        if path.startswith("/_acp/"):
            cid = path[len("/_acp/"):].rstrip("/")
            self._serve_acp(path, cid, False)
            return

        # 0.6) 实时回合状态端点（前端 wbLiveStream 补丁轮询）：返回本轮已累积的思考/正文 + 是否结束。
        # 与 ACP SSE 同源同序（_live_append 与 _acp_emit 成对调用），因此这里的内容就是模型真实增量，
        # 不是事后从 json 反推的"假流式"。前端按官方 .cr-reasoning/.cr-collapse 结构渲染。
        if path.startswith("/_wb/live/"):
            cid = path[len("/_wb/live/"):].rstrip("/")
            t = _live_turn.get(cid) or {}
            inflight = bool(_ark_inflight.get(cid))
            _ts = t.get("ts") or 0
            # 时效约束：只对"进行中 / 结束 90s 内"的回合生效。否则重开旧会话时会把上一轮的
            # 实时块重新贴到页面上（历史渲染由官方管线负责，本补丁不越界）。
            _fresh = inflight or (bool(t) and (time.time() - _ts) < 90)
            self._send(200, {
                "thought": (t.get("thought") or "") if _fresh else "",
                "answer": (t.get("answer") or "") if _fresh else "",
                "done": bool(t.get("done")) and not inflight,
                "inflight": inflight,
                "msgId": t.get("msgId") or "",
                "ts": _ts,
            }, "application/json; charset=utf-8")
            return

        # 0.5) 思考内容端点（前端补丁用）：返回该会话全部 assistant 消息的 reasoning（按顺序）。
        # 前端 index.html 补丁轮询此端点，对"页面加载后新增的回复"插入官方同款"深度思考"折叠卡
        # （不依赖前端 SDK request 状态机；历史 reload 不插入，与官方历史会话无思考区一致）。
        if path.startswith("/_wb/thoughts/"):
            cid = path[len("/_wb/thoughts/"):].rstrip("/")
            data = None
            for cand in (os.path.join(ROOT, "stub_chat", cid + ".json"),
                         os.path.join(ROOT, "stub_chat", cid + ".jsonl")):
                if os.path.exists(cand):
                    try:
                        with io.open(cand, encoding="utf-8") as _fh:
                            if cand.endswith(".jsonl"):
                                _lns = [_l for _l in _fh.read().splitlines() if _l.strip()]
                                _obj = json.loads(_lns[0]) if _lns else {}
                            else:
                                _obj = json.load(_fh)
                        data = _obj
                    except Exception:
                        data = None
                    break
            msgs = (data or {}).get("messages") or []
            thoughts = []
            last_user = ""
            for m in msgs:
                if m.get("role") == "user":
                    last_user = str(m.get("content") or "")
                elif m.get("role") == "assistant" and m.get("reasoning"):
                    c = str(m.get("content") or "")
                    # 锚定片段：取正文中最长的纯文本行（无表格竖线/无 markdown 符号）——正文必渲染该行、
                    # 跨轮内容不同→片段唯一；历史轮兼用消息 id，实时轮 frame 无 assistant id 时兜底此片段
                    best = ""
                    for _l in c.split("\n"):
                        _ls = _l.strip()
                        if "|" in _ls or not _ls or _ls.startswith(("**", "#", "-", ">", "1.", "2.")):
                            continue
                        if len(_ls) > len(best):
                            best = _ls
                    anchor = (best[:60] if len(best) > 30 else c[len(c) // 2: len(c) // 2 + 40]).strip()
                    thoughts.append({"messageId": m.get("id", ""), "reasoning": m.get("reasoning", ""),
                                     "content": anchor, "userText": last_user})
            self._send(200, {"thoughts": thoughts}, "application/json; charset=utf-8")
            return

        # 0.8) 产物（artifact）接口 —— 右侧「本次会话产物」面板的真实数据协议。
        #   实证（app/assets/main-*.js CloudFileManager.fetchArtifacts）：
        #     const o=`${endpoint}/api/session/artifacts?sessionId=${cid}`
        #     const a=(await s.json()).data?.artifacts
        #   本路由原先**完全未注册** → 落进 _handle_api 默认分支返回 {"code":401,...}
        #   → 前端 a.data.artifacts === undefined → 面板恒为空（用户"为什么没有输出文件"的直接原因之一）。
        #   现在改为读真实磁盘（stub_chat/<cid>/workspace）投影成 artifact 结构，同时提供下载路由。
        if path in ("/api/session/artifacts", "/api/session/artifacts/download"):
            _qs = parse_qs(parsed.query)
            _cidA = (_qs.get("sessionId") or _qs.get("sessionid")
                     or _qs.get("conversationId") or _qs.get("cid") or [""])[0]
            if not _cidA:
                self._send(400, {"code": 400, "msg": "sessionId is required", "data": None},
                           "application/json; charset=utf-8")
                return
            if path.endswith("/download"):
                _rel = (_qs.get("path") or _qs.get("file") or [""])[0]
                try:
                    _fp = _fs_map_path(_cidA, _rel)
                except Exception as _pe:
                    self._send(400, {"code": 400, "msg": "invalid path: %s" % _pe, "data": None},
                               "application/json; charset=utf-8")
                    return
                if not os.path.isfile(_fp):
                    self._send(404, {"code": 404, "msg": "file not found", "data": None},
                               "application/json; charset=utf-8")
                    return
                try:
                    with open(_fp, "rb") as _fh:
                        _data = _fh.read()
                except OSError as _oe:
                    self._send(500, {"code": 500, "msg": "read failed: %s" % _oe, "data": None},
                               "application/json; charset=utf-8")
                    return
                _nm = os.path.basename(_fp)
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(_data)))
                self.send_header("Content-Disposition",
                                 "attachment; filename=\"%s\"; filename*=UTF-8''%s" % (
                                     _nm.encode("ascii", "replace").decode("ascii"), quote(_nm)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                try:
                    self.wfile.write(_data)
                except (BrokenPipeError, ConnectionResetError):
                    pass
                return
            _arts = _artifact_items(_cidA)
            try:
                with open(os.path.join(LOG_DIR, "art_e2e.log"), "a", encoding="utf-8") as _af:
                    _af.write("%s ARTIFACTS_GET cid=%s n=%d\n" % (
                        time.strftime("%H:%M:%S"), _cidA, len(_arts)))
            except Exception:
                pass
            self._send(200, {"code": 0, "msg": "ok",
                             "data": {"artifacts": _arts, "total": len(_arts)}},
                       "application/json; charset=utf-8")
            return

        # 1) API 路由（含显式 stub 映射）
        if API_PREFIX_RE.match(path):
            # 账号 entitlement：线上个人账号实测 403（GET/POST 一致），本地与线上行为一致
            if path in ("/console/user/cloudagent/entitlement", "/v2/user/cloudagent/entitlement"):
                self._send(403, {"error": "access_denied", "error_description": "not_authorized"}, "application/json; charset=utf-8")
                return
            self._handle_api(path)
            return

        # 2) 静态 JSON 数据（根路径，对应 baseUrl="" 的请求）
        root_jsons = {"registry.json", "homepage_registry.json", "categories.json", "featured.json",
                      "expert_center.json", "featuredScenes.json"}
        if path.lstrip("/") in root_jsons:
            name = path.lstrip("/")
            for cand in (os.path.join(ROOT, "playbook", name), os.path.join(ROOT, "expert-marketplace", name)):
                if os.path.exists(cand):
                    self._serve_file(cand)
                    return
            self._send(404, {"code": 404, "msg": "not found"}, "application/json; charset=utf-8")
            return

        # 3) 静态资源（assets / playbook / expert-marketplace / cases / 其他）
        rel = path.lstrip("/")
        # 兼容 JS 动态拼接产生的重复前缀（/assets/assets/xxx → /assets/xxx）：官方资源在 /assets/ 单层，
        # 本地 JS 改写外部 URL 时个别动态 import 会拼出双前缀，静态服务去重保证资源可达。
        if rel.startswith("assets/assets/"):
            rel = rel[len("assets/assets/"):]
            fspath = os.path.join(ROOT, "assets", rel)
            if os.path.isfile(fspath):
                self._serve_file(fspath)
                return
        # 3.5) JSONL 快照动态归一化：历史渲染直接下载 /stub_chat/<cid>.jsonl（静态文件）。
        #   旧数据末尾是纯文本落盘提示（点不动，用户体感"没看到文件"）→ 读盘改写为可点击
        #   文件链接后返回；不改动磁盘文件（幂等，新回合写快照时已自带新格式）。
        if rel.startswith("stub_chat/") and rel.endswith(".jsonl"):
            _jl = os.path.join(ROOT, rel)
            if os.path.isfile(_jl):
                try:
                    with open(_jl, encoding="utf-8") as _fh:
                        _rows = [json.loads(_l) for _l in _fh if _l.strip()]
                    _changed = False
                    for _row in _rows:
                        _upd = (((_row or {}).get("params") or {}).get("update")) or {}
                        if _upd.get("sessionUpdate") == "agent_message_chunk" and "content" in _upd:
                            _newc = _normalize_content_obj(
                                os.path.basename(rel)[:-6], _upd["content"])
                            if _newc is not _upd["content"]:
                                _upd["content"] = _newc
                                _changed = True
                    if _changed:
                        _raw = ("\n".join(json.dumps(_r, ensure_ascii=False) for _r in _rows) + "\n").encode("utf-8")
                        self.send_response(200)
                        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
                        self.send_header("Content-Length", str(len(_raw)))
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        try:
                            self.wfile.write(_raw)
                        except (BrokenPipeError, ConnectionResetError):
                            pass
                        return
                except Exception:
                    pass
            # 无变更/失败 → 继续走下面静态服务（原文件即合法）

        fspath = os.path.join(ROOT, rel)
        if os.path.isfile(fspath):
            self._serve_file(fspath)
            return

        # 4) history 路由 fallback（/app/* 及未知路径 → index.html）
        # 注意：静态资源请求（js/css/svg/图片等）绝不 fallback HTML——浏览器 module script
        # 对返回 text/html 的 .js 严格报错（MIME type checking），级联导致前端渲染缺失。
        # 找不到直接 404，前端 console 能明确显示缺失 URL 便于补全。
        if re.search(r"\.(?:js|mjs|css|svg|png|jpg|jpeg|webp|gif|ico|woff2?|ttf|eot|map|json|mp4)$", path, re.I):
            self._send(404, {"code": 404, "msg": "asset not found", "path": path},
                       "application/json; charset=utf-8")
            return
        idx = os.path.join(ROOT, "index.html")
        self._serve_file(idx)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        # 本地沙箱数据端点（/sbx/<cid>/files）：前端文件面板编辑保存走本地磁盘而非 e2b.dev
        if self._handle_sandbox_files("POST", parsed):
            return
        if path.startswith("/_acp/"):
            cid = path[len("/_acp/"):].rstrip("/")
            self._serve_acp(path, cid, True)
            return
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        # 读取 body（可能被前端消费）
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        # 埋点类直接 204
        if path in ("/v2/report", "/v2/as/genie-baas/control"):
            self._send(204, b"", "text/plain")
            return

        # oneid utoken（官方协议：缺 account_id 返回 400，2026-10-17 官方实测抓包）
        if path.startswith("/contacts/api/oneid/utoken"):
            self._send(400, {"code": 18200,
                             "msg": "cannot determine oneid account_id, pass it in body: oneid: account_id required",
                             "requestId": "local"},
                       "application/json; charset=utf-8")
            return

        # 账号 entitlement：线上个人账号实测 403（access_denied），本地与线上行为一致
        if path in ("/console/user/cloudagent/entitlement", "/v2/user/cloudagent/entitlement"):
            self._send(403, {"error": "access_denied", "error_description": "not_authorized"}, "application/json; charset=utf-8")
            return
        # 用户私有配置查询（官方协议 POST：{items:[{namespace,key}]}）
        if path in ("/console/as/users/private-configs/query", "/console/as/users/private-configs"):
            try:
                req = json.loads(body.decode("utf-8", errors="ignore") or "{}")
            except Exception:
                req = {}
            items_in = req.get("items") or []
            items_out = []
            for it in items_in:
                ns, k = it.get("namespace", ""), it.get("key", "")
                if ns == "keyboard-shortcuts" and k == "overrides":
                    items_out.append({"namespace": ns, "key": k, "found": True,
                                      "value": json.dumps({"version": 1, "overrides": {}})})
                else:
                    items_out.append({"namespace": ns, "key": k, "found": False, "value": None})
            self._send(200, {"code": 0, "msg": "OK", "requestId": "local",
                             "data": {"items": items_out}}, "application/json; charset=utf-8")
            return

        # 回复完成状态上报（官方协议 POST /console/as/conversations/{cid}，body {"status":"completed"}，
        # 线上实测响应 {"code":0,"msg":"OK","requestId":"...","data":{"id":cid}}）
        _cm = re.match(r"^/console/as/conversations/([^/]+)$", path)
        if _cm:
            try:
                _cb = json.loads(body.decode("utf-8", errors="ignore") or "{}")
            except Exception:
                _cb = {}
            self._send(200, {"code": 0, "msg": "OK", "requestId": "local",
                             "data": {"id": _cm.group(1), "status": _cb.get("status", "completed")}},
                       "application/json; charset=utf-8")
            return

        # E2B 文件系统 RPC（官方协议 POST /v2/agentos/links/runtimes/{cid}/filesystem.Filesystem/ListDir，
        # gRPC-Web/Connect 风格，发送消息前置列出工作目录；本地无真实沙箱，返回空目录不阻断对话）
        _fm = re.match(r"^/v2/agentos/links/runtimes/([^/?]+)/filesystem\.Filesystem/([^/?]+)", path)
        if _fm:
            _cidf, _mth = _fm.group(1), _fm.group(2)
            try:
                _resp = _handle_fs_rpc(_cidf, _mth, body)
                self._send(200, _resp, "application/json; charset=utf-8")
            except ValueError as _ve:
                self._send(400, {"error": str(_ve)}, "application/json; charset=utf-8")
            except Exception as _ee:
                self._send(200, {}, "application/json; charset=utf-8")
            return

        # 根路径 E2B 文件系统 RPC（前端 dBn 把绝对路径 /filesystem.Filesystem/{Method} 拼到
        # e2bEndpoint 的 origin，导致 cid 丢失在路径里 → 落到根路径；cid 由 wb_cid cookie 回传，
        # 无 cookie 时回退到最近活动会话）。落盘目录与 cid 前缀版一致：stub_chat/<cid>/workspace。
        _fm2 = re.match(r"^/filesystem\.Filesystem/([^/?]+)", path)
        if _fm2:
            _mth2 = _fm2.group(1)
            _ck = self.headers.get("Cookie") or ""
            _cid2 = ""
            for _part in _ck.split(";"):
                _part = _part.strip()
                if _part.startswith("wb_cid="):
                    _cid2 = _part[len("wb_cid="):]
                    break
            if not _cid2:
                _cid2 = globals().get("_last_active_cid") or ""
            if not _cid2:
                self._send(400, {"error": "missing conversation id"}, "application/json; charset=utf-8")
                return
            try:
                _resp = _handle_fs_rpc(_cid2, _mth2, body)
                self._send(200, _resp, "application/json; charset=utf-8")
            except ValueError as _ve:
                self._send(400, {"error": str(_ve)}, "application/json; charset=utf-8")
            except Exception as _ee:
                self._send(200, {}, "application/json; charset=utf-8")
            return

        # 创建会话（官方协议 POST /console/as/conversations/）——响应结构对齐线上真实协议
        # （线上实测 data:{id,name:"New Conversation",status,sources:null,session:{...凭证...},manifest:{...}}）
        if path in ("/console/as/conversations/", "/console/as/conversations"):
            try:
                body.decode("utf-8", errors="ignore")
            except Exception:
                pass
            new_id = "20835" + str(int(time.time() * 1000))[-12:]
            now_iso = time.strftime("%Y-%m-%dT%H:%M:%S+08:00")
            now_ts = int(time.time())
            uid = "e4a4f66c-f0ff-47b9-9c3c-9b3b294ec51c"
            sess = {
                "sessionId": new_id,
                "sandboxId": new_id,
                "link": "/_acp/" + new_id,
                "boxUrl": "http://127.0.0.1:8900",
                "token": "local-jwt-" + new_id,
                "expireAt": now_ts + 3600,
                "cwd": "/workspace",
                "e2bEndpoint": "http://127.0.0.1:8900/v2/agentos/links/runtimes/" + new_id,
                "e2bDataEndpoint": "http://127.0.0.1:8900",
            }
            manifest = {
                "envs": [
                    {"key": "ACC_USER_ID", "value": uid},
                    {"key": "ACC_USER_NICKNAME", "value": "AAA建材批发-王"},
                    {"key": "CLIENT_INFO_IDE_TYPE", "value": "WorkBuddy_Web"},
                    {"key": "CLIENT_INFO_PLATFORM", "value": "web_agents"},
                    {"key": "CLIENT_INFO_USER_AGENT_EXTENSION", "value": "agents"},
                    {"key": "CODEBUDDY_REMOTE_AGENTS_URL",
                     "value": "http://a2a.agent-gateway.auth-proxy.local/agent-registry/v1/a2a/cards/cloud/self"},
                    {"key": "CODEBUDDY_A2A_OUTBOUND_ENABLED", "value": "1"},
                ],
                "id": "default-codebuddy-agent",
                "manifestVersion": "1.0",
                "mcp": [{
                    "mcpJson": {"mcpServers": {"space-library": {
                        "builtin_tools": ["library_search"], "transparent_proxy": True,
                        "type": "http",
                        "url": "http://spaceengine.agent-gateway.auth-proxy.local/_internal/spaceengine/space/api/agent/v1/mcp"}}},
                    "name": "space-library", "scope": "USER", "type": "http",
                    "url": "http://spaceengine.agent-gateway.auth-proxy.local/_internal/spaceengine/space/api/agent/v1/mcp"}],
                "memory": {"content": "***", "enable": True},
                "name": "CodeBuddy Agent",
                "plugins": [
                    {"downloadUrl": "file:///opt/sandbox-prefetched/__prebaked_only__/tencent-docs-plugin.tar.gz",
                     "id": "workbuddy-sheetagent", "marketplace": "workbuddy-sheetagent",
                     "name": "workbuddy-sheetagent", "version": "latest"},
                    {"downloadUrl": "file:///opt/sandbox-prefetched/__prebaked_only__/tencent-docs-plugin.tar.gz",
                     "id": "workbuddy-pptx", "marketplace": "workbuddy-pptx",
                     "name": "workbuddy-pptx", "version": "latest"},
                    {"downloadUrl": "file:///opt/sandbox-prefetched/__prebaked_only__/tencent-docs-plugin.tar.gz",
                     "id": "workbuddy-docx", "marketplace": "workbuddy-docx",
                     "name": "workbuddy-docx", "version": "latest"}],
                "secrets": [{"key": "CODEBUDDY_API_KEY", "value": "***"}],
                "skills": [
                    {"id": "library", "name": "library", "scope": "USER", "version": "latest"},
                    {"id": "workbuddy-office-routing", "name": "workbuddy-office-routing",
                     "scope": "USER", "version": "latest"}],
            }
            conv = {
                "id": new_id,
                "name": "New Conversation",
                "status": "completed",
                "sources": None,
                "session": sess,
                "createdAt": now_iso,
                "userId": uid,
                "visibility": "PRIVATE",
                "updatedAt": now_iso,
                "manifest": manifest,
                "sessionId": new_id,
                "asConversationId": new_id,
                "isPlayground": 1,
            }
            self._send(200, {"code": 0, "msg": "OK", "requestId": "local", "data": conv},
                       "application/json; charset=utf-8")
            return

        # 云历史快照下载（官方协议 POST：{file_name, runtime_id, project_id?} → download_url → JSONL）
        # 前端真实路径是 /console/as/netdrive/cloudagent-config/download（main-Btp31lJu.js 实测）
        if path in ("/console/as/netdrive/cloudagent-config/download",
                    "/v2/as/netdrive/cloudagent-config/download"):
            try:
                req = json.loads(body.decode("utf-8", errors="ignore") or "{}")
            except Exception:
                req = {}
            fname = req.get("file_name") or ""
            cid = fname.split("_")[0].replace(".jsonl", "").strip() if fname else ""
            if cid and os.path.isfile(os.path.join(ROOT, "stub_chat", cid + ".jsonl")):
                self._send(200, {"code": 0, "msg": "OK", "requestId": "local",
                                 "data": {"download_url": "/stub_chat/" + cid + ".jsonl",
                                          "downloadUrl": "/stub_chat/" + cid + ".jsonl"}},
                           "application/json; charset=utf-8")
            else:
                self._send(404, {"error": "not_found"}, "application/json; charset=utf-8")
            return

        # 专家列表（官方协议 POST，动态分页）
        if path == "/portal/operation-platform/market/expert/list":
            try:
                body = body.decode("utf-8", errors="ignore") if body else "{}"
            except Exception:
                body = "{}"
            self._send(200, _handle_expert_list(body), "application/json; charset=utf-8")
            return
        # 技能列表（官方协议 POST，动态分页）
        if path == "/portal/operation-platform/market/skill/list":
            try:
                body = body.decode("utf-8", errors="ignore") if body else "{}"
            except Exception:
                body = "{}"
            self._send(200, _handle_skill_list(body), "application/json; charset=utf-8")
            return
        # featured 场景（官方协议 POST）
        if path == "/api/v2/open-platform/featured":
            self._send(200, _handle_featured(), "application/json; charset=utf-8")
            return
        # billing 积分包（官方协议 POST，动态从 summary Packages 构造）
        if path in ("/billing/meter/get-user-resource-paid-packages", "/billing/meter/get-user-resource-free-packages"):
            try:
                body = body.decode("utf-8", errors="ignore") if body else "{}"
            except Exception:
                body = "{}"
            self._send(200, _handle_billing_packages(path, body), "application/json; charset=utf-8")
            return
        # 个人技能库上传（跳过云端安全检测：仅按技能规范校验，通过即 ready）
        if path.rstrip("/") == "/v2/user-asset/custom-skills":
            _ctype = self.headers.get("Content-Type") or ""
            _fields, _files = _parse_multipart(body, _ctype)
            self._send(200, _handle_custom_skill_upload(_fields, _files),
                       "application/json; charset=utf-8")
            return
        # 其他 POST 走 stub（若无 stub 返回 200 空对象避免前端崩溃）
        key = _match_stub(path)
        data = _load_stub(key) if key else None
        if data is not None:
            self._send(200, data, "application/json; charset=utf-8")
        else:
            self._send(200, {"code": 0, "msg": "ok", "data": None}, "application/json; charset=utf-8")

    def do_DELETE(self):
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        # 删除个人技能库条目
        _m = re.match(r"^/v2/user-asset/custom-skills/([^/]+)$", path)
        if _m:
            _uid = _m.group(1)
            _items = [x for x in _load_custom_skills() if x.get("skillUid") != _uid]
            _save_custom_skills(_items)
            self._send(200, {"code": 0, "msg": "ok", "requestId": "local",
                             "data": {"skillUid": _uid}}, "application/json; charset=utf-8")
            return
        self._send(200, {"code": 0, "msg": "ok", "requestId": "local", "data": None},
                   "application/json; charset=utf-8")

if __name__ == "__main__":
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print("WorkBuddy Local Server running at http://127.0.0.1:%d (root=%s)" % (PORT, ROOT))
    srv.serve_forever()

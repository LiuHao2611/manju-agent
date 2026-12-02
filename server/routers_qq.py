# -*- coding: utf-8 -*-
"""QQ 机器人相关路由（手机生产环境：服务编排 / 日志 / 配置 / 队列 / Warframe）。

从 server/routers.py 按功能拆出（2026-11-29，原文件 470KB 触及 200KB 闸门）。
路由仍注册在同一个 routers_core.api 上，路径与顺序与拆分前逐条一致。
"""
from routers_core import (  # noqa: F401
    ApiError,
    Request,
    api,
    asyncio,
    fetch_one,
    get_conn,
    get_setting,
    json,
    logger,
    ok,
    os,
    re,
    shutil,
    subprocess,
    threading,
    time,
    uid,
)
from routers_core import (  # noqa: F401  core 私有 helper（星号导入带不出来）
    __file__,
    _resolve_t2i_size,
    _resolve_t2i_template_from_body,
)



# ======================================================================
# QQ 对外生图接口（qq_bridge 专用；与页面端点 /t2i/generate 正交）
# ---------------------------------------------------------------------
# 为什么要单独一个端点，而不是让 QQ 直接打 /t2i/generate：
#   1) 默认参数契约内聚在后端：QQ 侧不必知道模板 id / 步数 / cfg 这些易变细节
#      （settings 的 qq.imageDefaults 可改，改完对所有调用方立即生效）；
#   2) /t2i/generate 入队时**会把别人正在跑的任务置 cancelled 并中断 ComfyUI**，
#      QQ 直接调它会把用户在页面上跑了一半的图打断；本端点改为忙时直接 409 拒绝，
#      页面与 QQ 互不干扰（§7.1 本地 ComfyUI 独占）；
#   3) 状态查询与取图复用 GET /t2i/tasks/{task_id}，不新增第二套状态机。
# ======================================================================
@api.post("/qq/image-generate")
async def qq_image_generate(req: Request):
    """QQ 生图：入队 image_tasks（本地 ComfyUI），返回 task_id。

    入参（全部可选，除 prompt）：prompt / negative / width / height / steps / cfg /
    count / seed / style / enhance / orchestrator / template_id / resolution / ratio。
    未显式给出的项先用 settings 的 qq.imageDefaults 补齐，再套后端默认值。
    平台本地通道正忙 → 409 IMG_BUSY（不排队、不取消别人的任务）。
    """
    body = await req.json()
    if not isinstance(body, dict):
        body = {}
    prompt = (body.get("prompt") or "").strip()
    if not prompt:
        raise ApiError("INVALID_PROMPT")

    conn = get_conn()
    try:
        defaults = get_setting(conn, "qq.imageDefaults") or {}
        # 忙闲判定：本地 ComfyUI 同时只跑 1 个任务，正忙则直接拒绝
        busy = fetch_one(
            conn,
            "SELECT task_id FROM image_tasks WHERE source='local' "
            "AND status IN ('queued','running','processing') AND deleted_at IS NULL LIMIT 1",
        )
    finally:
        conn.close()

    if busy:
        raise ApiError("IMG_BUSY", "本地 ComfyUI 正忙（task_id=%s），请稍后再试" % str(busy.get("task_id"))[:8])
    if not isinstance(defaults, dict):
        defaults = {}

    # 调用方显式值 > qq.imageDefaults > 后端默认（空串/0/None 视为未指定）
    eff = dict(defaults)
    eff.update({k: v for k, v in body.items() if v not in (None, "", 0)})

    negative = eff.get("negative") or ""
    width, height = _resolve_t2i_size(eff)
    steps = int(eff.get("steps") or 0)
    cfg = float(eff.get("cfg") or 0)
    count = max(1, int(eff.get("count") or 1))
    seed = eff.get("seed")
    seed = int(seed) if seed not in (None, "", "random", 0) else -1
    enhance = bool(eff.get("enhance", False))
    orchestrator = eff.get("orchestrator") or "none"
    style = eff.get("style") or "写实"

    tpl = _resolve_t2i_template_from_body(eff)
    if not tpl:
        # QQ 通道不允许退化为 SD1.5 内置流程：拿不到有效模板直接拒绝，
        # 避免线上误发一张 SD1.5 废图还以为本地模型在跑。
        raise ApiError("IMG_NO_TEMPLATE",
                       "本地生图必须指定有效模板（template_id），未配置或模板不存在；"
                       "已拒绝回退到 SD1.5 内置流程")
    # 有模板：与 t2i_generate 同款逻辑：未显式指定尺寸时用模板尺寸，
    # steps/cfg <=0 时用模板值（蒸馏类模板自带 steps=8、cfg=1.0，
    # 硬套 SD1.5 的 20/7.0 会采样发散出废图）。
    bw, bh, res = eff.get("width"), eff.get("height"), eff.get("resolution") or ""
    ratio = eff.get("ratio") or ""
    explicit_size = (
        bool(bw and bh and int(bw) > 0 and int(bh) > 0)
        or bool(re.match(r"\d+\s*[xX]\s*\d+", str(res)))
        or (bool(str(res).strip()) and bool(str(ratio).strip()))
    )
    if not explicit_size:
        width = int(tpl.get("width") or width)
        height = int(tpl.get("height") or height)
    if steps <= 0:
        steps = int(tpl.get("steps") or 20)
    if cfg <= 0:
        cfg = float(tpl.get("cfg") or 7.0)

    task_id = uid()
    params = json.dumps({
        "width": width, "height": height, "steps": steps, "cfg": cfg,
        "count": count, "seed": seed, "enhance": enhance,
        "orchestrator": orchestrator, "style": style,
        "template": tpl,
        "resolution": eff.get("resolution") or "",
        "ratio": (eff.get("ratio") or "").replace("：", ":"),
        "channel": "qq",          # 标记来源：与页面手动生成的任务区分
    }, ensure_ascii=False)

    now = int(time.time())
    conn = get_conn()
    conn.execute(
        "INSERT INTO image_tasks(task_id, prompt, negative_prompt, params, source, status, type, created_at, next_attempt_at) "
        "VALUES(?,?,?,?,'local','queued','t2i_local',?,?)",
        (task_id, prompt, negative, params, now, now))
    conn.commit()
    conn.close()
    logger.info("[qq] image_generate task_id=%s tpl=%s size=%sx%s steps=%s cfg=%s channel=qq"
                % (task_id, (tpl or {}).get("id") if tpl else "", width, height, steps, cfg))
    return ok({"task_id": task_id})

# ============================================================================
# QQ 机器人服务（bridge，8080）一键启停
# ----------------------------------------------------------------------------
# 设计要点（2026-11-03 全量 Docker 化更新）：
#  - 三个服务全部容器化：qq-bridge-napcat（QQ 协议端）/ qq-bridge（机器人本体）/
#    qq-bridge-aria2（下载 sidecar）；QQ 登录态持久化在 qq-bridge-napcat 的卷里；
#  - 页面启停按钮统一走 docker CLI 操作这三个容器，**不再调用任何宿主机 .ps1** ——
#    旧 start_bridge.ps1 会再拉起一个原生 bridge 与容器抢 8080，属于必须杜绝的旧写法；
#  - 步骤名走白名单常量 _QQ_DOCKER_STEPS，不接受外部路径/命令，避免命令注入；
#  - 重启 bridge/aria2 容器不影响 NapCat 里的 QQ 登录态（reverse_ws 自动重连）。
# ============================================================================
# QQ 机器人启停锁：PowerShell 子进程偶发 hang（如 NapCat 弹窗等交互）会导致
# _run 长时间不返回、锁不释放，后续操作全部 busy。加入超时强制回收（3 分钟），
# 防止单个挂死请求把整页按钮锁成不可用。
_QQ_BRIDGE_LOCK = threading.Lock()
_QQ_BRIDGE_LOCK_SINCE = [0.0]  # 锁持有时间戳（进程内单值，列表包一层方便闭包修改）


def _qq_lock_acquire():
    """获取启停锁。若被持有超过 180s，视为前次操作已 hang，强制释放并重取。"""
    if _QQ_BRIDGE_LOCK.acquire(blocking=False):
        _QQ_BRIDGE_LOCK_SINCE[0] = time.time()
        return True
    # 已锁：检查是否超时卡死
    if time.time() - _QQ_BRIDGE_LOCK_SINCE[0] > 180:
        try:
            _QQ_BRIDGE_LOCK.release()
        except RuntimeError:
            pass
        _QQ_BRIDGE_LOCK_SINCE[0] = 0.0
        if _QQ_BRIDGE_LOCK.acquire(blocking=False):
            _QQ_BRIDGE_LOCK_SINCE[0] = time.time()
            return True
    return False


def _qq_lock_release():
    """释放启停锁（清时间戳，防 finally 释放后又叠加时间戳）。"""
    try:
        _QQ_BRIDGE_LOCK.release()
    except RuntimeError:
        pass
    _QQ_BRIDGE_LOCK_SINCE[0] = 0.0

_QQ_BRIDGE_PORT = 8080

# 三个容器（2026-11-03 迁移：bridge 与 aria2 也已容器化）。
# 页面上的启动/停止/重启全部走 docker CLI 操作容器，不再调用任何宿主机 .ps1 ——
# 宿主机跑 start_bridge.ps1 会再拉起一个原生 bridge 与容器抢 8080，必须杜绝。
_QQ_NAPCAT_CONTAINER = "qq-bridge-napcat"   # QQ 协议端（登录态持久化在容器卷里）
_QQ_BRIDGE_CONTAINER = "qq-bridge"          # 机器人本体（nonebot OneBot WS，8080）
_QQ_ARIA2_CONTAINER = "qq-bridge-aria2"     # aria2 下载 sidecar（RPC 6800）

# docker 步骤：用 docker CLI 操作容器（绝不直接杀 QQ 进程树，登录态由容器卷持久化）
_QQ_DOCKER_STEPS = {
    # NapCat（QQ 协议端）
    "docker_start": ["docker", "start", _QQ_NAPCAT_CONTAINER],
    "docker_stop": ["docker", "stop", _QQ_NAPCAT_CONTAINER],
    "docker_restart": ["docker", "restart", _QQ_NAPCAT_CONTAINER],
    # Bridge（机器人本体）——重启不影响 NapCat 里的 QQ 登录态，reverse_ws 会自动重连
    "bridge_docker_start": ["docker", "start", _QQ_BRIDGE_CONTAINER],
    "bridge_docker_stop": ["docker", "stop", _QQ_BRIDGE_CONTAINER],
    "bridge_docker_restart": ["docker", "restart", _QQ_BRIDGE_CONTAINER],
    # aria2（下载 sidecar）——无登录态，随便重启
    "aria2_docker_start": ["docker", "start", _QQ_ARIA2_CONTAINER],
    "aria2_docker_stop": ["docker", "stop", _QQ_ARIA2_CONTAINER],
    "aria2_docker_restart": ["docker", "restart", _QQ_ARIA2_CONTAINER],
}

# 编排语义（每条都是踩坑换来的）：
#   start   ：按依赖顺序确保容器在跑（docker start 幂等）
#   stop    ：先停 bridge，再停 NapCat（登录态留在卷里，下次 start 免扫码）
#   restart ：【只重启 bridge/aria2 容器，绝不重启 NapCat 容器】——NapCat/QQ-NT 保持在线，
#             reverse_ws 自动重连，QQ 登录态不丢、无需重新扫码。
#   restart_all ：完整重启（含 NapCat 容器）。容器重启会杀掉 QQ-NT，quick-login 令牌
#             常被服务端判失效，需要重新扫码；仅在改容器配置时才用。
_QQ_DOCKER_TIMEOUTS = {
    "docker_start": 60, "docker_stop": 60, "docker_restart": 90,
    "bridge_docker_start": 60, "bridge_docker_stop": 60, "bridge_docker_restart": 90,
    "aria2_docker_start": 60, "aria2_docker_stop": 60, "aria2_docker_restart": 90,
}


def _qq_bridge_root():
    """qq_bridge 目录（项目根/qq_bridge）"""
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "qq_bridge")


def _qq_bridge_running(port=8080):
    """TCP 探测 bridge 是否在监听。

    bridge 侧没有 /health 端点，直接探监听端口是最可靠的存活判断
    （start_bridge.ps1 自身也是按监听端口反查 PID 的）。
    """
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(1.0)
            return s.connect_ex(("127.0.0.1", int(port))) == 0
    except Exception:
        return False


def _qq_decode_console(raw):
    """解码子进程输出：utf-8 优先，失败回退 GBK（Windows PowerShell 默认 ANSI 中文）。"""
    if not raw:
        return ""
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", errors="replace")


def _run_ps1(script_path, cwd, timeout=120):
    """执行 PowerShell 脚本，返回 (returncode, output_tail)。

    ⚠️ 2026-10-28 修正（「重启」按钮卡 2 分钟的真凶）：
    旧实现 stdout/stderr 用 PIPE + communicate(timeout)。但 start_bridge.ps1 内部用
    Start-Process 拉起的 bot.py 会【继承这条管道的写端】—— 脚本 8s 就退出了，
    communicate 却要等管道 EOF，于是一路等到 timeout(120s) 才返回，
    页面上每次「启动/重启 bridge」都要转两分钟。
    现改为把输出重定向到临时【文件】，用 proc.wait(timeout) 只等进程本身退出：
    进程一退立刻返回（实测 8s），完全不受孙子进程持有管道的影响。
    仍保留 stdin=DEVNULL + CREATE_NO_WINDOW（避免 PowerShell 持有父句柄不退出）。
    """
    import tempfile
    cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script_path]
    # 二进制临时文件：Windows PowerShell 默认按系统 ANSI(GBK) 输出中文，
    # 用 UTF-8 文本模式直接读会乱码/报错，先收原始字节再按 utf-8 → gbk 依次尝试解码。
    out_f = tempfile.TemporaryFile(mode="wb+")
    err_f = tempfile.TemporaryFile(mode="wb+")
    code, timed_out = -1, False
    try:
        proc = subprocess.Popen(
            cmd, cwd=cwd,
            stdout=out_f, stderr=err_f,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            proc.wait(timeout=timeout)
            code = proc.returncode
        except subprocess.TimeoutExpired:
            timed_out = True
            logger.warning(
                "[qq-bridge] PowerShell 超时（>%ds）：%s。\n"
                "⚠️ 账号安全：仅结束此 PowerShell 包装进程，绝不 taskkill /T 杀整棵树"
                "——否则会连带杀掉已登录的 QQ/NapCat 进程树，造成会话失效、频繁重登触发风控。"
                % (timeout, os.path.basename(script_path))
            )
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(proc.pid), "/F"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    stdin=subprocess.DEVNULL, timeout=5,
                )
            except Exception:
                pass
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
    finally:
        out_text, err_text = "", ""
        for fh in (out_f, err_f):
            raw = b""
            try:
                fh.seek(0)
                raw = fh.read() or b""
            except Exception:
                raw = b""
            try:
                fh.close()
            except Exception:
                pass
            txt = _qq_decode_console(raw)
            if fh is out_f:
                out_text = txt
            else:
                err_text = txt
    if timed_out:
        return -1, "执行超时（>%ds），已结束包装进程（未杀 QQ 进程树）" % timeout
    merged = ((out_text or "") + ("\n" + err_text if err_text else "")).strip()
    return code, merged[-2000:]


def _run_docker(args, timeout=60):
    """执行 docker CLI 命令（操作 NapCat 容器），返回 (returncode, output_tail)。

    与 _run_ps1 同款句柄隔离（stdin=DEVNULL + CREATE_NO_WINDOW），避免 PowerShell/
    docker 子进程持有父句柄不退出导致超时失效。docker 操作绝不杀 QQ 进程树。
    """
    cmd = list(args)
    proc = None
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out, err = proc.communicate(timeout=timeout)
        code = proc.returncode
    except subprocess.TimeoutExpired:
        logger.warning("[qq-bridge] docker 超时（>%ds）：%s" % (timeout, " ".join(cmd)))
        try:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           stdin=subprocess.DEVNULL, timeout=5)
        except Exception:
            pass
        try:
            proc.communicate(timeout=2)
        except Exception:
            pass
        return -1, "docker 执行超时（>%ds）" % timeout
    finally:
        if proc is not None:
            for h in (getattr(proc, "stdout", None), getattr(proc, "stderr", None)):
                try:
                    if h: h.close()
                except Exception:
                    pass
    out_text = ((out or "") + ("\n" + err if err else "")).strip()
    return code, out_text[-2000:]


def _detect_log_encoding(path, sample=32768):
    """抽头尾各 sample 字节判断日志编码，优先 UTF-8，再 GBK，兜底 UTF-8。

    2026-10-30 修乱码：bridge.log / bridge.err 由启动器把 bot 进程 stdout/stderr
    重定向写入，Windows 下 Python 默认用 GBK（cp936）输出，原 _tail_file 用
    encoding='utf-8' 直读会把中文读成乱码。头尾都取样（而非仅头部）是因为这类日志
    开头常是英文启动行、中文报错在后段，只抽头部会误判 UTF-8 而把后段 GBK 读乱。
    """
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            if size <= sample * 2:
                f.seek(0)
                probe = f.read()
            else:
                f.seek(0)
                head = f.read(sample)
                f.seek(-sample, 2)
                tail = f.read(sample)
                probe = head + tail
        try:
            probe.decode("utf-8")
            return "utf-8"
        except UnicodeDecodeError:
            pass
        try:
            probe.decode("gbk")
            return "gbk"
        except UnicodeDecodeError:
            pass
        return "utf-8"
    except Exception:
        return "utf-8"


def _tail_file(path, n):
    """读文件末尾 n 行（deque 流式，避免大日志全量读入内存）。

    2026-10-30 修乱码：编码改由 _detect_log_encoding 头尾取样自动探测（UTF-8→GBK），
    bridge.log / bridge.err 等 GBK 日志也能正确显示，四个服务（bridge/aria2/
    napcat/docker）统一受益，详见 _detect_log_encoding 注释。

    2026-10-28 修：迭代文本文件时每行自带行尾 \\n，再用 "\\n".join() 会拼出空行
    （300 行变 600 行、弹窗里一半是空白），故逐行 rstrip 掉行尾再拼。
    """
    from collections import deque
    try:
        with open(path, "r", encoding=_detect_log_encoding(path), errors="replace") as f:
            return "\n".join(line.rstrip("\r\n") for line in deque(f, maxlen=n))
    except Exception as e:
        return "(读取失败: %s)" % e


@api.get("/qq-bridge/service/status")
async def qq_bridge_service_status():
    """QQ 机器人全套服务状态（bridge + NapCat + 真实在线）。

    2026-09-06 修复「状态显示不准确」：
      旧实现只探 8080 端口，bridge 在监听就显示"服务运行中"，但 NapCat 掉线 /
      QQ 未登录时机器人其实完全收不到消息，页面却一片正常，严重误导。
    现分层返回三个事实：
      bridge_running —— bridge 进程是否在 8080 监听（程序活着）
      napcat_running —— NapCat 协议端是否在运行（探 WebUI 端口，默认 6099）
      online         —— 机器人是否真的在 QQ 上在线（bridge 侧 connector 连接簿，
                        只有 NapCat 已连上且账号已登录才为真）
    另附 webui_url（带 token 直连，免手工输 token）供前端一键打开登录页。
    """
    return ok(_qq_bridge_full_status())


@api.get("/qq-bridge/logs")
async def qq_bridge_logs(source: str = "bridge", tail: int = 200):
    """实时日志（对话/调试用的三源）——2026-11-29 起直接映射到手机日志文件。

    bridge     → 官方机器人 stdout（手机 logs/service.log）
    bridge_err → 官方机器人 stderr（手机 logs/service.err.log）
    napcat     → 协议端 stdout（手机 snowluma-native/run.log）
    保留旧入参名只为兼容前端既有调用，语义已随部署形态切换。
    """
    short = {"bridge": "bridge", "bridge_err": "bridge", "napcat": "proto"}
    if source not in short:
        raise ApiError("INVALID_PARAMS", "source 必须是 bridge / bridge_err / napcat")
    tail = max(10, min(int(tail), 2000))
    item = _qq_phone_service(short[source])
    path = item["log"]
    if source == "bridge_err":
        path = path.replace("service.log", "service.err.log")
    rc, out, err = _qq_phone_ssh('tail -n %d %s 2>&1' % (tail, path), timeout=18)
    text = _ANSI_RE.sub("", (out if rc == 0 else "(读取失败：%s)" % (err or out))[:200000])
    lines_all = text.split("\n")
    total = len(lines_all)
    return ok({
        "source": source,
        "text": text,
        "total_lines": total,
        "returned_lines": min(total, tail),
        "file": path,
        "container": "",
    })


# ---------------------------------------------------------------------------
# 服务实时日志（2026-10-28）：给「服务编排」每张卡片上的日志小按钮用。
# 与上面 /qq-bridge/logs 的区别：那个是给「对话/调试」用的三源（bridge/bridge_err/
# napcat）；这里是按服务编排的四类服务取日志，且对 napcat 带时间戳、附带文件大小
# 与 mtime，前端 2s 轮询即可表现「实时」。
# ---------------------------------------------------------------------------
# bridge/aria2 已容器化（2026-11-03），日志统一走 `docker logs <container>`，
# 不再读宿主机 qq_bridge/logs/*.log —— 那些文件在容器化后不再实时写入。


def _qq_docker_engine_log_path():
    """Docker Desktop 引擎日志（Windows 宿主，随引擎实时写入）。

    Docker Desktop 把引擎/后端日志写在 %LOCALAPPDATA%\\Docker\\log\\host\\ 下，
    com.docker.backend.exe.log 是引擎宿主进程那条，最能反映「引擎起了没 / 在干什么」。
    Linux 或非 Desktop 安装没有该目录，返回路径后由调用方报「文件不存在」。
    """
    base = os.environ.get("LOCALAPPDATA") or os.path.join(
        os.path.expanduser("~"), "AppData", "Local")
    return os.path.join(base, "Docker", "log", "host", "com.docker.backend.exe.log")


_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


# ---------------------------------------------------------------------------
# 手机生产环境交互层（2026-11-29）
# ---------------------------------------------------------------------------
# 生产环境 2026-11-21 起迁到手机（小米6 / postmarketOS 纯 Linux 直跑），Windows 上的
# Docker / NapCat 容器 / aria2 已不存在。本文件里遗留的 _qq_docker_engine_status、
# _qq_aria2_status、_qq_watch_status、_QQ_SERVICE_STEPS 等只作历史代码保留，
# 任何端点都不再调用（前端也不再展示 Docker/NapCat/aria2 卡片）。
#
# 手机侧交互统一走 SSH（免密登录），三件事分开做，避免把口令带进命令行参数：
#   ① 只读查询：ssh 'sh -c ...'，一次抓齐全部状态（6 个服务 + netstat + ps）
#   ② 日志：ssh 'tail -n N <file>'，不把 MB 级日志拉回本机
#   ③ 启停：先 `cat > /tmp/.qqpanel.sh` 落脚本，再 `sudo -S sh /tmp/.qqpanel.sh`，
#      口令只经 stdin 交给 sudo，`ps` 看不到
def _load_dotenv_quiet(path):
    """极简 .env 加载（KEY=VALUE，不覆盖已有环境变量）。

    为什么自己写：本后端没有 python-dotenv 依赖，且只需读几个部署参数
    （QQ_PHONE_*）。口令只落在 manju_agent/.env（已 gitignore），不进代码。
    """
    try:
        if not os.path.isfile(path):
            return
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                if not k or k in os.environ:
                    continue
                os.environ[k] = v.strip().strip('"').strip("'")
    except Exception:  # noqa: BLE001 — 读失败不影响主流程，走默认值
        pass


_load_dotenv_quiet(os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

# 手机生产环境（唯一真源）连接参数，全部来自主项目根目录 .env（已被 .gitignore 的
# `.env` / `.env.*` 覆盖，不进 git；仓库里没有 .env.example 可抄，照这三个键写即可）：
#   QQ_PHONE_HOST=192.168.0.50        # 小米6 的 WiFi 静态地址
#   QQ_PHONE_USER=pmos                # 手机登录用户（免密 SSH：本机 ~/.ssh 已授权）
#   QQ_PHONE_SUDO_PASSWORD=******     # sudo 口令，只经 stdin 传给 `sudo -S`，绝不进 argv/日志
# 缺 QQ_PHONE_SUDO_PASSWORD 时，启停/重启类操作会失败，但状态读取（只读 ssh）仍可用。
_QQ_PHONE_HOST = (os.environ.get("QQ_PHONE_HOST") or "192.168.0.50").strip()
_QQ_PHONE_USER = (os.environ.get("QQ_PHONE_USER") or "pmos").strip()
# sudo 口令只从环境变量（manju_agent/.env）读，绝不写进代码/日志/接口返回
_QQ_PHONE_SUDO = os.environ.get("QQ_PHONE_SUDO_PASSWORD") or ""
_QQ_PHONE_SSH_OPTS = [
    "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=no",
    "-o", "ConnectTimeout=6", "-o", "ServerAliveInterval=5",
]

#: 服务清单唯一真源：页面卡片、日志下拉、启停动作、启停顺序全部从这里取。
#: 顺序 = 依赖顺序（qq-login 起 Xvfb/QQ → 协议端注入 → 机器人本体 → 其余）。
_QQ_PHONE_SERVICES = [
    # 本页只服务个人机器人（用户 2026-11-29：「官方机器人的东西都去掉，我有单独的页面」）。
    # 官方机器人（qq-bridge 8081）/ 斗破 Agent（qq-doupo-agent 8765）不在本页展示与操作。
    # 启动依赖顺序 = 本表顺序：qq-login(Xvfb+Linux QQ) → snowluma-native(注入并连 8082)
    #               → qq-snowluma → logview
    {
        "id": "qqlogin", "name": "QQ 登录页", "icon": "🔑",
        "svc": "qq-login", "port": 6081,
        "log": "/home/pmos/napcat/qq.log",
        # 登录页的日志落点会随启动方式变（OpenRC 拉 → napcat/qq.log；手工注入调试时
        # QQ 的 stdout 可能被重定向到 /tmp/qq.log）。多候选，弹窗里永远有东西看。
        "logs": ["/home/pmos/napcat/qq.log", "/tmp/qq.log",
                 "/home/pmos/napcat/x11vnc.log", "/home/pmos/napcat/xvfb.log"],
        "role": "Xvfb + Linux QQ + x11vnc + noVNC",
        "hint": "扫码登录用（noVNC 6081）。协议端注入的就是这个 QQ，重启会连带杀掉 QQ 进程、"
                "登录态需重新扫码 —— 慎用。",
        # 物理位置（2026-11-30 上机逐条实测，不是照着文档抄的）。
        # kind 只用于前端选图标：file=脚本/程序、dir=目录、env=含密钥的配置、log=日志。
        "paths": [
            {"label": "OpenRC 脚本", "path": "/etc/init.d/qq-login", "kind": "file"},
            {"label": "QQ 程序目录", "path": "/home/pmos/debian-root/opt/QQ", "kind": "dir"},
            {"label": "QQ 可执行", "path": "/home/pmos/debian-root/opt/QQ/qq", "kind": "file"},
            {"label": "glibc 用户空间", "path": "/home/pmos/debian-root", "kind": "dir"},
            {"label": "登录态 / 配置", "path": "/home/pmos/.config/QQ", "kind": "dir"},
            {"label": "noVNC 前端", "path": "/usr/share/novnc", "kind": "dir"},
            {"label": "虚拟显示", "path": "Xvfb :99 · 1280x800x24", "kind": "other"},
            {"label": "QQ 日志", "path": "/home/pmos/napcat/qq.log", "kind": "log"},
            {"label": "xvfb 日志", "path": "/home/pmos/napcat/xvfb.log", "kind": "log"},
            {"label": "x11vnc 日志", "path": "/home/pmos/napcat/x11vnc.log", "kind": "log"},
            {"label": "websockify 日志", "path": "/home/pmos/napcat/websockify.log", "kind": "log"},
        ],
    },
    {
        "id": "proto", "name": "SnowLuma 协议端", "icon": "🔌",
        "svc": "snowluma-native", "port": 5099,
        "log": "/home/pmos/snowluma-native/run.log",
        "role": "真实 Linux QQ + ptrace 热注入",
        "hint": "个人机器人的协议端（WebUI 5099 仅本机）。重启会重新注入已登录的 QQ，"
                "不会让 QQ 掉线；上层 8082 的机器人会在几秒内自动重连。",
        "paths": [
            {"label": "OpenRC 脚本", "path": "/etc/init.d/snowluma-native", "kind": "file"},
            {"label": "启动包装脚本", "path": "/home/pmos/snowluma-native/snowluma-native-run.sh", "kind": "file"},
            {"label": "程序目录", "path": "/home/pmos/snowluma-native/app", "kind": "dir"},
            {"label": "主程序", "path": "/home/pmos/snowluma-native/app/index.mjs", "kind": "file"},
            {"label": "node 运行时", "path": "/home/pmos/snowluma-native/app/node", "kind": "file"},
            {"label": "配置", "path": "/home/pmos/snowluma-native/app/config", "kind": "dir"},
            {"label": "数据", "path": "/home/pmos/snowluma-native/app/data", "kind": "dir"},
            {"label": "hook 运行时", "path": "/tmp/snowluma-rt", "kind": "other"},
            {"label": "运行日志", "path": "/home/pmos/snowluma-native/run.log", "kind": "log"},
        ],
    },
    {
        "id": "snowluma", "name": "个人机器人", "icon": "💬",
        "svc": "qq-snowluma", "port": 8082,
        "log": "/home/pmos/qq_bridge_snowluma/logs/service.log",
        "role": "个人 QQ（OneBot v11 反向 WS）",
        "hint": "你的私人机器人（独立目录 + 独立 venv，与官方零耦合）。纯私聊，群闸 fail-closed。",
        "paths": [
            {"label": "OpenRC 脚本", "path": "/etc/init.d/qq-snowluma", "kind": "file"},
            {"label": "程序目录", "path": "/home/pmos/qq_bridge_snowluma", "kind": "dir"},
            {"label": "venv（musllinux 包）", "path": "/home/pmos/qq_bridge_snowluma/.venv", "kind": "dir"},
            {"label": "插件代码", "path": "/home/pmos/qq_bridge_snowluma/src/plugins/qq_bridge", "kind": "dir"},
            {"label": "配置 / 密钥", "path": "/home/pmos/qq_bridge_snowluma/.env", "kind": "env"},
            {"label": "数据目录", "path": "/home/pmos/qq_bridge_snowluma/data", "kind": "dir"},
            {"label": "表情库", "path": "/home/pmos/qq_bridge_snowluma/data/stickers", "kind": "dir"},
            {"label": "运行日志", "path": "/home/pmos/qq_bridge_snowluma/logs/service.log", "kind": "log"},
            {"label": "错误日志", "path": "/home/pmos/qq_bridge_snowluma/logs/service.err.log", "kind": "log"},
        ],
    },
    {
        "id": "logview", "name": "日志面板", "icon": "📜",
        "svc": "logview", "port": 8091,
        "log": "/var/log/logview.log",
        "role": "自研日志聚合 Web",
        "hint": "手机侧日志面板（8091），看得到协议端 / 个人机器人 / 系统日志。"
                "停掉只影响看板，不影响机器人收发。",
        "paths": [
            {"label": "OpenRC 脚本", "path": "/etc/init.d/logview", "kind": "file"},
            {"label": "程序目录", "path": "/opt/logview", "kind": "dir"},
            {"label": "主程序", "path": "/opt/logview/logview.py", "kind": "file"},
            {"label": "日志源配置", "path": "/opt/logview/sources.json", "kind": "file"},
            {"label": "自身日志", "path": "/var/log/logview.log", "kind": "log"},
        ],
    },
]


def _qq_phone_service(key):
    """按 id 或 OpenRC 服务名查服务定义（前端传 id，老代码可能传 svc 名）。"""
    k = str(key or "").strip()
    for s in _QQ_PHONE_SERVICES:
        if k in (s["id"], s["svc"]):
            return s
    return None


_QQ_PHONE_SSH_BIN = ""


def _qq_ssh_bin():
    """解析 ssh.exe 绝对路径（只解析一次）。

    为什么不用裸 "ssh"：后端由不同父进程拉起时 PATH 可能不同，实测在服务进程里
    `ssh` 会解析到另一个实现，返回 rc=5 且 stderr 全空（极难排查）。这里固定
    优先用 Windows 自带 OpenSSH，找不到再退回 PATH。
    """
    global _QQ_PHONE_SSH_BIN
    if _QQ_PHONE_SSH_BIN:
        return _QQ_PHONE_SSH_BIN
    cands = [
        os.path.join(os.environ.get("SystemRoot") or r"C:\Windows",
                     "System32", "OpenSSH", "ssh.exe"),
        r"C:\Windows\System32\OpenSSH\ssh.exe",
        shutil.which("ssh") or "",
        r"C:\Program Files\Git\usr\bin\ssh.exe",
    ]
    for c in cands:
        if c and os.path.isfile(c):
            _QQ_PHONE_SSH_BIN = c
            break
    else:
        _QQ_PHONE_SSH_BIN = "ssh"
    return _QQ_PHONE_SSH_BIN


def _qq_phone_ssh(script, timeout=12):
    """在手机上执行只读 shell（免密 SSH），返回 (rc, stdout, stderr)。"""
    remote = "%s@%s" % (_QQ_PHONE_USER, _QQ_PHONE_HOST)
    cmd = [_qq_ssh_bin()] + _QQ_PHONE_SSH_OPTS + [remote, script]
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           stdin=subprocess.DEVNULL, timeout=timeout)
        return (p.returncode,
                p.stdout.decode("utf-8", "replace"),
                p.stderr.decode("utf-8", "replace"))
    except subprocess.TimeoutExpired:
        return -1, "", "ssh 超时（>%ss）" % timeout
    except Exception as e:  # noqa: BLE001
        return -1, "", str(e)[:240]


def _qq_phone_sudo(script, timeout=180):
    """以 root 在手机上执行脚本；口令只走 stdin，不进 argv（本机 ps 看不到）。"""
    remote = "%s@%s" % (_QQ_PHONE_USER, _QQ_PHONE_HOST)
    put = [_qq_ssh_bin()] + _QQ_PHONE_SSH_OPTS + [
        remote, "cat > /tmp/.qqpanel.sh && chmod 700 /tmp/.qqpanel.sh"]
    try:
        p = subprocess.run(put, input=script.encode("utf-8"),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
        if p.returncode != 0:
            return -1, "", "写入远端脚本失败: " + p.stderr.decode("utf-8", "replace")[:200]
    except Exception as e:  # noqa: BLE001
        return -1, "", "写入远端脚本异常: %s" % str(e)[:200]
    if not _QQ_PHONE_SUDO:
        return -1, "", ("未配置 sudo 口令：请在 manju_agent/.env 写入 "
                        "QQ_PHONE_SUDO_PASSWORD=<手机 pmos 的 sudo 口令> 后重启 7788 后端")
    run = [_qq_ssh_bin()] + _QQ_PHONE_SSH_OPTS + [
        remote, "sudo -S -p '' sh /tmp/.qqpanel.sh"]
    try:
        p = subprocess.run(run, input=(_QQ_PHONE_SUDO + "\n").encode("utf-8"),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        return (p.returncode,
                p.stdout.decode("utf-8", "replace"),
                p.stderr.decode("utf-8", "replace"))
    except subprocess.TimeoutExpired:
        return -1, "", "sudo 执行超时（>%ss）" % timeout
    except Exception as e:  # noqa: BLE001
        return -1, "", str(e)[:240]


def _qq_service_log(service, tail=200):
    """取手机上某个服务的最新 N 行日志 → dict(service, file, text, bytes, mtime, hint)。

    2026-11-29 重写：生产环境在手机，日志是远端文件，走 ssh tail。
    service 既接受卡片 id（bridge/proto/...），也接受 OpenRC 服务名（qq-bridge/...）。
    读不到时 text 里写明原因，不抛异常——弹窗里看得见原因比 500 更有用。
    """
    item = _qq_phone_service(service)
    if not item:
        raise ApiError("INVALID_PARAMS", "service 必须是 %s" % " / ".join(
            [x["id"] for x in _QQ_PHONE_SERVICES]))
    tail = max(20, min(int(tail), 2000))
    path = item["log"]
    # 候选日志路径（按顺序取第一个「有内容」的，都空则取第一个存在的，都不存在报缺失）。
    # 为什么需要多候选：qq-login 的日志落点会随启动方式变——OpenRC 拉的是
    # /home/pmos/napcat/qq.log，手工热注入调试期间 QQ 的 stdout 可能被重定向到
    # /tmp/qq.log，直接钉死单路径就会在弹窗里报「文件不存在」，看起来像功能坏了。
    cands = [c for c in (item.get("logs") or [path]) if c]
    if path not in cands:
        cands.insert(0, path)
    paths_sh = " ".join(cands)
    # 一次 SSH 同时拿 meta 与正文：stat 拿字节数/mtime，tail 拿内容
    script = (
        'P=""\n'
        'for c in ' + paths_sh + '; do\n'
        '  if [ -s "$c" ]; then P="$c"; break; fi\n'
        'done\n'
        'if [ -z "$P" ]; then\n'
        '  for c in ' + paths_sh + '; do\n'
        '    if [ -f "$c" ]; then P="$c"; break; fi\n'
        '  done\n'
        'fi\n'
        'if [ -n "$P" ]; then\n'
        '  set -- $(stat -c "%%s %%Y" "$P" 2>/dev/null)\n'
        '  echo "META $1 $2 $P"\n'
        'else\n'
        '  echo "META 0 0 MISSING"\n'
        'fi\n'
        'echo "##LOG"\n'
        'if [ -n "$P" ]; then tail -n %d "$P" 2>&1; else echo "(尚未生成日志文件)"; fi\n'
    ) % tail
    rc, out, err = _qq_phone_ssh(script, timeout=18)
    size, mtime, missing = 0, 0.0, False
    text = ""
    if rc != 0:
        text = "(读取失败：%s)" % (err or out or "ssh 无响应")[:300]
    else:
        head, _, body = out.partition("##LOG")
        mp = head.strip().split()
        if len(mp) >= 3 and mp[0] == "META":
            try:
                size = int(mp[1])
                mtime = float(mp[2])
            except ValueError:
                pass
            if len(mp) >= 4 and mp[3] != "MISSING":
                path = mp[3]
            missing = len(mp) >= 4 and mp[3] == "MISSING"
        text = body.strip("\n")
        if missing:
            text = "(日志文件不存在：%s —— 该服务还没产生日志，或路径已变更)" % path
        elif not text:
            text = "(日志为空)"
    text = _ANSI_RE.sub("", text)
    return {
        "service": item["id"],
        "svc": item["svc"],
        "file": path,
        "hint": "%s · %s" % (item["name"], item["role"]),
        "text": text,
        "bytes": size,
        "mtime": mtime,
        "tail": tail,
        "fetched_at": time.time(),
    }

@api.get("/qq-bridge/service/log")
async def qq_bridge_service_log(service: str = "bridge", tail: int = 200):
    """单个服务的最新日志（服务卡上的图标按钮 → 弹窗轮询这个接口）。"""
    return ok(_qq_service_log(service, tail))


def _napcat_webui_cfg():
    """读 NapCat WebUI 配置（data/config/webui.json）→ (port, token)。

    Docker 化后 NapCat 真实配置在 data/config/webui.json（docker-compose 把
    ./data/config 挂进容器 /app/napcat/config）。原生 napcat/config/webui.json
    已于 2026-10-28 删除（迁移残留、token 失效），故这里只读 data/config、
    不做任何兜底——旧的不用了就删掉。
    读不到就用默认 6099；token 为空时返回空串（前端打开不带 token 的登录页）。
    """
    port, token = 6099, ""
    cfg_path = os.path.join(_qq_bridge_root(), "data", "config", "webui.json")
    if os.path.isfile(cfg_path):
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            port = int(cfg.get("port") or 6099)
            token = str(cfg.get("token") or "")
        except Exception:
            pass
    return port, token


def _bot_status_from_bridge(timeout=2.0):
    """向 bridge 问真实在线状态（GET 127.0.0.1:8080/api/qq/status）。

    该端点由 qq_bridge 插件提供（2026-09-06 新增）；老版本 bridge 没有此端点，
    或 bridge 未运行时返回 {}，调用方按 offline 处理即可（不抛异常）。
    """
    import urllib.request
    try:
        with urllib.request.urlopen(
            "http://127.0.0.1:%d/api/qq/status" % _QQ_BRIDGE_PORT, timeout=timeout
        ) as resp:
            data = json.loads(resp.read().decode("utf-8") or "{}")
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _docker_container_status(name=_QQ_NAPCAT_CONTAINER):
    """查询 NapCat Docker 容器状态：state(running/exited/...)、started_at、错误。"""
    try:
        proc = subprocess.run(
            ["docker", "inspect", "--format",
             "{{.State.Status}}|{{.State.Running}}|{{.State.StartedAt}}|{{.State.Error}}",
             name],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=10,
        )
        if proc.returncode != 0:
            return {"exists": False, "state": "missing",
                    "error": (proc.stderr or "").strip()[:200], "name": name}
        parts = proc.stdout.strip().split("|")
        status = parts[0] if parts else "unknown"
        running = (len(parts) > 1 and parts[1] == "true")
        started_at = parts[2] if len(parts) > 2 else ""
        err = parts[3] if len(parts) > 3 else ""
        return {"exists": True, "state": status, "running": running,
                "started_at": started_at, "error": err, "name": name}
    except Exception as e:
        return {"exists": False, "state": "error", "error": str(e)[:200], "name": name}


# ----------------------------------------------------------------------------
# 统一服务编排（2026-10-28）
# ----------------------------------------------------------------------------
# 页面要求「一处看全、一处管全」：Docker 引擎 / NapCat 容器 / bridge / aria2 四个真实服务。
# 编排约定（每条都是踩坑换来的）：
#   · 「全部重启」= 重启 bridge + aria2，容器仅在【未运行】时补起（docker_start 幂等）。
#     故意不 docker restart —— 容器重启会杀掉 QQ-NT，quick-login 令牌被服务端判失效，
#     用户又得重新扫码（2026-10-28 实测：每次容器重启都回退二维码）。
#   · 真要重启容器/引擎，用对应卡片自己的「重启」，前端二次确认并提示需重扫码。
#   · 「全部停止」只停 aria2 + bridge + 容器，**不停 Docker 引擎**（引擎上还跑着别的容器）。
_QQ_ARIA2_PORT = int(os.environ.get("ARIA2_RPC_PORT") or 6800)
_QQ_DOCKER_ENGINE_CACHE = {"ts": 0.0, "ok": False, "version": "", "error": ""}


def _qq_docker_engine_status(force=False):
    """Docker 引擎是否可达（docker version --format {{.Server.Version}}）。

    引擎挂掉时 docker CLI 会等到超时才报错，故入口处做 5s 进程内缓存，
    避免前端 10s 轮询把后端线程拖住。
    """
    now = time.time()
    if not force and (now - _QQ_DOCKER_ENGINE_CACHE["ts"]) < 5:
        return dict(_QQ_DOCKER_ENGINE_CACHE)
    rc, out = _run_docker(["docker", "version", "--format", "{{.Server.Version}}"], timeout=12)
    txt = (out or "").strip()
    ver = txt.splitlines()[-1].strip() if txt else ""
    ok = (rc == 0 and bool(ver) and " " not in ver)
    _QQ_DOCKER_ENGINE_CACHE.update({
        "ts": now,
        "ok": ok,
        "version": ver if ok else "",
        "error": "" if ok else txt[:200],
    })
    return dict(_QQ_DOCKER_ENGINE_CACHE)


# aria2 RPC secret：与 docker-compose.bridge.yml 的 DL_ARIA2_SECRET / --rpc-secret 一致。
# Docker 化的 aria2 带 --rpc-secret，RPC 必须把 token:<secret> 放在 params 第一位，
# 否则 aria2.getVersion 返回 Unauthorized —— 旧代码没带 token，导致容器明明在跑却显示「未监听」。
_QQ_ARIA2_SECRET = (os.environ.get("DL_ARIA2_SECRET")
                    or os.environ.get("ARIA2_RPC_SECRET")
                    or "466cb94c782cde17f805e6c93101c836")


def _qq_aria2_rpc(method, timeout=1.5, params=None):
    """调 aria2 JSON-RPC（带 token；失败抛异常由调用方兜）。"""
    import urllib.request
    p = list(params or [])
    if _QQ_ARIA2_SECRET:
        p = ["token:%s" % _QQ_ARIA2_SECRET] + p
    url = "http://127.0.0.1:%d/jsonrpc" % _QQ_ARIA2_PORT
    body = json.dumps({"jsonrpc": "2.0", "id": "qqbridge", "method": method, "params": p}).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8") or "{}")
    return data.get("result")


def _qq_aria2_status():
    """aria2 状态以 Docker 容器 qq-bridge-aria2 为准；RPC 仅用于补版本号。

    容器在跑 = 服务在跑（即使 RPC 因 secret 变更暂时读不到版本），
    不会再把「容器健康但 RPC 未授权」误报成「未监听」。
    """
    c = _docker_container_status(_QQ_ARIA2_CONTAINER)
    running = bool(c.get("running"))
    version = ""
    if running:
        try:
            r = _qq_aria2_rpc("aria2.getVersion")
            version = str((r or {}).get("version") or "")
        except Exception:
            version = ""
    return {
        "running": running,
        "version": version,
        "started_at": c.get("started_at", ""),
        "state": c.get("state", ""),
        "error": "" if running else (c.get("error") or ""),
    }


# ----------------------------------------------------------------------------
# 代码热更新（docker compose watch）—— 前端第 5 张服务卡
# ----------------------------------------------------------------------------
# 不是 bot 运行必需，属开发期工具：保存 qq_bridge 的 src/tools/bot.py 会自动同步进
# bridge 容器并重启。后端拉起时用 DETACHED_PROCESS 脱离父进程，PID 落 data/watch.pid；
# 停止用 taskkill /T 结束整棵进程树。状态以「PID 活着且 cmdline 含 watch」为准，
# 避免 PID 复用误判。
_QQ_WATCH_PID_FILE = "watch.pid"
_QQ_WATCH_LOG_FILE = "watch.log"


def _qq_watch_paths():
    root = _qq_bridge_root()
    return (os.path.join(root, "data", _QQ_WATCH_PID_FILE),
            os.path.join(root, "logs", _QQ_WATCH_LOG_FILE))


def _qq_watch_pid():
    """返回仍在运行的 watch PID；PID 文件缺失/进程已死/cmdline 不符 → 0。"""
    import psutil
    pid_path, _ = _qq_watch_paths()
    try:
        with open(pid_path, "r", encoding="utf-8") as f:
            pid = int((f.read() or "").strip())
    except Exception:
        return 0
    if pid <= 0:
        return 0
    try:
        p = psutil.Process(pid)
        if not p.is_running() or p.status() == psutil.STATUS_ZOMBIE:
            return 0
        if "watch" not in " ".join(p.cmdline()).lower():
            return 0
        return pid
    except Exception:
        return 0


def _qq_watch_status():
    pid = _qq_watch_pid()
    _, log_path = _qq_watch_paths()
    started = ""
    if pid:
        try:
            import psutil
            started = time.strftime("%m-%d %H:%M", time.localtime(psutil.Process(pid).create_time()))
        except Exception:
            started = ""
    return {"running": bool(pid), "pid": pid, "started_at": started,
            "log": log_path, "error": ""}


def _qq_watch_start():
    """拉起 docker compose watch（脱离父进程），PID 写 data/watch.pid。"""
    pid = _qq_watch_pid()
    if pid:
        return 0, "代码热更新已在运行（PID %d）" % pid
    root = _qq_bridge_root()
    comp = os.path.join(root, "docker-compose.bridge.yml")
    if not os.path.isfile(comp):
        return -1, "找不到 compose 文件: %s" % comp
    pid_path, log_path = _qq_watch_paths()
    try:
        os.makedirs(os.path.dirname(pid_path), exist_ok=True)
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
    except Exception:
        pass
    try:
        log_f = open(log_path, "ab")
        log_f.write(("\n=== %s  启动 docker compose watch ===\n"
                     % time.strftime("%Y-%m-%d %H:%M:%S")).encode("utf-8"))
        log_f.flush()
    except Exception as e:
        return -1, "打开 watch 日志失败：%s" % e
    flags = 0
    for n in ("DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP", "CREATE_NO_WINDOW"):
        flags |= getattr(subprocess, n, 0)
    try:
        proc = subprocess.Popen(
            ["docker", "compose", "-f", comp, "watch"],
            cwd=root, stdin=subprocess.DEVNULL,
            stdout=log_f, stderr=subprocess.STDOUT,
            creationflags=flags, close_fds=True,
        )
    except Exception as e:
        try:
            log_f.close()
        except Exception:
            pass
        return -1, "启动 watch 失败：%s" % e
    try:
        log_f.close()
    except Exception:
        pass
    try:
        with open(pid_path, "w", encoding="utf-8") as pf:
            pf.write(str(proc.pid))
    except Exception as e:
        return -1, "写 watch PID 失败：%s" % e
    for _ in range(40):
        if _qq_watch_pid():
            return 0, "代码热更新已启动（PID %d）" % proc.pid
        if proc.poll() is not None:
            return -1, "watch 启动即退出（exit=%s），详见日志" % proc.returncode
        time.sleep(0.5)
    return -1, "watch 启动后 20s 内未就绪"


def _qq_watch_stop():
    pid = _qq_watch_pid()
    pid_path, _ = _qq_watch_paths()
    if not pid:
        try:
            os.remove(pid_path)
        except Exception:
            pass
        return 0, "代码热更新未运行"
    try:
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL, timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as e:
        return -1, "停止 watch 失败：%s" % e
    for _ in range(20):
        if not _qq_watch_pid():
            break
        time.sleep(0.3)
    try:
        os.remove(pid_path)
    except Exception:
        pass
    if _qq_watch_pid():
        return -1, "watch 仍在运行（PID %d）" % pid
    return 0, "代码热更新已停止"


def _qq_docker_engine_start():
    st = _qq_docker_engine_status(force=True)
    if st.get("ok"):
        return 0, "Docker 引擎已在运行（v%s）" % st.get("version")
    rc, out = _run_docker(["docker", "desktop", "start"], timeout=150)
    for _ in range(60):
        st = _qq_docker_engine_status(force=True)
        if st.get("ok"):
            return 0, "Docker 引擎已启动（v%s）" % st.get("version")
        time.sleep(2)
    return -1, "Docker 引擎 120s 内未就绪：%s" % ((out or "")[-300:] or "请检查 Docker Desktop 是否安装")


def _qq_docker_engine_stop():
    if not _qq_docker_engine_status(force=True).get("ok"):
        return 0, "Docker 引擎未运行"
    rc, out = _run_docker(["docker", "desktop", "stop"], timeout=150)
    for _ in range(30):
        if not _qq_docker_engine_status(force=True).get("ok"):
            return 0, "Docker 引擎已停止"
        time.sleep(2)
    return -1, "Docker 引擎停止超时：%s" % (out or "")[-300:]


# ----------------------------------------------------------------------------
# 快速登录密码回退（NAPCAT_QUICK_PASSWORD_MD5，2026-10-28）
# ----------------------------------------------------------------------------
# NapCat 的免扫码依赖本地票据；票据被服务端判废后，官方给出的回退是「ACCOUNT + 密码」
# （日志原话：未配置回退密码环境变量，建议优先使用 ACCOUNT + NAPCAT_QUICK_PASSWORD）。
# 这里只存 32 位 MD5（不落明文），写进 data/compose.env，由 compose 插值注入容器；
# 改完必须重建容器才生效 —— 因为设备身份已固定（hostname/MAC/machine-id），重建不再算新设备。
_QQ_COMPOSE_FILE = "docker-compose.napcat.yml"


def _qq_compose_env_path():
    return os.path.join(_qq_bridge_root(), "data", "compose.env")


def _qq_quick_pwd_read():
    """读 data/compose.env 里的 NAPCAT_QUICK_PASSWORD_MD5（没有则空串）。"""
    try:
        with open(_qq_compose_env_path(), "r", encoding="utf-8") as f:
            for line in f:
                s = line.strip()
                if s.startswith("NAPCAT_QUICK_PASSWORD_MD5="):
                    return s.split("=", 1)[1].strip().strip('"').strip("'")
    except Exception:
        pass
    return ""


def _qq_quick_pwd_write(md5):
    """写入/清除 MD5，保留 compose.env 其它行。"""
    path = _qq_compose_env_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    lines = []
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                lines = f.read().splitlines()
        except Exception:
            lines = []
    kept = [ln for ln in lines if not ln.strip().startswith("NAPCAT_QUICK_PASSWORD_MD5=")]
    if md5:
        kept.append("NAPCAT_QUICK_PASSWORD_MD5=%s" % md5)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        body = "\n".join(kept).strip("\n")
        f.write((body + "\n") if body else "")
    os.replace(tmp, path)


def _qq_compose_recreate(service="napcat"):
    """按当前 compose 文件 + compose.env 重建指定服务（设备身份已固定，重建≠新设备）。"""
    root = _qq_bridge_root()
    envf = _qq_compose_env_path()
    comp = os.path.join(root, _QQ_COMPOSE_FILE)
    if not os.path.isfile(comp):
        return -1, "找不到 compose 文件: %s" % comp
    try:
        if not os.path.isfile(envf):
            open(envf, "a").close()
    except Exception:
        pass
    return _run_docker(
        ["docker", "compose", "--env-file", envf, "-f", comp,
         "up", "-d", "--force-recreate", service],
        timeout=180,
    )


# 单服务动作 → 步骤序列（全部走容器；bridge/aria2 已 Docker 化）
_QQ_SERVICE_STEPS = {
    "bridge": {"start": ["bridge_docker_start"], "stop": ["bridge_docker_stop"],
               "restart": ["bridge_docker_restart"]},
    "napcat": {"start": ["docker_start"], "stop": ["docker_stop"],
               "restart": ["docker_restart"], "recreate": ["recreate_napcat"]},
    "docker": {"start": ["engine_start"], "stop": ["engine_stop"],
               "restart": ["engine_restart"]},
    "aria2": {"start": ["aria2_docker_start"], "stop": ["aria2_docker_stop"],
              "restart": ["aria2_docker_restart"]},
    "watch": {"start": ["watch_start"], "stop": ["watch_stop"],
              "restart": ["watch_restart"]},
}

# 全部服务动作 → 步骤序列（顺序即依赖顺序）
_QQ_ALL_STEPS = {
    # 引擎 → NapCat → bridge → aria2 → 代码热更新
    "start": ["engine_start", "docker_start", "bridge_docker_start",
              "aria2_docker_start", "watch_start"],
    # 反序停：先停热更新（免得它把刚停的 bridge 又拉起来）→ aria2 → bridge → NapCat
    "stop": ["watch_stop", "aria2_docker_stop", "bridge_docker_stop", "docker_stop"],
    # 安全重启：只重启 bridge/aria2 容器，NapCat 只补起不重启（否则要重扫码）
    "restart": ["engine_start", "docker_start", "bridge_docker_restart",
                "aria2_docker_restart", "watch_restart"],
    # 完整重启（含 NapCat 容器）：会杀 QQ-NT，需重新扫码
    "restart_all": ["bridge_docker_restart", "docker_restart",
                    "aria2_docker_restart", "watch_restart"],
}


def _qq_exec_step(step, root):
    """执行单个编排步骤 → (returncode, output)。任何分支都不杀 QQ 进程树。

    2026-11-03：bridge/aria2 已容器化，全部步骤都是 docker CLI；宿主机 .ps1 路径已移除
    （旧 start_bridge.ps1 会再拉一个原生 bridge 抢 8080，属于必须杜绝的旧写法）。
    """
    if step in _QQ_DOCKER_STEPS:
        return _run_docker(_QQ_DOCKER_STEPS[step], timeout=_QQ_DOCKER_TIMEOUTS.get(step, 60))
    if step == "engine_start":
        return _qq_docker_engine_start()
    if step == "engine_stop":
        return _qq_docker_engine_stop()
    if step == "engine_restart":
        rc, out = _qq_docker_engine_stop()
        if rc != 0:
            return rc, out
        rc2, out2 = _qq_docker_engine_start()
        return rc2, out + "\n" + out2
    if step == "recreate_napcat":
        return _qq_compose_recreate("napcat")
    if step == "watch_start":
        return _qq_watch_start()
    if step == "watch_stop":
        return _qq_watch_stop()
    if step == "watch_restart":
        rc, out = _qq_watch_stop()
        rc2, out2 = _qq_watch_start()
        return (rc2 if rc == 0 else rc), out + "\n" + out2
    return -1, "未知步骤: %s" % step


def _qq_fmt_started(s):
    """容器 StartedAt（UTC ISO）→ 本地 月-日 时:分，便于一眼看出跑了多久。"""
    try:
        from datetime import datetime, timezone
        t = str(s or "")
        if len(t) >= 19:
            dt = datetime.strptime(t[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
            return dt.astimezone().strftime("%m-%d %H:%M")
    except Exception:
        pass
    return ""


_QQ_PHONE_SNAP = {"ts": 0.0, "data": None}
_QQ_PHONE_SNAP_TTL = 3.0


def _qq_phone_snapshot(force=False):
    """一次 SSH 抓齐手机侧全部状态（3 秒进程内缓存，避免 10s 轮询打爆手机）。

    远端脚本用 ## 分节输出，便于解析：
      ##SVC    每行 S|<svc>|<1=started 0=其他>|<pidfile 里的 pid>
      ##PS     ps -o pid,etime,args 全量（手机 busybox ps 不支持 -p，只能全量抓）
      ##PORT   netstat -ltn 全量
      ##STAT   官方 bridge 的 /api/qq/status（拿官方通道真实在线，顶层 online 是
                NapCat 口径、手机板上恒 false，不能用）
      ##E8082  8082 上 ESTABLISHED 数（>0 = SnowLuma 已连上个人机器人）
    """
    now = time.time()
    if (not force) and _QQ_PHONE_SNAP["data"] is not None and \
            (now - _QQ_PHONE_SNAP["ts"]) < _QQ_PHONE_SNAP_TTL:
        return _QQ_PHONE_SNAP["data"]

    svcs = " ".join(s["svc"] for s in _QQ_PHONE_SERVICES)
    script = """SVC_LIST="%s"
echo "##SVC"
for s in $SVC_LIST; do
  st=$(rc-service "$s" status 2>&1 | head -1)
  case "$st" in *started*) v=1 ;; *) v=0 ;; esac
  pid=""
  if [ -f "/run/$s.pid" ]; then pid=$(cat "/run/$s.pid" 2>/dev/null); fi
  start=""
  if [ -n "$pid" ] && [ -d "/proc/$pid" ]; then start=$(stat -c %%Y "/proc/$pid" 2>/dev/null); fi
  echo "S|$s|$v|$pid|$start"
done
echo "##PS"
ps -o pid,etime,args 2>/dev/null
echo "##PORT"
netstat -ltn 2>/dev/null
echo "##PSTART"
netstat -ltnp 2>/dev/null | while read -r _p _rq _sq laddr _faddr _st pprog; do
  port=${laddr##*:}
  pid=${pprog%%/*}
  case "$pid" in ""|*[!0-9]*) continue ;; esac
  start=$(stat -c %%Y "/proc/$pid" 2>/dev/null)
  echo "T|$port|$pid|$start"
done
echo "##E8082"
netstat -tn 2>/dev/null | grep ":8082 " | grep -c ESTAB
exit 0
""" % svcs
    rc, out, err = _qq_phone_ssh(script, timeout=16)
    data = {
        "ok": False, "error": "" if rc == 0 else (err or out)[:240],
        "svc": {}, "ps": {}, "listen": set(), "lpid": {}, "official": {},
        "personal_online": False,
        "rc": rc, "err": (err or "")[:400], "out_len": len(out or ""),
    }
    if rc == 0 or out:
        sect = ""
        for line in out.splitlines():
            t = line.strip()
            if t.startswith("##"):
                sect = t[2:]
                continue
            if sect == "SVC" and t.startswith("S|"):
                parts = t.split("|")
                if len(parts) >= 4:
                    try:
                        started = int(parts[4]) if len(parts) >= 5 and parts[4].strip() else 0
                    except ValueError:
                        started = 0
                    data["svc"][parts[1]] = {
                        "up": parts[2] == "1", "pid": parts[3].strip(), "started": started}
            elif sect == "PS":
                parts = t.split(None, 2)
                if len(parts) == 3 and parts[0].isdigit():
                    data["ps"][parts[0]] = {"etime": parts[1], "args": parts[2]}
            elif sect == "PORT":
                parts = t.split()
                if len(parts) >= 4 and ":" in parts[3]:
                    try:
                        data["listen"].add(int(parts[3].rsplit(":", 1)[1]))
                    except ValueError:
                        pass
            elif sect == "PSTART" and t.startswith("T|"):
                # 端口 → (pid, 进程启动时间戳)。用于「服务没写 pidfile 但端口确实在服务」的场景
                # （典型：qq-login 的 init 自定义 start()，noVNC/websockify 不是 OpenRC 直接拉的）。
                tp = t.split("|")
                if len(tp) >= 4 and tp[1].isdigit() and tp[2].isdigit():
                    try:
                        data["lpid"][int(tp[1])] = (tp[2], int(tp[3] or 0))
                    except ValueError:
                        data["lpid"][int(tp[1])] = (tp[2], 0)
            elif sect == "E8082":
                try:
                    data["personal_online"] = int(t) > 0
                except ValueError:
                    pass
        # 判活以「是否真的解析到服务行」为准，而不是 SSH 退出码：
        # 远端脚本末句 grep -c 计数为 0 时会返回 1，但采集其实是成功的。
        data["ok"] = bool(data["svc"])
        if data["ok"]:
            data["error"] = ""
    _QQ_PHONE_SNAP["ts"] = now
    _QQ_PHONE_SNAP["data"] = data
    return data


def _qq_fmt_secs(sec):
    """秒 → 人话（4d13h / 13h22m / 27m / 9s）。

    不用 busybox ps 的 etime：它超过 1 小时会变成 "4h16" 这种非 ISO 形式，
    解析极易出错；直接取 /proc/<pid> 的起始时间戳相减最可靠。
    """
    try:
        sec = int(sec)
    except (TypeError, ValueError):
        return ""
    if sec <= 0:
        return ""
    if sec >= 86400:
        return "%dd%dh" % (sec // 86400, (sec % 86400) // 3600)
    if sec >= 3600:
        return "%dh%dm" % (sec // 3600, (sec % 3600) // 60)
    if sec >= 60:
        return "%dm" % (sec // 60)
    return "%ds" % sec


def _qq_services(status=None):
    """服务卡（手机真源）：只列 _QQ_PHONE_SERVICES 里的服务，不再有 Docker/NapCat/aria2。

    「登记 started 但端口没监听」单独标出来（半死状态），比笼统显示「在线」诚实：
    2026-11-29 之前的状态页就是因为只看端口/只看进程各错一半。
    """
    snap = _qq_phone_snapshot()
    cards = []
    for s in _QQ_PHONE_SERVICES:
        info = (snap.get("svc") or {}).get(s["svc"]) or {}
        port = s["port"]
        listening = port in (snap.get("listen") or set())
        up = bool(info.get("up"))
        pid = str(info.get("pid") or "").strip()
        started = info.get("started") or 0
        # pidfile 缺失时用「谁在监听这个端口」兜底：qq-login 的 init 自己拉 Xvfb/QQ/x11vnc/noVNC，
        # 但没有 pidfile，只看 pidfile 会把它显示成「没有运行时长」。
        lp = (snap.get("lpid") or {}).get(port) or ("", 0)
        if not pid and lp[0]:
            pid = str(lp[0])
        if not started and lp[1]:
            started = int(lp[1])
        etime = ""
        if (up or listening) and started:
            etime = _qq_fmt_secs(time.time() - started)
        if up and not listening:
            detail = "已启动但 :%d 未监听" % port
        elif up:
            detail = ":%d" % port
            if etime:
                detail += " · 已跑 " + etime
        elif listening:
            detail = "端口 :%d 在监听但未登记为服务" % port
            if etime:
                detail += " · 已跑 " + etime
        else:
            detail = "已停止"
        cards.append({
            "id": s["id"], "name": s["name"], "icon": s["icon"],
            "running": bool(up), "listening": bool(listening),
            "port": port, "pid": pid, "uptime": etime,
            "svc": s["svc"], "role": s["role"], "log": s["log"],
            # 物理位置（服务卡「📍」图标弹窗用）：原样透传，不在这里二次加工 ——
            # 路径的唯一真源就是上面的 _QQ_PHONE_SERVICES。
            "paths": s.get("paths") or [],
            "detail": detail, "hint": s["hint"],
            "unknown": not snap.get("ok"),
        })
    return cards


def _qq_bridge_full_status():
    """手机生产环境整体状态（本页只服务个人机器人：snowluma 8082 + 协议端 5099）。

    官方机器人（qq-bridge 8081 / qq-doupo-agent 8765）已从本页移除，有独立页面，
    这里不再探它的 /api/qq/status，也不再回 official / self_id 等字段。
    """
    snap = _qq_phone_snapshot()
    services = _qq_services()
    personal_card = next((c for c in services if c["id"] == "snowluma"), {})
    proto_card = next((c for c in services if c["id"] == "proto"), {})
    return {
        "phone": {
            "host": _QQ_PHONE_HOST, "user": _QQ_PHONE_USER,
            "ssh_ok": bool(snap.get("ok")), "error": snap.get("error") or "",
            "probe": {"rc": snap.get("rc"), "err": snap.get("err") or "",
                      "out_len": snap.get("out_len") or 0,
                      "ssh": _qq_ssh_bin()},
        },
        # ---- 兼容字段：一律指向个人机器人链路（旧前端读 running/bridge_running/napcat_running）----
        "running": bool(personal_card.get("running")),
        "bridge_running": bool(personal_card.get("running")),
        "napcat_running": bool(proto_card.get("running")),
        "online": bool(snap.get("personal_online")),
        "vnc_url": "http://%s:6081/vnc.html" % _QQ_PHONE_HOST,
        "logview_url": "http://%s:8091/" % _QQ_PHONE_HOST,
        "personal": {
            "online": bool(snap.get("personal_online")),
            "running": bool(personal_card.get("running")),
            "port": 8082,
        },
        "services": services,
    }


@api.post("/qq-bridge/service")
async def qq_bridge_service(req: Request):
    """手机侧服务启停（2026-11-29 重写：OpenRC + SSH，不再操作 Docker）。

    body: { "action": "start" | "stop" | "restart",
            "service": "all" | <卡片 id：qqlogin / proto / snowluma / logview> }

    依赖顺序（别改）：qq-login(Xvfb+Linux QQ) → snowluma-native(注入并连 8082)
                      → qq-snowluma → logview
    本页只管个人机器人链路；官方机器人（qq-bridge / qq-doupo-agent）在它自己的页面
    操作，那边的 restart 仍走手机侧 qq-service-restart-all 唯一出口，别混进来。
    """
    try:
        b = await req.json()
    except Exception:
        b = {}
    action = str((b or {}).get("action") or "").strip().lower()
    service = str((b or {}).get("service") or "all").strip().lower()
    if action not in ("start", "stop", "restart"):
        raise ApiError("INVALID_PARAMS", "action 必须是 start / stop / restart")
    if service != "all" and not _qq_phone_service(service):
        raise ApiError("INVALID_PARAMS", "service 必须是 all 或 %s" % " / ".join(
            [x["id"] for x in _QQ_PHONE_SERVICES]))

    start_order = [s["svc"] for s in _QQ_PHONE_SERVICES]
    # qq-login 必须最先起（后三者都依赖它起的 QQ），logview 无所谓但放末尾
    if "qq-login" in start_order:
        start_order.remove("qq-login")
        start_order.insert(0, "qq-login")
    stop_order = list(reversed(start_order))

    lines = []
    if service == "all":
        for svc in (start_order if action == "start" else stop_order):
            lines.append('echo "==> %s %s"' % (action, svc))
            lines.append('rc-service %s %s 2>&1 | tail -2' % (svc, action))
            lines.append("sleep 1")
    else:
        item = _qq_phone_service(service)
        svc = item["svc"]
        lines.append('echo "==> %s %s"' % (action, svc))
        lines.append('rc-service %s %s 2>&1 | tail -3' % (svc, action))
    script = "\n".join(lines) + "\n"

    rc, out, err = await asyncio.to_thread(_qq_phone_sudo, script, 240)
    _QQ_PHONE_SNAP["data"] = None          # 强制刷新缓存
    await asyncio.sleep(1.2)
    status = await asyncio.to_thread(_qq_bridge_full_status)
    return ok({
        "success": rc == 0,
        "action": action,
        "service": service,
        "output": ((out or "") + (("\n[stderr]\n" + err) if (err or "").strip() else ""))[-4000:],
        "status": status,
    })


@api.get("/qq-bridge/quick-password")
async def qq_quick_password_get():
    """快速登录密码（回退）配置状态。只回是否已配置 + 后 4 位，绝不回明文/MD5。"""
    md5 = _qq_quick_pwd_read()
    return ok({
        "configured": bool(md5),
        "masked": ("****" + md5[-4:]) if md5 else "",
        "env": "NAPCAT_QUICK_PASSWORD_MD5",
        "file": "data/compose.env",
        "requires_recreate": True,
    })


@api.post("/qq-bridge/quick-password")
async def qq_quick_password_set(req: Request):
    """保存/清除快速登录密码回退。

    body: { "password": "明文" }  → 服务端 md5 后落盘（明文不落盘、不回显）
          或 { "md5": "32位十六进制" } → 直接使用
          或 { "clear": true } → 清除
    """
    import re as _re
    try:
        b = await req.json()
    except Exception:
        b = {}
    b = b or {}

    if b.get("clear"):
        await asyncio.to_thread(_qq_quick_pwd_write, "")
        return ok({"configured": False, "masked": "", "requires_recreate": True,
                   "message": "已清除，重建容器后生效"})

    raw = str(b.get("md5") or "").strip().lower()
    pwd = str(b.get("password") or "")
    if raw:
        if not _re.fullmatch(r"[0-9a-f]{32}", raw):
            raise ApiError("INVALID_PARAMS", "md5 必须是 32 位十六进制")
        md5 = raw
    elif pwd:
        import hashlib
        md5 = hashlib.md5(pwd.encode("utf-8")).hexdigest()
    else:
        raise ApiError("INVALID_PARAMS", "password 或 md5 至少填一个")

    await asyncio.to_thread(_qq_quick_pwd_write, md5)
    return ok({
        "configured": True,
        "masked": "****" + md5[-4:],
        "requires_recreate": True,
        "message": "已保存，重建 NapCat 容器后生效",
    })

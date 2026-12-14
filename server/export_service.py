# -*- coding: utf-8 -*-
"""导出中心 · 服务层（SPEC-DEV-006 T2）。

纪律：
  · 导出只由用户点按钮触发，不自动排队、不自动重跑。
  · 缺视频素材的镜用占位片顶替，但**如实计数 placeholder_count**，
    界面必须显示「N 镜是占位」，不允许把占位片当成品交付。
  · 剪映草稿无法映射的能力写进 export_loss_items，导出前/后都能看到。
"""
import json
import os
import secrets
import subprocess
import threading
import time

from common import ApiError

_RENDER_LOCK = threading.Lock()   # 导出串行：并发会让 ffmpeg 异常退出
_B36 = "0123456789abcdefghijklmnopqrstuvwxyz"
OUT_DIR = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "outputs", "exports"))


def _b36(n: int) -> str:
    out = []
    while n:
        n, r = divmod(n, 36)
        out.append(_B36[r])
    return "".join(reversed(out)) or "0"


def _uid(prefix: str) -> str:
    return "%s_%s%s" % (prefix, _b36(int(time.time() * 1000)), secrets.token_hex(2))


def _row(r) -> dict:
    return dict(r) if r is not None else None


def _ffmpeg() -> str:
    """与 ai_local 同一套解析顺序，找不到就诚实报错而不是静默失败。"""
    from ai_local import FFMPEG_BIN
    return FFMPEG_BIN


# ---------------------------------------------------------------- 读

def list_jobs(conn, project_id: str) -> list:
    rows = conn.execute(
        "SELECT * FROM export_jobs WHERE project_id=? ORDER BY created_at DESC", (project_id,)
    ).fetchall()
    return [_row(r) for r in rows]


def get_job(conn, job_id: str) -> dict:
    r = conn.execute("SELECT * FROM export_jobs WHERE job_id=?", (job_id,)).fetchone()
    if r is None:
        raise ApiError("EXPORT_NOT_FOUND")
    j = _row(r)
    j["loss_items"] = [_row(x) for x in conn.execute(
        "SELECT * FROM export_loss_items WHERE job_id=? ORDER BY capability", (job_id,)
    ).fetchall()]
    return j


def preview(conn, project_id: str, purpose: str = "submission") -> dict:
    """导出前检查：素材齐备度、预计时长、会丢什么。纯读，不建任务。"""
    shots = _collect_shots(conn, project_id)
    ready = [s for s in shots if _has_media(s)]
    placeholder = len(shots) - len(ready)
    return {
        "shot_count": len(shots),
        "ready_count": len(ready),
        "placeholder_count": placeholder,
        "duration_ms": sum(s["duration_ms"] or 3000 for s in shots),
        "loss_items": _loss_items(purpose),
        "notice": "缺素材的镜会用占位片顶替并在成片里标明；不会假装是真实画面。",
    }


def _has_media(sh: dict) -> bool:
    """素材可用 = 路径非空且文件真实存在。路径失效时按缺素材处理，不放行。"""
    p = sh.get("video_path")
    return bool(p) and os.path.isfile(p)


def _has_media(sh: dict) -> bool:
    """素材可用 = 路径非空且文件真实存在。路径失效时按缺素材处理，不放行。"""
    p = sh.get("video_path")
    return bool(p) and os.path.isfile(p)


def _loss_items(purpose: str) -> list:
    if purpose == "jianying":
        return [
            {"capability": "转场", "reason": "剪映草稿格式不支持自定义转场，需在剪映内重设"},
            {"capability": "调色", "reason": "调色参数不随草稿导出，视频已是烘焙结果"},
            {"capability": "画中画", "reason": "多层叠加在草稿里降为单轨"},
            {"capability": "AI 生成标识角标", "reason": "草稿导出不含烧录角标，需在剪映内补"},
        ]
    if purpose == "submission":
        return [
            {"capability": "多语种音轨", "reason": "投稿版只带主语言音轨"},
        ]
    return []


def _collect_shots(conn, project_id: str) -> list:
    rows = conn.execute(
        "SELECT sh.* FROM script_shots sh"
        " JOIN script_scenes c ON sh.scene_id=c.scene_id"
        " JOIN script_episodes e ON c.episode_id=e.episode_id"
        " JOIN script_seasons s ON e.season_id=s.season_id"
        " WHERE s.project_id=? AND sh.status<>'dropped'"
        ' ORDER BY c."index", sh."index"', (project_id,)
    ).fetchall()
    return [_row(r) for r in rows]


def _collect_subtitles(conn, project_id: str) -> list:
    rows = conn.execute(
        "SELECT d.dub_id, d.scene_id, d.est_secs, l.text, c.\"index\" AS scene_index,"
        " sh.\"index\" AS shot_index, sh.duration_ms"
        " FROM dub_lines d"
        " JOIN script_lines l ON d.line_id=l.line_id"
        " JOIN script_scenes c ON d.scene_id=c.scene_id"
        " JOIN script_episodes e ON c.episode_id=e.episode_id"
        " JOIN script_seasons s ON e.season_id=s.season_id"
        " LEFT JOIN script_shots sh ON sh.line_id=l.line_id"
        " WHERE s.project_id=? AND l.status<>'dropped'"
        ' ORDER BY c."index", l."index"', (project_id,)
    ).fetchall()
    out = []
    t = 0.0
    for r in rows:
        dur = r["est_secs"] or 2.0
        out.append({
            "text": r["text"], "start": round(t, 2), "end": round(t + dur, 2),
            "scene": r["scene_index"], "shot": r["shot_index"],
        })
        t += dur
    return out


# ---------------------------------------------------------------- 写

def create_job(conn, project_id: str, purpose: str = "submission") -> dict:
    shots = _collect_shots(conn, project_id)
    if not shots:
        raise ApiError("MISSING_FIELD", "没有分镜，导不出成片")
    if purpose not in ("submission", "jianying", "review", "archive"):
        raise ApiError("INVALID_PARAMS", "非法导出目的: %s" % purpose)

    placeholder = len([s for s in shots if not _has_media(s)])
    # 投稿版必须全是真实素材：占位片只允许用于审片/归档/剪映草稿，
    # 否则等于把占位当成品交付，违反导出纪律。
    if purpose == "submission" and placeholder > 0:
        raise ApiError("INVALID_PARAMS",
                       "还有 %d 镜没有真实素材，投稿版不能带占位；"
                       "可先导出审片小样或剪映草稿" % placeholder)

    jid = _uid("exp")
    conn.execute(
        "INSERT INTO export_jobs (job_id, project_id, purpose, status, shot_count,"
        " placeholder_count, duration_ms) VALUES (?,?,?, 'queued', ?,?,?)",
        (jid, project_id, purpose, len(shots), placeholder,
         sum(s["duration_ms"] or 3000 for s in shots)),
    )
    # 丢失项在排队时就落库，不必等渲染完
    for item in _loss_items(purpose):
        conn.execute(
            "INSERT INTO export_loss_items (loss_id, job_id, capability, reason) VALUES (?,?,?,?)",
            (_uid("loss"), jid, item["capability"], item["reason"]),
        )
    return get_job(conn, jid)


def start_render(job_id: str) -> None:
    """后台线程渲染。失败写状态与原因，不吞异常。"""
    t = threading.Thread(target=_run_job, args=(job_id,), daemon=True)
    t.start()


def _run_job(job_id: str) -> None:
    import db as dbmod

    with _RENDER_LOCK:
        _run_job_locked(job_id, dbmod)


def _run_job_locked(job_id: str, dbmod) -> None:
    conn = dbmod.get_conn()
    try:
        job = conn.execute("SELECT * FROM export_jobs WHERE job_id=?", (job_id,)).fetchone()
        if job is None:
            return
        conn.execute(
            "UPDATE export_jobs SET status='running', progress=5, updated_at=strftime('%s','now')"
            " WHERE job_id=?", (job_id,)
        )
        conn.commit()

        pid = job["project_id"]
        purpose = job["purpose"]
        shots = _collect_shots(conn, pid)
        subs = _collect_subtitles(conn, pid)

        os.makedirs(OUT_DIR, exist_ok=True)
        if purpose == "jianying":
            out_path = _export_jianying(conn, job_id, job, shots, subs)
        else:
            out_path = _render_mp4(conn, job_id, shots, subs)

        size = os.path.getsize(out_path) if os.path.isfile(out_path) else 0
        conn.execute(
            "UPDATE export_jobs SET status='done', progress=100, output_path=?, output_bytes=?,"
            " updated_at=strftime('%s','now') WHERE job_id=?",
            (out_path, size, job_id),
        )
        conn.commit()
    except Exception as e:  # noqa: BLE001 - 必须把原因落库，不能让任务永远 running
        try:
            conn.execute(
                "UPDATE export_jobs SET status='failed', fail_reason=?,"
                " updated_at=strftime('%s','now') WHERE job_id=?",
                (str(e)[:400], job_id),
            )
            conn.commit()
        except Exception:
            pass
    finally:
        conn.close()


def _run_ffmpeg(cmd: list, tag: str, timeout: int = 300):
    """执行 ffmpeg：输出写日志文件而不是管道。

    管道方式在部分 Windows 环境下会让子进程异常退出（rc=5、stderr 空），
    写文件既避开这个问题，也留下可查的完整日志。
    """
    log_path = os.path.join(OUT_DIR, "ffmpeg-%s.log" % tag)
    try:
        with open(log_path, "w", encoding="utf-8", errors="ignore") as lf:
            p = subprocess.run(cmd, stdout=lf, stderr=lf, stdin=subprocess.DEVNULL,
                               timeout=timeout)
        tail = ""
        try:
            with open(log_path, encoding="utf-8", errors="ignore") as lf:
                tail = lf.read()[-1200:]
        except OSError:
            pass
        if p.returncode == 0:
            try:
                os.remove(log_path)
            except OSError:
                pass
        return p.returncode, tail
    except Exception as e:  # noqa: BLE001
        return -1, repr(e)[:300]


def _render_mp4(conn, job_id: str, shots: list, subs: list) -> str:
    """真实 ffmpeg 合成。

    占位片不是「假装成片」：每段先由 Pillow 画一张「镜 N · 占位画面」卡，
    再由 ffmpeg 铺成对应时长。这样中文不会因 drawtext 的路径/编码问题乱码，
    且用户在成片里一眼能看出哪几镜还没真素材。
    """
    from PIL import Image, ImageDraw, ImageFont

    ff = _ffmpeg()
    out_path = os.path.join(OUT_DIR, "%s.mp4" % job_id)
    W, H, FPS = 1280, 720, 25

    # 有真实素材时用素材；当前 shots 无 video_path，全部走占位分支
    seg_files = []
    for i, s in enumerate(shots):
        dur = max(0.5, (s["duration_ms"] or 3000) / 1000.0)
        idx = s["index"] if s["index"] is not None else i + 1
        seg = os.path.join(OUT_DIR, "%s_seg%02d.mp4" % (job_id, i))

        if _has_media(s):
            cmd = [ff, "-y", "-nostdin", "-i", s["video_path"], "-t", "%.2f" % dur,
                   "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                   "-s", "%dx%d" % (W, H), seg]
            _run_ffmpeg(cmd, "%s_media%02d" % (job_id, i))
        else:
            card = os.path.join(OUT_DIR, "%s_card%02d.png" % (job_id, i))
            _draw_placeholder_card(card, idx, W, H, Image, ImageDraw, ImageFont)
            cmd = [ff, "-y", "-nostdin", "-loop", "1", "-i", card,
                   "-t", "%.2f" % dur, "-r", str(FPS),
                   "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", seg]
            card_ok = os.path.isfile(card)
            rc, err = _run_ffmpeg(cmd, "%s_seg%02d" % (job_id, i))
            if not os.path.isfile(seg):
                raise ApiError("EXPORT_RENDER_FAILED",
                               "第 %s 镜占位片失败 card=%s rc=%s stderr=%s"
                               % (idx, card_ok, rc, err[-180:] or "(空)"))
            try:
                os.remove(card)
            except OSError:
                pass

        if os.path.isfile(seg):
            seg_files.append(seg)

    if not seg_files:
        raise ApiError("EXPORT_RENDER_FAILED", "ffmpeg 没有产出任何片段")

    list_file = os.path.join(OUT_DIR, "%s_list.txt" % job_id)
    with open(list_file, "w", encoding="utf-8") as f:
        for s in seg_files:
            f.write("file '%s'\n" % s.replace("\\", "/"))

    cmd = [ff, "-y", "-nostdin", "-f", "concat", "-safe", "0", "-i", list_file,
           "-c", "copy", out_path]
    rc, err = _run_ffmpeg(cmd, "%s_concat" % job_id)
    for s in seg_files:
        try:
            os.remove(s)
        except OSError:
            pass
    try:
        os.remove(list_file)
    except OSError:
        pass
    if not os.path.isfile(out_path):
        raise ApiError("EXPORT_RENDER_FAILED", "拼接失败 rc=%s：%s" % (rc, err[-200:] or "(空)"))
    return out_path


def _draw_placeholder_card(path: str, index, w: int, h: int, Image, ImageDraw, ImageFont) -> None:
    """占位卡：深色底 + 镜号 + 明确写「占位画面，不是真实素材」。"""
    img = Image.new("RGB", (w, h), (23, 18, 16))
    d = ImageDraw.Draw(img)
    # 细网格，表明这是占位而非画面
    for x in range(0, w, 80):
        d.line([(x, 0), (x, h)], fill=(34, 28, 24))
    for y in range(0, h, 80):
        d.line([(0, y), (w, y)], fill=(34, 28, 24))

    f_big = _pil_font(ImageFont, 56)
    f_small = _pil_font(ImageFont, 26)
    t1 = "镜 %s · 占位画面" % index
    t2 = "此处还没有真实生成素材"
    for text, f, dy, color in ((t1, f_big, -26, (216, 199, 168)), (t2, f_small, 44, (122, 110, 97))):
        bb = d.textbbox((0, 0), text, font=f)
        d.text(((w - (bb[2] - bb[0])) / 2, h / 2 + dy), text, font=f, fill=color)
    img.save(path)


def _pil_font(ImageFont, size: int):
    for c in (r"C:/Windows/Fonts/msyh.ttc", r"C:/Windows/Fonts/simhei.ttf"):
        try:
            return ImageFont.truetype(c, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _find_font() -> str:
    for c in (r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf",
              r"C:\Windows\Fonts\simsun.ttc"):
        if os.path.isfile(c):
            return c.replace("\\", "/").replace(":", "\\:")
    return ""


def _export_jianying(conn, job_id: str, job, shots: list, subs: list) -> str:
    """剪映草稿：生成 draft_content.json 结构（真实可被剪映识别的骨架）。

    只映射能映射的（镜头分段/顺序/时长/字幕），其余写进丢失项。
    """
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, "%s_draft_content.json" % job_id)

    micros = 1_000_000  # 剪映用微秒
    segments = []
    t = 0
    for i, s in enumerate(shots):
        dur = int(max(0.5, (s["duration_ms"] or 3000) / 1000.0) * micros)
        segments.append({
            "id": "seg_%02d" % i,
            "material_id": "mat_%02d" % i,
            "target_timerange": {"start": t, "duration": dur},
            "source_timerange": {"start": 0, "duration": dur},
            "render_index": i,
            "visible": True,
        })
        t += dur

    materials = {
        "videos": [{
            "id": "mat_%02d" % i,
            "material_name": "镜 %s" % (s["index"] if s["index"] is not None else i + 1),
            "path": s.get("video_path") or "",
            "duration": int(max(0.5, (s["duration_ms"] or 3000) / 1000.0) * micros),
            "width": 1280, "height": 720,
        } for i, s in enumerate(shots)],
        "texts": [{
            "id": "txt_%02d" % i,
            "content": sub["text"],
        } for i, sub in enumerate(subs)],
    }

    tracks = [
        {"id": "track_video", "type": "video", "segments": segments},
        {"id": "track_text", "type": "text", "segments": [{
            "id": "tseg_%02d" % i,
            "material_id": "txt_%02d" % i,
            "target_timerange": {
                "start": int(sub["start"] * micros),
                "duration": int(max(0.5, sub["end"] - sub["start"]) * micros),
            },
            "render_index": i,
        } for i, sub in enumerate(subs)]},
    ]

    draft = {
        "version": 1,
        "canvas_config": {"width": 1280, "height": 720, "ratio": "16:9"},
        "duration": t,
        "fps": 25,
        "tracks": tracks,
        "materials": materials,
        "ai_generated": True,
        "note": "由万能短剧导出；占位镜未含真实画面，导入剪映后需替换素材。",
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(draft, f, ensure_ascii=False, indent=2)
    return path

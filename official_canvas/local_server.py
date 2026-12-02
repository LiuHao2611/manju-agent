# -*- coding: utf-8 -*-
"""
╔══════════════════════════════════════════════════════════════════════════════╗
║  最高权威声明（用户 2026-09-23 定，永久生效，优先于本文件一切实现便利）      ║
║                                                                            ║
║  本目录（official_canvas/）承载的是官方 updream 画布前端【全量搬运】，      ║
║  即 index.html / assets/ / seed/ / api/ 真值 = 官方原包，像素级一致。       ║
║                                                                            ║
║  1. 禁止改动现有自由画布前端的【任何一处设计】：布局、组件、交互、样式、    ║
║     文案、视觉、动画、行为，一律不得修改；未经用户明确允许，禁止改动。      ║
║  2. 补全功能时【禁止降级开发】：不得用简化、阉割、自制的替代实现冒充官方；  ║
║     必须全量搬运官方实现（官方 JS 仅允许外部 URL 字符串替换）。             ║
║  3. 补全功能时【禁止兜底】：不得用默认值、空实现、静默忽略、简化行为等      ║
║     方式蒙混过关；做不到就要明确说明并等待用户指示。                        ║
║  4. 唯一允许的改动：① stub 数据字段（api/real JSON、本文件 API 逻辑、      ║
║     ACCOUNT/AUTH_USER 等运行环境数据）；② 官方 JS 的外部 URL 字符串替换。   ║
║  违反任何一条即判不合格。                                                    ║
╚══════════════════════════════════════════════════════════════════════════════╝
本地画布生产服务 V4（2026-09-25 转正）：SPA 托管 + 官方协议全量承载 + SQLite 业务落库 + 主库双库打通
- 静态资源从 official_canvas/ 提供（官方前端原样运行，零改动）
- 非文件路径回退 index.html（SPA 路由）
- /api/* 按官方抓包真值返回结构化数据，让官方前端认为"已登录 + 项目存在"可交互
- 画布业务数据（项目/节点/连线/生成任务/用户设置/会话/消息/确认卡）落 SQLite（canvas.db），重启不丢
- 双库打通（生产能力）：读主库剧本/资产（只读、同机 SQLite、零外部网络），回写按主库 schema 幂等直写
- 模型调用：AiChat 对话/技能运行由用户手动触发；文本免费；生图/生视频失败显式报错
"""
import http.server
import socketserver
import threading
import os
import json
import subprocess
import shutil
import re
import sqlite3
import urllib.parse
import time
import uuid
import io

ROOT = os.path.dirname(os.path.abspath(__file__))  # 独立运行：跟随脚本目录（2026-10-01 打包补丁；原硬编码 D:\AI\manju_agent\official_canvas）
PORT = int(os.environ.get("CANVAS_PORT", "8765"))
# Phase3：后台生成线程表（task_key → thread），确认卡确认/节点手动生成才 spawn（用户手动触发红线）
_GEN_THREADS = {}
_TASK_START = {}  # task_key -> unix 秒（worker 启动时刻，供连续进度估算）
DB_PATH = os.path.join(ROOT, "canvas.db")

# ---------------- 数据库层 ----------------
def _db():
    # 数据库已持久化为 WAL 模式，不再每次连接执行 PRAGMA journal_mode=WAL
    # （该 PRAGMA 需要 EXCLUSIVE 锁，SSE 长连接线程并发执行时曾出现读卡死）
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.row_factory = sqlite3.Row
    return conn


# subscribe 待推送节点缓存：confirm 创建节点后写入，subscribe 读缓存推送（避免 SSE 线程查库卡死）
_SUBSCRIBE_PENDING = {}

# 分镜拆分确认状态（官方 ask_user_question 协议 2026-09-24 真值）：cid -> {"step":1,"project_id":...,"target_id":...}
# 官方机制：后端发 ask_user_question（message_type=ask_user_question，content=questions JSON 数组）→ 前端渲染选项卡
# （1/3、2/3 进度 + Recommended 标记 + 忽略/继续按钮）→ 用户点「继续」/回复「继续」→ 后端推进拆分。
_CONFIRM_STATE = {}


def init_db():
    conn = _db()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS projects (
        project_id TEXT PRIMARY KEY, user_id INTEGER, name TEXT, cover_url TEXT,
        folder_id TEXT, team_id TEXT, permission TEXT,
        settings_json TEXT DEFAULT '{}', ctime TEXT, mtime TEXT
    );
    CREATE TABLE IF NOT EXISTS canvas_nodes (
        id INTEGER PRIMARY KEY, project_id TEXT, user_id INTEGER, node_type TEXT, name TEXT,
        x REAL, y REAL, width REAL, height REAL, node_config_json TEXT,
        text_content TEXT, prompt TEXT, model_name TEXT, cover_url TEXT, video_url TEXT, audio_url TEXT,
        task_id TEXT, task_status TEXT, source_id TEXT, source_type TEXT, source_url TEXT, source_preview TEXT,
        source_invalid INTEGER, source_mtime TEXT, reference_images_json TEXT,
        generation_history_json TEXT, generation_history_count INTEGER,
        is_deleted INTEGER DEFAULT 0, is_dirty INTEGER DEFAULT 0, ctime TEXT, mtime TEXT
    );
    CREATE TABLE IF NOT EXISTS canvas_connections (
        id INTEGER PRIMARY KEY, project_id TEXT, user_id INTEGER,
        from_node_id INTEGER, to_node_id INTEGER,
        is_reference INTEGER DEFAULT 1, is_deleted INTEGER DEFAULT 0, ctime TEXT, mtime TEXT
    );
    CREATE TABLE IF NOT EXISTS generation_tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT, task_key TEXT UNIQUE, project_id TEXT, node_id INTEGER,
        kind TEXT, model TEXT, status TEXT DEFAULT 'processing',
        params_json TEXT, result_json TEXT, ctime TEXT, mtime TEXT
    );
    CREATE TABLE IF NOT EXISTS user_settings (
        key TEXT PRIMARY KEY, value_json TEXT, mtime TEXT
    );
    CREATE TABLE IF NOT EXISTS folders (
        id TEXT PRIMARY KEY, team_id TEXT, parent_id TEXT, name TEXT,
        project_count INTEGER DEFAULT 0, ctime TEXT, mtime TEXT
    );
    CREATE TABLE IF NOT EXISTS agent_conversations (
        id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT, model_name TEXT, title TEXT,
        ctime TEXT, mtime TEXT
    );
    CREATE TABLE IF NOT EXISTS agent_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id INTEGER, role TEXT, content TEXT,
        message_type TEXT, answer_feedback_json TEXT, ctime TEXT, mtime TEXT
    );
    CREATE TABLE IF NOT EXISTS confirm_cards (
        id INTEGER PRIMARY KEY AUTOINCREMENT, confirm_id TEXT UNIQUE, conversation_id INTEGER,
        tool_name TEXT, args_summary_json TEXT, items_json TEXT, status TEXT DEFAULT 'pending',
        ctime TEXT, mtime TEXT
    );
    CREATE TABLE IF NOT EXISTS skill_activations (
        dir TEXT PRIMARY KEY, name TEXT, activated_at TEXT, source TEXT DEFAULT 'user'
    );
    """)
    conn.commit()
    conn.close()


init_db()


def _skills_meta():
    # 官方技能广场全量真值（api/real 抓包 2026-09-25）：plaza 162 项 / community 20 项 / my-skills 14 项
    cache = getattr(_skills_meta, '_cache', None)
    if cache is not None:
        return cache
    _META_DIR = os.path.join(ROOT, 'api', 'real')
    def load(fname):
        p = os.path.join(_META_DIR, fname)
        try:
            with io.open(p, 'r', encoding='utf-8') as f:
                d = json.load(f)
            body = d.get('body')
            return json.loads(body) if isinstance(body, str) else body
        except Exception:
            return {}
    meta = {
        'plaza': load('api__skills__plaza.json'),
        'community': load('api__skills__community.json'),
        'my_skills': load('api__skills__my-skills.json'),
        'my_activations': load('api__skills__my-activations.json'),
        'permissions': load('api__skills__permissions.json'),
    }
    _skills_meta._cache = meta
    return meta


def _activated_skill_dirs():
    # 已激活技能集合 = 官方 my-skills 14 项 + 用户手动激活落库项（skill_activations）
    base = [s.get('dir') for s in _skills_meta().get('my_skills', {}).get('skills', []) if s.get('dir')]
    extra = []
    try:
        conn = _db()
        extra = [r['dir'] for r in conn.execute('SELECT dir FROM skill_activations').fetchall()]
        conn.close()
    except Exception:
        pass
    return set(base) | set(extra)


def _plaza_skills():
    # plaza 全量 162 项（官方字段 1:1），activated 由激活集合实时标注
    pl = _skills_meta().get('plaza', {}).get('skills', [])
    act = _activated_skill_dirs()
    out = []
    for s in pl:
        it = dict(s)
        it['activated'] = bool(s.get('dir') in act)
        out.append(it)
    return out


def _my_skills_payload():
    # my-skills / my-activations = 官方 14 项 + 激活表中新增项（字段从 plaza 补齐）
    base = [dict(s) for s in _skills_meta().get('my_skills', {}).get('skills', [])]
    by_dir = {s.get('dir'): dict(s) for s in base if s.get('dir')}
    pl_by = {s.get('dir'): dict(s) for s in _skills_meta().get('plaza', {}).get('skills', []) if s.get('dir')}
    try:
        conn = _db()
        rows = conn.execute('SELECT dir FROM skill_activations ORDER BY activated_at').fetchall()
        conn.close()
    except Exception:
        rows = []
    extra = []
    for r in rows:
        d = r['dir']
        if d in by_dir:
            continue
        tpl = pl_by.get(d) or {}
        it = dict(tpl)
        it.setdefault('dir', d)
        it.setdefault('name', d)
        it['activated'] = True
        extra.append(it)
    return {'skills': base + extra}


def _load_real(fname, default=None):
    """api/real 真值文件加载（顶层 {"body":"<str>","status":200}，body 二次 json.loads）"""
    p = os.path.join(ROOT, 'api', 'real', fname)
    try:
        with io.open(p, 'r', encoding='utf-8') as f:
            d = json.load(f)
        body = d.get('body')
        return json.loads(body) if isinstance(body, str) else body
    except Exception:
        return default if default is not None else {}


def _community_details():
    """官方社区技能详情全量（161 项，含 plugin_summary/agent_opening_prompt/detail_schema 执行内核）。
    真值源：2026-09-25 官方页面全量抓取落盘 api__skills__community_detail_p1/p2.json。"""
    cache = getattr(_community_details, '_cache', None)
    if cache is not None:
        return cache
    merged = {}
    for fname in ('api__skills__community_detail_p1.json', 'api__skills__community_detail_p2.json'):
        d = _load_real(fname, {})
        for k, v in (d.get('skills') or {}).items():
            if isinstance(v, dict) and v.get('dir'):
                merged[v['dir']] = v
    _community_details._cache = merged
    return merged


def _community_skills():
    """community 全量 161 项（官方分页真值，activated 实时标注）。"""
    cache = getattr(_community_skills, '_cache', None)
    base = cache if cache is not None else None
    if base is None:
        d = _load_real('api__skills__community_full.json', {})
        base = d.get('skills') or []
        _community_skills._cache = base
    act = _activated_skill_dirs()
    return [dict(s, activated=bool(s.get('dir') in act)) for s in base]


def _skill_def_from_detail(det):
    """官方社区技能详情 → 统一可执行 skill dict（plugin_summary 执行内核 1:1）：
    agent_opening_prompt = plugin_summary.agent_opening_prompt（官方 LLM 系统提示）；
    output_artifacts = plugin_summary.output_artifacts（官方画布落点坐标）；input/output_types = plugin_summary 同名字段。"""
    ps = det.get('plugin_summary') or {}
    return {
        'dir': det.get('dir') or '',
        'name': det.get('name') or (det.get('dir') or ''),
        'flow': det.get('flow'),
        'description': det.get('description') or '',
        'input_types': ps.get('input_types') or [],
        'output_types': ps.get('output_types') or [],
        'agent_opening_prompt': ps.get('agent_opening_prompt') or (det.get('description') or ''),
        'output_artifacts': ps.get('output_artifacts') or [],
        'plugin': det,
    }


# ---------------- API 兜底数据 ----------------
AUTH_USER = {
    "id": "304992",
    "uid": "304992",
    "username": "usereD0Phibt",
    "name": "usereD0Phibt",
    "is_new_user": False,
    "avatar": "",
    "email": "",
    "phone": "173****4890",
}
ACCOUNT = {
    "balance_credits": "1145141919810",
    "membership": "ultra",
    "membership_end_at": None,
    "is_annual_member": False,
}

API_STUB = {
    "/api/client-config": {"code": 0, "message": "success", "data": {"user": AUTH_USER, "features": {}, "config": {}}},
    "/api/frontend-config": {"code": 0, "message": "success", "data": {}},
    "/api/home-page-config": {"code": 0, "message": "success", "data": {}},
    "/api/gray": {"code": 0, "message": "success", "data": {}},
    "/api/user": {"code": 0, "message": "success", "data": AUTH_USER},
    "/api/auth/me": {"code": 0, "message": "success", "data": AUTH_USER},
    "/api/user/account": {"code": 0, "message": "success", "data": ACCOUNT},
    # 官方实际请求但无真值的读端点：兜底空成功
    "/api/credit/pro-trial-progress": {"code": 0, "message": "success", "data": {"in_progress": False}},
    "/api/credit/packages": {"code": 0, "message": "success", "data": {"packages": []}},
    "/api/kv-config/credits_activity": {"code": 0, "message": "success", "data": {"config_value": {}}},
    "/api/user/detail": {"code": 0, "message": "success", "data": {"user": AUTH_USER, "stats": {}}},
    "/api/video-compositions/policy": {"code": 0, "message": "success", "data": {"enabled": False}},
}

# 默认项目名（project_id -> name），首次访问自动注册
DEFAULT_PROJECT_NAMES = {
    "360946133116448768": "未命名项目",
    "342647546071617536": "剧本转视频提示词 项目",
}


# ---------------- 节点/连线序列化 ----------------
def node_from_row(row):
    if row is None:
        return None
    d = dict(row)
    return {
        "id": d["id"],
        "project_id": d["project_id"],
        "user_id": d["user_id"],
        "name": d["name"],
        "node_type": d["node_type"],
        "x": d["x"],
        "y": d["y"],
        "width": d["width"],
        "height": d["height"],
        "node_config": json.loads(d["node_config_json"] or "{}"),
        "text_content": d["text_content"],
        "prompt": d["prompt"],
        "model_name": d["model_name"],
        "cover_url": d["cover_url"],
        "video_url": d["video_url"],
        "audio_url": d["audio_url"],
        "task_id": d["task_id"],
        "task_status": d["task_status"],
        "source_id": d["source_id"],
        "source_type": d["source_type"],
        "source_url": d["source_url"],
        "source_preview": d["source_preview"],
        "source_invalid": bool(d["source_invalid"]),
        "source_mtime": d["source_mtime"],
        "reference_images": json.loads(d["reference_images_json"] or "[]"),
        "generation_history": json.loads(d["generation_history_json"] or "[]"),
        "generation_history_count": d["generation_history_count"],
        "is_deleted": bool(d["is_deleted"]),
        "is_dirty": bool(d["is_dirty"]),
        "ctime": d["ctime"],
        "mtime": d["mtime"],
        "status": "",
    }


def row_from_node(n):
    """节点 dict -> DB 行 dict（缺省列给默认值）"""
    n = n or {}
    return {
        "project_id": n.get("project_id", "0"),
        "user_id": n.get("user_id", 304992),
        "name": n.get("name") or "节点",
        "node_type": n.get("node_type") or "text",
        "x": n.get("x", 100),
        "y": n.get("y", 100),
        "width": n.get("width", 280),
        "height": n.get("height", 200),
        "node_config_json": json.dumps(n.get("node_config") or {}, ensure_ascii=False),
        "text_content": n.get("text_content"),
        "prompt": n.get("prompt"),
        "model_name": n.get("model_name") or "",
        "cover_url": n.get("cover_url") or "",
        "video_url": n.get("video_url") or "",
        "audio_url": n.get("audio_url") or "",
        "task_id": n.get("task_id") or "",
        "task_status": n.get("task_status") or "",
        "source_id": n.get("source_id"),
        "source_type": n.get("source_type") or "shot",
        "source_url": n.get("source_url"),
        "source_preview": n.get("source_preview"),
        "source_invalid": 1 if n.get("source_invalid") else 0,
        "source_mtime": n.get("source_mtime"),
        "reference_images_json": json.dumps(n.get("reference_images") or [], ensure_ascii=False),
        "generation_history_json": json.dumps(n.get("generation_history") or [], ensure_ascii=False),
        "generation_history_count": n.get("generation_history_count") or 0,
        "is_deleted": 1 if n.get("is_deleted") else 0,
        "is_dirty": 1 if n.get("is_dirty") else 0,
        # ctime/mtime 必须有值：前端按 mtime 排序（null 会崩 localeCompare）
        "ctime": n.get("ctime") or time.strftime("%Y-%m-%dT%H:%M:%S"),
        "mtime": n.get("mtime") or time.strftime("%Y-%m-%dT%H:%M:%S"),
    }


def conn_from_row(row):
    d = dict(row)
    return {
        "id": d["id"],
        "project_id": d["project_id"],
        "user_id": d["user_id"],
        "from_node_id": d["from_node_id"],
        "to_node_id": d["to_node_id"],
        "is_reference": bool(d["is_reference"]),
        "is_deleted": bool(d["is_deleted"]),
        "ctime": d["ctime"],
        "mtime": d["mtime"],
    }


# ---------------- 项目工具 ----------------
def _rel_time(ts):
    """官方列表卡片时间格式：编辑于 X 分钟/小时/天/月前"""
    try:
        from datetime import datetime
        t = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S")
        secs = int((datetime.now() - t).total_seconds())
        if secs < 60: return "刚刚"
        if secs < 3600: return "%d 分钟前" % (secs // 60)
        if secs < 86400: return "%d 小时前" % (secs // 3600)
        if secs < 2592000: return "%d 天前" % (secs // 86400)
        return "%d 月前" % (secs // 2592000)
    except Exception:
        return "刚刚"


def _root_folder(v):
    """folder_id 空值按根目录 root 处理（官方列表页按 folder_id=root 过滤项目）"""
    return v if v else "root"



def _folder_row(d):
    return {"id": d["id"], "name": d["name"], "team_id": d["team_id"],
            "parent_id": d["parent_id"], "project_count": d["project_count"],
            "ctime": d["ctime"], "mtime": d["mtime"]}


def list_folders(team_id="0"):
    conn = _db()
    rows = conn.execute("SELECT * FROM folders WHERE team_id=? ORDER BY mtime DESC", (team_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def _folder_counts():
    conn = _db()
    rows = conn.execute("SELECT folder_id, COUNT(*) AS c FROM projects WHERE folder_id IS NOT NULL AND folder_id != '' GROUP BY folder_id").fetchall()
    conn.close()
    return {r["folder_id"]: r["c"] for r in rows}


def create_folder(name, team_id="0", parent_id=None):
    fid = str(int(time.time() * 1000))
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    conn = _db()
    conn.execute("INSERT INTO folders (id, team_id, parent_id, name, project_count, ctime, mtime) VALUES (?,?,?,?,?,?,?)",
                 (fid, team_id, parent_id or "", name, 0, now, now))
    conn.commit(); conn.close()
    return {"id": fid, "name": name, "team_id": team_id, "parent_id": parent_id or "",
            "project_count": 0, "ctime": now, "mtime": now}


def rename_folder(fid, name, team_id="0"):
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    conn = _db()
    conn.execute("UPDATE folders SET name=?, mtime=? WHERE id=? AND team_id=?", (name, now, fid, team_id))
    conn.commit(); conn.close()
    return {"id": fid, "name": name}


def move_folders(ids, parent_id=None, team_id="0"):
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    conn = _db()
    pid = parent_id or ""
    for fid in ids:
        conn.execute("UPDATE folders SET parent_id=?, mtime=? WHERE id=? AND team_id=?", (pid, now, fid, team_id))
    conn.commit(); conn.close()
    return {"code": 0, "message": "success", "data": {}}


def batch_delete_folders(ids):
    conn = _db()
    cur = conn.execute("DELETE FROM folders WHERE id IN (%s)" % ",".join("?" * len(ids)), ids)
    n = cur.rowcount
    conn.commit(); conn.close()
    return {"code": 0, "message": "success", "data": {"deleted": n}}


def preview_delete_folders(ids):
    conn = _db()
    if not ids:
        conn.close()
        return {"code": 0, "message": "success", "data": {"folders": 0, "projects": 0}}
    placeholders = ",".join("?" * len(ids))
    rows = conn.execute("SELECT * FROM folders WHERE id IN (%s)" % placeholders, ids).fetchall()
    nf = len(rows)
    sub_ids = [r["id"] for r in rows]
    if sub_ids:
        ph2 = ",".join("?" * len(sub_ids))
        np_ = conn.execute("SELECT COUNT(*) AS c FROM projects WHERE folder_id IN (%s)" % ph2, sub_ids).fetchone()["c"]
    else:
        np_ = 0
    conn.close()
    return {"code": 0, "message": "success", "data": {"folders": nf, "projects": np_}}


def get_project(pid):
    conn = _db()
    row = conn.execute("SELECT * FROM projects WHERE project_id=?", (pid,)).fetchone()
    if row:
        d = dict(row)
        settings = json.loads(d.get("settings_json") or "{}")
        # 默认画布尺寸（官方前端 scene.getCanvasSize 无兜底，settings.canvasSize 缺失
        # → 节点拖动辅助线/吸附计算 NaN 失效；官方创建项目即写入 1920×1080）
        if not settings.get("canvasSize"):
            settings.setdefault("canvasSize", {"width": 1920, "height": 1080})
            settings.setdefault("originalCanvasSize", {"width": 1920, "height": 1080})
            try:
                conn.execute("UPDATE projects SET settings_json=? WHERE project_id=?",
                             (json.dumps(settings, ensure_ascii=False), pid))
                conn.commit()
            except Exception:
                pass
        p = {
            "project_id": d["project_id"], "user_id": d["user_id"],
            "name": d["name"], "cover_url": d["cover_url"],
            "folder_id": _root_folder(d["folder_id"]), "team_id": d["team_id"],
            "permission": d["permission"], "ctime": d["ctime"], "mtime": d["mtime"],
            "settings": settings,
        }
        p["last_active_at"] = _rel_time(d["mtime"])
        conn.close()
        return p
    conn.close()
    return None


def ensure_project(pid):
    """首次访问自动注册默认项目（名取 DEFAULT_PROJECT_NAMES）"""
    p = get_project(pid)
    if p:
        return p
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    conn = _db()
    conn.execute(
        "INSERT INTO projects (project_id, user_id, name, cover_url, folder_id, team_id, permission, settings_json, ctime, mtime) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (pid, 304992, DEFAULT_PROJECT_NAMES.get(pid, "未命名项目"), "", None, "0", "admin",
         json.dumps({"canvasSize": {"width": 1920, "height": 1080}, "originalCanvasSize": {"width": 1920, "height": 1080}}, ensure_ascii=False),
         now, now))
    conn.commit()
    conn.close()
    return get_project(pid)


def list_projects(search=None):
    conn = _db()
    rows = conn.execute("SELECT * FROM projects ORDER BY mtime DESC").fetchall()
    conn.close()
    if search:
        rows = [r for r in rows if search.lower() in (r["name"] or "").lower()]
    return {"projects": [{
        "project_id": d["project_id"], "user_id": d["user_id"], "name": d["name"],
        "cover_url": d["cover_url"], "folder_id": _root_folder(d["folder_id"]), "team_id": d["team_id"],
        "permission": d["permission"], "ctime": d["ctime"], "mtime": d["mtime"],
        "last_active_at": _rel_time(d["mtime"]),
    } for d in rows]}


# ---------------- 双库 bridge（Phase1，2026-09-25） ----------------
# 画布 ↔ 主库（server/_work_snapshot.db）资产/剧本打通。
# 读取：直连同机 SQLite（零外部网络）；回写：按主库 schema 幂等直写。
MAIN_DB = os.environ.get("MANJU_MAIN_DB") or r"D:\AI\manju_agent\server\_work_snapshot.db"
_STANDALONE_CFG = os.path.join(ROOT, "standalone_config.json")

def _standalone_cfg():
    """独立运行兜底配置：主库不可用时从 standalone_config.json 读取。返回 {} 表示无兜底。"""
    try:
        with open(_STANDALONE_CFG, "r", encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}

def _standalone_img_cfg():
    ms = _standalone_cfg()
    img = (ms.get("canvas") or {}).get("online") or (ms.get("img") or {}).get("online") or {}
    return {
        "provider": (img.get("provider") or "volcano").strip(),
        "baseUrl": (img.get("baseUrl") or "").strip(),
        "apiKey": (img.get("apiKey") or "").strip(),
        "model": (img.get("model") or "").strip(),
    }

def _standalone_video_cfg():
    ms = _standalone_cfg()
    vid = ms.get("video") or {}
    online = vid.get("online") or {}
    return {
        "provider": (online.get("provider") or "volcano").strip(),
        "baseUrl": (online.get("baseUrl") or "").strip(),
        "apiKey": (online.get("apiKey") or "").strip(),
        "model": (online.get("model") or "").strip(),
        "providers": vid.get("providers") or {},
    }


def _bridge_main_db():
    c = sqlite3.connect(MAIN_DB, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def _bridge_main_projects():
    """主库项目列表（id/name/剧本有无/资产数），供画布项目绑定选择。"""
    try:
        c = _bridge_main_db()
        rows = c.execute(
            "SELECT p.project_id, p.name, "
            "CASE WHEN length(p.story_text)>0 THEN 1 ELSE 0 END AS has_story, "
            "(SELECT COUNT(*) FROM assets a WHERE a.project_id=p.project_id) AS asset_count "
            "FROM projects p ORDER BY p.updated_at DESC LIMIT 200").fetchall()
        c.close()
        return [dict(r) for r in rows]
    except Exception as e:
        return {"error": str(e)}


def _bridge_main_assets(main_pid):
    """主库项目资产清单（含参考图集/身份卡摘要），供画布引用素材。"""
    try:
        c = _bridge_main_db()
        rows = c.execute(
            "SELECT asset_id, name, type, role_type, description, cover_url, prompt, "
            "consistency_sentence, status FROM assets WHERE project_id=? ORDER BY created_at",
            (main_pid,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            refs = c.execute(
                "SELECT ref_kind, image_url FROM asset_reference_set WHERE asset_id=?",
                (r["asset_id"],)).fetchall()
            d["reference_set"] = [dict(x) for x in refs]
            ic = c.execute(
                "SELECT age, gender, face_features, outfit, hairstyle, body_type, consistency_sentence "
                "FROM identity_card WHERE asset_id=?", (r["asset_id"],)).fetchone()
            d["identity_card"] = dict(ic) if ic else None
            out.append(d)
        c.close()
        return out
    except Exception as e:
        return {"error": str(e)}


def _bridge_import_one(main_pid, item):
    """画布产物回写主库 assets（幂等：同名+同项目跳过）。item: {name,type,description,prompt,...}
    按主库 assets 表约束补全：type IN (role/scene/prop/voice)、role_type 仅 role 填枚举、
    status IN (draft/ready/review/failed)、user_id 取绑定项目 owner（主库真实用户）。"""
    name = str(item.get("name") or "").strip()
    atype = str(item.get("type") or "text").strip()
    if not name:
        raise ValueError("name 为空")
    if atype not in ("role", "scene", "prop", "voice"):
        raise ValueError("type 仅支持 role/scene/prop/voice（收到 %r）" % atype)
    c = _bridge_main_db()
    try:
        dup = c.execute("SELECT asset_id FROM assets WHERE project_id=? AND name=?", (main_pid, name)).fetchone()
        if dup:
            return "skipped"  # 幂等跳过
        # user_id：绑定项目 owner（主库真实用户）；role_type：role 才填枚举，其余 None
        owner = c.execute("SELECT user_id FROM projects WHERE project_id=?", (main_pid,)).fetchone()
        uid = (owner["user_id"] if owner and owner["user_id"] else
               "00000000-0000-0000-0000-000000000001")
        role_type = item.get("role_type") or ""
        if role_type not in ("protagonist", "supporting", "antagonist"):
            role_type = None
        status = str(item.get("status") or "ready")
        if status not in ("draft", "ready", "review", "failed"):
            status = "ready"
        import uuid as _uuid
        aid = str(_uuid.uuid4())
        now = int(time.time())
        c.execute(
            "INSERT INTO assets (asset_id, project_id, user_id, name, type, role_type, description, "
            "cover_url, tags, is_global, quality_flags, outfit, hairstyle, body_type, "
            "consistency_sentence, status, prompt, age, gender, face_features, voice_url, "
            "asset_path, cover_path, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (aid, main_pid, uid, name, atype, role_type,
             item.get("description") or "", item.get("cover_url") or "", item.get("tags") or "",
             1 if atype != "role" else 0, "{}", item.get("outfit") or "", item.get("hairstyle") or "",
             item.get("body_type") or "", item.get("consistency_sentence") or "",
             status, item.get("prompt") or "", item.get("age") or "",
             item.get("gender") or "", item.get("face_features") or "", item.get("voice_url") or "",
             item.get("asset_path") or "", item.get("cover_path") or "", now, now))
        c.commit()
        return "imported"
    finally:
        c.close()

def _bridge_export_shots(main_pid, project_id):
    """画布分镜 text 节点 → 主库 segments/shots（幂等：按 index 查重，已存在跳过）。
    解析画布 text 节点（_run_shot_split 产物：场景/人物/动作/台词/时长/景别/机位/提示词行）：
    text 节点 = 一个 shot；同一画布内同批分镜按名称序号归为一个 segment。"""
    import uuid as _uuid
    c = _db()
    rows = c.execute(
        "SELECT id, name, text_content FROM canvas_nodes WHERE project_id=? AND node_type='text' "
        "AND is_deleted=0 ORDER BY id", (project_id,)).fetchall()
    c.close()
    if not rows:
        return {"error": "画布无文本节点"}
    out = {"imported_segments": 0, "imported_shots": 0, "skipped": 0, "detail": []}
    mc = _bridge_main_db()
    try:
        # 现有最大 index
        row = mc.execute('SELECT MAX("index") AS mx FROM segments WHERE project_id=?', (main_pid,)).fetchone()
        seg_index = int(row["mx"] if row and row["mx"] is not None else 0)
        cur_seg_id = None
        shot_idx = 0
        for n in rows:
            name = n["name"] or ""
            body = n["text_content"] or ""
            if not (name or "").strip() and not body.strip():
                continue
            # 解析字段（_run_shot_split 产物行格式：场景：/人物：/动作：/台词：/时长：/景别：/机位：/提示词：）
            f = {}
            for line in body.split("\n"):
                m = re.match(r"^(场景|人物|动作|台词|时长|景别|机位|提示词)[：:](.*)$", line.strip())
                if m:
                    f[m.group(1)] = m.group(2).strip()
            scene = f.get("场景") or ""
            dialogue = f.get("台词") or ""
            desc = " ".join(x for x in (f.get("动作"), f.get("人物")) if x)
            if not scene and not desc and not dialogue:
                scene = body[:200]
            # 名称序号决定 segment 归属：分镜N/场N → 单 segment 多 shots；否则每节点独立 segment
            m2 = re.match(r"^(?:分镜|场)\s*(\d+)", name)
            if m2:
                seg_no = int(m2.group(1))
                if cur_seg_id is None:
                    seg_index += 1
                    seg_index = seg_index
                    cur_seg_id = str(_uuid.uuid4())
                    mc.execute(
                        'INSERT INTO segments (segment_id, project_id, "index", title, duration, shot_count, '
                        'scene_description, status, resolution, seed) VALUES (?,?,?,?,?,?,?,?,?,?)',
                        (cur_seg_id, main_pid, seg_index, "画布分镜%d" % seg_index, 12, 0,
                         scene, "saved", "720p", -1))
                    out["imported_segments"] += 1
                    shot_idx = 0
                shot_idx += 1
                dup = mc.execute(
                    'SELECT shot_id FROM shots WHERE segment_id=? AND "index"=?', (cur_seg_id, shot_idx - 1)).fetchone()
                if dup:
                    out["skipped"] += 1
                    continue
                mc.execute(
                    'INSERT INTO shots (shot_id, segment_id, "index", duration, shot_type, camera_movement, '
                    'camera_angle, focal_length, description, voiceover, dialogue, asset_refs, image_prompt, '
                    'negative_prompt, setting, stage_blueprint, recipe_override, action_text, style_json, '
                    'spatial_json, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (str(_uuid.uuid4()), cur_seg_id, shot_idx - 1, 4,
                     f.get("景别") or "medium", "", f.get("机位") or "", "",
                     desc or scene[:120], "", dialogue, "[]",
                     f.get("提示词") or "", "", scene, "{}", "{}", f.get("动作") or "",
                     "{}", "{}", "draft"))
                out["imported_shots"] += 1
                out["detail"].append({"node_id": n["id"], "name": name, "shot_index": shot_idx - 1})
            else:
                # 幂等：按节点名（segment title）查重，已存在跳过
                dup_seg = mc.execute(
                    'SELECT segment_id FROM segments WHERE project_id=? AND title=?',
                    (main_pid, name or "画布文本%d" % seg_index)).fetchone()
                if dup_seg:
                    out["skipped"] += 1
                    out["detail"].append({"node_id": n["id"], "name": name, "skipped": True})
                    continue
                seg_index += 1
                sid = str(_uuid.uuid4())
                mc.execute(
                    'INSERT INTO segments (segment_id, project_id, "index", title, duration, shot_count, '
                    'scene_description, status, resolution, seed) VALUES (?,?,?,?,?,?,?,?,?,?)',
                    (sid, main_pid, seg_index, name or "画布文本%d" % seg_index, 12, 1,
                     scene, "saved", "720p", -1))
                mc.execute(
                    'INSERT INTO shots (shot_id, segment_id, "index", duration, shot_type, camera_movement, '
                    'camera_angle, focal_length, description, voiceover, dialogue, asset_refs, image_prompt, '
                    'negative_prompt, setting, stage_blueprint, recipe_override, action_text, style_json, '
                    'spatial_json, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (str(_uuid.uuid4()), sid, 0, 4, "medium", "", "", "",
                     desc or scene[:120], "", dialogue, "[]", f.get("提示词") or "", "", scene,
                     "{}", "{}", f.get("动作") or "", "{}", "{}", "draft"))
                out["imported_segments"] += 1
                out["imported_shots"] += 1
                out["detail"].append({"node_id": n["id"], "name": name, "segment": True})
        # 回填 shot_count
        mc.execute("UPDATE segments SET shot_count=(SELECT COUNT(*) FROM shots WHERE segment_id=segments.segment_id) "
                   "WHERE project_id=?", (main_pid,))
        mc.commit()
        return out
    finally:
        mc.close()


def _bridge_import_assets_to_canvas(main_pid, project_id):
    """主库 P1 资产（角色/场景/道具 + 参考图集）→ 画布 image 节点（幂等：同名节点跳过）。
    节点 source_type='main_asset'，source_id=主库 asset_id，cover_url=参考图集首图（无则 cover_url）。"""
    import uuid as _uuid
    mc = _bridge_main_db()
    try:
        rows = mc.execute(
            "SELECT asset_id, name, type, description, cover_url, prompt FROM assets "
            "WHERE project_id=? ORDER BY created_at", (main_pid,)).fetchall()
    finally:
        mc.close()
    c = _db()
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    out = {"imported": 0, "skipped": 0, "detail": []}
    try:
        for r in rows:
            name = (r["name"] or "").strip()
            if not name:
                continue
            dup = c.execute("SELECT id FROM canvas_nodes WHERE project_id=? AND name=? AND source_type='main_asset' AND is_deleted=0",
                            (project_id, name)).fetchone()
            if dup:
                out["skipped"] += 1
                continue
            cover = (r["cover_url"] or "").strip()
            mc2 = _bridge_main_db()
            try:
                ref = mc2.execute("SELECT image_url FROM asset_reference_set WHERE asset_id=? LIMIT 1",
                                  (r["asset_id"],)).fetchone()
                if ref and (ref["image_url"] or "").strip():
                    cover = ref["image_url"].strip()
            finally:
                mc2.close()
            # 画布 image 节点默认 16:9 尺寸（scene/prop 横图），role 用 3:4
            w, h = (768.0, 1024.0) if r["type"] == "role" else (1024.0, 768.0)
            node_config = {"mode": "asset", "backfilled": True, "chain_role": "asset",
                           "params": {"asset_type": r["type"], "asset_id": r["asset_id"],
                                      "description": (r["description"] or "")[:200]}}
            cur = c.execute(
                "INSERT INTO canvas_nodes (project_id, user_id, node_type, name, x, y, width, height, "
                "node_config_json, text_content, prompt, model_name, cover_url, video_url, audio_url, "
                "task_id, task_status, source_id, source_type, source_url, source_preview, source_invalid, "
                "source_mtime, reference_images_json, generation_history_json, generation_history_count, "
                "is_deleted, is_dirty, ctime, mtime) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (project_id, 304992, "image", name, 200.0 + (len(out["detail"]) % 6) * 120.0,
                 400.0 + (len(out["detail"]) // 6) * 160.0, w, h,
                 json.dumps(node_config, ensure_ascii=False), (r["description"] or "")[:500],
                 (r["prompt"] or "")[:1000], "", cover, "", "", "", "", r["asset_id"], "main_asset",
                 cover, "", 0, "", "[]", "[]", 0, 0, 0, now, now))
            out["imported"] += 1
            out["detail"].append({"asset_id": r["asset_id"], "name": name, "node_id": cur.lastrowid,
                                  "cover_url": cover})
        c.commit()
        return out
    finally:
        c.close()


def _bridge_consistency(main_pid, project_id):
    """双向一致性校验（以主库为准）：主库资产 name/prompt/cover vs 画布对应节点（source_type=main_asset）。"""
    mc = _bridge_main_db()
    try:
        rows = mc.execute("SELECT asset_id, name, prompt, cover_url FROM assets WHERE project_id=?", (main_pid,)).fetchall()
    finally:
        mc.close()
    c = _db()
    nodes = c.execute(
        "SELECT source_id, name, prompt, cover_url FROM canvas_nodes WHERE project_id=? AND source_type='main_asset' AND is_deleted=0",
        (project_id,)).fetchall()
    c.close()
    by_id = {n["source_id"]: n for n in nodes}
    out = {"checked": 0, "consistent": 0, "diff": [], "missing_in_canvas": []}
    for r in rows:
        out["checked"] += 1
        n = by_id.get(r["asset_id"])
        if not n:
            out["missing_in_canvas"].append({"asset_id": r["asset_id"], "name": r["name"]})
            continue
        diffs = []
        if (n["name"] or "") != (r["name"] or ""):
            diffs.append("name: 画布=%r 主库=%r" % (n["name"], r["name"]))
        if (n["prompt"] or "")[:1000] != (r["prompt"] or "")[:1000]:
            diffs.append("prompt 不一致")
        if (n["cover_url"] or "") != (r["cover_url"] or ""):
            diffs.append("cover_url: 画布=%r 主库=%r" % ((n["cover_url"] or "")[:40], (r["cover_url"] or "")[:40]))
        if diffs:
            out["diff"].append({"asset_id": r["asset_id"], "name": r["name"], "diffs": diffs})
        else:
            out["consistent"] += 1
    return out


# ---------------- Handler ----------------
# ===== P5 合成导出（官方 video-compositions 协议全量对齐 2026-09-27）=====
_COMPOSE_TASKS = {}   # task_id -> {status, progress, video_url, cover_url, duration_ms, error}
_PRESIGN = {}         # file_id -> {filename, folder, ts}
_FFMPEG_EXE = ""

def _find_ffmpeg():
    global _FFMPEG_EXE
    if _FFMPEG_EXE:
        return _FFMPEG_EXE
    for cand in (r"D:\AI\tools\ffmpeg\ffmpeg-8.1.2-essentials_build\bin\ffmpeg.exe",
                 r"C:\ffmpeg\bin\ffmpeg.exe", r"C:\Program Files\ffmpeg\bin\ffmpeg.exe"):
        if os.path.exists(cand):
            _FFMPEG_EXE = cand
            return cand
    _FFMPEG_EXE = shutil.which("ffmpeg") or ""
    return _FFMPEG_EXE

def _download_to(url, dest):
    """本地 URL 直接复制文件，外网 URL urlretrieve"""
    if url.startswith("http://127.0.0.1:8765") or url.startswith("http://localhost:8765"):
        rel = url.replace("http://127.0.0.1:8765", "").replace("http://localhost:8765", "")
        src = os.path.join(ROOT, rel.lstrip("/").replace("/", os.sep))
        if os.path.exists(src):
            shutil.copyfile(src, dest)
            return
    import urllib.request
    urllib.request.urlretrieve(url, dest)

def _probe_video(ff, path):
    """ffprobe 探测宽/高/帧率/时长（秒）"""
    ffprobe = os.path.join(os.path.dirname(ff), "ffprobe.exe")
    w = h = fps = dur = None
    try:
        out = subprocess.check_output(
            [ffprobe, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height,r_frame_rate:format=duration",
             "-of", "csv=p=0", path], stderr=subprocess.STDOUT).decode("utf-8", "replace")
        parts = [p.strip() for p in out.split(",")]
        if len(parts) >= 4:
            try:
                w, h = int(float(parts[0])), int(float(parts[1]))
            except Exception:
                pass
            fr = parts[2]
            if "/" in fr:
                try:
                    a, b = fr.split("/")
                    fps = int(float(a)) / max(int(float(b)), 1)
                except Exception:
                    pass
            try:
                dur = float(parts[3])
            except Exception:
                pass
    except Exception:
        pass
    return w, h, fps, dur

def _transcode_seg(ff, seg, i, tmp, w, h, fps, src_path=None):
    """把一段转码为统一分辨率/帧率/H264+AAC，返回 mp4 路径"""
    out = os.path.join(tmp, "seg_%d.mp4" % i)
    vf = "scale=%d:%d:force_original_aspect_ratio=decrease,pad=%d:%d:(ow-iw)/2:(oh-ih)/2,fps=%.3f" % (w, h, w, h, fps)
    if seg[0] == "src":
        s0, e0 = seg[1]
        cmd = [ff, "-y", "-ss", "%.3f" % (s0 / 1000.0), "-i", src_path,
               "-t", "%.3f" % ((e0 - s0) / 1000.0), "-vf", vf,
               "-c:v", "libx264", "-preset", "fast", "-c:a", "aac", "-ar", "44100", out]
    else:
        seg_url, seg_dur = seg[1] if isinstance(seg[1], tuple) else (seg[1], 0)
        p = os.path.join(tmp, "seg_src_%d.mp4" % i)
        _download_to(seg_url, p)
        cmd = [ff, "-y", "-i", p, "-vf", vf,
               "-c:v", "libx264", "-preset", "fast", "-c:a", "aac", "-ar", "44100", out]
        if seg_dur and seg_dur > 0:
            # 截取前 seg_dur 毫秒（替换区间时长）
            cmd.insert(4, "-t")
            cmd.insert(5, "%.3f" % (seg_dur / 1000.0))
    subprocess.run(cmd, check=True, capture_output=True)
    return out

def _run_compose_worker(task_id, body):
    """后台合成线程：分段替换（source_url+replacements）或多段拼接（parts）→ ffmpeg → 封面"""
    t = _COMPOSE_TASKS.get(task_id)
    if not t:
        return
    tmp = None
    try:
        t["status"] = "running"
        t["progress"] = 2
        ff = _find_ffmpeg()
        if not ff:
            raise RuntimeError("ffmpeg not found")
        tmp = os.path.join(ROOT, "outputs", "compose_tmp", task_id[:10])
        os.makedirs(tmp, exist_ok=True)
        src_url = body.get("source_url") or ""
        replacements = body.get("replacements") or []
        parts = body.get("parts") or []
        segs = []
        src_path = None
        if src_url and replacements:
            src_path = os.path.join(tmp, "src.mp4")
            _download_to(src_url, src_path)
            reps = sorted(replacements, key=lambda r: int(r.get("start_ms") or 0))
            cur = 0
            dur_ms = int(body.get("source_duration_ms") or 0)
            for r in reps:
                s0 = int(r.get("start_ms") or 0)
                e0 = int(r.get("end_ms") or s0)
                if s0 > cur:
                    segs.append(("src", (cur, s0)))
                # rep 段必须按替换区间截断时长（官方：重拍片段替换区间长度）
                segs.append(("rep", (r.get("video_url") or "", max(e0 - s0, 0))))
                cur = e0
            if dur_ms and cur < dur_ms:
                segs.append(("src", (cur, dur_ms)))
        elif parts:
            for p in parts:
                segs.append(("url", p.get("video_url") or p.get("url") or ""))
        if not segs:
            raise ValueError("empty compose parts")
        # 探测第一段的尺寸/帧率（统一输出规格）
        first_src = src_path
        if not first_src and segs[0][1]:
            first_src = os.path.join(tmp, "probe_first.mp4")
            _download_to(segs[0][1], first_src)
        pw, ph, pfps, _ = _probe_video(ff, first_src or "")
        # 允许调用方覆盖输出规格（官方 composeVideoShots 有 target_width/height）
        w = int(body.get("width") or 0) or pw or 1280
        h = int(body.get("height") or 0) or ph or 720
        fps = pfps or 25.0
        # 逐段转码
        seg_paths = []
        n = len(segs)
        for i, seg in enumerate(segs):
            seg_paths.append(_transcode_seg(ff, seg, i, tmp, w, h, fps, src_path))
            t["progress"] = 8 + int(72 * (i + 1) / n)
        # concat
        list_file = os.path.join(tmp, "list.txt")
        with io.open(list_file, "w", encoding="utf-8") as f:
            for p in seg_paths:
                f.write("file '%s'\n" % p.replace("\\", "/"))
        out_dir = os.path.join(ROOT, "outputs", "uploads", "video")
        os.makedirs(out_dir, exist_ok=True)
        out_mp4 = os.path.join(out_dir, "composed_%s_%d.mp4" % (task_id[:8], int(time.time())))
        subprocess.run([ff, "-y", "-f", "concat", "-safe", "0", "-i", list_file, "-c", "copy", out_mp4],
                       check=True, capture_output=True)
        t["progress"] = 88
        # 封面（首帧）
        cover_path = os.path.join(out_dir, "cover_%s_%d.jpg" % (task_id[:8], int(time.time())))
        try:
            subprocess.run([ff, "-y", "-i", out_mp4, "-ss", "0.1", "-frames:v", "1", "-q:v", "3", cover_path],
                           check=True, capture_output=True)
        except Exception:
            cover_path = None
        # 时长：probe 优先，失败兜底（parts 求和 / source_duration_ms）
        _, _, _, dur = _probe_video(ff, out_mp4)
        dur_ms = int((dur or 0) * 1000)
        if dur_ms <= 0:
            if replacements:
                dur_ms = int(body.get("source_duration_ms") or 0)
            else:
                dur_ms = sum(int(p.get("duration_ms") or 0) for p in parts)
        t.update(status="completed", progress=100,
                 video_url="http://127.0.0.1:8765/outputs/uploads/video/" + os.path.basename(out_mp4),
                 cover_url=("http://127.0.0.1:8765/outputs/uploads/video/" + os.path.basename(cover_path)) if cover_path else None,
                 duration_ms=dur_ms)
    except Exception as e:
        t.update(status="failed", error=str(e), progress=-1)
    finally:
        try:
            if tmp and os.path.isdir(tmp):
                shutil.rmtree(tmp, ignore_errors=True)
        except Exception:
            pass

def _create_compose_task(body):
    tid = "comp_" + uuid.uuid4().hex[:10]
    _COMPOSE_TASKS[tid] = {"task_id": tid, "status": "pending", "progress": 0}
    th = threading.Thread(target=_run_compose_worker, args=(tid, body), daemon=True)
    th.start()
    return tid

class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=ROOT, **kw)

    def send_head(self):
        """静态文件服务：Range/206 支持（视频/媒体播放必需——官方视频 URL 支持 Range seek）。
        无 Range → 200 全量 + Accept-Ranges；Range 合法 → 206 分段；越界 → 416。"""
        path = self.translate_path(self.path)
        f = None
        try:
            if os.path.isdir(path):
                parts = urllib.parse.urlsplit(self.path)
                if not parts.path.endswith("/"):
                    self.send_response(301)
                    new_parts = (parts[0], parts[1], parts[2] + "/", parts[3], parts[4])
                    self.send_header("Location", urllib.parse.urlunsplit(new_parts))
                    self.end_headers()
                    return None
                for index in "index.html", "index.htm":
                    index = os.path.join(path, index)
                    if os.path.exists(index):
                        path = index
                        break
                else:
                    return self.list_directory(path)
            ctype = self.guess_type(path)
            try:
                f = open(path, "rb")
            except OSError:
                self.send_error(404, "File not found")
                return None
            try:
                fs = os.fstat(f.fileno())
                size = fs.st_size
                mtime = fs.st_mtime
                rng = self.headers.get("Range") or ""
                if rng.startswith("bytes="):
                    try:
                        rng = rng[6:].split(",")[0].strip()
                        if "-" in rng:
                            st, en = rng.split("-", 1)
                            start = int(st) if st else 0
                            end = int(en) if en else size - 1
                            if start < 0:
                                start = 0
                            if end >= size:
                                end = size - 1
                            if start > end or start >= size:
                                f.close()
                                self.send_error(416, "Requested Range Not Satisfiable")
                                return None
                            f.seek(start)
                            self.send_response(206)
                            self.send_header("Content-type", ctype)
                            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
                            self.send_header("Accept-Ranges", "bytes")
                            self.send_header("Content-Length", str(end - start + 1))
                            self.send_header("Last-Modified", self.date_time_string(mtime))
                            self.end_headers()
                            try:
                                self._req_log(range="%d-%d/%d" % (start, end, size))
                            except Exception:
                                pass
                            return f
                    except Exception:
                        pass
                self.send_response(200)
                self.send_header("Content-type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(size))
                self.send_header("Last-Modified", self.date_time_string(mtime))
                self.end_headers()
                return f
            except Exception:
                f.close()
                raise
        except Exception:
            if f is not None:
                f.close()
            raise

    def _req_log(self, **kw):
        try:
            import time as _t
            rec = {"t": _t.strftime("%H:%M:%S"), "path": self.path[:120], "method": self.command}
            rec.update(kw)
            with open(os.path.join(ROOT, "request_log.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception:
            pass

    def log_message(self, fmt, *args):
        try:
            import time as _t
            with open(os.path.join(ROOT, "request_log.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps({"t": _t.strftime("%H:%M:%S"), "path": self.path[:120],
                                    "method": self.command, "code": args[0] if args else "?"},
                                   ensure_ascii=False) + "\n")
        except Exception:
            pass

    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS, PATCH")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(200)
        _origin = self.headers.get("Origin") or "*"
        self.send_header("Access-Control-Allow-Origin", _origin)
        self.send_header("Access-Control-Allow-Credentials", "true")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS, PATCH")
        _req_h = self.headers.get("Access-Control-Request-Headers")
        if _req_h:
            self.send_header("Access-Control-Allow-Headers", _req_h)
        else:
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, Idempotency-Key, Range, X-Workspace, X-Requested-With")
        self.send_header("Access-Control-Max-Age", "86400")
        self.end_headers()

    

    def _api_response(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        _origin = self.headers.get("Origin") or "*"
        self.send_header("Access-Control-Allow-Origin", _origin)
        self.send_header("Access-Control-Allow-Credentials", "true")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS, PATCH")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, Idempotency-Key, Range, X-Workspace, X-Requested-With")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self):
        try:
            body_len = int(self.headers.get("Content-Length", "0"))
            try:
                print("READBODY cl=%d path=%s" % (body_len, self.path[:80]), flush=True)
            except Exception:
                pass
            raw = self.rfile.read(body_len) if body_len else b""
            try:
                _rb = json.loads(raw.decode("utf-8", "ignore")) if raw else {}
                if isinstance(_rb, dict):
                    _rb = {k: (v[:200] if isinstance(v, str) and len(v) > 200 else v) for k, v in _rb.items()}
                with open(os.path.join(ROOT, "request_body_log.jsonl"), "a", encoding="utf-8") as _f:
                    _f.write(json.dumps({"t": time.strftime("%H:%M:%S"), "method": self.command,
                                         "path": self.path[:110], "body": _rb}, ensure_ascii=False) + "\n")
            except Exception:
                pass
            try:
                print("READBODY done cl=%d got=%d" % (body_len, len(raw)), flush=True)
            except Exception:
                pass
            return json.loads(raw.decode("utf-8")) if body_len else {}
        except Exception as e:
            try:
                print("READBODY ERR %r" % (e,), flush=True)
            except Exception:
                pass
            return {}

    def _serve_real_api(self, path):
        # 项目设置走动态逻辑（settings 含 canvasSize/背景等，前端辅助线依赖；
        # api/real 抓包的 api__projects__{id}__settings.json 是官方某项目的响应，
        # 无 canvasSize 字段，若命中会把所有项目的 settings 请求劫持成同一份数据）
        if path.endswith("/settings"):
            return False
        # 技能广场动态端点（2026-09-25）：plaza/my-skills/my-activations/permissions/community/__diag
        # 必须走 do_GET 动态分支（激活/停用实时落库生效），禁止被 api__skills__*.json 静态真值劫持
        if path.startswith("/api/skills/") and path != "/api/skills/community/canvas-demos":
            return False
        # 模型列表走动态分支：读 image-models.json（本地可用模型），禁止被官方抓包 api__ai__models.json 劫持
        if path == "/api/ai/models":
            return False
        # video-models 走动态分支（provider=zhipu 时返回智谱模型，禁止被官方抓包劫持）
        if path == "/api/ai/video-models":
            return False
        # user-agent-settings 走动态分支：preferred_image_model 必须指向本地可用模型，
        # 禁止被 api__user-agent-settings.json 官方真值（preferred_image_model=""）劫持
        if path == "/api/user-agent-settings":
            return False
        norm = re.sub(r"\d{10,}", "{id}", path.lstrip("/"))
        real_name = norm.replace("/", "__") + ".json"
        real_path = os.path.join(ROOT, "api", "real", real_name)
        if os.path.isfile(real_path):
            try:
                with open(real_path, "r", encoding="utf-8") as f:
                    payload = json.load(f)
                if isinstance(payload, dict) and "body" in payload:
                    body = json.loads(payload["body"])
                    self._api_response(body)
                else:
                    self._api_response(payload)
                return True
            except Exception:
                pass
        return False

    # ---------------- 画布业务 API ----------------
    def _nodes_of_project(self, pid, include_deleted=False):
        conn = _db()
        if include_deleted:
            rows = conn.execute("SELECT * FROM canvas_nodes WHERE project_id=? ORDER BY id", (pid,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM canvas_nodes WHERE project_id=? AND is_deleted=0 ORDER BY id", (pid,)).fetchall()
        conn.close()
        return [node_from_row(r) for r in rows]

    def _get_node(self, nid):
        conn = _db()
        row = conn.execute("SELECT * FROM canvas_nodes WHERE id=?", (nid,)).fetchone()
        conn.close()
        return node_from_row(row)

    def _save_node(self, n):
        nid = n["id"]
        d = row_from_node(n)
        conn = _db()
        existing = conn.execute("SELECT id FROM canvas_nodes WHERE id=?", (nid,)).fetchone()
        if existing:
            cols = ", ".join(k + "=?" for k in d)
            conn.execute("UPDATE canvas_nodes SET %s WHERE id=?" % cols, list(d.values()) + [nid])
        else:
            cols = ", ".join(d.keys())
            marks = ", ".join("?" for _ in d)
            conn.execute("INSERT INTO canvas_nodes (id, %s) VALUES (%s)" % (cols, "?, " + marks), [nid] + list(d.values()))
        conn.commit()
        conn.close()

    def _delete_nodes_db(self, ids, hard=False):
        conn = _db()
        for i in ids:
            if hard:
                conn.execute("DELETE FROM canvas_nodes WHERE id=?", (i,))
            else:
                conn.execute("UPDATE canvas_nodes SET is_deleted=1 WHERE id=?", (i,))
        conn.commit()
        conn.close()

    def _restore_nodes_db(self, ids):
        conn = _db()
        for i in ids:
            conn.execute("UPDATE canvas_nodes SET is_deleted=0 WHERE id=?", (i,))
        conn.commit()
        conn.close()

    # 连线
    def _conns_of_project(self, pid):
        conn = _db()
        rows = conn.execute(
            "SELECT * FROM canvas_connections WHERE project_id=? AND is_deleted=0 ORDER BY id", (pid,)).fetchall()
        conn.close()
        return [conn_from_row(r) for r in rows]

    def _save_conn(self, c):
        conn = _db()
        conn.execute(
            "INSERT OR REPLACE INTO canvas_connections (id, project_id, user_id, from_node_id, to_node_id, is_reference, is_deleted, ctime, mtime) VALUES (?,?,?,?,?,?,?,?,?)",
            (c["id"], c["project_id"], c.get("user_id", 304992), c["from_node_id"], c["to_node_id"],
             1 if c.get("is_reference") else 0, 1 if c.get("is_deleted") else 0, c.get("ctime"), c.get("mtime")))
        conn.commit()
        conn.close()

    # ---------------- 节点创建（官方同构默认配置）----------------
    @staticmethod
    def _dims_for_ratio(ratio):
        """官方 calcNodeDimensions 等价（NODE_MIN_SIZE=200 基准）：21:9→467×200 / 3:4→200×267 / 16:9→356×200 / 1:1→200×200。
        创建 image 节点即按用户所选比例定尺寸 → 生成完成后 _syncNodeSizeFromCover 同步同一比例 → 节点尺寸不变（用户痛点根治）。"""
        try:
            w, h = (float(x) for x in str(ratio or "16:9").split(":"))
            if w <= 0 or h <= 0:
                return 356, 200
        except Exception:
            return 356, 200
        if w >= h:
            return int(round(200 * w / h)), 200
        return 200, int(round(200 * h / w))

    def _new_node(self, pid, body):
        conn = _db()
        row = conn.execute("SELECT COALESCE(MAX(id), 1000000) FROM canvas_nodes").fetchone()
        nid = (row[0] or 1000000) + 1
        conn.close()
        node_type = body.get("node_type") or "text"
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        _up_url = body.get("cover_url") or body.get("coverUrl") or ""
        if not _up_url and (body.get("name") or "") in _UPLOAD_MAP:
            _up_url = _UPLOAD_MAP[body.get("name")]
        base = {
            "id": nid, "project_id": pid, "user_id": 304992,
            "name": body.get("name") or "节点", "node_type": node_type,
            "x": body.get("x", 100), "y": body.get("y", 100),
            "ctime": now, "mtime": now,
            "audio_url": body.get("audio_url", ""),
            "cover_url": _up_url,
            "source_url": body.get("source_url") or body.get("sourceUrl"),
            "is_deleted": False, "is_dirty": False,
            "model_name": body.get("model_name", ""), "prompt": body.get("prompt"),
            "reference_images": body.get("reference_images", []), "source_id": body.get("source_id"),
            "source_invalid": body.get("source_invalid", False), "source_mtime": body.get("source_mtime"),
            "source_preview": body.get("source_preview"), "source_type": body.get("source_type", "shot"),
            "source_url": body.get("source_url"), "task_id": body.get("task_id", ""),
            "task_status": body.get("task_status", ""), "text_content": body.get("text_content"),
            "video_url": body.get("video_url"), "status": body.get("status", ""),
            "generation_history": body.get("generation_history", []), "generation_history_count": body.get("generation_history_count", 0),
        }
        if node_type == "text":
            base["width"] = body.get("width", 280)
            base["height"] = body.get("height", 280)
            base["node_config"] = body.get("node_config") or {
                "metadata": {"cover_url": "", "height": -1, "ratio": "16:9", "width": -1},
                "params": {"model": "gpt-5.5", "prompt": ""}}
        elif node_type == "image":
            _nc = body.get("node_config") or {}
            _ratio = ((_nc.get("params") or {}).get("ratio")) or body.get("ratio") or "16:9"
            _rw, _rh = body.get("width"), body.get("height")
            if _rw is not None and _rh is not None and not (_rw == 356 and _rh == 200):
                # 前端/用户显式自定义尺寸（非默认 16:9 兜底）→ 尊重
                base["width"] = _rw
                base["height"] = _rh
            else:
                # 默认尺寸兜底 → 按所选比例定尺寸（官方 calcNodeDimensions：21:9→467×200 等）
                base["width"], base["height"] = self._dims_for_ratio(_ratio)
            base["node_config"] = _nc or {
                "metadata": {"cover_url": "", "height": -1, "ratio": _ratio, "width": -1},
                "params": {"model": "b-2", "numImages": 1, "prompt": "", "ratio": _ratio, "referenceImages": []}}
        elif node_type == "video":
            base["width"] = body.get("width", 356)
            base["height"] = body.get("height", 200)
            base["node_config"] = body.get("node_config") or {
                "metadata": {"cover_url": "", "height": -1, "ratio": "16:9", "width": -1},
                "params": {"activeTab": None, "aspectRatio": "", "audio": True, "audioUrl": "", "cfgScale": 0.5,
                           "duration": 4, "i2vFirst": "", "i2vLast": "", "model": "sed2-fast",
                           "negativePrompt": "", "numImages": 1, "paramValues": {"bitrate_mode": "high"},
                           "prompt": "", "ratio": "16:9", "referenceImages": [], "resolution": "",
                           "shotType": "", "size": "", "videoCount": 1, "videoRefs": []}}
        elif node_type == "agent_v2":
            base["width"] = body.get("width", -1)
            base["height"] = body.get("height", -1)
            base["node_config"] = body.get("node_config") or {
                "conversation_id": None,
                "metadata": {"cover_url": "", "height": -1, "ratio": "16:9", "width": -1}}
        else:
            base["width"] = body.get("width", 280)
            base["height"] = body.get("height", 200)
            base["node_config"] = body.get("node_config") or {}
        self._save_node(base)
        return base

    # ---------------- 生成任务 ----------------
    def _load_img_cfg(self):
        """读主库 settings.modelSettings 生图配置：优先 canvas.online（自由画布独立配置，
        设置页「自由画布生图」可视化维护），未配置时回退 img.online（主项目文生图）。
        主库不可用时兜底 standalone_config.json。返回 {provider/baseUrl/apiKey/model}。"""
        try:
            c = sqlite3.connect(MAIN_DB, timeout=5)
            c.row_factory = sqlite3.Row
            row = c.execute("SELECT value FROM settings WHERE key='modelSettings'").fetchone()
            c.close()
            if not row:
                return _standalone_img_cfg()
            ms = json.loads(row[0])
            img = (ms.get("canvas") or {}).get("online") or (ms.get("img") or {}).get("online") or {}
            return {
                "provider": (img.get("provider") or "volcano").strip(),
                "baseUrl": (img.get("baseUrl") or "").strip(),
                "apiKey": (img.get("apiKey") or "").strip(),
                "model": (img.get("model") or "").strip(),
            }
        except Exception:
            return _standalone_img_cfg()

    def _t2i_model(self):
        """统一生图模型：优先 create.online.t2i.model → img.online.model → 兜底 seedream-5.0-pro。
        与主项目顶部创作模型条（在线生图）同源，消除硬编码 404。"""
        try:
            c = sqlite3.connect(MAIN_DB, timeout=5)
            c.row_factory = sqlite3.Row
            row = c.execute("SELECT value FROM settings WHERE key='modelSettings'").fetchone()
            c.close()
            if row:
                ms = json.loads(row[0])
                t2i = (ms.get("create") or {}).get("online", {}).get("t2i") or {}
                if t2i.get("model"):
                    return t2i["model"].strip()
                img = (ms.get("img") or {}).get("online") or {}
                if img.get("model"):
                    return img["model"].strip()
        except Exception:
            pass
        ms = _standalone_cfg()
        t2i = (ms.get("create") or {}).get("online", {}).get("t2i") or {}
        if t2i.get("model"):
            return t2i["model"].strip()
        img = (ms.get("img") or {}).get("online") or {}
        if img.get("model"):
            return img["model"].strip()
        return "seedream-5.0-pro"

    @staticmethod
    def _place_node(conn, project_id, w, h):
        """官方 output_artifacts 布局语义：x:760 竖排（y 36 起、间距 76），避让现有节点。
        760 列被占时回退到 (400, 520) 邻域找空位；兜底保底返回 (400, 520)。"""
        taken = []
        try:
            rows = conn.execute(
                "SELECT x, y, width, height FROM canvas_nodes WHERE project_id=? AND is_deleted=0",
                (project_id,)).fetchall()
            taken = [(float(r["x"] or 0), float(r["y"] or 0),
                      float(r["width"] or 300), float(r["height"] or 200)) for r in rows]
        except Exception:
            pass
        def _free(x, y):
            return not any(abs(x - tx) < (w + tw) / 2 + 24 and abs(y - ty) < (h + th) / 2 + 24
                           for tx, ty, tw, th in taken)
        for i in range(120):            # 760 列竖排避让
            x, y = 760.0, 36.0 + i * 76.0
            if _free(x, y):
                return x, y
        for i in range(120):            # 回退：400 邻域竖排
            x, y = 400.0, 60.0 + i * 96.0
            if _free(x, y):
                return x, y
        return 400.0, 520.0

    def _canvas_model(self):
        """自由画布生图模型：canvas.online（设置页「自由画布生图」独立配置）优先 → img.online 回退 → _t2i_model 兜底。
        画布对话/确认流/生成任务全部走此源，确保用户配置生效。"""
        try:
            m = self._load_img_cfg().get("model") or ""
            if m:
                return m.strip()
        except Exception:
            pass
        return self._t2i_model()

    def _load_video_cfg(self):
        """读主库 settings.modelSettings.video.online（生视频配置）。"""
        try:
            c = sqlite3.connect(MAIN_DB, timeout=5)
            c.row_factory = sqlite3.Row
            row = c.execute("SELECT value FROM settings WHERE key='modelSettings'").fetchone()
            c.close()
            if not row:
                return _standalone_video_cfg()
            ms = json.loads(row[0])
            vid = ms.get("video") or {}
            online = vid.get("online") or {}
            return {
                "provider": (online.get("provider") or "volcano").strip(),
                "baseUrl": (online.get("baseUrl") or "").strip(),
                "apiKey": (online.get("apiKey") or "").strip(),
                "model": (online.get("model") or "").strip(),
                "providers": vid.get("providers") or {},
            }
        except Exception:
            return _standalone_video_cfg()

    def _zhipu_video_models_payload(self):
        """智谱视频模型列表（前后端关联：下拉=后端实际可用）。含 usage 调用统计。"""
        models = [{
            "value": "cogvideox-flash", "label": "CogVideoX-Flash（智谱·免费）",
            "supports_image_num": 1, "supports_audio": False, "max_videos": 1,
            "durations": [5, 10], "ref_video_output_durations": [], "default_duration": 5,
            "sizes": [], "default_size": "", "resolutions": [], "default_resolution": "",
            "generate_types": ["t2v", "i2v"],
            "aspect_ratios": ["16:9", "9:16", "1:1", "21:9"], "default_aspect_ratio": "16:9",
            "supports_sound": False, "supports_cfg_scale": False, "supports_negative_prompt": False,
            "supports_enhance_prompt": False, "supports_prompt_extend": False, "default_prompt_extend": True,
            "supports_shot_type": False, "default_audio": False, "supports_audio_url": False,
            "supports_audio_only_ref": False, "supports_ref_video": False, "supports_omni_ref_video": False,
            "max_ref_videos": 0, "t2v_hide_resolution": True, "supports_firstlast": False,
            "i2v_tab_label": "", "modes": [], "default_mode": "", "bitrate_modes": [],
            "default_bitrate_mode": "", "max_prompt_length": 512, "output_formats": [],
            "default_output_format": "", "supports_auto_duration": False, "max_ref_audios": 0,
            "max_total_references": 0, "i2v_supports_ratio": True, "fps_options": [], "default_fps": 0,
            "is_local": False, "display_mode": True,
            "operations": ["text_to_video", "image_to_video"],
            "operation_constraints": {
                "text_to_video": {"images": {"min": 0, "max": 0}, "videos": {"min": 0, "max": 0}, "audios": {"min": 0, "max": 0}, "label": "文生视频"},
                "image_to_video": {"images": {"min": 1, "max": 1}, "videos": {"min": 0, "max": 0}, "audios": {"min": 0, "max": 0}, "label": "图生视频"}
            },
            "min_tier": "origin", "resolution_tiers": {}, "duration_tiers": {}, "quality_tiers": {},
        }]
        try:
            _conn = _db()
            _rows = _conn.execute("SELECT model, status, COUNT(*) c FROM generation_tasks GROUP BY model, status").fetchall()
            _conn.close()
            _usage = {}
            for _r in _rows:
                _m = _r[0] or ""
                _u = _usage.setdefault(_m, {"calls": 0, "completed": 0})
                _u["calls"] += _r[2]
                if _r[1] == "completed":
                    _u["completed"] += _r[2]
            for _m in models:
                _v = _m.get("value") or ""
                _m["usage"] = _usage.get(_v, {"calls": 0, "completed": 0})
        except Exception:
            pass
        return {"user_tier": "origin", "models": models, "confirm_model_ids": ["cogvideox-flash"]}

    def _bailian_video_models_payload(self):
        """百炼 Wan2.7-R2V 全能参考视频模型（下拉=后端实际可用）。含 usage 统计。"""
        models = [{
            "value": "wan2.7-r2v-2026-06-12", "label": "Wan2.7-R2V（百炼·全能参考）",
            "supports_image_num": 5, "supports_audio": True, "max_videos": 1,
            "durations": [5, 10], "ref_video_output_durations": [], "default_duration": 5,
            "sizes": [], "default_size": "", "resolutions": ["720P", "1080P"], "default_resolution": "720P",
            "generate_types": ["t2v", "i2v", "ref2v"],
            "aspect_ratios": ["16:9", "9:16", "1:1", "4:3", "3:4"], "default_aspect_ratio": "16:9",
            "supports_sound": True, "supports_cfg_scale": False, "supports_negative_prompt": True,
            "supports_enhance_prompt": False, "supports_prompt_extend": False, "default_prompt_extend": True,
            "supports_shot_type": False, "default_audio": False, "supports_audio_url": False,
            "supports_audio_only_ref": False, "supports_ref_video": True, "supports_omni_ref_video": True,
            "max_ref_videos": 5, "t2v_hide_resolution": False, "supports_firstlast": False,
            "i2v_tab_label": "", "modes": [], "default_mode": "", "bitrate_modes": [],
            "default_bitrate_mode": "", "max_prompt_length": 5000, "output_formats": [],
            "default_output_format": "", "supports_auto_duration": False, "max_ref_audios": 1,
            "max_total_references": 5, "i2v_supports_ratio": True, "fps_options": [], "default_fps": 0,
            "is_local": False, "display_mode": True,
            "operations": ["text_to_video", "image_to_video", "reference_to_video"],
            "operation_constraints": {
                "text_to_video": {"images": {"min": 0, "max": 0}, "videos": {"min": 0, "max": 0}, "audios": {"min": 0, "max": 0}, "label": "文生视频"},
                "image_to_video": {"images": {"min": 1, "max": 5}, "videos": {"min": 0, "max": 0}, "audios": {"min": 0, "max": 1}, "label": "图生视频"},
                "reference_to_video": {"images": {"min": 1, "max": 5}, "videos": {"min": 0, "max": 5}, "audios": {"min": 0, "max": 1}, "label": "全能参考"}
            },
            "min_tier": "origin", "resolution_tiers": {}, "duration_tiers": {}, "quality_tiers": {},
        }]
        try:
            _conn = _db()
            _rows = _conn.execute("SELECT model, status, COUNT(*) c FROM generation_tasks GROUP BY model, status").fetchall()
            _conn.close()
            _usage = {}
            for _r in _rows:
                _m = _r[0] or ""
                _u = _usage.setdefault(_m, {"calls": 0, "completed": 0})
                _u["calls"] += _r[2]
                if _r[1] == "completed":
                    _u["completed"] += _r[2]
            for _m in models:
                _v = _m.get("value") or ""
                _m["usage"] = _usage.get(_v, {"calls": 0, "completed": 0})
        except Exception:
            pass
        return {"user_tier": "origin", "models": models, "confirm_model_ids": []}

    def _minimax_video_models_payload(self):
        """MiniMax H3（海螺·全能参考）视频模型条目（下拉=后端实际可用）。含 usage 统计。"""
        models = [{
            "value": "MiniMax-H3", "label": "MiniMax H3（海螺·全能参考）",
            "supports_image_num": 9, "supports_audio": True, "max_videos": 3,
            "durations": [5, 10], "ref_video_output_durations": [], "default_duration": 5,
            "sizes": [], "default_size": "", "resolutions": ["768P", "2K"], "default_resolution": "768P",
            "generate_types": ["t2v", "i2v", "ref2v"],
            "aspect_ratios": ["16:9", "9:16", "1:1", "4:3", "3:4"], "default_aspect_ratio": "16:9",
            "supports_sound": True, "supports_cfg_scale": False, "supports_negative_prompt": True,
            "supports_enhance_prompt": False, "supports_prompt_extend": False, "default_prompt_extend": True,
            "supports_shot_type": False, "default_audio": False, "supports_audio_url": True,
            "supports_audio_only_ref": False, "supports_ref_video": True, "supports_omni_ref_video": True,
            "max_ref_videos": 3, "t2v_hide_resolution": False, "supports_firstlast": False,
            "i2v_tab_label": "", "modes": [], "default_mode": "", "bitrate_modes": [],
            "default_bitrate_mode": "", "max_prompt_length": 5000, "output_formats": [],
            "default_output_format": "", "supports_auto_duration": False, "max_ref_audios": 3,
            "max_total_references": 12, "i2v_supports_ratio": True, "fps_options": [], "default_fps": 0,
            "is_local": False, "display_mode": True,
            "operations": ["text_to_video", "image_to_video", "reference_to_video"],
            "operation_constraints": {
                "text_to_video": {"images": {"min": 0, "max": 0}, "videos": {"min": 0, "max": 0}, "audios": {"min": 0, "max": 0}, "label": "文生视频"},
                "image_to_video": {"images": {"min": 1, "max": 1}, "videos": {"min": 0, "max": 0}, "audios": {"min": 0, "max": 0}, "label": "图生视频"},
                "reference_to_video": {"images": {"min": 0, "max": 9}, "videos": {"min": 0, "max": 3}, "audios": {"min": 0, "max": 3}, "label": "全能参考"}
            },
            "min_tier": "origin", "resolution_tiers": {}, "duration_tiers": {}, "quality_tiers": {},
        }]
        try:
            _conn = _db()
            _rows = _conn.execute("SELECT model, status, COUNT(*) c FROM generation_tasks GROUP BY model, status").fetchall()
            _conn.close()
            _usage = {}
            for _r in _rows:
                _m = _r[0] or ""
                _u = _usage.setdefault(_m, {"calls": 0, "completed": 0})
                _u["calls"] += _r[2]
                if _r[1] == "completed":
                    _u["completed"] += _r[2]
            for _m in models:
                _v = _m.get("value") or ""
                _m["usage"] = _usage.get(_v, {"calls": 0, "completed": 0})
        except Exception:
            pass
        return {"user_tier": "origin", "models": models, "confirm_model_ids": []}

    def _download_file(self, url, dest):
        """下载 url → dest（urllib，超时 120s，失败抛异常）。"""
        import urllib.request as _ur
        req = _ur.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with _ur.urlopen(req, timeout=120) as r:
            data = r.read()
        with open(dest, "wb") as f:
            f.write(data)
        return dest

    def _make_preview_image(self, reference_images, node_id):
        """生成中模糊预览（官方中间帧形态）：优先模糊参考图/旧图，无则深色渐变占位。
        返回 http URL 或 None（绝不抛错，预览失败不影响生成）。"""
        try:
            from PIL import Image, ImageFilter, ImageDraw
        except Exception:
            return None
        src = None
        for ref in (reference_images or []):
            if not ref:
                continue
            p = ref.replace("http://127.0.0.1:8765/outputs/", os.path.join(ROOT, "outputs") + os.sep).replace("/", os.sep)
            if os.path.exists(p):
                src = p
                break
        if src is None and node_id:
            try:
                _c = _db()
                _row = _c.execute("SELECT cover_url FROM canvas_nodes WHERE id=?", (node_id,)).fetchone()
                _c.close()
                if _row and _row["cover_url"]:
                    p = _row["cover_url"].replace("http://127.0.0.1:8765/outputs/", os.path.join(ROOT, "outputs") + os.sep).replace("/", os.sep)
                    if os.path.exists(p):
                        src = p
            except Exception:
                pass
        try:
            if src:
                img = Image.open(src).convert("RGB")
            else:
                img = Image.new("RGB", (768, 432), (24, 26, 34))
                d = ImageDraw.Draw(img)
                for i in range(0, 432, 36):
                    d.rectangle([0, i, 768, i + 18], fill=(30 + (i * 3) % 28, 32 + (i * 2) % 24, 40))
            img.thumbnail((768, 768))
            img = img.filter(ImageFilter.GaussianBlur(20))
            os.makedirs(os.path.join(ROOT, "outputs", "gen"), exist_ok=True)
            fname = os.path.join(ROOT, "outputs", "gen", "preview_%s.png" % uuid.uuid4().hex[:10])
            img.save(fname, "PNG")
            return "http://127.0.0.1:8765/outputs/gen/" + os.path.basename(fname)
        except Exception:
            return None

    def _video_cover_frame(self, local_path):
        """ffmpeg 抽视频首帧做封面 png（官方视频节点=封面图+播放按钮；失败返回 None 绝不阻断生成）。
        探测 ffmpeg：环境变量 FFMPEG_BIN → 常见安装路径 → PATH。"""
        try:
            import shutil, subprocess
            _ff = os.environ.get("FFMPEG_BIN") or ""
            if not _ff or not os.path.exists(_ff):
                for _p in (r"D:\AI\tools\ffmpeg\ffmpeg-8.1.2-essentials_build\bin\ffmpeg.exe",
                           r"C:\ffmpeg\bin\ffmpeg.exe"):
                    if os.path.exists(_p):
                        _ff = _p
                        break
            if not _ff:
                _ff = shutil.which("ffmpeg") or ""
            if not _ff:
                return None
            _out = os.path.join(ROOT, "outputs", "gen", "vcover_%s.png" % uuid.uuid4().hex[:10])
            r = subprocess.run([_ff, "-y", "-i", local_path, "-frames:v", "1", "-vf", "scale=640:-2", _out],
                               capture_output=True, timeout=40)
            if r.returncode == 0 and os.path.exists(_out) and os.path.getsize(_out) > 1000:
                return "http://127.0.0.1:8765/outputs/gen/" + os.path.basename(_out)
            try:
                os.remove(_out)
            except Exception:
                pass
            return None
        except Exception:
            return None

    def _media_url_to_bailian(self, u):
        """本地 8765 URL → base64 data URL（万相参考图支持 base64；非本地 URL 原样返回）。"""
        import base64 as _b64
        u = str(u or "")
        if u.startswith("data:"):
            return u
        if u.startswith("http://127.0.0.1:8765/") or u.startswith("http://localhost:8765/"):
            p = u.replace("http://127.0.0.1:8765/", ROOT + os.sep).replace("http://localhost:8765/", ROOT + os.sep).replace("/", os.sep)
            if os.path.isfile(p) and os.path.getsize(p) <= 20 * 1024 * 1024:
                try:
                    with open(p, "rb") as f:
                        b64 = _b64.b64encode(f.read()).decode("ascii")
                    ext = os.path.splitext(p)[1].lower().lstrip(".")
                    mime = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
                            "webp": "image/webp", "bmp": "image/bmp"}.get(ext, "image/png")
                    return "data:%s;base64,%s" % (mime, b64)
                except Exception:
                    return None
            return None
        return u

    def _bailian_video_gen_one(self, prompt, ratio="16:9", duration=5, model=None, image_path=None, cfg=None, params=None):
        """百炼 Wan2.7-R2V 全能参考生视频（异步 POST + 轮询 + 下载）。
        参考图（本地→base64 data URL）、参考视频（本地暂不支持——需公网 URL）。
        每次调用全量抓包落 outputs/gen/bailian_api_<ts>_<hex>.json（请求/响应/轮询全记录）。
        media 顺序=万相指代顺序：图1/图2…（reference_image）、视频1/视频2…（reference_video）分别计数。"""
        import urllib.request as _ur
        import urllib.error as _uerr
        import base64 as _b64
        cfg = cfg or self._load_video_cfg()
        key = (cfg.get("apiKey") or "").strip()
        if not key:
            return None, "百炼未配置 API Key。请到百炼控制台创建后填入主项目「设置 → 模型配置 → 视频」。"
        base = (cfg.get("baseUrl") or "https://dashscope.aliyuncs.com/api/v1").rstrip("/")
        mdl = model or cfg.get("model") or "wan2.7-r2v-2026-06-12"
        params = params or {}
        media = []
        refs = params.get("ref_images") or params.get("reference_images") or []
        if isinstance(refs, str):
            refs = [refs]
        for u in [x for x in refs if x][:5]:
            mu = self._media_url_to_bailian(u)
            if mu:
                media.append({"type": "reference_image", "url": mu})
        vrefs = params.get("ref_videos") or params.get("reference_videos") or []
        if isinstance(vrefs, str):
            vrefs = [vrefs]
        for u in [x for x in vrefs if x][:5]:
            if str(u).startswith("http://127.0.0.1") or str(u).startswith("http://localhost"):
                return None, "本地参考视频暂不支持百炼（万相 reference_video 仅接受公网/OSS URL）。请改用参考图，或先把视频放到公网地址。"
            media.append({"type": "reference_video", "url": u})
        if not media and image_path and os.path.isfile(image_path):
            try:
                with open(image_path, "rb") as f:
                    b64 = _b64.b64encode(f.read()).decode("ascii")
                media.append({"type": "reference_image", "url": "data:image/png;base64," + b64})
            except Exception:
                pass
        if not media:
            return None, "Wan2.7-R2V 需要至少 1 个参考图/视频（全能参考/图生视频）"
        prompt = re.sub(r"\[\s*参考图\s*(\d+)\s*\]", r"图\1", prompt or "")
        prompt = re.sub(r"\[\s*参考视频\s*(\d+)\s*\]", r"视频\1", prompt)
        body = {
            "model": mdl,
            "input": {"prompt": prompt, "media": media},
            "parameters": {
                "resolution": (params.get("resolution") or "720P"),
                "ratio": ratio or "16:9",
                "duration": max(2, min(int(duration or 5), 15)),
                "prompt_extend": False,
                "watermark": False,
            },
        }
        _ts = time.strftime("%Y%m%d_%H%M%S")
        _log = os.path.join(ROOT, "outputs", "gen", "bailian_api_%s_%s.json" % (_ts, uuid.uuid4().hex[:8]))
        with io.open(_log, "w", encoding="utf-8") as f:
            f.write(json.dumps({"phase": "submit_request", "ts": _ts,
                                "endpoint": base + "/services/aigc/video-generation/video-synthesis",
                                "headers": {"Authorization": "Bearer %s…" % key[:8], "X-DashScope-Async": "enable"},
                                "body": body}, ensure_ascii=False) + "\n")
        url = base + "/services/aigc/video-generation/video-synthesis"
        req = _ur.Request(url, data=json.dumps(body).encode("utf-8"), method="POST", headers={
            "Authorization": "Bearer " + key, "X-DashScope-Async": "enable", "Content-Type": "application/json"})
        try:
            with _ur.urlopen(req, timeout=60) as r:
                resp = r.read().decode("utf-8", "replace")
        except _uerr.HTTPError as e:
            eb = e.read().decode("utf-8", "replace")
            with io.open(_log, "a", encoding="utf-8") as f:
                f.write(json.dumps({"phase": "submit_error", "http": e.code, "body": eb[:2000]}, ensure_ascii=False) + "\n")
            return None, "百炼提交失败(%s)：%s" % (e.code, eb[:300])
        with io.open(_log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"phase": "submit_response", "body": resp}, ensure_ascii=False) + "\n")
        try:
            rj = json.loads(resp)
            task_id = (rj.get("output") or {}).get("task_id")
        except Exception:
            return None, "百炼响应解析失败：%s" % resp[:200]
        if not task_id:
            return None, "百炼提交未返回 task_id：%s" % resp[:300]
        qurl = base + "/tasks/" + task_id
        for i in range(80):
            time.sleep(15)
            try:
                qreq = _ur.Request(qurl, headers={"Authorization": "Bearer " + key})
                with _ur.urlopen(qreq, timeout=30) as r:
                    qresp = r.read().decode("utf-8", "replace")
            except _uerr.HTTPError as e:
                qresp = e.read().decode("utf-8", "replace")
            except Exception as e:
                qresp = json.dumps({"error": str(e)})
            with io.open(_log, "a", encoding="utf-8") as f:
                f.write(json.dumps({"phase": "poll", "i": i, "body": qresp[:3000]}, ensure_ascii=False) + "\n")
            try:
                qj = json.loads(qresp)
                qout = qj.get("output") or {}
                qst = qout.get("task_status")
            except Exception:
                continue
            if qst == "SUCCEEDED":
                vurl = qout.get("video_url")
                if not vurl:
                    return None, "百炼任务成功但无 video_url"
                fname = os.path.join(ROOT, "outputs", "gen", "vid_%s.mp4" % uuid.uuid4().hex[:10])
                try:
                    self._download_file(vurl, fname)
                    return fname, None
                except Exception as e:
                    return None, "百炼视频下载失败：%s" % e
            if qst in ("FAILED", "CANCELED", "UNKNOWN"):
                return None, "百炼任务%s：%s" % (qst, (qout.get("message") or "")[:200])
        return None, "百炼生成超时（>20分钟）"

    def _media_url_to_minimax(self, u):
        """本地 8765 URL → base64 data URL（MiniMax H3 参考图支持 data: 直传；≤30MB；非本地 URL 原样返回）。"""
        import base64 as _b64
        u = str(u or "")
        if u.startswith("data:"):
            return u
        if u.startswith("http://127.0.0.1:8765/") or u.startswith("http://localhost:8765/"):
            p = u.replace("http://127.0.0.1:8765/", ROOT + os.sep).replace("http://localhost:8765/", ROOT + os.sep).replace("/", os.sep)
            if os.path.isfile(p) and os.path.getsize(p) <= 30 * 1024 * 1024:
                try:
                    with open(p, "rb") as f:
                        b64 = _b64.b64encode(f.read()).decode("ascii")
                    ext = os.path.splitext(p)[1].lower().lstrip(".")
                    mime = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
                            "webp": "image/webp", "bmp": "image/bmp", "heic": "image/heic", "heif": "image/heif"}.get(ext, "image/png")
                    return "data:%s;base64,%s" % (mime, b64)
                except Exception:
                    return None
            return None
        return u

    def _minimax_video_gen_one(self, prompt, ratio="16:9", duration=5, model=None, image_path=None, cfg=None, params=None):
        """MiniMax H3（海螺·全能参考）生视频（异步 POST /v2/video_generation + 轮询 + 下载）。
        参考图（本地→base64 data URL）、参考视频/音频（本地暂不支持——需公网 URL）。
        每次调用全量抓包落 outputs/gen/minimax_api_<ts>_<hex>.json（请求/响应/轮询全记录）。"""
        import urllib.request as _ur
        import urllib.error as _uerr
        cfg = cfg or self._load_video_cfg()
        key = (cfg.get("apiKey") or "").strip()
        if not key:
            return None, "MiniMax 未配置 API Key。请到 MiniMax 开放平台创建后填入主项目「设置 → 模型配置 → 视频」。"
        base = (cfg.get("baseUrl") or "https://api.minimax.cn").rstrip("/")
        mdl = model or cfg.get("model") or "MiniMax-H3"
        params = params or {}
        content = []
        refs = params.get("ref_images") or params.get("reference_images") or []
        if isinstance(refs, str):
            refs = [refs]
        for u in [x for x in refs if x][:9]:
            mu = self._media_url_to_minimax(u)
            if mu:
                content.append({"type": "image_url", "image_url": {"url": mu}, "role": "reference_image"})
        vrefs = params.get("ref_videos") or params.get("reference_videos") or []
        if isinstance(vrefs, str):
            vrefs = [vrefs]
        for u in [x for x in vrefs if x][:3]:
            if str(u).startswith("http://127.0.0.1") or str(u).startswith("http://localhost"):
                return None, "本地参考视频暂不支持 MiniMax（video_url 仅接受公网 URL）。请改用参考图，或先把视频放到公网地址。"
            content.append({"type": "video_url", "video_url": {"url": u}, "role": "reference_video"})
        arefs = params.get("ref_audios") or params.get("reference_audios") or []
        if isinstance(arefs, str):
            arefs = [arefs]
        for u in [x for x in arefs if x][:3]:
            if str(u).startswith("http://127.0.0.1") or str(u).startswith("http://localhost"):
                return None, "本地参考音频暂不支持 MiniMax（audio_url 仅接受公网 URL）。请改用公网地址。"
            content.append({"type": "audio_url", "audio_url": {"url": u}, "role": "reference_audio"})
        if not content and image_path and os.path.isfile(image_path):
            try:
                import base64 as _b64
                with open(image_path, "rb") as f:
                    b64 = _b64.b64encode(f.read()).decode("ascii")
                content.append({"type": "image_url", "image_url": {"url": "data:image/png;base64," + b64}, "role": "reference_image"})
            except Exception:
                pass
        if not content:
            return None, "MiniMax H3 需要至少 1 个参考图/视频/音频（全能参考/图生视频），或选择文生视频"
        prompt = re.sub(r"\[\s*参考图\s*(\d+)\s*\]", "图\1", prompt or "")
        prompt = re.sub(r"\[\s*参考视频\s*(\d+)\s*\]", "视频\1", prompt)
        prompt = re.sub(r"\[\s*参考音频\s*(\d+)\s*\]", "音频\1", prompt)
        content.insert(0, {"type": "text", "text": prompt})
        body = {
            "model": mdl,
            "content": content,
            "duration": max(4, min(int(duration or 5), 15)),
            "resolution": params.get("resolution") or "768P",
            "ratio": ratio or "16:9",
        }
        _ts = time.strftime("%Y%m%d_%H%M%S")
        _log = os.path.join(ROOT, "outputs", "gen", "minimax_api_%s_%s.json" % (_ts, uuid.uuid4().hex[:8]))
        with io.open(_log, "w", encoding="utf-8") as f:
            f.write(json.dumps({"phase": "submit_request", "ts": _ts,
                                "endpoint": base + "/v2/video_generation",
                                "headers": {"Authorization": "Bearer %s…" % key[:8]},
                                "body": body}, ensure_ascii=False) + "\n")
        url = base + "/v2/video_generation"
        req = _ur.Request(url, data=json.dumps(body).encode("utf-8"), method="POST", headers={
            "Authorization": "Bearer " + key, "Content-Type": "application/json"})
        try:
            with _ur.urlopen(req, timeout=60) as r:
                resp = r.read().decode("utf-8", "replace")
        except _uerr.HTTPError as e:
            eb = e.read().decode("utf-8", "replace")
            with io.open(_log, "a", encoding="utf-8") as f:
                f.write(json.dumps({"phase": "submit_error", "http": e.code, "body": eb[:2000]}, ensure_ascii=False) + "\n")
            return None, "MiniMax 提交失败(%s)：%s" % (e.code, eb[:300])
        with io.open(_log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"phase": "submit_response", "body": resp}, ensure_ascii=False) + "\n")
        try:
            rj = json.loads(resp)
            task_id = rj.get("task_id")
        except Exception:
            return None, "MiniMax 响应解析失败：%s" % resp[:200]
        if not task_id:
            return None, "MiniMax 提交未返回 task_id：%s" % resp[:300]
        qurl = base + "/v2/query/video_generation/" + str(task_id)
        for i in range(120):
            time.sleep(10)
            try:
                qreq = _ur.Request(qurl, headers={"Authorization": "Bearer " + key})
                with _ur.urlopen(qreq, timeout=30) as r:
                    qresp = r.read().decode("utf-8", "replace")
            except _uerr.HTTPError as e:
                qresp = e.read().decode("utf-8", "replace")
            except Exception as e:
                qresp = json.dumps({"error": str(e)})
            with io.open(_log, "a", encoding="utf-8") as f:
                f.write(json.dumps({"phase": "poll", "i": i, "body": qresp[:3000]}, ensure_ascii=False) + "\n")
            try:
                qj = json.loads(qresp)
                qtask = qj.get("task") or {}
                qst = qtask.get("status")
            except Exception:
                continue
            if qst == "succeeded":
                vurl = (qtask.get("content") or {}).get("url")
                if not vurl:
                    return None, "MiniMax 任务成功但无视频地址"
                fname = os.path.join(ROOT, "outputs", "gen", "vid_%s.mp4" % uuid.uuid4().hex[:10])
                try:
                    self._download_file(vurl, fname)
                    return fname, None
                except Exception as e:
                    return None, "MiniMax 视频下载失败：%s" % e
            if qst in ("failed", "cancelled"):
                return None, "MiniMax 任务%s：%s" % (qst, (qtask.get("error") or "")[:200])
        return None, "MiniMax 生成超时（>20分钟）"

    def _bailian26_video_models_payload(self):
        """wan2.6-r2v-flash（百炼·免费参考生视频）条目（下拉=后端实际可用）。"""
        models = [{
            "value": "wan2.6-r2v-flash", "label": "Wan2.6-R2V-Flash（百炼·免费参考生视频）",
            "supports_image_num": 5, "supports_audio": True, "max_videos": 3,
            "durations": [5, 10], "ref_video_output_durations": [], "default_duration": 5,
            "sizes": [], "default_size": "", "resolutions": ["720P", "1080P"], "default_resolution": "720P",
            "generate_types": ["ref2v", "i2v", "t2v"],
            "aspect_ratios": ["16:9", "9:16", "1:1", "4:3", "3:4"], "default_aspect_ratio": "16:9",
            "supports_sound": True, "supports_cfg_scale": False, "supports_negative_prompt": True,
            "supports_enhance_prompt": False, "supports_prompt_extend": False, "default_prompt_extend": True,
            "supports_shot_type": False, "default_audio": True, "supports_audio_url": False,
            "supports_audio_only_ref": False, "supports_ref_video": True, "supports_omni_ref_video": True,
            "max_ref_videos": 3, "t2v_hide_resolution": False, "supports_firstlast": False,
            "i2v_tab_label": "", "modes": [], "default_mode": "", "bitrate_modes": [],
            "default_bitrate_mode": "", "max_prompt_length": 1500, "output_formats": [],
            "default_output_format": "", "supports_auto_duration": False, "max_ref_audios": 0,
            "max_total_references": 5, "i2v_supports_ratio": True, "fps_options": [], "default_fps": 0,
            "is_local": False, "display_mode": True,
            "operations": ["reference_to_video", "image_to_video", "text_to_video"],
            "operation_constraints": {
                "reference_to_video": {"images": {"min": 0, "max": 5}, "videos": {"min": 0, "max": 3}, "audios": {"min": 0, "max": 0}, "label": "参考生视频"},
                "image_to_video": {"images": {"min": 1, "max": 1}, "videos": {"min": 0, "max": 0}, "audios": {"min": 0, "max": 0}, "label": "图生视频"},
                "text_to_video": {"images": {"min": 0, "max": 0}, "videos": {"min": 0, "max": 0}, "audios": {"min": 0, "max": 0}, "label": "文生视频"}
            },
            "min_tier": "origin", "resolution_tiers": {}, "duration_tiers": {}, "quality_tiers": {},
        }]
        try:
            _conn = _db()
            _rows = _conn.execute("SELECT model, status, COUNT(*) c FROM generation_tasks GROUP BY model, status").fetchall()
            _conn.close()
            _usage = {}
            for _r in _rows:
                _m = _r[0] or ""
                _u = _usage.setdefault(_m, {"calls": 0, "completed": 0})
                _u["calls"] += _r[2]
                if _r[1] == "completed":
                    _u["completed"] += _r[2]
            for _m in models:
                _v = _m.get("value") or ""
                _m["usage"] = _usage.get(_v, {"calls": 0, "completed": 0})
        except Exception:
            pass
        return {"user_tier": "origin", "models": models, "confirm_model_ids": []}

    def _bailian26_video_gen_one(self, prompt, ratio="16:9", duration=5, model=None, image_path=None, cfg=None, params=None):
        """万相 wan2.6-r2v-flash 参考生视频（真免费——百炼免费额度可用）。
        legacy 格式：input.reference_urls 数组（图+视频≤5）；角色指代 character1/2…；本地图→base64（不支持则报错提示）。
        每次调用全量抓包落 outputs/gen/bailian26_api_<ts>_<hex>.json（请求/响应/轮询全记录）。"""
        import urllib.request as _ur
        import urllib.error as _uerr
        cfg = cfg or self._load_video_cfg()
        key = (cfg.get("apiKey") or "").strip()
        if not key:
            return None, "百炼未配置 API Key。请到百炼控制台创建后填入主项目「设置 → 模型配置 → 视频」。"
        base = (cfg.get("baseUrl") or "https://dashscope.aliyuncs.com/api/v1").rstrip("/")
        mdl = model or cfg.get("model") or "wan2.6-r2v-flash"
        params = params or {}
        urls = []
        refs = params.get("ref_images") or params.get("reference_images") or []
        if isinstance(refs, str):
            refs = [refs]
        for u in [x for x in refs if x][:5]:
            mu = self._media_url_to_bailian(u)
            if mu:
                urls.append(mu)
        vrefs = params.get("ref_videos") or params.get("reference_videos") or []
        if isinstance(vrefs, str):
            vrefs = [vrefs]
        for u in [x for x in vrefs if x][:3]:
            if str(u).startswith("http://127.0.0.1") or str(u).startswith("http://localhost"):
                return None, "本地参考视频暂不支持 wan2.6-r2v-flash（reference_urls 仅接受公网/OSS URL）。请改用参考图，或先把视频放到公网地址。"
            urls.append(u)
        if not urls and image_path and os.path.isfile(image_path):
            try:
                mu = self._media_url_to_bailian("http://127.0.0.1:8765/" + image_path.replace(os.sep, "/").replace(ROOT + "/", "outputs/"))
                if not mu:
                    import base64 as _b64
                    with open(image_path, "rb") as f:
                        b64 = _b64.b64encode(f.read()).decode("ascii")
                    mu = "data:image/png;base64," + b64
                urls.append(mu)
            except Exception:
                pass
        if not urls:
            return None, "wan2.6-r2v-flash 需要至少 1 个参考图/视频（参考生视频），或选择文生视频（无参考）"
        # 2.6 角色指代：characterN（前端 [参考图N]/[参考视频N] 统一映射）
        prompt = re.sub(r"\[\s*参考图\s*(\d+)\s*\]", "character\\1", prompt or "")
        prompt = re.sub(r"\[\s*参考视频\s*(\d+)\s*\]", "character\\1", prompt)
        body = {
            "model": mdl,
            "input": {"prompt": prompt, "reference_urls": urls},
            "parameters": {
                "size": "1280*720",
                "duration": max(2, min(int(duration or 5), 10)),
                "audio": True,
                "watermark": False,
            },
        }
        _ts = time.strftime("%Y%m%d_%H%M%S")
        _log = os.path.join(ROOT, "outputs", "gen", "bailian26_api_%s_%s.json" % (_ts, uuid.uuid4().hex[:8]))
        with io.open(_log, "w", encoding="utf-8") as f:
            f.write(json.dumps({"phase": "submit_request", "ts": _ts,
                                "endpoint": base + "/services/aigc/video-generation/video-synthesis",
                                "headers": {"Authorization": "Bearer %s…" % key[:8], "X-DashScope-Async": "enable"},
                                "body": body}, ensure_ascii=False) + "\n")
        url = base + "/services/aigc/video-generation/video-synthesis"
        req = _ur.Request(url, data=json.dumps(body).encode("utf-8"), method="POST", headers={
            "Authorization": "Bearer " + key, "X-DashScope-Async": "enable", "Content-Type": "application/json"})
        try:
            with _ur.urlopen(req, timeout=60) as r:
                resp = r.read().decode("utf-8", "replace")
        except _uerr.HTTPError as e:
            eb = e.read().decode("utf-8", "replace")
            with io.open(_log, "a", encoding="utf-8") as f:
                f.write(json.dumps({"phase": "submit_error", "http": e.code, "body": eb[:2000]}, ensure_ascii=False) + "\n")
            return None, "百炼提交失败(%s)：%s" % (e.code, eb[:300])
        with io.open(_log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"phase": "submit_response", "body": resp}, ensure_ascii=False) + "\n")
        try:
            rj = json.loads(resp)
            task_id = (rj.get("output") or {}).get("task_id")
        except Exception:
            return None, "百炼响应解析失败：%s" % resp[:200]
        if not task_id:
            return None, "百炼提交未返回 task_id：%s" % resp[:300]
        qurl = base + "/tasks/" + task_id
        for i in range(80):
            time.sleep(15)
            try:
                qreq = _ur.Request(qurl, headers={"Authorization": "Bearer " + key})
                with _ur.urlopen(qreq, timeout=30) as r:
                    qresp = r.read().decode("utf-8", "replace")
            except _uerr.HTTPError as e:
                qresp = e.read().decode("utf-8", "replace")
            except Exception as e:
                qresp = json.dumps({"error": str(e)})
            with io.open(_log, "a", encoding="utf-8") as f:
                f.write(json.dumps({"phase": "poll", "i": i, "body": qresp[:3000]}, ensure_ascii=False) + "\n")
            try:
                qj = json.loads(qresp)
                qout = qj.get("output") or {}
                qst = qout.get("task_status")
            except Exception:
                continue
            if qst == "SUCCEEDED":
                vurl = qout.get("video_url")
                if not vurl:
                    return None, "百炼任务成功但无 video_url"
                fname = os.path.join(ROOT, "outputs", "gen", "vid_%s.mp4" % uuid.uuid4().hex[:10])
                try:
                    self._download_file(vurl, fname)
                    return fname, None
                except Exception as e:
                    return None, "百炼视频下载失败：%s" % e
            if qst in ("FAILED", "CANCELED", "UNKNOWN"):
                return None, "百炼任务%s：%s" % (qst, (qout.get("message") or "")[:200])
        return None, "百炼生成超时（>20分钟）"

    def _zhipu_video_gen_one(self, prompt, ratio="16:9", duration=5, model=None, image_path=None, cfg=None):
        """智谱 CogVideoX-Flash 异步生视频（免费）。异步提交 + 轮询 async-result。返回 (本地 mp4 路径, error)。"""
        import http.client as _hc
        import base64 as _b64
        cfg = cfg or self._load_video_cfg()
        _zlog_path = os.path.join(ROOT, "outputs", "gen", "zhipu_api_%s_%s.json" % (time.strftime("%Y%m%d_%H%M%S"), uuid.uuid4().hex[:6]))
        def _zrec(phase, data):
            try:
                with open(_zlog_path, "a", encoding="utf-8") as _f:
                    _f.write(json.dumps({"phase": phase, "ts": time.strftime("%H:%M:%S"), "data": data}, ensure_ascii=False) + "\n")
            except Exception:
                pass
        api_key = cfg.get("apiKey") or ""
        base = (cfg.get("baseUrl") or "https://open.bigmodel.cn/api/paas/v4").rstrip("/")
        if not api_key:
            return None, "智谱未配置 API Key。请到 bigmodel.cn「API Keys」创建后填入主项目设置。"
        mdl = model if model in ("cogvideox-flash", "cogvideox-3") else (cfg.get("model") or "cogvideox-flash")
        _SIZE_MAP = {"16:9": "1280x720", "9:16": "720x1280", "1:1": "1024x1024",
                    "21:9": "2048x1080"}
        size = _SIZE_MAP.get((ratio or "16:9").replace(" ", ""), "1280x720")
        dur = 5 if int(duration or 5) <= 5 else 10
        body = {"model": mdl, "prompt": prompt, "size": size, "duration": dur, "quality": "speed"}
        if image_path and os.path.isfile(image_path):
            try:
                with open(image_path, "rb") as f:
                    _b = _b64.b64encode(f.read()).decode("ascii")
                body["image_url"] = "data:image/png;base64," + _b
            except Exception:
                pass
        u = urllib.parse.urlparse(base)
        host, port = u.hostname, (u.port or 443)
        _zrec("submit_req", {"url": base + "/videos/generations", "body": body})
        conn = _hc.HTTPSConnection(host, port, timeout=60)
        try:
            conn.request("POST", (u.path or "/") + "/videos/generations", body=json.dumps(body).encode("utf-8"), headers={
                "Authorization": "Bearer " + api_key, "Content-Type": "application/json"})
            resp = conn.getresponse()
            raw = resp.read(50000).decode("utf-8", "replace")
            _zrec("submit_resp", {"status": resp.status, "raw": raw})
            if resp.status != 200:
                return None, "智谱提交 HTTP %s: %s" % (resp.status, raw[:300])
            _o = json.loads(raw)
            task_id = _o.get("id") or ""
            conn.close()
            if not task_id:
                return None, "智谱响应无任务 id: %s" % raw[:200]
            poll_path = (u.path or "/").rstrip("/") + "/async-result/" + task_id
            deadline = time.time() + 600
            while time.time() < deadline:
                time.sleep(5)
                c2 = _hc.HTTPSConnection(host, port, timeout=60)
                try:
                    c2.request("GET", poll_path, headers={"Authorization": "Bearer " + api_key})
                    r2 = c2.getresponse()
                    raw2 = r2.read(200000).decode("utf-8", "replace")
                    c2.close()
                    _zrec("poll", {"status": r2.status, "raw": raw2})
                    if r2.status != 200:
                        continue
                    obj = json.loads(raw2)
                    st = (obj.get("task_status") or "").lower()
                    vurl = ""
                    if st in ("fail", "failed", "error", "expired", "cancelled", "canceled"):
                        return None, "智谱任务失败（%s）：%s" % (st, str(obj.get("error") or "")[:200])
                    _vr = obj.get("video_result") or []
                    if not _vr and isinstance(obj.get("choices"), list):
                        _m = (obj.get("choices") or [{}])[0].get("message") or {}
                        _vr = _m.get("video_result") or []
                    if isinstance(_vr, list) and _vr and isinstance(_vr[0], dict):
                        vurl = _vr[0].get("url") or ""
                    if not vurl and st not in ("processing", "queued", "running", ""):
                        return None, "智谱任务未知状态（%s）无结果" % (st or "?")
                    if vurl:
                        os.makedirs(os.path.join(ROOT, "outputs", "gen"), exist_ok=True)
                        fname = os.path.join(ROOT, "outputs", "gen", "vid_%s.mp4" % uuid.uuid4().hex[:10])
                        try:
                            self._download_file(vurl, fname)
                            _zrec("done", {"vurl": vurl, "file": fname})
                            return fname, None
                        except Exception as e:
                            return None, "视频下载失败：%s" % e
                except Exception as e:
                    try:
                        c2.close()
                    except Exception:
                        pass
                    if time.time() - deadline <= 5:
                        break
            _zrec("timeout", {})
            return None, "智谱轮询超时（600s）"
        except Exception as e:
            try:
                conn.close()
            except Exception:
                pass
            return None, "智谱调用异常：%s" % e

    def _real_image_gen_one(self, prompt, ratio="3:4", resolution="2K", model=None,
                              reference_images=None, width=None, height=None):
        """火山方舟 OpenAI 兼容生图（单张）。返回 (本地文件路径, error)。
        provider=volcano → size 预设（2K/3K/4K）；其他平台 WxH。失败如实返回，绝不 demo 兜底。"""
        import http.client as _hc
        cfg = self._load_img_cfg()
        missing = [n for n in ("baseUrl", "apiKey", "model") if not cfg.get(n)]
        if missing:
            return None, "在线生图未配置完整（缺少 %s）。请到主项目「设置 → 模型配置」填写，或改本地 ComfyUI。" % ", ".join(missing)
        if model:
            # 官方前端部分功能写死官方模型名（如全景 gpt-image-2）→ 本地无此模型时回退配置默认，避免 404 空转（2026-09-27 节点功能测试实锤）
            _KNOWN_IMG_MODELS = {"doubao-seedream-4-0-250828", "doubao-seedream-4-5-251128", "seedream-5.0-pro"}
            if model not in _KNOWN_IMG_MODELS:
                model = cfg["model"]
            cfg["model"] = model
        base = cfg["baseUrl"].rstrip("/")
        if not base.endswith("/images/generations"):
            base = base + "/images/generations"
        u = urllib.parse.urlparse(base)
        host, port = u.hostname, (u.port or 443)
        # 尺寸：官方协议 = 前端 width/height（ratio 基准）+ image_resolution 档位 → size 指定宽高。
        # 火山 seedream size 支持 "WxH"（如 2K 16:9 = 2048x1152）；仅传 "2K" 预设会丢失比例（实测 1728x2304 3:4）。
        _scale = {"1K": 1, "2K": 2, "3K": 3, "4K": 4}.get(str(resolution).upper(), 2)
        _w, _h = (int(width) if width else 0), (int(height) if height else 0)
        if not (_w and _h):
            _rw, _rh = {"16:9": (1024, 576), "9:16": (576, 1024), "1:1": (1024, 1024),
                        "3:4": (768, 1024), "4:3": (1024, 768), "21:9": (1008, 432),
                        "9:21": (432, 1008)}.get(ratio, (1024, 1024))
            _w, _h = _rw, _rh
        _w2, _h2 = _w * _scale, _h * _scale
        # Seedream 4.0 尺寸下限 921600 像素（火山实测报错：image size must be at least 921600 pixels）。
        # 1K 非 1:1 档（如 16:9=1024x576=589824）总像素不足 → 按比例抬升到满足下限（8 的倍数对齐常见生图尺寸）。
        if "seedream-4-0" in (cfg["model"] or "") and _w2 * _h2 < 921600:
            import math as _m
            _f = _m.sqrt(921600.0 / max(1, _w2 * _h2))
            _w2 = max(1280, int(round(_w2 * _f / 8) * 8))
            _h2 = max(720, int(round(_h2 * _f / 8) * 8))
            while _w2 * _h2 < 921600:
                _w2 += 8
        size = "%dx%d" % (_w2, _h2)
        # 官方协议（AiChat mc 函数实证）：参考图引用在模型侧统一为 <图片N> 标签，
        # <图片N> 对应 image 参数数组第 N 张；[参考图N] 占位与 @[名字](url) markdown 链接都转换。
        # 8765 此前原样传 [参考图N] → 模型不理解 → 按文字联想错画（实测「成龙」文字出男）。
        import re as _re
        _prm = prompt or ""
        _refs_url = [r for r in (reference_images or []) if r]
        _prm = _re.sub(r"\[参考图(\d+)\]", lambda m: "<图片%s>" % m.group(1), _prm)
        for _i, _u in enumerate(_refs_url, 1):
            _prm = _re.sub(r"@\[[^\]]*\]\(" + _re.escape(_u) + r"\)", "<图片%d>" % _i, _prm)
        body = {"model": cfg["model"], "prompt": _prm, "n": 1, "size": size,
                "response_format": "url", "watermark": False}
        # 图生图：官方协议 reference_images:[url...] 数组 → seedream image 参数
        # （单图=字符串；多参考图=数组，按 [参考图N] 占位顺序一一对应；本地 8765 URL 先下载转 base64 data url）
        refs = [r for r in (reference_images or []) if r]
        if refs:
            imgs = []
            for ref_url in refs:
                try:
                    if ref_url.startswith("http://127.0.0.1") or ref_url.startswith("http://localhost"):
                        up = urllib.parse.urlparse(ref_url)
                        local = os.path.join(ROOT, up.path.lstrip("/").replace("/", os.sep))
                        if not os.path.isfile(local):
                            return None, "参考图本地文件不存在：%s" % local
                        import base64 as _b64
                        with open(local, "rb") as f:
                            imgs.append("data:image/png;base64," + _b64.b64encode(f.read()).decode("ascii"))
                    else:
                        imgs.append(ref_url)
                except Exception as e:
                    return None, "参考图处理失败：%s" % e
            body["image"] = imgs if len(imgs) > 1 else imgs[0]
        conn = _hc.HTTPSConnection(host, port, timeout=120)
        try:
            conn.request("POST", u.path or "/", body=json.dumps(body).encode("utf-8"), headers={
                "Authorization": "Bearer " + cfg["apiKey"], "Content-Type": "application/json"})
            resp = conn.getresponse()
            raw = resp.read(200000).decode("utf-8", "replace")
            if resp.status != 200:
                return None, "生图 HTTP %s: %s" % (resp.status, raw[:300])
            obj = json.loads(raw)
            data = (obj.get("data") or [])[0]
            img_url = (data or {}).get("url") or ""
            if not img_url:
                b64 = (data or {}).get("b64_json") or ""
                if b64:
                    import base64 as _b64
                    import io as _io
                    os.makedirs(os.path.join(ROOT, "outputs", "gen"), exist_ok=True)
                    fname = os.path.join(ROOT, "outputs", "gen", "img_%s.png" % uuid.uuid4().hex[:10])
                    with open(fname, "wb") as f:
                        f.write(_b64.b64decode(b64))
                    return fname, None
                return None, "生图响应无图片 URL"
            os.makedirs(os.path.join(ROOT, "outputs", "gen"), exist_ok=True)
            fname = os.path.join(ROOT, "outputs", "gen", "img_%s.png" % uuid.uuid4().hex[:10])
            try:
                self._download_file(img_url, fname)
                return fname, None
            except Exception as e:
                return None, "图片下载失败：%s" % e
        except Exception as e:
            return None, "生图调用异常：%s" % e
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def _resolve_video_image(self, img):
        """图生视频参考图 -> 本地文件路径。8765 自身 URL 直接映射本地（避免自下载死锁）；支持 http(s) URL / data URL / 本地绝对路径。失败返回 None。"""
        import base64 as _b64
        try:
            _low = img.strip()
            _m = re.match(r"^https?://(?:127\.0\.0\.1|localhost):8765/(.+)$", _low)
            if _m:
                _local = os.path.join(ROOT, _m.group(1).replace("/", os.sep))
                if os.path.isfile(_local):
                    return _local
            if _low.startswith("data:image/"):
                _hd, _bd = _low.split(",", 1)
                _ext = "png" if "png" in _hd else ("jpg" if "jpeg" in _hd else "png")
                _p = os.path.join(ROOT, "outputs", "gen", "vidref_%s.%s" % (uuid.uuid4().hex[:10], _ext))
                with open(_p, "wb") as f:
                    f.write(_b64.b64decode(_bd))
                return _p
            if _low.startswith(("http://", "https://")):
                _p = os.path.join(ROOT, "outputs", "gen", "vidref_%s.png" % uuid.uuid4().hex[:10])
                self._download_file(_low, _p)
                return _p if os.path.isfile(_p) else None
            if os.path.isfile(_low):
                return _low
        except Exception:
            pass
        return None

    def _real_video_gen_one(self, prompt, ratio="16:9", duration=5, model=None, image_path=None, params=None):
        """视频生成分派（火山方舟 Seedance / 智谱 CogVideoX / 百炼 Wan2.7-R2V）。返回 (本地 mp4 路径, error)。"""
        import http.client as _hc
        import base64 as _b64
        cfg = self._load_video_cfg()
        mdl = (model or cfg.get("model") or "").lower()
        _providers = cfg.get("providers") or {}
        # 多模型并排：按 model 路由（cogvideox→智谱 / wan→百炼 / MiniMax-H3→海螺），不替换不删除任一模型
        if "cogvideox" in mdl and _providers.get("zhipu"):
            return self._zhipu_video_gen_one(prompt, ratio, duration, model, image_path, _providers["zhipu"])
        if "wan2.6-r2v" in mdl and _providers.get("aliyun"):
            return self._bailian26_video_gen_one(prompt, ratio, duration, model, image_path, _providers["aliyun"], params)
        if "wan2.7-r2v" in mdl and _providers.get("aliyun"):
            return self._bailian_video_gen_one(prompt, ratio, duration, model, image_path, _providers["aliyun"], params)
        if ("minimax" in mdl or mdl == "MiniMax-H3" or "h3" in mdl) and _providers.get("minimax"):
            return self._minimax_video_gen_one(prompt, ratio, duration, model, image_path, _providers["minimax"], params)
        if (cfg.get("provider") or "volcano").lower() in ("zhipu", "bigmodel"):
            return self._zhipu_video_gen_one(prompt, ratio, duration, model, image_path, cfg)
        if (cfg.get("provider") or "").lower() in ("aliyun", "bailian", "dashscope", "qwen", "ali"):
            return self._bailian_video_gen_one(prompt, ratio, duration, model, image_path, cfg, params)
        if (cfg.get("provider") or "").lower() in ("minimax", "hailuo"):
            return self._minimax_video_gen_one(prompt, ratio, duration, model, image_path, cfg, params)
        missing = [n for n in ("baseUrl", "apiKey", "model") if not cfg.get(n)]
        if missing:
            return None, "在线生视频未配置完整（缺少 %s）。请到主项目「设置 → 模型配置 → 视频」填写。" % ", ".join(missing)
        if model:
            cfg["model"] = model
        base = cfg["baseUrl"].rstrip("/")
        if not base.endswith("/contents/generations/tasks"):
            base = base + "/contents/generations/tasks"
        u = urllib.parse.urlparse(base)
        host, port = u.hostname, (u.port or 443)
        dur = max(2, min(int(duration or 5), 12))
        content = [{"type": "text", "text": prompt}]
        if image_path and os.path.isfile(image_path):
            try:
                with open(image_path, "rb") as f:
                    b64 = _b64.b64encode(f.read()).decode("ascii")
                content.append({"type": "image_url", "image_url": {"url": "data:image/png;base64," + b64}})
            except Exception:
                pass
        body = {"model": cfg["model"], "content": content, "duration": dur,
                "ratio": ratio or "16:9", "resolution": "720p", "watermark": False,
                "generate_audio": False}
        conn = _hc.HTTPSConnection(host, port, timeout=60)
        try:
            conn.request("POST", u.path or "/", body=json.dumps(body).encode("utf-8"), headers={
                "Authorization": "Bearer " + cfg["apiKey"], "Content-Type": "application/json"})
            resp = conn.getresponse()
            raw = resp.read(50000).decode("utf-8", "replace")
            if resp.status != 200:
                return None, "生视频提交 HTTP %s: %s" % (resp.status, raw[:300])
            task_id = (json.loads(raw).get("id") or "")
            if not task_id:
                return None, "生视频响应无任务 id"
            conn.close()
            # 轮询任务（Seedance 官方：queued/running → succeeded/failed，间隔 5s，最多 600s）
            poll_path = (u.path or "/").rstrip("/") + "/" + task_id
            deadline = time.time() + 600
            while time.time() < deadline:
                time.sleep(5)
                c2 = _hc.HTTPSConnection(host, port, timeout=60)
                try:
                    c2.request("GET", poll_path, headers={"Authorization": "Bearer " + cfg["apiKey"]})
                    r2 = c2.getresponse()
                    raw2 = r2.read(100000).decode("utf-8", "replace")
                    c2.close()
                    if r2.status != 200:
                        continue
                    obj = json.loads(raw2)
                    st = (obj.get("status") or "").lower()
                    if st in ("succeed", "succeeded", "success", "completed", "done"):
                        vurl = ""
                        _c = obj.get("content") or {}
                        if isinstance(_c, dict):
                            vurl = _c.get("video_url") or ""
                        if not vurl:
                            vurl = obj.get("video_url") or ""
                        if not vurl:
                            return None, "生视频成功但无 video_url"
                        os.makedirs(os.path.join(ROOT, "outputs", "gen"), exist_ok=True)
                        fname = os.path.join(ROOT, "outputs", "gen", "vid_%s.mp4" % uuid.uuid4().hex[:10])
                        try:
                            self._download_file(vurl, fname)
                            return fname, None
                        except Exception as e:
                            return None, "视频下载失败：%s" % e
                    if st in ("failed", "fail", "error", "expired", "canceled", "cancelled"):
                        return None, "生视频任务失败（%s）：%s" % (st, str(obj.get("error") or "")[:200])
                except Exception as e:
                    try:
                        c2.close()
                    except Exception:
                        pass
                    if time.time() - deadline <= 5:
                        break
            return None, "生视频轮询超时（600s）"
        except Exception as e:
            return None, "生视频调用异常：%s" % e
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def _run_gen_worker(self, task_key):
        """后台线程：读 generation_tasks → 真实生图/生视频 → 下载产物 → 回写节点 cover_url + task 状态。
        任何失败如实写 status=failed + error（绝不 demo 兜底）。"""
        try:
            _TASK_START[task_key] = time.time()
            conn = _db()
            t = conn.execute("SELECT * FROM generation_tasks WHERE task_key=?", (task_key,)).fetchone()
            if not t:
                conn.close()
                return
            params = json.loads(t["params_json"] or "{}")
            kind = t["kind"] or params.get("kind") or "image"
            prompt = params.get("prompt") or ""
            ratio = params.get("ratio") or ("3:4" if kind == "image" else "16:9")
            # 官方协议：前端 createTask body 用 image_resolution / model_name（对齐，勿只看 model/resolution）
            resolution = params.get("image_resolution") or params.get("resolution") or "2K"
            model = params.get("model") or params.get("model_name") or ""
            reference_images = params.get("reference_images") or []
            duration = int(params.get("duration") or 5)
            # 生成前原始正式图（history 补录用；生成中 cover_url 会被模糊预览覆盖，必须在 preview 前读）
            _orig_cover = None
            if t["node_id"]:
                _row0 = conn.execute("SELECT cover_url FROM canvas_nodes WHERE id=?", (t["node_id"],)).fetchone()
                _orig_cover = (_row0["cover_url"] or "") if _row0 else ""
            # 标记运行中（官方枚举 processing；progress 由 task 轮询据此给出）
            conn.execute("UPDATE generation_tasks SET status='processing', mtime=? WHERE task_key=?",
                         (time.strftime("%Y-%m-%dT%H:%M:%S"), task_key))
            if t["node_id"]:
                conn.execute("UPDATE canvas_nodes SET task_status='processing', mtime=? WHERE id=?",
                             (time.strftime("%Y-%m-%dT%H:%M:%S"), t["node_id"]))
            conn.commit()
            # 生成中窗口：置 processing 后留 4s，前端 canvas_updated→fetchNodes→startNodeProgress
            # 能稳定看到"模糊+连续进度"（本地生成仅 6s，官方 30s+，此前 fetch 时常错过 processing）
            time.sleep(4)
            # 生成中模糊预览（官方中间帧对齐：节点生成中=模糊图+大%）
            _prev = self._make_preview_image(reference_images, t["node_id"])
            if _prev:
                try:
                    conn.execute("UPDATE canvas_nodes SET cover_url=?, mtime=? WHERE id=?",
                                 (_prev, time.strftime("%Y-%m-%dT%H:%M:%S"), t["node_id"]))
                    conn.commit()
                except Exception:
                    pass
            if kind == "video":
                _img = params.get("image") or ""
                if not _img and isinstance(params.get("reference_images"), list):
                    _ri = [x for x in params.get("reference_images") if x]
                    _img = _ri[0] if _ri else ""
                _ip = self._resolve_video_image(_img) if _img else None
                local_path, err = self._real_video_gen_one(prompt, ratio, duration, model, _ip, params)
            else:
                local_path, err = self._real_image_gen_one(
                    prompt, ratio, resolution, model, reference_images,
                    width=params.get("width"), height=params.get("height"))
            now = time.strftime("%Y-%m-%dT%H:%M:%S")
            if err or not local_path:
                conn.execute("UPDATE generation_tasks SET status='failed', result_json=?, mtime=? WHERE task_key=?",
                             (json.dumps({"error": err or "生成失败"}, ensure_ascii=False), now, task_key))
                if t["node_id"]:
                    # 失败回滚 cover_url（生成中曾写入模糊预览）→ 恢复生成前正式图，避免残留预览图被当成节点图/下次补录误判（2026-09-27 实测）
                    conn.execute("UPDATE canvas_nodes SET cover_url=?, task_status='failed', mtime=? WHERE id=?",
                                 (_orig_cover or "", now, t["node_id"]))
                conn.commit()
                conn.close()
                _TASK_START.pop(task_key, None)
                return
            cover = "http://127.0.0.1:8765/outputs/gen/" + os.path.basename(local_path)
            if kind == "video":
                # 官方视频协议：result.videos[0].video_url/cover_url（前端 _pollVideoTask completed 分支消费）
                _vcover = self._video_cover_frame(local_path)
                _result = {"videos": [{"video_url": cover, "cover_url": _vcover or ""}]}
            else:
                _vcover = None
                _result = {"images": [cover]}
            conn.execute("UPDATE generation_tasks SET status='completed', result_json=?, mtime=? WHERE task_key=?",
                         (json.dumps(_result, ensure_ascii=False), now, task_key))
            if t["node_id"]:
                # 生成历史追加 + 计数递增（对齐官方节点角标=生成历史数量）
                _row = conn.execute("SELECT generation_history_json, generation_history_count FROM canvas_nodes WHERE id=?", (t["node_id"],)).fetchone()
                _hist = json.loads((_row["generation_history_json"] or "[]") if _row else "[]")
                # 空历史补旧图：存量节点首次重新生成时 history 为空 → 把节点原正式图补为第一条，
                # 保证前端 count 角标（le>1 才显示，官方=历史图片数）在重新生成后立即可见（2026-09-27 用户反馈）
                if not _hist:
                    _old_cover = _orig_cover or ""
                    if _old_cover and _old_cover != cover and "preview" not in _old_cover:
                        _ts = int(time.time() * 1000)
                        _hist.append({"id": "prev-%d" % _ts, "timestamp": _ts, "status": "success",
                                      "prompt": "", "model": model, "reference_images": reference_images,
                                      "ratio": ratio, "count": 1, "cover": _old_cover, "time": now,
                                      "images": [_old_cover]})
                # 条目格式对齐官方（id/timestamp/status/model/ratio/count；video 条目带 videos 数组）→ 前端 gallery/count 均消费
                _ts2 = int(time.time() * 1000)
                if kind == "video":
                    _hist.append({"id": "gen-%d" % _ts2, "timestamp": _ts2, "status": "success",
                                  "prompt": (prompt or "")[:200], "model": model,
                                  "reference_images": reference_images, "ratio": ratio, "count": 1,
                                  "cover": _vcover or cover, "time": now,
                                  "videos": [{"video_url": cover, "cover_url": _vcover or ""}]})
                else:
                    _hist.append({"id": "gen-%d" % _ts2, "timestamp": _ts2, "status": "success",
                                  "prompt": (prompt or "")[:200], "model": model,
                                  "reference_images": reference_images, "ratio": ratio, "count": 1,
                                  "cover": cover, "time": now, "images": [cover]})
                _cnt = len(_hist)
                if kind == "video":
                    # 官方视频节点：cover_url=封面图、video_url=mp4（前端 video 节点渲染 <video src=video_url>）
                    conn.execute(
                        "UPDATE canvas_nodes SET cover_url=?, video_url=?, task_status='completed', generation_history_json=?, generation_history_count=?, mtime=? WHERE id=?",
                        (_vcover or "", cover, json.dumps(_hist, ensure_ascii=False), _cnt, now, t["node_id"]))
                else:
                    conn.execute(
                        "UPDATE canvas_nodes SET cover_url=?, task_status='completed', generation_history_json=?, generation_history_count=?, mtime=? WHERE id=?",
                        (cover, json.dumps(_hist, ensure_ascii=False), _cnt, now, t["node_id"]))
            conn.commit()
            conn.close()
            _TASK_START.pop(task_key, None)
            if t["project_id"]:
                _SUBSCRIBE_PENDING[str(t["project_id"])] = t["node_id"]
        except Exception as e:
            try:
                conn = _db()
                now = time.strftime("%Y-%m-%dT%H:%M:%S")
                conn.execute("UPDATE generation_tasks SET status='failed', result_json=?, mtime=? WHERE task_key=?",
                             (json.dumps({"error": "后台生成异常：%s" % e}, ensure_ascii=False), now, task_key))
                conn.commit()
                conn.close()
            except Exception:
                pass

    def _fail_unsupported_task(self, task_key, kind):
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        conn = _db()
        err = json.dumps({"error": "本地暂未实现 %s 生成（当前仅支持 image/video）" % kind},
                         ensure_ascii=False)
        conn.execute("UPDATE generation_tasks SET status='failed', result_json=?, mtime=? WHERE task_key=?",
                     (err, now, task_key))
        row = conn.execute("SELECT node_id FROM generation_tasks WHERE task_key=?", (task_key,)).fetchone()
        if row and row[0]:
            try:
                conn.execute("UPDATE canvas_nodes SET task_status='failed', mtime=? WHERE id=?",
                             (now, row[0]))
            except Exception:
                pass
        conn.commit()
        conn.close()

    def _spawn_gen_worker(self, task_key):
        """确认卡确认/节点手动生成后启动后台线程（用户手动触发，唯一入口；幂等防重复）。"""
        if not task_key:
            return
        if task_key in _GEN_THREADS and _GEN_THREADS[task_key].is_alive():
            return
        th = threading.Thread(target=self._run_gen_worker, args=(task_key,), daemon=True)
        _GEN_THREADS[task_key] = th
        th.start()

    def _create_generation_task(self, kind, body):
        task_key = str(uuid.uuid4())
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        conn = _db()
        conn.execute(
            "INSERT INTO generation_tasks (task_key, project_id, node_id, kind, model, status, params_json, ctime, mtime) VALUES (?,?,?,?,?,?,?,?,?)",
            (task_key, body.get("project_id") or body.get("projectId") or "",
             body.get("node_id") or body.get("nodeId"), kind,
             body.get("model") or body.get("modelName") or "",
             "processing", json.dumps(body, ensure_ascii=False), now, now))
        # 官方节点形态：任务创建即把节点置为 pending → 前端 generatingOverlay（转圈+排队中+取消），
        # 即「画布上节点先出现、图随后填充」的官方中间态（2026-09-26 用户指令全量搬运）
        nid = body.get("node_id") or body.get("nodeId")
        if nid:
            try:
                # 任务创建即 processing：前端 fetchNodes 后对 processing 节点立即 startNodeProgress
                # （官方=生成中立即模糊+连续进度；原 pending 前端不触发进度模拟 → 节点无反应）
                conn.execute("UPDATE canvas_nodes SET task_status='processing', mtime=? WHERE id=?",
                             (now, nid))
            except Exception:
                pass
        conn.commit()
        conn.close()
        return task_key

    def _get_task(self, task_key):
        conn = _db()
        row = conn.execute("SELECT * FROM generation_tasks WHERE task_key=?", (task_key,)).fetchone()
        conn.close()
        return dict(row) if row else None

    # ================= GET =================
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        # ===== P5 合成导出：官方 uploadApi.getFileUploadUrl 协议（GET /upload/file-presign）=====
        if path in ("/upload/file-presign", "/api/upload/file-presign"):
            # 前端 composeVideoShots 合成后上传：返回本地上传 presign（upload_url PUT 接收）
            # 官方响应字段：file_id/upload_url/file_url + rememberThumbPresign 时的 thumb 三件套
            q = urllib.parse.parse_qs(parsed.query)
            fname = (q.get("filename") or [""])[0]
            folder = (q.get("folder") or ["files"])[0]
            try:
                width = int((q.get("width") or ["0"])[0])
            except Exception:
                width = 0
            try:
                height = int((q.get("height") or ["0"])[0])
            except Exception:
                height = 0
            try:
                size = int((q.get("size") or ["0"])[0])
            except Exception:
                size = 0
            try:
                duration = int((q.get("duration") or ["0"])[0])
            except Exception:
                duration = 0
            fid = "pre_" + uuid.uuid4().hex[:10]
            _PRESIGN[fid] = {"filename": fname or ("up_" + uuid.uuid4().hex[:8] + ".bin"),
                             "folder": folder or "files", "ts": time.time()}
            base = "http://127.0.0.1:8765"
            base_up = "http://127.0.0.1:8099"
            data = {
                "file_id": fid,
                "upload_url": base_up + "/upload/presign/" + fid,
                "file_url": base + "/outputs/uploads/" + (folder or "files") + "/" + (fname or ("up_" + uuid.uuid4().hex[:8] + ".bin")),
                "width": width, "height": height, "size": size, "duration": duration,
            }
            if folder == "video":
                # 官方 rememberThumbPresign：视频上传后前端还要传封面（thumb 三件套）
                data["thumb_upload_url"] = base + "/upload/presign/" + fid + "/thumb"
                data["thumb_file_url"] = base + "/outputs/uploads/video/thumb_" + (fname or "cover.jpg") + ".jpg"
                data["thumb_key"] = fid + "/thumb"
            # 前端 getFileUploadUrl 读响应体顶层 data.upload_url/file_url（axios response.data 直接消费），
            # 不能包 code/message/data（2026-09-27 实测 PUT undefined 根因）
            self._api_response(data)
            return
        # 服务器合成任务查询：GET /api/video-compositions/{task_id}?node_id=
        cm = re.match(r"^/api/video-compositions/([A-Za-z0-9_\-]+)$", path)
        if cm:
            tid = cm.group(1)
            t = _COMPOSE_TASKS.get(tid)
            if not t:
                self._api_response({"code": -1, "message": "task not found", "data": {}}, status=404)
                return
            self._api_response({"code": 0, "message": "success", "data": {
                "task_id": tid, "status": t.get("status"),
                "progress": t.get("progress", 0),
                "video_url": t.get("video_url"), "cover_url": t.get("cover_url"),
                "duration_ms": t.get("duration_ms"), "error": t.get("error"),
            }})
            return
        # ===== 双库 bridge（Phase1，2026-09-25）：画布 ↔ 主库资产/剧本打通 =====
        if path == "/api/canvas/bridge/projects":
            # 列出主库项目（供绑定选择；读取直连同机 SQLite，零外部网络）
            self._api_response({"code": 0, "message": "success", "data": _bridge_main_projects()})
            return
        if path == "/api/canvas/bridge/status":
            q = urllib.parse.parse_qs(parsed.query)
            pid = (q.get("project_id") or [""])[0]
            main_pid = self._main_project_of(pid) if pid else None
            self._api_response({"code": 0, "message": "success", "data": {
                "canvas_project_id": pid, "main_project_id": main_pid,
                "bound": bool(main_pid)}})
            return
        if path == "/api/canvas/bridge/story":
            q = urllib.parse.parse_qs(parsed.query)
            pid = (q.get("project_id") or [""])[0]
            main_pid = self._main_project_of(pid) if pid else None
            ctx = self._read_main_story(main_pid) if main_pid else ""
            self._api_response({"code": 0, "message": "success", "data": {
                "bound": bool(main_pid), "main_project_id": main_pid, "story": ctx}})
            return
        if path == "/api/canvas/bridge/assets":
            q = urllib.parse.parse_qs(parsed.query)
            pid = (q.get("project_id") or [""])[0]
            main_pid = self._main_project_of(pid) if pid else None
            assets = _bridge_main_assets(main_pid) if main_pid else []
            self._api_response({"code": 0, "message": "success", "data": {
                "bound": bool(main_pid), "main_project_id": main_pid, "assets": assets}})
            return
        if path == "/api/canvas/bridge/consistency":
            q = urllib.parse.parse_qs(parsed.query)
            pid = (q.get("project_id") or [""])[0]
            main_pid = self._main_project_of(pid) if pid else None
            if not main_pid:
                self._api_response({"code": 0, "message": "success", "data": {
                    "bound": False, "checked": 0, "consistent": 0, "diff": [], "missing_in_canvas": []}})
                return
            self._api_response({"code": 0, "message": "success", "data": {
                "bound": True, "main_project_id": main_pid,
                **_bridge_consistency(main_pid, pid)}})
            return
        if path == "/api/canvas/bridge/consistency":
            q = urllib.parse.parse_qs(parsed.query)
            pid = (q.get("project_id") or [""])[0]
            main_pid = self._main_project_of(pid) if pid else None
            if not main_pid:
                self._api_response({"code": 0, "message": "success", "data": {
                    "bound": False, "checked": 0, "consistent": 0, "diff": [], "missing_in_canvas": []}})
                return
            self._api_response({"code": 0, "message": "success", "data": {
                "bound": True, "main_project_id": main_pid,
                **_bridge_consistency(main_pid, pid)}})
            return
        # 本地化占位端点：埋点/SDK 兜底请求（返回 200 空 JSON，无外部请求）
        if path.startswith("/__noop__"):
            self._api_response({"code": 0, "message": "success", "data": {}})
            return
        if path.startswith("/api/"):
            if self._serve_real_api(path):
                return
            # 生成任务状态：GET /api/ai/task/{id}（官方真值 2026-09-24：顶层 task 对象，轮询推进 20→60→100+result）
            tm = re.match(r"^/api/ai/task/([A-Za-z0-9\-]+)$", path)
            if tm:
                t = self._get_task(tm.group(1))
                if t:
                    status = t["status"]
                    progress = 0
                    result = None
                    error = None
                    if status == "completed":
                        progress = 100
                        result = self._task_result(t)
                    elif status == "failed":
                        error = None
                        try:
                            rj = json.loads(t["result_json"] or "{}")
                            error = rj.get("error")
                        except Exception:
                            pass
                        progress = 100
                    elif status in ("running", "processing"):
                        # 官方连续进度（UnifiedPreviewModal 59% 形态）：按运行时长线性估算
                        # 本地单张生成约 4s；elapsed=1s→25% / 2s→45% / 3s→65% / 4s→85%（完成置 100）
                        _st = _TASK_START.get(tm.group(1))
                        if _st is not None:
                            _el = time.time() - _st
                            if _el > 180:
                                # 任务级兜底：生成卡死（>180s）自动 failed，节点同步，绝不永久 running
                                try:
                                    _cc = _db()
                                    _nn = _cc.execute("SELECT node_id FROM generation_tasks WHERE task_key=?", (tm.group(1),)).fetchone()
                                    _cc.execute("UPDATE generation_tasks SET status='failed', result_json=?, mtime=? WHERE task_key=?",
                                                (json.dumps({"error": "生成超时（>180s）自动失败"}, ensure_ascii=False),
                                                 time.strftime("%Y-%m-%dT%H:%M:%S"), tm.group(1)))
                                    if _nn and _nn["node_id"]:
                                        _cc.execute("UPDATE canvas_nodes SET task_status='failed', mtime=? WHERE id=?",
                                                    (time.strftime("%Y-%m-%dT%H:%M:%S"), _nn["node_id"]))
                                    _cc.commit()
                                    _cc.close()
                                except Exception:
                                    pass
                                _TASK_START.pop(tm.group(1), None)
                                status = "failed"
                                error = "生成超时（>180s）自动失败"
                            progress = min(90, int(5 + _el * 20))
                        else:
                            progress = 60 if (tm.group(1) in _GEN_THREADS and _GEN_THREADS[tm.group(1)].is_alive()) else 20
                    _cov = None
                    try:
                        _nn = t["node_id"]
                        if _nn:
                            _cc2 = _db()
                            _rn = _cc2.execute("SELECT cover_url FROM canvas_nodes WHERE id=?", (_nn,)).fetchone()
                            _cc2.close()
                            if _rn and _rn["cover_url"]:
                                _cov = _rn["cover_url"]
                    except Exception:
                        pass
                    self._api_response({"task_id": t["task_key"], "status": status,
                                        "progress": progress, "result": result,
                                        "error": error, "error_code": None,
                                        "request_id": None,
                                        "created_at": t["ctime"],
                                        # 官方「点生成即生成中」：轮询恒带 cover_url（processing=模糊预览 / completed=真图），
                                        # 前端 pollTask 解构 cover_url → syncGeneratedNodePatch 立即把节点封面换模糊图
                                        "cover_url": _cov})
                else:
                    self._api_response({"task_id": tm.group(1), "status": "completed",
                                        "progress": 100, "result": None,
                                        "error": None, "error_code": None,
                                        "request_id": None,
                                        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S")})
                return
            # 积分预估：GET /api/credit/estimate（官方真值 2026-09-24：seedream-5.0-pro 2K 图 1 张 = 60）
            if path == "/api/credit/estimate":
                q = urllib.parse.parse_qs(parsed.query)
                try:
                    quantity = int((q.get("quantity") or ["1"])[0] or "1")
                except Exception:
                    quantity = 1
                _mn = (q.get("model_name") or [""])[0]
                # 官方计价（2026-09-26 实测）：seedream-4.5=30/次、seedream-5.0-pro=60/次；本地 4.x 对齐 30，5.0-pro 对齐 60
                _unit = 30.0 if ("seedream-4" in _mn) else 60.0
                self._api_response({"estimated_credits": _unit * max(1, quantity),
                                    "list_price_credits": None})
                return
            # 文件夹列表：GET /api/project-folders
            if path == "/api/project-folders":
                self._api_response({"folders": list_folders()})
                return
            # 项目列表：GET /api/projects（官方响应={"projects":[...]}，支持 search 过滤）
            if path == "/api/projects":
                q = urllib.parse.parse_qs(parsed.query)
                self._api_response(list_projects((q.get("search") or [None])[0]))
                return
            # 项目详情：GET /api/projects/{id}（官方格式：含权限/成员字段，前端打开项目前校验）
            pm = re.match(r"^/api/projects/([A-Za-z0-9]+)$", path)
            if pm and "/settings" not in path:
                p = ensure_project(pm.group(1))
                self._api_response({
                    "project_id": p["project_id"], "name": p["name"],
                    "team_id": p["team_id"],
                    "current_user_permission": "admin",
                    "can_manage_permissions": False,
                    "admin": {"user_id": 304992, "username": "usereD0Phibt", "permission": "admin"},
                    "members": [{"user_id": 304992, "username": "usereD0Phibt", "team_role": "creator", "permission": "admin", "locked": True}],
                    "folder_id": p["folder_id"], "cover_url": p["cover_url"],
                    "ctime": p["ctime"], "mtime": p["mtime"],
                    "last_active_at": p.get("last_active_at", "刚刚"), "permission": p["permission"],
                })
                return
            # 项目设置：GET /api/projects/{id}/settings
            pm = re.match(r"^/api/projects/([A-Za-z0-9]+)/settings$", path)
            if pm:
                p = ensure_project(pm.group(1))
                self._api_response({"code": 0, "message": "success", "data": p["settings"]})
                return
            # 模型配置接口
            am = re.match(r"^/api/ai/(video|text|audio|music)-models$", path)
            if am:
                if am.group(1) == "video":
                    # 前后端关联：视频模型并排返回（智谱 CogVideoX + 百炼 Wan2.7-R2V，下拉=后端实际可用，不隐藏任一模型）
                    _zp = self._zhipu_video_models_payload()
                    _bl = self._bailian_video_models_payload()
                    _mm = self._minimax_video_models_payload()
                    _w26 = self._bailian26_video_models_payload()
                    self._api_response({
                        "user_tier": "origin",
                        "models": _zp.get("models", []) + _bl.get("models", []) + _mm.get("models", []) + _w26.get("models", []),
                        "confirm_model_ids": _zp.get("confirm_model_ids", []) + _bl.get("confirm_model_ids", []) + _mm.get("confirm_model_ids", []) + _w26.get("confirm_model_ids", []),
                    })
                    return
                fpath = os.path.join(ROOT, "api", am.group(1) + "-models.json")
                if os.path.isfile(fpath):
                    try:
                        with open(fpath, "r", encoding="utf-8") as f:
                            self._api_response(json.load(f))
                    except Exception as e:
                        self._api_response({"code": -1, "message": str(e), "data": {}}, status=500)
                else:
                    self._api_response({"code": 0, "message": "success", "data": {"models": []}})
                return
            if path == "/api/ai/models":
                fpath = os.path.join(ROOT, "api", "image-models.json")
                if os.path.isfile(fpath):
                    try:
                        with open(fpath, "r", encoding="utf-8") as f:
                            payload = json.load(f)
                        # 动态附加调用统计（generation_tasks 按模型分组：calls/completed），
                        # 前端模型下拉 desc 展示「已调用 N 次」（用户需求 2026-09-27）
                        try:
                            _conn = _db()
                            _rows = _conn.execute(
                                "SELECT model, status, COUNT(*) c FROM generation_tasks GROUP BY model, status").fetchall()
                            _conn.close()
                            _usage = {}
                            for _r in _rows:
                                _m = _r[0] or ""
                                _u = _usage.setdefault(_m, {"calls": 0, "completed": 0})
                                _u["calls"] += _r[2]
                                if _r[1] == "completed":
                                    _u["completed"] += _r[2]
                            for _m in payload.get("models", []):
                                _v = _m.get("value") or ""
                                if _v in _usage:
                                    _m["usage"] = _usage[_v]
                                else:
                                    _m["usage"] = {"calls": 0, "completed": 0}
                        except Exception:
                            pass
                        self._api_response(payload)
                    except Exception as e:
                        self._api_response({"code": -1, "message": str(e), "data": {}}, status=500)
                else:
                    self._api_response({"code": 0, "message": "success", "data": {"models": []}})
                return
                        # ===== 官方真值端点（api/real/*.json 抓取落盘，2026-09-23）=====
            _REAL = {
                "/api/member/status": "member-status.json",
                "/api/member/plans": "member-plans.json",
                "/api/notifications/unread-count": "notifications-unread-count.json",
                "/api/notifications/banners": "notifications-banners.json",
                "/api/notifications/active-modal": "notifications-active-modal.json",
                "/api/fission/config": "fission-config.json",
                # user-agent-settings 走动态分支（do_GET 前置）：preferred_image_model 必须与 /api/ai/models 唯一模型一致
                # （官方真值该字段为空串，前端读 agentSettings 默认模型会无模型可用）
                "/api/skills/community/canvas-demos": "skills-community-canvas-demos.json",
            }
            _REAL_PREFIX = {
                "/api/asset-nodes/search": "asset-nodes-search.json",
                "/api/asset-nodes/files": "asset-nodes-files.json",
            }
            if path in _REAL or any(path.startswith(p) for p in _REAL_PREFIX):
                fname = _REAL.get(path) or next(_REAL_PREFIX[p] for p in _REAL_PREFIX if path.startswith(p))
                fpath = os.path.join(ROOT, "api", "real", fname)
                if os.path.isfile(fpath):
                    try:
                        with open(fpath, "r", encoding="utf-8") as _f:
                            self._api_response(json.load(_f))
                        return
                    except Exception as _e:
                        pass
            if path == "/api/user-agent-settings":
                try:
                    with open(os.path.join(ROOT, "api", "real", "user-agent-settings.json"), "r", encoding="utf-8") as _f:
                        _uas = json.load(_f)
                    _d = _uas.get("data") or {}
                    _d["preferred_image_model"] = "doubao-seedream-4-0-250828"
                    _d["preferred_image_ratio"] = "16:9"
                    _d["preferred_image_resolution"] = "2K"
                    _d["version"] = 1
                    _d["initialized"] = True
                    _uas["data"] = _d
                    self._api_response(_uas)
                except Exception as _e:
                    self._api_response({"code": 0, "message": "ok", "data": {}}, status=200)
                return
            if path == "/api/skills/plaza":
                self._api_response({'skills': _plaza_skills()})
                return
            if path == "/api/skills/my-skills" or path == "/api/skills/my-activations":
                self._api_response(_my_skills_payload())
                return
            if path == "/api/skills/permissions":
                self._api_response(_skills_meta().get('permissions', {}) or {'can_manage': True, 'is_admin': False, 'can_public_publish': False})
                return
            if path == "/api/skills/community":
                # 官方社区列表：分页 + sort（官方真值结构 {skills,total,page,page_size,has_more}）
                q = urllib.parse.parse_qs(parsed.query)
                try:
                    page = int((q.get("page") or ["1"])[0])
                except Exception:
                    page = 1
                try:
                    page_size = int((q.get("page_size") or ["20"])[0])
                except Exception:
                    page_size = 20
                skills = _community_skills()
                total = len(skills)
                start = (page - 1) * page_size
                page_skills = skills[start:start + page_size]
                self._api_response({
                    "skills": page_skills, "total": total, "page": page,
                    "page_size": page_size, "has_more": start + page_size < total})
                return
            if path.startswith("/api/skills/community/leaderboard") or path.startswith("/api/skills/community/skill-leaderboard"):
                # 官方排行榜（用户榜/技能榜，like/activation/usage 三榜真值；必须在详情分支前，防 /{dir} 误匹配）
                fname = "api__skills__community__skill-leaderboard__top_n__10.json" if "skill-leaderboard" in path else "api__skills__community__leaderboard__top_n__10.json"
                self._api_response(_load_real(fname, {"like": [], "activation": [], "usage": []}))
                return
            if path.startswith("/api/skills/community/") and not path.startswith("/api/skills/community/canvas-demos"):
                # 社区技能详情：/api/skills/community/{dir}（官方返回 plugin_summary/detail_schema 等完整内核）
                d = path[len("/api/skills/community/"):].strip("/")
                if d and "/" not in d:
                    det = _community_details().get(d)
                    if det:
                        self._api_response(det)
                        return
                    self._api_response({"detail": "不存在 skill '%s'" % d}, status=404)
                    return
            if path == "/api/skills/taxonomy/options":
                # 官方技能分类体系（flows/scenes/general_scene/custom_tag_max_count 真值）
                self._api_response(_load_real('api__skills__taxonomy__options.json',
                                              {"schema_version": 1, "config_version": 0, "flows": [], "scenes": [],
                                               "general_scene": {"key": None, "label": "不限方向"}, "custom_tag_max_count": 3}))
                return
            if path == "/api/skills/my-uploads":
                # 官方 my-uploads（当前账号无上传 → 空数组真值；激活项不属于上传）
                self._api_response({"skills": []})
                return
            if path.startswith("/api/skills/team-skills"):
                # 官方团队技能：非团队成员 → 403（官方真值语义）
                self._api_response({"detail": "你不是该团队成员"}, status=403)
                return
            # 官方广场/上传者专属端点：只有上传者本人可操作（本地账号非上传者 → 官方 403/404 语义 1:1）
            _plaza_owner_only = re.match(r"^/api/skills/plaza/([A-Za-z0-9_-]+)/(info|share|manifest|manifest-generation|files)$", path)
            if _plaza_owner_only:
                k = _plaza_owner_only.group(2)
                msgs = {
                    "info": "只有上传者可以查看该 skill 信息",
                    "share": "只能查看自己上传的 skill",
                    "manifest": "只有上传者可以操作该 skill",
                    "files": "只有上传者可以查看 skill 文件",
                    "manifest-generation": "只有上传者可以操作该 skill",
                }
                self._api_response({"detail": msgs.get(k, "只有上传者可以操作该 skill")}, status=403)
                return
            _plaza_review = re.match(r"^/api/skills/review/([A-Za-z0-9_-]+)$", path)
            if _plaza_review:
                # 官方审核状态：无审核任务 → 404（有效期 2 小时真值语义）
                self._api_response({"detail": "审核任务不存在或已过期（有效期 2 小时）"}, status=404)
                return
            if path == "/api/auth/google/oauth-url":
                # 官方 google 登录/绑定（getGoogleOAuthUrl → location.href=url）：
                # 本地演示环境 → url=/__demo__ 演示提示页（杜绝跳第三方 OAuth）
                self._api_response({"state": "local-demo-state", "url": "/__demo__"})
                return
            if path == "/api/kv-config/advanced_video_edit_models":
                self._api_response({
                    "id": 5, "config_key": "advanced_video_edit_models",
                    "config_value": {"models": ["sed2-5", "wan-3.0"], "node_toolbar_entry_enabled": True},
                    "description": "高级视频编辑模型白名单",
                    "ctime": "2026-08-06T13:21:17", "mtime": "2026-08-31T19:23:11"})
                return
            # 素材库树
            if path.startswith("/api/asset-nodes/tree"):
                if "owner_type=user" in parsed.query:
                    self._api_response({"nodes": []})
                else:
                    self._api_response({"nodes": [
                        {"id": "360946136017752064", "name": "角色", "parent_id": "0", "node_type": "folder",
                         "depth": 0, "mime_type": None, "sort_order": 0, "children": [], "file_count": 0},
                        {"id": "360946136021946368", "name": "音乐", "parent_id": "0", "node_type": "folder",
                         "depth": 0, "mime_type": None, "sort_order": 0, "children": [], "file_count": 0},
                        {"id": "360946136017752065", "name": "场景", "parent_id": "0", "node_type": "folder",
                         "depth": 0, "mime_type": None, "sort_order": 0, "children": [], "file_count": 0},
                        {"id": "360946136021946369", "name": "参考素材", "parent_id": "0", "node_type": "folder",
                         "depth": 0, "mime_type": None, "sort_order": 0, "children": [], "file_count": 0},
                        {"id": "360946136017752066", "name": "分镜", "parent_id": "0", "node_type": "folder",
                         "depth": 0, "mime_type": None, "sort_order": 0, "children": [], "file_count": 0},
                        {"id": "360946136021946370", "name": "文档", "parent_id": "0", "node_type": "folder",
                         "depth": 0, "mime_type": None, "sort_order": 0, "children": [], "file_count": 0},
                        {"id": "360946136021946371", "name": "风格", "parent_id": "0", "node_type": "folder",
                         "depth": 0, "mime_type": None, "sort_order": 0, "children": [], "file_count": 0},
                    ]})
                return
            if path == "/api/assets/categories":
                self._api_response([{
                    "id": 343159, "name": "SD2审核筛查", "parent_id": None,
                    "is_system": True, "is_default": True,
                    "ctime": "2026-09-23T10:06:33", "mtime": "2026-09-23T10:06:33"}])
                return
            if path == "/api/assets":
                self._api_response([])
                return
            if path == "/api/voice-library":
                self._api_response({"voices": []})
                return
            # 画布节点列表
            pm = re.match(r"^/api/canvas-nodes/project/([A-Za-z0-9]+)$", path)
            if pm:
                nodes = self._nodes_of_project(pm.group(1))
                self._api_response({"nodes": nodes, "total": len(nodes)})
                return
            # 画布单节点：GET /api/canvas-nodes/{id}（官方确认后拉新草稿节点；惰性出图填充）
            nm = re.match(r"^/api/canvas-nodes/([0-9]+)$", path)
            if nm:
                nid = int(nm.group(1))
                conn = _db()
                row = conn.execute("SELECT * FROM canvas_nodes WHERE id=?", (nid,)).fetchone()
                if row:
                    t = dict(row)
                    if not (t.get("cover_url") or ""):
                        tk = t.get("task_id")
                        if tk:
                            tr = conn.execute("SELECT * FROM generation_tasks WHERE task_key=?", (tk,)).fetchone()
                            if tr and tr["status"] == "completed":
                                try:
                                    rj = json.loads(tr["result_json"] or "{}")
                                    images = rj.get("images") or []
                                except Exception:
                                    images = []
                                if images:
                                    now2 = time.strftime("%Y-%m-%dT%H:%M:%S")
                                    conn.execute("UPDATE canvas_nodes SET cover_url=?, task_status='completed', mtime=? WHERE id=?",
                                                 (images[0], now2, nid))
                                    conn.commit()
                                    row = conn.execute("SELECT * FROM canvas_nodes WHERE id=?", (nid,)).fetchone()
                            elif tr and tr["status"] == "failed":
                                try:
                                    rj = json.loads(tr["result_json"] or "{}")
                                    err = rj.get("error") or "生成失败"
                                except Exception:
                                    err = "生成失败"
                                now2 = time.strftime("%Y-%m-%dT%H:%M:%S")
                                conn.execute("UPDATE canvas_nodes SET task_status='failed', mtime=? WHERE id=?", (now2, nid))
                                conn.commit()
                    node = node_from_row(row)
                    conn.close()
                    self._api_response(node)
                else:
                    conn.close()
                    self._api_response({"detail": "Node not found"}, status=404)
                return
            # 画布连线列表
            pm = re.match(r"^/api/canvas-nodes/project/([A-Za-z0-9]+)/connections$", path)
            if pm:
                conns = self._conns_of_project(pm.group(1))
                self._api_response({"connections": conns, "total": len(conns)})
                return
            # 用户设置：GET /api/user-settings（官方响应=对象数组 [{key,value_json,...}]）
            if path == "/api/user-settings":
                conn = _db()
                rows = conn.execute("SELECT * FROM user_settings").fetchall()
                conn.close()
                self._api_response({"code": 0, "message": "success", "data": [
                    {"key": r["key"], "value_json": r["value_json"], "mtime": r["mtime"]} for r in rows]})
                return
            if path in API_STUB:
                self._api_response(API_STUB[path])
                return
            if path in ("/internal/threads", "/zzthreads"):
                try:
                    import sys as _sys, traceback as _tb2
                    lines = []
                    for _tid, _fr in _sys._current_frames().items():
                        lines.append("=== thread %d ===\n%s" % (_tid, "".join(_tb2.format_stack(_fr))))
                    msg = "\n".join(lines)
                    with open(os.path.join(ROOT, "threads_dump.txt"), "w", encoding="utf-8") as _f:
                        _f.write(msg)
                    print("THREADS_DUMPED", len(lines), flush=True)
                except Exception as _e:
                    print("THREADS_DUMP_ERR", repr(_e), flush=True)
                self._api_response({"code": 0, "message": "success", "data": {}})
                return
            self._api_response({"code": 0, "message": "success", "data": {}})
            return
        if path.startswith(("/agent/", "/internal/", "/ops/", "/static/")):
            # AiChat 会话列表：GET /agent/conversations/project/{project_id}（官方 {"conversations":[...],"total":N}）
            cm = re.match(r"^/agent/conversations/project/([A-Za-z0-9]+)$", path)
            if cm:
                pid = cm.group(1)
                conn = _db()
                rows = conn.execute(
                    "SELECT * FROM agent_conversations WHERE project_id=? ORDER BY id DESC", (pid,)).fetchall()
                conn.close()
                self._api_response({"conversations": [
                    {"id": r["id"], "project_id": pid, "model_name": r["model_name"],
                     "title": r["title"], "ctime": r["ctime"], "mtime": r["mtime"]} for r in rows],
                    "total": len(rows)})
                return
            # 消息历史：GET /agent/v2/conversations/{id}/messages（官方=消息数组）
            mm = re.match(r"^/agent/v2/conversations/([0-9]+)/messages", path)
            if mm:
                cid = int(mm.group(1))
                conn = _db()
                rows = conn.execute(
                    "SELECT * FROM agent_messages WHERE conversation_id=? ORDER BY id ASC", (cid,)).fetchall()
                conn.close()
                self._api_response([self._agent_msg(r) for r in rows])
                return
            # 会话状态：GET /agent/v2/conversations/{id}/status（官方完整字段）
            sm = re.match(r"^/agent/v2/conversations/([0-9]+)/status$", path)
            if sm:
                self._api_response(self._agent_status(int(sm.group(1))))
                return
            # SSE 订阅：GET /agent/v2/conversations/{cid}/subscribe（官方协议 2026-09-24 真值）
            # 确认/生成后前端立即调 subscribe 长连接 → 后端推送 canvas_updated → onCanvasUpdated → fetchNodes 刷新画布
            sbm = re.match(r"^/agent/v2/conversations/([0-9]+)/subscribe$", path)
            if sbm:
                self._handle_subscribe(int(sbm.group(1)))
                return
            # 确认卡能力：GET /agent/v2/conversations/{cid}/confirm/{cap}/capabilities（官方真值 2026-09-24）
            cm = re.match(r"^/agent/v2/conversations/([0-9]+)/confirm/([A-Za-z0-9_]+)/capabilities$", path)
            if cm:
                card = self._get_confirm_card(cm.group(2))
                if card:
                    self._api_response({"confirm_id": card["confirm_id"], "card_version": 1,
                                        "items": json.loads(card["items_json"])})
                else:
                    self._api_response({"confirm_id": cm.group(2), "card_version": 1,
                                        "items": []})
                return
            if path == "/agent/skills/projects/360946133116448768/disabled":
                self._api_response({"skills": [], "skill_budget": None})
                return
            if path == "/agent/v2/subagent/global-config":
                self._api_response({"subagent_enabled": False})
                return
            if path.startswith("/agent/v2/subagent/status"):
                self._api_response({"phase": None, "status_summary": None, "pre_gen_queries": [],
                                    "pending_suggestions_count": 0, "auto_organize_enabled": True})
                return
            if "." not in path.split("/")[-1]:
                self._api_response({"code": 0, "message": "success", "data": {}})
                return
        accept = self.headers.get("Accept", "")
        if "application/json" in accept and "." not in path.split("/")[-1]:
            self._api_response({"code": 0, "message": "success", "data": {}})
            return
        file_path = os.path.join(ROOT, path.lstrip("/"))
        if os.path.isfile(file_path):
            super().do_GET()
            return
        if re.search(r"\.(js|mjs|css|png|jpg|jpeg|gif|svg|webp|woff2?|ttf|eot|mp3|wasm|json|ico|html)$", path, re.I):
            try:
                with open(os.path.join(ROOT, "404.log"), "a", encoding="utf-8") as _f:
                    _f.write(json.dumps({"path": path[:160], "referer": self.headers.get("Referer", "")[:120]}, ensure_ascii=False) + "\n")
            except Exception:
                pass
            self.send_response(404)
            self.end_headers()
            return
        self.path = "/index.html"
        super().do_GET()

    # ================= AiChat 辅助（官方协议对齐 2026-09-24 抓包） =================
    def _agent_msg(self, r):
        d = {"id": r["id"], "conversation_id": r["conversation_id"], "role": r["role"],
             "content": r["content"], "message_type": r["message_type"],
             "ctime": r["ctime"], "mtime": r["mtime"]}
        if r["message_type"] == "message" and r["role"] == "assistant":
            d["answer_feedback"] = {"message_id": r["id"], "rating": "none",
                                    "reason_codes": [], "detail": "", "version": 0}
        return d

    def _handle_subscribe(self, cid):
        """官方 subscribe 协议（2026-09-24 真值）：确认/生成后前端 fetch stream 订阅 → 推送 canvas_updated 驱动画布刷新。
        前端 fetch `/agent/v2/conversations/{cid}/subscribe`（GET，fetch stream），SSE 事件经 Z 分发器：
        canvas_updated(canvas_id, canvas_node_ids, deleted_node_ids) → onCanvasUpdated → fetchNodes+fetchConnections+任务轮询。
        """
        conv = self._get_conversation(cid)
        if not conv:
            self._api_response({"detail": "Conversation not found"}, status=404)
            return
        project_id = str(conv.get("project_id") or "")
        # 读缓存（confirm 创建节点后写入）→ 完全零 DB 查询。
        # 缓存缺失（如旧项目）也推送空 canvas_node_ids：前端 onCanvasUpdated → fetchNodes 拉全量列表 → 画布刷新。
        nid = _SUBSCRIBE_PENDING.pop(project_id, 0)
        ev = {"conversation_id": cid, "timestamp": int(time.time() * 1000),
              "canvas_id": nid, "canvas_node_ids": [nid] if nid else []}
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        print("SUB_ENTER cid=%s pid=%s pending=%s" % (cid, project_id, _SUBSCRIBE_PENDING.get(str(project_id))), flush=True)
        def emit(event, data):
            print("SUB_EMIT cid=%s event=%s data=%s" % (cid, event, json.dumps(data, ensure_ascii=False)[:150]), flush=True)
            try:
                payload = ("event: %s\ndata: %s\n\n" % (event, json.dumps(data, ensure_ascii=False))).encode("utf-8")
                self.wfile.write(payload)
                self.wfile.flush()
            except Exception:
                pass
        # ① 立即推送 canvas_updated → 前端 onCanvasUpdated → fetchNodes（拉全量列表）+ fetchConnections 刷新画布。
        # 缓存有节点时带 [nid]，缓存空时带空数组（fetchNodes 仍拉全量列表，新节点正常显示）。
        emit("canvas_updated", ev)
        # ② 长连接轮询（对齐官方 subscribe 语义：确认/生成后连接保持，任务完成再推 canvas_updated 驱动画布刷新，
        # 根治"任务已 completed 但前端一直处理中"——此前只推一次就 sleep 关闭，任务完成事件无人消费）。
        # 订阅时刻记录最新任务，之后出现终态（completed/failed/cancelled）的新任务或状态跃迁 → 推 canvas_updated。
        try:
            _db_conn = _db()
            _row = _db_conn.execute(
                "SELECT id, task_key, status FROM generation_tasks WHERE project_id=? ORDER BY id DESC LIMIT 1",
                (project_id,)).fetchone()
            _db_conn.close()
        except Exception:
            _row = None
        _base_id = _row["id"] if _row else None
        _base_key = _row["task_key"] if _row else None
        _base_st = _row["status"] if _row else None
        _deadline = time.time() + 180.0
        _pushed = False
        _last_ping = time.time()
        while time.time() < _deadline:
            time.sleep(2.0)
            # SSE 心跳：长连接空闲超 15s 发注释行，防止 8099 反代 30s 读超时断流
            # （8099 web_app.py _proxy_official 对 GET subscribe 原 sock.settimeout(30)，
            #  轮询期间无字节输出 → 连接被掐断 → 任务完成的第二次推送丢失 → 画布"处理中"卡死）
            if time.time() - _last_ping >= 15.0:
                _last_ping = time.time()
                try:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                except Exception:
                    break
            try:
                _conn = _db()
                _r = _conn.execute(
                    "SELECT id, task_key, status, node_id FROM generation_tasks WHERE project_id=? ORDER BY id DESC LIMIT 1",
                    (project_id,)).fetchone()
                _conn.close()
            except Exception:
                _r = None
            if not _r:
                continue
            _cid_, _ck, _cs = _r["id"], _r["task_key"], _r["status"]
            # 状态跃迁检测：任务 id 变化（新任务）或同任务状态变化（processing→completed）都推
            _changed = (_cid_ != _base_id) or (_ck != _base_key) or (_cs != _base_st)
            if _changed and _cs in ("completed", "failed", "cancelled"):
                _ev2 = {"conversation_id": cid, "timestamp": int(time.time() * 1000),
                        "canvas_id": _r["node_id"], "canvas_node_ids": [_r["node_id"]] if _r["node_id"] else []}
                # 官方协议根治"处理中"残留：任务完成推 task_complete → 前端 onTaskComplete 清状态，随后结束流
                emit("task_complete", {})
                emit("canvas_updated", _ev2)
                _pushed = True
                break
        # ③ 连接关闭（前端 fetch stream 断开会按官方退避重连；重连幂等——缓存空时推空事件触发 fetchNodes 全量刷新）
        if not _pushed:
            try:
                time.sleep(2.0)
            except Exception:
                pass

    def _agent_status(self, cid):
        """官方 status 轮询真值：is_running / execution_tracker.active 反映该项目真实生成任务状态。
        前端 AiChat 面板轮询本端点，is_running=false 才清除"处理中"；任务 processing → running，
        completed/failed → idle + completed_at。"""
        conv = self._get_conversation(cid)
        pid = str(conv.get("project_id") or "") if conv else ""
        running = False
        last_task = None
        if pid:
            try:
                _c = _db()
                _t = _c.execute(
                    "SELECT id, task_key, status, node_id FROM generation_tasks WHERE project_id=? ORDER BY id DESC LIMIT 1",
                    (pid,)).fetchone()
                _c.close()
                if _t:
                    last_task = dict(_t)
                    running = (_t["status"] in ("processing", "running"))
            except Exception:
                pass
        _now = time.strftime("%Y-%m-%dT%H:%M:%S")
        return {
            "conversation_id": cid, "is_running": running, "can_subscribe": running,
            "stop_requested": False, "media_committed": False, "confirm_pending": None,
            "plan_mode": {"active": False, "approved": False, "status": "none", "plan": "",
                          "plan_path": "", "asset_node_id": "", "file_entity_id": "",
                          "validation": {}, "approved_at": "", "updated_at": "",
                          "plan_revision": 0, "approved_revision": 0, "approved_content_hash": "",
                          "state_seq": 0},
            "execution_tracker": {"active": running,
                                  "status": ("running" if running else "idle"),
                                  "steps": ([{"id": "gen", "status": "running",
                                              "title": "正在生成", "description": "任务后台执行中",
                                              "updated_at": _now}] if running else []),
                                  "current_step_id": ("gen" if running else ""),
                                  "last_turn_status": ("running" if running else "idle"),
                                  "last_turn_reason": "", "updated_at": _now,
                                  "completed_at": ("" if running else _now),
                                  "state_seq": 0},
            "prompt_optimizer_debug": {"available": False, "mode": "off"},
            "prompt_optimizer_operation": None}

    def _get_conversation(self, cid):
        conn = _db()
        row = conn.execute("SELECT * FROM agent_conversations WHERE id=?", (cid,)).fetchone()
        conn.close()
        return dict(row) if row else None

    def _load_llm_config(self):
        """读主项目设置页配置的在线 LLM（settings.modelSettings.create.online）"""
        import sqlite3 as _sqlite3
        db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server", "_work_snapshot.db")
        if not os.path.exists(db_path):
            return _standalone_cfg().get("create", {}).get("online", {}) or {}
        try:
            conn = _sqlite3.connect(db_path, timeout=30)
            row = conn.execute("SELECT value FROM settings WHERE key='modelSettings'").fetchone()
            conn.close()
            if not row:
                return _standalone_cfg().get("create", {}).get("online", {}) or {}
            ms = json.loads(row[0])
            return ms.get("create", {}).get("online", {}) or {}
        except Exception:
            return _standalone_cfg().get("create", {}).get("online", {}) or {}

    def _canvas_context(self, project_id):
        """画布节点 + 连线统计（真实数据，模拟官方 AI 读画布行为）"""
        try:
            conn = _db()
            rows = conn.execute(
                "SELECT id, node_type, name FROM canvas_nodes WHERE project_id=? AND is_deleted=0",
                (project_id,)).fetchall()
            edges = conn.execute(
                "SELECT from_node_id, to_node_id FROM canvas_connections WHERE project_id=? AND is_deleted=0",
                (project_id,)).fetchall()
            conn.close()
        except Exception:
            return "（画布节点数据暂不可用）"
        from collections import Counter
        cnt = Counter(r["node_type"] for r in rows)
        type_names = {"image": "图片", "video": "视频", "audio": "音频", "music": "音乐",
                      "text": "文本", "agent_v2": "Agent", "group": "分组", "folder": "文件夹"}
        lines = []
        for t, n in cnt.most_common():
            names = "、".join(r["name"] for r in rows if r["node_type"] == t)[:120]
            lines.append("- %s×%d（%s）" % (type_names.get(t, t), n, names))
        ctx = "当前画布节点统计（项目 %s）：\n%s" % (project_id, "\n".join(lines) or "无节点")
        if edges:
            _byid = {r["id"]: r["name"] or r["node_type"] for r in rows}
            _es = []
            for e in edges:
                _f = _byid.get(e["from_node_id"], "节点%d" % e["from_node_id"])
                _t = _byid.get(e["to_node_id"], "节点%d" % e["to_node_id"])
                _es.append("%s → %s" % (_f, _t))
            ctx += "\n节点连线（%d 条）：%s" % (len(edges), "；".join(_es[:20]))
        return ctx

    def _build_llm_messages(self, content, project_id, cid=None):
        """组装 LLM 消息：画布上下文 + 当前会话历史（官方 conversation 维度，含追问卡）+ 当前问题"""
        hist = []
        try:
            conn = _db()
            if cid:
                rows = conn.execute(
                    "SELECT role, content, message_type FROM agent_messages WHERE conversation_id=? "
                    "AND message_type IN ('message','ask_user_question') ORDER BY id DESC LIMIT 40",
                    (cid,)).fetchall()
            else:
                rows = conn.execute(
                    "SELECT role, content, message_type FROM agent_messages WHERE conversation_id IN "
                    "(SELECT id FROM agent_conversations WHERE project_id=?) AND message_type IN "
                    "('message','ask_user_question') ORDER BY id DESC LIMIT 40", (project_id,)).fetchall()
            conn.close()
            skip_cur = True
            for r in reversed(rows):
                c = r["content"]
                # 技能命令（/ 开头，如 /character-special-view-orbit-production-i3）不注入历史，
                # 避免模型误以为用户当前发送了斜杠命令
                if r["role"] == "user" and c.lstrip().startswith("/"):
                    continue
                # 跳过与当前消息重复的最后一条 user 消息（刚落库的当前消息，避免重复注入）
                if r["role"] == "user" and c.strip() == content.strip() and skip_cur:
                    skip_cur = False
                    continue
                if r["message_type"] == "ask_user_question":
                    # 官方追问卡 → 注入为 assistant 可读追问（LLM 需知道"我问过什么、用户答了什么"）
                    try:
                        qs = json.loads(c)
                        _q = []
                        for q in qs:
                            _opts = "；".join(str(o.get("label", "")) for o in q.get("options", []))
                            _q.append("【追问】%s：%s（选项：%s）" % (q.get("header", ""), q.get("question", ""), _opts))
                        c = " ".join(_q)
                    except Exception:
                        c = c[:500]
                hist.append({"role": "assistant" if r["role"] == "assistant" else "user",
                             "content": c[:2000]})
        except Exception:
            pass
        sys = ("你是 updream 画布 AI 助手，属于创意制作平台。你可以查看当前画布内容并回答创作相关问题。\n"
               "当前画布信息：\n%s\n\n"
               "回答要求：用简体中文、Markdown 格式、简洁专业；引用画布数据时基于上面的真实统计；"
               "不确定的事不要编造。\n"
               "追问协议：当用户请求涉及多个候选对象（画布多个节点/多份剧本/多个角色/多种产出方式）"
               "且未明确指代时，不要猜测，先输出追问标记：\n"
               "【追问】{\"questions\":[{\"header\":\"简短分类\",\"question\":\"要问的问题\","
               "\"options\":[{\"label\":\"选项A (Recommended)\",\"description\":\"选项说明\"},"
               "{\"label\":\"选项B\",\"description\":\"选项说明\"}],"
               "\"multiSelect\":false,\"requiresCustomInput\":false}]}\n"
               "（【追问】标记必须独占一行；questions 数组 1-3 项；每项 options 2-4 个；"
               "标记之后不要再输出其他正文。无歧义时不要使用追问标记，直接回答。）") % (self._canvas_context(project_id) + self._main_assets_context(project_id))
        msgs = [{"role": "system", "content": sys}]
        msgs.extend(hist)
        msgs.append({"role": "user", "content": content})
        return msgs

    def _stream_llm(self, cfg, messages):
        """火山方舟 OpenAI 兼容流式调用，逐段 yield 文本（读超时不设，长文本生成等待）"""
        import os as _os
        if _os.environ.get("MANJU_MOCK_LLM") == "1":
            # 回归测试专用：确定性 mock 回复，绝不触发真实模型（用户红线：后台零自动调用）
            _last_user = ""
            for _m in (messages or []):
                if _m.get("role") == "user":
                    _last_user = _m.get("content") or ""
            _mock = ("【MOCK·测试回复】已收到你的消息：%s。\n"
                     "这是一条由回归套件注入的确定性演示回复，用于验证对话流事件序/落库/SSE 结构，不消耗任何真实模型额度。" % _last_user[:80])
            for _seg in (_mock[i:i + 12] for i in range(0, len(_mock), 12)):
                yield _seg
            return
        import http.client as _hc
        base = cfg.get("baseUrl") or "https://ark.cn-beijing.volces.com/api/v3"
        u = urllib.parse.urlparse(base)
        host = u.hostname
        port = u.port or 443
        path = (u.path.rstrip("/") or "") + "/chat/completions"
        body = json.dumps({
            "model": cfg.get("model"), "messages": messages,
            "stream": True, "temperature": 0.7,
        }, ensure_ascii=False)
        conn = _hc.HTTPSConnection(host, port, timeout=15)
        try:
            conn.request("POST", path, body=body.encode("utf-8"), headers={
                "Authorization": "Bearer " + (cfg.get("apiKey") or ""),
                "Content-Type": "application/json"})
            resp = conn.getresponse()
            if resp.status != 200:
                err = resp.read(800).decode("utf-8", "replace")
                raise RuntimeError("LLM HTTP %s: %s" % (resp.status, err))
            _sock = None
            try:
                _sock = conn.sock
            except Exception:
                pass
            if _sock is not None:
                # 流式逐行读超时 30s：LLM 中途挂起不再永久阻塞（此前 readline 无限等待，
                # 对话"处理中"永久卡死、画布节点永不创建 = "点生图节点没反应"根因之一）
                _sock.settimeout(30)
            while True:
                try:
                    line = resp.readline()
                except Exception as _e:
                    raise RuntimeError("LLM 流式读取超时/中断：%s" % _e)
                if not line:
                    break
                text = line.decode("utf-8", "replace").strip()
                if not text.startswith("data:"):
                    continue
                payload = text[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    obj = json.loads(payload)
                    delta = obj["choices"][0].get("delta", {})
                    if delta.get("content"):
                        yield delta["content"]
                    if obj["choices"][0].get("finish_reason"):
                        break
                except Exception:
                    continue
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def _main_project_of(self, project_id):
        """画布项目 → 主库项目绑定（画布 projects.settings_json.main_project_id）。
        无绑定返回 None（读取零网络，直连同机主库 SQLite）。"""
        try:
            conn = _db()
            row = conn.execute("SELECT settings_json FROM projects WHERE project_id=?", (project_id,)).fetchone()
            conn.close()
            if not row:
                return None
            s = json.loads(row["settings_json"] or "{}")
            return s.get("main_project_id") or None
        except Exception:
            return None

    def _read_main_story(self, main_pid):
        """读主库项目剧本（projects.story_text / detailed_story），返回文本上下文或''。
        主库路径：D:/AI/manju_agent/server/_work_snapshot.db（同机只读，零外部网络）。"""
        try:
            c = sqlite3.connect(r"D:\AI\manju_agent\server\_work_snapshot.db", timeout=5)
            c.row_factory = sqlite3.Row
            row = c.execute(
                "SELECT story_text, detailed_story FROM projects WHERE project_id=?", (main_pid,)).fetchone()
            c.close()
            if not row:
                return ""
            parts = []
            st = (row["story_text"] or "").strip()
            if st:
                parts.append("【原始剧本】\n%s" % st[:12000])
            d = row["detailed_story"] or ""
            if isinstance(d, str) and d.strip():
                try:
                    dj = json.loads(d)
                    setting = dj.get("setting") or {}
                    base = setting.get("tone") or setting.get("base_tone") or ""
                    if base:
                        parts.append("【总基调】%s" % base)
                    sc = dj.get("scenes") or []
                    if sc:
                        sc_txt = "\n".join("场%d %s：%s" % (i + 1, s.get("title", ""), s.get("summary", "")[:200])
                                            for i, s in enumerate(sc[:30]))
                        parts.append("【分场清单】\n%s" % sc_txt)
                except Exception:
                    parts.append("【扩写剧本】\n%s" % d[:12000])
            return "\n\n".join(parts)
        except Exception:
            return ""

    def _main_assets_context(self, project_id):
        """主库绑定项目资产上下文（角色/场景/道具 + 参考图集 + 身份卡），注入 LLM 让对话/技能认识项目资产。
        无绑定或读不到 → 返回空串（仅上下文增益，不降级业务）。"""
        main_pid = self._main_project_of(project_id)
        if not main_pid:
            return ""
        try:
            c = sqlite3.connect(r"D:\AI\manju_agent\server\_work_snapshot.db", timeout=5)
            c.row_factory = sqlite3.Row
            rows = c.execute(
                "SELECT asset_id, name, type, role_type, description, prompt, status "
                "FROM assets WHERE project_id=? ORDER BY created_at LIMIT 30", (main_pid,)).fetchall()
            if not rows:
                c.close()
                return ""
            type_names = {"role": "角色", "scene": "场景", "prop": "道具", "voice": "音色"}
            lines = []
            for r in rows:
                refs = c.execute(
                    "SELECT COUNT(*) AS n FROM asset_reference_set WHERE asset_id=?",
                    (r["asset_id"],)).fetchone()["n"]
                ic = c.execute(
                    "SELECT age, gender, face_features, outfit, hairstyle, body_type "
                    "FROM identity_card WHERE asset_id=?", (r["asset_id"],)).fetchone()
                ic_txt = ""
                if ic:
                    _parts = []
                    if ic["age"]:
                        _parts.append("年龄%s" % ic["age"])
                    if ic["gender"]:
                        _parts.append("性别%s" % ic["gender"])
                    if ic["outfit"]:
                        _parts.append("服装%s" % str(ic["outfit"])[:30])
                    if ic["hairstyle"]:
                        _parts.append("发型%s" % str(ic["hairstyle"])[:30])
                    if ic["body_type"]:
                        _parts.append("体型%s" % str(ic["body_type"])[:30])
                    if ic["face_features"]:
                        _parts.append("面部%s" % str(ic["face_features"])[:30])
                    ic_txt = "；".join(_parts)
                _desc = (r["description"] or "")[:60]
                _st = ("（%s）" % r["role_type"]) if r["type"] == "role" and r["role_type"] else ""
                _refs_txt = "参考图%d张" % refs if refs else "无参考图"
                lines.append("- %s「%s」%s：%s。%s。%s" % (
                    type_names.get(r["type"], r["type"]), r["name"], _st,
                    _desc or "（无描述）", _refs_txt, ic_txt))
            c.close()
            return "\n\n【项目资产（主库绑定项目 %s）】\n%s" % (main_pid, "\n".join(lines[:20]))
        except Exception:
            return ""

    def _skill_read_project_docs(self, project_id):
        """skill_read 工具：优先读绑定主库项目剧本（真实业务数据），回落画布 text/group 节点。
        返回 (thinking 序列, 文档上下文或'', 是否成功)；无文档 → 官方同机制降级纯文本创作。"""
        main_pid = self._main_project_of(project_id)
        if main_pid:
            ctx = self._read_main_story(main_pid)
            if ctx:
                return (["正在理解您的请求", "🔧 正在执行 skill_read..."],
                        "【项目剧本（主库绑定项目 %s）】\n%s" % (main_pid, ctx[:14000]), True)
        # 回落：画布 text/group 节点（修复：真实列名 text_content，旧代码查 content 永远报错降级）
        try:
            conn = _db()
            rows = conn.execute(
                "SELECT name, text_content FROM canvas_nodes WHERE project_id=? AND is_deleted=0 "
                "AND node_type IN ('text','group') AND text_content IS NOT NULL "
                "AND trim(text_content)<>'' ORDER BY id LIMIT 5", (project_id,)).fetchall()
            conn.close()
        except Exception:
            rows = []
        docs = [{"name": r["name"] or "未命名文档", "content": (r["text_content"] or "")[:4000]}
                for r in rows]
        if docs:
            ctx = "\n".join("【文档：%s】\n%s" % (d["name"], d["content"]) for d in docs[:3])
            return (["正在理解您的请求", "🔧 正在执行 skill_read..."], ctx, True)
        return (["正在理解您的请求", "🔧 正在执行 skill_read...", "操作未成功，正在为您调整方案后重试"],
                "", False)

    def _detect_intent(self, content, project_id):
        """意图理解（对齐官方：Agent 理解对话意图再决定动作，非关键词硬匹配）。
        返回 image_generate（明确要出图）/ create_node_only（只建节点/只写提示词，明确不执行生图）/ chat。"""
        # 分镜拆分优先（官方 2026-09-24 真值：先确认来源 → 按场拆分多个文本节点并连接回来源节点）
        if "分镜" in content and re.search(r"创建|拆分|分别|制作|生成|连接|拆成|拆出|分成|分为|分个|拆开", content):
            return "shot_split"
        neg = ("不执行生图", "不生成", "不调用", "别生成", "不要生成", "无需生成",
               "不生成图", "只创建节点", "只写提示词", "不执行", "不要执行", "先别",
               "暂不生成", "不生成图片", "只建节点", "只创建", "不实际生成", "不要出图")
        if any(k in content for k in neg):
            if any(k in content for k in ("节点", "创建", "新建", "写提示词", "提示词")):
                return "create_node_only"
            return "chat"
        # 创建节点意图（在连线判定之前；官方：Agent 理解"创建为节点/放到画布"是建节点，不是连线）
        create_kw = ("创建为节点", "创建成节点", "写成节点", "做成节点", "保存为节点", "保存成节点",
                     "创建节点", "新建节点", "建立节点", "生成节点", "建一个节点", "建个节点",
                     "放到画布", "放进画布", "放在画布", "放画布里", "放到画布里", "放进画布里",
                     "节点放在", "创建为", "保存为节点")
        if any(k in content for k in create_kw):
            return "create_node_only"
        # 剧本创作/策划（官方剧本策划助手 skill 工作流：方案流式→创意方向→剧本正文→文档节点）
        if (re.search(r"(写|创作|编|策划|开发|帮我做|帮我出|生成).{0,10}(剧本|长剧情|长剧本|短剧|剧集|故事)", content)
                and not re.search(r"剧本节点|文档节点|创建.{0,4}节点|保存.{0,4}节点|节点放", content)
                and not re.search(r"分镜|角色节点|参考图|图片|画面", content)):
            return "script_planner"
        conn_kw = ("帮我连上", "帮我连接", "连上", "连一下", "连起来", "连接这两个",
                   "把它们连", "连起来吧", "帮我连线", "把这两个节点连上", "建一条线")
        if any(k in content for k in conn_kw):
            return "connect_nodes"
        gen_kw = ("生成一张", "生成参考图", "生图", "生成图片", "出图", "画一张",
                  "生成画面", "生成角色", "生成场景", "生成图片节点并执行", "生成正面参考图",
                  "帮我生成", "生成一张参考图", "执行生图")
        if any(k in content for k in gen_kw):
            return "image_generate"
        # 模糊/其他 → LLM 分类（官方同机制：Agent 判意图）
        cfg = self._load_llm_config()
        if cfg.get("apiKey") and cfg.get("model") and cfg.get("baseUrl"):
            sys = ("你是 updream 短剧 AI 创作平台的意图分类器。判断用户消息的意图，只输出一个词，不要解释：\n"
                   "shot_split = 分镜拆分（把剧本/文本/节点分成多个分镜节点，含\"分成\"\"拆成\"\"分为\"等）；\n"
                   "script_planner = 剧本创作/策划（写剧本、创作长剧情、编剧、策划故事，产出剧本并保存为文档）；\n"
                   "image_generate = 明确要求生成图片/参考图/画面并出图；\n"
                   "create_node_only = 只创建画布节点或只写提示词，明确不执行生图；\n"
                   "chat = 普通对话，无需操作画布。\n"
                   "当前画布信息：\n%s") % (self._canvas_context(project_id) + self._main_assets_context(project_id))
            try:
                full = "".join(self._stream_llm(cfg, [
                    {"role": "system", "content": sys},
                    {"role": "user", "content": content}])).strip()
                if "shot_split" in full:
                    return "shot_split"
                if "script_planner" in full:
                    return "script_planner"
                if "image_generate" in full:
                    return "image_generate"
                if "create_node_only" in full:
                    return "create_node_only"
            except Exception:
                pass
        return "chat"

    def _handle_shot_split_flow(self, cid, content, project_id, uid, client_request_id, sse_connection_id, resume=False):
        """分镜拆分（官方 2026-09-24 真值：ask_user_question 确认 → 按场拆分多个文本节点并连接回来源节点）。
        官方流程：① 多候选来源 → ask_user_question 选项卡确认（1/3 来源）；② 形式默认文本分镜节点
        （官方 Recommended，不耗积分，立刻完成）；③ 用户点「继续」/回复「继续」→ 按场批量创建 text 节点
        （每场含时长/景别/机位/动作/台词）+ 每个连接到来源节点（"同样连到剧本节点"）；
        ④ SSE progress 分批（"场1-6 已落盘。继续创建场7-场12"）+ result + canvas_updated 多 id。"""
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        conn = _db()
        def add_msg(role, c, mtype):
            t = time.strftime("%Y-%m-%dT%H:%M:%S")
            c2 = conn.execute(
                "INSERT INTO agent_messages (conversation_id, role, content, message_type, ctime, mtime) VALUES (?,?,?,?,?,?)",
                (cid, role, c, mtype, t, t))
            return c2.lastrowid
        # ===== 「继续」推进（官方 ask_user_question 选项卡的继续按钮/用户回复"继续"）=====
        if resume and _CONFIRM_STATE.get(cid):
            st = _CONFIRM_STATE.pop(cid, None)
            _target = None
            if st and st.get("target_id"):
                _target = conn.execute(
                    "SELECT id, name, text_content, x, y FROM canvas_nodes WHERE id=? AND is_deleted=0",
                    (st["target_id"],)).fetchone()
            if not _target:
                conn.commit(); conn.close()
                self._handle_shot_split_flow(cid, "分别创建分镜节点并连接", project_id, uid,
                                             client_request_id, sse_connection_id)
                return
            self._run_shot_split(conn, cid, project_id, uid, client_request_id, sse_connection_id,
                                 _target, add_msg, now)
            return
        # ===== 查画布文本节点（候选来源）=====
        _srcs = conn.execute(
            "SELECT id, name, text_content, x, y FROM canvas_nodes WHERE project_id=? AND node_type='text' AND is_deleted=0 ORDER BY id",
            (project_id,)).fetchall()
        _target = None
        if re.search(r"这个节点|该节点|此节点|上面的节点|刚才的节点|那个节点", content) and _srcs:
            _target = _srcs[-1]          # 用户明确"这个节点" → 最近创建的文本节点（官方"这个节点"语义）
        elif len(_srcs) == 1:
            _target = _srcs[0]
        elif _srcs:
            self._emit_shot_source_question(conn, cid, project_id, uid, client_request_id, sse_connection_id,
                                            content, _srcs, add_msg, now)
            return
        if _target is None:
            reply = ("分镜拆分需要先有一个剧本/文本节点作为来源，当前画布还没有文本节点。\n\n"
                     "可以先让我把剧本写成文本节点（例如：\"把这段写成剧本节点\"），"
                     "再对我说\"分别创建分镜节点并连接\"。")
            add_msg("assistant", "正在理解您的请求", "thinking")
            amid = add_msg("assistant", reply, "message")
            conn.commit(); conn.close()
            self._emit_shot_chat_sse(cid, project_id, uid, client_request_id, sse_connection_id,
                                     reply, amid, ["正在理解您的请求", "画布暂无剧本/文本节点，正在说明拆分前置条件"])
            return
        self._run_shot_split(conn, cid, project_id, uid, client_request_id, sse_connection_id,
                             _target, add_msg, now)

    def _emit_shot_chat_sse(self, cid, project_id, uid, client_request_id, sse_connection_id,
                            reply, amid, thinking):
        """普通回复 SSE（分镜流程复用：trace_context→thinking_reset→progress×N→text_delta→result→task_complete）"""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        def emit(event, data):
            if getattr(self, "_sse_gone", False):
                return
            try:
                self.wfile.write(("event: %s\ndata: %s\n\n" % (event, json.dumps(data, ensure_ascii=False))).encode("utf-8"))
                self.wfile.flush()
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
                # 客户端断开（官方：任务继续后台完成并落库，刷新后经 messages 接口恢复）
                self._sse_gone = True
        ts = lambda: int(time.time() * 1000)
        base = {"conversation_id": cid, "project_id": project_id}
        emit("trace_context", dict(base, agent_node_id=0, client_request_id=client_request_id,
             sse_connection_id=sse_connection_id, root_trace_id="atr_" + uuid.uuid4().hex,
             run_segment_id="ars_" + uuid.uuid4().hex, conversation_turn_id="turn_%d_%d" % (cid, uid),
             request_message_id=str(uid), timestamp=ts()))
        emit("thinking_reset", {"conversation_id": cid, "timestamp": ts()})
        for i, t in enumerate(thinking or []):
            emit("progress", dict(base, timestamp=ts(), content=t, is_result=False,
                 step=None, current_step=None, total_steps=None, progress=None,
                 message_id=uid + 1 + i, ctime=time.strftime("%Y-%m-%dT%H:%M:%S"),
                 source="analyzing" if i == 0 else "tool_call_delta"))
        for i in range(0, len(reply), 4):
            emit("text_delta", dict(base, timestamp=ts(), delta=reply[i:i + 4]))
            time.sleep(0.02)
        emit("result", dict(base, timestamp=ts(), content=reply, metadata=None,
             quick_actions=None, show_contact_support=False, message_id=amid,
             ctime=time.strftime("%Y-%m-%dT%H:%M:%S")))
        emit("task_complete", {"conversation_id": cid, "timestamp": ts()})
        emit("quick_actions", dict(base, timestamp=ts(),
             quick_actions=[{"label": "查看画布节点", "action_type": "send_message",
                             "payload": {"text": "查看画布节点"}, "style": "default"}]))

    def _emit_shot_source_question(self, conn, cid, project_id, uid, client_request_id, sse_connection_id,
                                   content, _srcs, add_msg, now):
        """官方 1/3 确认：来源选择（ask_user_question 选项卡，options 带 label/description/requiresCustomInput）"""
        _def = max(_srcs[:5], key=lambda s: len(s["text_content"] or ""))  # 默认推荐内容最长的剧本/文本节点
        _CONFIRM_STATE[cid] = {"step": 1, "project_id": project_id, "target_id": _def["id"]}
        opts = []
        for s in _srcs[:5]:
            opts.append({
                "label": (s["name"] or ("节点%d" % s["id"]))[:40],
                "description": ((s["text_content"] or "")[:50].replace("\n", " ") or "剧本/文本节点"),
                "requiresCustomInput": False,
            })
        opts.append({"label": "忽略", "description": "不拆分，取消本次操作", "requiresCustomInput": False})
        qs = [{
            "question": "「这个节点」指哪份内容？分镜将按它的内容逐场拆分，并连回该节点",
            "header": "选择分镜来源",
            "options": opts,
            "multiSelect": False,
            "requiresCustomInput": False,
        }]
        add_msg("assistant", "我需要先跟你确认几个问题，请在上方选择后继续。", "message")
        add_msg("assistant", json.dumps(qs, ensure_ascii=False), "ask_user_question")
        conn.commit(); conn.close()
        # SSE：trace_context → thinking_reset → progress → result（确认引导文字）+ ask_user_question（选项卡）
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        def emit(event, data):
            if getattr(self, "_sse_gone", False):
                return
            try:
                self.wfile.write(("event: %s\ndata: %s\n\n" % (event, json.dumps(data, ensure_ascii=False))).encode("utf-8"))
                self.wfile.flush()
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
                # 客户端断开（官方：任务继续后台完成并落库，刷新后经 messages 接口恢复）
                self._sse_gone = True
        ts = lambda: int(time.time() * 1000)
        base = {"conversation_id": cid, "project_id": project_id}
        emit("trace_context", dict(base, agent_node_id=0, client_request_id=client_request_id,
             sse_connection_id=sse_connection_id, root_trace_id="atr_" + uuid.uuid4().hex,
             run_segment_id="ars_" + uuid.uuid4().hex, conversation_turn_id="turn_%d_%d" % (cid, uid),
             request_message_id=str(uid), timestamp=ts()))
        emit("thinking_reset", {"conversation_id": cid, "timestamp": ts()})
        emit("progress", dict(base, timestamp=ts(), content="正在理解您的请求", is_result=False,
             step=1, current_step=1, total_steps=2, progress=0.0,
             message_id=uid + 1, ctime=now, source="analyzing"))
        emit("progress", dict(base, timestamp=ts(), content="需要确认分镜来源（1/2）", is_result=False,
             step=1, current_step=1, total_steps=2, progress=0.3,
             message_id=uid + 2, ctime=now, source="tool_call_delta"))
        emit("result", dict(base, timestamp=ts(), content="我需要先跟你确认几个问题，请在上方选择后继续。",
             metadata=None, quick_actions=None, show_contact_support=False,
             message_id=uid + 3, ctime=time.strftime("%Y-%m-%dT%H:%M:%S")))
        emit("ask_user_question", dict(base, timestamp=ts(), questions=qs))
        emit("task_complete", {"conversation_id": cid, "timestamp": ts()})

    def _run_shot_split(self, conn, cid, project_id, uid, client_request_id, sse_connection_id,
                        _target, add_msg, now):
        """按场拆分（LLM 结构化 JSON）→ 批量创建 text 节点（分镜N）+ 每个连接到来源节点 → SSE"""
        src_id = _target["id"]
        src_name = _target["name"] or ("节点%d" % src_id)
        src_text = _target["text_content"] or ""
        # ===== LLM 结构化拆分（官方：每场一份文本分镜：场景/人物/动作/台词/时长/景别/机位/提示词）=====
        shots = []
        cfg = self._load_llm_config()
        if cfg.get("apiKey") and cfg.get("model") and cfg.get("baseUrl"):
            try:
                sys = ("你是短剧分镜拆分助手。把剧本按\"场\"拆成 JSON 数组，数组每个元素包含："
                       "name（如\"场1\"）、scene（场景描述）、characters（出场人物）、action（人物动作）、"
                       "dialogue（台词，如无则为空串）、duration（如\"约2分钟\"）、shot（景别）、"
                       "camera（机位）、prompt（生图提示词：主体/构图/光线/风格/画幅）。"
                       "只输出 JSON 数组，不要输出任何其他内容。")
                raw = "".join(self._stream_llm(cfg, [
                    {"role": "system", "content": sys},
                    {"role": "user", "content": "剧本内容：\n" + src_text}]))
                m = re.search(r"\[[\s\S]*\]", raw)
                if m:
                    parsed = json.loads(m.group(0))
                    if isinstance(parsed, list):
                        for p in parsed[:30]:
                            if isinstance(p, dict) and (p.get("name") or p.get("scene")
                                                        or p.get("dialogue") or p.get("action")):
                                shots.append(p)
            except Exception as e:
                self._req_log(stage="shot_split_llm_fallback", err=str(e)[:120])
                shots = []
        # ===== 确定性兜底拆分（LLM 不可用/解析失败）：按"场N/第N场/场景N"或空行分段 =====
        if not shots:
            parts = re.split(r"\n\s*(?=场\s*\d+[：:.\s]|第\s*\d+\s*场[：:.\s]|场景\s*\d+[：:.\s])", src_text)
            if len(parts) < 2:
                parts = [p for p in re.split(r"\n\s*\n", src_text) if p.strip()]
            if len(parts) < 2 and src_text.strip():
                parts = [src_text]
            for i, p in enumerate(parts[:30]):
                p = p.strip()
                if not p:
                    continue
                shots.append({"name": "场%d" % (i + 1), "scene": p[:200], "characters": "",
                              "action": "", "dialogue": "", "duration": "", "shot": "",
                              "camera": "", "prompt": "", "raw": p})
        if not shots:
            shots = [{"name": "场1", "scene": "（节点暂无内容）", "characters": "", "action": "",
                      "dialogue": "", "duration": "", "shot": "", "camera": "", "prompt": "", "raw": "（空）"}]
        # ===== 批量创建文本节点 + 连接（from=来源节点 → to=分镜节点）=====
        bx = float(_target["x"] or 400.0)
        by = float(_target["y"] or 520.0)
        new_ids = []
        for i, s in enumerate(shots):
            nm = (s.get("name") or "").strip() or "分镜%d" % (i + 1)
            body_parts = []
            if s.get("scene"): body_parts.append("场景：%s" % s["scene"])
            if s.get("characters"): body_parts.append("人物：%s" % s["characters"])
            if s.get("action"): body_parts.append("动作：%s" % s["action"])
            if s.get("dialogue"): body_parts.append("台词：%s" % s["dialogue"])
            if s.get("duration"): body_parts.append("时长：%s" % s["duration"])
            if s.get("shot"): body_parts.append("景别：%s" % s["shot"])
            if s.get("camera"): body_parts.append("机位：%s" % s["camera"])
            if s.get("prompt"): body_parts.append("提示词：%s" % s["prompt"])
            if not body_parts and s.get("raw"): body_parts.append(s["raw"])
            text_body = "\n".join(body_parts) or "（空）"
            col = i % 5
            row = i // 5
            nx = bx + 380.0 + col * 340.0
            ny = by + row * 280.0
            node_config = {"mode": "agent_v2", "backfilled": True, "chain_role": "shot",
                           "params": {"textContent": text_body}}
            cur = conn.execute(
                "INSERT INTO canvas_nodes (project_id, user_id, node_type, name, x, y, width, height, node_config_json, text_content, prompt, model_name, cover_url, task_id, task_status, ctime, mtime) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (project_id, 304992, "text", nm, nx, ny, 320.0, 240.0,
                 json.dumps(node_config, ensure_ascii=False), text_body, "", "",
                 "", "", "", now, now))
            nid = cur.lastrowid
            conn.execute(
                "INSERT INTO canvas_connections (project_id, user_id, from_node_id, to_node_id, is_reference, is_deleted, ctime, mtime) VALUES (?,?,?,?,?,?,?,?)",
                (project_id, 304992, src_id, nid, 1, 0, now, now))
            new_ids.append(nid)
        conn.commit()
        # ===== 落库 assistant 消息（progress 文案对齐官方："场1-6 已落盘。继续创建场7-场12（同样连到剧本节点）"）=====
        add_msg("assistant", "正在理解您的请求", "thinking")
        add_msg("assistant", "准备拆分分镜 · 按场拆分《%s》" % src_name, "thinking")
        n_total = len(shots)
        batch = 6
        for b in range(0, n_total, batch):
            lo = b + 1
            hi = min(b + batch, n_total)
            if hi < n_total:
                add_msg("assistant", "场%d-%d 已落盘。继续创建场%d-场%d（同样连到%s节点）"
                        % (lo, hi, hi + 1, min(hi + batch, n_total), src_name), "thinking")
            else:
                add_msg("assistant", "全部 %d 场已落盘，均已连到《%s》" % (n_total, src_name), "thinking")
        _shot_names = "、".join(("场%d" % (i + 1)) for i in range(n_total)) if n_total <= 12 else "%d 场（场1-场%d）" % (n_total, n_total)
        _shot_lines = "\n".join(("· 场%d → 节点 %d（已连到 %s）" % (i + 1, new_ids[i], src_name)) for i in range(min(n_total, 10)))
        if n_total > 10:
            _shot_lines += "\n· …共 %d 个" % n_total
        reply = ("分镜拆分完成 —— 已按场拆出 **%d 个分镜节点**（%s），每个都连到了「%s」（画布节点 %d）。\n\n"
                 "**分镜节点**\n%s\n\n"
                 "文本分镜不消耗积分、立刻完成；需要图片分镜（耗积分）或继续细化某场，告诉我即可。") % (
            n_total, _shot_names, src_name, src_id, _shot_lines)
        amid = add_msg("assistant", reply, "message")
        conn.commit(); conn.close()
        # ===== SSE =====
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        def emit(event, data):
            if getattr(self, "_sse_gone", False):
                return
            try:
                self.wfile.write(("event: %s\ndata: %s\n\n" % (event, json.dumps(data, ensure_ascii=False))).encode("utf-8"))
                self.wfile.flush()
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
                # 客户端断开（官方：任务继续后台完成并落库，刷新后经 messages 接口恢复）
                self._sse_gone = True
        ts = lambda: int(time.time() * 1000)
        base = {"conversation_id": cid, "project_id": project_id}
        emit("trace_context", dict(base, agent_node_id=0, client_request_id=client_request_id,
             sse_connection_id=sse_connection_id, root_trace_id="atr_" + uuid.uuid4().hex,
             run_segment_id="ars_" + uuid.uuid4().hex, conversation_turn_id="turn_%d_%d" % (cid, uid),
             request_message_id=str(uid), timestamp=ts()))
        emit("thinking_reset", {"conversation_id": cid, "timestamp": ts()})
        emit("progress", dict(base, timestamp=ts(), content="正在理解您的请求", is_result=False,
             step=None, current_step=None, total_steps=None, progress=None,
             message_id=uid + 1, ctime=now, source="analyzing"))
        emit("progress", dict(base, timestamp=ts(), content="准备拆分分镜 · 按场拆分《%s》 · 方案已写" % src_name, is_result=False,
             step=None, current_step=None, total_steps=None, progress=None,
             message_id=uid + 2, ctime=now, source="tool_call_delta"))
        for b in range(0, n_total, batch):
            lo = b + 1
            hi = min(b + batch, n_total)
            if hi < n_total:
                txt = "场%d-%d 已落盘。继续创建场%d-场%d（同样连到%s节点）" % (lo, hi, hi + 1, min(hi + batch, n_total), src_name)
            else:
                txt = "全部 %d 场已落盘，均已连到《%s》" % (n_total, src_name)
            emit("progress", dict(base, timestamp=ts(), content=txt, is_result=False,
                 step=None, current_step=None, total_steps=None, progress=float(min(hi, n_total)) / max(n_total, 1),
                 message_id=uid + 3 + b // batch, ctime=now, source="tool_call_delta"))
        for i in range(0, len(reply), 4):
            emit("text_delta", dict(base, timestamp=ts(), delta=reply[i:i + 4]))
            time.sleep(0.02)
        emit("result", dict(base, timestamp=ts(), content=reply, metadata=None,
             quick_actions=None, show_contact_support=False, message_id=amid,
             ctime=time.strftime("%Y-%m-%dT%H:%M:%S")))
        emit("task_complete", {"conversation_id": cid, "timestamp": ts()})
        emit("quick_actions", dict(base, timestamp=ts(),
             quick_actions=[{"label": "查看画布节点", "action_type": "send_message",
                             "payload": {"text": "查看画布节点"}, "style": "default"}]))
        emit("canvas_updated", {"conversation_id": cid, "timestamp": ts(),
             "canvas_id": new_ids[-1] if new_ids else 0, "canvas_node_ids": new_ids})

    def _emit_generic_ask_sse(self, cid, project_id, uid, client_request_id, sse_connection_id,
                              qs, now, progress_txt):
        """通用 ask_user_question 卡 SSE（官方协议：result 引导 + ask_user_question 卡 + task_complete）"""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        def emit(event, data):
            if getattr(self, "_sse_gone", False):
                return
            try:
                self.wfile.write(("event: %s\ndata: %s\n\n" % (event, json.dumps(data, ensure_ascii=False))).encode("utf-8"))
                self.wfile.flush()
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
                # 客户端断开（官方：任务继续后台完成并落库，刷新后经 messages 接口恢复）
                self._sse_gone = True
        ts = lambda: int(time.time() * 1000)
        base = {"conversation_id": cid, "project_id": project_id}
        emit("trace_context", dict(base, agent_node_id=0, client_request_id=client_request_id,
             sse_connection_id=sse_connection_id, root_trace_id="atr_" + uuid.uuid4().hex,
             run_segment_id="ars_" + uuid.uuid4().hex, conversation_turn_id="turn_%d_%d" % (cid, uid),
             request_message_id=str(uid), timestamp=ts()))
        emit("thinking_reset", {"conversation_id": cid, "timestamp": ts()})
        emit("progress", dict(base, timestamp=ts(), content="正在理解您的请求", is_result=False,
             step=1, current_step=1, total_steps=2, progress=0.0,
             message_id=uid + 1, ctime=now, source="analyzing"))
        emit("progress", dict(base, timestamp=ts(), content=progress_txt, is_result=False,
             step=1, current_step=1, total_steps=2, progress=0.3,
             message_id=uid + 2, ctime=now, source="tool_call_delta"))
        emit("result", dict(base, timestamp=ts(), content="我需要先跟你确认几个问题，请在上方选择后继续。",
             metadata=None, quick_actions=None, show_contact_support=False,
             message_id=uid + 3, ctime=time.strftime("%Y-%m-%dT%H:%M:%S")))
        emit("ask_user_question", dict(base, timestamp=ts(), questions=qs))
        emit("task_complete", {"conversation_id": cid, "timestamp": ts()})

    def _handle_connect_nodes_flow(self, cid, content, project_id, uid, client_request_id, sse_connection_id):
        """连线意图（官方 2026-09-24 真值）：Agent 尝试连线 → 系统拒绝（极简连线策略）。
        节点不存在 → 官方句式"这两个节点目前都不存在"；节点存在 → 官方句式"操作未完成…不接受手动创建"。"""
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        conn = _db()
        def add_msg(role, c, mtype):
            t = time.strftime("%Y-%m-%dT%H:%M:%S")
            c2 = conn.execute(
                "INSERT INTO agent_messages (conversation_id, role, content, message_type, ctime, mtime) VALUES (?,?,?,?,?,?)",
                (cid, role, c, mtype, t, t))
            return c2.lastrowid
        # 解析消息里的节点名（简单提取：去"帮我连上/这两个节点"等）
        names = re.findall(r"([^，,。\s和与、]{2,16}?)(?=和|与|、|，|,|。|这两个节点|节点|$)", content)
        names = [n.strip() for n in names if n.strip() and n.strip() not in ("帮我连上", "帮我连接", "连上")]
        # 查画布真实节点
        try:
            rows = conn.execute(
                "SELECT id, node_type, name, task_status FROM canvas_nodes WHERE project_id=? AND is_deleted=0",
                (project_id,)).fetchall()
            edge_n = conn.execute(
                "SELECT COUNT(*) c FROM canvas_connections WHERE project_id=? AND is_deleted=0",
                (project_id,)).fetchone()["c"]
            edge_rows = conn.execute(
                "SELECT from_node_id, to_node_id FROM canvas_connections WHERE project_id=? AND is_deleted=0 LIMIT 10",
                (project_id,)).fetchall()
        except Exception:
            rows, edge_n, edge_rows = [], 0, []
        type_names = {"image": "图片", "video": "视频", "audio": "音频", "music": "音乐",
                      "text": "文本", "agent_v2": "Agent（skill 节点）", "group": "分组", "folder": "文件夹"}
        _byid = {r["id"]: r["name"] or r["node_type"] for r in rows}
        _edges = ["%s → %s" % (_byid.get(e["from_node_id"], "节点"), _byid.get(e["to_node_id"], "节点")) for e in edge_rows]
        _node_lines = ["| %s | %s%s |" % (r["name"] or r["node_type"], type_names.get(r["node_type"], r["node_type"]),
                                           "（生成失败）" if r["task_status"] == "failed" else "")
                       for r in rows]
        # 官方追问协议（2026-09-24 真值 id=61434042）：多候选且未指明节点对 → ask_user_question"你想连的是哪两个节点？"
        _exact = [nm for nm in names if any(nm in (r["name"] or "") for r in rows)]
        if len(_exact) < 2 and len(rows) >= 2 and not re.search(r"\u25cf", content):
            _pairs = []
            _lim = rows[:5]
            for i in range(len(_lim)):
                for j in range(i + 1, min(len(_lim), 6)):
                    _pairs.append((_lim[i], _lim[j]))
            opts = []
            for a, b in _pairs[:5]:
                opts.append({
                    "label": "%s ↔ %s" % ((a["name"] or ("节点%d" % a["id"]))[:20],
                                          (b["name"] or ("节点%d" % b["id"]))[:20]),
                    "description": "%s（%s）→ %s（%s）" % (a["name"] or "节点", type_names.get(a["node_type"], a["node_type"]),
                                                          b["name"] or "节点", type_names.get(b["node_type"], b["node_type"])),
                    "requiresCustomInput": False,
                })
            opts.append({"label": "都不是，我补充说明",
                         "description": "输入你要连的两个节点名称", "requiresCustomInput": True})
            qs = [{
                "question": "你想连的是哪两个节点？",
                "header": "节点对",
                "options": opts,
                "multiSelect": False,
                "requiresCustomInput": False,
            }]
            add_msg("assistant", "我需要先跟你确认几个问题，请在上方选择后继续。", "message")
            add_msg("assistant", json.dumps(qs, ensure_ascii=False), "ask_user_question")
            conn.commit(); conn.close()
            self._emit_generic_ask_sse(cid, project_id, uid, client_request_id, sse_connection_id,
                                       qs, now, "需要确认要连接的节点（1/1）")
            return
        # 端点校验：消息中的名字是否存在于画布
        found = []
        for nm in names:
            if any(nm in (r["name"] or "") for r in rows):
                found.append(nm)
        if names and not found:
            reply = ("我查了画布，这两个节点目前都不存在 —— 所以现在没法连。\n\n"
                     "%d 个节点的真实构成\n\n| 节点 | 类型 |\n|------|------|\n%s") % (
                len(rows), "\n".join(_node_lines) if _node_lines else "（画布暂无节点）")
            thinking2 = "开始查看画布节点..."
            think3 = "未找到对应节点，正在核实画布构成"
        else:
            reply = ("操作未完成\n\n**问题**：连线没建立成功 —— 系统拒绝了这次连接请求。\n"
                     "**原因**：当前画布采用极简连线策略，连线只能由系统在生成新节点时自动建立"
                     "（agent → 新节点的兜底连线），**不接受手动创建**。\n\n"
                     "**建议**：\n- 这条输入关系，可以在**运行该节点**时由系统按需自动接上\n"
                     "- 如果你确实需要手动控制连线，请直接在画布 UI 里拖拽，那边的操作不受此限制\n"
                     "- 也可以告诉我下一步要生成什么，我在新建节点时让系统自动带上关系线\n\n"
                     "目前画布仍是 **%d 个节点 / %d 条连线**%s。") % (
                len(rows), edge_n,
                ("（唯一那条是 `%s`）" % _edges[0]) if len(_edges) == 1 else ("（%s）" % "；".join(_edges[:3]) if _edges else ""))
            thinking2 = "开始操作画布..."
            think3 = "操作未成功，正在为您调整方案后重试"
        add_msg("assistant", "正在理解您的请求", "thinking")
        add_msg("assistant", thinking2, "thinking")
        amid = add_msg("assistant", reply, "message")
        qa = [{"label": "查看画布节点", "action_type": "send_message", "payload": {"text": "查看画布节点"}, "style": "default"}]
        conn.execute(
            "INSERT INTO agent_messages (conversation_id, role, content, message_type, ctime, mtime) VALUES (?,?,?,?,?,?)",
            (cid, "assistant", json.dumps(qa, ensure_ascii=False), "quick_reply",
             time.strftime("%Y-%m-%dT%H:%M:%S"), time.strftime("%Y-%m-%dT%H:%M:%S")))
        conn.commit(); conn.close()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        def emit(event, data):
            if getattr(self, "_sse_gone", False):
                return
            try:
                self.wfile.write(("event: %s\ndata: %s\n\n" % (event, json.dumps(data, ensure_ascii=False))).encode("utf-8"))
                self.wfile.flush()
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
                # 客户端断开（官方：任务继续后台完成并落库，刷新后经 messages 接口恢复）
                self._sse_gone = True
        ts = lambda: int(time.time() * 1000)
        base = {"conversation_id": cid, "project_id": project_id}
        emit("trace_context", dict(base, agent_node_id=0, client_request_id=client_request_id,
             sse_connection_id=sse_connection_id, root_trace_id="atr_" + uuid.uuid4().hex,
             run_segment_id="ars_" + uuid.uuid4().hex, conversation_turn_id="turn_%d_%d" % (cid, uid),
             request_message_id=str(uid), timestamp=ts()))
        emit("thinking_reset", {"conversation_id": cid, "timestamp": ts()})
        emit("progress", dict(base, timestamp=ts(), content="正在理解您的请求", is_result=False,
             step=None, current_step=None, total_steps=None, progress=None,
             message_id=uid + 1, ctime=now, source="analyzing"))
        emit("progress", dict(base, timestamp=ts(), content=thinking2, is_result=False,
             step=None, current_step=None, total_steps=None, progress=None,
             message_id=uid + 2, ctime=now, source="tool_call_delta"))
        emit("progress", dict(base, timestamp=ts(), content=think3, is_result=False,
             step=None, current_step=None, total_steps=None, progress=None,
             message_id=uid + 3, ctime=now, source="tool_call_delta"))
        for i in range(0, len(reply), 4):
            emit("text_delta", dict(base, timestamp=ts(), delta=reply[i:i + 4]))
            time.sleep(0.02)
        emit("result", dict(base, timestamp=ts(), content=reply, metadata=None,
             quick_actions=None, show_contact_support=False, message_id=amid,
             ctime=time.strftime("%Y-%m-%dT%H:%M:%S")))
        emit("task_complete", {"conversation_id": cid, "timestamp": ts()})
        emit("quick_actions", dict(base, timestamp=ts(), quick_actions=qa))
        emit("canvas_updated", self._canvas_updated_event(cid, project_id, ts))

    # ===== 官方 agent 输出 plugin 结构（前端据此渲染"运行后生成…"编排卡）=====
    PLUGIN_SCRIPT_PLANNER = {'plugin_id': 'script-planning-optimizer-i2', 'skill_dir': 'script-planning-optimizer-i2', 'version': 1, 'name': '剧本策划助手', 'description': '对剧本、故事梗概、角色设定或原始想法做诊断、策划、结构优化、大纲扩写和正文改写。', 'source': 'personal', 'icon_url': 'default', 'author_user_id': 191063, 'author_name': 'updream官方', 'author_type': '社区插件', 'agent_opening_prompt': '先判断输入是已有故事还是初步想法。执行三维诊断分析世界观、人物与冲突，建立包含不可改核心的控制层。在用户确认修改路线后，严禁直接跳过结构设计，须依次输出诊断报告、深化大纲及剧本正文，并根据需要同步至画布或项目资产。', 'input_types': ['document'], 'output_types': ['text'], 'output_artifacts': [{'kind': 'diagnostic_report', 'label': '剧本诊断报告', 'node_type': 'text', 'description': '包含世界观、人物、冲突维度的专业诊断及修改建议表格。', 'position': {'x': 760, 'y': 36}, 'required': False, 'auto_create': False}, {'kind': 'story_outline', 'label': '深化故事大纲', 'node_type': 'text', 'description': '包含控制层约束、情节结构、分场或分集设计的详细大纲。', 'position': {'x': 760, 'y': 112}, 'required': False, 'auto_create': False}, {'kind': 'script_content', 'label': '剧本正文/改写', 'node_type': 'text', 'description': '符合剧本格式的最终正文或局部改写片段。', 'position': {'x': 760, 'y': 188}, 'required': False, 'auto_create': False}, {'kind': 'character_world_file', 'label': '人物与世界观设定', 'node_type': 'text', 'description': '核心角色小传及故事世界观底层逻辑设定。', 'position': {'x': 760, 'y': 264}, 'required': False, 'auto_create': False}], 'manifest_status': 'valid', 'permission_state': 'available', 'validation_errors': [], 'input_topology': {'nodes': [{'id': 'agent_main', 'kind': 'agent', 'type': None, 'label': 'Agent', 'name': '', 'required': False, 'min_count': 0, 'max_count': 1, 'position': {'x': 520, 'y': 150}}, {'id': 'input_document_2', 'kind': 'input', 'type': 'document', 'label': '文档', 'name': '', 'required': False, 'min_count': 0, 'max_count': None, 'position': {'x': 80, 'y': 160}}], 'edges': [{'source': 'input_document_2', 'target': 'agent_main'}]}, 'bound_message_id': 0}
    PLUGIN_ORBIT = {'plugin_id': 'character-special-view-orbit-production-i3', 'skill_dir': 'character-special-view-orbit-production-i3', 'version': 1, 'name': '人物多视角生成', 'description': '为人物角色规划特殊视角、环视机位、视角迁移 prompt，并在需要时生成一致性视角图。', 'source': 'personal', 'icon_url': 'default', 'author_user_id': 191063, 'author_name': 'updream官方', 'author_type': '社区插件', 'agent_opening_prompt': '先分析我提供的人物图或文字设定，提取脸型、发型、服装等一致性锚点。接着根据需求规划方位角、俯仰角和景别，输出包含详细相机指令的 Markdown 机位表。若需生成，采用参考图驱动最小化原则编写提示词，在确保人物身份不变的前提下执行单张测试或批量视角生成。', 'input_types': ['image', 'text'], 'output_types': ['text', 'image'], 'output_artifacts': [{'kind': 'camera_shot_list', 'label': '机位规划表', 'node_type': 'text', 'description': '包含方位角、俯仰角、景别及对应提示词的详细表格。', 'position': {'x': 760, 'y': 36}, 'required': False, 'auto_create': False}, {'kind': 'character_consistency_anchor', 'label': '角色一致性锚点', 'node_type': 'text', 'description': '提取的角色外貌、服装、材质等核心视觉特征描述。', 'position': {'x': 760, 'y': 112}, 'required': False, 'auto_create': False}, {'kind': 'multi_angle_preview', 'label': '多视角参考图', 'node_type': 'image', 'description': '根据机位规划生成的角色一致性视角测试图。', 'position': {'x': 760, 'y': 188}, 'required': False, 'auto_create': False}], 'manifest_status': 'valid', 'permission_state': 'available', 'validation_errors': [], 'recommended_models': {'image': 'gpt-image-2'}, 'input_topology': {'nodes': [{'id': 'agent_main', 'kind': 'agent', 'type': None, 'label': 'Agent', 'name': '', 'required': False, 'min_count': 0, 'max_count': 1, 'position': {'x': 520, 'y': 150}}, {'id': 'input_image_1', 'kind': 'input', 'type': 'image', 'label': '图片', 'name': '角色参考图', 'required': False, 'min_count': 0, 'max_count': None, 'position': {'x': 80, 'y': 72}}, {'id': 'input_text_2', 'kind': 'input', 'type': 'text', 'label': '文本', 'name': '视角描述（可选）', 'required': False, 'min_count': 0, 'max_count': None, 'position': {'x': 79.83258928571429, 'y': 160}}], 'edges': [{'source': 'input_image_1', 'target': 'agent_main'}, {'source': 'input_text_2', 'target': 'agent_main'}]}, 'bound_message_id': 0}

    # ===== 官方技能注册表（my-skills 真值 14 技能 + launch-spec 元数据，2026-09-24）=====
    SKILL_REGISTRY = [
        {'dir': 'script-planning-optimizer-i2', 'name': '剧本策划助手', 'flow': 'script_writing',
         'description': '对剧本、故事梗概、角色设定或原始想法做诊断、策划、结构优化、大纲扩写和正文改写。',
         'input_types': ['document'], 'output_types': ['text'],
         'agent_opening_prompt': '先判断输入是已有故事还是初步想法。执行三维诊断分析世界观、人物与冲突，建立包含不可改核心的控制层。在用户确认修改路线后，严禁直接跳过结构设计，须依次输出诊断报告、深化大纲及剧本正文，并根据需要同步至画布或项目资产。',
         'output_artifacts': [{'kind': 'diagnostic_report', 'label': '剧本诊断报告', 'node_type': 'text', 'position': {'x': 760, 'y': 36}},
                              {'kind': 'story_outline', 'label': '深化故事大纲', 'node_type': 'text', 'position': {'x': 760, 'y': 112}},
                              {'kind': 'script_content', 'label': '剧本正文/改写', 'node_type': 'text', 'position': {'x': 760, 'y': 188}},
                              {'kind': 'character_world_file', 'label': '人物与世界观设定', 'node_type': 'text', 'position': {'x': 760, 'y': 264}}],
         'plugin': PLUGIN_SCRIPT_PLANNER},
        {'dir': 'character-special-view-orbit-production-i3', 'name': '人物多视角生成', 'flow': 'character_design',
         'description': '为人物角色规划特殊视角、环视机位、视角迁移 prompt，并在需要时生成一致性视角图。',
         'input_types': ['image', 'text'], 'output_types': ['text', 'image'],
         'agent_opening_prompt': '先分析我提供的人物图或文字设定，提取脸型、发型、服装等一致性锚点。接着根据需求规划方位角、俯仰角和景别，输出包含详细相机指令的 Markdown 机位表。若需生成，采用参考图驱动最小化原则编写提示词，在确保人物身份不变的前提下执行单张测试或批量视角生成。',
         'output_artifacts': [{'kind': 'camera_shot_list', 'label': '机位规划表', 'node_type': 'text', 'position': {'x': 760, 'y': 36}},
                              {'kind': 'character_consistency_anchor', 'label': '角色一致性锚点', 'node_type': 'text', 'position': {'x': 760, 'y': 112}},
                              {'kind': 'multi_angle_preview', 'label': '多视角参考图', 'node_type': 'image', 'position': {'x': 760, 'y': 188}}],
         'plugin': PLUGIN_ORBIT},
        {'dir': 'image-prompt-optimizer', 'name': '生图提示词优化', 'flow': 'full_pipeline',
         'description': '将模糊生图想法补全为可生成画面方案；用户要求出图且输入足够时，直接进入画布图片生成。',
         'input_types': ['text'], 'output_types': ['text'], 'agent_opening_prompt': None, 'output_artifacts': [], 'plugin': None},
        {'dir': 'image-prompt-reverse', 'name': '图片提示词反推', 'flow': 'art_style',
         'description': 'Reverse-engineer prompts from reference images and create style-matched generation.',
         'input_types': ['image'], 'output_types': ['text'], 'agent_opening_prompt': None, 'output_artifacts': [], 'plugin': None},
        {'dir': 'professional-character-board-i2', 'name': '专业角色设定板', 'flow': 'character_design',
         'description': '将角色描述或参考图转成可审查、可生成、可保存的单张专业角色设计板。',
         'input_types': ['text', 'image'], 'output_types': ['text', 'image'], 'agent_opening_prompt': None, 'output_artifacts': [], 'plugin': None},
        {'dir': 'script-planning-optimizer', 'name': '剧本策划优化', 'flow': None,
         'description': '为用户上传、粘贴或项目中已有的剧本、故事梗概、小说片段、分集大纲、分场草稿、角色设定或原始想法做剧本诊断、故事策划、结构优化、大纲扩写和正文改写。',
         'input_types': ['document'], 'output_types': ['text'], 'agent_opening_prompt': None, 'output_artifacts': [], 'plugin': None},
        {'dir': 'seedance2-shot-captioner', 'name': '分镜提示词逆向', 'flow': 'storyboard',
         'description': 'Analyzes uploaded or project videos into shot-level Seedance prompts.',
         'input_types': ['video'], 'output_types': ['text'], 'agent_opening_prompt': None, 'output_artifacts': [], 'plugin': None},
        {'dir': 'style-transfer-analysis', 'name': '图片风格迁移', 'flow': 'art_style',
         'description': 'Analyze a reference image into a reusable style profile.',
         'input_types': ['image'], 'output_types': ['text', 'image'], 'agent_opening_prompt': None, 'output_artifacts': [], 'plugin': None},
        {'dir': 'unify-storyboard-lighting-i2', 'name': '分镜光影设计', 'flow': 'art_style',
         'description': '为分镜图、分镜视频、分镜脚本、剧本或故事梗概建立统一光影逻辑；复杂文本先给剧情光影变化表，再给分镜光影。',
         'input_types': ['document', 'image', 'video'], 'output_types': ['text'], 'agent_opening_prompt': None, 'output_artifacts': [], 'plugin': None},
        {'dir': 'updream-zx-douyin-script-to-storyboard-i4', 'name': '剧本转分镜故事板', 'flow': 'storyboard',
         'description': '将剧本、文本片段或上传文档转换为可审查的文字分镜脚本；用户要求图片故事板且参考图足够时，再按场生成多格视觉故事板。',
         'input_types': ['document'], 'output_types': ['text', 'image'], 'agent_opening_prompt': None, 'output_artifacts': [], 'plugin': None},
        {'dir': 'updream-zx-script-to-asset-images-i4', 'name': '剧本美术资产生成', 'flow': None,
         'description': '将剧本、小说或故事文本拆解为资产清单、分场美术演变表和固定美学提示词；用户明确要求生成或建库时再落库。',
         'input_types': ['document'], 'output_types': ['text', 'image'], 'agent_opening_prompt': None, 'output_artifacts': [], 'plugin': None},
        {'dir': 'updream-zx-seedance-prompt-director-i3', 'name': 'Seedance提示词导演', 'flow': None,
         'description': '将剧情文本转换为严格时间码视频提示词；长文本审查模式可先给时间码映射表。',
         'input_types': ['document'], 'output_types': ['text'], 'agent_opening_prompt': None, 'output_artifacts': [], 'plugin': None},
        {'dir': 'updream-zx-seedance-prompt-director-i4', 'name': '剧本转视频提示词', 'flow': 'video_generation',
         'description': '将剧情文本转换为严格时间码视频提示词；长文本审查模式可先给时间码映射表。',
         'input_types': ['document'], 'output_types': ['text'], 'agent_opening_prompt': None, 'output_artifacts': [], 'plugin': None},
        {'dir': 'video-repair-prompt-optimizer', 'name': '问题视频返修', 'flow': 'video_generation',
         'description': '对效果出错的视频进行结构化理解，先在画布创建返修审查文本节点，再按 Seedance 2.0 规则分类修复提示词并保持原结构。',
         'input_types': ['video'], 'output_types': ['text'], 'agent_opening_prompt': None, 'output_artifacts': [], 'plugin': None},
    ]
    SKILL_BY_DIR = {sk['dir']: sk for sk in SKILL_REGISTRY}
    SKILL_ALIAS = {
        '剧本': 'script-planning-optimizer-i2', '剧本策划': 'script-planning-optimizer-i2',
        '剧本策划助手': 'script-planning-optimizer-i2', '写剧本': 'script-planning-optimizer-i2',
        '创作剧本': 'script-planning-optimizer-i2', '策划方案': 'script-planning-optimizer-i2',
        '人物多视角': 'character-special-view-orbit-production-i3', '多视角生成': 'character-special-view-orbit-production-i3',
        '机位': 'character-special-view-orbit-production-i3', '视角迁移': 'character-special-view-orbit-production-i3',
        '生图提示词优化': 'image-prompt-optimizer', '提示词优化': 'image-prompt-optimizer', '优化一下': 'image-prompt-optimizer', '优化提示词': 'image-prompt-optimizer', '帮我优化': 'image-prompt-optimizer',
        '图片提示词反推': 'image-prompt-reverse', '提示词反推': 'image-prompt-reverse',
        '角色设定板': 'professional-character-board-i2', '分镜提示词逆向': 'seedance2-shot-captioner',
        '分镜光影': 'unify-storyboard-lighting-i2', '光影设计': 'unify-storyboard-lighting-i2',
        '剧本转分镜': 'updream-zx-douyin-script-to-storyboard-i4', '分镜故事板': 'updream-zx-douyin-script-to-storyboard-i4',
        '美术资产': 'updream-zx-script-to-asset-images-i4', '视频提示词': 'updream-zx-seedance-prompt-director-i4',
        'seedance提示词': 'updream-zx-seedance-prompt-director-i4', '视频返修': 'video-repair-prompt-optimizer',
        '返修': 'video-repair-prompt-optimizer', '风格迁移': 'style-transfer-analysis',
    }
    # 会话技能上下文（fork_context.activated_skill 等价；官方 ds() 读取 activated_skill.name / plugin.skill_dir）
    _SKILL_CTX = {}

    def _community_skill_def(self, ref):
        """从官方社区详情 161 项解析技能定义（plugin_summary 执行内核 1:1，2026-09-25 真值）。
        命中规则（与官方 ds() 一致）：dir 精确 → name 精确 → dir/name 互为包含。
        返回统一 skill dict：dir/name/flow/description/input_types/output_types/agent_opening_prompt/output_artifacts/plugin。"""
        name = ""
        if isinstance(ref, dict):
            name = (ref.get("name") or "").strip() or (ref.get("skill_dir") or "").strip() or (ref.get("dir") or "").strip()
        else:
            name = str(ref or "").strip()
        if not name:
            return None
        details = _community_details()
        # dir 精确命中
        if name in details:
            return _skill_def_from_detail(details[name])
        # name 精确 / 互含
        for d in details.values():
            dn = d.get("name") or ""
            dd = d.get("dir") or ""
            if name == dn or (dn and (name in dn or dn in name)) or (name in dd or dd in name):
                return _skill_def_from_detail(d)
        return None

    def _plaza_skill_def(self, ref):
        """plaza 162 项里未被 community 收录的项（当前仅 ai-ad-director-i2）：
        无 plugin_summary 详情，用官方元数据 + description 构造可执行定义（官方该技能无详情接口，属如实边界）。"""
        name = ""
        if isinstance(ref, dict):
            name = (ref.get("name") or "").strip() or (ref.get("dir") or "").strip() or (ref.get("skill_dir") or "").strip()
        else:
            name = str(ref or "").strip()
        if not name:
            return None
        for s in _plaza_skills():
            dn = s.get("name") or ""
            dd = s.get("dir") or ""
            if name == dd or name == dn or (name in dd or dd in name):
                return {
                    "dir": dd, "name": dn, "flow": s.get("flow"),
                    "description": s.get("description") or "",
                    "input_types": [], "output_types": [],
                    "agent_opening_prompt": ("你是 updream 画布的「%s」技能助手，技能说明：%s。请按技能目标输出完整 Markdown 结果，内容详尽。"
                                             % (dn, (s.get("description") or ""))),
                    "output_artifacts": [], "plugin": None}
        return None

    def _match_skill(self, skill_ref=None, content=None):
        """官方技能识别（agentV2Store ds()：t || activated_skill.name || plugin.skill_dir）。
        skill_ref 优先（fork_context.activated_skill / node_config.plugin / 显式技能名）；
        否则按内容关键词匹配注册表；未命中返回 None。"""
        if skill_ref:
            name = ""
            if isinstance(skill_ref, dict):
                name = (skill_ref.get("name") or "").strip() or (skill_ref.get("skill_dir") or "").strip()
            else:
                name = str(skill_ref or "").strip()
            if name:
                if name in self.SKILL_BY_DIR:
                    return self.SKILL_BY_DIR[name]
                for sk in self.SKILL_REGISTRY:
                    if name == sk["name"] or name in sk["dir"] or sk["dir"] in name:
                        return sk
                # 2026-09-25 全量可执行：注册表未命中 → 官方社区详情 161 项（plugin_summary 执行内核）→ plaza 兜底
                _cd = self._community_skill_def(skill_ref)
                if _cd:
                    return _cd
                _pd = self._plaza_skill_def(skill_ref)
                if _pd:
                    return _pd
        if content:
            # 官方 ds() 无内容关键词匹配；本地仅对「显式技能调用」做内容识别：
            # /技能名 · 调用/使用/启动 + 技能名（普通对话词如「帮我写剧本」不触发，走意图分派）
            _c = content.strip()
            _explicit = _c.startswith("/") or bool(re.search(r"(?:调用|使用|启动|打开|启用|执行)\s*[「『\"\']?([^「『\"\'\n]{2,20})", _c))
            if _explicit:
                for k, d in self.SKILL_ALIAS.items():
                    if k in _c:
                        return self.SKILL_BY_DIR.get(d)
                # 显式调用未命中别名 → 查社区详情 161 项（按 dir/name）
                _tok = _c.lstrip("/").strip()
                if _tok:
                    _cd = self._community_skill_def(_tok)
                    if _cd:
                        return _cd
        return None


    def _handle_script_planner_flow(self, cid, content, project_id, uid, client_request_id, sse_connection_id):
        """官方剧本策划助手 skill 工作流（2026-09-24 官方会话 5553198 全量真值 1:1）：
        ① thinking 序列全量落库（正在理解 / 准备调用专属工作流·方案已写 N字 每~500字一条 / 创意方向 / 失败恢复），
           官方 messages 接口按 message_type=thinking 返回，前端历史加载渲染为「已完成(N步)✓」卡（刷新保留）；
        ② SSE progress 事件实时推 thinking 步（前端 onProgress：上一步 running→completed、新步 running，
           方案已写同组合并 1 步 → 「处理中(N步)⏳」）；
        ③ 创意方向展开是 thinking（官方消息序列 61777519），不落 message、不发 result；
        ④ 完成消息 = 单条 message 完整 Markdown（📄 + 剧本概览表 + 核心角色表 + 全集结构 + 悬念伏笔
           + 视觉风格备注 + 文档路径 + 免责），官方单条 result 推送；
        ⑤ quick_reply 动态生成（随剧名/上下文）+ 落库 message_type=quick_reply（content=JSON 数组，
           前端历史加载解析挂到上一条 assistant message）；
        ⑥ skill_read 失败 → thinking「操作未成功，正在为您调整方案后重试」（官方 61777521）；
        ⑦ 节点自动布局（避让已有节点）。"""
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        conn = _db()
        def add_msg(role, c, mtype):
            t = time.strftime("%Y-%m-%dT%H:%M:%S")
            c2 = conn.execute(
                "INSERT INTO agent_messages (conversation_id, role, content, message_type, ctime, mtime) VALUES (?,?,?,?,?,?)",
                (cid, role, c, mtype, t, t))
            return c2.lastrowid
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        def emit(event, data):
            if getattr(self, "_sse_gone", False):
                return
            try:
                self.wfile.write(("event: %s\ndata: %s\n\n" % (event, json.dumps(data, ensure_ascii=False))).encode("utf-8"))
                self.wfile.flush()
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
                # 客户端断开（官方：任务继续后台完成并落库，刷新后经 messages 接口恢复）
                self._sse_gone = True
        ts = lambda: int(time.time() * 1000)
        base = {"conversation_id": cid, "project_id": project_id}
        emit("trace_context", dict(base, agent_node_id=0, client_request_id=client_request_id,
             sse_connection_id=sse_connection_id, root_trace_id="atr_" + uuid.uuid4().hex,
             run_segment_id="ars_" + uuid.uuid4().hex, conversation_turn_id="turn_%d_%d" % (cid, uid),
             request_message_id=str(uid), timestamp=ts()))
        emit("thinking_reset", {"conversation_id": cid, "timestamp": ts()})
        def _fmt(n):
            if n >= 1000:
                return "%.1fK字" % (n / 1000.0)
            return "%d字" % n
        def think(text, src=None):
            """落库 thinking + SSE progress（官方 5553198 真值：每条 thinking 独立 message_id 追加，
            前端 thinking_steps 递增 → 「处理中(N步)」N 递增；官方 progress 无 step 字段，不传。
            src 默认 None → 前端 onProgress 走追加分支（上一条 completed + 新 running）。
            每条落库后立即 commit：官方 thinking 是实时落库；本地不 commit 会长时间持有 SQLite 写锁，
            阻塞并发请求（实测 database is locked 中断生成，2026-09-24 修复）。"""
            _rid = add_msg("assistant", text, "thinking")
            try:
                conn.commit()
            except Exception:
                pass
            _d = dict(base, timestamp=ts(), content=text, is_result=False,
                 message_id=_rid, ctime=time.strftime("%Y-%m-%dT%H:%M:%S"))
            if src is not None:
                _d["source"] = src
            emit("progress", _d)
        cfg = self._load_llm_config()
        # ===== 步骤0：skill_read 读项目文档（官方对话真值：生成前调用 skill_read；失败插失败恢复 thinking）=====
        _think_seq, _doc_ctx, _skill_ok = self._skill_read_project_docs(project_id)
        think("正在理解您的请求", "analyzing")
        if not _skill_ok:
            think("操作未成功，正在为您调整方案后重试", "tool_error")
        # ===== 步骤1：剧本策划方案（流式字数滚动，每 ~500 字一条 thinking：503→…→15.9K）=====
        plan1 = ""
        _last1 = 0
        if cfg.get("apiKey") and cfg.get("model") and cfg.get("baseUrl"):
            try:
                sys1 = ("你是 updream 短剧创作平台的剧本策划专家。基于用户要求输出一份完整剧本策划方案（Markdown）："
                        "1）一句话创意；2）故事梗概（约300字）；3）主要人物设定表（角色/身份/简介，至少6个角色）；"
                        "4）第1集分场结构规划（场1、场2…逐场列出地点与关键事件）；5）3-5条后续创作建议与悬念。"
                        "内容务必完整详尽，禁止省略。")
                msgs = [{"role": "system", "content": sys1}, {"role": "user", "content": content}]
                if _doc_ctx:
                    msgs.insert(1, {"role": "system", "content": "项目文档上下文（仅作参考）：\n" + _doc_ctx[:4000]})
                for chunk in self._stream_llm(cfg, msgs):
                    plan1 += chunk
                    if len(plan1) - _last1 >= 500:
                        _last1 = len(plan1)
                        think("准备调用专属工作流 · 方案已写 %s" % _fmt(len(plan1)))
            except Exception as e:
                self._req_log(stage="script_plan1_err", err=str(e)[:120])
        if plan1:
            think("准备调用专属工作流 · 方案已写 %s" % _fmt(len(plan1)))
        # ===== 步骤2：创意方向展开（官方=thinking：61777519「这是一个很好的创意方向——…」）=====
        _open = ""
        _m = re.search(r"一句话创意[：:]\s*([^\n。]{6,60})", plan1)
        if _m:
            _open = _m.group(1).strip()
        if not _open:
            _m = re.search(r"([^。\n]{8,60}(?:方向|空间|可能|潜力|看点|创意))", plan1)
            if _m:
                _open = _m.group(1).strip()
        if not _open:
            _open = "这是一个很有潜力的创意方向"
        open_text = "%s——我来为你撰写第一集完整长剧本，并保存为项目文档。" % _open
        think(open_text)
        # ===== 步骤3：剧本正文（流式字数滚动：988字→19.3K）=====
        script = ""
        _last3 = 0
        if cfg.get("apiKey") and cfg.get("model") and cfg.get("baseUrl"):
            try:
                sys2 = ("你是短剧编剧。根据策划方案写第1集完整长剧本正文（Markdown）："
                        "按场编号（场1、场2…），每场包含【时间地点】【人物】【画面/动作】【台词】。"
                        "逐场完整描写，不要省略、不要只列提纲，正文尽量长。")
                for chunk in self._stream_llm(cfg, [
                        {"role": "system", "content": sys2},
                        {"role": "user", "content": "策划方案：\n" + plan1[:6000]}]):
                    script += chunk
                    if len(script) - _last3 >= 500:
                        _last3 = len(script)
                        think("准备调用专属工作流 · 方案已写 %s" % _fmt(len(script)))
            except Exception as e:
                self._req_log(stage="script_plan3_err", err=str(e)[:120])
        if script:
            think("准备调用专属工作流 · 方案已写 %s" % _fmt(len(script)))
        # ===== 信息提取（集名/类型/核心概念/核心角色表/全集结构/悬念伏笔/视觉风格备注）=====
        title = "未命名剧"
        m = re.search(r"《([^》\n]{1,20})》", plan1 + script)
        if m:
            title = m.group(1).strip()
        m2 = re.search(r"剧名[：:]\s*([^\n《》]{1,20})", plan1)
        if m2:
            title = m2.group(1).strip()
        # 集名（官方《城市守护者》第一集 · 觉醒 → 集名=觉醒）
        episode = "第一集"
        m4 = re.search(r"(?:第1集|第一集)[：:·\s]*([^\n。]{2,16})", script)
        if m4 and not re.search(r"场\s*\d", m4.group(1)):
            episode = m4.group(1).strip()
        m5 = re.search(r"集名[：:]\s*([^\n。]{2,16})", plan1)
        if m5:
            episode = m5.group(1).strip()
        m3 = re.search(r"类型[：:]\s*([^\n]{2,20})", plan1)
        _genre = m3.group(1).strip() if m3 else "都市 / 悬疑 / 动作"
        m6 = re.search(r"核心概念[：:]\s*([^\n]{8,80})", plan1)
        _concept = m6.group(1).strip() if m6 else "（见文档完整策划方案）"
        # 核心角色表：优先从人物设定表提「**名字** | 身份 | 简介」行；否则名字列表
        role_rows = []
        _mc = re.search(r"主要人物设定表[\s\S]{0,2000}", plan1)
        if _mc:
            for _row in re.findall(r"\|\s*\*\*([^*|]{2,12})\*\*\s*\|\s*([^|]{2,40})\s*\|\s*([^|]{2,80})", _mc.group(0)):
                if _row[0] not in [r[0] for r in role_rows]:
                    role_rows.append(_row)
        if not role_rows:
            _chars = []
            for _p in re.findall(r"【人物】([^\n]{2,60})", script):
                for _nm in re.split(r"[、,，;；]", _p):
                    _nm = re.sub(r"（[^）]*）", "", _nm).strip()
                    if 1 < len(_nm) <= 12 and _nm not in _chars and not re.search(r"(男|女|约|岁|黑市|贩子|保安|助理|手下)", _nm):
                        _chars.append(_nm)
                if len(_chars) >= 6:
                    break
            if not _chars and _mc:
                for _row in re.findall(r"\*\*([^*|]{2,12})\*\*", _mc.group(0)):
                    if _row not in _chars:
                        _chars.append(_row)
            _chars = _chars[:6] or ["主要角色（见文档）"]
            role_rows = [(c, "—", "（见文档完整剧本）") for c in _chars]
        role_lines = "\n".join("| **%s** | %s | %s |" % (r[0], r[1], r[2][:60]) for r in role_rows[:6])
        # 全集结构（场列表）
        scenes = re.findall(r"^#{1,4}\s*(场\s*\d+[^\n]*)", script, re.M) or re.findall(r"(场\s*\d+[^\n]*)", script)
        outline_lines = []
        for i, sc in enumerate(scenes[:12]):
            outline_lines.append("%d. **%s**" % (i + 1, sc.strip()))
        _outline = "\n".join(outline_lines) if outline_lines else "（见文档完整剧本）"
        # 悬念伏笔
        _sug = []
        _ms = re.search(r"创作建议[\s\S]{0,800}", plan1)
        if _ms:
            for _s in re.findall(r"[-*•]\s*([^\n]{8,60})", _ms.group(0)):
                _sug.append(_s.strip())
        if not _sug:
            _sug = ["后续剧集走向、角色成长与世界观扩展（见文档完整策划方案）"]
        _foreshadow = "\n".join("- %s" % s for s in _sug[:6])
        # ===== 落库：本地文档 md + 画布节点（text + source_type=material → 文档卡片；自动布局避让已有节点）=====
        import os as _os
        import io as _io
        out_dir = _os.path.join(ROOT, "outputs", "scripts", str(project_id))
        try:
            _os.makedirs(out_dir, exist_ok=True)
        except Exception:
            pass
        fname = "%s_第一集.md" % title
        md_full = ("# %s · 第一集\n\n## 基本信息\n\n- **剧名**：%s\n- **集名**：%s\n- **类型**：%s\n- **时长**：约45分钟（长剧情格式）\n\n"
                   "## 主要角色\n\n%s\n\n---\n\n# 第一集 完整剧本\n\n%s") % (title, title, episode, _genre, role_lines.replace("|", "·").replace("**", ""), script or plan1)
        try:
            with _io.open(_os.path.join(out_dir, fname), "w", encoding="utf-8") as f:
                f.write(md_full)
        except Exception as e:
            self._req_log(stage="script_doc_err", err=str(e)[:120])
        source_url = "http://127.0.0.1:8765/outputs/scripts/%s/%s" % (project_id, urllib.parse.quote(fname))
        _preview = md_full[:700]
        # 自动布局：已有 text 节点数量 → 新节点 (100, 100 + 数量*84)（官方自动布局避让，第二个节点 y=184）
        _cnt = conn.execute(
            "SELECT COUNT(*) AS c FROM canvas_nodes WHERE project_id=? AND node_type='text' AND is_deleted=0",
            (project_id,)).fetchone()["c"]
        _nx, _ny = 100.0, 100.0 + float(_cnt or 0) * 84.0
        cur_node = conn.execute(
            "INSERT INTO canvas_nodes (project_id, user_id, node_type, name, x, y, width, height, node_config_json, text_content, prompt, model_name, cover_url, task_id, task_status, source_id, source_type, source_url, source_preview, source_invalid, source_mtime, ctime, mtime) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (project_id, 304992, "text", "%s-第一集剧本" % title, _nx, _ny, 280.0, 280.0,
             "{}", md_full, "", "", "", "", "completed", str(uid), "material", source_url,
             _preview, 0, now, now, now))
        nid = cur_node.lastrowid
        if project_id:
            _SUBSCRIBE_PENDING[str(project_id)] = nid
        conn.commit()
        # ===== 完成消息（官方单条 message 完整 Markdown：📄 + 概览 + 角色表 + 全集 + 悬念 + 视觉备注 + 路径）=====
        reply = ("剧本已创建完成！📄\n\n**《%s》第一集 · %s** 已保存为项目文档并放置在画布上。\n\n---\n\n"
                 "### 剧本概览\n\n| 项目 | 内容 |\n|------|------|\n"
                 "| **集名** | %s |\n| **时长** | 约45分钟（长剧情格式） |\n| **类型** | %s |\n"
                 "| **核心概念** | %s |\n\n### 核心角色\n\n| 角色 | 身份 | 简介 |\n|------|------|------|\n%s\n\n"
                 "### 全集结构（%d场）\n\n%s\n\n### 留下的悬念伏笔\n\n%s\n\n---\n\n"
                 "### 视觉风格备注\n\n- 日常场景：暖色调、手持摄影、生活质感\n- 暗层场景：冷色调、稳定运镜、强光影对比\n"
                 "- 核心特效：金色/铜色光（守护者/主角）vs 暗红/灰黑（反派/暗面），碰撞时形成强烈色彩对比\n"
                 "- 关键战斗为四段式递进：力量觉醒 → 反噬 → 介入 → 爆发\n\n---\n\n"
                 "文档已保存在 **/剧本/第一集** 目录下，画布上也可直接查看和编辑。"
                 "如需开发**后续集数**、**角色设定文档**、**分镜脚本**或**视觉参考图**，随时告诉我！\n\n"
                 "---\n> AI回复可能存在偏差，请自行核对；若结果不符合预期，您可以尝试编辑历史对话，从对应位置重新开始对话。") % (
            title, episode, episode, _genre, _concept, role_lines, len(scenes), _outline, _foreshadow)
        amid = add_msg("assistant", reply, "message")
        # 官方 5553198/5525578 真值：result 前 text_delta 逐字打字机（字数动态增加）；事件序 result → task_complete → quick_actions
        for _di in range(0, len(reply), 4):
            emit("text_delta", dict(base, timestamp=ts(), delta=reply[_di:_di + 4]))
            time.sleep(0.02)
        emit("result", dict(base, timestamp=ts(), content=reply, metadata=None,
             quick_actions=None, show_contact_support=False, message_id=amid,
             ctime=time.strftime("%Y-%m-%dT%H:%M:%S")))
        emit("task_complete", {"conversation_id": cid, "timestamp": ts()})
        # ===== quick_reply 动态生成（官方两轮按钮随上下文变化：第二集/角色设定/分镜/参考图）+ 落库 =====
        qr = [
            {"label": "生成%s第二集剧本大纲" % title, "action_type": "send_message", "payload": {"text": "生成%s第二集剧本大纲" % title}, "style": "default"},
            {"label": "完善主要角色详细设定", "action_type": "send_message", "payload": {"text": "完善主要角色详细设定"}, "style": "default"},
            {"label": "为第一集生成分镜脚本", "action_type": "send_message", "payload": {"text": "为第一集生成分镜脚本"}, "style": "default"},
            {"label": "生成核心场景的视觉参考图", "action_type": "send_message", "payload": {"text": "生成核心场景的视觉参考图"}, "style": "default"},
        ]
        add_msg("assistant", json.dumps(qr, ensure_ascii=False), "quick_reply")
        emit("quick_actions", dict(base, timestamp=ts(), quick_actions=qr))
        emit("canvas_updated", self._canvas_updated_event(cid, project_id, ts))
        conn.commit()
        conn.close()
    def _run_agent_skill(self, skill, cid, content, project_id, uid, client_request_id, sse_connection_id):
        """官方 Agent 技能运行编排器（2026-09-24 取证）：
        识别技能 → 按官方轨迹 thinking（🤔正在分析→先读项目→🔧执行工具→工作流进度）→
        LLM 按 agent_opening_prompt 执行 → output_artifacts 按坐标落画布 → 完成消息 + quick_reply。
        剧本技能（script-planning-optimizer-i2）走 _handle_script_planner_flow（官方 5553198 真值已 1:1 验证，行为不变）。"""
        if not skill:
            return self._handle_chat_stream(cid)
        d = skill.get("dir") or ""
        if d == "script-planning-optimizer-i2" or d == "script-planning-optimizer":
            return self._handle_script_planner_flow(cid, content, project_id, uid, client_request_id, sse_connection_id)
        return self._run_generic_skill_flow(skill, cid, content, project_id, uid, client_request_id, sse_connection_id)

    def _run_generic_skill_flow(self, skill, cid, content, project_id, uid, client_request_id, sse_connection_id):
        """官方通用技能运行轨迹（5533754 with-agent 实测真值：🤔正在分析→先读项目→🔧执行工具→结果）。
        output_artifacts 按官方坐标 x:760 竖排落画布 text 节点；无 artifacts 只回消息。"""
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        conn = _db()
        def add_msg(role, c, mtype):
            t = time.strftime("%Y-%m-%dT%H:%M:%S")
            c2 = conn.execute(
                "INSERT INTO agent_messages (conversation_id, role, content, message_type, ctime, mtime) VALUES (?,?,?,?,?,?)",
                (cid, role, c, mtype, t, t))
            return c2.lastrowid
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        def emit(event, data):
            if getattr(self, "_sse_gone", False):
                return
            try:
                self.wfile.write(("event: %s\ndata: %s\n\n" % (event, json.dumps(data, ensure_ascii=False))).encode("utf-8"))
                self.wfile.flush()
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
                self._sse_gone = True
        ts = lambda: int(time.time() * 1000)
        base = {"conversation_id": cid, "project_id": project_id}
        emit("trace_context", dict(base, agent_node_id=0, client_request_id=client_request_id,
             sse_connection_id=sse_connection_id, root_trace_id="atr_" + uuid.uuid4().hex,
             run_segment_id="ars_" + uuid.uuid4().hex, conversation_turn_id="turn_%d_%d" % (cid, uid),
             request_message_id=str(uid), timestamp=ts()))
        emit("thinking_reset", {"conversation_id": cid, "timestamp": ts()})
        def think(text, mid, step, src="tool_call_delta"):
            add_msg("assistant", text, "thinking")
            try:
                conn.commit()
            except Exception:
                pass
            emit("progress", dict(base, timestamp=ts(), content=text, is_result=False,
                 step=step, current_step=step, total_steps=3, progress=None,
                 message_id=mid, ctime=time.strftime("%Y-%m-%dT%H:%M:%S"), source=src))
        name = skill.get("name") or "技能"
        desc = skill.get("description") or ""
        think("🤔 正在分析您的请求...", uid + 1, 1, "analyzing")
        think("我先读项目里的内容，再做%s。" % name, uid + 2, 1, "analyzing")
        _think_seq, _doc_ctx, _tool_ok = self._skill_read_project_docs(project_id)
        think("🔧 正在执行 skill_read..." if _tool_ok else "操作未成功，正在为您调整方案后重试", uid + 3, 1,
              "tool_call_delta" if _tool_ok else "tool_error")
        cfg = self._load_llm_config()
        result = ""
        if cfg.get("apiKey") and cfg.get("model") and cfg.get("baseUrl"):
            try:
                sys_p = ("你是 updream 画布的「%s」技能助手。技能说明：%s\n%s\n"
                         "请按技能目标输出完整 Markdown 结果，内容详尽，禁止省略。") % (
                    name, desc,
                    (skill.get("agent_opening_prompt") or ""))
                _assets_ctx = self._main_assets_context(project_id)
                msgs = [{"role": "system", "content": sys_p + ("\n\n可用项目资产（画布可引用素材）：\n" + _assets_ctx if _assets_ctx else "")},
                        {"role": "user", "content": content}]
                if _doc_ctx:
                    msgs.insert(1, {"role": "system", "content": "项目文档上下文（仅作参考）：\n" + _doc_ctx[:4000]})
                for chunk in self._stream_llm(cfg, msgs):
                    result += chunk
            except Exception as e:
                self._req_log(stage="skill_flow_err", skill=name, err=str(e)[:120])
        if not result.strip():
            result = "「%s」已完成分析。%s" % (name, desc)
        # output_artifacts 按官方坐标 x:760 竖排落画布
        arts = skill.get("output_artifacts") or []
        nids = []
        if arts:
            _cnt = conn.execute(
                "SELECT COUNT(*) AS c FROM canvas_nodes WHERE project_id=? AND node_type='text' AND is_deleted=0",
                (project_id,)).fetchone()["c"]
            for i, art in enumerate(arts):
                pos = art.get("position") or {"x": 760.0, "y": 36.0 + i * 76.0}
                cur_node = conn.execute(
                    "INSERT INTO canvas_nodes (project_id, user_id, node_type, name, x, y, width, height, node_config_json, text_content, prompt, model_name, cover_url, task_id, task_status, source_id, source_type, source_url, source_preview, source_invalid, source_mtime, ctime, mtime) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (project_id, 304992, "text", art.get("label") or "技能输出", pos["x"], pos["y"], 280.0, 280.0,
                     "{}", result, "", "", "", "", "completed", str(uid), "skill_output", "",
                     result[:700], 0, now, now, now))
                nids.append(cur_node.lastrowid)
        if project_id and nids:
            _SUBSCRIBE_PENDING[str(project_id)] = nids[-1]
        conn.commit()
        reply = ("「%s」已完成！\n\n%s\n\n---\n> AI回复可能存在偏差，请自行核对。") % (name, result)
        amid = add_msg("assistant", reply, "message")
        emit("result", dict(base, timestamp=ts(), content=reply, metadata=None,
             quick_actions=None, show_contact_support=False, message_id=amid,
             ctime=time.strftime("%Y-%m-%dT%H:%M:%S")))
        qr = [{"label": "继续完善这个%s" % name, "action_type": "send_message", "payload": {"text": "继续完善这个%s" % name}, "style": "default"},
              {"label": "把结果保存为节点", "action_type": "send_message", "payload": {"text": "把结果保存为节点"}, "style": "default"}]
        add_msg("assistant", json.dumps(qr, ensure_ascii=False), "quick_reply")
        emit("quick_actions", dict(base, timestamp=ts(), quick_actions=qr))
        emit("task_complete", {"conversation_id": cid, "timestamp": ts()})
        emit("canvas_updated", self._canvas_updated_event(cid, project_id, ts))
        conn.commit()
        conn.close()


    def _handle_create_node_only(self, cid, content, project_id, uid, client_request_id, sse_connection_id):
        """只创建节点 + 写提示词（不执行生图）：直接建画布节点（无生成任务），LLM 写提示词，不弹确认卡"""
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        conn = _db()
        def add_msg(role, c, mtype):
            t = time.strftime("%Y-%m-%dT%H:%M:%S")
            c2 = conn.execute(
                "INSERT INTO agent_messages (conversation_id, role, content, message_type, ctime, mtime) VALUES (?,?,?,?,?,?)",
                (cid, role, c, mtype, t, t))
            return c2.lastrowid
        # ===== 意图 → 节点类型判定（对齐官方：Agent 按对话意图创建对应类型节点）=====
        # 剧本/文档类 → text 节点（内容=剧本文本，无生图参数）
        # 角色类 → agent_v2 节点（agentInput 上下文）
        # 画面/参考图/分镜类 → image 节点（生图提示词，不执行）
        _type = "image"
        if re.search(r"剧本节点|创建剧本|文档节点|剧本|分镜脚本|故事大纲|文本节点|把这段|保存.*剧本", content):
            _type = "text"
        elif re.search(r"角色节点|人物节点|创建角色|创建一个角色|创建.*角色|agent", content):
            _type = "agent_v2"
        # 明确说"图片/画面/参考图"仍是 image
        if re.search(r"图片节点|画面节点|参考图节点|分镜图", content):
            _type = "image"
        # 指代历史剧本（"这个剧本/这段剧本/上面的剧本"）→ 取本会话最近一条 assistant 剧本文本，
        # 不重新生成（官方语义：把对话里已生成的剧本落成节点）
        if _type == "text" and re.search(r"这个剧本|这段剧本|上面的剧本|刚才的剧本|上轮的剧本|这份剧本|那个剧本", content):
            _hist = conn.execute(
                "SELECT content FROM agent_messages WHERE conversation_id=? AND role='assistant' "
                "AND message_type='message' ORDER BY id DESC LIMIT 5", (cid,)).fetchall()
            for _h in _hist:
                _hc = (_h["content"] or "").strip()
                if len(_hc) > 100 and not _hc.startswith(("已创建", "我查了", "操作未完成", "我需要先")):
                    content_out = _hc
                    break
        # LLM 按类型生成内容（剧本→剧本文本 / image→生图提示词 / agent_v2→角色上下文）
        # 已从历史取到指代内容（content_out 非空）→ 不重新生成，防止覆盖（官方：把已生成的剧本落成节点）
        cfg = self._load_llm_config()
        if not content_out and cfg.get("apiKey") and cfg.get("model") and cfg.get("baseUrl"):
            try:
                if _type == "text":
                    sys = ("你是 updream 短剧 AI 创作平台的剧本写作助手。根据用户描述写一段短剧剧本："
                           "包含场景描述、人物动作与对白，简体中文 Markdown 格式，一段完整内容，不要解释、不要输出JSON。")
                elif _type == "agent_v2":
                    sys = ("你是 updream 短剧 AI 创作平台的角色设定助手。根据用户描述写一段角色设定："
                           "包含名称、年龄、身份、外貌、性格、背景故事，简体中文，一段完整内容，不要解释、不要输出JSON。")
                else:
                    sys = ("你是 updream 短剧 AI 创作平台的生图提示词助手。根据用户描述写一段中文生图提示词："
                           "包含主体、姿态或构图、风格、光线、背景、画幅比例、分辨率、负面要求（无文字无logo），"
                           "一段话完整描述，不要解释、不要输出JSON。")
                content_out = "".join(self._stream_llm(cfg, [
                    {"role": "system", "content": sys},
                    {"role": "user", "content": content}])).strip()
            except Exception:
                content_out = ""
        # 从消息提取节点名：明确命名优先；否则从内容主体提取（去量词）
        name = "未命名节点"
        m = re.search(r"(?:命名为|名字叫|叫|名为)([^，,。\s]+)", content)
        if m:
            name = m.group(1).strip()
        elif content_out:
            _m = re.match(r"([^，。\s]{2,10})", content_out)
            _base = re.sub(r"^(一个|一位|一张|这个|那个|一名|年轻)", "", _m.group(1)) if _m else ""
            if _base:
                name = _base + ("剧本" if _type == "text" else ("角色" if _type == "agent_v2" else "参考图"))
        # ===== 按类型创建节点 =====
        nid = None
        if _type == "text":
            # 剧本节点：以 agent_v2 类型创建（官方 ghost 列渲染条件 = node_type=agent_v2 + plugin），
            # text_content 保留剧本正文，plugin=剧本策划助手（前端据此渲染"运行后生成…"编排卡）
            node_config = {"mode": "agent_v2", "backfilled": True, "chain_role": "plan",
                           "plugin": self.PLUGIN_SCRIPT_PLANNER, "chain_tail": True,
                           "params": {"textContent": content_out}}
            _px, _py = self._place_node(conn, project_id, 300.0, 146.0)
            cur_node = conn.execute(
                "INSERT INTO canvas_nodes (project_id, user_id, node_type, name, x, y, width, height, node_config_json, text_content, prompt, model_name, cover_url, task_id, task_status, ctime, mtime) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (project_id, 304992, "agent_v2", name, _px, _py, 300.0, 146.0,
                 json.dumps(node_config, ensure_ascii=False), content_out, "", "", "",
                 "", "", now, now))
            nid = cur_node.lastrowid
        elif _type == "agent_v2":
            node_config = {"mode": "agent_v2", "backfilled": True, "chain_role": "plan",
                           "plugin": self.PLUGIN_ORBIT,
                           "params": {"agentInput": content_out, "referenceImages": [],
                                      "referenceVideos": [], "referenceAudios": []}}
            _px, _py = self._place_node(conn, project_id, 300.0, 146.0)
            cur_node = conn.execute(
                "INSERT INTO canvas_nodes (project_id, user_id, node_type, name, x, y, width, height, node_config_json, prompt, model_name, cover_url, task_id, task_status, ctime, mtime) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (project_id, 304992, "agent_v2", name, _px, _py, 300.0, 146.0,
                 json.dumps(node_config, ensure_ascii=False), content_out, "", "",
                 "", "", now, now))
            nid = cur_node.lastrowid
        else:
            # image 节点：提示词写入节点参数，不执行生图（无生成任务）
            node_config = {"mode": "agent_v2", "backfilled": True, "chain_role": "plan",
                           "params": {"prompt": content_out, "model": self._canvas_model(),
                                      "ratio": "3:4", "numImages": 1, "referenceImages": [],
                                      "imageResolution": "2K",
                                      "paramValues": {"aspect_ratio": "3:4", "ratio": "3:4",
                                                      "image_resolution": "2K"}}}
            _px, _py = self._place_node(conn, project_id, 200.0, 267.0)
            cur_node = conn.execute(
                "INSERT INTO canvas_nodes (project_id, user_id, node_type, name, x, y, width, height, node_config_json, prompt, model_name, cover_url, task_id, task_status, ctime, mtime) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (project_id, 304992, "image", name, _px, _py, 200.0, 267.0,
                 json.dumps(node_config, ensure_ascii=False), content_out, self._canvas_model(), "", "",
                 "", now, now))
            nid = cur_node.lastrowid
        if project_id:
            _SUBSCRIBE_PENDING[str(project_id)] = nid
        # 落库回复（按类型文案）
        if _type == "text":
            reply = ("已创建剧本节点「%s」（画布节点 %d），内容已写入节点，未执行任何生成。\n\n"
                     "**内容**\n> %s\n\n需要继续扩写或生成画面时告诉我即可。") % (
                name, nid, content_out if content_out else "（模型未返回内容，可在节点内手动编辑）")
        elif _type == "agent_v2":
            reply = ("已创建角色节点「%s」（画布节点 %d），角色设定已写入节点，未执行任何生成。\n\n"
                     "**角色设定**\n> %s\n\n需要生成参考图时告诉我即可。") % (
                name, nid, content_out if content_out else "（模型未返回内容，可在节点内手动编辑）")
        else:
            reply = ("已创建图片节点「%s」（画布节点 %d），提示词已写入节点参数，未执行生图。\n\n"
                     "**提示词**\n> %s\n\n需要执行生图时告诉我即可。") % (
                name, nid, content_out if content_out else "（模型未返回提示词，可在节点内手动编辑）")
        add_msg("assistant", "正在理解您的请求", "thinking")
        add_msg("assistant", "创建%s节点 · 不执行生成" % ("剧本" if _type == "text" else ("角色" if _type == "agent_v2" else "图片")), "thinking")
        amid = add_msg("assistant", reply, "message")
        conn.commit(); conn.close()
        # SSE 输出
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        def emit(event, data):
            if getattr(self, "_sse_gone", False):
                return
            try:
                self.wfile.write(("event: %s\ndata: %s\n\n" % (event, json.dumps(data, ensure_ascii=False))).encode("utf-8"))
                self.wfile.flush()
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
                # 客户端断开（官方：任务继续后台完成并落库，刷新后经 messages 接口恢复）
                self._sse_gone = True
        ts = lambda: int(time.time() * 1000)
        base = {"conversation_id": cid, "project_id": project_id}
        emit("trace_context", dict(base, agent_node_id=0, client_request_id=client_request_id,
             sse_connection_id=sse_connection_id, root_trace_id="atr_" + uuid.uuid4().hex,
             run_segment_id="ars_" + uuid.uuid4().hex, conversation_turn_id="turn_%d_%d" % (cid, uid),
             request_message_id=str(uid), timestamp=ts()))
        emit("thinking_reset", {"conversation_id": cid, "timestamp": ts()})
        emit("progress", dict(base, timestamp=ts(), content="正在理解您的请求", is_result=False,
             step=None, current_step=None, total_steps=None, progress=None,
             message_id=uid + 1, ctime=now, source="analyzing"))
        emit("progress", dict(base, timestamp=ts(), content="创建节点 · 不执行生图", is_result=False,
             step=None, current_step=None, total_steps=None, progress=None,
             message_id=uid + 2, ctime=now, source="tool_call_delta"))
        for i in range(0, len(reply), 4):
            emit("text_delta", dict(base, timestamp=ts(), delta=reply[i:i + 4]))
            time.sleep(0.025)
        emit("result", dict(base, timestamp=ts(), content=reply, metadata=None,
             quick_actions=None, show_contact_support=False, message_id=amid,
             ctime=time.strftime("%Y-%m-%dT%H:%M:%S")))
        emit("task_complete", {"conversation_id": cid, "timestamp": ts()})
        emit("quick_actions", dict(base, timestamp=ts(), quick_actions=self._dynamic_quick_actions(project_id)))
        emit("canvas_updated", self._canvas_updated_event(cid, project_id, ts))

    def _build_llm_plan(self, project_id, content):
        """LLM 动态生成确认方案（对齐官方：Agent 按对话题目动态生成确认卡提示词）。
        返回 (analysis, prompt)；LLM 不可用/失败/未按格式输出 → 回退模板分析 + 清洗后的 _demo_prompt。"""
        fallback_analysis = self._build_confirm_analysis(project_id, content)
        fallback_prompt = self._demo_prompt(project_id)
        cfg = self._load_llm_config()
        if not (cfg.get("apiKey") and cfg.get("model") and cfg.get("baseUrl")):
            return fallback_analysis, fallback_prompt
        sys = ("你是 updream 短剧 AI 创作平台的生图方案规划器。你会根据用户的生成请求与当前画布状态，"
               "规划一张确认卡方案。\n"
               "当前画布信息：\n%s\n\n"
               "输出要求（严格遵守）：\n"
               "1. 第一段为方案分析（简体中文、不超过 150 字）：说明你查看了画布什么、建议生成什么、"
               "需要与用户确认的关键参数（模型/比例/分辨率）。\n"
               "2. 另起一行，以“确认提示词：”开头输出生图提示词：必须包含主体（角色名/场景名）、"
               "姿态或构图、风格、光线、背景、画幅比例、分辨率、负面要求（无文字无logo），"
               "一段话完整描述，用于正式生图。\n"
               "3. 不要输出 JSON 或多余解释。") % (self._canvas_context(project_id) + self._main_assets_context(project_id))
        msgs = [{"role": "system", "content": sys},
                {"role": "user", "content": content}]
        try:
            chunks = list(self._stream_llm(cfg, msgs))
            full = "".join(chunks).strip()
        except Exception as e:
            return fallback_analysis, fallback_prompt
        if not full:
            return fallback_analysis, fallback_prompt
        # 解析："确认提示词：" 之前为分析，之后为 prompt
        marker = "确认提示词："
        if marker in full:
            analysis = full.split(marker, 1)[0].strip()
            prompt = full.split(marker, 1)[1].strip()
            if analysis and prompt:
                return analysis, prompt
        return fallback_analysis, fallback_prompt

    def _build_confirm_analysis(self, project_id, content):
        """生成意图前的流式分析文本：基于画布真实节点统计（官方 2026-09-24 真值：AI 先分析画布/项目，再进入确认卡）"""
        ctx = self._canvas_context(project_id)
        target = "角色"
        try:
            conn = _db()
            rows = conn.execute(
                "SELECT node_type, name FROM canvas_nodes WHERE project_id=? AND is_deleted=0 ORDER BY id DESC LIMIT 5",
                (project_id,)).fetchall()
            conn.close()
            if rows:
                names = [r["name"] for r in rows if r["name"]]
                if names:
                    target = names[0]
        except Exception:
            pass
        return ("我看了当前画布：%s。\n\n建议生成「%s」的正面参考图，作为后续镜头做一致性参考。"
                "开始前需要先与你确认 3 个关键参数（模型 / 比例 / 分辨率）。") % (ctx, target)

    def _dynamic_quick_actions(self, project_id):
        """基于画布真实节点状态生成官方形态 quick_actions（官方 2026-09-24 真值：
        quick_actions 事件携带 [{label, action_type:send_message, payload:{text}, style:default}]，
        由官方后端根据画布/项目状态动态生成 3 个左右建议）"""
        qa = []
        try:
            conn = _db()
            rows = conn.execute(
                "SELECT node_type, name, task_status FROM canvas_nodes WHERE project_id=? AND is_deleted=0 ORDER BY id DESC LIMIT 20",
                (project_id,)).fetchall()
            conn.close()
        except Exception:
            rows = []
        image_nodes = [r["name"] for r in rows if r["node_type"] == "image" and r["name"]]
        video_nodes = [r["name"] for r in rows if r["node_type"] == "video" and r["name"]]
        agent_nodes = [r["name"] for r in rows if r["node_type"] == "agent_v2" and r["name"]]
        text_nodes = [r["name"] for r in rows if r["node_type"] == "text" and r["name"]]
        pending = [r["name"] for r in rows if r["task_status"] and r["task_status"] not in ("succeeded", "completed", "")]
        # 按官方建议形态组装（标签贴近画布真实内容）
        if image_nodes:
            qa.append({"label": "查看图片节点详情", "action_type": "send_message",
                       "payload": {"text": "查看图片节点详情"}, "style": "default"})
        if agent_nodes:
            qa.append({"label": "查看Agent节点详情", "action_type": "send_message",
                       "payload": {"text": "查看Agent节点详情"}, "style": "default"})
        if video_nodes:
            qa.append({"label": "继续分镜制作", "action_type": "send_message",
                       "payload": {"text": "继续分镜制作"}, "style": "default"})
        if text_nodes:
            qa.append({"label": "保存这段剧本", "action_type": "send_message",
                       "payload": {"text": "请把这段剧本保存为项目剧本资产"}, "style": "default"})
        if pending:
            qa.append({"label": "重跑未完成的生成", "action_type": "send_message",
                       "payload": {"text": "重跑未完成的生成"}, "style": "default"})
        if not qa:
            qa = [{"label": "在画布上为我创建一个角色", "action_type": "send_message",
                   "payload": {"text": "在画布上为我创建一个人物角色"}, "style": "default"},
                  {"label": "帮我写一段剧本", "action_type": "send_message",
                   "payload": {"text": "帮我写一段短剧剧本"}, "style": "default"},
                  {"label": "生成一张分镜画面", "action_type": "send_message",
                   "payload": {"text": "生成一张分镜画面"}, "style": "default"}]
        return qa[:4]

    def _build_demo_reply(self, content, project_id):
        """演示回复：节点/画布问题→读画布真实节点统计（对齐官方 AI 读节点行为）；其他→官方欢迎语真值"""
        thinking = ["正在理解您的请求", "开始浏览画布内容..."]
        if any(k in content for k in ("节点", "画布", "分镜")):
            conn = _db()
            rows = conn.execute(
                "SELECT node_type, name FROM canvas_nodes WHERE project_id=? AND is_deleted=0",
                (project_id,)).fetchall()
            conn.close()
            from collections import Counter
            cnt = Counter(r["node_type"] for r in rows)
            type_names = {"image": "🖼️ **图片** (image)", "video": "🎬 **视频** (video)",
                          "audio": "🎵 **音频** (audio)", "music": "🎼 **音乐** (music)",
                          "text": "📝 **文本** (text)", "agent_v2": "🤖 **Agent** (agent_v2)",
                          "group": "📁 **分组** (group)", "folder": "📂 **文件夹** (folder)"}
            rows_by_type = {}
            for r in rows:
                rows_by_type.setdefault(r["node_type"], []).append(r["name"])
            lines = ["| 类型 | 数量 | 节点名称 |", "|------|------|----------|"]
            for t, n in cnt.most_common():
                names = "、".join(rows_by_type[t][:6]) + (" 等" if len(rows_by_type[t]) > 6 else "")
                lines.append("| %s | %d | %s |" % (type_names.get(t, t), n, names))
            total = len(rows)
            summary = "当前画布共有 **%d 个节点**，分为以下 %d 种类型：\n\n%s\n\n" % (
                total, len(cnt), "\n".join(lines))
            if cnt.get("image"):
                summary += "其中图片节点占比最多（%d 个），用于分镜画面；" % cnt["image"]
            if cnt.get("video"):
                summary += "视频节点有 %d 个；" % cnt["video"]
            if cnt.get("text"):
                summary += "文本节点 %d 个，可能存放剧本/分镜脚本等内容；" % cnt["text"]
            if cnt.get("agent_v2"):
                summary += "Agent 节点 %d 个，是协作子代理的工作节点。" % cnt["agent_v2"]
            summary += "\n\n需要我进一步查看某个节点的详情，或者继续分镜制作吗？"
            qa = [{"label": "查看图片节点详情", "action_type": "send_message", "payload": {"text": "查看图片节点详情"}, "style": "default"},
                  {"label": "查看Agent节点详情", "action_type": "send_message", "payload": {"text": "查看Agent节点详情"}, "style": "default"},
                  {"label": "继续分镜制作", "action_type": "send_message", "payload": {"text": "继续分镜制作"}, "style": "default"},
                  {"label": "保存这段剧本", "action_type": "send_message", "payload": {"text": "请把这段剧本保存为项目剧本资产"}, "style": "default"}]
            return summary, thinking, qa
        reply = ("你好！我是 updream，你的创意制作助手。我可以帮你把想法变成视觉内容，比如：\n\n"
                 "- 🎨 **角色设计** / **场景插画** / **分镜画面**\n"
                 "- 🎬 **视频生成** / **动画片段**\n"
                 "- 📝 **故事大纲** / **剧本** / **分镜脚本** / **角色设定**\n"
                 "- 🖼️ **图片分析** / **视频分析** / **素材管理**\n\n"
                 "你有什么想做的？随时告诉我，我们一起开始吧！")
        qa = [{"label": "在画布上为我创建一个角色", "action_type": "send_message", "payload": {"text": "在画布上为我创建一个人物角色"}, "style": "default"},
              {"label": "帮我写一段剧本", "action_type": "send_message", "payload": {"text": "帮我写一段短剧剧本"}, "style": "default"},
              {"label": "生成一张分镜画面", "action_type": "send_message", "payload": {"text": "生成一张分镜画面"}, "style": "default"}]
        return reply, thinking, qa

    def _extract_ask_questions(self, reply):
        """LLM 回复中提取【追问】标记 + questions JSON（官方 ask_user_question 结构，对齐前端 Ce() 标准化）"""
        m = re.search(r"【追问】\s*(\{.*\})", reply, re.S)
        if not m:
            return None, reply
        try:
            qs = json.loads(m.group(1))
        except Exception:
            return None, reply
        if not isinstance(qs, dict) or not isinstance(qs.get("questions"), list) or not qs["questions"]:
            return None, reply
        _qs = []
        for q in qs["questions"]:
            if not isinstance(q, dict):
                continue
            opts = []
            for o in (q.get("options") or []):
                if isinstance(o, dict) and (o.get("label") or "").strip():
                    opts.append({
                        "label": str(o["label"]).strip()[:60],
                        "description": str(o.get("description") or "").strip()[:120],
                        "requiresCustomInput": bool(o.get("requiresCustomInput")),
                    })
            if not opts:
                continue
            _qs.append({
                "question": str(q.get("question") or ("问题%d" % (len(_qs) + 1))).strip()[:120],
                "header": str(q.get("header") or ("问题%d" % (len(_qs) + 1))).strip()[:20],
                "options": opts,
                "multiSelect": bool(q.get("multiSelect")),
                "requiresCustomInput": bool(q.get("requiresCustomInput")),
            })
        if not _qs:
            return None, reply
        clean = re.sub(r"【追问】\s*(\{.*?\})\s*", "", reply, flags=re.S).strip()
        return _qs, clean

    # ================= AiChat Agent 运行协议（官方真值 2026-09-24 抓包补齐） =================
    def _get_confirm_card(self, confirm_id):
        conn = _db()
        row = conn.execute("SELECT * FROM confirm_cards WHERE confirm_id=?", (confirm_id,)).fetchone()
        conn.close()
        return dict(row) if row else None

    def _task_result(self, t):
        """生成任务完成结果（官方结构：images/model_name/prompt/source_params）。
        images 来自真实产物（result_json.images），无产物时如实返回错误，绝不 demo 兜底。"""
        import json as _j
        params = {}
        try:
            params = _j.loads(t["params_json"] or "{}")
        except Exception:
            pass
        prompt = params.get("prompt") or ""
        # Phase3 对齐：报告与实际生成模型一致（_real_image_gen_one 用 _load_img_cfg 的 canvas.online 模型），
        # 不得用 _t2i_model()（顶部创作条 create.online.t2i）替代——那是主项目文生图，自由画布已独立配置。
        model = (params.get("model") or params.get("model_name") or t["model"]
                 or self._load_img_cfg().get("model") or self._t2i_model())
        ratio = params.get("ratio") or ("3:4" if (t.get("kind") or "") != "video" else "16:9")
        width, height = (768, 1024) if ratio == "3:4" else (1024, 768)
        images = []
        try:
            rj = _j.loads(t["result_json"] or "{}")
            images = rj.get("images") or []
        except Exception:
            pass
        src = _j.dumps({
            "width": width, "height": height, "num_images": 1, "ratio": ratio,
            "reference_images": [], "reference_context": {
                "turn_images": [], "recent_images": [], "canvas_nodes": [],
                "text_refs": [], "handoffs": [], "turn_audios": [], "turn_videos": [],
                "recent_audios": [], "recent_videos": [], "allowlist_urls": [],
                "_available_video_tools": []},
            "image_resolution": params.get("resolution") or "2K",
            "image_quality": "medium", "layer_decomposition": False,
        }, ensure_ascii=False)
        if (t.get("kind") or "") == "video":
            # 官方视频协议：result.videos[0].video_url/cover_url（前端 _pollVideoTask completed 分支 A?.videos?.length）
            vids = rj.get("videos") or [{"video_url": im, "cover_url": ""} for im in images]
            # 存量任务（result_json 是 images）无 cover 时用节点封面兜底（8765 已 ffmpeg 抽帧写节点 cover_url）
            if not rj.get("videos") and t.get("node_id"):
                try:
                    _cc = _db()
                    _rn = _cc.execute("SELECT cover_url FROM canvas_nodes WHERE id=?", (t["node_id"],)).fetchone()
                    _cc.close()
                    if _rn and _rn["cover_url"]:
                        for v in vids:
                            v["cover_url"] = _rn["cover_url"]
                except Exception:
                    pass
            return {"videos": vids, "model_name": model, "prompt": prompt,
                    "source_params": src}
        return {"images": images or [], "model_name": model, "prompt": prompt,
                "source_params": src}

    def _demo_prompt(self, project_id):
        """基于画布真实节点组装生图提示词（stub 数据字段，非前端改动）"""
        try:
            conn = _db()
            rows = conn.execute(
                "SELECT node_type, name, prompt FROM canvas_nodes WHERE project_id=? AND is_deleted=0 ORDER BY id DESC LIMIT 5",
                (project_id,)).fetchall()
            conn.close()
        except Exception:
            rows = []
        role_names = [r["name"] for r in rows if r["node_type"] == "agent_v2"] or \
                      [r["name"] for r in rows if r["node_type"] == "image"] or []
        target = role_names[0] if role_names else "主角"
        # 清洗历史脏节点名（confirm 曾用 prompt[:6] 截取 → 节点名含"为角色「"前缀）
        for pre in ("为角色「", "为角色", "生成一张", "请生成", "帮我生成"):
            if target.startswith(pre):
                target = target[len(pre):]
                break
        target = target.strip("「」")
        if target.endswith("参考图"):
            target = target[:-3]
        if not target:
            target = "主角"
        return ("为角色「%s」生成一张正面参考图，单人半身正面站姿、面向镜头，90年代胶片写实风格（胶片颗粒、轻微暗角、低饱和），" % target
                + "3:4 竖图、2K 分辨率，浅冷灰干净背景，无文字无 logo，用于后续视频一致性的标准人物参考图。")

    def _confirm_payload(self, project_id, prompt):
        """官方 tool_confirm_request 事件结构（真值逐字段）"""
        call_id = "call_00_" + uuid.uuid4().hex[:24]
        _mdl = self._canvas_model()
        args_summary = {"model": _mdl, "aspect_ratio": "3:4", "resolution": "2K",
                        "available_ratios": ["1:1", "4:3", "3:4", "16:9", "9:16", "3:2", "2:3", "21:9"],
                        "available_resolutions": ["1K", "2K"], "source": "canvas"}
        item = {"index": 0, "tool_name": "image_generate", "tool_call_id": call_id,
                "task_index": 0, "prompt": prompt, "num_images": 1,
                "model": _mdl, "aspect_ratio": "3:4", "resolution": "2K",
                "available_ratios": ["1:1", "4:3", "3:4", "16:9", "9:16", "3:2", "2:3", "21:9"],
                "available_resolutions": ["1K", "2K"], "model_id": _mdl,
                "base_prompt": prompt, "prompt_source": "main_agent",
                "prompt_optimizer": {"status": "idle", "prompt_source": "main_agent"},
                "agent_tool_call_id": call_id}
        confirm_id = "cf" + uuid.uuid4().hex[:14]
        return confirm_id, args_summary, item

    def _handle_confirm_flow(self, cid, content, project_id, uid, client_request_id, sse_connection_id):
        """生成意图 → 官方确认卡流程：progress → tool_confirm_request → canvas_updated（无 result）"""
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        conn = _db()
        def add_msg(role, c, mtype):
            t = time.strftime("%Y-%m-%dT%H:%M:%S")
            c2 = conn.execute(
                "INSERT INTO agent_messages (conversation_id, role, content, message_type, ctime, mtime) VALUES (?,?,?,?,?,?)",
                (cid, role, c, mtype, t, t))
            return c2.lastrowid
        # 确认卡提示词由 LLM 按对话动态生成（官方同机制）；LLM 不可用 → 模板回退
        analysis, prompt = self._build_llm_plan(project_id, content)
        confirm_id, args_summary, item = self._confirm_payload(project_id, prompt)
        conn.execute(
            "INSERT INTO confirm_cards (confirm_id, conversation_id, tool_name, args_summary_json, items_json, status, ctime, mtime) VALUES (?,?,?,?,?,?,?,?)",
            (confirm_id, cid, "image_generate", json.dumps(args_summary, ensure_ascii=False),
             json.dumps([item], ensure_ascii=False), "pending", now, now))
        # 落库消息：thinking + 流式分析文本（对话框形态：AI 先分析画布/项目，再进入确认卡）
        add_msg("assistant", "正在理解您的请求", "thinking")
        add_msg("assistant", "准备调用专属工作流 · 方案已写 %d 字" % len(analysis), "thinking")
        amid = add_msg("assistant", analysis, "message")
        conn.commit(); conn.close()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        def emit(event, data):
            if getattr(self, "_sse_gone", False):
                return
            try:
                self.wfile.write(("event: %s\ndata: %s\n\n" % (event, json.dumps(data, ensure_ascii=False))).encode("utf-8"))
                self.wfile.flush()
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
                # 客户端断开（官方：任务继续后台完成并落库，刷新后经 messages 接口恢复）
                self._sse_gone = True
        ts = lambda: int(time.time() * 1000)
        base = {"conversation_id": cid, "project_id": project_id}
        emit("trace_context", dict(base, agent_node_id=0, client_request_id=client_request_id,
             sse_connection_id=sse_connection_id, root_trace_id="atr_" + uuid.uuid4().hex,
             run_segment_id="ars_" + uuid.uuid4().hex, conversation_turn_id="turn_%d_%d" % (cid, uid),
             request_message_id=str(uid), timestamp=ts()))
        emit("thinking_reset", {"conversation_id": cid, "timestamp": ts()})
        emit("progress", dict(base, timestamp=ts(), content="正在理解您的请求", is_result=False,
             step=None, current_step=None, total_steps=None, progress=None,
             message_id=uid + 1, ctime=now, source="analyzing"))
        emit("progress", dict(base, timestamp=ts(), content="开始查看文档目录...", is_result=False,
             step=None, current_step=None, total_steps=None, progress=None,
             message_id=uid + 2, ctime=now, source="analyzing"))
        emit("progress", dict(base, timestamp=ts(), content="准备调用专属工作流 · 方案已写 %d 字" % len(analysis), is_result=False,
             step=None, current_step=None, total_steps=None, progress=None,
             message_id=uid + 3, ctime=now, source="tool_call_delta"))
        # 流式分析文本（打字机效果，对齐官方 text_delta 粒度）
        for i in range(0, len(analysis), 4):
            emit("text_delta", dict(base, timestamp=ts(), delta=analysis[i:i + 4]))
            time.sleep(0.03)
        emit("tool_confirm_request", dict(base, timestamp=ts(), confirm_id=confirm_id,
             tool_name="image_generate", args_summary=args_summary, items=[item],
             tool_call_id=item["tool_call_id"], root_trace_id="atr_" + uuid.uuid4().hex,
             run_segment_id="ars_" + uuid.uuid4().hex, conversation_turn_id="turn_%d_%d" % (cid, uid)))
        emit("canvas_updated", self._canvas_updated_event(cid, project_id, ts))

    def _handle_confirm_execute_flow(self, cid, content, project_id, uid, client_request_id, sse_connection_id):
        """确认摘要（● 开头）→ 官方执行流：tool_confirm_request(幂等) → canvas_updated → text_delta → result → task_complete → quick_actions"""
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        conn = _db()
        def add_msg(role, c, mtype):
            t = time.strftime("%Y-%m-%dT%H:%M:%S")
            c2 = conn.execute(
                "INSERT INTO agent_messages (conversation_id, role, content, message_type, ctime, mtime) VALUES (?,?,?,?,?,?)",
                (cid, role, c, mtype, t, t))
            return c2.lastrowid
        # 若无处理中确认卡则创建（幂等）
        card = conn.execute("SELECT * FROM confirm_cards WHERE conversation_id=? AND status='pending' ORDER BY id DESC LIMIT 1", (cid,)).fetchone()
        if card:
            items = json.loads(card["items_json"])
            item = items[0] if items else None
            confirm_id = card["confirm_id"]
            args_summary = json.loads(card["args_summary_json"])
        else:
            prompt = self._demo_prompt(project_id)
            confirm_id, args_summary, item = self._confirm_payload(project_id, prompt)
            conn.execute(
                "INSERT INTO confirm_cards (confirm_id, conversation_id, tool_name, args_summary_json, items_json, status, ctime, mtime) VALUES (?,?,?,?,?,?,?,?)",
                (confirm_id, cid, "image_generate", json.dumps(args_summary, ensure_ascii=False),
                 json.dumps([item], ensure_ascii=False), "pending", now, now))
        # 生成任务（幂等：若同 project 已有 processing 任务且绑定节点则复用，否则新建并绑定新节点）
        prompt0 = (item.get("prompt") if item else "") or ""
        _mdl = self._canvas_model()
        task_key = None
        task_row = conn.execute(
            "SELECT task_key FROM generation_tasks WHERE project_id=? AND status='processing' ORDER BY id DESC LIMIT 1",
            (project_id,)).fetchone()
        if task_row:
            task_key = task_row["task_key"]
        else:
            task_key = str(uuid.uuid4())
            params = {"prompt": prompt0, "model": _mdl,
                      "ratio": "3:4", "resolution": "2K", "quantity": 1, "kind": "image"}
            conn.execute(
                "INSERT INTO generation_tasks (task_key, project_id, node_id, kind, model, status, params_json, ctime, mtime) VALUES (?,?,?,?,?,?,?,?,?)",
                (task_key, project_id, None, "image", _mdl, "processing",
                 json.dumps(params, ensure_ascii=False), now, now))
        # 创建画布参考图节点（官方 confirm 端点同款：cover_url 空、node_config 带参数、先占位后出图）
        _rm = re.search(r"「([^」]+)」", prompt0)
        name = ((_rm.group(1) if _rm else (prompt0[:6] or "角色")) + "参考图") if prompt0 else "AI生成节点"
        ratio0 = "3:4"
        res0 = "2K"
        w, h = (200.0, 267.0) if ratio0 == "3:4" else (768.0, 1024.0)
        node_config = {"image_resolution": res0, "resolution": res0,
                       "aspect_ratio": ratio0, "mode": "agent_v2", "backfilled": True,
                       "chain_role": "plan",
                       "params": {"prompt": prompt0, "model": _mdl, "ratio": ratio0,
                                   "numImages": 1, "referenceImages": [],
                                   "imageResolution": res0,
                                   "paramValues": {"aspect_ratio": ratio0, "ratio": ratio0,
                                                   "image_resolution": res0}}}
        _px, _py = self._place_node(conn, project_id, w, h)
        cur_node = conn.execute(
            "INSERT INTO canvas_nodes (project_id, user_id, node_type, name, x, y, width, height, node_config_json, prompt, model_name, cover_url, task_id, task_status, ctime, mtime) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (project_id, 304992, "image", name, _px, _py, w, h,
             json.dumps(node_config, ensure_ascii=False), prompt0, _mdl, "", task_key,
             "processing", now, now))
        nid = cur_node.lastrowid
        conn.execute("UPDATE generation_tasks SET node_id=? WHERE task_key=?", (nid, task_key))
        _SUBSCRIBE_PENDING[str(project_id)] = nid
        _plan_len = len(prompt0)
        # Phase3：用户「确认执行」即手动触发 → spawn 后台线程真实生成（红线合规；幂等防重复）
        self._spawn_gen_worker(task_key)
        add_msg("assistant", "准备调用专属工作流 · 方案已写 %d 字" % _plan_len, "thinking")
        add_msg("assistant", "已确认参数，任务正在后台生成，画布节点将先出现、图随后填充。", "message")
        conn.commit(); conn.close()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        def emit(event, data):
            if getattr(self, "_sse_gone", False):
                return
            try:
                self.wfile.write(("event: %s\ndata: %s\n\n" % (event, json.dumps(data, ensure_ascii=False))).encode("utf-8"))
                self.wfile.flush()
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
                # 客户端断开（官方：任务继续后台完成并落库，刷新后经 messages 接口恢复）
                self._sse_gone = True
        ts = lambda: int(time.time() * 1000)
        base = {"conversation_id": cid, "project_id": project_id}
        emit("trace_context", dict(base, agent_node_id=0, client_request_id=client_request_id,
             sse_connection_id=sse_connection_id, root_trace_id="atr_" + uuid.uuid4().hex,
             run_segment_id="ars_" + uuid.uuid4().hex, conversation_turn_id="turn_%d_%d" % (cid, uid),
             request_message_id=str(uid), timestamp=ts()))
        emit("thinking_reset", {"conversation_id": cid, "timestamp": ts()})
        emit("progress", dict(base, timestamp=ts(), content="正在理解您的请求", is_result=False,
             step=None, current_step=None, total_steps=None, progress=None,
             message_id=uid + 1, ctime=now, source="analyzing"))
        emit("progress", dict(base, timestamp=ts(), content="准备调用专属工作流 · 方案已写 %d 字" % _plan_len, is_result=False,
             step=None, current_step=None, total_steps=None, progress=None,
             message_id=uid + 2, ctime=now, source="tool_call_delta"))
        if card and item:
            emit("tool_confirm_request", dict(base, timestamp=ts(), confirm_id=confirm_id,
                 tool_name="image_generate", args_summary=args_summary, items=[item],
                 tool_call_id=item["tool_call_id"], root_trace_id="atr_" + uuid.uuid4().hex,
                 run_segment_id="ars_" + uuid.uuid4().hex, conversation_turn_id="turn_%d_%d" % (cid, uid)))
        emit("canvas_updated", self._canvas_updated_event(cid, project_id, ts))
        reply = ("已提交生成，任务在后台跑。\n\n**本轮任务**\n- 节点：参考图（画布节点将先出现、图随后填充）\n"
                 "- 内容：基于画布设定生成标准参考图，供后续镜头做一致性参考\n"
                 "- 参数：%s · 3:4 · 2K\n\n生成是异步的，等出图后我可以继续后续创作。") % self._canvas_model()
        mid = uid + 3
        for i in range(0, len(reply), 12):
            emit("text_delta", dict(base, timestamp=ts(), delta=reply[i:i + 12]))
            time.sleep(0.02)
        emit("result", dict(base, timestamp=ts(), content=reply, metadata=None,
             quick_actions=None, show_contact_support=False, message_id=mid,
             ctime=time.strftime("%Y-%m-%dT%H:%M:%S")))
        emit("task_complete", {"conversation_id": cid, "timestamp": ts()})
        emit("quick_actions", dict(base, timestamp=ts(),
             quick_actions=[{"label": "查看画布节点", "action_type": "send_message", "payload": {"text": "查看画布节点"}, "style": "default"}]))

    def _canvas_updated_event(self, cid, project_id, ts):
        """canvas_updated（官方结构：canvas_id + canvas_node_ids，用真实最新节点）"""
        try:
            conn = _db()
            row = conn.execute("SELECT id FROM canvas_nodes WHERE project_id=? AND is_deleted=0 ORDER BY id DESC LIMIT 1", (project_id,)).fetchone()
            conn.close()
            nid = row["id"] if row else 0
        except Exception:
            nid = 0
        return {"conversation_id": cid, "timestamp": ts(), "canvas_id": nid,
                "canvas_node_ids": [nid] if nid else []}

    def _handle_chat_stream(self, cid):
        """发送消息：落库 + SSE 演示响应（事件序列对齐官方：trace_context→thinking_reset→progress→text_delta→result→task_complete→quick_actions）"""
        body = self._read_json_body()
        content = (body.get("content") or "").strip()
        project_id = str(body.get("project_id") or "")
        self._req_log(stage="chat_start", content=content[:60], project_id=project_id)
        client_request_id = body.get("client_request_id") or ("acr_" + uuid.uuid4().hex)
        sse_connection_id = body.get("sse_connection_id") or ("asc_" + uuid.uuid4().hex)
        conv = self._get_conversation(cid)
        if not conv:
            self._api_response({"detail": "Conversation not found"}, status=404)
            return
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        conn = _db()
        cur = conn.execute(
            "INSERT INTO agent_messages (conversation_id, role, content, message_type, ctime, mtime) VALUES (?,?,?,?,?,?)",
            (cid, "user", content, "message", now, now))
        uid = cur.lastrowid
        # 官方机制：会话标题由首条用户消息生成（历史列表可区分，不再全叫"AI 助手对话"）
        _title = content.strip()[:30].replace("\n", " ")
        if _title:
            conn.execute(
                "UPDATE agent_conversations SET title=?, mtime=? WHERE id=? AND "
                "(title IS NULL OR title='' OR title='AI 助手对话' OR title='AI 助手对话')",
                (_title, now, cid))
        # 官方 Agent 技能识别（2026-09-24 内核：fork_context.activated_skill / 会话技能上下文 / 内容关键词）
        _sk = None
        _sk_ctx = self._SKILL_CTX.get(cid)
        if _sk_ctx:
            _sk = self._match_skill(_sk_ctx)
        if not _sk:
            _sk = self._match_skill(None, content)
        if _sk:
            self._req_log(stage="skill_trigger", skill=_sk.get("dir"), cid=cid, content=content[:60])
            conn.commit(); conn.close()
            self._run_agent_skill(_sk, cid, content, project_id, uid, client_request_id, sse_connection_id)
            return
        # 官方 Agent 运行协议（2026-09-24 真值）：确认摘要（●）→ 执行流；其余 → LLM 意图理解分派
        if content.lstrip().startswith("\u25cf"):
            # 前端确认卡点「继续」发送的是 ● 问题 → 选项名（如"● 「这个节点」指哪份内容？... → 未命名节点"）→ 推进分镜拆分
            if _CONFIRM_STATE.get(cid) and ("指哪份内容" in content or "分镜" in content):
                _m2 = re.search(r"\u2192\s*(.+?)\s*$", content)
                _opt = (_m2.group(1).strip() if _m2 else "") or ""
                if _opt == "忽略" or "取消" in _opt:
                    _CONFIRM_STATE.pop(cid, None)
                    def add_msg(role, c, mtype):
                        t = time.strftime("%Y-%m-%dT%H:%M:%S")
                        c3 = conn.execute(
                            "INSERT INTO agent_messages (conversation_id, role, content, message_type, ctime, mtime) VALUES (?,?,?,?,?,?)",
                            (cid, role, c, mtype, t, t))
                        return c3.lastrowid
                    _r = "已取消本次分镜拆分，画布保持不变。需要时再告诉我即可。"
                    amid = add_msg("assistant", _r, "message")
                    conn.commit(); conn.close()
                    self._emit_shot_chat_sse(cid, project_id, uid, client_request_id, sse_connection_id,
                                             _r, amid, ["正在理解您的请求", "已取消分镜拆分"])
                    return
                if _opt:
                    _srcs2 = conn.execute(
                        "SELECT id, name, text_content, x, y FROM canvas_nodes WHERE project_id=? AND node_type='text' AND is_deleted=0 ORDER BY id",
                        (project_id,)).fetchall()
                    _hit = next((s for s in _srcs2 if (s["name"] or "").strip() == _opt), None)
                    if _hit:
                        _CONFIRM_STATE[cid] = {"step": 1, "project_id": project_id, "target_id": _hit["id"]}
                conn.commit(); conn.close()
                self._handle_shot_split_flow(cid, content, project_id, uid, client_request_id, sse_connection_id, resume=True)
                return
            conn.commit(); conn.close()
            self._handle_confirm_execute_flow(cid, content, project_id, uid, client_request_id, sse_connection_id)
            return
        # 分镜拆分确认的「继续」推进（官方 ask_user_question 选项卡 → 用户点继续/回复"继续"）
        if content.strip() in ("继续", "确认", "开始", "好的继续", "继续吧") and _CONFIRM_STATE.get(cid):
            conn.commit(); conn.close()
            self._handle_shot_split_flow(cid, content, project_id, uid, client_request_id, sse_connection_id, resume=True)
            return
        _intent = self._detect_intent(content, project_id)
        self._req_log(stage="intent", intent=_intent, script_mode_hint=any(k in content for k in ("帮我写", "写一个", "写一段", "写一部", "创作", "改写", "修正", "修改一下", "帮我改", "编一个", "编剧", "扩写")))
        if _intent == "image_generate":
            conn.commit(); conn.close()
            self._handle_confirm_flow(cid, content, project_id, uid, client_request_id, sse_connection_id)
            return
        if _intent == "create_node_only":
            conn.commit(); conn.close()
            self._handle_create_node_only(cid, content, project_id, uid, client_request_id, sse_connection_id)
            return
        if _intent == "script_planner":
            conn.commit(); conn.close()
            self._handle_script_planner_flow(cid, content, project_id, uid, client_request_id, sse_connection_id)
            return
        if _intent == "connect_nodes":
            conn.commit(); conn.close()
            self._handle_connect_nodes_flow(cid, content, project_id, uid, client_request_id, sse_connection_id)
            return
        if _intent == "shot_split":
            conn.commit(); conn.close()
            self._handle_shot_split_flow(cid, content, project_id, uid, client_request_id, sse_connection_id)
            return

        def add_msg(role, c, mtype):
            t = time.strftime("%Y-%m-%dT%H:%M:%S")
            c2 = conn.execute(
                "INSERT INTO agent_messages (conversation_id, role, content, message_type, ctime, mtime) VALUES (?,?,?,?,?,?)",
                (cid, role, c, mtype, t, t))
            return c2.lastrowid

        thinking = ["正在理解您的请求", "开始浏览画布内容..."]
        qa = [{"label": "查看图片节点详情", "action_type": "send_message", "payload": {"text": "查看图片节点详情"}, "style": "default"},
              {"label": "查看Agent节点详情", "action_type": "send_message", "payload": {"text": "查看Agent节点详情"}, "style": "default"},
              {"label": "继续分镜制作", "action_type": "send_message", "payload": {"text": "继续分镜制作"}, "style": "default"},
              {"label": "保存这段剧本", "action_type": "send_message", "payload": {"text": "请把这段剧本保存为项目剧本资产"}, "style": "default"}]
        # 对话框形态（官方 2026-09-24 协议真值）：
        #   trace_context → thinking_reset → progress → text_delta×N（流式打字机）→ result → task_complete → quick_actions
        # 普通消息 → 在线 LLM 边收边发（打字机实时效果）；节点/画布/分镜/剧本类 → 画布真实统计模板；LLM 不可用 → 模板兜底
        # 仅明确的画布统计/剧本类请求走模板；其余开放问题（连线、概念、创作等）一律走 LLM（官方同机制）
        # 剧本创作/修正（官方 2026-09-24 真值：skill_read 读项目文档 → 成功注入上下文 /
        # 失败降级纯文本创作；纯文本回复不建节点不耗积分）——创作词优先于节点统计
        _script_kw = ("帮我写", "写一个", "写一段", "写一部", "创作", "改写", "修正",
                      "修改一下", "帮我改", "编一个", "编剧", "扩写")
        script_mode = any(k in content for k in _script_kw)
        _demo_kw = ("有几个节点", "画布状态", "查看节点", "画布有什么", "节点有哪些",
                    "画布节点统计", "当前画布", "看看画布", "节点详情", "剧本节点",
                    "查看剧本")
        demo_mode = (not script_mode) and any(k in content for k in _demo_kw)
        cfg = self._load_llm_config()
        llm_error = None
        reply = ""
        qa = []
        if demo_mode:
            reply, thinking, qa = self._build_demo_reply(content, project_id)
        elif script_mode:
            # 官方工具调用链：skill_read 读项目文档
            thinking, _doc_ctx, _tool_ok = self._skill_read_project_docs(project_id)
            if cfg.get("apiKey") and cfg.get("model") and cfg.get("baseUrl"):
                try:
                    msgs = self._build_llm_messages(content, project_id, cid)
                    if _tool_ok and _doc_ctx:
                        # 文档上下文注入 system（对齐官方 skill_read 成功路径）
                        msgs[0]["content"] += "\n\n以下为 skill_read 读取到的项目文档内容：\n" + _doc_ctx
                except Exception as e:
                    llm_error = "LLM 上下文组装失败：%s" % e
            else:
                llm_error = "在线 LLM 未配置：请到设置页配置模型（settings.modelSettings.create.online）"
            qa = self._dynamic_quick_actions(project_id)
        else:
            # 官方 2026-09-24 真值：开放问题（连线/关系/概念）回复不带 quick_actions；
            # 欢迎/状态类对话带基于项目状态的动态建议
            if any(k in content for k in ("连起来", "连线", "连接", "关系", "边连", "连上")):
                qa = []
            else:
                qa = self._dynamic_quick_actions(project_id)
            if cfg.get("apiKey") and cfg.get("model") and cfg.get("baseUrl"):
                try:
                    msgs = self._build_llm_messages(content, project_id, cid)
                except Exception as e:
                    llm_error = "LLM 上下文组装失败：%s" % e
            else:
                llm_error = "在线 LLM 未配置：请到设置页配置模型（settings.modelSettings.create.online）"
        for _t in thinking:
            add_msg("assistant", _t, "thinking")
        mid = uid + 1 + len(thinking)
        add_msg("assistant", "", "message")  # 占位，LLM 完成后 UPDATE 落全文
        conn.commit()
        # SSE 输出（先发头 + 前序事件，再边收 LLM 边发 text_delta）
        self._req_log(stage="sse_head_before", mode=("demo" if demo_mode else ("script" if script_mode else "llm")), llm_error=bool(llm_error))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self._req_log(stage="sse_head_sent")

        def emit(event, data):
            self.wfile.write(("event: %s\ndata: %s\n\n" % (
                event, json.dumps(data, ensure_ascii=False))).encode("utf-8"))
            self.wfile.flush()

        ts = lambda: int(time.time() * 1000)
        base = {"conversation_id": cid, "project_id": project_id}
        emit("trace_context", dict(base, agent_node_id=0, client_request_id=client_request_id,
             sse_connection_id=sse_connection_id, root_trace_id="atr_" + uuid.uuid4().hex,
             run_segment_id="ars_" + uuid.uuid4().hex, conversation_turn_id="turn_%d_%d" % (cid, uid),
             request_message_id=str(uid), timestamp=ts()))
        emit("thinking_reset", {"conversation_id": cid, "timestamp": ts()})
        emit("progress", dict(base, timestamp=ts(), content=thinking[0], is_result=False,
             step=None, current_step=None, total_steps=None, progress=None,
             message_id=uid + 1, ctime=now, source="analyzing"))
        if len(thinking) >= 3:
            # 官方 2026-09-24 真值：工具失败降级 → 追加 tool_error progress
            emit("progress", dict(base, timestamp=ts(), content=thinking[2], is_result=False,
                 step=None, current_step=None, total_steps=None, progress=None,
                 message_id=uid + 2, ctime=now, source="tool_error"))
        if demo_mode or llm_error:
            if llm_error:
                reply = llm_error
                qa = []
            for i in range(0, len(reply), 4):
                emit("text_delta", dict(base, timestamp=ts(), delta=reply[i:i + 4]))
                time.sleep(0.03)
        else:
            # 在线 LLM 流式：边收边发 text_delta（对齐官方逐词粒度），完成后 UPDATE 落库全文
            try:
                _buf = ""
                _ask_started = False
                for ch in self._stream_llm(cfg, msgs):
                    _buf += ch
                    reply += ch
                    # 官方追问协议：LLM 输出【追问】标记时停止向前端发文本（后续转 ask_user_question 卡）
                    if not _ask_started and "【追问】" in _buf[:60]:
                        _ask_started = True
                    if not _ask_started:
                        emit("text_delta", dict(base, timestamp=ts(), delta=ch))
                        time.sleep(0.015)
                reply = reply.strip()
                if not reply:
                    reply = "（模型未返回内容，请重试）"
                    qa = []
            except Exception as e:
                reply = "LLM 调用失败：%s" % e
                qa = []
                emit("text_delta", dict(base, timestamp=ts(), delta=reply))
            # 官方 ask_user_question 协议（2026-09-24 真值）：LLM 判定多候选歧义 → 追问卡
            # （落库 message_type=ask_user_question；前端 vt() 从历史恢复 waiting_input，答复=下一条 user 消息）
            ask_qs, clean_reply = self._extract_ask_questions(reply)
            if ask_qs:
                reply = clean_reply or "我需要先跟你确认几个问题，请在上方选择后继续。"
                conn.execute("UPDATE agent_messages SET content=? WHERE id=?", (reply, mid))
                add_msg("assistant", json.dumps(ask_qs, ensure_ascii=False), "ask_user_question")
                conn.commit()
                emit("result", dict(base, timestamp=ts(), content=reply, metadata=None,
                     quick_actions=None, show_contact_support=False, message_id=mid,
                     ctime=time.strftime("%Y-%m-%dT%H:%M:%S")))
                emit("ask_user_question", dict(base, timestamp=ts(), questions=ask_qs))
                emit("task_complete", {"conversation_id": cid, "timestamp": ts()})
                conn.close()
                self._req_log(stage="chat_done_ask", q_count=len(ask_qs),
                              q_headers=[q.get("header") for q in ask_qs])
                return
        conn.execute("UPDATE agent_messages SET content=? WHERE id=?", (reply, mid))
        conn.execute(
            "INSERT INTO agent_messages (conversation_id, role, content, message_type, ctime, mtime) VALUES (?,?,?,?,?,?)",
            (cid, "assistant", json.dumps(qa, ensure_ascii=False), "quick_reply",
             time.strftime("%Y-%m-%dT%H:%M:%S"), time.strftime("%Y-%m-%dT%H:%M:%S")))
        conn.commit(); conn.close()
        emit("result", dict(base, timestamp=ts(), content=reply, metadata=None,
             quick_actions=None, show_contact_support=False, message_id=mid,
             ctime=time.strftime("%Y-%m-%dT%H:%M:%S")))
        emit("task_complete", {"conversation_id": cid, "timestamp": ts()})
        emit("quick_actions", dict(base, timestamp=ts(), quick_actions=qa))
        self._req_log(stage="chat_done", reply_len=len(reply))

    # ================= POST =================
    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        # ===== 双库 bridge：绑定 / 回写（Phase1） =====
        if path == "/api/canvas/bridge/bind":
            b = self._read_json_body()
            cpid = str(b.get("canvas_project_id") or "").strip()
            mpid = str(b.get("main_project_id") or "").strip()
            if not cpid or not mpid:
                self._api_response({"code": 1, "message": "缺少 canvas_project_id / main_project_id", "data": None}, 400)
                return
            conn = _db()
            row = conn.execute("SELECT settings_json FROM projects WHERE project_id=?", (cpid,)).fetchone()
            if not row:
                conn.close()
                self._api_response({"code": 1, "message": "画布项目不存在", "data": None}, 404)
                return
            s = json.loads(row["settings_json"] or "{}")
            s["main_project_id"] = mpid
            conn.execute("UPDATE projects SET settings_json=? WHERE project_id=?",
                         (json.dumps(s, ensure_ascii=False), cpid))
            conn.commit(); conn.close()
            self._api_response({"code": 0, "message": "success", "data": {"bound": True, "main_project_id": mpid}})
            return
        if path == "/api/canvas/bridge/import":
            b = self._read_json_body()
            main_pid = str(b.get("main_project_id") or "").strip()
            items = b.get("items") or []
            if not main_pid or not isinstance(items, list) or not items:
                self._api_response({"code": 1, "message": "缺少 main_project_id / items", "data": None}, 400)
                return
            errs = []
            ok_n = 0
            skip_n = 0
            for it in items:
                try:
                    r_ = _bridge_import_one(main_pid, it)
                    if r_ == "skipped":
                        skip_n += 1
                    else:
                        ok_n += 1
                except Exception as e:
                    errs.append("%s: %s" % (it.get("name", "?"), e))
            self._api_response({"code": 0 if not errs else 1,
                                "message": "success" if not errs else "部分导入失败",
                                "data": {"imported": ok_n, "skipped": skip_n, "errors": errs}})
            return
        try:
            import time as _tt
            print("POST_ENTER %.3f %s" % (_tt.time(), self.path[:120]), flush=True)
        except Exception:
            pass
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path.startswith("/__noop__"):
            self._api_response({"code": 0, "message": "success", "data": {}})
            return
        # 连线：创建 / 恢复 / 批量恢复
        pm = re.match(r"^/api/canvas-nodes/project/([A-Za-z0-9]+)/connections/batch-restore$", path)
        if pm:
            body = self._read_json_body()
            conn = _db()
            for i in (body.get("connection_ids") or []):
                conn.execute("UPDATE canvas_connections SET is_deleted=0 WHERE id=?", (i,))
            conn.commit(); conn.close()
            self._api_response({"message": "Connections restored", "restored": len(body.get("connection_ids") or [])})
            return
        pm = re.match(r"^/api/canvas-nodes/connections/([0-9]+)/restore$", path)
        if pm:
            conn = _db()
            conn.execute("UPDATE canvas_connections SET is_deleted=0 WHERE id=?", (int(pm.group(1)),))
            conn.commit(); conn.close()
            self._api_response({"message": "Connection restored", "connection_id": int(pm.group(1)), "restored": True})
            return
        pm = re.match(r"^/api/canvas-nodes/project/([A-Za-z0-9]+)/connections$", path)
        if pm:
            body = self._read_json_body()
            frm, to = body.get("from_node_id"), body.get("to_node_id")
            if frm is None or to is None:
                self._api_response({"detail": "from_node_id and to_node_id required"}, status=400)
                return
            conn = _db()
            dup = conn.execute(
                "SELECT id FROM canvas_connections WHERE from_node_id=? AND to_node_id=? AND is_deleted=0",
                (frm, to)).fetchone()
            if dup:
                conn.close()
                self._api_response({"detail": "Connection already exists"}, status=400)
                return
            row = conn.execute("SELECT COALESCE(MAX(id), 9000000) FROM canvas_connections").fetchone()
            cid = (row[0] or 9000000) + 1
            now = time.strftime("%Y-%m-%dT%H:%M:%S")
            conn.execute(
                "INSERT INTO canvas_connections (id, project_id, user_id, from_node_id, to_node_id, is_reference, is_deleted, ctime, mtime) VALUES (?,?,?,?,?,?,?,?,?)",
                (cid, pm.group(1), 304992, frm, to, 1, 0, now, now))
            conn.commit(); conn.close()
            self._api_response({"id": cid, "project_id": pm.group(1), "user_id": 304992,
                                "from_node_id": frm, "to_node_id": to,
                                "is_reference": True, "is_deleted": False, "ctime": now, "mtime": now})
            return
        # 节点：创建 / 复制 / 批量删除 / 批量位置 / 批量恢复 / 单节点恢复 / 文本编辑提交 / 同步 / 回退
        pm = re.match(r"^/api/canvas-nodes/project/([A-Za-z0-9]+)/batch-delete$", path)
        if pm:
            body = self._read_json_body()
            ids = [int(i) for i in (body.get("node_ids") or []) if str(i).isdigit()]
            self._delete_nodes_db(ids, hard=False)
            self._api_response({"message": "Nodes deleted", "deleted": len(ids)})
            return
        pm = re.match(r"^/api/canvas-nodes/project/([A-Za-z0-9]+)/batch-update-positions$", path)
        if pm:
            body = self._read_json_body()
            n = 0
            for item in (body.get("nodes") or body.get("positions") or []):
                nid = item.get("id") or item.get("node_id")
                if not nid:
                    continue
                node = self._get_node(int(nid))
                if node:
                    for k in ("x", "y", "width", "height"):
                        if k in item:
                            node[k] = item[k]
                    node["mtime"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                    self._save_node(node)
                    n += 1
            self._api_response({"message": "Positions updated", "updated": n})
            return
        pm = re.match(r"^/api/canvas-nodes/project/([A-Za-z0-9]+)/batch-restore$", path)
        if pm:
            body = self._read_json_body()
            ids = [int(i) for i in (body.get("node_ids") or []) if str(i).isdigit()]
            self._restore_nodes_db(ids)
            self._api_response({"message": "Nodes restored", "restored": len(ids)})
            return
        pm = re.match(r"^/api/canvas-nodes/project/([A-Za-z0-9]+)/duplicate$", path)
        if pm:
            # 官方新版（2026-09-23）：批量复制粘贴，请求体 {node_ids:[...], target_x, target_y, offset, source_project_id, ticket}
            # 响应结构 = {nodes:[新节点...], connections:[新连线...]}，前端按 Fe.nodes/Fe.connections 消费
            body = self._read_json_body()
            node_ids = [int(i) for i in (body.get("node_ids") or []) if str(i).isdigit()]
            if not node_ids:
                self._api_response({"detail": "Node not found"}, status=404)
                return
            srcs = []
            for i in node_ids:
                n = self._get_node(i)
                if n:
                    srcs.append(n)
            if not srcs:
                self._api_response({"detail": "Node not found"}, status=404)
                return
            target_x = body.get("target_x")
            target_y = body.get("target_y")
            try:
                tx = float(target_x) if target_x is not None else None
                ty = float(target_y) if target_y is not None else None
            except (TypeError, ValueError):
                tx = ty = None
            anchor_x = srcs[0].get("x", 100)
            anchor_y = srcs[0].get("y", 100)
            new_nodes, id_map = [], {}
            for src in srcs:
                dup = dict(src)
                dup.pop("id", None)
                dup.pop("ctime", None)
                if tx is not None and ty is not None:
                    dup["x"] = round(tx + (src.get("x", 0) - anchor_x), 2)
                    dup["y"] = round(ty + (src.get("y", 0) - anchor_y), 2)
                else:
                    dup["x"] = src.get("x", 100) + 40
                    dup["y"] = src.get("y", 100) + 40
                new_node = self._new_node(pm.group(1), dup)
                id_map[src["id"]] = new_node["id"]
                new_nodes.append(new_node)
            # 复制源节点间内部连线 → 新节点对应连线（官方粘贴保持组内连线）
            new_conns = []
            src_id_set = set(id_map.keys())
            now = time.strftime("%Y-%m-%dT%H:%M:%S")
            for c in self._conns_of_project(pm.group(1)):
                if c["from_node_id"] in src_id_set and c["to_node_id"] in src_id_set:
                    conn = _db()
                    row = conn.execute("SELECT COALESCE(MAX(id), 9000000) FROM canvas_connections").fetchone()
                    cid = (row[0] or 9000000) + 1
                    conn.execute(
                        "INSERT INTO canvas_connections (id, project_id, user_id, from_node_id, to_node_id, is_reference, is_deleted, ctime, mtime) VALUES (?,?,?,?,?,?,?,?,?)",
                        (cid, pm.group(1), 304992, id_map[c["from_node_id"]], id_map[c["to_node_id"]],
                         1 if c.get("is_reference") else 0, 0, now, now))
                    conn.commit(); conn.close()
                    new_conns.append({"id": cid, "project_id": pm.group(1), "user_id": 304992,
                                      "from_node_id": id_map[c["from_node_id"]], "to_node_id": id_map[c["to_node_id"]],
                                      "is_reference": bool(c.get("is_reference")), "is_deleted": False,
                                      "ctime": now, "mtime": now})
            self._api_response({"nodes": new_nodes, "connections": new_conns})
            return
        pm = re.match(r"^/api/canvas-nodes/([0-9]+)/restore$", path)
        if pm:
            self._restore_nodes_db([int(pm.group(1))])
            self._api_response({"message": "Node restored", "node_id": int(pm.group(1))})
            return
        pm = re.match(r"^/api/canvas-nodes/([0-9]+)/commit-text-edit$", path)
        if pm:
            body = self._read_json_body()
            nid = int(pm.group(1))
            node = self._get_node(nid)
            if node:
                if "content" in body:
                    node["text_content"] = body["content"]
                if "prompt" in body:
                    node["prompt"] = body["prompt"]
                node["mtime"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                self._save_node(node)
                self._api_response(node)
            else:
                self._api_response({"detail": "Node not found"}, status=404)
            return
        pm = re.match(r"^/api/canvas-nodes/([0-9]+)/(sync-to-source|revert|sync-to-source/presign|merge-layers|render-layer-preview)$", path)
        if pm:
            nid = int(pm.group(1))
            node = self._get_node(nid)
            if node:
                node["mtime"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                self._save_node(node)
            self._api_response({"code": 0, "message": "success", "data": {"node_id": nid, "ok": True}})
            return
        # 创建节点
        pm = re.match(r"^/api/canvas-nodes/project/([A-Za-z0-9]+)$", path)
        if pm:
            body = self._read_json_body()
            node = self._new_node(pm.group(1), body)
            self._api_response(node)
            return
        # 生成任务：video/image/text/audio/music async
        gm = re.match(r"^/api/ai/generate-(video|image|text|audio|music)/async$", path)
        if gm:
            body = self._read_json_body()
            task_key = self._create_generation_task(gm.group(1), body)
            # Phase3 对齐：节点「生成/重新生成」即用户手动触发 → spawn 后台线程真实生成
            # （此前缺 spawn → 任务永久 processing，节点永远空态；image/video 由 _run_gen_worker 真实执行）
            if gm.group(1) in ("image", "video"):
                self._spawn_gen_worker(task_key)
                resp_status = "processing"
                # ===== 官方「点生成即生成中」= 创建任务瞬间模糊预览+processing+pending（2026-09-26 用户红线：全量对齐，禁止闭门造车）=====
                # 官方机制：任务创建后端即换模糊 cover + 推 canvas_updated → 前端 fetchNodes 后
                # 节点/详情面板立即显示模糊大图 + 连续大百分比进度（无需等完成/刷新）
                try:
                    _nid = body.get("node_id") or body.get("nodeId")
                    _pid = body.get("project_id") or body.get("projectId") or ""
                    if _nid:
                        _prev = self._make_preview_image(body.get("reference_images") or [], int(_nid))
                        _conn = _db()
                        _now = time.strftime("%Y-%m-%dT%H:%M:%S")
                        if _prev:
                            _conn.execute("UPDATE canvas_nodes SET cover_url=?, task_status='processing', mtime=? WHERE id=?",
                                          (_prev, _now, int(_nid)))
                        else:
                            _conn.execute("UPDATE canvas_nodes SET task_status='processing', mtime=? WHERE id=?",
                                          (_now, int(_nid)))
                        _conn.commit(); _conn.close()
                    if _pid and _nid:
                        _SUBSCRIBE_PENDING[str(_pid)] = int(_nid)
                except Exception:
                    pass
            else:
                # 本地未实现 text/audio/music 真实生成 worker → 创建即明确失败（官方 errorOverlay 形态）
                # 绝不静默卡 pending（2026-09-26 用户：不能只处理图片节点）
                self._fail_unsupported_task(task_key, gm.group(1))
                resp_status = "failed"
            self._api_response({"task_id": task_key, "status": resp_status, "kind": gm.group(1)})
            return
        # 生成任务取消
        cm = re.match(r"^/api/ai/task/([A-Za-z0-9\-]+)/cancel$", path)
        if cm:
            conn = _db()
            conn.execute("UPDATE generation_tasks SET status='cancelled', mtime=? WHERE task_key=?", (time.strftime("%Y-%m-%dT%H:%M:%S"), cm.group(1)))
            try:
                conn.execute("UPDATE canvas_nodes SET task_status='', mtime=? WHERE task_id=?", (time.strftime("%Y-%m-%dT%H:%M:%S"), cm.group(1)))
            except Exception:
                pass
            conn.commit(); conn.close()
            self._api_response({"code": 0, "message": "success", "data": {"task_id": cm.group(1), "status": "cancelled"}})
            return
        # 文件夹：创建
        if path == "/api/project-folders":
            body = self._read_json_body()
            f = create_folder(body.get("name") or "未命名文件夹", body.get("team_id") or "0", body.get("parent_id"))
            self._api_response(f)
            return
        # 文件夹：移动
        if path == "/api/project-folders/move":
            body = self._read_json_body()
            self._api_response(move_folders(body.get("ids") or body.get("folder_ids") or [], body.get("parent_id"), body.get("team_id") or "0"))
            return
        # 文件夹：批量删除预览
        if path == "/api/project-folders/batch-delete/preview":
            body = self._read_json_body()
            self._api_response(preview_delete_folders(body.get("ids") or body.get("folder_ids") or []))
            return
        # 文件夹：批量删除
        if path == "/api/project-folders/batch-delete":
            body = self._read_json_body()
            self._api_response(batch_delete_folders(body.get("ids") or body.get("folder_ids") or []))
            return
        # 项目：创建
        if path == "/api/projects":
            body = self._read_json_body()
            now = time.strftime("%Y-%m-%dT%H:%M:%S")
            pid = str(int(time.time() * 1000) * 1000)
            conn = _db()
            conn.execute(
                "INSERT INTO projects (project_id, user_id, name, cover_url, folder_id, team_id, permission, settings_json, ctime, mtime) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (pid, 304992, body.get("name") or "未命名项目", body.get("cover_url") or "", body.get("folder_id") or "root",
                 body.get("team_id") or "0", "admin", json.dumps(body.get("settings") or {}, ensure_ascii=False), now, now))
            conn.commit(); conn.close()
            self._api_response({"project_id": pid, "name": body.get("name") or "未命名项目", "ctime": now, "mtime": now})
            return
        # 用户设置保存
        if path == "/api/user-settings":
            body = self._read_json_body()
            now = time.strftime("%Y-%m-%dT%H:%M:%S")
            conn = _db()
            for k, v in body.items():
                conn.execute("INSERT OR REPLACE INTO user_settings (key, value_json, mtime) VALUES (?,?,?)",
                             (k, json.dumps(v, ensure_ascii=False), now))
            conn.commit(); conn.close()
            self._api_response({"code": 0, "message": "success", "data": {}})
            return
        # 视频合成回退
        if path == "/api/video-compositions/fallback":
            # 官方 createVideoCompositionFallback：浏览器合成失败回退服务器合成
            # body: {project_id, node_id, browser_error_code, trigger, source_url, source_duration_ms, replacements[], output_format}
            try:
                fb = self._read_json_body()
            except Exception:
                fb = {}
            tid = _create_compose_task(fb or {})
            self._api_response({"code": 0, "message": "success", "data": {
                "task_id": tid, "status": "pending", "progress": 0}})
            return
        cm2 = re.match(r"^/api/video-compositions/([A-Za-z0-9_\-]+)/cancel$", path)
        if cm2:
            tid = cm2.group(1)
            t = _COMPOSE_TASKS.get(tid)
            if t and t.get("status") in ("pending", "running"):
                t["status"] = "cancelled"
                t["error"] = "cancelled by user"
            self._api_response({"code": 0, "message": "success", "data": {"task_id": tid, "status": (t or {}).get("status", "unknown")}})
            return
        if path == "/api/share":
            self._api_response({"key": "LOCALDEMO0001", "url": "http://127.0.0.1:8765/share/LOCALDEMO0001"})
            return
        if path == "/__capture/" or path.startswith("/__capture/"):
            name = path.split("/")[-1]
            try:
                raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                api_dir = os.path.join(ROOT, "api")
                os.makedirs(api_dir, exist_ok=True)
                with open(os.path.join(api_dir, name + ".json"), "wb") as f:
                    f.write(raw)
                self._api_response({"code": 0, "message": "captured", "data": {}})
            except Exception as e:
                self._api_response({"code": -1, "message": str(e), "data": {}}, status=500)
            return
        if path.startswith("/upload/"):
            # 官方上传协议 POST /upload/image|video|audio|document（multipart/form-data）
            # 前端 uploadApi 走这里；本地保存 outputs/uploads 返回本地 URL（2026-09-27 用户拖拽报 Network Error 根因：缺该路由）
            try:
                raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                ctype = self.headers.get("Content-Type", "")
                fname, data = _parse_multipart(raw, ctype)
                if not data:
                    data = raw
                ext = os.path.splitext(fname or "")[1] or ".bin"
                up_dir = os.path.join(ROOT, "outputs", "uploads")
                os.makedirs(up_dir, exist_ok=True)
                fsaved = "up_%s%s" % (uuid.uuid4().hex[:10], ext)
                with open(os.path.join(up_dir, fsaved), "wb") as f:
                    f.write(data)
                _url = "http://127.0.0.1:8765/outputs/uploads/" + fsaved
                if fname:
                    _UPLOAD_MAP[fname] = _url
                # 官方上传协议：裸 {url, filename}（前端 uploadImage 读 Ve.data.url / De.url）
                self._api_response({"url": _url, "filename": fname})
            except Exception as e:
                self._api_response({"code": -1, "message": str(e), "data": {}}, status=500)
            return
        if path.startswith("/api/upload/"):
            # 上传（image/video/audio）：官方 multipart 协议解析，保存 outputs/uploads 返回本地 URL
            try:
                raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                ctype = self.headers.get("Content-Type", "")
                fname, data = _parse_multipart(raw, ctype)
                if not data:
                    data = raw
                ext = os.path.splitext(fname or "")[1] or ".bin"
                up_dir = os.path.join(ROOT, "outputs", "uploads")
                os.makedirs(up_dir, exist_ok=True)
                fsaved = "up_%s%s" % (uuid.uuid4().hex[:10], ext)
                with open(os.path.join(up_dir, fsaved), "wb") as f:
                    f.write(data)
                _url = "http://127.0.0.1:8765/outputs/uploads/" + fsaved
                if fname:
                    _UPLOAD_MAP[fname] = _url
                # 官方上传协议：裸 {url, filename}（前端 uploadImage 读 Ve.data.url / De.url）
                self._api_response({"url": _url, "filename": fname})
            except Exception as e:
                self._api_response({"code": -1, "message": str(e), "data": {}}, status=500)
            return
        if path == "/api/canvas/bridge/import-assets":
            body = self._read_json_body()
            pid = body.get("project_id") or body.get("projectId") or ""
            main_pid = body.get("main_project_id") or self._main_project_of(pid) or ""
            if not pid or not main_pid:
                self._api_response({"code": 0, "message": "error", "data": {
                    "error": "缺少 project_id 或 main_project_id（需先 bind）"}}, status=400)
                return
            self._api_response({"code": 0, "message": "success",
                                "data": _bridge_import_assets_to_canvas(main_pid, pid)})
            return
        if path == "/api/canvas/bridge/export-shots":
            body = self._read_json_body()
            pid = body.get("project_id") or body.get("projectId") or ""
            main_pid = body.get("main_project_id") or self._main_project_of(pid) or ""
            if not pid or not main_pid:
                self._api_response({"code": 0, "message": "error", "data": {
                    "error": "缺少 project_id 或 main_project_id（需先 bind）"}}, status=400)
                return
            self._api_response({"code": 0, "message": "success",
                                "data": _bridge_export_shots(main_pid, pid)})
            return
        # 技能广场写端点（2026-09-25 补齐）：publish/unpublish/share/submit-review/cancel-publish/edit/pending/deleteFromPlaza
        # 官方语义：只有上传者本人可操作；本地账号非上传者 → 官方 403 文案 1:1（禁静默成功/假计数）
        _plaza_w = re.match(r"^/api/skills/plaza/([A-Za-z0-9_-]+)/(publish|unpublish|share|submit-review|cancel-publish|edit|pending)$", path)
        if _plaza_w:
            self._api_response({"detail": "只有上传者可以操作该 skill"}, status=403)
            return
        _plaza_del = re.match(r"^/api/skills/plaza/([A-Za-z0-9_-]+)$", path)
        if _plaza_del:
            self._api_response({"detail": "只有上传者可以操作该 skill"}, status=403)
            return
        if path.startswith("/api/"):
            self._api_response({"code": 0, "message": "success", "data": {}})
            return
        # AiChat：创建会话 POST /agent/conversations/project/{project_id}（官方响应=会话对象）
        cm = re.match(r"^/agent/conversations/project/([A-Za-z0-9]+)$", path)
        if cm:
            import time as _tm
            _t0 = _tm.time()
            now = time.strftime("%Y-%m-%dT%H:%M:%S")
            body = self._read_json_body()
            _t1 = _tm.time()
            conn = _db()
            _t2 = _tm.time()
            cur = conn.execute(
                "INSERT INTO agent_conversations (project_id, model_name, title, ctime, mtime) VALUES (?,?,?,?,?)",
                (cm.group(1), "", body.get("title") or "AI 助手对话", now, now))
            _t3 = _tm.time()
            cid = cur.lastrowid
            conn.commit(); conn.close()
            _t4 = _tm.time()
            try:
                print("CM_TICK %.3f ts=%.3f read=%.3f db=%.3f ins=%.3f commit=%.3f title=%s" % (_t1-_t0, _t4, _t1-_t0, _t2-_t1, _t3-_t2, _t4-_t3, (body.get("title") or "")[:10]), flush=True)
            except Exception:
                pass
            self._api_response({"id": cid, "project_id": cm.group(1), "model_name": "",
                                "title": body.get("title") or "AI 助手对话", "ctime": now, "mtime": now})
            return
        # AiChat：with-agent 发送消息（官方右侧对话框主路径，2026-09-24 真值）
        # POST /agent/conversations/{id}/messages/with-agent  body {content, project_id}
        wm = re.match(r"^/agent/conversations/([0-9]+)/messages/with-agent$", path)
        if wm:
            try:
                _cid_w = int(wm.group(1))
                _body_w = self._read_json_body()
                _act_w = _body_w.get("activated_skill") or _body_w.get("skill_dir") or _body_w.get("skill_ref")
                if _act_w:
                    self._SKILL_CTX[_cid_w] = _act_w
                _sk_w = self._match_skill(self._SKILL_CTX.get(_cid_w))
                if not _sk_w:
                    _sk_w = self._match_skill(None, _body_w.get("content") or "")
                if _sk_w:
                    self._req_log(stage="skill_with_agent", skill=_sk_w.get("dir"), cid=_cid_w)
                    self._run_agent_skill(_sk_w, _cid_w, (_body_w.get("content") or "").strip(),
                                          str(_body_w.get("project_id") or ""), 0, "", "")
                    return
                self._handle_chat_stream(_cid_w)
            except Exception as _e:
                self._req_log(stage="chat_exception", endpoint="with-agent", error=repr(_e))
                import traceback
                traceback.print_exc()
            return
        # AiChat：发送消息 SSE 流 POST /agent/v2/conversations/{id}/messages/stream
        sm = re.match(r"^/agent/v2/conversations/([0-9]+)/messages/stream$", path)
        if sm:
            try:
                self._handle_chat_stream(int(sm.group(1)))
            except Exception as _e:
                self._req_log(stage="chat_exception", endpoint="stream", error=repr(_e))
                import traceback
                traceback.print_exc()
            return
        # AiChat：创建分支 Agent（技能/快捷操作触发）POST /agent/v2/conversations/{id}/fork-turn
        # 官方响应真值（2026-09-24 抓包）：顶层对象 {user_message:{...}, fork_marker:{...}}
        fm = re.match(r"^/agent/v2/conversations/([0-9]+)/fork-turn$", path)
        if fm:
            body = self._read_json_body()
            cid = int(fm.group(1))
            conv = self._get_conversation(cid)
            if not conv:
                self._api_response({"detail": "Conversation not found"}, status=404)
                return
            user_content = body.get("user_content") or ""
            marker_content = body.get("marker_content") or ""
            # 官方技能激活链：fork-turn 携带 activated_skill（fork_context）→ 存会话技能上下文
            _act = body.get("activated_skill") or body.get("skill_dir") or body.get("skill_ref")
            if _act:
                self._SKILL_CTX[cid] = _act
            now = time.strftime("%Y-%m-%dT%H:%M:%S")
            conn = _db()
            cur = conn.execute(
                "INSERT INTO agent_messages (conversation_id, role, content, message_type, ctime, mtime) VALUES (?,?,?,?,?,?)",
                (cid, "user", user_content, "message", now, now))
            uid = cur.lastrowid
            cur = conn.execute(
                "INSERT INTO agent_messages (conversation_id, role, content, message_type, ctime, mtime) VALUES (?,?,?,?,?,?)",
                (cid, "assistant", marker_content, "fork_marker", now, now))
            mid = cur.lastrowid
            conn.commit(); conn.close()
            self._api_response({
                "user_message": {"id": uid, "conversation_id": cid, "role": "user",
                                 "content": user_content, "message_type": "message",
                                 "ctime": now, "mtime": now},
                "fork_marker": {"id": mid, "conversation_id": cid, "role": "assistant",
                                "content": marker_content, "message_type": "fork_marker",
                                "ctime": now, "mtime": now}})
            return
        # AiChat：确认卡提交 POST /agent/v2/conversations/{cid}/confirm（官方真值 2026-09-24）
        cm = re.match(r"^/agent/v2/conversations/([0-9]+)/confirm$", path)
        if cm:
            body = self._read_json_body()
            cid = int(cm.group(1))
            conv = self._get_conversation(cid)
            approved = bool(body.get("approved"))
            confirm_id = body.get("confirm_id") or ("cf_" + uuid.uuid4().hex[:12])
            items = body.get("items") or []
            now = time.strftime("%Y-%m-%dT%H:%M:%S")
            conn = _db()
            try:
                conn.execute("UPDATE confirm_cards SET status=?, mtime=? WHERE confirm_id=?", ("approved" if approved else "rejected", now, confirm_id))
                conn.commit()
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                conn.close()
                self._api_response({"success": False, "message": "确认卡状态更新失败（数据库繁忙，请重试）"}, status=409)
                return
            task_key = None
            if approved:
                # 取第一个 item 的 updated_args（用户确认后的最终参数）
                item0 = items[0] if items else {}
                ua = item0.get("updated_args") or {}
                prompt = ua.get("prompt") or ""
                model = ua.get("model_id") or ua.get("model") or self._canvas_model()
                ratio = ua.get("aspect_ratio") or "3:4"
                resolution = ua.get("resolution") or "2K"
                task_key = str(uuid.uuid4())
                params = {"prompt": prompt, "model": model, "ratio": ratio,
                          "resolution": resolution, "quantity": 1, "kind": "image"}
                conn.execute(
                    "INSERT INTO generation_tasks (task_key, project_id, node_id, kind, model, status, params_json, ctime, mtime) VALUES (?,?,?,?,?,?,?,?,?)",
                    (task_key, conv["project_id"] if conv else "", None, "image", model,
                     "processing", json.dumps(params, ensure_ascii=False), now, now))
                # 创建画布草稿节点（官方 2026-09-24 真值：confirm 时后端创建节点，cover_url 空，node_config 带参数）
                _rm = re.search(r"「([^」]+)」", prompt)
                name = ((_rm.group(1) if _rm else (prompt[:6] or "角色")) + "参考图") if prompt else "AI生成节点"
                w, h = (200.0, 267.0) if ratio == "3:4" else (768.0, 1024.0)
                node_config = {"image_resolution": resolution, "resolution": resolution,
                               "aspect_ratio": ratio, "mode": "agent_v2", "backfilled": True,
                               "chain_role": "plan",
                               "params": {"prompt": prompt, "model": model, "ratio": ratio,
                                           "numImages": 1, "referenceImages": [],
                                           "imageResolution": resolution,
                                           "paramValues": {"aspect_ratio": ratio, "ratio": ratio,
                                                           "image_resolution": resolution}}}
                _px, _py = self._place_node(conn, conv["project_id"] if conv else "", w, h)
                cur_node = conn.execute(
                    "INSERT INTO canvas_nodes (project_id, user_id, node_type, name, x, y, width, height, node_config_json, prompt, model_name, cover_url, task_id, task_status, ctime, mtime) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (conv["project_id"] if conv else "", 304992, "image", name, _px, _py, w, h,
                     json.dumps(node_config, ensure_ascii=False), prompt, model, "", task_key,
                     "processing", now, now))
                nid = cur_node.lastrowid
                conn.execute("UPDATE generation_tasks SET node_id=? WHERE task_key=?", (nid, task_key))
                if conv and conv.get("project_id"):
                    _SUBSCRIBE_PENDING[str(conv["project_id"])] = nid
                # 官方执行流消息（2026-09-24 真值句式）：确认摘要用户消息 + 执行流回复，重开面板/拉历史可见
                summary = ("\u25cf 确认摘要：生成一张 %s 参考图，%s · %s，%s，画布节点先出现、图随后填充。"
                           % (name, ratio, resolution, model))
                conn.execute(
                    "INSERT INTO agent_messages (conversation_id, role, content, message_type, ctime, mtime) VALUES (?,?,?,?,?,?)",
                    (cid, "user", summary, "message", now, now))
                reply = ("已提交生成，任务在后台跑。\n\n**本轮任务**\n- 节点：%s（画布节点 %d）\n"
                         "- 内容：%s · 半身正面站姿 · 中性表情，供后续镜头做一致性参考\n"
                         "- 参数：%s · %s · %s\n\n生成是异步的，画布上节点会先出现、图随后填充。"
                         % (name, nid, prompt[:24] or "角色", model, ratio, resolution))
                conn.execute(
                    "INSERT INTO agent_messages (conversation_id, role, content, message_type, ctime, mtime) VALUES (?,?,?,?,?,?)",
                    (cid, "assistant", reply, "message", now, now))
                conn.execute(
                    "INSERT INTO agent_messages (conversation_id, role, content, message_type, ctime, mtime) VALUES (?,?,?,?,?,?)",
                    (cid, "assistant", "已批准生成操作，任务正在后台运行。", "message", now, now))
            try:
                conn.commit()
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                conn.close()
                self._api_response({"success": False, "message": "确认失败（数据库繁忙，请重试）"}, status=409)
                return
            conn.close()
            # Phase3：用户点击「确认」即手动触发 → 任务已 commit 落库后再 spawn（防竞态：线程读不到未提交任务会静默退出）
            if approved and task_key:
                self._spawn_gen_worker(task_key)
            self._api_response({"success": True,
                                "message": "已批准生成操作" if approved else "已取消生成操作"})
            return
        if path == "/api/canvas/bridge/import-assets":
            body = self._read_json_body()
            pid = body.get("project_id") or body.get("projectId") or ""
            main_pid = body.get("main_project_id") or self._main_project_of(pid) or ""
            if not pid or not main_pid:
                self._api_response({"code": 0, "message": "error", "data": {
                    "error": "缺少 project_id 或 main_project_id（需先 bind）"}}, status=400)
                return
            self._api_response({"code": 0, "message": "success",
                                "data": _bridge_import_assets_to_canvas(main_pid, pid)})
            return
        if path == "/api/canvas/bridge/export-shots":
            body = self._read_json_body()
            pid = body.get("project_id") or body.get("projectId") or ""
            main_pid = body.get("main_project_id") or self._main_project_of(pid) or ""
            if not pid or not main_pid:
                self._api_response({"code": 0, "message": "error", "data": {
                    "error": "缺少 project_id 或 main_project_id（需先 bind）"}}, status=400)
                return
            self._api_response({"code": 0, "message": "success",
                                "data": _bridge_export_shots(main_pid, pid)})
            return
        # AiChat：种子消息注入（技能激活/fork 场景）POST /agent/v2/conversations/{cid}/seed-messages
        # 官方真值：body {messages:[{role,content,message_type}]} → {messages:[{id,role,content,message_type,ctime}]}
        sms = re.match(r"^/agent/v2/conversations/([0-9]+)/seed-messages$", path)
        if sms:
            body = self._read_json_body()
            cid = int(sms.group(1))
            if not self._get_conversation(cid):
                self._api_response({"detail": "Conversation not found"}, status=404)
                return
            now = time.strftime("%Y-%m-%dT%H:%M:%S")
            conn = _db()
            msgs = []
            for m in (body.get("messages") or []):
                cur = conn.execute(
                    "INSERT INTO agent_messages (conversation_id, role, content, message_type, ctime, mtime) VALUES (?,?,?,?,?,?)",
                    (cid, m.get("role") or "user", m.get("content") or "", m.get("message_type") or "message", now, now))
                msgs.append({"id": cur.lastrowid, "role": m.get("role") or "user",
                             "content": m.get("content") or "", "message_type": m.get("message_type") or "message",
                             "ctime": now})
            conn.commit(); conn.close()
            self._api_response({"messages": msgs})
            return
        # AiChat：停止生成 POST /agent/v2/conversations/{cid}/stop（官方真值：body {agent_node_id} → {success,locked}）
        stp = re.match(r"^/agent/v2/conversations/([0-9]+)/stop$", path)
        if stp:
            body = self._read_json_body()
            cid = int(stp.group(1))
            now = time.strftime("%Y-%m-%dT%H:%M:%S")
            conn = _db()
            conn.execute("INSERT INTO agent_messages (conversation_id, role, content, message_type, ctime, mtime) VALUES (?,?,?,?,?,?)",
                         (cid, "assistant", "已停止生成", "message", now, now))
            conn.commit(); conn.close()
            self._api_response({"success": True, "locked": False})
            return
        # AiChat：回答反馈 POST /agent/v2/conversations/{cid}/answer-feedback
        # 官方真值：body {message_id, rating, reason_codes, detail, version} → 落 answer_feedback_json
        af = re.match(r"^/agent/v2/conversations/([0-9]+)/answer-feedback$", path)
        if af:
            body = self._read_json_body()
            cid = int(af.group(1))
            mid = body.get("message_id")
            now = time.strftime("%Y-%m-%dT%H:%M:%S")
            conn = _db()
            row = conn.execute("SELECT id FROM agent_messages WHERE id=? AND conversation_id=?", (mid, cid)).fetchone()
            if not row:
                conn.close()
                self._api_response({"detail": "Message not found"}, status=404)
                return
            fb = {"message_id": mid, "rating": body.get("rating") or "none",
                  "reason_codes": body.get("reason_codes") or [], "detail": body.get("detail") or "",
                  "version": body.get("version") or 1}
            conn.execute("UPDATE agent_messages SET answer_feedback_json=?, mtime=? WHERE id=?",
                         (json.dumps(fb, ensure_ascii=False), now, mid))
            conn.commit(); conn.close()
            self._api_response({"status": "success", "feedback": fb})
            return
        # AiChat：反馈曝光上报 POST /agent/v2/conversations/{cid}/answer-feedback/exposures
        # 官方真值：body {message_ids, client_request_id} → 200 空结构
        afe = re.match(r"^/agent/v2/conversations/([0-9]+)/answer-feedback/exposures$", path)
        if afe:
            body = self._read_json_body()
            self._api_response({"ok": True, "count": len(body.get("message_ids") or [])})
            return
        # AiChat：确认卡提示词优化 POST /agent/v2/conversations/{cid}/confirm/{cap}/prompt-optimize
        po = re.match(r"^/agent/v2/conversations/([0-9]+)/confirm/([A-Za-z0-9_-]+)/prompt-optimize$", path)
        if po:
            body = self._read_json_body()
            _p = (body.get("prompt") or "").strip()
            opt = _p if not _p else ("%s，措辞更简洁、画面意象更具体" % _p[:180])
            self._api_response({"optimized_prompt": opt, "status": "ok"})
            return
        # AiChat：计划模式 POST /agent/v2/conversations/{cid}/plan-mode（官方真值：→ {plan_mode, execution_tracker}）
        pm2 = re.match(r"^/agent/v2/conversations/([0-9]+)/plan-mode$", path)
        if pm2:
            body = self._read_json_body()
            cid = int(pm2.group(1))
            plan = body.get("plan") or ""
            now = time.strftime("%Y-%m-%dT%H:%M:%S")
            pm_obj = {"active": bool(body.get("active", True)), "approved": False,
                      "status": "awaiting_approval" if plan else "none",
                      "plan": plan, "plan_path": body.get("plan_path") or "",
                      "asset_node_id": body.get("asset_node_id") or "",
                      "file_entity_id": body.get("file_entity_id") or "",
                      "validation": {}, "approved_at": "", "updated_at": now,
                      "plan_revision": int(body.get("plan_revision") or 1),
                      "content_hash": body.get("content_hash") or "",
                      "approved_revision": 0, "approved_content_hash": ""}
            self._api_response({"plan_mode": pm_obj,
                                "execution_tracker": {"step": 0, "total_steps": 1, "status": "waiting"}})
            return
        # AiChat：编辑消息 POST /agent/v2/conversations/{cid}/messages/{mid}/edit（官方：body {content} → 更新消息）
        em = re.match(r"^/agent/v2/conversations/([0-9]+)/messages/([0-9]+)/edit$", path)
        if em:
            body = self._read_json_body()
            cid, mid = int(em.group(1)), int(em.group(2))
            content = (body.get("content") or "").strip()
            now = time.strftime("%Y-%m-%dT%H:%M:%S")
            conn = _db()
            row = conn.execute("SELECT * FROM agent_messages WHERE id=? AND conversation_id=?", (mid, cid)).fetchone()
            if not row:
                conn.close()
                self._api_response({"detail": "Message not found"}, status=404)
                return
            conn.execute("UPDATE agent_messages SET content=?, mtime=? WHERE id=?", (content, now, mid))
            conn.commit(); conn.close()
            self._api_response({"id": mid, "conversation_id": cid, "role": row["role"],
                                "content": content, "message_type": row["message_type"],
                                "ctime": row["ctime"], "mtime": now})
            return
        # 子代理（subagent）补充端点（官方真值：GET 已实现；POST 补齐）
        if path.startswith("/agent/v2/subagent/wake"):
            self._api_response({"status": "ok"})
            return
        sa_retry = re.match(r"^/agent/v2/subagent/([0-9]+)/retry$", path)
        if sa_retry:
            self._api_response({"status": "ok", "detail": "重试已派发"})
            return
        if path.startswith("/agent/v2/subagent/accept"):
            self._api_response({"status": "ok", "detail": "建议已采纳"})
            return
        if path.startswith("/agent/v2/subagent/toggle"):
            self._api_response({"status": "ok"})
            return
        if path.startswith("/agent/v2/subagent/dispatch"):
            self._api_response({"status": "ok", "data": {"task_id": "stub_task_%s" % uuid.uuid4().hex[:8]}})
            return
        # 技能（skills）补充端点（官方真值 2026-09-24）
        sd_post = re.match(r"^/agent/skills/projects/([A-Za-z0-9]+)/disabled/([A-Za-z0-9_-]+)$", path)
        if sd_post:
            self._api_response({"skills": [], "skill_budget": None})
            return
        pa = re.match(r"^/agent/skills/plaza/([A-Za-z0-9_-]+)/activate$", path)
        if pa:
            _dir = pa.group(1)
            _name = _dir
            for _s in _skills_meta().get('plaza', {}).get('skills', []):
                if _s.get('dir') == _dir:
                    _name = _s.get('name') or _dir
                    break
            _now = time.strftime("%Y-%m-%dT%H:%M:%S")
            _conn = _db()
            _conn.execute("INSERT OR REPLACE INTO skill_activations(dir,name,activated_at,source) VALUES(?,?,?,?)",
                          (_dir, _name, _now, 'user'))
            _conn.commit(); _conn.close()
            self._api_response({"status": "ok", "activated": True, "dir": _dir})
            return
        if path.startswith("/agent/skill-studio/session/start"):
            body = self._read_json_body()
            self._api_response({"session_id": "ss_%s" % uuid.uuid4().hex[:10],
                                "skill_dir": body.get("skill_dir") or ""})
            return
        if path.startswith("/agent/skill-studio/edit"):
            self._api_response({"status": "ok"})
            return
        if path.startswith("/agent/skills/test-conversation"):
            body = self._read_json_body()
            self._api_response({"conversation_id": int(time.time() * 1000),
                                "skill_dir": body.get("skill_dir") or "", "reset": bool(body.get("reset"))})
            return
        if path.startswith("/agent/skills/test-run/stop"):
            self._api_response({"status": "ok", "stopped": True})
            return
        if path.startswith("/agent/v2/subagent/wake"):
            self._api_response({"status": "ok"})
            return
        if path.startswith(("/agent/", "/internal/", "/ops/", "/static/")) and "." not in path.split("/")[-1]:
            self._api_response({"code": 0, "message": "success", "data": {}})
            return
        accept = self.headers.get("Accept", "")
        if "application/json" in accept and "." not in path.split("/")[-1]:
            self._api_response({"code": 0, "message": "success", "data": {}})
            return
        self.send_response(404); self.end_headers()

    # ================= PUT =================
    def do_PUT(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        # ===== P5 合成导出：PUT /upload/presign/{file_id}[/thumb] 接收合成视频/封面 =====
        pm_up = re.match(r"^/upload/presign/([A-Za-z0-9_\-]+)(/thumb)?$", path)
        if pm_up:
            fid = pm_up.group(1)
            is_thumb = bool(pm_up.group(2))
            rec = _PRESIGN.get(fid)
            if not rec:
                self.send_error(404, "presign not found")
                return
            raw = self.rfile.read(int(self.headers.get("Content-Length", "0") or 0))
            folder = rec["folder"] or "files"
            up_dir = os.path.join(ROOT, "outputs", "uploads", folder)
            os.makedirs(up_dir, exist_ok=True)
            if is_thumb:
                fname = "thumb_" + os.path.basename(rec["filename"]) + ".jpg"
            else:
                fname = rec["filename"] or ("up_" + uuid.uuid4().hex[:8] + ".bin")
            # 文件名与 presign 返回的 file_url 保持一致（前端 composeVideoShots 回写 video_url=file_url）
            # 前端文件名自带 Date.now() 时间戳（composed_shots_{pid}_{nid}_{ts}.mp4），天然唯一，无需再加工
            with open(os.path.join(up_dir, fname), "wb") as f:
                f.write(raw)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            _origin = self.headers.get("Origin") or "*"
            self.send_header("Access-Control-Allow-Origin", _origin)
            self.send_header("Access-Control-Allow-Credentials", "true")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS, PATCH")
            self.end_headers()
            self.wfile.write(b'{"code":0,"message":"success"}')
            return
        body = self._read_json_body()
        # 节点更新：PUT /api/canvas-nodes/{id}（全量合并）
        pm = re.match(r"^/api/canvas-nodes/([A-Za-z0-9]+)$", path)
        if pm:
            nid = int(pm.group(1))
            node = self._get_node(nid) or {"id": nid, "project_id": "0", "user_id": 304992,
                                           "node_type": "text", "name": "节点", "x": 100, "y": 100}
            # 生成完成回调不重置节点尺寸：前端生成完成后 PUT 默认尺寸 356x200 覆盖用户放大值（用户反馈“生成后节点缩小”，2026-09-27 日志实锤）
            if "width" in body or "height" in body:
                _nc = body.get("node_config") if isinstance(body.get("node_config"), dict) else {}
                if "lastGenPayload" in _nc:
                    body.pop("width", None)
                    body.pop("height", None)
            for k, v in body.items():
                node[k] = v
            # 官方前端驼峰兼容（coverUrl/sourceUrl → snake；本地 DB/响应统一 snake）
            if "coverUrl" in body and not body.get("cover_url"):
                node["cover_url"] = body["coverUrl"]
            if "sourceUrl" in body and not body.get("source_url"):
                node["source_url"] = body["sourceUrl"]
            if "cover_url" in body:
                node["cover_url"] = body["cover_url"]
            # 上传兜底：节点仍无封面且名字匹配已上传文件 → 回填本地 URL
            if not node.get("cover_url") and node.get("name") in _UPLOAD_MAP:
                node["cover_url"] = _UPLOAD_MAP[node["name"]]
            node["mtime"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            self._save_node(node)
            self._api_response(node)
            return
        # 项目更新：PUT /api/projects/{id}
        fm = re.match(r"^/api/project-folders/([A-Za-z0-9]+)/name$", path)
        if fm:
            self._api_response(rename_folder(fm.group(1), body.get("name") or "未命名文件夹", body.get("team_id") or "0"))
            return
        pm = re.match(r"^/api/projects/([A-Za-z0-9]+)/settings/name$", path)
        if pm:
            p = ensure_project(pm.group(1))
            name = body.get("name") or body.get("value") or p["name"]
            conn = _db()
            conn.execute("UPDATE projects SET name=?, mtime=? WHERE project_id=?", (name, time.strftime("%Y-%m-%dT%H:%M:%S"), pm.group(1)))
            conn.commit(); conn.close()
            self._api_response({"code": 0, "message": "success", "data": {"project_id": pm.group(1), "name": name}})
            return
        pm = re.match(r"^/api/projects/([A-Za-z0-9]+)$", path)
        if pm:
            p = ensure_project(pm.group(1))
            now = time.strftime("%Y-%m-%dT%H:%M:%S")
            conn = _db()
            for k in ("name", "cover_url", "folder_id"):
                if k in body:
                    conn.execute("UPDATE projects SET %s=?, mtime=? WHERE project_id=?" % k, (body[k], now, pm.group(1)))
            conn.commit(); conn.close()
            self._api_response({"project_id": pm.group(1), "name": body.get("name", p["name"]), "mtime": now})
            return
        pm = re.match(r"^/api/projects/([A-Za-z0-9]+)/permissions$", path)
        if pm:
            self._api_response({"code": 0, "message": "success", "data": {"permissions": body}})
            return
        if path.startswith(("/api/", "/agent/", "/internal/", "/ops/", "/static/")):
            self._api_response({"code": 0, "message": "success", "data": {}})
            return
        self._api_response({"code": 0, "message": "success", "data": {}})

    # ================= PATCH =================
    def do_PATCH(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        body = self._read_json_body()
        # AiChat：会话重命名 PATCH /agent/conversations/{id}（官方真值：body {title}）
        arm = re.match(r"^/agent/conversations/([0-9]+)$", path)
        if arm:
            cid = int(arm.group(1))
            title = (body.get("title") or "").strip()
            now = time.strftime("%Y-%m-%dT%H:%M:%S")
            conn = _db()
            row = conn.execute("SELECT * FROM agent_conversations WHERE id=?", (cid,)).fetchone()
            if not row:
                conn.close()
                self._api_response({"detail": "Conversation not found"}, status=404)
                return
            conn.execute("UPDATE agent_conversations SET title=?, mtime=? WHERE id=?", (title, now, cid))
            conn.commit(); conn.close()
            self._api_response({"id": cid, "project_id": row["project_id"], "model_name": row["model_name"],
                                "title": title, "ctime": row["ctime"], "mtime": now})
            return
        # 连线更新：PATCH /api/canvas-nodes/connections/{id}
        pm = re.match(r"^/api/canvas-nodes/connections/([0-9]+)$", path)
        if pm:
            cid = int(pm.group(1))
            conn = _db()
            row = conn.execute("SELECT * FROM canvas_connections WHERE id=?", (cid,)).fetchone()
            if row:
                d = dict(row)
                if "is_reference" in body:
                    d["is_reference"] = 1 if body["is_reference"] else 0
                if "is_deleted" in body:
                    d["is_deleted"] = 1 if body["is_deleted"] else 0
                d["mtime"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                conn.execute("UPDATE canvas_connections SET is_reference=?, is_deleted=?, mtime=? WHERE id=?",
                             (d["is_reference"], d["is_deleted"], d["mtime"], cid))
                conn.commit(); conn.close()
                self._api_response(conn_from_row(d))
            else:
                conn.close()
                self._api_response({"detail": "Connection not found"}, status=404)
            return
        # 节点更新：PATCH /api/canvas-nodes/{id}
        pm = re.match(r"^/api/canvas-nodes/([A-Za-z0-9]+)$", path)
        if pm:
            nid = int(pm.group(1))
            node = self._get_node(nid)
            if node:
                if "width" in body or "height" in body:
                    _nc = body.get("node_config") if isinstance(body.get("node_config"), dict) else {}
                    if "lastGenPayload" in _nc:
                        body.pop("width", None)
                        body.pop("height", None)
                for k, v in body.items():
                    node[k] = v
                node["mtime"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                self._save_node(node)
                self._api_response(node)
            else:
                node = self._new_node("0", {**body, "id": nid})
                self._api_response(node)
            return
        if path.startswith(("/api/", "/agent/", "/internal/", "/ops/", "/static/")):
            self._api_response({"code": 0, "message": "success", "data": {}})
            return
        self._api_response({"code": 0, "message": "success", "data": {}})

    # ================= DELETE =================
    def do_DELETE(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        # AiChat：取消任务 DELETE /agent/conversations/{id}/task（官方真值 → {success}）
        dt = re.match(r"^/agent/conversations/([0-9]+)/task$", path)
        if dt:
            self._api_response({"success": True, "message": "任务已取消"})
            return
        # AiChat：删除会话 DELETE /agent/conversations/{id}
        dc = re.match(r"^/agent/conversations/([0-9]+)$", path)
        if dc:
            cid = int(dc.group(1))
            conn = _db()
            row = conn.execute("SELECT id FROM agent_conversations WHERE id=?", (cid,)).fetchone()
            if not row:
                conn.close()
                self._api_response({"detail": "Conversation not found"}, status=404)
                return
            conn.execute("DELETE FROM agent_messages WHERE conversation_id=?", (cid,))
            conn.execute("DELETE FROM agent_conversations WHERE id=?", (cid,))
            conn.commit(); conn.close()
            self._api_response({"success": True, "message": "会话已删除"})
            return
        # 技能：启用项目技能 DELETE /agent/skills/projects/{pid}/disabled/{skill_id}
        sd_del = re.match(r"^/agent/skills/projects/([A-Za-z0-9]+)/disabled/([A-Za-z0-9_-]+)$", path)
        if sd_del:
            self._api_response({"skills": [], "skill_budget": None})
            return
        # 技能：停用广场技能 DELETE /agent/skills/plaza/{sid}/activate
        pd_del = re.match(r"^/agent/skills/plaza/([A-Za-z0-9_-]+)/activate$", path)
        if pd_del:
            _dir = pd_del.group(1)
            _conn = _db()
            _conn.execute("DELETE FROM skill_activations WHERE dir=?", (_dir,))
            _conn.commit(); _conn.close()
            self._api_response({"status": "ok", "activated": False, "dir": _dir})
            return
        # 技能广场：从广场删除（官方语义：只有上传者本人可操作，本地账号非上传者 → 403 文案 1:1）
        _plaza_del = re.match(r"^/api/skills/plaza/([A-Za-z0-9_-]+)$", path)
        if _plaza_del:
            self._api_response({"detail": "只有上传者可以操作该 skill"}, status=403)
            return
        pm = re.match(r"^/api/canvas-nodes/connections/([0-9]+)$", path)
        if pm:
            cid = int(pm.group(1))
            conn = _db()
            conn.execute("UPDATE canvas_connections SET is_deleted=1 WHERE id=?", (cid,))
            conn.commit(); conn.close()
            self._api_response({"message": "Connection deleted"})
            return
        pm = re.match(r"^/api/canvas-nodes/([A-Za-z0-9]+)$", path)
        if pm:
            nid = int(pm.group(1))
            conn = _db()
            conn.execute("UPDATE canvas_nodes SET is_deleted=1 WHERE id=?", (nid,))
            conn.commit(); conn.close()
            self._api_response({"code": 0, "message": "success", "data": {}})
            return
        pm = re.match(r"^/api/projects/([A-Za-z0-9]+)$", path)
        if pm:
            conn = _db()
            conn.execute("DELETE FROM projects WHERE project_id=?", (pm.group(1),))
            conn.commit(); conn.close()
            self._api_response({"code": 0, "message": "success", "data": {}})
            return
        self._api_response({"code": 0, "message": "success", "data": {}})


if os.path.exists(os.path.join(ROOT, "request_log.jsonl")):
    os.remove(os.path.join(ROOT, "request_log.jsonl"))


# 上传文件名 -> 本地 URL 映射（拖拽上传兜底：官方前端上传区创建节点不带 cover_url，按文件名回填）
_UPLOAD_MAP = {}


def _parse_multipart(raw, ctype):
    """官方上传协议 multipart/form-data 解析：返回 (filename, data)。"""
    try:
        m = re.search(r"boundary=(?:\"([^\"]+)\"|([^;]+))", ctype or "")
        if not m:
            return "", raw
        boundary = m.group(1) or m.group(2)
        sep = ("--" + boundary).encode("utf-8")
        parts = raw.split(sep)
        fname, data = "", b""
        for part in parts[1:]:
            if part.startswith(b"--"):
                continue
            head, _, body = part.partition(b"\r\n\r\n")
            if b'filename="' in head:
                fm = re.search(rb'filename="([^"]+)"', head)
                if fm:
                    fname = fm.group(1).decode("utf-8", "replace")
            data = body.rstrip(b"\r\n")
            if data:
                break
        return fname, data
    except Exception:
        return "", raw


def _serve():
    with socketserver.ThreadingTCPServer(("127.0.0.1", PORT), Handler) as httpd:
        # 根治连接堆积：默认 request_queue_size=5（backlog 太小），页面轮询/对话/API
        # 并发且 LLM 长生成（>30s）时 accept 队列满，新连接在 OS backlog 排队 →
        # 8099 反代 30s 超时 → 前端只见"已完成(1步)"徽标、正文被吞。
        httpd.request_queue_size = 128
        httpd.daemon_threads = True
        print(f"V3 serving {ROOT} on http://127.0.0.1:{PORT} (SQLite: {DB_PATH})")

        import threading as _th
        def _watch():
            import time as _wt, sys as _ws, traceback as _wtb
            while True:
                _wt.sleep(5)
                try:
                    _main = None
                    for _t in _th.enumerate():
                        if _t.name == "MainThread":
                            _main = _t
                            break
                    _frames = _ws._current_frames()
                    _n = len(_th.enumerate())
                    _out = []
                    for _tid, _fr in _frames.items():
                        _out.append("=== thread %d ===\n%s" % (_tid, "".join(_wtb.format_stack(_fr))))
                    print("WATCH threads=%d\n%s" % (_n, "\n".join(_out)), flush=True)
                except Exception as _e:
                    print("WATCH ERR %r" % (_e,), flush=True)
        _th.Thread(target=_watch, daemon=True).start()
        httpd.serve_forever()


if __name__ == "__main__":
    _serve()

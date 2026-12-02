# -*- coding: utf-8 -*-
"""沙雕动画 · 能力层（《沙雕动画模块-后端设计文档》§2.1）

数据访问（SQLite）/ manifest 读取与缓存 / CSV 编解码 / 上传落盘与校验 / 字段合法性。
纯手搓、零模型调用：本模块及其路由不得引入任何外部推理/生图/生视频依赖。
"""
import io
import json
import os
import re
import hashlib
import time

from db import get_conn, fetch_one, fetch_all, row_to_dict, uid
from common import ApiError

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUTPUTS = os.path.join(ROOT, "outputs")
SHADIAO_OUT = os.path.join(OUTPUTS, "shadiao")
os.makedirs(SHADIAO_OUT, exist_ok=True)

MANIFEST_PATH = os.path.join(ROOT, "frontend", "public", "shadiao-assets", "manifest.json")

# ---- 字段合法性白名单（设计文档 §4.3 / §5.3；CHECK 走代码层，历史教训：DDL CHECK 重建成本高） ----
CATEGORY_KEYS = ["role", "expression", "scene", "prop", "text", "sfx", "bgm", "voice",
                 "transition", "cover", "intro", "font"]
LICENSES = ["cc0", "cc-by", "free-commercial", "free-with-credit", "learning-only", "self-made"]
UPLOAD_EXTS = {"svg", "png", "jpg", "jpeg", "webp", "gif", "mp3", "wav", "m4a", "ogg", "aac", "mp4"}
MAX_UPLOAD = 50 * 1024 * 1024

# JSON 列（反序列化 + 兜底）
_ASSET_JSON = ["tags", "parts", "wardrobe", "fx_kit"]
# 列名 → 前端字段名（snake_case → camelCase，设计文档 §4.3）
_ASSET_MAP = {"asset_id": "assetId", "license_note": "licenseNote", "is_user": "isUser",
              "used_count": "usedCount", "fx_kit": "fxKit",
              "created_at": "createdAt", "updated_at": "updatedAt"}
_ASSET_MAP_INV = {v: k for k, v in _ASSET_MAP.items()}
_EDITABLE = ["category", "name", "tags", "license", "license_note", "file", "thumb",
             "width", "height", "duration", "source", "parts", "wardrobe", "fx_kit"]

# ---- manifest 读取与缓存（mtime 失效，改文件即热更） ----
_manifest_cache = {"mtime": 0.0, "data": None}


def load_manifest():
    try:
        mtime = os.path.getmtime(MANIFEST_PATH)
    except OSError:
        _manifest_cache["data"] = None
        return None
    if _manifest_cache["data"] is not None and _manifest_cache["mtime"] == mtime:
        return _manifest_cache["data"]
    try:
        with io.open(MANIFEST_PATH, encoding="utf-8") as f:
            data = json.load(f)
        _manifest_cache["mtime"] = mtime
        _manifest_cache["data"] = data
        return data
    except Exception:
        _manifest_cache["data"] = None
        return None


# ---- 行对象清理（非法 JSON 兜底，绝不让接口 500） ----
def _clean_json(v, fallback):
    if v is None:
        return fallback
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v)
    except Exception:
        return fallback


def clean_asset(row):
    d = row_to_dict(row)
    for c in _ASSET_JSON:
        if c in d:
            d[c] = _clean_json(d[c], [] if c != "tags" else [])
    out = {}
    for k, v in d.items():
        out[_ASSET_MAP.get(k, k)] = v
    if "isUser" in out:
        out["isUser"] = bool(out["isUser"])
    return out


def asset_from_api(b):
    """前端字段（camelCase）→ 表列（snake_case），只取白名单可写字段。"""
    out = {}
    for k, v in b.items():
        col = _ASSET_MAP_INV.get(k, k)
        if col not in _EDITABLE:
            continue
        if col in _ASSET_JSON:
            if v is None:
                out[col] = "[]" if col != "tags" else "[]"
            else:
                out[col] = json.dumps(v, ensure_ascii=False)
        else:
            out[col] = v
    return out


def validate_asset_fields(b, partial=False):
    """category ∈ 12 key、license ∈ 枚举、name 非空；非法抛 ApiError(41100)。"""
    cat = b.get("category")
    lic = b.get("license")
    name = b.get("name")
    if not partial or cat is not None:
        if cat not in CATEGORY_KEYS:
            raise ApiError("SHADIAO_BAD_PARAMS", "category 必须为 12 分类 key 之一")
    if not partial or lic is not None:
        if lic not in LICENSES:
            raise ApiError("SHADIAO_BAD_PARAMS", "license 必须为许可枚举之一")
    if not partial or name is not None:
        if not name or not str(name).strip():
            raise ApiError("SHADIAO_BAD_PARAMS", "name 必填")


# ---- 分镜 / 设置 / 状态清理 ----
def clean_storyboard(row, with_rows=True):
    d = row_to_dict(row)
    d["rows"] = _clean_json(d.get("rows"), []) if with_rows else None
    d["active"] = bool(d.get("active"))
    d["storyboardId"] = d.pop("storyboard_id", None)
    if "created_at" in d:
        d["createdAt"] = d.pop("created_at")
    if "updated_at" in d:
        d["updatedAt"] = d.pop("updated_at")
    return d


def clean_settings(row):
    if not row:
        return {"rootDir": "", "defaultVoice": "zh-CN-XiaoxiaoNeural", "cps": 4.5,
                "defaultDur": 4, "prefix": "sha_", "aiMark": True}
    d = row_to_dict(row)
    return {
        "rootDir": d.get("root_dir") or "",
        "defaultVoice": d.get("default_voice") or "zh-CN-XiaoxiaoNeural",
        "cps": float(d.get("cps") or 4.5),
        "defaultDur": float(d.get("default_dur") or 4),
        "prefix": d.get("prefix") or "sha_",
        "aiMark": bool(d.get("ai_mark", 1)),
    }


def clean_state(row):
    d = row_to_dict(row) if row else {}
    return _clean_json(d.get("payload"), {}) if d else {}


def read_state(conn, kind):
    row = fetch_one(conn, "SELECT * FROM shadiao_state WHERE kind=?", (kind,))
    return clean_state(row)


def write_state(conn, kind, payload, commit=True):
    if not isinstance(payload, dict):
        raise ApiError("SHADIAO_BAD_PARAMS", "%s 载荷必须为 JSON 对象" % kind)
    text = json.dumps(payload, ensure_ascii=False)
    conn.execute(
        "INSERT INTO shadiao_state (kind, payload, updated_at) VALUES (?,?,?) "
        "ON CONFLICT(kind) DO UPDATE SET payload=?, updated_at=?",
        (kind, text, int(time.time()), text, int(time.time())))
    if commit:
        conn.commit()
    return payload


def get_settings(conn):
    row = fetch_one(conn, "SELECT * FROM shadiao_settings WHERE id=1")
    return clean_settings(row)


def _store_retry(fn, tries=3, base=1.0):
    """SQLite 写锁冲突退避助手（并发写健壮性，手册 M5；与 P1 参考图落库的既有重试同模式）。

    'database is locked' 时按 1s/2s/4s 指数退避重试；其它异常立即上浮；
    3 次仍冲突则如实抛出，绝不含糊返回。
    """
    last = None
    for i in range(tries):
        try:
            return fn()
        except Exception as e:
            last = e
            if "database is locked" not in str(e).lower():
                raise
            if i < tries - 1:
                time.sleep(base * (2 ** i))
    raise last


def _commit(conn):
    """写事务提交统一走退避助手（沙雕全部写端点使用，手册 M5 并发写健壮性）。"""
    return _store_retry(lambda: conn.commit())


def save_settings(conn, b):
    s = get_settings(conn)
    allowed = {"rootDir": "root_dir", "defaultVoice": "default_voice", "cps": "cps",
               "defaultDur": "default_dur", "prefix": "prefix", "aiMark": "ai_mark"}
    fields, params = [], []
    for k, col in allowed.items():
        if k in b:
            v = b[k]
            if k == "aiMark":
                v = 1 if v else 0
            elif k in ("cps", "defaultDur"):
                try:
                    v = float(v)
                except Exception:
                    raise ApiError("SHADIAO_BAD_PARAMS", "%s 必须为数字" % k)
            elif k == "prefix":
                v = str(v)[:32]
            fields.append("%s=?" % col)
            params.append(v)
    if fields:
        params.append(int(time.time()))
        conn.execute("UPDATE shadiao_settings SET " + ",".join(fields) + ", updated_at=? WHERE id=1", params)
        conn.commit()
    return get_settings(conn)


# ---- CSV（设计文档 §3.3 / 手册 §4.3；与前端 rowsToCsv/csvToRows 逐字节对齐） ----
CSV_HEADER = ["镜号", "景别", "画面描述", "角色", "表情动作", "台词", "音效", "BGM", "时长", "转场"]
CSV_SYN = {
    "镜号": "shotNo", "景别": "shot", "画面": "desc", "画面描述": "desc", "角色": "chars",
    "表情": "expressions", "表情动作": "expressions", "台词": "lines", "音效": "sfx",
    "bgm": "bgm", "BGM": "bgm", "时长": "dur", "转场": "effect",
}


def _csv_escape(v):
    s = "" if v is None else str(v)
    if re.search(r'[",\n]', s):
        return '"' + s.replace('"', '""') + '"'
    return s


def rows_to_csv(rows):
    lines = [",".join(CSV_HEADER)]
    for i, r in enumerate(rows or []):
        chars = " ".join(("@" + c) for c in (r.get("chars") or []))
        exprs = " ".join(r.get("expressions") or [])
        sfx = "|".join(r.get("sfx") or [])
        lines.append(",".join([
            str(r.get("shotNo") or i + 1),
            _csv_escape(r.get("shot")),
            _csv_escape(r.get("desc")),
            _csv_escape(chars),
            _csv_escape(exprs),
            _csv_escape(r.get("lines")),
            _csv_escape(sfx),
            _csv_escape(r.get("bgm")),
            str(r.get("dur") or ""),
            _csv_escape(r.get("effect")),
        ]))
    return "\ufeff" + "\n".join(lines)  # UTF-8 BOM


def _parse_csv_line(line):
    out = []
    cur, q = "", False
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == '"':
            if q and i + 1 < len(line) and line[i + 1] == '"':
                cur += '"'
                i += 2
                continue
            q = not q
        elif ch == "," and not q:
            out.append(cur)
            cur = ""
        else:
            cur += ch
        i += 1
    out.append(cur)
    return out


def csv_to_rows(text, default_dur=4.0):
    raw = "" if text is None else str(text)
    lines = [l for l in re.split(r"\r?\n", raw.lstrip("\ufeff")) if l.strip()]
    if not lines:
        return []
    header = [h.strip() for h in _parse_csv_line(lines[0])]
    mp = {}
    for idx, h in enumerate(header):
        k = CSV_SYN.get(h) or CSV_SYN.get(h.lower())
        if k:
            mp[k] = idx
    if not mp:
        return []
    rows = []
    for i, l in enumerate(lines[1:]):
        cells = _parse_csv_line(l)
        def cell(key):
            j = mp.get(key)
            return cells[j] if (j is not None and j < len(cells)) else ""
        chars_raw = cell("chars").replace("@", "").strip()
        rows.append({
            "shotNo": int(float(cell("shotNo"))) if cell("shotNo").strip() else i + 1,
            "shot": cell("shot").strip() or "中景",
            "desc": cell("desc").strip(),
            "chars": [c for c in re.split(r"[\s|,]+", chars_raw) if c] if chars_raw else [],
            "expressions": [c for c in re.split(r"[\s|,]+", cell("expressions").strip()) if c],
            "lines": cell("lines").strip(),
            "sfx": [c.strip() for c in cell("sfx").split("|") if c.strip()],
            "bgm": cell("bgm").strip(),
            "dur": float(cell("dur")) if cell("dur").strip() else default_dur,
            "effect": cell("effect").strip(),
        })
    return rows


# ---- 上传（设计文档 §3.2） ----
def handle_upload(filename, data, category):
    """校验扩展名/大小/非空 → 落盘 outputs/shadiao/<category>/ → 返回 (file_url, ext, sha256)。"""
    if not data:
        raise ApiError("SHADIAO_BAD_FILE", "文件为空")
    if len(data) > MAX_UPLOAD:
        raise ApiError("SHADIAO_FILE_TOO_LARGE", "文件最大 50MB")
    ext = os.path.splitext(filename or "")[1].lower().lstrip(".")
    if ext not in UPLOAD_EXTS:
        raise ApiError("SHADIAO_BAD_FILE", "不支持扩展名 %s（白名单：%s）" % (ext or "?", "/".join(sorted(UPLOAD_EXTS))))
    if category not in CATEGORY_KEYS:
        category = "prop"
    sub = os.path.join(SHADIAO_OUT, category)
    os.makedirs(sub, exist_ok=True)
    name = "shadiao_%s.%s" % (uid()[:8], ext)
    path = os.path.join(sub, name)
    with open(path, "wb") as f:
        f.write(data)
    sha = hashlib.sha256(data).hexdigest()
    return "/file?name=shadiao/%s/%s" % (category, name), ext, sha

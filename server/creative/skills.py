# -*- coding: utf-8 -*-
"""创意工坊·角色技能系统（M2：Skills 体系）。

依据《创意工坊·角色系统与模型下拉_规划》§2 / §5 M2。
  - Skills = 角色可调用的「能力封装」：每个 Skill 含 tools_json（工具名列表）
    + system_extra（追加到角色 system_prompt 的额外能力说明）
  - 内置 Skills 出厂即带（不可删）；用户可在角色卡里勾选 / 自建

范式对齐：与 `creative.roles` / `creative.dictionary` 同构——本文件只提供
`ensure_skill_tables(conn)` + 纯逻辑 CRUD，由 `db.py` 建表阶段调用 ensure/seed，
由 `_creative_extras.py` 的 `register(api)` 挂端点（遵守 routers.py 外观红线）。
"""
import io
import os
import json
import time
import uuid
import zipfile
import logging

from creative import skill_md as SKILL_MD

logger = logging.getLogger("creative.skills")

#: 整包落盘根目录（项目内 data/creative_skills/<skill_id>/）。
#: 三级 dirname：server/creative/skills.py → server/creative → server → 项目根。
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_BUNDLE_ROOT_REL = os.path.join("data", "creative_skills")


#: 内置 Skills（出厂体验，不可删；builtin=1）。system_extra 会拼进角色 system_prompt。
#: scopes 为空列表表示全领域通用；否则仅限对应 scope 的角色可见/可用。
#:
#: skill_id 严格遵循 Agent Skills 开放规范（skills.md 附件）：
#:   仅小写字母 + 数字 + 连字符，且与落盘文件夹名、SKILL.md 的 name 字段三者一致。
#: desc 为「触发式描述」——LLM 据此判断是否调用，须写明使用场景 / 触发条件。
_BUILTIN_SKILLS = [
    {
        "skill_id": "builtin-dict",
        "name": "词库检索",
        "desc": "从标准词库中选取视觉 / 剧情词汇，保持全剧术语一致。当用户需要专业或标准词汇（视觉风格、剧情术语、人物关系等），或要求术语统一、避免自造同义词时使用。",
        "tools_json": ["search_dictionary"],
        "scopes": [],
        "system_extra": (
            "你可以使用「词库检索」能力：当用户需要专业 / 标准词汇（视觉风格、"
            "剧情术语、人物关系等）时，优先从既定词库中选取标准词，避免自造同义词，"
            "保持全剧术语一致。"
        ),
    },
    {
        "skill_id": "builtin-missing",
        "name": "缺词审核",
        "desc": "自查输出是否含未入库的编造词，并替换为标准词或标注待入库。当生成内容后需要审核术语合规性、避免自造同义词或准备提交新词审核时使用。",
        "tools_json": [],
        "scopes": [],
        "system_extra": (
            "你可以使用「缺词审核」能力：生成内容后自查是否使用了不在标准词库中的"
            "编造词汇；若有，替换为标准词，或在词后标注「（待入库）」以便后续审核。"
        ),
    },
    # ---------- 剧本创作领域 ----------
    {
        "skill_id": "builtin-split",
        "name": "场景拆分",
        "desc": "把用户给出的主题拆解为若干具体场景（场景名 + 核心画面 / 冲突 + 期望情绪）。当用户给出一个故事主题或大纲、需要拆成可逐场创作的场景时使用。",
        "tools_json": [],
        "scopes": ["script"],
        "system_extra": (
            "你可以使用「场景拆分」能力：把用户给出的主题拆解为若干具体场景，"
            "每个场景给出「场景名 + 核心画面 / 冲突 + 期望情绪」，便于后续逐场创作。"
        ),
    },
    {
        "skill_id": "builtin-pacing",
        "name": "节奏分析",
        "desc": "评估文本 / 剧本的节奏曲线（起承转合、情绪起伏）并给出优化建议。当用户需要诊断剧情节奏、找出拖沓或突兀处、调整情绪密度时使用。",
        "tools_json": [],
        "scopes": ["script"],
        "system_extra": (
            "你可以使用「节奏分析」能力：评估文本 / 剧本的节奏曲线（起承转合、"
            "情绪起伏、信息密度），指出拖沓或突兀处，并给出具体的结构调整建议。"
        ),
    },
    {
        "skill_id": "builtin-twist",
        "name": "反转建议",
        "desc": "在剧情关键处给出反转设计建议，增强戏剧张力。当用户希望在关键节点加入视角反转 / 身份反转 / 预期落空等戏剧性转折时使用。",
        "tools_json": [],
        "scopes": ["script"],
        "system_extra": (
            "你可以使用「反转建议」能力：在剧情的关键节点给出反转设计建议"
            "（视角反转 / 身份反转 / 预期落空），增强戏剧张力，但需符合人物动机。"
        ),
    },
    # ---------- 画面企划领域 ----------
    {
        "skill_id": "image-prompt-gen",
        "name": "提示词组装",
        "desc": "把画面描述 / 构图需求转换成可直接用于文生图 / 图生图的英文提示词（正向 + 反向）。当用户需要为画面生成生图提示词，或要结构化描述画质 / 镜头 / 光影 / 人物 / 穿搭 / 场景时使用。",
        "tools_json": [],
        "scopes": ["image"],
        "system_extra": (
            "你可以使用「提示词组装」能力：把用户的画面描述 / 构图需求转换成"
            "可直接用于文生图 / 图生图的英文提示词，包含正向描述、反向词、"
            "画质/镜头/光影/人物/穿搭/场景等结构化要素。"
        ),
    },
    {
        "skill_id": "image-shot-lang",
        "name": "镜头语言",
        "desc": "为画面设计景别、机位、运镜与构图，强化叙事感。当用户需要规划镜头（特写 / 近景 / 中景 / 全景、高 / 低角度、推拉摇移跟）或构图（三分 / 中心 / 框架 / 引导线）时使用。",
        "tools_json": [],
        "scopes": ["image"],
        "system_extra": (
            "你可以使用「镜头语言」能力：为画面设计景别（特写 / 近景 / 中景 / 全景）、"
            "机位（高角度 / 低角度 / 平视 / 过肩）、运镜（推 / 拉 / 摇 / 移 / 跟）"
            "与构图（三分 / 中心 / 框架 / 引导线），让画面更有叙事张力。"
        ),
    },
    {
        "skill_id": "image-style-ref",
        "name": "风格参考解析",
        "desc": "根据参考图或风格关键词拆解可用视觉风格要素。当用户给出参考图链接或风格关键词、需要提炼色调 / 质感 / 光线 / 渲染方式等可落地提示词片段时使用。",
        "tools_json": [],
        "scopes": ["image"],
        "system_extra": (
            "你可以使用「风格参考解析」能力：根据用户给出的参考图链接或风格关键词，"
            "拆解出可用的视觉风格要素（色调、质感、光线、渲染方式、参考作品气质），"
            "并给出可落地的提示词片段。"
        ),
    },
    {
        "skill_id": "image-lighting",
        "name": "光影氛围",
        "desc": "设计光线、时段、色调与环境氛围，统一画面情绪。当用户需要确定主光源方向、时段（黄金时刻 / 蓝调 / 夜景 / 室内）、色调倾向或氛围（柔和 / 戏剧 / 霓虹 / 自然光）时使用。",
        "tools_json": [],
        "scopes": ["image"],
        "system_extra": (
            "你可以使用「光影氛围」能力：为画面设计主光源方向、时段（黄金时刻 / 蓝调 / "
            "夜景 / 室内）、色调倾向、环境光与氛围（柔和 / 戏剧 / 霓虹 / 自然光），"
            "确保画面情绪与剧本一致。"
        ),
    },
    {
        "skill_id": "image-pose-frame",
        "name": "构图姿势",
        "desc": "规划人物在画面中的姿势、取景范围与 body language。当用户需要安排人物姿势、取景（全身 / 半身 / 头像）、身体朝向、手势与表情以避免僵硬摆拍时使用。",
        "tools_json": [],
        "scopes": ["image"],
        "system_extra": (
            "你可以使用「构图姿势」能力：规划人物在画面中的姿势、取景范围"
            "（全身 / 半身 / 头像）、身体朝向、手势与表情，避免僵硬摆拍，"
            "强调肩 / 腰 / 臀等线条的自然呈现。"
        ),
    },
    {
        "skill_id": "image-costume-look",
        "name": "角色造型",
        "desc": "根据角色设定给出服装、发型、妆容、配饰的造型方案。当用户需要为角色设计穿搭、发型（长度 / 卷度 / 挑染）、妆容或配饰，且要避免幼态 / 学生感等偏差时使用。",
        "tools_json": [],
        "scopes": ["image"],
        "system_extra": (
            "你可以使用「角色造型」能力：根据角色设定（年龄、气质、身份）给出"
            "服装、发型（长度 / 卷度 / 挑染区域）、妆容、配饰的造型方案，"
            "避免学生感 / 幼态感等不符合设定的偏差。"
        ),
    },
]

#: 旧版内置技能 ID（cs_ 前缀 + 下划线，不符合 Agent Skills 命名规范）。
#: migrate_builtin_skill_ids 会把它们重命名为标准连字符形式；列出用于幂等迁移。
_OLD_BUILTIN_SKILL_IDS = [
    "cs_builtin_dict",
    "cs_builtin_missing",
    "cs_builtin_split",
    "cs_builtin_pacing",
    "cs_builtin_twist",
    "cs_image_prompt_gen",
    "cs_image_shot_lang",
    "cs_image_style_ref",
    "cs_image_lighting",
    "cs_image_pose_frame",
    "cs_image_costume_look",
]


def _builtin_skill_md_path(skill_id):
    """内置技能 SKILL.md 落盘路径：data/creative_skills/<skill_id>/SKILL.md。"""
    return os.path.join(_REPO_ROOT, _BUNDLE_ROOT_REL, skill_id, "SKILL.md")


def _ensure_builtin_skill_md():
    """首次启动时把内置技能落盘为标准的 data/creative_skills/<id>/SKILL.md。

    文件即「真相源」：已存在则跳过（不覆盖用户/运维对文件的修改）。
    返回本次生成文件数。
    """
    made = 0
    for s in _BUILTIN_SKILLS:
        sid = s["skill_id"]
        path = _builtin_skill_md_path(sid)
        if os.path.isfile(path):
            continue
        parent = os.path.dirname(path)
        os.makedirs(parent, exist_ok=True)
        md = SKILL_MD.render_skill_md(
            name=SKILL_MD.skill_id_to_name(sid),
            description=s.get("desc") or "",
            body=s.get("system_extra") or "",
            license="Proprietary",
            version="1.0.0",
            author="manju-agent",
            scopes=_safe_scopes(s),
            display_name=s.get("name") or "",
        )
        try:
            with io.open(path, "w", encoding="utf-8") as f:
                f.write(md)
            made += 1
        except Exception:
            logger.exception("[creative] 写内置技能 SKILL.md 失败: %s", sid)
    return made


def _builtin_skill_from_file(skill_id):
    """从落盘 SKILL.md 解析内置技能元数据；文件缺失返回 None（调用方回退硬编码）。"""
    path = _builtin_skill_md_path(skill_id)
    if not os.path.isfile(path):
        return None
    try:
        with io.open(path, "r", encoding="utf-8") as f:
            md = f.read()
    except Exception:
        logger.exception("[creative] 读内置技能 SKILL.md 失败: %s", skill_id)
        return None
    p = SKILL_MD.parse_skill_md(md)
    name = p.get("display_name") or ""
    if not name:
        for s in _BUILTIN_SKILLS:
            if s["skill_id"] == skill_id:
                name = s.get("name") or skill_id
                break
    return {
        "name": name,
        "desc": p.get("description") or "",
        "scopes": p.get("scopes") or [],
        "system_extra": p.get("body") or "",
    }


def ensure_skill_tables(conn):
    """建 creative_skills 表（幂等，对既有库无创）。"""
    conn.execute(
        """CREATE TABLE IF NOT EXISTS creative_skills (
             skill_id     TEXT PRIMARY KEY,
             name         TEXT NOT NULL,
             desc         TEXT,
             tools_json   TEXT NOT NULL DEFAULT '[]',
             system_extra TEXT,
             scopes_json  TEXT NOT NULL DEFAULT '[]',
             builtin      INTEGER DEFAULT 1,
             created_at   INTEGER,
             bundle_path  TEXT
           )"""
    )
    # 兼容已存在的老表：补 scopes_json / bundle_path 列
    for col in ("scopes_json", "bundle_path"):
        try:
            conn.execute("ALTER TABLE creative_skills ADD COLUMN %s TEXT" % col)
        except Exception:
            pass


def _safe_scopes(s):
    """从技能定义取 scopes 列表。"""
    scopes = s.get("scopes") if isinstance(s.get("scopes"), (list, tuple)) else []
    return [str(x).strip() for x in scopes if str(x).strip()]


def migrate_builtin_skill_ids(conn):
    """把旧版内置技能 ID（cs_ 前缀 + 下划线）重命名为标准 Agent Skills 标识
    （小写字母 + 连字符，与 SKILL.md 的 name、落盘文件夹名三者一致）。

    幂等：仅当旧 ID 行仍存在时执行；同时更新 creative_roles.skills_json 数组里
    对旧 ID 的引用，并把落盘旧目录 data/creative_skills/<old> 改名为
    <old>.to-delete（废弃标记），交给 seed 重新生成标准 SKILL.md。
    返回重命名的内置技能数量。
    """
    changed = 0
    for old in _OLD_BUILTIN_SKILL_IDS:
        new = SKILL_MD.skill_id_to_name(old)
        if old == new:
            continue
        row = conn.execute(
            "SELECT 1 FROM creative_skills WHERE skill_id=?", (old,)
        ).fetchone()
        if not row:
            continue
        # 重命名 DB 主键（无外键约束，仅角色 skills_json 文本数组引用旧 ID）
        conn.execute(
            "UPDATE creative_skills SET skill_id=? WHERE skill_id=?", (new, old)
        )
        changed += 1
        # 同步更新所有角色绑定的 skills_json 数组
        try:
            rrows = conn.execute(
                "SELECT role_id, skills_json FROM creative_roles "
                "WHERE skills_json LIKE ?",
                ("%" + old + "%",),
            ).fetchall()
            for r in rrows:
                try:
                    arr = json.loads(r["skills_json"]) if r["skills_json"] else []
                except Exception:
                    arr = []
                if old in arr:
                    arr = [new if x == old else x for x in arr]
                    conn.execute(
                        "UPDATE creative_roles SET skills_json=? WHERE role_id=?",
                        (json.dumps(arr, ensure_ascii=False), r["role_id"]),
                    )
        except Exception:
            logger.exception("[creative] 迁移角色技能绑定失败: %s", old)
        # 落盘旧目录改名废弃，待 seed 重新生成标准 SKILL.md
        old_dir = os.path.join(_REPO_ROOT, _BUNDLE_ROOT_REL, old)
        if os.path.isdir(old_dir):
            try:
                os.rename(old_dir, old_dir + ".to-delete")
            except Exception:
                logger.exception("[creative] 重命名旧技能目录失败: %s", old)
    if changed:
        conn.commit()
    return changed


def seed_builtin_skills(conn):
    """把内置 Skills 灌入 creative_skills（幂等：按 skill_id 判重；已存在则更新 scopes）。

    内容来源：优先读 data/creative_skills/<id>/SKILL.md（文件即真相源），
    文件缺失时回退内置硬编码 dict。首次启动由 _ensure_builtin_skill_md 生成文件。
    返回 {seeded:n, updated:n}。
    """
    # 旧版 cs_ 前缀 ID → 标准连字符 ID 的一键迁移（幂等，仅首次存在旧行时执行）
    try:
        migrated = migrate_builtin_skill_ids(conn)
        if migrated:
            logger.info("[creative] 内置技能 ID 迁移完成: %d 个", migrated)
    except Exception:
        logger.exception("[creative] 内置技能 ID 迁移失败（non-fatal）")
    _ensure_builtin_skill_md()
    now = int(time.time())
    seeded = 0
    updated = 0
    for s in _BUILTIN_SKILLS:
        sid = s["skill_id"]
        # 优先文件，回退硬编码
        src = _builtin_skill_from_file(sid) or {
            "name": s.get("name") or sid,
            "desc": s.get("desc") or "",
            "scopes": _safe_scopes(s),
            "system_extra": s.get("system_extra") or "",
        }
        row = conn.execute(
            "SELECT 1 FROM creative_skills WHERE skill_id=?", (sid,)
        ).fetchone()
        scopes_json = json.dumps(src["scopes"], ensure_ascii=False)
        if not row:
            conn.execute(
                """INSERT INTO creative_skills
                   (skill_id, name, desc, tools_json, system_extra, scopes_json, builtin, created_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (
                    sid, src["name"], src["desc"] or "",
                    json.dumps(s.get("tools_json") or [], ensure_ascii=False),
                    src["system_extra"] or "",
                    scopes_json,
                    1, now,
                ),
            )
            seeded += 1
        else:
            # 内置技能发生变更时（如 SKILL.md 改了 scopes/desc）同步更新
            conn.execute(
                "UPDATE creative_skills SET name=?, desc=?, system_extra=?, scopes_json=? WHERE skill_id=?",
                (src["name"], src["desc"] or "", src["system_extra"] or "", scopes_json, sid),
            )
            if conn.total_changes > 0:
                updated += 1
    if seeded or updated:
        conn.commit()
    return {"seeded": seeded, "updated": updated}


def _row_to_dict(row):
    if not row:
        return None
    d = dict(row)
    for k in ("tools_json", "scopes_json"):
        try:
            d[k] = json.loads(d[k]) if d.get(k) else []
        except Exception:
            d[k] = []
    # 前端按 scopes 数组做领域过滤
    d["scopes"] = d.get("scopes_json") or []
    d["bundle_path"] = d.get("bundle_path") or None
    return d


def list_skills(conn):
    """返回全部技能（内置在前）。"""
    rows = conn.execute(
        "SELECT * FROM creative_skills ORDER BY builtin DESC, created_at ASC"
    ).fetchall()
    return [_row_to_dict(r) for r in rows]


def get_skill(conn, skill_id):
    row = conn.execute(
        "SELECT * FROM creative_skills WHERE skill_id=?", (skill_id,)
    ).fetchone()
    return _row_to_dict(row)


def create_skill(conn, data, skill_id=None, bundle_path=None):
    """新建用户技能。data: {name, desc?, tools?, scopes?, system_extra?}。name 必填且不重复。

    skill_id / bundle_path 可选：导入标准 SKILL.md 包时由调用方预生成并透传，
    使落盘目录与 DB 记录一致。
    """
    name = (data.get("name") or "").strip()
    if not name:
        raise ValueError("name")
    dup = conn.execute("SELECT 1 FROM creative_skills WHERE name=?", (name,)).fetchone()
    if dup:
        raise ValueError("name_dup")
    now = int(time.time())
    if not skill_id:
        skill_id = "cs_" + uuid.uuid4().hex[:16]
    tools = data.get("tools") or []
    if not isinstance(tools, (list, tuple)):
        tools = [tools]
    scopes = data.get("scopes") if isinstance(data.get("scopes"), (list, tuple)) else []
    scopes = [str(x).strip() for x in scopes if str(x).strip()]
    if bundle_path is None:
        bundle_path = (data.get("bundle_path") or None)
    conn.execute(
        """INSERT INTO creative_skills
           (skill_id, name, desc, tools_json, system_extra, scopes_json, builtin, created_at, bundle_path)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (
            skill_id, name, (data.get("desc") or "").strip(),
            json.dumps([str(t).strip() for t in tools if str(t).strip()], ensure_ascii=False),
            (data.get("system_extra") or "").strip(),
            json.dumps(scopes, ensure_ascii=False),
            0, now, bundle_path,
        ),
    )
    conn.commit()
    return get_skill(conn, skill_id)


def read_bundle_resource(bundle_path, rel_path):
    """按 bundle 相对路径（如 data/creative_skills/cs_xxx）直接读包内文件，返回绝对路径或 None。

    与 read_skill_resource 不同：本函数不经过 DB，仅基于落盘目录，便于导入时
    先解析 SKILL.md 再建记录。路径穿越保护。
    """
    if not bundle_path or not rel_path:
        return None
    base = os.path.normpath(os.path.join(_REPO_ROOT, bundle_path))
    allowed = os.path.normpath(os.path.join(_REPO_ROOT, _BUNDLE_ROOT_REL))
    if base != allowed and not base.startswith(allowed + os.sep):
        logger.warning("[creative] 拒绝读取非技能落盘目录: %s", bundle_path)
        return None
    target = os.path.normpath(os.path.join(base, rel_path))
    if target != base and not target.startswith(base + os.sep):
        logger.warning("[creative] 拒绝读取越界资源: %s / %s", bundle_path, rel_path)
        return None
    if not os.path.isfile(target):
        return None
    return target


def export_skill_bundle_zip(conn, skill_id):
    """把技能打包为 .zip（标准 Agent Skills 分发格式）返回内存字节；无内容返回 None。

    - bundle_path 目录存在：整目录（SKILL.md + references/scripts/assets/templates）打包。
    - 内置技能（bundle_path 为空但 data/creative_skills/<id>/ 存在）：打包该目录。
    - 两者皆无：从 DB 记录重建标准 SKILL.md 后打包（保证任何技能都能导出分发）。
    """
    s = get_skill(conn, skill_id)
    if not s:
        return None
    buf = io.BytesIO()
    base = None
    bp = s.get("bundle_path")
    if bp:
        cand = os.path.normpath(os.path.join(_REPO_ROOT, bp))
        if os.path.isdir(cand):
            base = cand
    if not base:
        cand = os.path.normpath(os.path.join(_REPO_ROOT, _BUNDLE_ROOT_REL, skill_id))
        if os.path.isdir(cand):
            base = cand
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        if base:
            for root, _dirs, files in os.walk(base):
                for fn in files:
                    full = os.path.join(root, fn)
                    rel = os.path.relpath(full, base).replace(os.sep, "/")
                    zf.write(full, rel)
        else:
            scopes = s.get("scopes") or []
            md = SKILL_MD.render_skill_md(
                name=SKILL_MD.skill_id_to_name(skill_id),
                description=s.get("desc") or "",
                body=s.get("system_extra") or "",
                license="Proprietary",
                version="1.0.0",
                author="manju-agent",
                scopes=scopes,
                display_name=s.get("name") or "",
            )
            zf.writestr("SKILL.md", md)
    return buf.getvalue()


def save_skill_bundle(skill_id, raw, filename):
    """把整个技能包落盘到 data/creative_skills/<skill_id>/。

    - raw 为技能包原始字节（.zip 解压全部条目；其它扩展名整文件写入）。
    - 防 zip slip：跳过任何解析后跳出 base 目录的条目。
    - 返回相对项目根的路径字符串（如 data/creative_skills/cs_xxx），无内容返回 None。
    """
    if not raw:
        return None
    base = os.path.join(_REPO_ROOT, _BUNDLE_ROOT_REL, skill_id)
    base_norm = os.path.normpath(base)
    os.makedirs(base, exist_ok=True)
    lower = (filename or "").lower()
    if lower.endswith(".zip") or lower.endswith(".skill"):
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                dest = os.path.normpath(os.path.join(base, info.filename))
                # 防路径穿越：必须落在 base 目录内
                if dest != base_norm and not dest.startswith(base_norm + os.sep):
                    logger.warning("[creative] skill bundle 跳过越界条目: %s", info.filename)
                    continue
                parent = os.path.dirname(dest)
                if parent:
                    os.makedirs(parent, exist_ok=True)
                with zf.open(info) as src, open(dest, "wb") as out:
                    out.write(src.read())
    else:
        fname = os.path.basename(filename or "SKILL.md")
        if not fname:
            fname = "SKILL.md"
        dest = os.path.join(base, fname)
        with open(dest, "wb") as f:
            f.write(raw)
    return os.path.join(_BUNDLE_ROOT_REL, skill_id)


def delete_skill(conn, skill_id):
    """删除用户技能（内置不可删，返回 0）。返回删除计数。同时清理落盘 bundle 目录。"""
    s = get_skill(conn, skill_id)
    if not s or s.get("builtin"):
        return 0
    bp = s.get("bundle_path")
    if bp:
        _remove_bundle_dir(bp)
    conn.execute("DELETE FROM creative_skills WHERE skill_id=?", (skill_id,))
    conn.commit()
    return 1


def _remove_bundle_dir(bundle_path):
    """安全删除落盘目录：仅当路径落在 data/creative_skills/ 内才删。"""
    if not bundle_path:
        return
    target = os.path.normpath(os.path.join(_REPO_ROOT, bundle_path))
    allowed = os.path.normpath(os.path.join(_REPO_ROOT, _BUNDLE_ROOT_REL))
    if target != allowed and not target.startswith(allowed + os.sep):
        logger.warning("[creative] 拒绝删除非技能落盘目录: %s", bundle_path)
        return
    import shutil
    try:
        if os.path.isdir(target):
            shutil.rmtree(target, ignore_errors=True)
    except Exception:
        logger.exception("[creative] 删除技能 bundle 目录失败: %s", bundle_path)


def list_skill_resources(conn, skill_id):
    """列出技能落盘包内文件（相对路径）。无 bundle 返回 []。"""
    s = get_skill(conn, skill_id)
    bp = s.get("bundle_path") if s else None
    if not bp:
        return []
    base = os.path.normpath(os.path.join(_REPO_ROOT, bp))
    if not os.path.isdir(base):
        return []
    out = []
    for root, _dirs, files in os.walk(base):
        for fn in files:
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, base).replace(os.sep, "/")
            out.append(rel)
    out.sort()
    return out


def read_skill_resource(conn, skill_id, rel_path):
    """按需读取 bundle 内某个资源文件（references/scripts/assets/templates 等）。

    返回文件绝对路径（调用方自行读），或 None（不存在/越界）。路径穿越保护。
    """
    if not rel_path:
        return None
    s = get_skill(conn, skill_id)
    bp = s.get("bundle_path") if s else None
    if not bp:
        return None
    base = os.path.normpath(os.path.join(_REPO_ROOT, bp))
    target = os.path.normpath(os.path.join(base, rel_path))
    if target != base and not target.startswith(base + os.sep):
        logger.warning("[creative] 拒绝读取越界资源: %s / %s", skill_id, rel_path)
        return None
    if not os.path.isfile(target):
        return None
    return target


def skills_system_extra(conn, skill_ids):
    """把角色选中的 skill_id 列表，拼成追加到 system_prompt 的「技能说明」段。

    严格对齐 Agent Skills 规范（skills.md 附件）：
      - description 是「LLM 判断是否调用该技能的关键依据」，故在段首给出
        **技能清单（能力名 + 触发式描述）**，让模型按描述决定何时启用某项能力；
      - 其后是各技能的**执行说明**（system_extra 正文），供模型运行时遵循。

    返回字符串（空字符串表示没选任何 skill 或查不到）。
    """
    if not skill_ids:
        return ""
    manifest = []   # 能力名 + 触发式描述（让 LLM 判断是否调用）
    bodies = []      # 技能执行说明（system_extra 正文）
    for sid in skill_ids:
        s = get_skill(conn, sid)
        if not s:
            continue
        name = s.get("name") or sid
        desc = (s.get("desc") or "").strip()
        extra = (s.get("system_extra") or "").strip()
        if desc:
            manifest.append("- **%s**（%s）：%s" % (name, sid, desc))
        if extra:
            bodies.append("- %s：%s" % (name, extra))
    if not manifest and not bodies:
        return ""
    parts = []
    if manifest:
        parts.append(
            "# 可用技能（以下能力已就绪，请依据各自「触发条件」判断是否调用，"
            "并在用户需求匹配时主动应用）\n" + "\n".join(manifest)
        )
    if bodies:
        parts.append("# 技能执行说明\n" + "\n".join(bodies))
    return "\n".join(parts)


def validate_skill_ids(conn, skill_ids):
    """校验 skill_id 列表全部存在。返回 (ok, missing_list)。"""
    if not skill_ids:
        return True, []
    missing = [sid for sid in skill_ids if not get_skill(conn, sid)]
    return (len(missing) == 0), missing


def ensure_builtin_role_bindings(conn):
    """对内置角色补齐默认技能绑定：新增技能自动追加，用户已勾选的不删除。"""
    for rid, sids in _ROLE_SKILLS.items():
        r = conn.execute('SELECT skills_json FROM creative_roles WHERE role_id=?', (rid,)).fetchone()
        if not r:
            continue
        try:
            current = json.loads(r['skills_json']) if r['skills_json'] else []
        except Exception:
            current = []
        if not isinstance(current, list):
            current = []
        new_ids = list(dict.fromkeys(list(current) + list(sids)))
        if new_ids != current:
            conn.execute(
                'UPDATE creative_roles SET skills_json=? WHERE role_id=?',
                (json.dumps(new_ids, ensure_ascii=False), rid),
            )
    conn.commit()


#: 内置角色默认技能绑定（ensure_builtin_role_bindings 会把缺失项自动补齐）
_ROLE_SKILLS = {
    "cr_builtin_painter": [
        "builtin-dict",
        "builtin-missing",
        "image-prompt-gen",
        "image-shot-lang",
        "image-style-ref",
        "image-lighting",
        "image-pose-frame",
        "image-costume-look",
    ],
    "cr_builtin_writer": [
        "builtin-split",
        "builtin-pacing",
        "builtin-twist",
        "builtin-dict",
        "builtin-missing",
    ],
}

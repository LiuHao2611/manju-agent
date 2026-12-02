# -*- coding: utf-8 -*-
"""创意工坊·标准 Agent Skills 文件（SKILL.md）解析与渲染。

依据 Anthropic Agent Skills 开放规范（与 `server/creative/skills.py` 协作）：
  - 一个 Skill = 自包含文件夹，根目录 SKILL.md 为唯一必需入口文件
  - SKILL.md = YAML Frontmatter（name/description 必填 + license/metadata 等可选）
    + Markdown 正文（供 LLM 运行时加载的指令区，本项目对应 system_extra）
  - 可打包为 .zip / .skill（本质 ZIP）分发，导入后按需加载

本模块不依赖第三方 YAML 库，自带轻量 frontmatter 解析器，仅支持本项目用到的
字段形态（标量 + 行内列表），避免引入 pyyaml 依赖不确定性。

字段约定（本项目扩展，兼容规范「允许额外字段」）：
  name         必填，规范 ASCII 标识（小写字母/数字/连字符），如 image-prompt-gen
  description  必填，触发描述（中文亦可，1-1024 字符）
  license      可选，如 MIT / Proprietary
  version      可选，语义版本
  scopes       可选，自定义列表，承载本项目「领域隔离」（script/image/...）
  display_name 可选，UI 展示名（中文），DB name 列用它以保持前端/测试兼容
正文          对应本项目的 system_extra（拼进角色 system_prompt 的能力说明）
"""
import re
import logging

logger = logging.getLogger("creative.skill_md")

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", re.S)
_KEY_RE = re.compile(r"^([A-Za-z_][\w-]*):\s*(.*)$")


def parse_skill_md(text):
    """解析 SKILL.md 文本 → dict。

    返回 {name, description, license, version, author, scopes, display_name, body}。
    无 frontmatter 时：整篇作为 body，其余字段为空。
    """
    text = text or ""
    data = {
        "name": "",
        "description": "",
        "license": "",
        "version": "",
        "author": "",
        "scopes": [],
        "display_name": "",
        "body": "",
    }
    m = _FRONTMATTER_RE.match(text)
    if not m:
        data["body"] = text.strip()
        return data
    fm = m.group(1)
    data["body"] = m.group(2).strip()
    lines = fm.split("\n")
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        km = _KEY_RE.match(line)
        if not km:
            i += 1
            continue
        key = km.group(1)
        val = km.group(2).strip()
        if val == "":
            # 块级值：下一行缩进即为子字段（如 metadata: 下的 author/version）
            if key == "metadata":
                meta = {}
                j = i + 1
                while j < n:
                    nxt = lines[j]
                    if not nxt.strip():
                        j += 1
                        continue
                    # 仅当该行以空白起始（缩进）才视为 metadata 子字段
                    if nxt[0] in (" ", "\t"):
                        skm = _KEY_RE.match(nxt.strip())
                        if skm:
                            meta[skm.group(1)] = _strip_quotes(skm.group(2).strip())
                        j += 1
                    else:
                        break
                data["metadata"] = meta
                if meta.get("version"):
                    data["version"] = meta["version"]
                if meta.get("author"):
                    data["author"] = meta["author"]
                i = j
                continue
            # 其它块级值本项目暂不需要，跳过
            i += 1
            continue
        if val.startswith("[") and val.endswith("]"):
            inner = val[1:-1].strip()
            data[key] = (
                [x.strip().strip('"').strip("'") for x in inner.split(",") if x.strip()]
                if inner else []
            )
        else:
            data[key] = _strip_quotes(val)
        i += 1
    # 列表字段归一化
    if not isinstance(data.get("scopes"), list):
        data["scopes"] = []
    return data


def _strip_quotes(v):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
        v = v[1:-1]
        v = v.replace('\\"', '"').replace("\\'", "'")
    return v


def render_skill_md(name, description, body, license="", version="", author="",
                     scopes=None, display_name=""):
    """渲染标准 SKILL.md 文本（Agent Skills 开放规范）。

    结构（严格对齐 skills.md 附件）：
      ---
      name: <技能ID，仅小写字母+数字+连字符>   # 必填
      description: "<触发式描述>"                # 必填，LLM 判断是否调用的依据
      license: <可选>
      metadata:                                 # 可选，元数据块
        author: <可选>
        version: <可选，语义版本>
      scopes: [<本项目领域隔离扩展字段>]
      display_name: "<本项目中文展示名扩展字段>"
      ---

    name 必须已是规范 ASCII 标识（无空格/无引号风险）；description/display_name
    可能含冒号/引号，统一加双引号包裹并转义内部双引号。
    """
    scopes = scopes or []
    lines = ["---"]
    lines.append("name: %s" % name)
    lines.append('description: "%s"' % (description or "").replace('"', '\\"'))
    if license:
        lines.append("license: %s" % license)
    if author or version:
        lines.append("metadata:")
        if author:
            lines.append('  author: "%s"' % str(author).replace('"', '\\"'))
        if version:
            lines.append("  version: %s" % version)
    if scopes:
        lines.append("scopes: [%s]" % ", ".join(str(s).strip() for s in scopes))
    if display_name:
        lines.append('display_name: "%s"' % str(display_name).replace('"', '\\"'))
    lines.append("---")
    lines.append("")
    lines.append(body or "")
    return "\n".join(lines)


def skill_id_to_name(skill_id):
    """把内部 skill_id（如 cs_image_prompt_gen）映射为规范 ASCII 标识（image-prompt-gen）。

    规则：去掉 cs_ 前缀，下划线转连字符，小写化。不符合规范字符剔除。
    """
    sid = (skill_id or "").lower()
    if sid.startswith("cs_"):
        sid = sid[3:]
    sid = re.sub(r"[^a-z0-9-]", "-", sid)
    sid = re.sub(r"-{2,}", "-", sid).strip("-")
    return sid or skill_id

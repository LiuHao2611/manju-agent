// 创意工坊·技能导入解析器（参考 WorkBuddy「上传技能」标准做法）
// 支持三种来源：
//   ① SKILL.md（YAML frontmatter + Markdown 指令正文，标准 Skill 定义格式）
//   ② .skill.json / .json（JSON 格式技能包，兼容多种字段命名）
//   ③ .zip 技能包（含 SKILL.md 文件夹，自动解压定位 SKILL.md）
// 以及「粘贴全文」文本导入（自动识别 md / json）。
//
// 输出统一的草稿对象：{ name, desc, systemExtra, tools, scopes, meta, warnings }
// 零硬依赖：jszip 仅在解析 .zip 时按需动态加载。
//
// 参考资料（2026-09）：
//   - WorkBuddy 官方文档「技能 / 安装技能」：添加技能 → 上传技能 → 自动配置
//   - SKILL.md Format Spec（anthropics/skills）：name=kebab-case(≤64)、
//     description(≤1024, 禁尖括号)、license / allowed-tools / metadata / compatibility

// ---- YAML frontmatter 极简解析（覆盖扁平字段、列表块、- 项、metadata 扁平嵌套）----
function _stripVal(v) {
  if (v == null) return ''
  let s = String(v).trim()
  if ((s.startsWith('"') && s.endsWith('"')) || (s.startsWith("'") && s.endsWith("'"))) {
    s = s.slice(1, -1)
  }
  if (s === 'true') return true
  if (s === 'false') return false
  if (/^-?\d+(\.\d+)?$/.test(s)) return Number(s)
  return s
}

function _miniYaml(text) {
  const out = {}
  const lines = String(text || '').split('\n')
  let curKey = null
  let curList = null
  let subKey = null
  let subObj = null
  let subList = null
  for (const line of lines) {
    if (!line.trim()) continue
    const indent = (line.match(/^(\s*)/) || [, ''])[1].length
    const kv = line.match(/^(\s*)([\w.-]+):\s*(.*)$/)
    const isListItem = /^\s*-\s+/.test(line)
    if (kv && !isListItem) {
      const k = kv[2]
      const v = kv[3]
      if (indent === 0) {
        curKey = k
        subKey = null
        subObj = null
        subList = null
        if (v === '') {
          curList = []
          out[k] = curList
        } else {
          curList = null
          out[k] = _stripVal(v)
        }
      } else {
        // 缩进块：作为 metadata 类的嵌套扁平对象
        subKey = k
        subList = null
        subObj = subObj || {}
        if (v === '') {
          subObj[k] = {}
        } else {
          subObj[k] = _stripVal(v)
        }
        if (subObj && Object.keys(out).length && out[curKey] === subObj) {
          // 已挂在 curKey 上
        } else if (curKey) {
          out[curKey] = subObj
        }
      }
    } else if (isListItem) {
      const item = line.match(/^\s*-\s+(.*)$/)[1]
      if (indent === 0) {
        // 顶层列表
        curList = curList || []
        out[curKey] = curList
        curList.push(_stripVal(item))
      } else if (subObj && subKey) {
        // metadata 内的列表
        if (!Array.isArray(subObj[subKey])) subObj[subKey] = []
        subObj[subKey].push(_stripVal(item))
      }
    }
  }
  return out
}

function _asArr(x) {
  if (x == null) return []
  if (Array.isArray(x)) return x.map((v) => String(v).trim()).filter(Boolean)
  if (typeof x === 'string') {
    const s = x.trim()
    if (!s) return []
    // 支持 "a, b, c" 或 "a b c" 或 "a\n- b" 形态，统一按逗号/空白拆分
    return s.split(/[,\n]/).map((y) => y.trim()).filter(Boolean).flatMap((y) => y.split(/\s+/).filter(Boolean))
  }
  return []
}

// 仅保留本库认知的领域：image / script；其余视为通用（空）
function _normScopes(x) {
  const arr = _asArr(x)
  const known = ['image', 'script']
  const out = []
  for (const s of arr) {
    const sl = String(s).toLowerCase()
    if (known.includes(sl)) out.push(sl)
  }
  return [...new Set(out)]
}

function _fromJson(j) {
  const name = j.name || (j.skill && j.skill.name) || j.title || ''
  const desc = j.description || j.desc || j.summary || ''
  const systemExtra =
    j.instructions || j.system_prompt || j.body || j.content || j.system_extra || j.prompt || ''
  const tools = _asArr(j.tools) || _asArr(j.allowed_tools) || _asArr(j['allowed-tools'])
  const scopes = _normScopes(j.scopes || j.scope)
  const meta = {
    author: j.author || (j.metadata && j.metadata.author) || '',
    version: j.version || (j.metadata && j.metadata.version) || '',
    license: j.license || (j.metadata && j.metadata.license) || '',
    tags: _asArr(j.tags) || _asArr(j.metadata && j.metadata.tags),
  }
  return { name: String(name), desc: String(desc), systemExtra: String(systemExtra), tools, scopes, meta }
}

function _fromSkillMd(text, filename) {
  const raw = String(text || '').replace(/\r\n/g, '\n')
  const m = raw.match(/^---\s*\n([\s\S]*?)\n---\s*(?:\n([\s\S]*))?$/)
  let fm = {}
  let body = ''
  if (m) {
    fm = _miniYaml(m[1])
    body = (m[2] || '').trim()
  } else {
    // 无 frontmatter：把全文当作指令正文，name 从首个 # 标题或文件名推断
    body = raw.trim()
    const h = raw.match(/^#\s+(.+)$/m)
    fm = h ? { name: h[1].trim() } : {}
    if (!fm.name && filename) fm.name = String(filename).replace(/\.(md|markdown|txt)$/i, '')
  }
  const name = (fm.name != null ? fm.name : '') || (fm.Name != null ? fm.Name : '')
  const desc = fm.description != null ? fm.description : (fm.desc != null ? fm.desc : '')
  const systemExtra = body
  const tools = _asArr(fm['allowed-tools']) || _asArr(fm.tools) || _asArr(fm.allowed_tools)
  const scopes = _normScopes(fm.scopes || fm.scope)
  const meta = {
    author: (fm.metadata && fm.metadata.author) || fm.author || '',
    version: (fm.metadata && fm.metadata.version) || fm.version || '',
    license: (fm.metadata && fm.metadata.license) || fm.license || '',
    tags: _asArr(fm.tags) || _asArr(fm.metadata && fm.metadata.tags),
  }
  return { name: String(name), desc: String(desc), systemExtra: String(systemExtra), tools, scopes, meta }
}

export function parseSkillText(text, filename) {
  const t = String(text || '').trim()
  let warnings = []
  if (t.startsWith('{') || t.startsWith('[')) {
    let j
    try {
      j = JSON.parse(t)
    } catch (e) {
      throw new Error('JSON 解析失败：' + e.message)
    }
    const d = _fromJson(j)
    if (Array.isArray(j)) warnings.push('检测到 JSON 数组，已尝试取首项解析')
    return { ...d, warnings }
  }
  return { ..._fromSkillMd(text, filename), warnings }
}

// zip 内条目路径归一化：Windows 压缩工具可能用 `\` 作分隔符（标准是 `/`）。
function _normZipPath(p) {
  return String(p || '').replace(/\\/g, '/').replace(/^\.\//, '')
}
// 跳过 macOS 压缩产生的垃圾条目，避免误判/误选。
function _isJunkZipPath(p) {
  return /(^|\/)(__MACOSX|\.DS_Store)(\/|$)/.test(p) || /(^|\/)\._/.test(p)
}

export async function parseSkillFile(file) {
  const name = (file && file.name) || ''
  const lower = name.toLowerCase()
  if (lower.endsWith('.zip') || lower.endsWith('.skill')) {
    const JSZip = (await import('jszip')).default
    const buf = await file.arrayBuffer()
    let zip
    try {
      zip = await JSZip.loadAsync(buf)
    } catch (e) {
      throw new Error(
        '压缩包解析失败（文件可能已损坏，或不是有效的 zip / .skill 包）：'
        + (e && e.message ? e.message : String(e))
      )
    }
    const entries = []
    zip.forEach((path, entry) => {
      if (entry.dir) return
      const np = _normZipPath(path)
      if (!_isJunkZipPath(np)) entries.push({ path: np, entry })
    })
    // ① 标准入口：任意层级的 SKILL.md（大小写不敏感）
    let text = null
    const md = entries.find((e) => /(^|\/)SKILL\.md$/i.test(e.path))
    if (md) {
      text = await md.entry.async('string')
    } else {
      // ② 回退：包内的 Markdown（兼容非标准命名的技能说明，如 instructions.md）
      const mds = entries.filter((e) => /\.(md|markdown)$/i.test(e.path))
      if (mds.length) text = await mds[0].entry.async('string')
    }
    if (text == null) {
      // ③ 回退：技能 JSON 清单（skill.json / manifest.json / agent.json / 首个 json）
      const jsons = entries.filter((e) => /\.json$/i.test(e.path))
      const pick = jsons.find((e) => /(^|\/)(skill|manifest|agent|skill\.json)\.json$/i.test(e.path))
        || jsons[0]
      if (pick) text = await pick.entry.async('string')
    }
    if (text == null) {
      const shown = entries.slice(0, 15).map((e) => '· ' + e.path).join('\n')
      throw new Error(
        '技能包内未找到 SKILL.md 文件。\n压缩包实际包含：\n'
        + (shown || '（空包）')
        + '\n\n请确认包内含 SKILL.md（标准 Agent Skills 格式：name/description 写在 YAML frontmatter，'
        + '正文为技能指令）；也可切换到「粘贴全文」把 SKILL.md 内容直接贴进来。'
      )
    }
    return parseSkillText(text, name)
  }
  const txt = await file.text()
  return parseSkillText(txt, name)
}

// 校验草稿，返回 { errors: string[], warnings: string[] }
export function validateSkillDraft(d) {
  const errors = []
  const warnings = (d.warnings || []).slice()
  const name = String(d.name || '').trim()
  const desc = String(d.desc || '').trim()
  if (!name) errors.push('缺少技能名称（name / 标题）')
  else if (name.length > 64) errors.push('技能名称过长（' + name.length + '/64）')
  if (!desc) warnings.push('缺少 description，建议补充一句「做什么 + 何时用」以便角色识别调用时机')
  else if (desc.length > 1024) warnings.push('description 超过 1024 字符，落库将截断')
  if (/[<>]/.test(desc)) warnings.push('description 含尖括号 <>，部分引擎会拒绝，建议改用中文标点')
  if (!d.systemExtra || !d.systemExtra.trim()) warnings.push('缺少指令正文（system_extra），导入后该技能无实际能力描述')
  return { errors, warnings }
}

// 把草稿整理成后端 create 用的 payload（裁剪超长、规范化）
export function toCreatePayload(d) {
  return {
    name: String(d.name || '').trim().slice(0, 64),
    desc: String(d.desc || '').trim().slice(0, 1024),
    tools: (d.tools || []).map((t) => String(t).trim()).filter(Boolean),
    scopes: (d.scopes || []).filter((s) => s === 'image' || s === 'script'),
    system_extra: String(d.systemExtra || '').trim(),
  }
}

// 把文件读成 base64（整包落盘用：后端按 bundle_b64 + filename 解包保存）。
export function readFileAsBase64(file) {
  return new Promise((resolve, reject) => {
    const fr = new FileReader()
    fr.onerror = () => reject(new Error('文件读取失败'))
    fr.onload = () => {
      const arr = new Uint8Array(fr.result)
      let bin = ''
      const step = 0x8000
      for (let i = 0; i < arr.length; i += step) {
        bin += String.fromCharCode.apply(null, arr.subarray(i, i + step))
      }
      resolve(btoa(bin))
    }
    fr.readAsArrayBuffer(file)
  })
}

// 把文本转 base64（粘贴导入时无文件，仍把 SKILL.md 内容落盘）。
export function textToBase64(text) {
  const s = String(text || '')
  let bin = ''
  for (let i = 0; i < s.length; i++) bin += String.fromCharCode(s.charCodeAt(i) & 0xff)
  return btoa(bin)
}

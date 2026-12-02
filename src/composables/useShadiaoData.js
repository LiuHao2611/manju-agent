// 沙雕动画模块 · 统一数据入口（开发手册 §6 / 设计文档 §2.3）
// 管理：种子 manifest + 用户清单 / 分镜草稿 / 设置 / 向导完成度 / 收藏 / 发布勾选
// 约定：localStorage 键统一 shadiao_* 前缀；读写 try/catch（不可用降级内存态）；字段命名全局一致（dur/shotNo/chars/lines/sfx/bgm）。

import { computed, ref } from 'vue'
import { usePersistedState } from './usePersist'
import { SHADIAO_ASSETS } from '../data/shadiaoAssets'

// ---- 持久化状态（单例，任意组件读写互通） ----
export const shadiaoUserAssets = usePersistedState('shadiao_assets_user', { items: [] })
export const shadiaoStoryboards = usePersistedState('shadiao_storyboards', { items: [], activeId: '' })
export const shadiaoSettings = usePersistedState('shadiao_settings', {
  rootDir: '',
  defaultVoice: 'zh-CN-XiaoxiaoNeural',
  cps: 4.5,
  defaultDur: 4,
  prefix: 'sha_',
  aiMark: true,
})
export const shadiaoPipelineDone = usePersistedState('shadiao_pipeline_done', { steps: {} })
export const shadiaoFavs = usePersistedState('shadiao_favs', { ids: [] })
export const shadiaoPublishCheck = usePersistedState('shadiao_publish_check', { done: {} })

// ---- 派生数据 ----
// tags 字段类型归一化：历史数据中存在「字符串化数组」('["a","b"]') 与纯字符串，统一转数组（否则 filter/join 崩溃）
export function normTags(t) {
  if (Array.isArray(t)) return t
  if (typeof t === 'string') {
    const s = t.trim()
    if (!s) return []
    if (s.startsWith('[')) {
      try { const p = JSON.parse(s); return Array.isArray(p) ? p : [s] } catch (e) { return [s] }
    }
    return [s]
  }
  return []
}

export const shadiaoAllAssets = computed(() => {
  const seeds = SHADIAO_ASSETS.map((a) => ({ ...a, tags: normTags(a.tags) }))
  const users = (shadiaoUserAssets.items || []).map((a) => ({ ...a, tags: normTags(a.tags), isUser: true }))
  return [...seeds, ...users]
})

// @素材名 解析：返回素材或 null
export function findAssetByName(name) {
  if (!name) return null
  const n = String(name).trim()
  return shadiaoAllAssets.value.find((a) => a.name === n || a.id === n) || null
}

// 从文本中提取 @引用名（设计文档 §3.3）
export function parseRefs(text) {
  if (!text) return []
  const m = String(text).match(/@([^\s@]+)/g)
  if (!m) return []
  return m.map((s) => s.slice(1)).filter(Boolean)
}

// ---- 用户素材 ----
export function addUserAsset(item) {
  if (!item || !item.name || !item.category || !item.license) return null
  const id = `sd_user_${Date.now()}`
  const asset = {
    id, category: item.category, name: item.name,
    tags: Array.isArray(item.tags) ? item.tags : [],
    license: item.license, licenseNote: item.licenseNote || '',
    file: item.file || '', thumb: item.thumb || item.file || '',
    width: item.width || 0, height: item.height || 0,
    duration: item.duration || null, source: item.source || '',
    isUser: true, usedCount: 0,
    parts: item.parts || null, wardrobe: item.wardrobe || null, fxKit: item.fxKit || null,
  }
  shadiaoUserAssets.items.push(asset)
  return asset
}

export function removeUserAsset(id) {
  const idx = (shadiaoUserAssets.items || []).findIndex((a) => a.id === id)
  if (idx >= 0) shadiaoUserAssets.items.splice(idx, 1)
}

export function toggleFav(id) {
  const ids = shadiaoFavs.ids
  const i = ids.indexOf(id)
  if (i >= 0) ids.splice(i, 1)
  else ids.push(id)
}

// ---- 分镜草稿 ----
export function newStoryboard(title) {
  const id = `sb_${Date.now()}`
  const sb = { id, title: title || `沙雕测试集${(shadiaoStoryboards.items.length || 0) + 1}`, rows: [], updatedAt: Date.now() }
  shadiaoStoryboards.items.push(sb)
  shadiaoStoryboards.activeId = id
  return sb
}

export function duplicateStoryboard(id) {
  const src = shadiaoStoryboards.items.find((s) => s.id === id)
  if (!src) return null
  const copy = { ...src, id: `sb_${Date.now()}`, title: `${src.title}（副本）`, rows: JSON.parse(JSON.stringify(src.rows || [])), updatedAt: Date.now() }
  shadiaoStoryboards.items.push(copy)
  return copy
}

export function removeStoryboard(id) {
  const idx = shadiaoStoryboards.items.findIndex((s) => s.id === id)
  if (idx < 0) return
  shadiaoStoryboards.items.splice(idx, 1)
  if (shadiaoStoryboards.activeId === id) {
    shadiaoStoryboards.activeId = shadiaoStoryboards.items.length ? shadiaoStoryboards.items[0].id : ''
  }
}

// 默认空行（设计文档 §4.4 字段命名固定）
export function emptyRow() {
  return {
    shotNo: 0, scene: '', shot: '中景', desc: '', chars: [], expressions: [], lines: '',
    sfx: [], bgm: '', dur: shadiaoSettings.defaultDur, effect: '', rig: null,
  }
}

// §8.8 拼装角色注入：分镜行 chars 里的 @引用若匹配已保存 rig（shadiao_rigs），
// 把 rig 配置（parts/wardrobe/action/anchor）注入行.rig，随分镜同步到后端渲染。
export function injectRigsToRows(rows) {
  const rigs = usePersistedState('shadiao_rigs', { items: [] })
  const byName = {}
  ;(rigs.items || []).forEach((r) => { byName[r.name] = r })
  ;(rows || []).forEach((row) => {
    if (row.rig) return
    const names = (row.chars || []).map((c) => String(c).replace(/^@/, ''))
    for (const nm of names) {
      if (byName[nm]) {
        row.rig = JSON.parse(JSON.stringify(byName[nm]))
        break
      }
    }
  })
  return rows
}

// 时长合计：Σdur 与 TTS 估算（字/秒），返回 { sumDur, ttsEst, maxDur }
export function durationSummary(rows, cps) {
  const rate = cps || shadiaoSettings.cps || 4.5
  let sumDur = 0
  let ttsEst = 0
  ;(rows || []).forEach((r) => {
    const d = Number(r.dur)
    if (Number.isFinite(d) && d > 0) sumDur += d
    const t = String(r.lines || '').replace(/[“”""\s]/g, '')
    if (t) ttsEst += t.length / rate
  })
  return { sumDur, ttsEst, maxDur: Math.max(sumDur, ttsEst) }
}

// 引用计数：统计分镜草稿中 @素材名 出现次数，回写 usedCount
export function refreshUsedCount() {
  const counter = {}
  ;(shadiaoStoryboards.items || []).forEach((sb) => {
    ;(sb.rows || []).forEach((r) => {
      ;[r.scene, r.desc, r.chars.join(' '), r.expressions.join(' '), r.sfx.join(' '), r.bgm].forEach((txt) => {
        parseRefs(txt).forEach((n) => { counter[n] = (counter[n] || 0) + 1 })
      })
    })
  })
  shadiaoAllAssets.value.forEach((a) => { a.usedCount = counter[a.name] || counter[a.id] || 0 })
}

// ---- CSV（设计文档 §3.3 列头固定，UTF-8 BOM） ----
export const SHADIAO_CSV_HEADER = ['镜号', '景别', '画面描述', '角色', '表情动作', '台词', '音效', 'BGM', '时长', '转场', '初始缩放']

// §8.6 景别→初始缩放默认值（远景/全景 100%、中景 120%、近景/特写 150%）
export function shotScaleDefault(shot) {
  const t = String(shot || '')
  if (t.includes('特写') || t.includes('近景')) return 150
  if (t.includes('中景')) return 120
  return 100
}

export function rowsToCsv(rows) {
  const esc = (v) => {
    const s = String(v == null ? '' : v)
    if (/[",\n]/.test(s)) return '"' + s.replace(/"/g, '""') + '"'
    return s
  }
  const lines = [SHADIAO_CSV_HEADER.join(',')]
  ;(rows || []).forEach((r, i) => {
    lines.push([
      r.shotNo || i + 1,
      r.shot,
      esc(r.desc),
      esc((r.chars || []).map((c) => '@' + c).join(' ')),
      esc((r.expressions || []).join(' ')),
      esc(r.lines),
      esc((r.sfx || []).join('|')),
      r.bgm,
      r.dur,
      r.effect,
      r.scale != null ? r.scale : shotScaleDefault(r.shot),
    ].join(','))
  })
  return '\ufeff' + lines.join('\n') // UTF-8 BOM
}

// CSV → rows（列名映射容错：设计文档 §3.3）
export function csvToRows(text) {
  const lines = String(text || '').replace(/^\ufeff/, '').split(/\r?\n/).filter((l) => l.trim())
  if (!lines.length) return []
  const header = parseCsvLine(lines[0]).map((h) => h.trim())
  const map = {}
  const syn = {
    镜号: 'shotNo', 景别: 'shot', 画面: 'desc', 画面描述: 'desc', 角色: 'chars', 表情: 'expressions',
    表情动作: 'expressions', 台词: 'lines', 音效: 'sfx', bgm: 'bgm', BGM: 'bgm', 时长: 'dur', 转场: 'effect',
    初始缩放: 'scale', 缩放: 'scale', scale: 'scale',
  }
  header.forEach((h, i) => {
    const k = syn[h] || syn[String(h).toLowerCase()]
    if (k) map[k] = i
  })
  if (Object.keys(map).length === 0) return []
  const rows = []
  lines.slice(1).forEach((l, i) => {
    const cells = parseCsvLine(l)
    const chars = String(cells[map.chars] || '').replace(/@/g, '').trim()
    const sfx = String(cells[map.sfx] || '').split('|').map((s) => s.trim()).filter(Boolean)
    const exprs = String(cells[map.expressions] || '').split(/[\s|,]+/).map((s) => s.trim()).filter(Boolean)
    rows.push({
      shotNo: Number(cells[map.shotNo]) || i + 1,
      shot: String(cells[map.shot] || '中景').trim(),
      desc: String(cells[map.desc] || '').trim(),
      chars: chars ? chars.split(/[\s|,]+/).filter(Boolean) : [],
      expressions: exprs,
      lines: String(cells[map.lines] || '').trim(),
      sfx,
      bgm: String(cells[map.bgm] || '').trim(),
      dur: Number(cells[map.dur]) || shadiaoSettings.defaultDur,
      effect: String(cells[map.effect] || '').trim(),
    })
  })
  return rows
}

function parseCsvLine(line) {
  const out = []
  let cur = ''
  let q = false
  for (let i = 0; i < line.length; i++) {
    const ch = line[i]
    if (q) {
      if (ch === '"') {
        if (line[i + 1] === '"') { cur += '"'; i++ } else q = false
      } else cur += ch
    } else if (ch === '"') q = true
    else if (ch === ',') { out.push(cur); cur = '' }
    else cur += ch
  }
  out.push(cur)
  return out
}

// 导出下载（浏览器）
export function downloadText(filename, text, mime = 'text/plain;charset=utf-8') {
  const blob = new Blob([text], { type: mime })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

// 复制文本（Clipboard API，失败降级 execCommand —— 设计文档 §7.2）
export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch (e) {
    try {
      const ta = document.createElement('textarea')
      ta.value = text
      ta.style.position = 'fixed'
      ta.style.opacity = '0'
      document.body.appendChild(ta)
      ta.select()
      const ok = document.execCommand('copy')
      ta.remove()
      return ok
    } catch (e2) { return false }
  }
}

// ---- 设置 ----
export const SHOT_OPTIONS = ['远景', '全景', '中景', '近景', '特写', '大特写']
export const EFFECT_OPTIONS = ['无', '漫画分格', '故障闪烁', '淡入淡出', '旋转', '缩放跳切']
export const LICENSE_OPTIONS = [
  { value: 'cc0', label: 'CC0 无限制' },
  { value: 'cc-by', label: 'CC-BY 需署名' },
  { value: 'free-commercial', label: '站点条款可商用免署名' },
  { value: 'free-with-credit', label: '可商用需署名' },
  { value: 'learning-only', label: '仅学习（默认隐藏）' },
  { value: 'self-made', label: '自制' },
]

// 导出全部本地数据（设计文档 §3.6）
export function exportAllData() {
  const payload = {
    exportedAt: new Date().toISOString(),
    assets: shadiaoUserAssets.items,
    storyboards: shadiaoStoryboards.items,
    settings: { ...shadiaoSettings },
    pipelineDone: shadiaoPipelineDone.steps,
    favs: shadiaoFavs.ids,
    publishCheck: shadiaoPublishCheck.done,
  }
  downloadText(`shadiao_backup_${Date.now()}.json`, JSON.stringify(payload, null, 2), 'application/json;charset=utf-8')
}

// 清空本地数据（设计文档 §3.6；注意：种子清单不属本地数据，不删）
export function clearLocalData() {
  shadiaoUserAssets.items = []
  shadiaoStoryboards.items = []
  shadiaoStoryboards.activeId = ''
  Object.keys(shadiaoSettings).forEach((k) => { shadiaoSettings[k] = { rootDir: '', defaultVoice: 'zh-CN-XiaoxiaoNeural', cps: 4.5, defaultDur: 4, prefix: 'sha_', aiMark: true }[k] })
  shadiaoPipelineDone.steps = {}
  shadiaoFavs.ids = []
  shadiaoPublishCheck.done = {}
}

/**
 * historyMeta —— 历史任务「列表模式」元数据抽取（纯函数，无 Vue 依赖，可直接被 node 测试）。
 *
 * 背景：文生图 / 图生图历史列表原本只显示「平台 · N 张 · 状态」一行，
 * 且标题在 JS 里被硬切成 14 字（slice(0,14)），列表模式那一大块横向空间被浪费。
 * 本模块把一条历史任务压成「提示词 + 参数 chips + 元信息 chips」，供列表行渲染。
 *
 * 数据来源（后端 /t2i/tasks 列表 item，两类场景字段不一致，必须容错）：
 * - 文生图本地：created_at/started_at/finished_at 是 **unix 秒**；
 *   images[0] 带 seed/width/height/size_bytes；params 带 steps/cfg/style/template{name,checkpoint}
 * - 图生图：created_at/started_at/finished_at 是 **'YYYY-MM-DD HH:mm:ss' 字符串**；
 *   images[0] 常只有 url/local_path/size_bytes（无宽高/seed）；params 带 mode/strength/scale/steps/cfg/control_type/template_id
 * 因此时间与尺寸都必须多路兜底，缺失时显示 '—' 而不是报错或空白。
 */

/** 时间格式化：兼容 unix 秒 / unix 毫秒 / 'YYYY-MM-DD HH:mm:ss' / ISO 字符串 */
export function fmtTsAny(v) {
  if (v == null || v === '') return ''
  // 字符串形态（图生图后端返回 'YYYY-MM-DD HH:mm:ss'）：直接解析，勿当数字处理
  if (typeof v === 'string' && !/^\d+(\.\d+)?$/.test(v.trim())) {
    const d = new Date(v.trim().replace(' ', 'T'))
    if (isNaN(d.getTime())) return v.trim()
    return _fmtDate(d)
  }
  const n = Number(v)
  if (!Number.isFinite(n) || n <= 0) return ''
  // 秒级时间戳；个别来源可能是毫秒级（> 1e12）
  const d = new Date(n > 1e12 ? n : n * 1000)
  if (isNaN(d.getTime())) return ''
  return _fmtDate(d)
}

function _fmtDate(d) {
  const p = (x) => String(x).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

/** 文件大小：B / KB / MB */
export function fmtBytes(n) {
  const v = Number(n)
  if (!Number.isFinite(v) || v <= 0) return ''
  if (v < 1024) return v + ' B'
  if (v < 1024 * 1024) return (v / 1024).toFixed(1) + ' KB'
  return (v / 1024 / 1024).toFixed(2) + ' MB'
}

/** 耗时：finished_at - started_at（秒差），兼容 unix 秒与 'YYYY-MM-DD HH:mm:ss' */
export function fmtDuration(started, finished) {
  const a = _toSec(started)
  const b = _toSec(finished)
  if (a == null || b == null || b < a) return ''
  const s = b - a
  if (s < 60) return s.toFixed(0) + ' s'
  const m = Math.floor(s / 60)
  const rest = s % 60
  return `${m} m ${String(rest).padStart(2, '0')} s`
}

function _toSec(v) {
  if (v == null || v === '') return null
  if (typeof v === 'string' && !/^\d+(\.\d+)?$/.test(v.trim())) {
    const d = new Date(v.trim().replace(' ', 'T'))
    return isNaN(d.getTime()) ? null : d.getTime() / 1000
  }
  const n = Number(v)
  if (!Number.isFinite(n) || n <= 0) return null
  return n > 1e12 ? n / 1000 : n
}

function _gcd(a, b) { return b ? _gcd(b, a % b) : a }
/** 常用比例：16:9 / 9:16 / 3:4 / 4:3 ...，无法归一时回落最简整数比 */
export function ratioOf(w, h) {
  const W = Number(w), H = Number(h)
  if (!W || !H) return ''
  const COMMON = [[16, 9], [9, 16], [1, 1], [4, 3], [3, 4], [21, 9], [3, 2], [2, 3]]
  for (const [cw, ch] of COMMON) {
    if (Math.abs(W / H - cw / ch) < 0.01) return `${cw}:${ch}`
  }
  const d = _gcd(W, H) || 1
  const a = Math.round(W / d), b = Math.round(H / d)
  if (a > 99 || b > 99) return `${(W / H).toFixed(2)}:1`
  return `${a}:${b}`
}

/** 取首图对象（三类来源兜底：images[0] / result / item 自身） */
export function firstImage(item) {
  if (!item) return {}
  const imgs = item.images
  if (Array.isArray(imgs) && imgs.length) return imgs[0] || {}
  const ri = item.result && item.result.images
  if (Array.isArray(ri) && ri.length) return ri[0] || {}
  if (item.result && item.result.url) return item.result
  return item.url ? item : {}
}

/** 图片张数 */
export function imageCount(item) {
  if (!item) return 0
  const imgs = item.images
  if (Array.isArray(imgs) && imgs.length) return imgs.length
  const ri = item.result && item.result.images
  if (Array.isArray(ri) && ri.length) return ri.length
  return item.url || (item.result && item.result.url) ? 1 : 0
}

const DASH = '—'

/**
 * 抽取一条历史任务在列表模式要展示的全部信息。
 * @param {object} item   /t2i/tasks 列表 item
 * @param {'t2i'|'i2i'} scene 场景（决定参数 chip 的取法）
 * @returns {{url:string,count:number,prompt:string,negative:string,time:string,size:string,
 *            ratio:string,duration:string,taskShort:string,params:Array,meta:Array,status:string}}
 */
export function historyMeta(item, scene = 't2i') {
  const it = item || {}
  const p = it.params || {}
  const r = it.result || {}
  const img = firstImage(it)
  const detail = it.progress_detail || {}
  const tpl = p.template || r.template || null

  const w = img.width || r.width || p.width || 0
  const h = img.height || r.height || p.height || 0
  const ratio = ratioOf(w, h)
  const count = imageCount(it)

  // 种子：images[0].seed 是真实生效值；params.seed = -1 表示随机
  let seed = img.seed != null ? img.seed : (p.seed != null ? p.seed : null)
  if (seed != null && Number(seed) < 0) seed = null

  const steps = r.steps != null ? r.steps : (p.steps != null ? p.steps : null)
  const cfg = r.cfg != null ? r.cfg : (p.cfg != null ? p.cfg : null)
  const sampler = r.sampler || detail.sampler || p.sampler || ''
  const scheduler = r.scheduler || detail.scheduler || p.scheduler || ''

  // 参数 chips（按场景取有用的项；无值不占位，保持密度）
  const params = []
  if (scene === 'i2i') {
    if (p.strength != null) params.push({ k: '强度', v: p.strength })
    if (p.denoise != null) params.push({ k: '去噪', v: p.denoise })
    if (p.scale != null) params.push({ k: '放大', v: p.scale + '×' })
    if (p.control_type) params.push({ k: '控制', v: p.control_type })
  }
  if (steps != null) params.push({ k: '步数', v: steps })
  if (cfg != null) params.push({ k: 'CFG', v: cfg })
  if (sampler) params.push({ k: '采样器', v: sampler })
  if (scheduler) params.push({ k: '调度', v: scheduler })
  if (seed != null) params.push({ k: '种子', v: seed })
  if (p.style) params.push({ k: '风格', v: p.style })

  // 元信息 chips
  const model = (tpl && (tpl.name || tpl.checkpoint)) || p.checkpoint || r.model || detail.model || p.template_id || ''
  const sizeBytes = img.size_bytes || 0
  const meta = []
  if (w && h) meta.push({ k: '尺寸', v: `${w}×${h}${ratio ? '（' + ratio + '）' : ''}` })
  if (model) meta.push({ k: '模型', v: model })
  if (count > 1) meta.push({ k: '张数', v: count + ' 张' })
  const sz = fmtBytes(sizeBytes)
  if (sz) meta.push({ k: '大小', v: sz })
  const dur = fmtDuration(it.started_at || it.created_at, it.finished_at)
  if (dur) meta.push({ k: '耗时', v: dur })
  if (it.type) meta.push({ k: '类型', v: it.type })
  const tid = String(it.task_id || '')
  const taskShort = tid ? tid.slice(0, 8) : ''

  return {
    url: img.url || it.url || '',
    count,
    prompt: String(it.prompt || '').trim(),
    negative: String(it.negative_prompt || '').trim(),
    time: fmtTsAny(it.created_at) || DASH,
    size: sz || '',
    ratio,
    duration: dur,
    taskShort,
    params,
    meta,
    status: it.status || '',
  }
}

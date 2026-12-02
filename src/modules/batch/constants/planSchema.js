// =====================================================================
// 生图计划 JSON Schema（v1，plan_type 仅 t2i）——单一来源
// ---------------------------------------------------------------------
// 为什么要单一来源：下载模板与导入校验必须共用同一份定义，否则两处会漂移
// （模板给用户写的字段，校验器却不认 → 用户照模板填反而报错）。
// 先例：i2iModes.js（8 种模式 key 单一来源）。
// 规则与后端 server/routers.py::t2i_batch_generate 保持一致（前后端双重校验）。
// =====================================================================

export const PLAN_VERSION = '1.0'
export const PLAN_MAX_ITEMS = 500
export const PLAN_TYPE = 't2i'

// 顶层已知字段（其余忽略并给 warning，保证向前兼容）
const TOP_FIELDS = ['version', 'plan_name', 'plan_type', 'on_failure', 'defaults', 'tasks']

// 任务级已知字段
export const TASK_FIELDS = [
  'name', 'prompt', 'negative', 'template_id',
  'width', 'height', 'resolution', 'ratio',
  'steps', 'cfg', 'count', 'seed', 'style', 'enhance',
  'orchestrator', 'polish',
]

// defaults 额外支持的字段
const DEFAULT_EXTRA = ['prompt_suffix']

const RANGE = {
  steps: [1, 150],
  cfg: [0.01, 30],
  count: [1, 8],
  width: [64, 4096],
  height: [64, 4096],
}

/**
 * 校验计划对象。
 * @returns {{errors: Array<{index:number,field:string,reason:string}>, warnings: string[]}}
 *          index = -1 表示计划级错误；>=0 表示 tasks 下标（与后端 errors 对齐）。
 */
export function validatePlan(obj) {
  const errors = []
  const warnings = []
  if (!obj || typeof obj !== 'object' || Array.isArray(obj)) {
    return { errors: [{ index: -1, field: 'file', reason: '文件内容必须是 JSON 对象' }], warnings }
  }

  if (obj.version !== PLAN_VERSION) {
    errors.push({ index: -1, field: 'version', reason: `version 必须为 "${PLAN_VERSION}"` })
  }
  const name = String(obj.plan_name == null ? '' : obj.plan_name).trim()
  if (!name) errors.push({ index: -1, field: 'plan_name', reason: 'plan_name 必填' })
  else if (name.length > 60) errors.push({ index: -1, field: 'plan_name', reason: 'plan_name 超过 60 字' })

  if (obj.plan_type !== PLAN_TYPE) {
    errors.push({ index: -1, field: 'plan_type', reason: `v1 仅支持 plan_type="${PLAN_TYPE}"（当前：${
      obj.plan_type == null ? '空' : obj.plan_type}）` })
  }

  const tasks = obj.tasks
  if (!Array.isArray(tasks) || tasks.length === 0) {
    errors.push({ index: -1, field: 'tasks', reason: 'tasks 必须是至少 1 条的数组' })
  } else if (tasks.length > PLAN_MAX_ITEMS) {
    errors.push({ index: -1, field: 'tasks', reason: `tasks 超过 ${PLAN_MAX_ITEMS} 条上限（当前 ${tasks.length} 条）` })
  }

  // 未知字段：忽略（向前兼容）但提示
  const known = new Set(TOP_FIELDS)
  Object.keys(obj).forEach((k) => {
    if (!known.has(k) && !k.startsWith('_')) warnings.push(`未知顶层字段将被忽略：${k}`)
  })
  if (obj.defaults && typeof obj.defaults === 'object') {
    const dk = new Set([...TASK_FIELDS, ...DEFAULT_EXTRA])
    Object.keys(obj.defaults).forEach((k) => {
      if (!dk.has(k) && !k.startsWith('_')) warnings.push(`未知 defaults 字段将被忽略：${k}`)
    })
  }

  ;(Array.isArray(tasks) ? tasks : []).forEach((t, i) => {
    if (!t || typeof t !== 'object') {
      errors.push({ index: i, field: 'task', reason: '必须是对象' })
      return
    }
    const prompt = String(t.prompt == null ? '' : t.prompt).trim()
    if (!prompt) errors.push({ index: i, field: 'prompt', reason: '提示词不能为空' })
    else if (prompt.length > 4000) errors.push({ index: i, field: 'prompt', reason: '提示词超过 4000 字' })

    if (t.name != null && String(t.name).length > 60) {
      errors.push({ index: i, field: 'name', reason: '名称超过 60 字' })
    }

    const checkNum = (key) => {
      if (t[key] == null || t[key] === '') return
      const v = Number(t[key])
      const [min, max] = RANGE[key]
      if (!Number.isFinite(v)) {
        errors.push({ index: i, field: key, reason: '必须是数字' })
      } else if (v < min || v > max) {
        errors.push({ index: i, field: key, reason: `需在 ${min}~${max}（当前 ${v}）` })
      }
    }
    ;['steps', 'cfg', 'count', 'width', 'height'].forEach(checkNum)

    if (t.seed != null && t.seed !== '') {
      const v = Number(t.seed)
      if (!Number.isFinite(v) || !(v === -1 || v >= 0)) {
        errors.push({ index: i, field: 'seed', reason: 'seed 需为 -1（随机）或 >= 0' })
      }
    }
    // 非 8 倍数：后端会自动取整，这里只提示不阻断
    ;['width', 'height'].forEach((k) => {
      if (t[k] != null && Number.isFinite(Number(t[k])) && Number(t[k]) % 8 !== 0) {
        warnings.push(`第 ${i + 1} 条 ${k}=${t[k]} 非 8 的倍数，将自动取整为 ${Math.floor(Number(t[k]) / 8) * 8}`)
      }
    })

    Object.keys(t).forEach((k) => {
      if (!TASK_FIELDS.includes(k) && !k.startsWith('_')) {
        warnings.push(`第 ${i + 1} 条未知字段将被忽略：${k}`)
      }
    })
  })

  return { errors, warnings }
}

// ---------------------------------------------------------------- 模板样例
export const SAMPLE_MIN = {
  version: PLAN_VERSION,
  plan_name: '示例·分镜生图批次01',
  plan_type: PLAN_TYPE,
  defaults: { width: 1024, height: 576, steps: 20, cfg: 7.0, count: 1, seed: -1 },
  tasks: [
    { name: '分镜01-主角出场', prompt: '夜色中的城市天台，女主角背对镜头望向远方' },
    { name: '分镜02-对视', prompt: '雨夜便利店门口，两人隔着玻璃对视' },
  ],
}

export const SAMPLE_FULL = {
  _说明: '以 _ 开头的键与未知字段会被忽略，可放心保留作为注释',
  version: PLAN_VERSION,
  plan_name: '第3集 分镜生图批次01',
  plan_type: PLAN_TYPE,
  on_failure: 'continue',
  defaults: {
    _说明: '所有任务的缺省参数；任务级同名字段可覆盖',
    template_id: '',
    prompt_suffix: ', 电影感构图, 高质量',
    negative: '低质量, 模糊, 变形',
    width: 1024,
    height: 576,
    steps: 20,
    cfg: 7.0,
    count: 1,
    seed: -1,
    style: '写实',
    enhance: true,
  },
  tasks: [
    {
      name: '分镜01-主角出场',
      prompt: '夜色中的城市天台，女主角背对镜头望向远方',
      negative: '覆盖 defaults 的负向词（可选）',
      template_id: '',
      width: 1024,
      height: 576,
      steps: 24,
      cfg: 6.5,
      count: 1,
      seed: 42,
      style: '赛博朋克',
      enhance: false,
    },
  ],
}

/** 触发浏览器下载模板文件（零后端依赖） */
export function downloadPlanTemplate(kind = 'min') {
  const data = kind === 'full' ? SAMPLE_FULL : SAMPLE_MIN
  const d = new Date()
  const pad = (x) => (x < 10 ? '0' + x : '' + x)
  const stamp = `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}`
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `t2i_plan_template_${kind === 'full' ? 'full' : 'min'}_${stamp}.json`
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  setTimeout(() => URL.revokeObjectURL(url), 2000)
}

/** 计算计划文件 md5（用于后端幂等 client_token）——轻量哈希，非加密用途 */
export function planFingerprint(text) {
  let h = 5381
  for (let i = 0; i < text.length; i++) h = ((h << 5) + h + text.charCodeAt(i)) | 0
  return 'fp' + (h >>> 0).toString(16) + '_' + text.length
}

// 尺寸预设与对齐校验（文生图/图生图右侧参数栏共用）
import { computed } from 'vue'
import { usePersistedState } from '../../../composables/usePersist.js'
//
// 社区共识（CSDN / 知乎 / ComfyUI 文档 / 百度贴吧，2026-09-06 检索）：
//   · SD 系列 VAE 3 次下采样（÷8）→ **硬要求 8 的倍数**；
//   · 多数工作流/节点推荐 **64 的倍数**（潜空间 patch 对齐，最稳）；
//   · 部分放大/latent 类节点与部分工作流要求 **128 对齐**；
//   · Flux / SD3 走 flow transformer，官方档位（1183×887 等）并**非 64 倍数**，
//     说明不同模型要求不同 → 故对齐档位做成可选（8/16/32/64/128），不写死 64。
//   · SDXL 官方 bucket：1024×1024 / 1152×896 / 1216×832 / 1344×768 / 1536×640（含竖版镜像）
//   · 原生分辨率：SD1.5=512、SD2.x=768、SDXL=1024、SD3.5/Flux=1024
//   · 在线平台另有固定档位：火山 Seedream 2K/3K/4K；视频侧 480p/720p/1080p

// 可选对齐档位（从小到大；数字越大约束越严）
export const ALIGN_STEPS = [8, 16, 32, 64, 128]

export const ALIGN_STEP_TIPS = {
  8: '8 对齐：SD/ComfyUI 硬下限（VAE 下采样），几乎所有模型都能跑',
  16: '16 对齐：多数 VAE 与 Flux 类模型的宽松要求',
  32: '32 对齐：部分放大/latent 节点的常见要求',
  64: '64 对齐：社区默认最稳档，多数导入工作流按此约束（推荐）',
  128: '128 对齐：最严格档，部分高清放大/latent 拼接工作流要求',
}

// 分辨率计算器常用比例（横屏与竖屏统一用横屏比例表示，如 16:9 同时给出 9:16）
export const CALC_RATIOS = [
  { label: '1:1', value: '1:1' },
  { label: '16:9', value: '16:9' },
  { label: '4:3', value: '4:3' },
  { label: '3:2', value: '3:2' },
  { label: '21:9', value: '21:9' },
  { label: '9:16', value: '9:16' },
  { label: '3:4', value: '3:4' },
  { label: '2:3', value: '2:3' },
]

// 分组预设：每组 { key, label, tip, presets }
// presets 项：{ label, w, h, ratio }
// 仅收录宽高均为 64 的倍数（即「64 对齐」）的档位；
// 非 64 倍数的常见分辨率（如 1280×720、912×512、1183×887、720×1280、1920×1080 等）
// 一律不出现在列表，避免导入要求严格的工作流时报错。
export const SIZE_PRESET_GROUPS = [
  {
    key: 'fav',
    label: '常用',
    tip: '你常用尺寸中宽高均为 64 倍数的档（已剔除非 64 倍数项）',
    presets: [
      { label: '768×512', w: 768, h: 512, ratio: '3:2' },
      { label: '1024×1024', w: 1024, h: 1024, ratio: '1:1' },
      { label: '1344×768', w: 1344, h: 768, ratio: '7:4' },
      { label: '1536×896', w: 1536, h: 896, ratio: '12:7' },
    ],
  },
  {
    key: 'sd15',
    label: 'SD1.5 / SD2.x',
    tip: '原生 512（SD1.5）/ 768（SD2.x），显存占用低，均为 64 倍数',
    presets: [
      { label: '512×512', w: 512, h: 512, ratio: '1:1' },
      { label: '768×768', w: 768, h: 768, ratio: '1:1' },
      { label: '768×512', w: 768, h: 512, ratio: '3:2' },
      { label: '512×768', w: 512, h: 768, ratio: '2:3' },
      { label: '960×640', w: 960, h: 640, ratio: '3:2' },
      { label: '640×960', w: 640, h: 960, ratio: '2:3' },
    ],
  },
  {
    key: 'sdxl',
    label: 'SDXL 官方桶',
    tip: 'SDXL 训练分辨率桶，画质最稳（含横竖镜像），均为 64 倍数',
    presets: [
      { label: '1024×1024', w: 1024, h: 1024, ratio: '1:1' },
      { label: '1152×896', w: 1152, h: 896, ratio: '9:7' },
      { label: '896×1152', w: 896, h: 1152, ratio: '7:9' },
      { label: '1216×832', w: 1216, h: 832, ratio: '19:13' },
      { label: '832×1216', w: 832, h: 1216, ratio: '13:19' },
      { label: '1344×768', w: 1344, h: 768, ratio: '7:4' },
      { label: '768×1344', w: 768, h: 1344, ratio: '4:7' },
      { label: '1536×640', w: 1536, h: 640, ratio: '12:5' },
      { label: '640×1536', w: 640, h: 1536, ratio: '5:12' },
    ],
  },
  {
    key: 'flux',
    label: 'SD3.5 / Flux',
    tip: 'Flux 1K 的 64 倍数档位（1183×887 等官方档非 64 倍数，已剔除，不在此列）',
    presets: [
      { label: '1024×1024', w: 1024, h: 1024, ratio: '1:1' },
      { label: '1536×768', w: 1536, h: 768, ratio: '2:1' },
    ],
  },
  {
    key: 'wide',
    label: '宽屏 / 视频',
    tip: '16:9 及电影宽幅，均为 64 倍数（1280×704 等是 720p 的 64 对齐替代档）',
    presets: [
      { label: '1024×576', w: 1024, h: 576, ratio: '16:9' },
      { label: '1280×704', w: 1280, h: 704, ratio: '16:9' },
      { label: '1920×1088', w: 1920, h: 1088, ratio: '16:9' },
      { label: '2048×1152', w: 2048, h: 1152, ratio: '16:9' },
    ],
  },
  {
    key: 'portrait',
    label: '竖屏 / 手机',
    tip: '9:16 与 3:4 竖版，均为 64 倍数（704×1280 是 720p 竖版的 64 对齐替代档）',
    presets: [
      { label: '576×1024', w: 576, h: 1024, ratio: '9:16' },
      { label: '704×1280', w: 704, h: 1280, ratio: '9:16' },
      { label: '896×1152', w: 896, h: 1152, ratio: '7:9' },
      { label: '832×1216', w: 832, h: 1216, ratio: '13:19' },
      { label: '768×1344', w: 768, h: 1344, ratio: '4:7' },
      { label: '1088×1920', w: 1088, h: 1920, ratio: '9:16' },
    ],
  },
  {
    key: 'square',
    label: '方图 1:1',
    tip: '头像、封面、素材底图，均为 64 倍数',
    presets: [
      { label: '512×512', w: 512, h: 512, ratio: '1:1' },
      { label: '768×768', w: 768, h: 768, ratio: '1:1' },
      { label: '1024×1024', w: 1024, h: 1024, ratio: '1:1' },
      { label: '1280×1280', w: 1280, h: 1280, ratio: '1:1' },
      { label: '1536×1536', w: 1536, h: 1536, ratio: '1:1' },
      { label: '2048×2048', w: 2048, h: 2048, ratio: '1:1' },
    ],
  },
  {
    key: 'online',
    label: '在线平台档',
    tip: '火山 Seedream / 即梦等云端档位（2K/3K/4K），云端按档位计费，均为 64 倍数',
    presets: [
      { label: '2048×2048 (2K)', w: 2048, h: 2048, ratio: '1:1' },
      { label: '3072×3072 (3K)', w: 3072, h: 3072, ratio: '1:1' },
      { label: '4096×4096 (4K)', w: 4096, h: 4096, ratio: '1:1' },
    ],
  },
]

// 常用组（默认展开，等同旧 SIZE_PRESETS，保持向后兼容引用）
export const SIZE_PRESETS = SIZE_PRESET_GROUPS[0].presets

// 扁平化所有预设，便于查找
export const ALL_PRESETS = SIZE_PRESET_GROUPS.flatMap(g => g.presets)

// 左侧快速预设收藏 key
const FAVORITES_KEY = 'wn_size_favorites'
// 默认快速预设：覆盖最常用的横/竖/方 + 2 个高画质档
const DEFAULT_FAVORITES = [
  '1024×1024',
  '1024×576',
  '576×1024',
  '1344×768',
  '768×1344',
  '1536×896',
]

export function buildPresetLabel(w, h) {
  return `${w}×${h}`
}

export function findPresetByLabel(label) {
  return ALL_PRESETS.find(p => p.label === label) || null
}

// 惰性创建：模块顶层不碰 localStorage，保证 node 下可纯逻辑 import 做单测
let _favStore = null
/**
 * 快速收藏预设持久化：{ list: ['1024×1024', '576×1024', ...] }
 * 用于自定义文生图/图生图左侧参数栏的快速预设行。
 */
export function useSizeFavorites() {
  if (_favStore) return _favStore
  _favStore = usePersistedState(FAVORITES_KEY, { list: [...DEFAULT_FAVORITES] })
  // 兼容旧数据缺失 list 字段
  if (!Array.isArray(_favStore.list)) _favStore.list = [...DEFAULT_FAVORITES]
  return _favStore
}

export function useQuickPresets() {
  const store = useSizeFavorites()
  const list = computed(() => {
    return store.list
      .map(buildPresetFromLabel)
      .filter(Boolean)
  })
  return { list, store }
}

// ---- 对齐判定 ----
export function isDivisibleBy64(w, h) {
  return divDetail(w, h, 64).ok
}

// 按指定档位（默认 64）判定，返回分维度结果
export function divDetail(w, h, step = 64) {
  const s = Number(step) || 64
  const nw = Number(w) || 0
  const nh = Number(h) || 0
  return {
    step: s,
    wOk: nw > 0 && nw % s === 0,
    hOk: nh > 0 && nh % s === 0,
    ok: nw > 0 && nh > 0 && nw % s === 0 && nh % s === 0,
  }
}

// 该尺寸满足哪些档位（用于 tooltip 提示「满足 8·16·32」）
export function alignLabel(w, h) {
  const ok = ALIGN_STEPS.filter((s) => divDetail(w, h, s).ok)
  return ok.length ? ok.join('·') : '无'
}

// 徽标文案：明确指出哪一维不达标
export function warnText(w, h, step = 64) {
  const d = divDetail(w, h, step)
  if (d.ok) return ''
  if (d.wOk) return `${h} 非${step}倍数`
  if (d.hOk) return `${w} 非${step}倍数`
  return `${w}、${h} 均非${step}倍数`
}

export function snapTo(v, step = 64) {
  const s = Number(step) || 64
  const n = Number(v) || 0
  if (n <= 0) return s
  return Math.max(s, Math.round(n / s) * s)
}

export function parseSizeString(s) {
  const str = String(s || '')
  const m = str.match(/(\d+)\s*[xX×]\s*(\d+)/)
  if (m) return { w: Number(m[1]), h: Number(m[2]) }
  if (/^\d+$/.test(str)) return { longEdge: Number(str) }
  return null
}

const _ASP = {
  '16:9': 16 / 9, '9:16': 9 / 16, '1:1': 1,
  '4:3': 4 / 3, '3:4': 3 / 4, '21:9': 21 / 9,
  '3:2': 3 / 2, '2:3': 2 / 3, '7:4': 7 / 4, '4:7': 4 / 7,
  '12:7': 12 / 7, '7:12': 7 / 12,
}

export function parseRatio(ratio) {
  const r = String(ratio || '').replace('：', ':')
  const a = _ASP[r]
  if (!a) return null
  const [x, y] = r.split(':').map(Number)
  return { ratio: r, value: a, x, y }
}

// 与后端 routers._resolve_t2i_size 同规则：width/height 直填 > "WxH" > 长边+比例 > 兜底
export function computeSize(resolution, ratio) {
  const parsed = parseSizeString(resolution)
  if (parsed && parsed.w != null && parsed.h != null) return { w: parsed.w, h: parsed.h }
  const longEdge = parsed ? parsed.longEdge : 1024
  const r = String(ratio || '').replace('：', ':')
  const a = _ASP[r]
  if (!a || !longEdge) return { w: 1024, h: 576 }
  if (a >= 1) return { w: longEdge, h: Math.max(64, Math.round(longEdge / a)) }
  return { w: Math.max(64, Math.round(longEdge * a)), h: longEdge }
}

// 分辨率计算器：给定短边或长边像素、比例、对齐步长，返回横屏与竖屏结果
export function calcResolution({ base, mode = 'short', ratio = '16:9', step = 64 }) {
  const r = parseRatio(ratio)
  if (!r || !base) return null
  const s = Number(step) || 64
  const b = Math.max(s, Number(base) || s)
  const { x, y } = r
  // 统一按横屏比例 x:y（x>=y）处理；若输入是竖屏比例（如 9:16），x/y 仍 <1，先转成横屏等价
  const landscapeRatio = x >= y ? x / y : y / x

  let landscape, portrait
  if (mode === 'short') {
    // 短边 = base
    const other = snapTo(b * landscapeRatio, s)
    landscape = { w: other, h: b }
    portrait = { w: b, h: other }
  } else {
    // 长边 = base
    const other = snapTo(b / landscapeRatio, s)
    landscape = { w: b, h: other }
    portrait = { w: other, h: b }
  }
  return {
    ratio: `${Math.max(x, y)}:${Math.min(x, y)}`,
    landscape,
    portrait,
    step: s,
  }
}

export function formatSizeTag(w, h) {
  return `${w}×${h}`
}

function _gcd(a, b) { return b ? _gcd(b, a % b) : a }

export function ratioLabel(w, h) {
  if (!w || !h) return ''
  const d = _gcd(w, h) || 1
  const a = w / d, b = h / d
  const COMMON = [[16, 9], [9, 16], [1, 1], [4, 3], [3, 4], [21, 9], [3, 2], [2, 3], [7, 4], [4, 7], [12, 7], [7, 12]]
  for (const [x, y] of COMMON) {
    if (Math.abs(a / b - x / y) < 0.01) return `${x}:${y}`
  }
  return `${a}:${b}`
}

/**
 * 从标签还原 preset：优先在预定义列表查找，未找到则按 "W×H" 解析构造。
 * 用于支持用户通过计算器/手动收藏的自定义尺寸显示在快速预设行。
 */
export function buildPresetFromLabel(label) {
  const found = findPresetByLabel(label)
  if (found) return found
  const parsed = parseSizeString(label)
  if (!parsed || parsed.w == null || parsed.h == null) return null
  return {
    label,
    w: parsed.w,
    h: parsed.h,
    ratio: ratioLabel(parsed.w, parsed.h),
  }
}

// 惰性创建：模块顶层不碰 localStorage，保证 node 下可纯逻辑 import 做单测
let _alignStore = null
/**
 * 对齐档位持久化状态：{ step: 64 }
 * 文生图/图生图三处共用同一个 localStorage key，切换一处全局生效。
 */
export function useAlignStep() {
  if (_alignStore) return _alignStore
  _alignStore = usePersistedState('wn_size_align_step', { step: 64 })
  return _alignStore
}

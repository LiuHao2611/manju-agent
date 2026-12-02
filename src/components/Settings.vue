<script setup>
import { reactive, ref, computed, watch, onBeforeUnmount, onMounted } from 'vue'
import { useConfirm } from '../composables/useConfirm'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useTheme } from '../composables/useTheme'
import { usePersistedState } from '../composables/usePersist'
import { setOrbSkin, ORB_SKINS, ORB_SKINS_CYBER } from '../composables/useDirectorOrb'
import { getSettings, updateSettings, getLocalModels, testModelConnection, post, get, getResourceCatalog, getConsistencyReadiness, deviceCapabilities, t2iOnlineModels, videoOnlineModels, reverseModels } from '../api'
import TemplateEditor from './TemplateEditor.vue'
import ModelManager from './ModelManager.vue'

const router = useRouter()
const LS_KEY = 'wn_settings'
const APP_PREFIX = 'wn_'
const APP_VERSION = 'v1.3.0'

// 配色主题（强调色）映射到 style.css 的 t-* 预设（与 useTheme 的 VALID_PRESETS 严格对齐）
// 每个预设 ⇄ 一个强调色，双向唯一，保证往返一致；'default' = 原始默认主题（不覆盖变量）。
const ACCENT_TO_PRESET = {
  default: 'default',
  pink: 'splice',
  blue: 'blue',
  green: 'green',
  orange: 'gradient',
  gray: 'gray',
  p5: 'p5',
  cyberpunk: 'cyberpunk',
  custom: 'custom',
}
const PRESET_TO_ACCENT = {
  default: 'default',
  splice: 'pink',
  blue: 'blue',
  green: 'green',
  gradient: 'orange',
  gray: 'gray',
  p5: 'p5',
  cyberpunk: 'cyberpunk',
  custom: 'custom',
}

const DEFAULT_OLLAMA_URL = 'http://127.0.0.1:11434'
const DEFAULT_COMFY_URL = 'http://127.0.0.1:8188'

// 各在线平台的中文标签（小页签展示）
const PLATFORM_LABELS = {
  volcano: '火山引擎',
  siliconflow: '硅基流动',
  dashscope: '阿里百炼',
  openai: 'OpenAI 兼容',
  hunyuan: '腾讯混元',
}
const LLM_PLATFORMS = ['volcano', 'siliconflow', 'dashscope', 'openai']
// 各用途支持的在线平台 + 默认 baseUrl + 默认模型（切平台 tab 时自动带入）
// model 字段仍持久化在 settings 中供实际调用，只是不在 UI 显式暴露（可于「高级」折叠手动改）
const PLATFORM_PRESETS = {
  create: {
    providers: LLM_PLATFORMS,
    defaultProvider: 'volcano',
    defaults: {
      volcano:     { baseUrl: 'https://ark.cn-beijing.volces.com/api/v3', model: 'doubao-seed-1-6-250615' },
      siliconflow: { baseUrl: 'https://api.siliconflow.cn/v1', model: 'Qwen/Qwen2.5-32B-Instruct' },
      dashscope:   { baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1', model: 'qwen-plus' },
      openai:      { baseUrl: 'https://api.openai.com/v1', model: 'gpt-4o-mini' },
    },
  },
  planning: {
    providers: LLM_PLATFORMS,
    defaultProvider: 'volcano',
    defaults: {
      volcano:     { baseUrl: 'https://ark.cn-beijing.volces.com/api/v3', model: 'doubao-seed-1-6-250615' },
      siliconflow: { baseUrl: 'https://api.siliconflow.cn/v1', model: 'Qwen/Qwen2.5-32B-Instruct' },
      dashscope:   { baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1', model: 'qwen-plus' },
      openai:      { baseUrl: 'https://api.openai.com/v1', model: 'gpt-4o-mini' },
    },
  },
  img: {
    providers: ['siliconflow', 'volcano', 'dashscope'],
    defaultProvider: 'siliconflow',
    defaults: {
      siliconflow: { baseUrl: 'https://api.siliconflow.cn/v1/images/generations', model: 'Qwen/Qwen-Image' },
      volcano:     { baseUrl: 'https://ark.cn-beijing.volces.com/api/v3/images/generations', model: 'doubao-seedream-4-5' },
      dashscope:   { baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1/images/generations', model: 'wanx-v1' },
    },
  },
  video: {
    providers: ['volcano', 'openai'],
    defaultProvider: 'volcano',
    defaults: {
      volcano: { baseUrl: 'https://ark.cn-beijing.volces.com/api/v3/contents/generations/tasks', model: 'doubao-seedance-1-0-pro-250528' },
      openai:  { baseUrl: 'https://api.openai.com/v1', model: 'sora-1.0' },
    },
  },
  canvas: {
    providers: ['volcano', 'siliconflow', 'dashscope'],
    defaultProvider: 'volcano',
    defaults: {
      volcano:     { baseUrl: 'https://ark.cn-beijing.volces.com/api/v3/images/generations', model: 'doubao-seedream-4-0-250828' },
      siliconflow: { baseUrl: 'https://api.siliconflow.cn/v1/images/generations', model: 'Qwen/Qwen-Image' },
      dashscope:   { baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1/images/generations', model: 'wanx-v1' },
    },
  },
}

const buildDefaultModelSettings = (existing = {}) => {
  const make = (kind) => {
    const ex = existing[kind] || {}
    const preset = PLATFORM_PRESETS[kind]
    const dp = preset.defaultProvider
    const isLLM = kind === 'create' || kind === 'planning'
    const base = {
      provider: ex.provider || 'local',
      local: {
        baseUrl: ex.local?.baseUrl || (isLLM ? DEFAULT_OLLAMA_URL : DEFAULT_COMFY_URL),
        model: ex.local?.model || (isLLM ? 'qwen2.5:7b' : (kind === 'video' ? 'ComfyUI 本地视频工作流' : 'ComfyUI SD1.5 本地')),
        ...(kind === 'video' ? { workflowPath: ex.local?.workflowPath || '' } : {}),
        ...(kind === 'img' ? { checkpoint: ex.local?.checkpoint || 'Realistic_Vision_V6.0_NV_B1_fp16.safetensors' } : {}),
      },
      online: {
        provider: ex.online?.provider || dp,
        baseUrl: ex.online?.baseUrl || preset.defaults[dp].baseUrl,
        apiKey: ex.online?.apiKey || '',
        model: ex.online?.model || preset.defaults[dp].model,
        visionModel: ex.online?.visionModel || '',  // 视觉理解模型（提示词反推用），留空=用 model
        connected: ex.online?.connected || false,   // 绿点状态：true=已连通 / 'err'=失败 / false=未测
        lastError: ex.online?.lastError || '',
      },
    }
    // 视频在线支持多个账号（链接 + Key），聚合到分镜编排「生成模型」下拉。
    // 旧版只有单一 online 配置，迁移为 onlineProviders[0]（主账号），保留 online 字段向后兼容。
    if (kind === 'video') {
      base.onlineProviders = ex.onlineProviders || [{
        id: 'vp-main',
        name: '主账号',
        provider: base.online.provider,
        baseUrl: base.online.baseUrl,
        apiKey: base.online.apiKey,
        connected: base.online.connected,
        lastError: base.online.lastError,
      }]
    }
    return base
  }
  return { create: make('create'), planning: make('planning'), video: make('video'), img: make('img'), canvas: make('canvas') }
}

const defaults = () => ({
  // 外观
  theme: 'dark',
  fontSize: 14,
  language: 'zh-CN',
  accent: 'p5',
  density: 'standard',
  orbSkin: 'sword', // 悬浮球化身皮肤（仅 P5 怪盗主题生效；random/sword/mask/tower/shackle/crown）
  // P5 二次强化：可单独开关的签名元素家族（默认全开；仅 accent==='p5' 时挂 html.p5ft-* 启用类）
  p5StyleTypes: ['dialog', 'banner', 'relic', 'button', 'key', 'texture', 'poster'],
  // AI 模型：本地/在线可切换 + 自定义路径（向后兼容旧字段）
  createModel: 'qwen2.5:7b',
  videoModel: 'ComfyUI 本地视频工作流',
  imgModel: 'ComfyUI SD1.5 本地',
  planningModel: 'qwen2.5:7b',
  modelSettings: buildDefaultModelSettings(),
  // ComfyUI 安装根目录（全局）。优先从 settings.comfy.root 读取，
  // 供后端 comfy_env.py 定位 models/ 与 output/。空值时回退到环境变量 MANJU_COMFY_ROOT。
  comfyRoot: '',
  // 存储
  storagePath: '%APPDATA%/wanneng-drama/',
  autoCleanupDays: 30,
  maxSizeGb: 50,
  mediaQuality: 'keep',
  // 网络（仅本地后端连接参数）
  apiHost: '127.0.0.1',
  apiPort: 7788,
  timeoutS: 120,
  concurrency: 2,
  // 通知
  desktopNotify: true,
  soundNotify: true,
  quietStart: '22:00',
  quietEnd: '08:00',
  notifyTask: true,
  notifySystem: true,
  // 备份
  autoBackup: true,
  backupKeepDays: 30,
  logRetentionDays: 90,
  // 本地资源消耗：5090 标准主机对标基准 + 电费单价（关联首页报表，后端 resource_energy 读取此配置）
  resourceEnergy: defaultResourceEnergy(),
})

const load = () => {
  try {
    const raw = localStorage.getItem(LS_KEY)
    if (raw) return { ...defaults(), ...JSON.parse(raw) }
  } catch (e) { /* 忽略损坏数据 */ }
  return defaults()
}

// 5090 标准主机对标配置默认值（与 server/resource_energy.py default_resource_config() 保持一致）
const defaultResourceEnergy = () => ({
  elec_price: 0.6,
  ref_host: {
    name: 'RTX 5090 标准主机',
    gpu_name: 'GeForce RTX 5090',
    gpu_tgp_w: 575,
    cpu_pl_w: 125,
    misc_w: 75,
    parts: [
      { kind: 'gpu', name: 'GeForce RTX 5090', price_yuan: 16500, life_years: 5, spec: '32GB GDDR7 · TGP 575W' },
      { kind: 'cpu', name: 'Core Ultra 9 285K', price_yuan: 3600, life_years: 6, spec: '8P+16E · PL1 125W' },
      { kind: 'ram', name: 'DDR5 6000 64GB', price_yuan: 1800, life_years: 10, spec: '6000MT/s ×2' },
      { kind: 'disk', name: 'PCIe 5.0 SSD 2TB', price_yuan: 2300, life_years: 5, tbw_tb: 2400, spec: 'TBW 2400TB' },
      { kind: 'board', name: 'Z890 主板', price_yuan: 2200, life_years: 7, spec: 'PCIe 5.0 ×16' },
      { kind: 'psu', name: '1000W 白金电源', price_yuan: 1300, life_years: 8, spec: '80PLUS Platinum' },
      { kind: 'cool', name: '360 水冷', price_yuan: 700, life_years: 5, spec: '' },
      { kind: 'case', name: '中塔机箱', price_yuan: 500, life_years: 10, spec: '' },
    ],
  },
})

const settings = reactive(load())
const { set: setTheme, setPreset, applyFontSize, applyDensity, hasCustomTheme } = useTheme()

// ===== 本地资源消耗：5090 标定主机配置（关联首页报表）=====
const partKindLabel = { gpu: '显卡 GPU', cpu: 'CPU 处理器', ram: '内存', disk: '硬盘 SSD', board: '主板', psu: '电源', cool: '散热', case: '机箱' }
const partHourly = (p) => Number(p.price_yuan || 0) / (Number(p.life_years || 1) * 8760)
const partFormula = (p) => {
  const base = `¥${Number(p.price_yuan || 0)} ÷ (${Number(p.life_years || 0)}年 × 8760h) = ¥${partHourly(p).toFixed(4)}/h`
  if (p.kind === 'disk') return base + `；写入损耗 = 写入TB ÷ TBW(${Number(p.tbw_tb || 0)}TB) × ¥${Number(p.price_yuan || 0)}`
  return base
}
const refHostPower = computed(() => {
  const rh = settings.resourceEnergy && settings.resourceEnergy.ref_host
  if (!rh) return 0
  return Number(rh.gpu_tgp_w || 0) + Number(rh.cpu_pl_w || 0) + Number(rh.misc_w || 0)
})
const refHostHourlyYuan = computed(() => {
  const rh = settings.resourceEnergy && settings.resourceEnergy.ref_host
  if (!rh || !Array.isArray(rh.parts)) return 0
  return rh.parts.reduce((s, p) => s + partHourly(p), 0)
})
const diskPrice = computed(() => {
  const rh = settings.resourceEnergy && settings.resourceEnergy.ref_host
  const d = rh && Array.isArray(rh.parts) && rh.parts.find(p => p.kind === 'disk')
  return d ? Number(d.price_yuan || 0) : 0
})
// 把后端/本地带回的 resourceEnergy 归一化为完整 8 部件结构，缺字段补默认，防止首页拿到残缺配置
const normalizeResourceEnergy = () => {
  const def = defaultResourceEnergy()
  const cur = settings.resourceEnergy
  if (!cur || !cur.ref_host || !Array.isArray(cur.ref_host.parts)) {
    settings.resourceEnergy = def
    return
  }
  if (typeof cur.elec_price !== 'number' || cur.elec_price <= 0) cur.elec_price = def.elec_price
  const rh = cur.ref_host
  for (const k of ['name', 'gpu_name']) if (typeof rh[k] !== 'string' || !rh[k]) rh[k] = def.ref_host[k]
  for (const k of ['gpu_tgp_w', 'cpu_pl_w', 'misc_w']) {
    const v = Number(rh[k]); rh[k] = isFinite(v) && v > 0 ? v : def.ref_host[k]
  }
  const byKind = {}
  for (const p of rh.parts) if (p && p.kind) byKind[p.kind] = p
  rh.parts = def.ref_host.parts.map(dp => {
    const sp = byKind[dp.kind] || {}
    const out = {
      kind: dp.kind,
      name: (typeof sp.name === 'string' && sp.name) ? sp.name : dp.name,
      price_yuan: isFinite(Number(sp.price_yuan)) ? Number(sp.price_yuan) : dp.price_yuan,
      life_years: isFinite(Number(sp.life_years)) && Number(sp.life_years) > 0 ? Number(sp.life_years) : dp.life_years,
      spec: (typeof sp.spec === 'string') ? sp.spec : dp.spec,
    }
    if (dp.kind === 'disk') out.tbw_tb = isFinite(Number(sp.tbw_tb)) && Number(sp.tbw_tb) > 0 ? Number(sp.tbw_tb) : dp.tbw_tb
    return out
  })
}
const resetResourceEnergy = () => {
  settings.resourceEnergy = defaultResourceEnergy()
  ElMessage.success('已恢复 5090 主机默认配置，记得点「保存设置」')
}
// 是否已保存自定义主题（控制设置页「自定义」色块是否可选；手册 T-2/T-3）
const customThemeSaved = ref(false)
onMounted(() => { customThemeSaved.value = hasCustomTheme() })

// 把旧版平面字段（createModel/planningModel/videoModel/imgModel）迁移到新版 modelSettings
const migrateLegacyModelSettings = () => {
  const ms = settings.modelSettings
  if (settings.createModel && !ms.create.local.model) {
    ms.create.local.model = settings.createModel
  }
  if (settings.planningModel && !ms.planning.local.model) {
    ms.planning.local.model = settings.planningModel
  }
  if (settings.videoModel && !ms.video.local.model) {
    ms.video.local.model = settings.videoModel
  }
  if (settings.imgModel && !ms.img.local.model) {
    ms.img.local.model = settings.imgModel
  }
  // 兼容此前可能只有 workflowPath 没有 model 的情况
  if (!ms.video.local.model && ms.video.local.workflowPath) {
    ms.video.local.model = ms.video.local.workflowPath
  }
}

// 模型来源/测试状态（connected 状态持久化在 settings.modelSettings[k].online.connected，本处只存运行时 loading/result）
const testStates = reactive({
  create: { loading: false, result: '' },
  planning: { loading: false, result: '' },
  video: { loading: false, result: '' },
  img: { loading: false, result: '' },
  canvas: { loading: false, result: '' },
})
// 「高级」折叠展开态（API 地址 + 模型名），默认收起
const advancedOpen = reactive({ create: false, planning: false, video: false, img: false, canvas: false })
const toggleAdvanced = (key) => { advancedOpen[key] = !advancedOpen[key] }

// 连通状态点：ok=绿 / err=红 / none=灰(未测) / na=本地模式(不显示)
function connState(key) {
  if (settings.modelSettings[key].provider !== 'online') return 'na'
  const c = settings.modelSettings[key].online.connected
  if (c === true) return 'ok'
  if (c === 'err') return 'err'
  return 'none'
}
function connTitle(key) {
  const s = connState(key)
  if (s === 'ok') return '在线连接已验证'
  if (s === 'err') return '上次连接失败：' + (settings.modelSettings[key].online.lastError || '未知错误')
  if (s === 'na') return '本地模式'
  return '未测试（点「测试」验证连通）'
}

// 视频多在线账号（链接+Key）的运行时状态与操作：聚合到分镜编排「生成模型」下拉
const vpState = reactive({})
function vpLoading(vp) { return (vpState[vp.id] && vpState[vp.id].loading) || false }
function genVpId() { return 'vp-' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6) }
function addVideoProvider() {
  const sec = settings.modelSettings.video
  if (!Array.isArray(sec.onlineProviders)) sec.onlineProviders = []
  const dp = PLATFORM_PRESETS.video.defaultProvider
  sec.onlineProviders.push({
    id: genVpId(),
    name: '附加账号' + (sec.onlineProviders.length + 1),
    provider: dp,
    baseUrl: PLATFORM_PRESETS.video.defaults[dp].baseUrl,
    apiKey: '',
    connected: false,
    lastError: '',
  })
}
function removeVideoProvider(idx) {
  settings.modelSettings.video.onlineProviders.splice(idx, 1)
}
async function testVideoProvider(vp) {
  if (!vpState[vp.id]) vpState[vp.id] = { loading: false }
  vpState[vp.id].loading = true
  vp.lastError = ''
  vp.connected = false
  try {
    const r = await videoOnlineModels({ provider: vp.provider, baseUrl: vp.baseUrl, apiKey: vp.apiKey })
    const models = (r && r.models) || []
    if (models.length) {
      vp.connected = true
    } else {
      vp.connected = 'err'
      vp.lastError = (r && r.note) ? String(r.note).slice(0, 120) : '未返回可用模型'
    }
  } catch (e) {
    vp.connected = 'err'
    vp.lastError = (e && e.message) ? String(e.message).slice(0, 120) : '连接失败'
  } finally {
    vpState[vp.id].loading = false
  }
}

// 在线图像生成可用模型列表
const onlineImgModels = ref([])
const onlineImgModelsLoading = ref(false)
const onlineImgModelsNote = ref('')

let onlineImgModelsTimer = null
async function loadOnlineImgModels(force = false, kind = 'img') {
  const cfg = settings.modelSettings?.[kind]?.online
  if (!cfg || !cfg.provider) return
  if (!force && onlineImgModels.value.length) return
  onlineImgModelsLoading.value = true
  onlineImgModelsNote.value = ''
  try {
    const r = await t2iOnlineModels({ provider: cfg.provider, baseUrl: cfg.baseUrl, apiKey: cfg.apiKey })
    let list = r.models || []
    if (cfg.model && !list.includes(cfg.model)) {
      list = [cfg.model, ...list]
    }
    onlineImgModels.value = list
    if (r.note) onlineImgModelsNote.value = r.note
    else if (r.source === 'fallback') onlineImgModelsNote.value = '已显示默认推荐模型，点击刷新可重新拉取'
  } catch (e) {
    onlineImgModelsNote.value = '模型列表拉取失败：' + (e.message || e)
  } finally {
    onlineImgModelsLoading.value = false
  }
}

// 最近使用模型（与 Txt2Img 共用一个 localStorage key, 按平台分组）
const recentOnlineModels = usePersistedState('wn_online_recent_models', {})
function recordRecentOnlineModel(provider, model) {
  if (!provider || !model) return
  // usePersistedState 返回 reactive 对象而非 ref，禁止 .value 访问
  // （.value 为 undefined，读取 [provider] 会抛 TypeError —— 曾导致
  // 「保存成功却 toast 后端保存失败」的假失败，2026-09-05 修复）
  const cur = recentOnlineModels[provider] || []
  const next = [model, ...cur.filter(x => x !== model)].slice(0, 6)
  recentOnlineModels[provider] = next
}
const onlineImgModelGroups = (kind = 'img') => {
  const cfg = settings.modelSettings?.[kind]?.online
  const provider = cfg?.provider || ''
  const all = onlineImgModels.value || []
  const allSet = new Set(all)
  const merged = [...all]
  const cur = cfg?.model || ''
  if (cur && !allSet.has(cur)) { merged.push(cur); allSet.add(cur) }
  const recent = ((recentOnlineModels[provider]) || []).filter(m => merged.includes(m))
  const rest = merged.filter(m => !recent.includes(m))
  return { recent, rest }
}

// 平台切换：自动填默认 baseUrl + 模型，并重置连通状态（覆盖 4 种用途）
for (const kind of ['create', 'planning', 'video', 'img', 'canvas']) {
  watch(() => settings.modelSettings[kind].online.provider, (val, old) => {
    if (!val || val === old) return
    const preset = PLATFORM_PRESETS[kind]
    if (!preset.providers.includes(val)) return
    const cur = settings.modelSettings[kind].online.baseUrl || ''
    const oldDefault = preset.defaults[old]?.baseUrl || ''
    const newDefault = preset.defaults[val].baseUrl
    if (!cur || cur === oldDefault) {
      settings.modelSettings[kind].online.baseUrl = newDefault
    }
    const curModel = settings.modelSettings[kind].online.model || ''
    const oldModelDefault = preset.defaults[old]?.model || ''
    if (!curModel || curModel === oldModelDefault) {
      settings.modelSettings[kind].online.model = preset.defaults[val].model
    }
    // 平台变了 → 旧连通状态失效
    settings.modelSettings[kind].online.connected = false
    settings.modelSettings[kind].online.lastError = ''
    if (kind === 'img') { loadOnlineImgModels(true, 'img'); loadSettingsVisionModels() }
    if (kind === 'canvas') { loadOnlineImgModels(true, 'canvas') }
    if (kind === 'video') loadOnlineVideoModels(true)
  })
}

// API 地址 / Key 变化时（去抖）自动重新拉取模型列表
watch([() => settings.modelSettings?.img?.online?.baseUrl, () => settings.modelSettings?.img?.online?.apiKey], () => {
  if (onlineImgModelsTimer) clearTimeout(onlineImgModelsTimer)
  onlineImgModelsTimer = setTimeout(() => loadOnlineImgModels(true), 800)
})

// 视觉理解模型下拉（反推阶段1 用）：复用 /t2i/reverse/models 的 vision_models，
// 与图生图反推页同源，保证「设置里选的」和「反推页用的」完全一致。
const settingsVisionModels = ref([])
const settingsVisionLoading = ref(false)
async function loadSettingsVisionModels() {
  settingsVisionLoading.value = true
  try {
    const r = await reverseModels()
    const list = (r && r.vision_models) || []
    const cur = settings.modelSettings?.img?.online?.visionModel || settings.modelSettings?.create?.online?.visionModel || ''
    const merged = cur && !list.includes(cur) ? [cur, ...list] : list
    settingsVisionModels.value = merged
  } catch (e) {
    settingsVisionModels.value = []
  } finally {
    settingsVisionLoading.value = false
  }
}

// 在线视频生成可用模型列表
const onlineVideoModels = ref([])
const onlineVideoModelsLoading = ref(false)
const onlineVideoModelsNote = ref('')

let onlineVideoModelsTimer = null
async function loadOnlineVideoModels(force = false) {
  const providers = settings.modelSettings?.video?.onlineProviders
  const cfg = (Array.isArray(providers) && providers[0]) ? providers[0] : settings.modelSettings?.video?.online
  if (!cfg || !cfg.provider) return
  if (!force && onlineVideoModels.value.length) return
  onlineVideoModelsLoading.value = true
  onlineVideoModelsNote.value = ''
  try {
    const r = await videoOnlineModels({ provider: cfg.provider, baseUrl: cfg.baseUrl, apiKey: cfg.apiKey })
    let list = r.models || []
    const model = settings.modelSettings?.video?.online?.model
    if (model && !list.includes(model)) {
      list = [model, ...list]
    }
    onlineVideoModels.value = list
    if (r.note) onlineVideoModelsNote.value = r.note
    else if (r.source === 'fallback') onlineVideoModelsNote.value = '已显示默认推荐模型，点击刷新可重新拉取'
  } catch (e) {
    onlineVideoModelsNote.value = '模型列表拉取失败：' + (e.message || e)
  } finally {
    onlineVideoModelsLoading.value = false
  }
}

watch([
  () => settings.modelSettings?.video?.onlineProviders?.[0]?.baseUrl ?? settings.modelSettings?.video?.online?.baseUrl,
  () => settings.modelSettings?.video?.onlineProviders?.[0]?.apiKey ?? settings.modelSettings?.video?.online?.apiKey,
], () => {
  if (onlineVideoModelsTimer) clearTimeout(onlineVideoModelsTimer)
  onlineVideoModelsTimer = setTimeout(() => loadOnlineVideoModels(true), 800)
})

const MODEL_LABELS = {
  create:  { name: '默认创作模型', desc: '剧本 / 对话生成' },
  planning: { name: '默认策划模型', desc: '剧情结构 / 长上下文' },
  video:   { name: '默认视频模型', desc: '文生视频' },
  img:     { name: '默认文生图', desc: '图像生成' },
  canvas:  { name: '自由画布生图', desc: '自由画布 / 节点生图（8765）' },
}

const refreshLocalLLMLists = () => {
  // 用 settings 中配置的 Ollama 地址拉取模型；失败则保持现有 fallback
  const baseUrl = settings.modelSettings?.create?.local?.baseUrl || DEFAULT_OLLAMA_URL
  getLocalModels().then(models => {
    if (Array.isArray(models) && models.length) {
      localLLMs.value = models
      localPlanningModels.value = models
    }
  }).catch(() => {})
}

// API Key 失焦后去抖自动测试（仅在线模式、且尚未连通时才触发）
const autoTestTimers = {}
const scheduleAutoTest = (key) => {
  if (autoTestTimers[key]) clearTimeout(autoTestTimers[key])
  autoTestTimers[key] = setTimeout(() => {
    const cfg = settings.modelSettings[key]
    if (cfg.provider !== 'online') return
    if (!cfg.online.baseUrl || !cfg.online.apiKey) return
    if (cfg.online.connected === true) return
    runModelTest(key)
  }, 800)
}

const runModelTest = async (key) => {
  // 让当前聚焦的输入框/下拉先失焦，确保 allow-create/filterable 的 el-select 值已同步到 v-model
  if (typeof document !== 'undefined' && document.activeElement) {
    document.activeElement.blur()
  }
  // 等待 Vue 更新一次 tick
  await new Promise(r => setTimeout(r, 50))
  const st = testStates[key]
  const cfg = settings.modelSettings[key]
  // 测试前先清除旧状态
  cfg.online.connected = false
  cfg.online.lastError = ''
  st.loading = true
  st.result = ''
  try {
    const payload = {
      kind: key,
      provider: cfg.provider,
      local: cfg.local,
      online: cfg.online,
    }
    const res = await testModelConnection(payload)
    // 注：api.js 已在中间层解包 {code, data, message} 信封，所以 res 本身就是 data：{ok, message}
    if (res?.ok) {
      cfg.online.connected = true
      cfg.online.lastError = ''
      st.result = `连接成功：${res.message || ''}`
      ElMessage.success(st.result)
      persist()  // 连通状态立即持久化，刷新后仍亮绿灯
    } else {
      cfg.online.connected = 'err'
      cfg.online.lastError = res?.message || '未知错误'
      st.result = `连接失败：${cfg.online.lastError}`
      ElMessage.error(st.result)
      persist()
    }
  } catch (e) {
    cfg.online.connected = 'err'
    cfg.online.lastError = e.message || String(e)
    st.result = `测试异常：${cfg.online.lastError}`
    ElMessage.error(st.result)
    persist()
  } finally {
    st.loading = false
  }
}

const persist = () => {
  try { localStorage.setItem(LS_KEY, JSON.stringify({ ...settings })) } catch (e) {}
}
// 注：不再用 watch(settings, persist, {deep:true}) 全局自动保存 —— 否则「保存设置」按钮形同虚设。
// 主题/强调色由下方 apply watch 实时生效并持久化（符合用户预期）；
// 其余设置仅在点击「保存设置」时经 saveAll() 落盘（localStorage + 后端），使按钮成为真实闸门。
watch(() => settings.theme, setTheme)
watch(() => settings.accent, (v) => {
  const preset = ACCENT_TO_PRESET[v] ?? 'default'
  setPreset(preset)
})
// 字号 / 密度 / 语言：实时预览（直接作用于 DOM），持久化仍由「保存设置」统一落盘
watch(() => settings.fontSize, (v) => applyFontSize(v), { immediate: true })
watch(() => settings.density, (v) => applyDensity(v), { immediate: true })
watch(() => settings.language, (v) => { document.documentElement.lang = v || 'zh-CN' }, { immediate: true })
// P5 二次强化：accent 切换 / 勾选变化 → 同步 html.p5ft-* 启用类
watch(() => settings.accent, () => applyP5StyleTypes())
watch(() => settings.p5StyleTypes, () => applyP5StyleTypes(), { deep: true })

// 悬浮球皮肤：即时生效 + 即时持久（与配色主题一致，避免进入项目后被 initOrbSkinFromStorage 读回旧值）
const applyOrbSkin = (key) => {
  settings.orbSkin = key
  setOrbSkin(key)
  try { localStorage.setItem(LS_KEY, JSON.stringify({ ...settings })) } catch (e) {}
}
// P5 二次强化：签名元素家族（仅 accent==='p5' 时挂 html.p5ft-* 启用类，对应 style.css 的 html.t-p5.p5ft-* 门控）
const P5_FT_KEYS = ['dialog', 'banner', 'relic', 'button', 'key', 'texture', 'poster']
const P5_STYLE_TYPES = [
  { key: 'dialog', label: '对话框（4 变体）', desc: '云朵气泡 / 姓名+主气泡 / 斜切编号条 / 撕纸边，导演 Agent 发言与系统消息的漫画容器' },
  { key: 'banner', label: '双层错位横幅', desc: '白底黑字(半色调) + 黑底白字(网格) 上下错位斜切，区块标题带 / 功能路牌' },
  { key: 'relic', label: '信物徽章', desc: '多层嵌套菱形宝石（纸白/绯红/白核心）+ 辉光呼吸，任务完成 / 成就 / 秘宝' },
  { key: 'button', label: '按钮家族', desc: '贴纸按钮 / 描边图标按钮 / 快捷键组 / 异形倒计时条' },
  { key: 'key', label: '快捷键标签', desc: '白框黑底快捷键标签框（LSHIFT / TAB / 1 等），编辑器与导演面板提示' },
  { key: 'texture', label: '锯齿纹理带', desc: '页脚 / 面板底缘 / 空状态底部的漫画印刷感锯齿带' },
  { key: 'poster', label: '描边大标题', desc: '白字 + 黑描边 + 绯红硬影 + 倾斜的强化页头 / 空状态大标题' },
]
// 把 settings.p5StyleTypes 同步为 html 上的 p5ft-* 启用类；非 P5 主题清空（双保险，CSS 还需 html.t-p5）
function applyP5StyleTypes() {
  const html = document.documentElement
  P5_FT_KEYS.forEach((k) => html.classList.remove('p5ft-' + k))
  if (settings.accent === 'p5') {
    ;(settings.p5StyleTypes || []).forEach((k) => html.classList.add('p5ft-' + k))
  }
}
// 悬浮球皮肤列表主题感知（手册 §9.3）：夜城→赛博四件套；P5→怪盗四件套；其他主题→空（隐藏）
const orbSkins = computed(() => {
  if (settings.accent === 'cyberpunk') return ORB_SKINS_CYBER
  if (settings.accent === 'p5') return ORB_SKINS
  return []
})

const saveAll = async () => {
  // 视频在线配置已迁移为 onlineProviders 列表（第一项为主账号）。
  // 保存前把主账号同步回 video.online，保证后端旧代码、模型下拉等读取一致。
  const videoSec = settings.modelSettings?.video
  const primaryVp = videoSec?.onlineProviders?.[0]
  if (videoSec && primaryVp) {
    videoSec.online = videoSec.online || {}
    if (primaryVp.provider !== undefined) videoSec.online.provider = primaryVp.provider
    if (primaryVp.baseUrl !== undefined) videoSec.online.baseUrl = primaryVp.baseUrl
    if (primaryVp.apiKey !== undefined) videoSec.online.apiKey = primaryVp.apiKey
    if (primaryVp.connected !== undefined) videoSec.online.connected = primaryVp.connected
    if (primaryVp.lastError !== undefined) videoSec.online.lastError = primaryVp.lastError
  }
  persist()
  try {
    // 同步旧字段，保证旧代码读取 createModel 等仍有效
    settings.createModel = settings.modelSettings.create.local.model
    settings.planningModel = settings.modelSettings.planning.local.model
    settings.videoModel = settings.modelSettings.video.local.model
    settings.imgModel = settings.modelSettings.img.local.model
    // 把前端 comfyRoot 映射到后端 settings 键 comfy.root，供 comfy_env.py 读取
    const payload = { ...settings }
    payload['comfy.root'] = payload.comfyRoot || ''
    delete payload.comfyRoot
    await updateSettings(payload)
    const imgCfg = settings.modelSettings?.img?.online
    if (imgCfg?.provider && imgCfg?.model) recordRecentOnlineModel(imgCfg.provider, imgCfg.model)
    ElMessage.success('设置已保存到本地与后端')
  } catch (e) {
    console.error('[settings] saveAll fail:', e)
    ElMessage.warning('后端保存失败：' + ((e && e.message) || e))
  }
}

// ============= 在线 LLM（火山引擎 ARK · DeepSeek，全局唯一来源） =============
// 供「创意工坊·看图触发 / 从图到故事 / 灵感触发」等所有在线 LLM 调用使用。
// 2026-09-05 收敛：key/model/baseUrl 只写入 modelSettings.create.online（设置页唯一真相源），
// 后端 routers.py._creative_online_llm / _creative_extras._extras_online_llm 均读此处。
// 禁止再写 ark.api_key 这类私有 dotted key（同一 key 多处存储，后端已不再读取）。
// URL 硬编码火山引擎：baseUrl = https://ark.cn-beijing.volces.com/api/v3
const ARK_CHAT_BASE = 'https://ark.cn-beijing.volces.com/api/v3'
const llmApiKey = ref('')
const llmModel = ref('deepseek-v4-flash-ga-260731')
// 视觉模型（看图用）：看图灵感 / 从图到故事 / 工作台「看图」模式走它。
// 2026-09-16 实测：纯文本模型（glm 等）对带图请求不会返回，直到读超时；
// 故单独留一个模型位，留空则回退上面的文本模型（同一模型本身支持视觉时无需填）。
const llmVisionModel = ref('')
const llmTesting = ref(false)
const llmTestState = ref('')  // '' | 'ok' | 'err'
const llmTestMsg = ref('')

async function saveLlmOnline(showToast) {
  try {
    const ms = JSON.parse(JSON.stringify(settings.modelSettings || {}))
    ms.create = ms.create || {}
    ms.create.online = {
      ...(ms.create.online || {}),
      provider: 'volcano',
      baseUrl: ARK_CHAT_BASE,
      apiKey: llmApiKey.value,
      model: llmModel.value || 'deepseek-v4-flash-ga-260731',
      visionModel: llmVisionModel.value || '',
    }
    await updateSettings({ modelSettings: ms })
    settings.modelSettings = ms
    if (showToast) ElMessage.success('在线 LLM 配置已保存')
  } catch (e) {
    console.error('[settings] saveLlmOnline fail:', e)
    ElMessage.warning('在线 LLM 配置保存失败：' + (e.message || e))
  }
}

async function testLlmOnline() {
  if (!llmApiKey.value) {
    ElMessage.warning('请先填写 API Key')
    return
  }
  // 先落库再测，保证后端 settings 已读到最新值（testModelConnection 走 settings）
  await saveLlmOnline(false)
  llmTesting.value = true
  llmTestState.value = ''
  llmTestMsg.value = ''
  try {
    const r = await testModelConnection({
      kind: 'create',
      provider: 'online',
      online: {
        apiKey: llmApiKey.value,
        baseUrl: ARK_CHAT_BASE,
        model: llmModel.value || 'deepseek-v4-flash-ga-260731',
      },
    })
    if (r && r.ok) {
      llmTestState.value = 'ok'
      llmTestMsg.value = r.message || ''
    } else {
      llmTestState.value = 'err'
      llmTestMsg.value = (r && r.message) || '连接失败'
    }
  } catch (e) {
    llmTestState.value = 'err'
    llmTestMsg.value = (e && e.message) || String(e)
  } finally {
    llmTesting.value = false
  }
}

// 真实清除本应用 localStorage
const clearCache = () => {
  const keys = []
  for (let i = 0; i < localStorage.length; i++) {
    const k = localStorage.key(i)
    if (k && k.startsWith(APP_PREFIX)) keys.push(k)
  }
  keys.forEach(k => localStorage.removeItem(k))
  Object.assign(settings, defaults())
  ElMessage.warning('已清理本地缓存，所有偏好设置已恢复默认，记得点「保存设置」重新落盘')
}

// 导出当前设置（及部分运行信息）为 JSON
const exportData = () => {
  const payload = {
    exportedAt: new Date().toISOString(),
    version: APP_VERSION,
    settings: { ...settings },
    userAgent: navigator.userAgent,
  }
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = 'manju_settings_' + Date.now() + '.json'
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
  ElMessage.success('已导出设置到本地 JSON')
}

// 本地备份：导出设置 JSON（个人版无云端备份，以本地导出作为备份补偿）
const backupNow = () => {
  const payload = {
    backupAt: new Date().toISOString(),
    version: APP_VERSION,
    settings: { ...settings },
  }
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = 'manju_backup_' + Date.now() + '.json'
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
  ElMessage.success('已创建本地备份文件')
}

// 一键重构前端：调用后端 /system/rebuild-frontend 执行 build_frontend.sh
const rebuildIng = ref(false)
const rebuildResult = ref(null)   // { success, exit_code, busy, output } | null
const reloadPage = () => location.reload()
const rebuildFrontend = async () => {
  const confirm = useConfirm().open
  if (!await confirm({ title: '重建前端', message: '将重新构建整个前端（执行 vite build，约 15–30 秒）。构建期间页面可能短暂不可用，完成后请刷新页面。是否继续？', danger: true })) return
  rebuildIng.value = true
  rebuildResult.value = null
  try {
    const r = await post('/system/rebuild-frontend', {}, { timeout: 180000 })
    rebuildResult.value = r
    if (r && r.success) {
      ElMessage.success('前端重构完成，请刷新页面以加载新版本')
    } else if (r && r.busy) {
      ElMessage.warning(r.output || '已有构建任务在执行')
    } else {
      ElMessage.error('前端重构失败（详见下方输出）')
    }
  } catch (e) {
    rebuildResult.value = { success: false, exit_code: -1, output: (e && e.message) || String(e) }
    ElMessage.error('前端重构请求失败：' + ((e && e.message) || e))
  } finally {
    rebuildIng.value = false
  }
}

// 完整构建日志查看抽屉：后端只返回最后 4000 字符给前端实时展示，
// 完整日志落盘在 .tmp/logs/rebuild_frontend.log，本组方法负责拉取/展示/下载完整版。
const logDialogVisible = ref(false)
const rebuildLogContent = ref('')
const rebuildLogLoading = ref(false)
const rebuildLogMeta = ref(null)  // { exists, path, size, mtime } | null
const apiBase = computed(() => {
  // 优先读 settings.apiHost/apiPort，否则回退 window.location.origin（被 web_app 反代 /api/v1）
  const h = settings.apiHost || window.location.hostname || '127.0.0.1'
  const p = settings.apiPort || (window.location.port || '')
  const port = p ? ':' + p : ''
  return (settings.apiBase || ('http://' + h + port))
})
async function openRebuildLog() {
  logDialogVisible.value = true
  await refreshRebuildLog()
}
async function refreshRebuildLog() {
  rebuildLogLoading.value = true
  try {
    const r = await get('/system/rebuild-frontend/log')
    const d = (r && typeof r === 'object' && r.data) ? r.data : (r || {})
    rebuildLogContent.value = d.content || ''
    rebuildLogMeta.value = d.exists ? { path: d.path, size: d.size, mtime: d.mtime } : null
  } catch (e) {
    rebuildLogContent.value = '读取日志失败：' + ((e && e.message) || e)
    rebuildLogMeta.value = null
  } finally {
    rebuildLogLoading.value = false
  }
}
function downloadRebuildLog() {
  // 用后端 ?download=1 触发 FileResponse 附件下载（绕过前端跨域/JSON 包装）
  window.open(apiBase.value + '/api/v1/system/rebuild-frontend/log?download=1', '_blank')
}
function fmtLogTime(ms) {
  if (!ms) return '-'
  try { return new Date(ms).toLocaleString() } catch { return '-' }
}
function fmtLogSize(bytes) {
  if (!bytes && bytes !== 0) return '-'
  if (bytes < 1024) return bytes + ' B'
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB'
  return (bytes / 1024 / 1024).toFixed(2) + ' MB'
}

// 真实网络测速：ping 本地后端 /health
const speedProgress = ref(0)
const speedIng = ref(false)
const speedResult = ref('')
let timer = null
const PING_COUNT = 5
const runSpeedTest = async () => {
  if (speedIng.value) return
  speedIng.value = true
  speedProgress.value = 0
  speedResult.value = ''
  const latencies = []
  const baseUrl = `http://${settings.apiHost}:${settings.apiPort}`
  for (let i = 0; i < PING_COUNT; i++) {
    const start = performance.now()
    try {
      await fetch(baseUrl + '/api/v1/health', { method: 'GET', cache: 'no-store' })
      latencies.push(Math.round(performance.now() - start))
    } catch (e) {
      latencies.push(null)
    }
    speedProgress.value = Math.round(((i + 1) / PING_COUNT) * 100)
    await new Promise(r => setTimeout(r, 180))
  }
  speedIng.value = false
  const valid = latencies.filter(x => x !== null)
  if (!valid.length) {
    speedResult.value = '无法连接到本地后端，请检查 API 服务器地址'
    ElMessage.error(speedResult.value)
  } else {
    const avg = Math.round(valid.reduce((a, b) => a + b, 0) / valid.length)
    const min = Math.min(...valid)
    const max = Math.max(...valid)
    speedResult.value = `平均延迟 ${avg}ms / 最低 ${min}ms / 最高 ${max}ms`
    ElMessage.success(speedResult.value)
  }
}
onBeforeUnmount(() => { if (timer) clearInterval(timer) })

onMounted(async () => {
  // 拉取本地 Ollama 模型列表，填充创作/策划模型下拉
  try {
    const models = await getLocalModels()
    if (Array.isArray(models) && models.length) {
      localLLMs.value = models
      localPlanningModels.value = models
    }
  } catch (e) {
    // 保持 fallback 静态列表
  }

  // 同步后端保存的设置（本地主题/主题色选择优先）
  try {
    const backend = await getSettings()
    if (backend && typeof backend === 'object') {
      const preserved = { theme: settings.theme, accent: settings.accent }
      Object.assign(settings, backend)
      settings.theme = preserved.theme
      const validAccents = accents.map(a => a.key)
      settings.accent = validAccents.includes(backend.accent) ? backend.accent : preserved.accent
      // 同步后端独立配置项：comfy.root 为 ComfyUI 安装根目录，需映射到前端 comfyRoot
      settings.comfyRoot = backend?.settings?.['comfy.root'] || settings.comfyRoot || ''
      // 全局预设（manju_theme）为全站统一基线：以启动期已由 useTheme 应用的 html.t-* 为准，
      // 并将 accent 选择器对齐到它。无 t-* 类 = 显式「默认」预设（original）。
      const _presetClass = [...document.documentElement.classList].find((c) => c.startsWith('t-'))
      const _globalPreset = _presetClass ? _presetClass.slice(2) : 'default'
      settings.accent = PRESET_TO_ACCENT[_globalPreset] || settings.accent
      // 自定义主题未保存时，不允许落入 custom（色块应置灰）
      if (settings.accent === 'custom' && !customThemeSaved.value) settings.accent = 'p5'
      setPreset(_globalPreset === 'custom' && !customThemeSaved.value ? 'p5' : _globalPreset)
    }
  } catch (e) {
    console.warn('settings backend failed, use local', e.message)
  }

  // 归一化 5090 主机配置（保证 8 部件完整结构，关联首页报表）
  normalizeResourceEnergy()

  // P5 二次强化：按当前 accent 同步 html.p5ft-* 启用类（默认全开）
  applyP5StyleTypes()

  // 初始化 AI 模型配置：优先用后端 modelSettings，不存在则从旧字段迁移
  settings.modelSettings = buildDefaultModelSettings(settings.modelSettings || {})
  migrateLegacyModelSettings()

  // 初始化「在线 LLM」全局配置（唯一来源：modelSettings.create.online）
  const _onl = (settings.modelSettings && settings.modelSettings.create
    && settings.modelSettings.create.online) || {}
  llmApiKey.value = _onl.apiKey || ''
  llmModel.value = _onl.model || 'deepseek-v4-flash-ga-260731'
  llmVisionModel.value = _onl.visionModel || ''

  // 为本地 Ollama 模型选择器填充列表
  refreshLocalLLMLists()

  // 在线图像生成：填充模型下拉
  loadOnlineImgModels(false)
  // 反推视觉模型下拉
  loadSettingsVisionModels()

  // M1/M2：加载能力维度 + 资源注册表（能力维度声明 + 首尾帧分级）
  loadCapabilityCatalog()
  // P1 M3/M5：权重前置诚实探测（四杠杆所需权重就绪状态）
  loadWeightReadiness()
  // 多设备兼容：探测本机算力（GPU / 显存），诚实告知图像/视频生成可行性
  loadDeviceCaps()
})

// 设备算力探测与能力分级（用户诉求：多设备兼容，不止适配 1660Ti）
// 1660Ti 仅 6GB 显存 → 图像生成可行、视频生成不可行；前端如实展示，避免误导。
const deviceCaps = ref(null)   // { cuda_available, gpu_name, vram_total_mb, vram_total_gb, capabilities, video_gen_reason, recommendation }
const deviceLoading = ref(false)
async function loadDeviceCaps() {
  deviceLoading.value = true
  try {
    deviceCaps.value = await deviceCapabilities()
  } catch (e) {
    console.warn('device/capabilities failed', e && e.message)
    deviceCaps.value = { cuda_available: false, capabilities: { image_generation: false, video_generation: false }, video_gen_reason: '设备探测失败', recommendation: '' }
  } finally {
    deviceLoading.value = false
  }
}

// ---- M1/M2 能力维度 + 资源注册表（模型无关）----
const capabilityDimensions = ref([])   // 6 个能力维度（key/name/implementer/declare）
const resourceCatalog = ref(null)      // 资源清单（models/loras/ip_adapters/controlnets）
const catalogLoading = ref(false)
const catalogOnline = ref(false)

async function loadCapabilityCatalog() {
  catalogLoading.value = true
  try {
    const r = await getResourceCatalog()
    capabilityDimensions.value = (r && r.capability_dimensions) || []
    resourceCatalog.value = r || null
    catalogOnline.value = !!(r && r.online)
  } catch (e) {
    console.warn('resource/catalog failed', e.message)
    capabilityDimensions.value = []
    resourceCatalog.value = null
    catalogOnline.value = false
  } finally {
    catalogLoading.value = false
  }
}

// P1 M3/M5 权重前置诚实探测：四杠杆所需权重就绪状态
// 缺失时红色"缺失" + 缺失文件名/错误明细，避免静默降级成"无锁脸"。
const weightReadiness = ref(null)   // { weights:{ipadapter,clip_vision,controlnet,insightface}, all_ready, missing:[{name,error}] }
const weightLoading = ref(false)
const WEIGHT_LABELS = {
  ipadapter: 'IP-Adapter 权重',
  clip_vision: 'CLIP Vision 权重',
  controlnet: 'ControlNet 权重',
  insightface: 'InsightFace（人脸引擎）',
}
function weightStatus(name) {
  const w = weightReadiness.value
  if (!w || !w.weights) return 'unknown'
  return w.weights[name] ? 'ready' : 'missing'
}
function weightError(name) {
  const w = weightReadiness.value
  if (!w) return ''
  const m = (w.missing || []).find((x) => x.name === name)
  return m ? m.error : ''
}
async function loadWeightReadiness() {
  weightLoading.value = true
  try {
    weightReadiness.value = await getConsistencyReadiness()
  } catch (e) {
    console.warn('consistency/readiness failed', e && e.message)
    weightReadiness.value = { weights: {}, all_ready: false, missing: [] }
  } finally {
    weightLoading.value = false
  }
}

// 资源清单分区（与 /resource/catalog 返回键严格对齐）
const capBuckets = [
  { key: 'models', label: '模型 / 视频底模' },
  { key: 'ip_adapters', label: 'IP-Adapter' },
  { key: 'controlnets', label: 'ControlNet' },
  { key: 'loras', label: 'LoRA' },
]

// 声明参数值 / 首尾帧分级 格式化
function fmtVal(v) {
  if (v === null || v === undefined) return '—'
  if (typeof v === 'object') {
    try { return JSON.stringify(v) } catch (e) { return String(v) }
  }
  return String(v)
}

function faInterp(item) {
  const fa = item.frame_anchor_grading || (item.capabilities && item.capabilities.frame_anchor)
  return !!(fa && fa.interpolation)
}

const checkUpdate = () => ElMessage(`当前版本 ${APP_VERSION} · 个人本地版通过 Git/版本管理器更新`)
const goHelp = () => router.push('/help')
const resetSettings = () => {
  Object.assign(settings, defaults())
  ElMessage.success('已恢复默认设置')
}

// 本地模型选项（Ollama 列表会从 /models/local 动态拉取；ComfyUI 保持静态常用项 + 可自定义输入）
const localLLMs = ref(['qwen3.5:latest', 'qwen2.5:7b', 'llama3.1:8b', '本地 Ollama 模型'])
const localPlanningModels = ref(['qwen3.5:latest', 'qwen2.5:7b', 'llama3.1:8b', '本地 Ollama 模型'])
const comfyVideoModels = ['ComfyUI 本地视频工作流', '本地 FFmpeg 合成']
const comfyImgModels = ['ComfyUI SD1.5 本地', 'ComfyUI SDXL 本地']
const accents = [
  { key: 'default', label: '默认(原始紫)', color: '#8a5cff' },
  { key: 'pink', label: '粉紫拼接', color: '#ff4d8d' },
  { key: 'blue', label: '商务蓝', color: '#4d9fff' },
  { key: 'green', label: '清新绿', color: '#3ddc84' },
  { key: 'orange', label: '暖橙渐变', color: '#ff7a45' },
  { key: 'gray', label: '灰阶', color: '#9aa3b2' },
  { key: 'p5', label: 'P5 怪盗', color: '#E4002B' },
  { key: 'cyberpunk', label: '夜城 HUD', color: 'linear-gradient(135deg,#FEE100 0 50%,#00F0FF 50% 100%)' },
  { key: 'custom', label: '自定义', color: 'conic-gradient(#E4002B,#FEE100,#00F0FF)', custom: true },
]
const hotkeys = [
  { k: 'Ctrl + S', d: '保存当前编辑' }, { k: 'Ctrl + Z', d: '撤销' },
  { k: 'F11', d: '全屏' }, { k: 'Ctrl + 1~9', d: '切换主导航' },
]
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1 class="p5-title">设置</h1>
        <span class="muted">偏好会保存在本机浏览器与后端，刷新后仍生效（个人版·本地）</span>
      </div>
      <el-button type="primary" @click="saveAll">保存设置</el-button>
    </div>

    <el-tabs type="border-card" class="set-tabs">
      <!-- 外观 -->
      <el-tab-pane label="外观">
        <div class="field"><label>明暗模式</label>
          <el-radio-group v-model="settings.theme">
            <el-radio value="light">浅色</el-radio>
            <el-radio value="dark">深色</el-radio>
            <el-radio value="auto">跟随系统</el-radio>
          </el-radio-group>
          <span class="muted">（与下方「配色主题」相互独立：明暗控制深/浅底，配色控制主色系）</span>
        </div>
        <div class="field"><label>字体大小</label>
          <el-slider v-model="settings.fontSize" :min="12" :max="20" show-input style="max-width:320px" />
          <span class="muted">{{ settings.fontSize }}px（全站生效，保存后持久）</span>
        </div>
        <div class="field"><label>语言</label>
          <el-select v-model="settings.language" style="max-width:220px">
            <el-option label="简体中文" value="zh-CN" />
            <el-option label="English" value="en" />
          </el-select>
        </div>
        <div class="field" style="align-items:flex-start"><label>配色主题</label>
          <div class="accents">
            <template v-for="a in accents" :key="a.key">
              <el-tooltip v-if="a.custom && !customThemeSaved" content="请先在「页面自定义」中保存主题" placement="top">
                <button type="button" class="ac-item locked" disabled @click.prevent>
                  <span class="ac" :style="{ background: a.color }"><span class="lock">🔒</span></span>
                  <span class="ac-label">{{ a.label }}</span>
                </button>
              </el-tooltip>
              <button v-else type="button" class="ac-item" :class="{ on: settings.accent === a.key }" @click="settings.accent = a.key">
                <span class="ac" :style="{ background: a.color }"></span>
                <span class="ac-label">{{ a.label }}</span>
              </button>
            </template>
          </div>
        </div>
        <div class="field" style="align-items:flex-start" v-if="orbSkins.length"><label>悬浮球皮肤</label>
          <div class="accents">
            <button v-for="s in orbSkins" :key="s.key" type="button" class="ac-item" :class="{ on: settings.orbSkin === s.key }" @click="applyOrbSkin(s.key)">
              <span class="ac" :style="{ background: s.key === 'random' ? (settings.accent === 'cyberpunk' ? 'conic-gradient(#00F0FF,#FEE100,#00F0FF)' : 'conic-gradient(#E4002B,#0B0B0B,#E4002B)') : (settings.accent === 'cyberpunk' ? '#00F0FF' : '#E4002B') }"></span>
              <span class="ac-label">{{ s.label }}</span>
            </button>
          </div>
          <span class="muted">（{{ settings.accent === 'cyberpunk' ? '夜城赛博四件套；悬浮球统一呈现 HUD 扫描框皮肤，四形态视觉换肤为增强项' : '仅 P5 怪盗主题生效；双击悬浮球可临时切换形态，设置项决定默认形态' }}）</span>
        </div>
        <div class="field" v-else><label>悬浮球皮肤</label><span class="muted">当前主题不支持悬浮球皮肤（仅 P5 / 夜城主题可用）</span></div>
        <div class="field" style="align-items:flex-start" v-if="settings.accent === 'p5'"><label>P5 风格元素</label>
          <div>
            <el-checkbox-group v-model="settings.p5StyleTypes" style="max-width:560px">
              <el-checkbox v-for="t in P5_STYLE_TYPES" :key="t.key" :value="t.key" :title="t.desc">{{ t.label }}</el-checkbox>
            </el-checkbox-group>
            <span class="muted">（仅 P5 怪盗主题生效；勾选的签名元素家族才会在全站显示，可单独关闭某类而不影响其余——区分 P5 7 类样式类型）</span>
          </div>
        </div>
        <div class="field"><label>界面密度</label>
          <el-radio-group v-model="settings.density">
            <el-radio value="compact">紧凑</el-radio>
            <el-radio value="standard">标准</el-radio>
            <el-radio value="loose">宽松</el-radio>
          </el-radio-group>
          <span class="muted">（影响表单间距，保存后持久）</span>
        </div>
      </el-tab-pane>

      <!-- AI 模型 -->
      <el-tab-pane label="AI 模型">
        <div class="global-comfy">
          <span class="gc-label">🖥 ComfyUI 安装根目录</span>
          <el-input v-model="settings.comfyRoot" style="width:420px" placeholder="D:\AI\ComfyUI-aki-v3.2" />
          <span class="muted">（图像 / 视频本地生成共用，需含 <code>models/</code> 与 <code>output/</code>，改完点底部「保存设置」生效）</span>
        </div>
        <div class="llm-online-block">
          <div class="gc-label">🌐 在线 LLM（火山引擎 ARK · DeepSeek）</div>
          <span class="mr-inline">
            <label>API Key</label>
            <el-input v-model="llmApiKey" type="password" show-password
              style="width:320px" placeholder="ark-xxx"
              @blur="saveLlmOnline(false)" />
          </span>
          <span class="mr-inline">
            <label>模型</label>
            <el-input v-model="llmModel" style="width:260px"
              placeholder="deepseek-v4-flash-ga-260731"
              @blur="saveLlmOnline(false)" />
          </span>
          <span class="mr-inline">
            <label>视觉模型（看图用）</label>
            <el-input v-model="llmVisionModel" style="width:260px"
              placeholder="留空则用上面的文本模型，如 doubao-seed-1.6-vision"
              @blur="saveLlmOnline(false)" />
          </span>
          <span class="mr-inline">
            <el-button size="small" :loading="llmTesting" @click="testLlmOnline">测试连接</el-button>
            <span v-if="llmTestState === 'ok'" class="muted ok" style="margin-left:8px">已连通</span>
            <span v-else-if="llmTestState === 'err'" class="muted err" style="margin-left:8px">✗ {{ llmTestMsg }}</span>
          </span>
          <div class="muted" style="margin-top:6px;line-height:1.6">
            供「创意工坊 · 看图触发 / 从图到故事 / 灵感触发」等在线 LLM 调用使用；Base URL = <code>{{ ARK_CHAT_BASE }}</code>（硬编码火山引擎，Key 与模型在输入框失焦时即时保存到设置「默认创作模型 · 在线」同一份配置 <code>modelSettings.create.online</code>，全平台在线 LLM 调用统一读这一处，改这里即全局生效）<br>
            <b>看图类功能</b>（看图灵感 / 从图到故事 / 工作台「看图」模式）必须用<b>支持视觉输入</b>的模型：纯文本模型（如 glm、deepseek 文本版）对带图请求不会返回，会一直等到读超时。留空表示沿用文本模型（该模型本身支持视觉时无需填）。
          </div>
        </div>
        <div class="model-rows">
          <div v-for="key in ['create','planning','video','img','canvas']" :key="key" class="model-row">
            <div class="mr-head">
              <div class="mr-title">
                <span class="mr-name">{{ MODEL_LABELS[key].name }}</span>
                <span class="mr-desc">{{ MODEL_LABELS[key].desc }}</span>
              </div>
              <div class="mr-status">
                <el-tooltip :content="connTitle(key)" placement="top">
                  <span class="status-dot" :class="'dot-' + connState(key)"></span>
                </el-tooltip>
                <el-button size="small" :loading="testStates[key].loading" @click="runModelTest(key)">
                  {{ testStates[key].loading ? '测试中…' : '测试' }}
                </el-button>
              </div>
            </div>

            <div class="mr-body">
              <el-radio-group v-model="settings.modelSettings[key].provider" size="small" class="mr-provider">
                <el-radio-button value="local">本地</el-radio-button>
                <el-radio-button value="online">在线</el-radio-button>
              </el-radio-group>

              <!-- 本地区 -->
              <template v-if="settings.modelSettings[key].provider === 'local'">
                <span class="mr-inline">
                  <label>地址</label>
                  <el-input v-model="settings.modelSettings[key].local.baseUrl" style="width:230px"
                    :placeholder="key === 'create' || key === 'planning' ? 'http://127.0.0.1:11434' : 'http://127.0.0.1:8188'" />
                </span>
                <span class="mr-inline" v-if="key === 'create' || key === 'planning'">
                  <label>模型</label>
                  <el-select v-model="settings.modelSettings[key].local.model" style="width:200px" filterable allow-create>
                    <el-option v-for="m in (key === 'create' ? localLLMs : localPlanningModels)" :key="m" :label="m" :value="m" />
                  </el-select>
                </span>
                <span class="mr-inline" v-else-if="key === 'video'">
                  <label>工作流</label>
                  <el-select v-model="settings.modelSettings[key].local.model" style="width:220px" filterable allow-create>
                    <el-option v-for="m in comfyVideoModels" :key="m" :label="m" :value="m" />
                  </el-select>
                </span>
                <span class="mr-inline" v-else>
                  <label>模型/底模</label>
                  <el-select v-model="settings.modelSettings[key].local.model" style="width:220px" filterable allow-create>
                    <el-option v-for="m in comfyImgModels" :key="m" :label="m" :value="m" />
                  </el-select>
                </span>
                <span class="mr-inline" v-if="key === 'img'">
                  <label>底模</label>
                  <el-input v-model="settings.modelSettings.img.local.checkpoint" style="width:240px"
                    placeholder="Realistic_Vision_V6.0_NV_B1_fp16.safetensors" />
                </span>
                <span class="mr-inline" v-if="(key === 'create' || key === 'planning') && localLLMs.length === 0">
                  <el-button size="small" text @click="refreshLocalLLMLists">刷新模型列表</el-button>
                </span>
              </template>

              <!-- 在线区 -->
              <template v-else>
                <!-- 视频：多在线账号（链接+Key）聚合 -->
                <template v-if="key === 'video'">
                  <div class="mr-providers">
                    <div v-for="(vp, idx) in settings.modelSettings.video.onlineProviders" :key="vp.id" class="mr-provider-card">
                      <div class="mr-provider-row">
                        <el-input v-model="vp.name" placeholder="账号名（展示用）" style="width:130px" />
                        <el-select v-model="vp.provider" style="width:120px">
                          <el-option v-for="p in PLATFORM_PRESETS.video.providers" :key="p" :label="PLATFORM_LABELS[p]" :value="p" />
                        </el-select>
                        <el-input v-model="vp.apiKey" type="password" show-password placeholder="API Key" style="width:240px" @blur="testVideoProvider(vp)" />
                        <el-input v-model="vp.baseUrl" placeholder="API 地址（可选，留空用默认）" style="width:300px" />
                        <el-button size="small" :loading="vpLoading(vp)" @click="testVideoProvider(vp)">测试</el-button>
                        <el-button size="small" text type="danger" @click="removeVideoProvider(idx)">删除</el-button>
                      </div>
                      <div class="mr-provider-status">
                        <span v-if="vpLoading(vp)" class="muted">测试中…</span>
                        <span v-else-if="vp.lastError" class="muted err">✗ {{ vp.lastError }}</span>
                        <span v-else-if="vp.connected === true" class="muted ok">✓ 已连通</span>
                      </div>
                    </div>
                    <el-button size="small" type="primary" plain @click="addVideoProvider">＋ 添加在线账号</el-button>
                    <div class="muted" style="margin-top:4px">多个账号的模型会在「分镜编排 → 生成模型」下拉中聚合展示（去重并标注账号来源）。</div>
                  </div>
                </template>
                <!-- 其他用途（图像/创作/策划）：保持单组在线配置 -->
                <template v-else>
                  <el-radio-group v-model="settings.modelSettings[key].online.provider" size="small" class="mr-platforms">
                    <el-radio-button v-for="p in PLATFORM_PRESETS[key].providers" :key="p" :value="p">
                      {{ PLATFORM_LABELS[p] }}
                    </el-radio-button>
                  </el-radio-group>
                  <span class="mr-inline">
                    <label>API Key</label>
                    <el-input v-model="settings.modelSettings[key].online.apiKey" type="password" show-password
                      style="width:260px" placeholder="sk-..." @blur="scheduleAutoTest(key)" />
                  </span>
                  <el-button size="small" text type="primary" @click="toggleAdvanced(key)">
                    {{ advancedOpen[key] ? '▾ 收起' : '▸ 高级' }}
                  </el-button>
                  <div v-if="advancedOpen[key]" class="mr-advanced">
                    <span class="mr-inline">
                      <label>API 地址</label>
                      <el-input v-model="settings.modelSettings[key].online.baseUrl" style="width:340px" placeholder="https://..." />
                    </span>
                    <span class="mr-inline" v-if="key === 'img' || key === 'canvas'">
                      <label>模型名</label>
                      <div style="display:flex;gap:6px;align-items:center">
                        <el-select v-model="settings.modelSettings[key].online.model" style="width:220px" filterable :loading="onlineImgModelsLoading">
                          <el-option-group v-if="onlineImgModelGroups(key).recent.length" label="最近使用">
                            <el-option v-for="m in onlineImgModelGroups(key).recent" :key="'r-'+m" :label="m" :value="m" />
                          </el-option-group>
                          <el-option-group label="全部模型">
                            <el-option v-for="m in onlineImgModelGroups(key).rest" :key="m" :label="m" :value="m" />
                          </el-option-group>
                        </el-select>
                        <el-button size="small" text :loading="onlineImgModelsLoading" @click="loadOnlineImgModels(true, key)">刷新</el-button>
                      </div>
                      <small class="muted" style="display:block;margin-top:2px">{{ onlineImgModelsNote || '填写 API 地址与 Key 后自动获取模型' }}</small>
                    </span>
                    <span class="mr-inline" v-if="key === 'img'">
                      <label>视觉理解模型</label>
                      <div style="display:flex;gap:6px;align-items:center">
                        <el-select v-model="settings.modelSettings[key].online.visionModel" style="width:340px"
                          filterable allow-create clearable :loading="settingsVisionLoading"
                          placeholder="提示词反推用（视觉理解）；留空则用上方模型名">
                          <el-option v-for="m in settingsVisionModels" :key="m" :label="m" :value="m" />
                        </el-select>
                        <el-button size="small" text :loading="settingsVisionLoading" @click="loadSettingsVisionModels">刷新</el-button>
                      </div>
                      <small class="muted" style="display:block;margin-top:2px">仅列出真实支持看图的视觉/多模态模型（阶段1 用）；配置后图生图「反推提示词」自动选它</small>
                    </span>
                    <span class="mr-inline" v-else-if="key === 'video'">
                      <label>模型名</label>
                      <div style="display:flex;gap:6px;align-items:center">
                        <el-select v-model="settings.modelSettings[key].online.model" style="width:220px" filterable allow-create :loading="onlineVideoModelsLoading">
                          <el-option v-for="m in onlineVideoModels" :key="m" :label="m" :value="m" />
                        </el-select>
                        <el-button size="small" text :loading="onlineVideoModelsLoading" @click="loadOnlineVideoModels(true)">刷新</el-button>
                      </div>
                      <small class="muted" style="display:block;margin-top:2px">{{ onlineVideoModelsNote || '填写 API 地址与 Key 后自动获取模型' }}</small>
                    </span>
                    <span class="mr-inline" v-else-if="key !== 'canvas'">
                      <label>模型名</label>
                      <el-input v-model="settings.modelSettings[key].online.model" style="width:240px" placeholder="自动填默认，可改" />
                    </span>
                  </div>
                </template>
              </template>
            </div>

            <div v-if="testStates[key].result" class="mr-result" :class="{'is-err': connState(key) === 'err'}">
              {{ testStates[key].result }}
            </div>
          </div>
        </div>
      </el-tab-pane>

      <!-- 存储 -->
      <el-tab-pane label="存储">
        <div class="field"><label>存储位置</label>
          <el-input :model-value="settings.storagePath" disabled style="max-width:360px" />
          <span class="muted">（自动管理，跟随系统 APPDATA，无需手动修改）</span>
        </div>
        <div class="field"><label>缓存清理</label>
          <el-popconfirm title="确认清空本应用本地缓存？" confirm-button-text="清空" cancel-button-text="取消" @confirm="clearCache">
            <template #reference><el-button type="danger" plain>清除本地缓存</el-button></template>
          </el-popconfirm>
        </div>
        <div class="field"><label>自动清理</label>
          <el-input-number v-model="settings.autoCleanupDays" :min="0" :max="365" /><span class="muted" style="margin-left:8px">天前任务自动清理</span>
        </div>
        <div class="field"><label>最大占用</label>
          <el-input-number v-model="settings.maxSizeGb" :min="1" :max="500" /><span class="muted" style="margin-left:8px">GB 警告</span>
        </div>
        <div class="field"><label>媒体质量</label>
          <el-radio-group v-model="settings.mediaQuality"><el-radio value="keep">保留</el-radio><el-radio value="compress">压缩</el-radio><el-radio value="ondemand">按需</el-radio></el-radio-group>
        </div>
      </el-tab-pane>

      <!-- 网络 -->
      <el-tab-pane label="网络">
        <div class="field"><label>API 服务器</label>
          <el-input v-model="settings.apiHost" style="max-width:200px" /><span class="muted" style="margin:0 6px">:</span>
          <el-input-number v-model="settings.apiPort" :min="1" :max="65535" controls-position="right" style="width:140px" />
        </div>
        <div class="field"><label>请求超时</label>
          <el-input-number v-model="settings.timeoutS" :min="10" :max="300" /><span class="muted" style="margin-left:8px">秒</span>
        </div>
        <div class="field"><label>并发数</label>
          <el-input-number v-model="settings.concurrency" :min="1" :max="10" /><span class="muted" style="margin-left:8px">同时进行的生成任务（个人版单任务）</span>
        </div>
        <div class="field" style="align-items:flex-start"><label>后端测速</label>
          <div style="flex:1">
            <el-button type="primary" :loading="speedIng" @click="runSpeedTest">{{ speedIng ? '测速中…' : '开始测速' }}</el-button>
            <el-progress :percentage="speedProgress" :stroke-width="10" style="max-width:360px;margin-top:12px" :status="speedProgress >= 100 ? 'success' : ''" />
            <div v-if="speedResult" style="margin-top:8px;font-size:13px;color:var(--txt)">{{ speedResult }}</div>
          </div>
        </div>
      </el-tab-pane>

      <!-- 通知 -->
      <el-tab-pane label="通知">
        <div class="field"><label>桌面通知</label><el-switch v-model="settings.desktopNotify" /></div>
        <div class="field"><label>声音</label><el-switch v-model="settings.soundNotify" /></div>
        <div class="field"><label>静默时段</label>
          <el-time-picker v-model="settings.quietStart" format="HH:mm" value-format="HH:mm" style="width:130px" />
          <span class="muted" style="margin:0 6px">至</span>
          <el-time-picker v-model="settings.quietEnd" format="HH:mm" value-format="HH:mm" style="width:130px" />
        </div>
        <div class="field"><label>接收类型</label>
          <el-checkbox v-model="settings.notifyTask">任务</el-checkbox>
          <el-checkbox v-model="settings.notifySystem">系统</el-checkbox>
        </div>
      </el-tab-pane>

      <!-- 快捷键 -->
      <el-tab-pane label="快捷键">
        <div class="field" style="align-items:flex-start"><label>快捷键</label>
          <div class="hk-list">
            <div v-for="h in hotkeys" :key="h.k" class="hk"><kbd>{{ h.k }}</kbd><span>{{ h.d }}</span></div>
          </div>
        </div>
        <div class="field"><label>恢复默认</label><el-button @click="resetSettings">恢复默认设置</el-button></div>
      </el-tab-pane>

      <!-- 备份 -->
      <el-tab-pane label="备份">
        <div class="field"><label>自动备份</label><el-switch v-model="settings.autoBackup" /></div>
        <div class="field"><label>保留时长</label>
          <el-select v-model="settings.backupKeepDays" style="max-width:160px"><el-option :value="7" label="7 天" /><el-option :value="30" label="30 天" /><el-option :value="90" label="90 天" /></el-select>
        </div>
        <div class="field"><label>日志保留</label>
          <el-select v-model="settings.logRetentionDays" style="max-width:160px"><el-option :value="30" label="30 天" /><el-option :value="90" label="90 天" /><el-option :value="365" label="365 天" /></el-select>
        </div>
        <div class="field"><label>一键备份</label><el-button @click="backupNow">立即备份</el-button></div>
        <div class="field"><label>导出数据</label><el-button type="primary" plain @click="exportData">导出我的数据</el-button></div>
      </el-tab-pane>

      <!-- 维护 -->
      <el-tab-pane label="维护">
        <div class="field" style="align-items:flex-start">
          <label>一键重构</label>
          <div style="flex:1">
            <el-button type="warning" :loading="rebuildIng" :disabled="rebuildIng" @click="rebuildFrontend">
              {{ rebuildIng ? '重构中…' : '一键重构前端' }}
            </el-button>
            <el-button size="small" style="margin-left:10px" @click="openRebuildLog">查看完整日志</el-button>
            <span class="muted" style="margin-left:10px">重新构建整个前端（vite build），构建完成后请刷新页面</span>
            <div v-if="rebuildResult" style="margin-top:14px">
              <el-alert
                :type="rebuildResult.success ? 'success' : (rebuildResult.busy ? 'warning' : 'error')"
                :title="rebuildResult.success ? '重构成功' : (rebuildResult.busy ? '构建进行中' : '重构失败')"
                :closable="false" show-icon
              />
              <div v-if="rebuildResult.success" style="margin-top:10px">
                <el-button size="small" type="primary" @click="reloadPage">刷新页面</el-button>
              </div>
              <pre v-if="rebuildResult.output" class="rebuild-log">{{ rebuildResult.output }}</pre>
            </div>
          </div>
        </div>
        <div class="field"><label>版本</label><span class="muted">前端 {{ APP_VERSION }} · 后端 v1.4-agent</span></div>

        <!-- 完整构建日志抽屉：展示后端 .tmp/logs/rebuild_frontend.log 全文，
             避免实时输出被 4000 字符截断导致定位不到 build 早期错误。 -->
        <el-dialog v-model="logDialogVisible" title="一键重构前端 · 完整日志" width="80%" top="5vh">
          <div style="margin-bottom:10px;display:flex;align-items:center;gap:10px;flex-wrap:wrap">
            <span class="muted" v-if="rebuildLogMeta">
              路径 {{ rebuildLogMeta.path }} · 大小 {{ fmtLogSize(rebuildLogMeta.size) }} · 最后写入 {{ fmtLogTime(rebuildLogMeta.mtime) }}
            </span>
            <span class="muted" v-else>日志文件不存在（请先点「一键重构前端」跑一次构建）</span>
            <el-button size="small" :loading="rebuildLogLoading" @click="refreshRebuildLog">刷新</el-button>
            <el-button size="small" type="primary" :disabled="!rebuildLogMeta" @click="downloadRebuildLog">下载 .log</el-button>
          </div>
          <pre class="rebuild-log-full" style="max-height:70vh;overflow:auto;background:#1a1a1a;color:#d4d4d4;padding:14px;border-radius:6px;font-size:12px;line-height:1.55;white-space:pre-wrap;word-break:break-all">{{ rebuildLogContent || '（无日志内容）' }}</pre>
        </el-dialog>
      </el-tab-pane>

      <!-- 关于 -->
      <el-tab-pane label="关于">
        <div style="display:flex;align-items:center;gap:16px;margin-bottom:16px">
          <div style="width:56px;height:56px;border-radius:14px;background:var(--grad);display:flex;align-items:center;justify-content:center;font-size:28px;color:#fff">◆</div>
          <div>
            <div style="font-size:18px;font-weight:800">惟微 · AI 创作平台</div>
            <div class="muted">版本 {{ APP_VERSION }} · 个人本地版</div>
          </div>
        </div>
        <p style="line-height:1.8;color:var(--txt)">本平台为个人本地版，所有 AI 能力均运行在本机：Ollama 本地大模型负责剧本拆解与提示词润色，ComfyUI 本地工作流负责图像/视频生成，FFmpeg 负责最终合成。数据保存在本地 SQLite，无需云端 Key。</p>
        <p class="muted" style="line-height:1.8">开源协议：基于 Apache-2.0 授权，仅供学习与非商业用途。图标与示例素材版权归各自权利人所有。</p>
        <div style="display:flex;gap:12px;margin-top:16px">
          <el-button @click="checkUpdate">检查更新</el-button>
          <el-button type="primary" plain @click="goHelp">反馈入口</el-button>
        </div>
      </el-tab-pane>

      <!-- 能力维度（M1/M2 · 模型无关能力声明）-->
      <el-tab-pane label="能力维度">
        <div v-loading="catalogLoading">
          <div class="cap-banner">
            <el-tag :type="catalogOnline ? 'success' : 'info'" size="small">
              {{ catalogOnline ? 'ComfyUI 在线探测' : '离线 / ComfyUI 不可达' }}
            </el-tag>
            <span class="muted">共 {{ capabilityDimensions.length }} 个能力维度；视频生成 = 能力维度组合，模型只是能力的可替换实现。</span>
          </div>

          <!-- 多设备兼容：本机算力 / 显存 / 图像·视频生成可行性分级 -->
          <h4 class="cap-h">本机算力（多设备兼容 · 诚实分级）</h4>
          <div class="device-panel" v-loading="deviceLoading">
            <template v-if="deviceCaps">
              <div class="dev-row">
                <span class="dev-label">GPU</span>
                <span class="dev-val">{{ deviceCaps.gpu_name || (deviceCaps.cuda_available ? '未知 CUDA 设备' : '未检测到（CUDA 不可用）') }}</span>
              </div>
              <div class="dev-row">
                <span class="dev-label">显存</span>
                <span class="dev-val">{{ deviceCaps.vram_total_gb != null ? deviceCaps.vram_total_gb + ' GB（' + deviceCaps.vram_total_mb + ' MB）' : '无法读取' }}</span>
              </div>
              <div class="dev-caps">
                <span class="dev-cap" :class="deviceCaps.capabilities && deviceCaps.capabilities.image_generation ? 'ok' : 'bad'">
                  图像生成 {{ deviceCaps.capabilities && deviceCaps.capabilities.image_generation ? '✓ 可用' : '✕ 不可用' }}
                </span>
                <span class="dev-cap" :class="deviceCaps.capabilities && deviceCaps.capabilities.video_generation ? 'ok' : 'bad'">
                  视频生成 {{ deviceCaps.capabilities && deviceCaps.capabilities.video_generation ? '✓ 可用' : '✕ 不可用' }}
                </span>
              </div>
              <div class="dev-note" v-if="deviceCaps.video_gen_reason">{{ deviceCaps.video_gen_reason }}</div>
              <div class="dev-note muted" v-if="deviceCaps.recommendation">{{ deviceCaps.recommendation }}</div>
            </template>
            <el-empty v-else description="设备探测中…" :image-size="48" />
          </div>

          <!-- P1 M3/M5 权重前置诚实探测：四杠杆所需权重就绪状态 -->
          <h4 class="cap-h">权重就绪状态（Lock-Then-Animate 四杠杆所需）</h4>
          <div class="weight-readiness" v-loading="weightLoading">
            <div v-if="weightReadiness" class="wr-summary" :class="weightReadiness.all_ready ? 'ok' : 'bad'">
              {{ weightReadiness.all_ready ? '✓ 全部权重就绪，锁脸能力可用' : '⚠ 部分权重缺失，生成时将诚实报错（不会静默降级为无锁脸）' }}
            </div>
            <div class="wr-grid">
              <div v-for="(label, key) in WEIGHT_LABELS" :key="key" class="wr-item" :class="weightStatus(key)">
                <span class="wr-name">{{ label }}</span>
                <span class="wr-state" v-if="weightStatus(key) === 'ready'">✓ 就绪</span>
                <span class="wr-state missing" v-else-if="weightStatus(key) === 'missing'">✕ 缺失</span>
                <span class="wr-state unknown" v-else>探测中…</span>
                <span v-if="weightStatus(key) === 'missing' && weightError(key)" class="wr-err">{{ weightError(key) }}</span>
              </div>
            </div>
          </div>

          <!-- 6 个能力维度卡片 -->
          <h4 class="cap-h">能力维度清单（系统已实现）</h4>
          <div class="cap-grid">
            <div v-for="dim in capabilityDimensions" :key="dim.key" class="cap-card">
              <div class="cap-card-h">
                <span class="cap-name">{{ dim.name }}</span>
                <el-tag size="small" effect="plain">{{ dim.key }}</el-tag>
              </div>
              <div class="cap-imp">实现：{{ dim.implementer }}</div>
              <div class="cap-desc">{{ dim.description }}</div>
              <div class="cap-declare" v-if="dim.declare">
                <div class="cap-declare-t">声明参数</div>
                <div v-for="(v, k) in dim.declare" :key="k" class="cap-kv">
                  <span class="cap-k">{{ k }}</span><span class="cap-v">{{ fmtVal(v) }}</span>
                </div>
              </div>
            </div>
          </div>

          <!-- 资源清单：模型/节点/LoRA 各自声明能力维度 + 首尾帧分级 -->
          <template v-if="resourceCatalog">
            <h4 class="cap-h">资源清单（模型 / 节点 / LoRA 的能力维度声明 + 首尾帧分级）</h4>

            <div v-for="bucket in capBuckets" :key="bucket.key">
              <div class="cap-bucket-h" v-if="(resourceCatalog[bucket.key] || []).length">
                {{ bucket.label }}（{{ (resourceCatalog[bucket.key] || []).length }}）
              </div>
              <div v-for="item in (resourceCatalog[bucket.key] || [])" :key="bucket.key + '-' + item.name" class="res-card">
                <div class="res-h">
                  <span class="res-name">{{ item.name }}</span>
                  <span v-if="faInterp(item)" class="fa-badge fa-good">首尾帧插值</span>
                  <span v-else-if="item.frame_anchor_grading || (item.capabilities && item.capabilities.frame_anchor)" class="fa-badge">首帧外推</span>
                  <span v-if="item.available !== undefined" class="muted" style="font-size:12px">
                    {{ item.available ? '· 磁盘已确认' : '· 未确认' }}
                  </span>
                </div>
                <div class="res-caps">
                  <span v-for="(detail, ckey) in (item.capabilities || {})" :key="ckey"
                        class="cap-chip" :title="fmtVal(detail)">{{ ckey }}</span>
                  <span v-if="!item.capabilities || !Object.keys(item.capabilities).length" class="muted">
                    未声明能力维度
                  </span>
                </div>
              </div>
            </div>

            <!-- 节点族已声明实现 -->
            <div class="cap-bucket-h" v-if="(resourceCatalog.declared_implementations || []).length">
              节点族已声明实现（{{ resourceCatalog.declared_implementations.length }}）
            </div>
            <div v-for="item in (resourceCatalog.declared_implementations || [])" :key="'di-' + item.name" class="res-card">
              <div class="res-h">
                <span class="res-name">{{ item.name }}</span>
                <el-tag size="small" effect="plain">{{ item.type }}</el-tag>
                <span v-if="faInterp(item)" class="fa-badge fa-good">首尾帧插值</span>
                <span v-else-if="item.capabilities && item.capabilities.frame_anchor" class="fa-badge">首帧外推</span>
              </div>
              <div class="res-caps">
                <span v-for="(detail, ckey) in (item.capabilities || {})" :key="ckey" class="cap-chip">{{ ckey }}</span>
              </div>
            </div>
          </template>

          <el-empty v-else description="暂无资源注册表数据（已离线降级）" />
        </div>
      </el-tab-pane>

      <!-- P3 M2 用户自定义模板（ComfyUI workflow → 语义模板 → 注册进 P0 映射）-->
      <el-tab-pane label="模板">
        <p class="muted" style="margin:0 0 14px">
          把 ComfyUI 工作流导入为「语义模板」并注册进 P0 的 task_type→模板映射（同名覆盖系统模板，导演链路自动选用）。
          仅支持 ComfyUI「Save (API Format)」导出的 Prompt 格式；支持拖拽 .json 文件到左侧编辑区。
          自动识别 checkpoint / 提示词 / seed / steps / 尺寸等占位符。
        </p>
        <TemplateEditor />
      </el-tab-pane>

      <!-- P4 M1 新模型零代码接入 -->
      <el-tab-pane label="模型">
        <ModelManager />
      </el-tab-pane>

      <!-- 本地资源消耗：5090 标定主机配置 + 电费（关联首页报表）-->
      <el-tab-pane label="资源消耗">
        <div class="res-energy">
          <p class="muted" style="margin:0 0 14px">
            配置首页「本地资源消耗」报表的 <b>5090 标准主机对标基准</b> 与 <b>电费单价</b>。
            保存后首页报表立即按此配置重新计算（折旧 / 电费 / 折算成本口径；加速比仍按公开基准合成）。
          </p>

          <div class="re-grid">
            <div class="field"><label>电费单价(元/kWh)</label>
              <el-input-number v-model="settings.resourceEnergy.elec_price" :min="0" :step="0.05" :precision="2" style="width:200px" />
              <span class="muted">首页电费 = 电量(kWh) × 此单价</span>
            </div>
            <div class="field"><label>主机名称</label>
              <el-input v-model="settings.resourceEnergy.ref_host.name" style="width:320px" />
            </div>
            <div class="field"><label>显卡型号</label>
              <el-input v-model="settings.resourceEnergy.ref_host.gpu_name" style="width:320px" />
            </div>
            <div class="field"><label>GPU 功耗 TGP(W)</label>
              <el-input-number v-model="settings.resourceEnergy.ref_host.gpu_tgp_w" :min="0" :step="5" style="width:200px" />
            </div>
            <div class="field"><label>CPU 功耗 PL1(W)</label>
              <el-input-number v-model="settings.resourceEnergy.ref_host.cpu_pl_w" :min="0" :step="5" style="width:200px" />
            </div>
            <div class="field"><label>其他配件功耗(W)</label>
              <el-input-number v-model="settings.resourceEnergy.ref_host.misc_w" :min="0" :step="5" style="width:200px" />
              <span class="muted">主板/内存/电源/散热/机箱 综合</span>
            </div>
          </div>

          <div class="re-total">
            整机满配功率（满载）：<b>{{ refHostPower }} W</b>
            <span class="muted"> = GPU {{ settings.resourceEnergy.ref_host.gpu_tgp_w }} + CPU {{ settings.resourceEnergy.ref_host.cpu_pl_w }} + 其他 {{ settings.resourceEnergy.ref_host.misc_w }}</span>
            ｜ 整机折旧：<b>¥{{ refHostHourlyYuan.toFixed(3) }}/h</b>
          </div>

          <h4 style="margin:18px 0 8px">部件折旧配置（硬件损耗口径 · 8 件完整主机）</h4>
          <table class="re-parts">
            <thead><tr>
              <th>类别</th><th>名称</th><th>规格</th><th>购置价(¥)</th><th>寿命(年)</th><th>折旧率(¥/h)</th><th>硬盘 TBW(TB)</th><th>公式</th>
            </tr></thead>
            <tbody>
              <tr v-for="p in settings.resourceEnergy.ref_host.parts" :key="p.kind">
                <td>{{ partKindLabel[p.kind] || p.kind }}</td>
                <td><el-input v-model="p.name" size="small" style="width:170px" /></td>
                <td><el-input v-model="p.spec" size="small" style="width:190px" /></td>
                <td><el-input-number v-model="p.price_yuan" :min="0" :step="100" size="small" style="width:120px" /></td>
                <td><el-input-number v-model="p.life_years" :min="0.5" :step="0.5" size="small" style="width:100px" /></td>
                <td class="re-num">¥{{ partHourly(p).toFixed(4) }}</td>
                <td class="re-num">
                  <el-input-number v-if="p.kind==='disk'" v-model="p.tbw_tb" :min="1" :step="100" size="small" style="width:110px" />
                  <span v-else>—</span>
                </td>
                <td class="re-formula">{{ partFormula(p) }}</td>
              </tr>
            </tbody>
          </table>

          <h4 style="margin:18px 0 8px">计算公式</h4>
          <ul class="re-formulas muted">
            <li>电费：<code>电费 = 电量(kWh) × ¥{{ settings.resourceEnergy.elec_price }}/kWh</code></li>
            <li>部件折旧（通式）：<code>折旧 = 购置价 ÷ (寿命年 × 8760h) × 应力系数 × 任务耗时</code></li>
            <li>显卡应力：<code>应力系数 = 0.5 + 1.5 × 显卡负载率</code>（满载按 2.0、空闲按 0.5 计）</li>
            <li>硬盘写入损耗：<code>损耗 = 写入量(TB) ÷ TBW × 购置价 ¥{{ diskPrice }}</code></li>
            <li>加速比：<code>5090 侧耗时 = 本机耗时 ÷ 加速比</code>（按档位公开基准合成，非真实跑 5090）</li>
          </ul>

          <el-button style="margin-top:14px" @click="resetResourceEnergy">恢复默认配置</el-button>
        </div>
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<style scoped>
.field label { width: 90px; color: var(--sub); font-size: 13px; flex: 0 0 90px; }
.field { display: flex; align-items: center; gap: var(--density-gap, 12px); margin-bottom: var(--density-item-mb, 16px); flex-wrap: wrap; }
.accents { display: flex; flex-wrap: wrap; gap: 10px; }
.ac-item { display: flex; flex-direction: column; align-items: center; gap: 6px; background: transparent; border: 0; cursor: pointer; padding: 4px 6px; border-radius: 8px; }
.ac-item .ac { width: 26px; height: 26px; border-radius: 6px; border: 2px solid transparent; transition: transform .12s; }
.ac-item:hover .ac { transform: scale(1.08); }
.ac-item.on { background: rgba(138,92,255,.10); }
.ac-item.on .ac { border-color: #fff; box-shadow: 0 0 0 2px var(--pur); }
.ac-item.locked { opacity: .45; cursor: not-allowed; }
.ac-item.locked .ac { position: relative; }
.ac-item.locked .lock { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; font-size: 13px; }
.ac-label { font-size: 11px; color: var(--sub); }
.ac-item.on .ac-label { color: var(--txt); font-weight: 600; }
.hk-list { display: flex; flex-direction: column; gap: 8px; }
.hk { display: flex; align-items: center; gap: 10px; font-size: 13px; color: var(--txt); }
.hk kbd { background: var(--card-2); border: 1px solid var(--line); border-radius: 6px; padding: 2px 8px; font-family: monospace; }

/* AI 模型：紧凑行式布局 */
.global-comfy { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 10px 0 14px; margin-bottom: 8px; border-bottom: 1px solid var(--line); }
/* 在线 LLM 全局配置区块（独立于下方 4 张用途卡，复用 .gc-label 与 .mr-inline） */
.llm-online-block { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; padding: 10px 0 14px; margin-bottom: 8px; border-bottom: 1px solid var(--line); }
.llm-online-block .gc-label { margin-right: 4px; }
.gc-label { font-size: 13px; color: var(--sub); white-space: nowrap; }
.model-rows { display: grid; grid-template-columns: repeat(auto-fit, minmax(420px, 1fr)); gap: 12px; }
.model-row { padding: 12px 14px; border: 1px solid var(--line); border-radius: 10px; background: var(--card-3, rgba(255,255,255,0.02)); display: flex; flex-direction: column; gap: 10px; }
.mr-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.mr-title { display: flex; align-items: baseline; gap: 10px; min-width: 0; }
.mr-name { font-weight: 700; font-size: 14px; color: var(--txt); }
.mr-desc { font-size: 12px; color: var(--sub); }
.mr-status { display: flex; align-items: center; gap: 10px; flex: none; }
.mr-body { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; }
.mr-body > .mr-inline { width: 100%; }   /* Key/平台/Provider 横排，inline 项占整行 */
.mr-body > .mr-provider,
.mr-body > .mr-platforms { width: 100%; }
.mr-provider { flex: none; }
.mr-platforms { flex: none; }
.mr-inline { display: inline-flex; align-items: center; gap: 6px; }
.mr-inline > label { font-size: 12px; color: var(--sub); white-space: nowrap; }
.mr-advanced { width: 100%; margin-top: 10px; padding: 10px 12px; background: var(--card-3, #1a1d27); border-radius: 8px; display: flex; flex-wrap: wrap; gap: 10px 14px; }
.mr-result { margin-top: 8px; font-size: 12px; color: var(--sub); max-width: 100%; line-height: 1.4; word-break: break-all; }
.mr-result.is-err { color: #f87171; }
.status-dot { display: inline-block; width: 9px; height: 9px; border-radius: 50%; cursor: help; }
.status-dot.dot-ok { background: #22c55e; box-shadow: 0 0 6px rgba(34,197,94,0.7); }
.status-dot.dot-err { background: #ef4444; box-shadow: 0 0 6px rgba(239,68,68,0.6); }
.status-dot.dot-none { background: #6b7280; }
.status-dot.dot-na { background: transparent; border: 1px solid var(--sub); }
.rebuild-log {
  margin-top: 12px; max-height: 320px; overflow: auto; white-space: pre-wrap; word-break: break-all;
  background: var(--card-2); border: 1px solid var(--line); border-radius: 8px; padding: 12px;
  font-size: 12px; line-height: 1.5; color: var(--sub); font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

/* M1/M2 能力维度 + 资源注册表 */
.cap-banner { display: flex; align-items: center; gap: 12px; margin-bottom: 16px; flex-wrap: wrap; }
.cap-h { font-size: 14px; font-weight: 700; color: var(--txt); margin: 18px 0 12px; }
/* 多设备兼容：本机算力分级面板 */
.device-panel { background: var(--bg-2, #20202c); border: 1px solid var(--line, #2a2a38); border-radius: 12px; padding: 14px 16px; margin-bottom: 6px; }
.dev-row { display: flex; align-items: center; gap: 10px; margin-bottom: 8px; }
.dev-label { font-size: 12px; color: var(--sub, #7a8094); flex: 0 0 44px; font-weight: 600; }
.dev-val { font-size: 13px; color: var(--txt); font-weight: 600; }
.dev-caps { display: flex; gap: 10px; margin: 4px 0 10px; flex-wrap: wrap; }
.dev-cap { font-size: 12px; padding: 4px 12px; border-radius: 8px; font-weight: 700; }
.dev-cap.ok { background: rgba(74,222,128,.16); color: #4ade80; border: 1px solid rgba(74,222,128,.4); }
.dev-cap.bad { background: rgba(255,94,125,.16); color: #ff8da0; border: 1px solid rgba(255,94,125,.45); }
.dev-note { font-size: 12px; color: #ff8da0; line-height: 1.6; margin-top: 4px; }
.dev-note.muted { color: var(--sub, #7a8094); }
/* P1 M3/M5 权重就绪状态卡 */
.weight-readiness { margin: 4px 0 4px; }
.wr-summary { font-size: 12.5px; padding: 8px 12px; border-radius: 10px; margin-bottom: 10px; font-weight: 600; }
.wr-summary.ok { background: rgba(74,222,128,.12); color: #4ade80; }
.wr-summary.bad { background: rgba(255,94,125,.12); color: #ff8da0; }
.wr-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 10px; }
.wr-item { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 10px 12px; border-radius: 10px; background: var(--bg-2, #20202c); border: 1px solid var(--line, #2a2a38); }
.wr-item.ready { border-color: rgba(74,222,128,.4); }
.wr-item.missing { border-color: rgba(255,94,125,.45); background: rgba(255,94,125,.07); }
.wr-name { font-size: 12.5px; color: var(--txt); font-weight: 600; }
.wr-state { font-size: 11px; padding: 2px 9px; border-radius: 8px; font-weight: 700; }
.wr-state.ready { background: rgba(74,222,128,.16); color: #4ade80; }
.wr-state.missing { background: rgba(255,94,125,.16); color: #ff8da0; }
.wr-state.unknown { background: rgba(150,150,170,.14); color: var(--sub, #7a8094); }
.wr-err { flex-basis: 100%; font-size: 10.5px; color: #ff8da0; line-height: 1.4; word-break: break-all; margin-top: 2px; }
.cap-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 12px; }
.cap-card { background: var(--card-2); border: 1px solid var(--line); border-radius: 10px; padding: 14px; }
.cap-card-h { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 8px; }
.cap-name { font-weight: 700; font-size: 14px; color: var(--txt); }
.cap-imp { font-size: 12px; color: var(--pur); margin-bottom: 6px; }
.cap-desc { font-size: 12px; color: var(--sub); line-height: 1.6; margin-bottom: 10px; }
.cap-declare { border-top: 1px dashed var(--line); padding-top: 8px; }
.cap-declare-t { font-size: 11px; color: var(--sub); margin-bottom: 6px; }
.cap-kv { display: flex; gap: 8px; font-size: 12px; line-height: 1.5; margin-bottom: 3px; }
.cap-k { color: var(--sub); flex: 0 0 84px; }
.cap-v { color: var(--txt); word-break: break-all; }
.cap-bucket-h { font-size: 13px; font-weight: 700; color: var(--txt); margin: 16px 0 8px; }
.res-card { background: var(--card-2); border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; margin-bottom: 10px; }
.res-h { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; }
.res-name { font-weight: 700; font-size: 13px; color: var(--txt); }
.res-caps { display: flex; flex-wrap: wrap; gap: 6px; }
.cap-chip { font-size: 11px; padding: 2px 8px; border-radius: 6px; background: var(--pur); color: #fff; opacity: .9; }
.fa-badge { font-size: 11px; padding: 2px 8px; border-radius: 6px; background: var(--sub); color: #fff; }
.fa-badge.fa-good { background: #2ecc71; }
/* 资源消耗：5090 标定主机配置 */
.res-energy { max-width: 980px; }
.re-grid { display: flex; flex-wrap: wrap; gap: 4px 24px; }
.re-total { margin: 14px 0 4px; padding: 10px 14px; border: 1px solid var(--border, #2a2f3e); border-radius: 10px; background: var(--card, #161a26); font-size: 14px; }
.re-total b { color: var(--blue, #4aa3ff); }
.re-parts { width: 100%; border-collapse: collapse; margin-bottom: 8px; font-size: 13px; }
.re-parts th, .re-parts td { border: 1px solid var(--border, #2a2f3e); padding: 6px 8px; text-align: left; vertical-align: middle; }
.re-parts th { background: var(--card, #161a26); color: var(--sub, #7a8094); font-weight: 600; }
.re-parts .re-num { font-variant-numeric: tabular-nums; white-space: nowrap; }
.re-parts .re-formula { color: var(--sub, #7a8094); font-size: 12px; min-width: 240px; }
.re-formulas { margin: 0; padding-left: 18px; line-height: 1.9; }
.re-formulas code { background: var(--card, #161a26); padding: 1px 6px; border-radius: 5px; color: var(--green, #36d399); }
</style>

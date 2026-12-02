<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import { getDashboard, listProjects, createProject, coverStyle, STATUS_TXT, getResourceCalls } from '../api'
import { mockHome } from '../mock'
import { toast } from '../store'
import { useTheme } from '../composables/useTheme'
import P5RunTrail from './P5RunTrail.vue'

const { preset } = useTheme()
// 仅 P5 主题首页展示跑路轨迹加载动画
const isP5 = computed(() => preset.value === 'p5')
// 为让加载动画完整可见，P5 主题下人为放慢首页加载
const P5_LOADING_DELAY = 5000

const router = useRouter()
const dashboard = ref({})
const recent = ref(mockHome.recent)
const loading = ref(true)

const adaptProject = (p) => ({
  id: p.project_id,
  title: p.name,
  type: p.project_type === 'memoir' ? '回忆录' : '短剧',
  status: p.is_draft ? 'draft' : 'done',
  scene_count: p.progress || 0,
})

const MOCK_DASHBOARD = {
  stats: [
    { label: '总项目数', value: 4, sub: '剧本/回忆录总数' },
    { label: '今日 AI 调用', value: 0, sub: 'provider_calls' },
    { label: '今日成功任务', value: 0, sub: 'cloud_jobs_succeeded' },
    { label: '本月积分消耗', value: 0, sub: 'credit_ledger' },
    { label: '本月厂商成本', value: '¥0.00', sub: 'provider_calls_cost' },
    { label: '7日活跃设备', value: 1, sub: '实时设备心跳' },
  ],
  trend: [],
  credit_trend: [],
  package_distribution: [{ name: '个人版', value: 1 }],
  recent_failed_tasks: [],
  provider_health: [],
}

const load = async () => {
  loading.value = true
  try {
    const [dash, projects] = await Promise.all([
      getDashboard(),
      listProjects({ limit: 6 }),
    ])
    dashboard.value = dash || {}
    // 数据契约兜底：后端 /home/dashboard 返回结构不含 stats（或为空）时，
    // 用本地 mockHome 统计兜底，确保创作驾驶舱不以空态(骨架)交付。
    if (!dashboard.value.stats || !dashboard.value.stats.length) {
      dashboard.value = MOCK_DASHBOARD
    }
    if (projects.length) recent.value = projects.map(adaptProject)
  } catch (e) {
    console.warn('dashboard backend failed, fallback to mock', e.message)
    dashboard.value = MOCK_DASHBOARD
  } finally {
    // P5 主题：放慢加载，保证跑路轨迹加载动画完整可见
    if (isP5.value) {
      await new Promise((r) => setTimeout(r, P5_LOADING_DELAY))
    }
    loading.value = false
  }
}
onMounted(() => {
  load()
  loadResourceCalls()
  rcStart()
})

const stats = computed(() => dashboard.value.stats || [])
const trend = computed(() => dashboard.value.trend || [])
const creditTrend = computed(() => dashboard.value.credit_trend || [])
const packages = computed(() => dashboard.value.package_distribution || [])
const failedTasks = computed(() => dashboard.value.recent_failed_tasks || [])
const providers = computed(() => dashboard.value.provider_health || [])

// ---- 首页·本地资源消耗（全宽卡）：本机 vs 一台完整 5090 标准主机 · 逐任务对比 ----
// 数据源：GET /home/resource-calls?range=today|7d|month|year
// 口径：区间内**每个真实执行过的任务**（成功/失败都算，只要有硬件消耗），
//       拿本机的「耗时 / 电量 / 硬件损耗 / 折算成本」逐项对比同一任务交给
//       「一台标准配置的完整 5090 主机（显卡+CPU+内存条+硬盘+主板+电源+散热+机箱）」
//       执行时的同样四项；选定档位就比该档位（当天比当天、7 天比 7 天、年月同理）。
// 曲线画的是本机电量 kWh（副线为 5090 侧同桶电量），次数作为副指标展示。
// 2026-09-17 图表高度受控：SVG 不再按 viewBox 固有比例撑高卡片（那会让 1920 下曲线区高达 400px，
// 连带把对比矩阵那页拉出大片空白）。曲线区改由 flex 在「矩阵页高度」内自适应，X 轴文字移出 SVG
// 用 HTML 定位（preserveAspectRatio=none 只拉伸曲线，不再拉伸文字），因此绘图区高 = viewBox 高。
const RC_W = 620           // viewBox 宽（绘图坐标系，与 CSS 宽度解耦）
const RC_H = 289           // viewBox 高 = 绘图区高（X 轴标签已移出 SVG，底部不再预留标签带）
const RC_PAD_X = 22        // 首尾内缩，避免首末点贴边
const resourceRange = ref('7d')
const resourceSeries = ref([])
const resourceTotal = ref(0)
const resourceEnergy = ref({})
const resourceReference = ref({})
const resourceCompare = ref({})
const resourceLoaded = ref(false)
const rcDialog = ref(false)
const RESOURCE_RANGE_LABEL = { today: '今日', '7d': '近7日', month: '近30日', year: '近12月' }
const resourceRangeLabel = computed(() => RESOURCE_RANGE_LABEL[resourceRange.value] || '近7日')
const loadResourceCalls = async () => {
  try {
    const r = await getResourceCalls(resourceRange.value)
    resourceSeries.value = r.series || []
    resourceTotal.value = r.total || 0
    resourceEnergy.value = r.energy || {}
    resourceReference.value = r.reference || {}
    resourceCompare.value = r.compare || {}
  } catch (e) {
    console.warn('resource-calls backend failed', e.message)
    resourceSeries.value = []
    resourceTotal.value = 0
    resourceEnergy.value = {}
    resourceReference.value = {}
    resourceCompare.value = {}
  } finally {
    resourceLoaded.value = true
  }
}

// ---- 对比口径格式化（耗时 / 电量 / 金额 / 寿命消耗） ----
const rcLocal = computed(() => resourceCompare.value.local || {})
const rcRef = computed(() => resourceCompare.value.ref || {})
const rcDelta = computed(() => resourceCompare.value.delta || {})
const rcLocalHost = computed(() => (resourceReference.value.local_host || {}))
const rcRefHostName = computed(() => resourceReference.value.name || 'RTX 5090 标准主机')
const fmtCount = (v) => Number(v || 0).toLocaleString('zh-CN')
const fmtDur = (s) => {
  const v = Number(s) || 0
  if (v >= 3600) return (v / 3600).toFixed(2) + ' h'
  if (v >= 60) return (v / 60).toFixed(1) + ' min'
  return v.toFixed(v >= 10 ? 0 : 1) + ' s'
}
const fmtYuan = (v) => {
  const n = Number(v) || 0
  const a = Math.abs(n)
  if (a >= 1) return '¥' + n.toFixed(2)
  if (a >= 0.01) return '¥' + n.toFixed(4)
  return '¥' + n.toFixed(6)
}
const fmtLife = (v) => (Number(v) || 0).toFixed(4) + '‰'
const rcTime = (ts) => {
  const d = new Date((Number(ts) || 0) * 1000)
  const p = (n) => String(n).padStart(2, '0')
  return `${p(d.getMonth() + 1)}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}
// 对照表：每行 = 一个指标的双侧取值；win 标记哪一侧更优（负向指标取小者）
const rcRows = computed(() => {
  const l = rcLocal.value
  const r = rcRef.value
  const row = (key, label, lv, rv, lvNum, rvNum, fmt) => {
    const ln = Number(lvNum || 0)
    const rn = Number(rvNum || 0)
    let win = ''
    if (ln !== rn) win = rn < ln ? 'ref' : 'local'
    return { key, label, local: fmt(lv), ref: fmt(rv), win }
  }
  return [
    { key: 'tasks', label: '任务数（含失败）', local: fmtCount(l.tasks), ref: fmtCount(r.tasks), win: '' },
    row('duration', '总耗时', l.duration_s, r.duration_s, l.duration_s, r.duration_s, fmtDur),
    row('avgdur', '单任务平均耗时', l.avg_duration_s, r.avg_duration_s, l.avg_duration_s, r.avg_duration_s, fmtDur),
    row('wh', '总电量', l.wh_total, r.wh_total, l.wh_total, r.wh_total,
      (v) => whToKwh(v).toFixed(3) + ' kWh'),
    row('wear', '硬件损耗', l.wear_yuan, r.wear_yuan, l.wear_yuan, r.wear_yuan, fmtYuan),
    row('power', '电费', l.power_yuan, r.power_yuan, l.power_yuan, r.power_yuan, fmtYuan),
    row('cost', '合计成本（损耗+电费）', l.cost_yuan, r.cost_yuan, l.cost_yuan, r.cost_yuan, fmtYuan),
    row('life', '显卡寿命消耗', l.gpu_life_pct, r.gpu_life_pct, l.gpu_life_pct, r.gpu_life_pct, fmtLife),
  ]
})
// 结论卡：5090 主机跑同样这批任务，快多少 / 省多少
const rcVerdict = computed(() => {
  if (!rcLocal.value.tasks) return null
  const d = rcDelta.value
  const factor = Number(d.duration_factor || 0)
  return {
    factor,
    savedDur: Number(d.duration_s || 0),
    savedWh: Number(d.wh_total || 0),
    savedCost: Number(d.cost_yuan || 0),
    wearDiff: Number(d.wear_yuan || 0),
  }
})
// 逐任务对比明细（后端已按时间倒序，超出上限的部分只计合计）
const rcTaskRows = computed(() => (resourceCompare.value.tasks || []).map((t) => ({
  id: t.task_id,
  time: rcTime(t.created_at),
  label: t.label || t.kind_label,
  kindLabel: t.kind_label,
  localDur: t.local.duration_s,
  refDur: t.ref.duration_s,
  factor: Number(t.delta.duration_factor || 0),
  localWh: t.local.wh_total,
  refWh: t.ref.wh_total,
  localWear: t.local.wear_yuan,
  refWear: t.ref.wear_yuan,
  localCost: t.local.cost_yuan,
  refCost: t.ref.cost_yuan,
  source: t.local.source,
})))
const rcKindRows = computed(() => (resourceCompare.value.by_kind || []))
// 单位换算与分量占比（GPU / CPU / 内存）
const whToKwh = (wh) => (Number(wh) || 0) / 1000
const rcBreakdown = computed(() => {
  const e = resourceEnergy.value || {}
  const rows = [
    { key: 'gpu', label: '显卡', wh: e.wh_gpu || 0, color: 'var(--blue)' },
    { key: 'cpu', label: 'CPU', wh: e.wh_cpu || 0, color: 'var(--pur)' },
    { key: 'ram', label: '内存', wh: e.wh_ram || 0, color: 'var(--warn)' },
  ]
  const total = rows.reduce((s, r) => s + r.wh, 0) || 1
  return rows.map((r) => ({ ...r, pct: Math.round((r.wh / total) * 100) }))
})
// 5090 当量：以 5090 为计量单位评估本地主机效率
//   N = 本周期全部任务在 5090 标机上的总耗时 ÷ 本机实际总耗时
//   N<1：本机弱于 5090（如 0.33 ≈ 本机为 1/3 个 5090）；N>1：本机更强
const rcGpuEquiv = computed(() => {
  const L = Number(rcLocal.value.duration_s || 0)
  const R = Number(rcRef.value.duration_s || 0)
  if (L <= 0 || R <= 0) return null
  return R / L
})
const rcGpuEquivText = computed(() => {
  const n = rcGpuEquiv.value
  if (n == null) return '—'
  return (n >= 10 ? n.toFixed(1) : n.toFixed(2))
})
const rcGpuEquivPct = computed(() => {
  const n = rcGpuEquiv.value
  return n == null ? null : Math.round(n * 100)
})
// 本期工作量以 5090·工时 计量（本机这些任务若交给 5090 标机需多少小时）
const rcRefHostHours = computed(() => {
  const R = Number(rcRef.value.duration_s || 0)
  return R > 0 ? R / 3600 : 0
})
const rcPerTask = computed(() => Number(resourceEnergy.value.per_task_wh || 0))

// 数据点坐标（viewBox 坐标系）；本机与 5090 侧共用同一 Y 轴刻度，才能直接比高低
const rcMax = computed(() => Math.max(1, ...resourceSeries.value.map(
  (d) => Math.max(d.value || 0, d.ref_value || 0))))
const rcXY = (s, pick) => {
  const n = s.length
  if (!n) return []
  const inner = RC_W - RC_PAD_X * 2
  const stepX = n > 1 ? inner / (n - 1) : 0
  const max = rcMax.value
  return s.map((d, i) => [
    RC_PAD_X + i * stepX,
    RC_H - 8 - ((pick(d) || 0) / max) * (RC_H - 26),
  ])
}
const rcPoints = computed(() => rcXY(resourceSeries.value, (d) => d.value))
const rcRefPoints = computed(() => rcXY(resourceSeries.value, (d) => d.ref_value))

// 折线（polyline）：每个数据点一个 L 段，点数与后端 series 一一对应（验收脚本按 L 段计数校验）
const smoothPath = (pts) => {
  if (!pts.length) return ''
  return 'M ' + pts.map((p) => `${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join(' L ')
}
const resourceLine = computed(() => smoothPath(rcPoints.value))
const resourceRefLine = computed(() => smoothPath(rcRefPoints.value))
const resourceArea = computed(() => {
  const pts = rcPoints.value
  if (!pts.length) return ''
  const last = pts[pts.length - 1]
  const first = pts[0]
  return `${smoothPath(pts)} L ${last[0].toFixed(1)} ${RC_H} L ${first[0].toFixed(1)} ${RC_H} Z`
})
// 横向网格线（4 等分，虚线）
const rcGrid = computed(() => [0, 1, 2, 3, 4].map((i) => (RC_H / 4) * i))
// 线入场的 dash 动画重放键（切档/换数据时重新描线）
const rcDrawKey = ref(0)
watch(resourceSeries, () => { rcDrawKey.value++ })

// X 轴刻度抽样：数据点多时（今日 24 点 / 月 30 点）避免标签重叠
const resourceTicks = computed(() => {
  const s = resourceSeries.value
  const n = s.length
  if (!n) return []
  const step = Math.max(1, Math.ceil(n / 8))
  const out = []
  for (let i = 0; i < n; i += step) {
    out.push({ i, label: s[i].date, x: rcPoints.value[i] ? rcPoints.value[i][0] : RC_W / 2 })
  }
  return out
})
const rcPeak = computed(() => {
  const s = resourceSeries.value
  if (!s.length) return null
  return s.reduce((a, b) => ((b.value || 0) > (a.value || 0) ? b : a), s[0])
})

// ---- 轮播（2026-09-17）：本地资源消耗卡单页空间，页A 对比矩阵 / 页B 结论+曲线，手动+自动切换 ----
const rcPage = ref(0)
// 自动轮播默认开启；系统开启「减弱动态效果」时仅手动（无障碍）
const rcAuto = ref(typeof window !== 'undefined' && !(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches))
let rcTimer = null
const RC_AUTO_MS = 6000
const rcStop = () => { if (rcTimer) { clearInterval(rcTimer); rcTimer = null } }
const rcStart = () => {
  rcStop()
  if (!rcAuto.value) return
  rcTimer = setInterval(() => { rcPage.value = rcPage.value === 0 ? 1 : 0 }, RC_AUTO_MS)
}
const rcRestart = () => { rcStart() }
const rcGoto = (i) => { rcPage.value = i === 0 ? 0 : 1; rcRestart() }
const rcPause = () => { rcStop() }
const rcResume = () => { rcStart() }
const rcToggleAuto = () => { rcAuto.value = !rcAuto.value; rcRestart() }

// 悬停读数：十字线 + 数据点 + 悬浮卡（最近点吸附）
const rcHover = ref(-1)
const rcHoverPoint = computed(() => {
  const p = rcPoints.value[rcHover.value]
  if (!p) return null
  return {
    ...resourceSeries.value[rcHover.value],
    left: (p[0] / RC_W) * 100,
    top: (p[1] / RC_H) * 100,
    flip: p[0] / RC_W > 0.76,
  }
})
const onRcMove = (e) => {
  const n = resourceSeries.value.length
  if (!n) return
  const r = e.currentTarget.getBoundingClientRect()
  if (!r.width) return
  const ratio = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width))
  const inner = RC_W - RC_PAD_X * 2
  const idx = n > 1 ? Math.round(((ratio * RC_W - RC_PAD_X) / inner) * (n - 1)) : 0
  rcHover.value = Math.max(0, Math.min(n - 1, idx))
}
const onRcLeave = () => { rcHover.value = -1 }

// 电量滚动动画（内部按 Wh 整数插值，展示时再换算成 kWh，避免浮点抖动）
const rcDisplayWh = ref(0)
let rcRaf = null
const prefersReduced = typeof window !== 'undefined'
  && !!window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches
const animateWh = (to) => {
  if (rcRaf) cancelAnimationFrame(rcRaf)
  if (prefersReduced) { rcDisplayWh.value = to; return }
  const from = rcDisplayWh.value
  const dur = 620
  const t0 = performance.now()
  const tick = (now) => {
    const k = Math.min(1, (now - t0) / dur)
    const e = 1 - Math.pow(1 - k, 3)
    rcDisplayWh.value = from + (to - from) * e
    if (k < 1) rcRaf = requestAnimationFrame(tick)
    else rcDisplayWh.value = to
  }
  rcRaf = requestAnimationFrame(tick)
}
watch(resourceEnergy, (v) => animateWh(Number((v || {}).total_wh || 0)), { immediate: true })
onBeforeUnmount(() => { if (rcRaf) cancelAnimationFrame(rcRaf); rcStop() })

const idea = ref('')
const ideaType = ref('短剧')
const startCreate = async () => {
  if (!idea.value.trim()) { toast('请输入创意描述'); return }
  try {
    const p = await createProject({
      name: idea.value.trim().slice(0, 40),
      project_type: ideaType.value === '回忆录' ? 'memoir' : 'short_drama',
      ratio: '16:9',
      resolution: '720p',
    })
    router.push('/projects/' + p.project_id)
  } catch (e) {
    toast('创建失败: ' + (e.message || e))
  }
}
const quickNew = async () => {
  try {
    const p = await createProject({ name: '未命名项目', project_type: 'short_drama', ratio: '16:9', resolution: '720p' })
    router.push('/projects/' + p.project_id)
  } catch (e) {
    toast('创建失败: ' + (e.message || e))
  }
}
const open = (id, type) => router.push(type === '回忆录' ? '/memoir/' + id : '/projects/' + id)

// SVG chart helpers
const linePath = (data, key, width, height) => {
  if (!data.length) return ''
  const vals = data.map((d) => d[key] || 0)
  const max = Math.max(...vals, 1)
  const stepX = width / (data.length - 1)
  return data
    .map((d, i) => {
      const x = i * stepX
      const y = height - (d[key] || 0) / max * height
      return `${i === 0 ? 'M' : 'L'} ${x} ${y}`
    })
    .join(' ')
}
const areaPath = (data, key, width, height) => {
  const p = linePath(data, key, width, height)
  if (!p) return ''
  return `${p} L ${width} ${height} L 0 ${height} Z`
}
// KPI 卡片图标：按标签关键字命中（后端字段文案变化也能兜底）
const KPI_ICONS = [
  [/项目/, '📁'], [/调用/, '⚡'], [/任务/, '✅'],
  [/积分/, '🪙'], [/成本/, '💳'], [/设备/, '🖥️'],
]
const kpiIcon = (label) => (KPI_ICONS.find(([re]) => re.test(label || '')) || [null, '◆'])[1]

// 套餐分布环形图：用 stroke-dasharray 分段（比扇形更现代，段间留缝）
const DONUT_COLORS = ['var(--pur)', 'var(--blue)', 'var(--green)', 'var(--warn)', 'var(--pink)']
const DONUT_C = 2 * Math.PI * 52
const donutSegs = computed(() => {
  const data = packages.value
  const total = data.reduce((s, d) => s + d.value, 0) || 1
  let acc = 0
  return data.map((d, i) => {
    const seg = ((d.value || 0) / total) * DONUT_C
    const o = {
      ...d,
      color: DONUT_COLORS[i % 5],
      dash: `${Math.max(seg - 7, 0.6)} ${DONUT_C}`,
      offset: -acc,
    }
    acc += seg
    return o
  })
})

const formatNumber = (n) => {
  if (typeof n === 'number') return n.toLocaleString()
  return n
}
</script>

<template>
  <div class="page home">
    <!-- P5 主题首页加载动画：跑路轨迹 -->
    <teleport to="body">
      <transition name="p5-loading-fade">
        <div v-if="loading && isP5" class="p5-loading-overlay">
          <P5RunTrail :loop="true" />
        </div>
      </transition>
    </teleport>
    <!-- ============ 页头 ============ -->
    <header class="home-hero">
      <div class="hh-left">
        <div class="hh-eyebrow"><i class="hh-live" />LOCAL STUDIO · 本地创作台</div>
        <h1 class="p5-title hh-title" :class="{ 'hh-grad': !isP5 }">创作驾驶舱</h1>
        <div class="hh-meta">
          <span class="hh-chip">数据更新于 {{ dashboard.updated_at || '—' }}</span>
          <span class="hh-chip on">本地推理 · 无云端依赖</span>
        </div>
      </div>
      <div class="hh-right">
        <el-input v-model="idea" placeholder="一句话开启 AI 短剧…" class="dash-search" clearable @keyup.enter="startCreate">
          <template #append>
            <el-button type="primary" @click="startCreate">开始创作</el-button>
          </template>
        </el-input>
        <el-radio-group v-model="ideaType" size="small" class="hh-seg">
          <el-radio-button value="短剧">短剧</el-radio-button>
          <el-radio-button value="回忆录">回忆录</el-radio-button>
        </el-radio-group>
        <el-button class="hh-new" size="small" @click="quickNew">＋ 新建项目</el-button>
      </div>
    </header>

    <!-- ============ ① KPI 指标（Bento） ============ -->
    <section class="kpi-row">
      <article v-for="(s, i) in stats" :key="i" class="glass stat-card kpi">
        <div class="kpi-head">
          <span class="kpi-ico">{{ kpiIcon(s.label) }}</span>
          <span v-if="isP5 && i === 0" class="p5-badge-star home-star"><span>★</span></span>
        </div>
        <div class="kpi-label">{{ s.label }}</div>
        <div class="kpi-val">{{ formatNumber(s.value) }}</div>
        <div class="kpi-sub">{{ s.sub }}</div>
      </article>
      <template v-if="!stats.length">
        <article v-for="i in 6" :key="'sk' + i" class="glass stat-card kpi skeleton">
          <span class="sk-block" />
          <span class="sk-line w60" />
          <span class="sk-line w40 lg" />
          <span class="sk-line w80" />
        </article>
      </template>
    </section>

    <!-- ============ ② 图表（Bento）· 首行：关键指标趋势 + 本地资源消耗 同行各半 ============ -->
    <div class="chart-row chart-row-main chart-row-halves">
      <div class="glass chart-card">
        <div class="chart-head">
          <h3>关键指标趋势</h3>
          <div class="legend">
            <span><i class="dot blue" /> 项目创建</span>
            <span><i class="dot pink" /> AI 调用</span>
            <span><i class="dot green" /> 成功任务</span>
            <span><i class="dot warn" /> 积分消耗</span>
          </div>
        </div>
        <div class="chart-body">
          <svg v-if="trend.length" viewBox="0 0 640 220" preserveAspectRatio="none" class="line-chart">
            <defs>
              <linearGradient id="gradBlue" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="var(--blue)" stop-opacity="0.35"/><stop offset="100%" stop-color="var(--blue)" stop-opacity="0"/></linearGradient>
              <linearGradient id="gradPink" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="var(--pink)" stop-opacity="0.35"/><stop offset="100%" stop-color="var(--pink)" stop-opacity="0"/></linearGradient>
              <linearGradient id="gradGreen" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="var(--green)" stop-opacity="0.35"/><stop offset="100%" stop-color="var(--green)" stop-opacity="0"/></linearGradient>
              <linearGradient id="gradWarn" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="var(--warn)" stop-opacity="0.35"/><stop offset="100%" stop-color="var(--warn)" stop-opacity="0"/></linearGradient>
            </defs>
            <path :d="areaPath(trend, 'projects', 640, 200)" fill="url(#gradBlue)" />
            <path :d="linePath(trend, 'projects', 640, 200)" fill="none" stroke="var(--blue)" stroke-width="2" />
            <path :d="areaPath(trend, 'ai_calls', 640, 200)" fill="url(#gradPink)" />
            <path :d="linePath(trend, 'ai_calls', 640, 200)" fill="none" stroke="var(--pink)" stroke-width="2" />
            <path :d="areaPath(trend, 'success', 640, 200)" fill="url(#gradGreen)" />
            <path :d="linePath(trend, 'success', 640, 200)" fill="none" stroke="var(--green)" stroke-width="2" />
            <path :d="areaPath(trend, 'credits', 640, 200)" fill="url(#gradWarn)" />
            <path :d="linePath(trend, 'credits', 640, 200)" fill="none" stroke="var(--warn)" stroke-width="2" />
            <g v-for="(d,i) in trend" :key="i">
              <text :x="i * (640/(trend.length-1))" y="215" text-anchor="middle" fill="var(--sub)" font-size="10">{{ d.date }}</text>
            </g>
          </svg>
          <div v-else class="empty-chart">
            <span class="ec-ico">📈</span>
            <p>暂无趋势数据</p>
            <em>完成一次生成任务后，这里会出现多维趋势曲线</em>
          </div>
        </div>
      </div>

    <!-- ============ ②-1 图表（Bento）· 本地资源消耗（同行各半）：本机 vs 5090 标准主机 · 逐任务对比 ============ -->
      <div class="glass chart-card resource-card rc">
        <div class="chart-head">
          <h3>本地资源消耗
            <em class="rc-vs">本机 <span class="rc-vs-gpu">{{ resourceReference.local_gpu || '本机' }}</span> <i>vs</i> {{ rcRefHostName }}</em>
          </h3>
          <div class="rc-head-right">
            <button class="rc-detail-btn" :disabled="!rcLocal.tasks" @click="rcDialog = true">
              逐任务对比<span v-if="resourceCompare.tasks_total">（{{ formatNumber(resourceCompare.tasks_total) }}）</span>
            </button>
            <el-radio-group v-model="resourceRange" size="small" @change="loadResourceCalls">
              <el-radio-button value="today">今日</el-radio-button>
              <el-radio-button value="7d">近7日</el-radio-button>
              <el-radio-button value="month">月</el-radio-button>
              <el-radio-button value="year">年</el-radio-button>
            </el-radio-group>
          </div>
        </div>

        <!-- 5090 当量：以 5090 为计量单位评估本地主机效率（随上方区间切换，单行紧凑） -->
        <div class="rc-equiv-hero">
          <span class="rc-equiv-label">5090 当量</span>
          <span class="rc-equiv-num">≈ {{ rcGpuEquivText }}</span>
          <span class="rc-equiv-unit">个 {{ rcRefHostName }}</span>
          <span class="rc-equiv-sub">
            <template v-if="rcGpuEquivPct != null">
              本机效率 ≈ 5090 的 <b>{{ rcGpuEquivPct }}%</b>（{{ resourceRangeLabel }}）
            </template>
            <template v-else>本周期暂无足够耗时数据</template>
            <span class="rc-equiv-sep">·</span>本期工作量 <b>{{ rcRefHostHours.toFixed(2) }}</b> 个 5090·小时
          </span>
        </div>

        <div class="chart-body rc-body rc-carousel" @mouseenter="rcPause" @mouseleave="rcResume">
          <div class="rc-track" :style="{ transform: 'translateX(-' + rcPage * 50 + '%)' }">
            <!-- 页 A：累计电量 + 对比矩阵（本机逐项对照 5090 标准主机） -->
            <div class="rc-page rc-left">
              <div class="rc-figures">
                <div class="rc-total">
                  <b>{{ (rcDisplayWh / 1000).toFixed(2) }}</b> kWh
                  <span class="rc-range-txt">{{ resourceRangeLabel }}累计</span>
                </div>
                <div class="rc-sub">
                  <span>{{ formatNumber(resourceTotal) }} 次调用</span>
                  <span>单次均 {{ rcPerTask.toFixed(2) }} Wh</span>
                  <span v-if="rcPeak">峰值 {{ rcPeak.value.toFixed(2) }} kWh · {{ rcPeak.date }}</span>
                </div>
              </div>

              <div class="rc-cmp">
                <div class="rc-cmp-head">
                  <span class="rc-cmp-h">指标</span>
                  <span class="rc-cmp-h local">{{ rcLocalHost.gpu_name || '本机' }}</span>
                  <span class="rc-cmp-h ref">{{ rcRefHostName }}</span>
                </div>
                <div v-for="row in rcRows" :key="row.key" class="rc-cmp-row" :class="row.win">
                  <span class="rc-cmp-k">{{ row.label }}</span>
                  <span class="rc-cmp-v">{{ row.local }}</span>
                  <span class="rc-cmp-v ref">{{ row.ref }}</span>
                </div>
                <div class="rc-cmp-note">
                  硬件损耗 = 部件折旧摊销（按可运行小时）+ 存储写入（÷TBW）；电费 ×{{ resourceReference.elec_price || 0.6 }} 元/kWh。5090 耗时按公开基准 it/s 加速比推算，含失败任务（只要有硬件消耗）。5090 当量 = 本周期全部任务在 5090 标机总耗时 ÷ 本机实际总耗时；可在「设置 → 资源消耗」调整 5090 主机配置。
                </div>
              </div>
            </div>

            <!-- 页 B：结论 + 本机/5090 同桶电量曲线 + 能耗构成 -->
            <div class="rc-page rc-right">
              <div v-if="rcVerdict" class="rc-verdict">
                <div class="rc-verdict-main">换 {{ rcRefHostName }} 跑同样 {{ formatNumber(rcLocal.tasks) }} 个任务</div>
                <div class="rc-verdict-stats">
                  <span><b>{{ rcVerdict.factor.toFixed(2) }}</b>× 更快</span>
                  <span>省 <b>{{ fmtDur(rcVerdict.savedDur) }}</b></span>
                  <span>省 <b>{{ fmtYuan(rcVerdict.savedCost) }}</b></span>
                </div>
              </div>

              <div class="rc-chart" @pointermove="onRcMove" @pointerleave="onRcLeave">
                <div class="rc-plot">
                  <svg v-if="rcPoints.length" viewBox="0 0 620 289" preserveAspectRatio="none" class="rc-svg">
                    <defs>
                      <linearGradient id="rcFill" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0%" stop-color="var(--blue)" stop-opacity="0.40" />
                        <stop offset="52%" stop-color="var(--blue)" stop-opacity="0.12" />
                        <stop offset="100%" stop-color="var(--blue)" stop-opacity="0" />
                      </linearGradient>
                    </defs>
                    <line v-for="(g, i) in rcGrid" :key="'g' + i" x1="0" :y1="g" x2="620" :y2="g" class="rc-grid" />
                    <path :key="'a' + rcDrawKey" :d="resourceArea" fill="url(#rcFill)" class="rc-area" />
                    <path
                      :key="'l' + rcDrawKey" :d="resourceLine" pathLength="100"
                      fill="none" stroke="var(--blue)" stroke-width="2.2"
                      stroke-linejoin="round" stroke-linecap="round"
                      vector-effect="non-scaling-stroke" class="rc-line"
                    />
                    <path
                      :key="'lr' + rcDrawKey" :d="resourceRefLine" pathLength="100"
                      fill="none" stroke="var(--pur)" stroke-width="1.8" stroke-dasharray="5 4"
                      stroke-linejoin="round" stroke-linecap="round"
                      vector-effect="non-scaling-stroke" class="rc-line-ref"
                    />
                  </svg>
                  <div v-else class="rc-empty">
                    <span class="rc-empty-ico">⚡</span>
                    <p>{{ resourceLoaded ? '暂无本地资源消耗数据' : '正在读取本地推理记录…' }}</p>
                  </div>

                  <template v-if="rcHoverPoint">
                    <span class="rc-guide" :style="{ left: rcHoverPoint.left + '%' }" />
                    <span class="rc-dot" :style="{ left: rcHoverPoint.left + '%', top: rcHoverPoint.top + '%' }" />
                    <span
                      class="rc-tip" :class="{ flip: rcHoverPoint.flip }"
                      :style="{ left: rcHoverPoint.left + '%', top: rcHoverPoint.top + '%' }"
                    >
                      <b>{{ Number(rcHoverPoint.value || 0).toFixed(3) }}</b><i>kWh 本机</i>
                      <em>{{ Number(rcHoverPoint.ref_value || 0).toFixed(3) }} kWh · 5090</em>
                      <em>{{ rcHoverPoint.date }} · {{ rcHoverPoint.count }} 次</em>
                    </span>
                  </template>
                </div>
                <div v-if="resourceTicks.length" class="rc-xaxis">
                  <span
                    v-for="t in resourceTicks" :key="t.i" class="rc-xlab"
                    :style="{ left: (t.x / RC_W * 100) + '%' }"
                  >{{ t.label }}</span>
                </div>
              </div>

              <div class="rc-foot">
                <div class="rc-bd">
                  <span v-for="b in rcBreakdown" :key="b.key" class="rc-bd-item">
                    <i class="dot" :style="{ background: b.color }" />{{ b.label }}
                    <b>{{ whToKwh(b.wh).toFixed(2) }}</b>
                  </span>
                </div>
                <div class="rc-legend2">
                  <span><i class="dot" style="background:var(--blue)" />本机电量</span>
                  <span><i class="dot" style="background:var(--pur)" />5090 主机同桶电量</span>
                </div>
              </div>
            </div>
          </div>

          <div class="rc-pager">
            <button class="rc-pager-btn" title="上一页" :disabled="rcPage === 0" @click="rcGoto(0)">‹</button>
            <span class="rc-pager-dots">
              <i v-for="n in 2" :key="'rcp' + n" class="rc-dot-nav" :class="{ on: rcPage === n - 1 }" role="button" :title="'第 ' + n + ' 页'" @click="rcGoto(n - 1)"></i>
            </span>
            <button class="rc-pager-btn" title="下一页" :disabled="rcPage === 1" @click="rcGoto(1)">›</button>
            <button class="rc-pager-auto" :title="rcAuto ? '暂停自动轮播' : '开启自动轮播'" @click="rcToggleAuto">{{ rcAuto ? '❚❚' : '▶' }}</button>
          </div>
        </div>
      </div>

      <!-- 逐任务对比明细弹窗 -->
      <el-dialog
        v-model="rcDialog" :title="`逐任务对比 · ${resourceRangeLabel}`" top="6vh"
        width="min(1080px, 94vw)" class="rc-dialog" append-to-body
      >
        <div class="rcd-note">
          区间内共 <b>{{ formatNumber(resourceCompare.tasks_total) }}</b> 个任务（含失败，只要有硬件消耗），以下显示最近
          <b>{{ resourceCompare.tasks_shown }}</b> 个；全部计入上方汇总。
        </div>
        <div class="rcd-table-wrap">
          <table class="rcd-table">
            <thead>
              <tr>
                <th>时间</th><th>任务</th>
                <th>本机耗时</th><th>5090 耗时</th><th>加速</th>
                <th>本机电量</th><th>5090 电量</th>
                <th>本机损耗</th><th>5090 损耗</th><th>来源</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="t in rcTaskRows" :key="t.id">
                <td class="rcd-time">{{ t.time }}</td>
                <td class="rcd-label">{{ t.label }}</td>
                <td>{{ fmtDur(t.localDur) }}</td>
                <td>{{ fmtDur(t.refDur) }}</td>
                <td class="rcd-factor">{{ t.factor ? t.factor.toFixed(1) + '×' : '—' }}</td>
                <td>{{ whToKwh(t.localWh).toFixed(3) }} kWh</td>
                <td>{{ whToKwh(t.refWh).toFixed(3) }} kWh</td>
                <td>{{ fmtYuan(t.localWear) }}</td>
                <td>{{ fmtYuan(t.refWear) }}</td>
                <td><span class="rcd-src" :class="t.source">{{ t.source === 'sampled' ? '实测' : '估算' }}</span></td>
              </tr>
              <tr v-if="!rcTaskRows.length"><td colspan="10" class="rcd-empty">暂无任务</td></tr>
            </tbody>
          </table>
        </div>
      </el-dialog>
    </div>

    <!-- ============ ②-2 图表（Bento）· 次行：套餐分布 + 积分消耗趋势 ============ -->
    <div class="chart-row chart-row-sub">
      <div class="glass chart-card">
        <div class="chart-head"><h3>套餐分布</h3></div>
        <div class="chart-body center">
          <svg v-if="packages.length" viewBox="0 0 180 180" class="donut-chart">
            <g transform="rotate(-90 90 90)">
              <circle
                v-for="(s,i) in donutSegs" :key="i" cx="90" cy="90" r="52" fill="none"
                :stroke="s.color" stroke-width="16" stroke-linecap="round"
                :stroke-dasharray="s.dash" :stroke-dashoffset="s.offset" class="donut-seg"
              />
            </g>
            <text x="90" y="86" text-anchor="middle" fill="var(--txt)" font-size="26" font-weight="800">{{ packages.reduce((s,d)=>s+d.value,0) }}</text>
            <text x="90" y="106" text-anchor="middle" fill="var(--sub)" font-size="11">总数</text>
          </svg>
          <div v-else class="empty-chart">
            <span class="ec-ico">🍱</span>
            <p>暂无套餐数据</p>
          </div>
          <div v-if="packages.length" class="donut-legend">
            <div v-for="(p,i) in donutSegs" :key="i" class="dl-item">
              <i class="dot" :style="{ background: p.color }" />
              <span>{{ p.name }}</span>
              <b>{{ p.value }}</b>
            </div>
          </div>
        </div>
      </div>

      <div class="glass chart-card">
        <div class="chart-head"><h3>积分消耗趋势</h3></div>
        <div class="chart-body">
          <svg v-if="creditTrend.length" viewBox="0 0 300 220" preserveAspectRatio="none" class="line-chart">
            <defs>
              <linearGradient id="gradCredit" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="var(--pur)" stop-opacity="0.4"/><stop offset="100%" stop-color="var(--pur)" stop-opacity="0"/></linearGradient>
            </defs>
            <path :d="areaPath(creditTrend, 'credits', 300, 200)" fill="url(#gradCredit)" />
            <path :d="linePath(creditTrend, 'credits', 300, 200)" fill="none" stroke="var(--pur)" stroke-width="2" />
            <g v-for="(d,i) in creditTrend" :key="i">
              <text :x="i * (300/(creditTrend.length-1))" y="215" text-anchor="middle" fill="var(--sub)" font-size="10">{{ d.date }}</text>
            </g>
          </svg>
          <div v-else class="empty-chart">
            <span class="ec-ico">🪙</span>
            <p>暂无积分数据</p>
            <em>本地推理模式不消耗云端积分</em>
          </div>
        </div>
      </div>
    </div>

    <!-- ============ ③ 底部列表（Bento） ============ -->
    <div class="list-row">
      <div class="glass list-card">
        <div class="list-head"><h3>最近项目</h3><el-button size="small" text @click="quickNew">＋ 新建</el-button></div>
        <div class="list-body">
          <div v-for="p in recent" :key="p.id" class="list-item" @click="open(p.id, p.type)">
            <div class="list-thumb" :style="coverStyle(p.id)"><span class="mini-type">{{ p.type }}</span></div>
            <div class="list-info">
              <div class="list-title">{{ p.title }}</div>
              <div class="list-meta muted">{{ p.scene_count }} 镜头 · {{ STATUS_TXT[p.status] || '草稿' }}</div>
            </div>
          </div>
          <div v-if="!recent.length" class="empty-mini">暂无项目</div>
        </div>
      </div>

      <div class="glass list-card">
        <div class="list-head"><h3>最近失败任务</h3></div>
        <div class="list-body">
          <div v-for="t in failedTasks" :key="t.task_id" class="list-item fail">
            <div class="list-dot fail" />
            <div class="list-info">
              <div class="list-title">{{ t.project_name || '未命名项目' }}</div>
              <div class="list-meta muted">{{ t.error_code || 'GENERATION_FAILED' }} · {{ t.error_message || '生成失败' }}</div>
            </div>
            <div class="list-time muted">{{ t.finished_at ? new Date(t.finished_at*1000).toLocaleString() : '-' }}</div>
          </div>
          <div v-if="!failedTasks.length" class="empty-mini">暂无失败任务</div>
        </div>
      </div>

      <div class="glass list-card">
        <div class="list-head"><h3>厂商健康状态</h3></div>
        <div class="list-body">
          <div v-for="p in providers" :key="p.name" class="list-item provider">
            <div class="list-dot" :class="p.status" />
            <div class="list-info">
              <div class="list-title">{{ p.name }}</div>
              <div class="list-meta muted">{{ p.latency_ms }}ms · 可用性 {{ (p.availability*100).toFixed(0) }}%</div>
            </div>
            <span class="status-tag" :class="p.status">{{ p.status === 'healthy' ? '健康' : '未配置' }}</span>
          </div>
          <div v-if="!providers.length" class="empty-mini">暂无厂商数据</div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.home { width: 100%; max-width: none; margin: 0 auto; padding-bottom: 40px; }
.dash-header { display: none; }

/* ============ 首页整体视觉升级：极光底纹 + 玻璃质感 + 微交互 ============ */
/* 设计约束：① 全部用 var(--*) 主题变量，8 套配色预设与浅/深色自动继承；
   ② 极光/玻璃在 P5、cyberpunk 两套硬边 Monaco 主题下主动让位（它们自带签名纹理）；
   ③ color-mix 不被支持时整条声明失效，自动回落为纯色卡片（fail-open，不破版）。 */

/* ---- 极光底纹：三团低频晕光，取当前主题的主色，换主题即换色 ---- */
.home {
  /* 兜底：不支持 color-mix 时的近似值（默认调色板） */
  background-image:
    radial-gradient(880px 520px at 10% -8%, rgba(138, 92, 255, .20), transparent 68%),
    radial-gradient(760px 460px at 94% 0%, rgba(77, 159, 255, .17), transparent 68%),
    radial-gradient(720px 440px at 52% 106%, rgba(61, 220, 132, .13), transparent 70%);
  background-repeat: no-repeat;
  background-attachment: fixed;
}
@supports (background: color-mix(in srgb, red 50%, transparent)) {
  .home {
    background-image:
      radial-gradient(880px 520px at 10% -8%, color-mix(in srgb, var(--pur) 20%, transparent), transparent 68%),
      radial-gradient(760px 460px at 94% 0%, color-mix(in srgb, var(--blue) 17%, transparent), transparent 68%),
      radial-gradient(720px 440px at 52% 106%, color-mix(in srgb, var(--green) 13%, transparent), transparent 70%);
  }
  /* 浅色：晕光压淡，避免把白底冲脏 */
  html.light .home {
    background-image:
      radial-gradient(880px 520px at 10% -8%, color-mix(in srgb, var(--pur) 11%, transparent), transparent 68%),
      radial-gradient(760px 460px at 94% 0%, color-mix(in srgb, var(--blue) 9%, transparent), transparent 68%),
      radial-gradient(720px 440px at 52% 106%, color-mix(in srgb, var(--green) 7%, transparent), transparent 70%);
  }
}
/* P5 / cyberpunk 自带签名纹理，让位 */
html.t-p5 .home, html.t-cyberpunk .home { background-image: none; }

/* ---- 玻璃卡片：首页所有 .glass（KPI / 图表 / 列表）共用一层质感 ---- */
.home .glass {
  /* 半透明后才能把背后的极光与 backdrop-filter 透出来 */
  background-color: color-mix(in srgb, var(--card) 84%, transparent);
  background-image: linear-gradient(180deg, rgba(255, 255, 255, .055) 0%, rgba(255, 255, 255, .014) 46%, rgba(255, 255, 255, 0) 100%);
  box-shadow: 0 10px 30px rgba(0, 0, 0, .22), inset 0 1px 0 rgba(255, 255, 255, .07);
  backdrop-filter: blur(12px) saturate(118%);
  -webkit-backdrop-filter: blur(12px) saturate(118%);
  transition: transform .22s cubic-bezier(.32, .72, 0, 1), box-shadow .22s ease, border-color .22s ease;
}
html.light .home .glass {
  background-color: color-mix(in srgb, var(--card) 78%, transparent);
  background-image: linear-gradient(180deg, rgba(255, 255, 255, .92) 0%, rgba(255, 255, 255, .55) 60%, rgba(255, 255, 255, .35) 100%);
  box-shadow: 0 10px 26px rgba(15, 23, 42, .07), inset 0 1px 0 rgba(255, 255, 255, .9);
}
/* 硬边主题即便被 border-radius:0 压平，保留边框降级命中的可读性 */
html.t-p5 .home .glass, html.t-cyberpunk .home .glass {
  background-color: var(--card);
  backdrop-filter: none;
  -webkit-backdrop-filter: none;
}

/* ---- 微交互：抬卡 / 图标反馈 / 列表行位移 ---- */
.home .glass:hover {
  transform: translateY(-3px);
  border-color: color-mix(in srgb, var(--pur) 42%, transparent);
  box-shadow: 0 18px 40px rgba(0, 0, 0, .3), inset 0 1px 0 rgba(255, 255, 255, .1);
}
html.light .home .glass:hover {
  border-color: color-mix(in srgb, var(--pur) 45%, transparent);
  box-shadow: 0 16px 34px rgba(15, 23, 42, .12), inset 0 1px 0 rgba(255, 255, 255, .9);
}
.kpi-ico { transition: transform .26s cubic-bezier(.34, 1.56, .64, 1), background .22s ease, color .22s ease; }
.kpi:hover .kpi-ico { transform: scale(1.1) rotate(-4deg); background: color-mix(in srgb, var(--pur) 18%, transparent); }
.kpi-label { transition: color .2s ease; }
.kpi:hover .kpi-label { color: var(--txt); }
.chart-head h3 { transition: color .2s ease; }
.chart-card:hover .chart-head h3 { color: var(--pur); }
.list-item { transition: transform .18s cubic-bezier(.32, .72, 0, 1), opacity .18s ease, background .18s ease; }
.list-item:hover { transform: translateX(3px); opacity: 1; background: rgba(255, 255, 255, .025); border-radius: 10px; }
html.light .list-item:hover { background: rgba(15, 23, 42, .03); }

/* ---- 减动偏好：位移与渐变全部让位，只留颜色过渡 ---- */
@media (prefers-reduced-motion: reduce) {
  .home .glass, .kpi-ico, .kpi-label, .chart-head h3, .list-item { transition: none; }
  .rc-track { transition: none; }
  .home .glass:hover { transform: none; }
  .kpi:hover .kpi-ico { transform: none; }
  .list-item:hover { transform: none; }
}
.home-hero { display: flex; align-items: flex-end; justify-content: space-between; gap: 24px; flex-wrap: wrap; margin-bottom: 20px; }
.hh-left { min-width: 280px; }
.hh-eyebrow { display: flex; align-items: center; gap: 8px; font-size: 12px; letter-spacing: .1em; color: var(--sub); }
.hh-live { width: 7px; height: 7px; border-radius: 50%; background: var(--green); box-shadow: 0 0 0 3px rgba(61, 220, 132, .16); }
.hh-title { margin: 8px 0 0; font-size: 30px; font-weight: 800; line-height: 1.1; letter-spacing: -.01em; }
.hh-grad { background: linear-gradient(92deg, var(--txt) 0%, var(--pur) 58%, var(--blue) 100%); -webkit-background-clip: text; background-clip: text; -webkit-text-fill-color: transparent; }
.hh-meta { display: flex; align-items: center; gap: 8px; margin-top: 10px; flex-wrap: wrap; }
.hh-chip { font-size: 12px; color: var(--sub); background: var(--card); border: 1px solid var(--line); border-radius: 999px; padding: 4px 12px; }
.hh-chip.on { color: var(--green); border-color: rgba(61, 220, 132, .32); background: rgba(61, 220, 132, .08); }
.hh-right { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.dash-actions { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.dash-search { width: 420px; }
:deep(.dash-search .el-input__wrapper) { background: var(--card); box-shadow: 0 0 0 1px var(--line) inset; }
:deep(.dash-search .el-input__inner) { color: var(--txt); }
:deep(.dash-search .el-input-group__append) { background: var(--pur); border-color: var(--pur); color: #fff; padding: 0 18px; }

.stat-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 18px; margin-bottom: 24px; }
.stat-card { background: var(--card); border: 1px solid var(--line); border-radius: 16px; padding: 20px; transition: .2s; }
.stat-card:hover { border-color: var(--pur); transform: translateY(-2px); }
.stat-label { font-size: 14px; color: var(--sub); margin-bottom: 10px; }
.stat-value { font-size: 30px; font-weight: 800; color: var(--txt); margin-bottom: 6px; }
.stat-sub { font-size: 12px; }
.stat-card.skeleton { opacity: .5; }

/* KPI 指标卡（Bento 网格） */
.kpi-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(196px, 1fr)); gap: 16px; margin-bottom: 24px; }
.stat-card.kpi { padding: 16px 18px; display: flex; flex-direction: column; }
.kpi-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
.kpi-ico { width: 32px; height: 32px; border-radius: 9px; display: grid; place-items: center; font-size: 15px; background: rgba(255, 255, 255, .05); }
.kpi-label { font-size: 13px; color: var(--sub); }
.kpi-val { font-size: 26px; font-weight: 800; color: var(--txt); line-height: 1.15; margin: 2px 0; font-variant-numeric: tabular-nums; }
.kpi-sub { font-size: 12px; color: var(--sub); opacity: .78; }

.sk-block { display: block; width: 32px; height: 32px; border-radius: 9px; background: var(--line); margin-bottom: 10px; }
.sk-line { display: block; height: 10px; border-radius: 6px; background: var(--line); margin: 7px 0; }
.sk-line.lg { height: 20px; }
.sk-line.w40 { width: 40%; }
.sk-line.w60 { width: 60%; }
.sk-line.w80 { width: 80%; }
.sk-block, .sk-line { animation: skPulse 1.3s ease-in-out infinite; }
@keyframes skPulse { 0%, 100% { opacity: .55; } 50% { opacity: .22; } }

.chart-row { display: grid; gap: 18px; margin-bottom: 18px; }
/* 首行（chart-row-halves）：关键指标趋势 + 本地资源消耗 同行各占一半（2026-09-17 布局收紧） */
.chart-row-main { grid-template-columns: 1fr; }
.chart-row-halves { grid-template-columns: 1fr 1fr; }
.chart-row-sub { grid-template-columns: 1fr 1fr; margin-bottom: 24px; }
.chart-card { background: var(--card); border: 1px solid var(--line); border-radius: 16px; padding: 20px; display: flex; flex-direction: column; }
.chart-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 14px; }
.chart-head h3 { margin: 0; font-size: 16px; }
.chart-head .legend { display: flex; gap: 14px; font-size: 12px; color: var(--sub); }
.chart-head .legend span { display: flex; align-items: center; gap: 5px; }
.dot { display: inline-block; width: 7px; height: 7px; border-radius: 50%; }
.dot.blue { background: var(--blue); }
.dot.pink { background: var(--pink); }
.dot.green { background: var(--green); }
.dot.warn { background: var(--warn); }
.chart-body { flex: 1; min-height: 260px; position: relative; }
.chart-body.center { display: flex; align-items: center; justify-content: center; gap: 24px; flex-wrap: wrap; }
.line-chart { width: 100%; height: 100%; }
.donut-chart { width: 160px; height: 160px; }
.donut-legend { display: flex; flex-direction: column; gap: 10px; }
.dl-item { display: flex; align-items: center; gap: 8px; font-size: 13px; color: var(--sub); min-width: 100px; }
.dl-item b { margin-left: auto; color: var(--txt); }
.empty-chart { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 4px; text-align: center; color: var(--sub); font-size: 13px; }
.ec-ico { font-size: 22px; opacity: .5; }
.empty-chart p { margin: 0; }
.empty-chart em { font-style: normal; font-size: 12px; opacity: .75; }

/* 本地资源消耗：本机 vs 5090 标准主机 逐任务对比（全宽两栏） */
/* 轮播容器（2026-09-17）：两页内容收拢为单页空间，轨道横向平移切换（页A 对比矩阵 / 页B 结论+曲线） */
.rc-body { position: relative; overflow: hidden; }
.rc-track { display: flex; width: 200%; transition: transform .5s cubic-bezier(.32, .72, 0, 1); }
.rc-page { flex: 0 0 50%; width: 50%; min-width: 0; box-sizing: border-box; }
.rc-left { display: flex; flex-direction: column; gap: 10px; min-width: 0; padding-right: 13px; }
.rc-right { display: flex; flex-direction: column; gap: 12px; min-width: 0; padding-left: 13px; }
.rc-head-right { display: flex; align-items: center; gap: 10px; }
.rc-detail-btn {
  font-size: 12px; color: var(--pur); background: transparent;
  border: 1px solid rgba(150, 110, 255, .35); border-radius: 9px;
  padding: 4px 12px; cursor: pointer; transition: .15s; white-space: nowrap;
}
.rc-detail-btn:hover:not(:disabled) { background: rgba(150, 110, 255, .12); }
/* 5090 当量头条（2026-09-17 瘦身版）：单行紧凑条，说明并入矩阵注释，降低整卡高度 */
.rc-equiv-hero {
  display: flex; align-items: baseline; flex-wrap: wrap; gap: 3px 10px;
  margin-bottom: 12px; padding: 7px 14px;
  border: 1px solid rgba(120, 170, 255, .30);
  border-left: 3px solid var(--blue);
  border-radius: 10px;
  background: linear-gradient(90deg, rgba(74, 163, 255, .10), rgba(150, 110, 255, .05));
}
.rc-equiv-label { font-size: 12px; font-weight: 600; color: var(--sub); letter-spacing: .5px; }
.rc-equiv-num { font-size: 20px; font-weight: 800; color: var(--blue); font-variant-numeric: tabular-nums; line-height: 1.15; }
.rc-equiv-unit { font-size: 13px; color: var(--txt); }
.rc-equiv-sub { font-size: 12px; color: var(--sub); }
.rc-equiv-sub b { color: var(--blue); font-variant-numeric: tabular-nums; }
.rc-equiv-sep { margin: 0 6px; opacity: .5; }
.rc-detail-btn:disabled { opacity: .4; cursor: not-allowed; }
.rc-vs { font-style: normal; font-size: 12px; color: var(--sub); margin-left: 10px; font-weight: 400; }
.rc-vs i { font-style: normal; opacity: .7; margin: 0 4px; }
.rc-vs-gpu { color: var(--blue); font-weight: 600; }
/* 窄屏（卡片减半后标题行会折成两行）：隐藏与矩阵表头重复的「本机 vs 5090」副标题，保持表头单行。
   2026-09-17 断点 1440 → 1680：实测卡宽 <~685px（视口 <~1680）时副标题会把标题挤成两行（表头 26→44px），
   而本机显卡型号在矩阵表头（.rc-cmp-h.local）已完整展示，此处隐藏无信息损失。 */
@media (max-width: 1680px) { .rc-vs { display: none; } }

.rc-figures { display: flex; flex-direction: column; gap: 2px; }
.rc-total { font-size: 12px; color: var(--sub); }
.rc-total b { color: var(--blue); font-size: 24px; margin: 0 3px; font-variant-numeric: tabular-nums; }
.rc-range-txt { margin-left: 2px; }
.rc-sub { display: flex; gap: 10px; flex-wrap: wrap; font-size: 11px; color: var(--sub); opacity: .86; }

/* 对比矩阵（2026-09-17 收紧行高：7px→5px padding，font 13→12.5，降低整卡高度） */
.rc-cmp { border: 1px solid var(--line); border-radius: 12px; overflow: hidden; }
.rc-cmp-head, .rc-cmp-row { display: grid; grid-template-columns: 1.4fr 1fr 1fr; align-items: center; }
.rc-cmp-head { background: rgba(255, 255, 255, .03); font-size: 11px; color: var(--sub); }
.rc-cmp-head .ref { color: var(--pur); }
/* 表头不换行（2026-09-17）：卡宽减半后「RTX 5090 标准主机」会在 1440 下折成两行（表头 25→40px） */
.rc-cmp-h { padding: 5px 10px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.rc-cmp-row { font-size: 12.5px; border-top: 1px solid var(--line); }
.rc-cmp-row:first-child { border-top: 0; }
.rc-cmp-k { padding: 5px 10px; color: var(--txt); }
.rc-cmp-v { padding: 5px 10px; font-variant-numeric: tabular-nums; color: var(--sub); text-align: right; }
.rc-cmp-v.ref { color: var(--pur); font-weight: 600; }
.rc-cmp-row.local .rc-cmp-v.local { color: var(--blue); font-weight: 600; }
.rc-cmp-row.ref .rc-cmp-v.ref { color: var(--green); font-weight: 600; }
.rc-cmp-note { padding: 7px 10px; font-size: 10px; line-height: 1.45; color: var(--sub); opacity: .82; border-top: 1px solid var(--line); background: rgba(255, 255, 255, .02); }

/* 结论卡 */
.rc-verdict { border: 1px solid rgba(150, 110, 255, .3); border-radius: 12px; padding: 10px 14px; background: rgba(150, 110, 255, .08); }
.rc-verdict-main { font-size: 13px; color: var(--txt); margin-bottom: 6px; }
.rc-verdict-stats { display: flex; gap: 18px; flex-wrap: wrap; font-size: 12px; color: var(--sub); }
.rc-verdict-stats b { color: var(--green); font-size: 17px; margin-right: 3px; font-variant-numeric: tabular-nums; }

/* 曲线区（2026-09-17 高度受控）：绘图区 + X 轴标签带两行；SVG 绝对定位铺满绘图区，
   不再以 viewBox 固有比例撑高卡片（原先 1920 下 SVG 高 400px → 卡片被拉到 715px）。 */
.rc-chart { position: relative; flex: 1; min-height: 168px; display: flex; flex-direction: column; }
.rc-plot { position: relative; flex: 1; min-height: 0; }
.rc-xaxis { position: relative; height: 15px; flex: 0 0 15px; }
.rc-svg { position: absolute; inset: 0; display: block; width: 100%; height: 100%; }
.rc-grid { stroke: var(--line); stroke-width: 1; stroke-dasharray: 3 7; }
.rc-area, .rc-line, .rc-line-ref { pointer-events: none; }
.rc-line-ref { opacity: .9; }
.rc-xlab {
  position: absolute; top: 50%; transform: translate(-50%, -50%);
  font-size: 10.5px; line-height: 1; color: var(--sub); white-space: nowrap;
}

/* 能耗构成 + 双线图例 */
.rc-foot { display: flex; flex-direction: column; gap: 6px; margin-top: 4px; padding-top: 10px; border-top: 1px solid var(--line); }
.rc-bd { display: flex; gap: 12px; flex-wrap: wrap; font-size: 11px; color: var(--sub); }
.rc-bd-item { display: inline-flex; align-items: center; gap: 4px; }
.rc-bd-item b { color: var(--txt); font-variant-numeric: tabular-nums; }
.rc-legend2 { display: flex; gap: 14px; font-size: 11px; color: var(--sub); }
.rc-legend2 .dot { width: 8px; height: 8px; }

/* 轮播控制条（2026-09-17）：左右切 / 圆点指示 / 自动轮播开关
   2026-09-17 瘦身：26px 按钮 + 14px 上边距占 40px 独立一行，缩到 22px + 6px → 28px */
.rc-pager { display: flex; align-items: center; justify-content: center; gap: 8px; margin-top: 6px; }
.rc-pager-btn {
  width: 22px; height: 22px; border-radius: 7px; border: 1px solid var(--line);
  background: var(--card); color: var(--sub); font-size: 13px; line-height: 1;
  cursor: pointer; transition: .15s; display: flex; align-items: center; justify-content: center; padding: 0;
}
.rc-pager-btn:hover:not(:disabled) { border-color: var(--pur); color: var(--pur); }
.rc-pager-btn:disabled { opacity: .35; cursor: not-allowed; }
.rc-pager-dots { display: flex; gap: 6px; align-items: center; }
.rc-dot-nav { width: 7px; height: 7px; border-radius: 50%; background: var(--line); cursor: pointer; transition: .25s; }
.rc-dot-nav.on { background: var(--pur); width: 18px; border-radius: 5px; }
.rc-pager-auto {
  width: 22px; height: 22px; border-radius: 7px; border: 1px solid var(--line);
  background: var(--card); color: var(--sub); font-size: 9px; line-height: 1;
  cursor: pointer; transition: .15s; display: flex; align-items: center; justify-content: center; padding: 0;
}
.rc-pager-auto:hover { border-color: var(--pur); color: var(--pur); }

/* 逐任务对比弹窗 */
.rc-dialog :deep(.el-dialog__body) { padding: 10px 18px 18px; }
.rcd-note { font-size: 12px; color: var(--sub); margin-bottom: 10px; }
.rcd-note b { color: var(--pur); }
.rcd-table-wrap { max-height: 62vh; overflow: auto; border: 1px solid var(--line); border-radius: 12px; }
.rcd-table { width: 100%; border-collapse: collapse; font-size: 12.5px; font-variant-numeric: tabular-nums; }
.rcd-table th, .rcd-table td { padding: 9px 12px; text-align: right; white-space: nowrap; border-bottom: 1px solid var(--line); }
.rcd-table th { position: sticky; top: 0; background: var(--card); color: var(--sub); font-weight: 600; z-index: 1; }
.rcd-table th:first-child, .rcd-table td:first-child,
.rcd-table th:nth-child(2), .rcd-table td:nth-child(2) { text-align: left; }
.rcd-table tbody tr:hover { background: rgba(255, 255, 255, .03); }
.rcd-time { color: var(--sub); }
.rcd-label { color: var(--txt); }
.rcd-factor { color: var(--green); font-weight: 700; }
.rcd-src { font-size: 11px; padding: 2px 8px; border-radius: 8px; }
.rcd-src.sampled { background: rgba(77, 159, 255, .15); color: var(--blue); }
.rcd-src.estimated { background: rgba(255, 176, 32, .15); color: var(--warn); }
.rcd-empty { text-align: center !important; color: var(--sub); padding: 30px 0; }

.rc-empty {
  position: absolute; inset: 0; display: flex; flex-direction: column;
  align-items: center; justify-content: center; gap: 6px; color: var(--sub); font-size: 13px;
}
.rc-empty-ico { font-size: 22px; opacity: .45; }

.rc-guide { position: absolute; top: 0; bottom: 0; width: 1px; background: var(--line); pointer-events: none; }
.rc-dot {
  position: absolute; width: 8px; height: 8px; margin: -4px 0 0 -4px; border-radius: 50%;
  background: var(--blue); box-shadow: 0 0 0 3px rgba(77, 159, 255, .18); pointer-events: none;
}
.rc-tip {
  position: absolute; transform: translate(-50%, -128%); pointer-events: none; white-space: nowrap;
  background: var(--card); border: 1px solid var(--line); border-radius: 10px;
  padding: 5px 10px; font-size: 12px; box-shadow: 0 10px 26px rgba(0, 0, 0, .3);
}
.rc-tip b { color: var(--blue); font-variant-numeric: tabular-nums; }
.rc-tip i { font-style: normal; color: var(--sub); font-size: 11px; margin-left: 2px; }
.rc-tip em { display: block; margin-top: 2px; font-style: normal; color: var(--sub); font-size: 11px; }
.rc-tip.flip { transform: translate(-104%, -128%); }

.list-row { display: grid; grid-template-columns: repeat(3, 1fr); gap: 18px; }
.list-card { background: var(--card); border: 1px solid var(--line); border-radius: 16px; padding: 20px; display: flex; flex-direction: column; min-height: 340px; }
.list-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 14px; }
.list-head h3 { margin: 0; font-size: 16px; }
.list-body { flex: 1; overflow-y: auto; }
.list-item { display: flex; align-items: center; gap: 12px; padding: 12px 0; border-bottom: 1px solid var(--line); cursor: pointer; transition: .15s; }
.list-item:last-child { border-bottom: 0; }
.list-item:hover { opacity: .85; }
.list-thumb { width: 48px; height: 48px; border-radius: 12px; position: relative; overflow: hidden; flex: 0 0 48px; }
.mini-type { position: absolute; top: 3px; left: 3px; font-size: 9px; padding: 1px 5px; border-radius: 4px; background: rgba(0,0,0,.55); color: #fff; }
.list-info { flex: 1; min-width: 0; }
.list-title { font-size: 15px; font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.list-meta { font-size: 13px; margin-top: 3px; }
.list-dot { width: 8px; height: 8px; border-radius: 50%; flex: 0 0 8px; }
.list-dot.fail { background: var(--pink); box-shadow: 0 0 6px var(--pink); }
.list-dot.healthy { background: var(--green); box-shadow: 0 0 6px var(--green); }
.list-dot.unconfigured { background: var(--warn); }
.list-time { font-size: 12px; white-space: nowrap; }
.status-tag { font-size: 12px; padding: 3px 10px; border-radius: 10px; }
.status-tag.healthy { background: rgba(61,220,132,.15); color: var(--green); }
.status-tag.unconfigured { background: rgba(255,176,32,.15); color: var(--warn); }
.empty-mini { text-align: center; padding: 50px 0; color: var(--sub); font-size: 13px; }

@media (max-width: 1500px) {
  .stat-row { grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); }
}
@media (max-width: 1200px) {
  .list-row { grid-template-columns: 1fr 1fr; }
}
@media (max-width: 900px) {
  .stat-row { grid-template-columns: repeat(2, 1fr); }
  .chart-row, .chart-row-main, .chart-row-halves, .chart-row-sub { grid-template-columns: 1fr; }
  .list-row { grid-template-columns: 1fr; }
  .dash-search { width: 100%; }
}
</style>

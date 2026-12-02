<script setup>
import { ref, reactive, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { getHardwareStats } from '../api.js'

// ===================== 常量 =====================
const BTN = 54
const MARGIN = 12
const SNAP_DIST = 56
const DRAG_THRESHOLD = 5
const LS_STATE = 'manju_hw_orb_state'

// ===================== 实时数据 =====================
const stats = reactive({ cpu: null, mem: null, disk: null, gpus: [], ts: 0 })
const online = ref(true)
let timer = null
let histTimer = null
// 主指标历史（用于迷你实时折线）：优先 GPU 利用率，否则 CPU 利用率
const history = reactive([]) // 每个元素 {gpu:number|null, cpu:number|null}
const HIST_MAX = 40

// ===================== 位置 + 形态持久化（重启服务/刷新都不丢） =====================
function loadHwState() {
  const def = { x: MARGIN, y: window.innerHeight - BTN - MARGIN, open: false }
  try {
    const raw = localStorage.getItem(LS_STATE)
    if (raw) {
      const o = JSON.parse(raw)
      if (typeof o.x === 'number' && typeof o.y === 'number') { def.x = o.x; def.y = o.y }
      if (typeof o.open === 'boolean') def.open = o.open
    }
  } catch (e) { /* ignore */ }
  return def
}
const _init = loadHwState()
const pos = reactive({ x: _init.x, y: _init.y })
const open = ref(_init.open)
function saveState() {
  try {
    localStorage.setItem(LS_STATE, JSON.stringify({
      x: Math.round(pos.x), y: Math.round(pos.y), open: open.value,
    }))
  } catch (e) { /* ignore */ }
}
watch(open, () => saveState())

function fmtBytes(b) {
  if (b == null) return '—'
  const g = b / 1024 / 1024 / 1024
  if (g >= 1) return g.toFixed(1) + ' GB'
  const m = b / 1024 / 1024
  return m.toFixed(0) + ' MB'
}
function fmtPct(v) {
  return v == null ? '—' : (Math.round(v * 10) / 10) + '%'
}
function barColor(v, base) {
  if (v == null) return base || '#5c6070'
  if (v >= 85) return '#ff5e7d'
  if (v >= 60) return '#ffb454'
  return base || '#4ade80'
}
function barStyle(v, base) {
  const c = barColor(v, base)
  return {
    width: (v || 0) + '%',
    background: c,
    boxShadow: `0 0 7px 1px ${c}`,
  }
}

const primary = computed(() => {
  if (stats.gpus && stats.gpus.length) {
    const g = stats.gpus[0]
    return { label: 'GPU', value: g.utilization, sub: g.name || 'GPU' }
  }
  if (stats.cpu) return { label: 'CPU', value: stats.cpu.percent, sub: (stats.cpu.count_logical || '?') + ' 核' }
  return { label: '—', value: null, sub: '' }
})

const ringColor = computed(() => {
  const v = primary.value.value
  if (v == null) return '#5c6070'
  if (v >= 85) return '#ff5e7d'
  if (v >= 60) return '#ffb454'
  return '#4ade80'
})
const RING_R = 25
const RING_C = 2 * Math.PI * RING_R
const ringOffset = computed(() => {
  const v = primary.value.value
  const p = v == null ? 0 : Math.max(0, Math.min(100, v)) / 100
  return RING_C * (1 - p)
})

// 迷你折线（GPU / CPU 双线）
const sparkPoints = computed(() => {
  const n = history.length
  if (!n) return { gpu: '', cpu: '' }
  const w = 100, h = 28
  const toPath = (key) => {
    let started = false
    let d = ''
    history.forEach((p, i) => {
      const val = p[key]
      if (val == null) return
      const x = (i / (HIST_MAX - 1)) * w
      const y = h - (Math.max(0, Math.min(100, val)) / 100) * h
      d += (started ? ' L' : 'M') + x.toFixed(1) + ' ' + y.toFixed(1)
      started = true
    })
    return d
  }
  return { gpu: toPath('gpu'), cpu: toPath('cpu') }
})

async function refresh() {
  try {
    const d = await getHardwareStats()
    if (d) {
      stats.cpu = d.cpu
      stats.mem = d.mem
      stats.disk = d.disk
      stats.gpus = d.gpus || []
      stats.ts = d.ts || Math.floor(Date.now() / 1000)
      online.value = true
      history.push({
        gpu: stats.gpus.length ? stats.gpus[0].utilization : null,
        cpu: stats.cpu ? stats.cpu.percent : null,
      })
      if (history.length > HIST_MAX) history.shift()
    }
  } catch (e) {
    online.value = false
  }
}

// ===================== 悬浮球拖动 + 磁吸 =====================
const dragging = ref(false)

function clampPos(p) {
  const o = p || pos
  const W = window.innerWidth, H = window.innerHeight
  o.x = Math.max(0, Math.min(o.x, W - BTN))
  o.y = Math.max(0, Math.min(o.y, H - BTN))
  return o
}
let startPX = 0, startPY = 0, startX = 0, startY = 0, moved = false
function onPointerDown(e) {
  if (e.button !== undefined && e.button !== 0) return
  startPX = e.clientX; startPY = e.clientY
  startX = pos.x; startY = pos.y
  moved = false
  window.addEventListener('pointermove', onPointerMove)
  window.addEventListener('pointerup', onPointerUp)
  e.preventDefault()
}
function onPointerMove(e) {
  const dx = e.clientX - startPX, dy = e.clientY - startPY
  if (!moved && Math.hypot(dx, dy) > DRAG_THRESHOLD) { moved = true; dragging.value = true }
  if (!dragging.value) return
  pos.x = startX + dx
  pos.y = startY + dy
  clampPos()
}
function onPointerUp() {
  window.removeEventListener('pointermove', onPointerMove)
  window.removeEventListener('pointerup', onPointerUp)
  dragging.value = false
  if (moved) {
    const W = window.innerWidth, H = window.innerHeight
    const dL = pos.x, dR = (W - BTN) - pos.x, dT = pos.y, dB = (H - BTN) - pos.y
    if (dL < SNAP_DIST) pos.x = MARGIN
    else if (dR < SNAP_DIST) pos.x = W - BTN - MARGIN
    if (dT < SNAP_DIST) pos.y = MARGIN
    else if (dB < SNAP_DIST) pos.y = H - BTN - MARGIN
    saveState()
  } else {
    open.value = !open.value
  }
}
function onResize() { clampPos() }

const PANEL_H = 58 // 细长条高度
const PANEL_GAP = 6
const panelStyle = computed(() => {
  const W = window.innerWidth
  // 面板在 .hw-orb-root 内部定位，所以全部用相对球的局部坐标
  const s = {}
  s.top = (BTN / 2 - PANEL_H / 2) + 'px' // 垂直中线对齐球中心
  // 球在左半屏 → 长条向右连在球右边；右半屏 → 长条向左连在球左边
  if (pos.x + BTN / 2 < W / 2) {
    s.left = (BTN + PANEL_GAP) + 'px'
    s.right = 'auto'
  } else {
    s.left = 'auto'
    s.right = (BTN + PANEL_GAP) + 'px'
  }
  return s
})

onMounted(() => {
  window.addEventListener('resize', onResize)
  refresh()
  timer = setInterval(refresh, 1000) // 1s 实时刷新
})
onBeforeUnmount(() => {
  window.removeEventListener('pointermove', onPointerMove)
  window.removeEventListener('pointerup', onPointerUp)
  window.removeEventListener('resize', onResize)
  if (timer) clearInterval(timer)
})
</script>

<template>
  <div class="hw-orb-root" :class="{ dragging }" :style="{ left: pos.x + 'px', top: pos.y + 'px' }">
    <!-- 悬浮球按钮 -->
    <button
      class="hw-btn"
      :class="{ off: !online }"
      @pointerdown="onPointerDown"
      :title="primary.label + ' ' + fmtPct(primary.value) + ' · 拖动可移动 · 点击查看硬件占用'"
    >
      <svg class="hw-ring" viewBox="0 0 54 54" width="54" height="54">
        <circle cx="27" cy="27" :r="RING_R" class="hw-ring-bg" />
        <circle
          cx="27" cy="27" :r="RING_R" class="hw-ring-fg"
          :stroke="ringColor"
          :stroke-dasharray="RING_C"
          :stroke-dashoffset="ringOffset"
        />
      </svg>
      <span class="hw-center">
        <span class="hw-val">{{ primary.value == null ? '—' : Math.round(primary.value) }}</span>
        <span class="hw-unit">%</span>
      </span>
      <span v-if="!online" class="hw-off-dot"></span>
    </button>

    <!-- 展开面板 -->
    <transition name="hw-pop">
      <!-- 紧凑横向长条：紧贴悬浮球，仅再次点击球关闭 -->
      <transition name="hw-pop">
        <div v-if="open" class="hw-panel" :style="panelStyle" @click.stop>
          <div v-if="stats.cpu" class="hw-item">
            <div class="hw-i-head"><span class="hw-i-name">CPU</span><span v-if="!online" class="hw-i-off">离线</span></div>
            <div class="hw-i-val">{{ fmtPct(stats.cpu.percent) }}</div>
            <div class="hw-mini"><i :style="barStyle(stats.cpu.percent)"></i></div>
          </div>

          <div v-if="stats.mem" class="hw-item">
            <div class="hw-i-head"><span class="hw-i-name">内存</span></div>
            <div class="hw-i-val">{{ fmtPct(stats.mem.percent) }}</div>
            <div class="hw-mini"><i :style="barStyle(stats.mem.percent, '#8f94ff')"></i></div>
          </div>

          <div v-if="stats.disk" class="hw-item">
            <div class="hw-i-head"><span class="hw-i-name">磁盘 {{ stats.disk.path }}</span></div>
            <div class="hw-i-val">{{ fmtPct(stats.disk.percent) }}</div>
            <div class="hw-mini"><i :style="barStyle(stats.disk.percent)"></i></div>
          </div>

          <div v-for="g in stats.gpus" :key="g.index" class="hw-item gpu">
            <div class="hw-i-head">
              <span class="hw-i-name">GPU{{ g.index }}</span>
              <span v-if="g.temperature != null" class="hw-i-tmp" :class="{ hot: g.temperature >= 80 }">{{ Math.round(g.temperature) }}°</span>
            </div>
            <div class="hw-i-val">{{ fmtPct(g.utilization) }}</div>
            <div class="hw-mini"><i :style="barStyle(g.utilization)"></i></div>
          </div>

          <div v-if="!stats.gpus.length" class="hw-item hw-note">无 GPU</div>
        </div>
      </transition>
    </transition>
  </div>
</template>

<style scoped>
.hw-orb-root { position: fixed; z-index: 2680; user-select: none; transition: left .28s cubic-bezier(.2,.85,.25,1), top .28s cubic-bezier(.2,.85,.25,1); }
.hw-orb-root.dragging { transition: none; }

.hw-btn {
  position: relative; width: 54px; height: 54px; border-radius: 50%;
  /* 悬浮球主题令牌（默认=深色主题）*/
  --orb-fg: #fff;
  --orb-bg-1: #2b3242;
  --orb-bg-2: #1c2230;
  --orb-gloss: rgba(255,255,255,.18);
  --orb-ring-track: rgba(255,255,255,.14);
  --orb-border: transparent;
  --orb-shadow: 0 8px 24px rgba(0,0,0,.4), inset 0 1px 1px rgba(255,255,255,.12);
  border: 1px solid var(--orb-border); cursor: grab; color: var(--orb-fg);
  background: radial-gradient(circle at 30% 30%, var(--orb-gloss), transparent 50%),
              linear-gradient(135deg, var(--orb-bg-1) 0%, var(--orb-bg-2) 100%);
  box-shadow: var(--orb-shadow);
  display: flex; align-items: center; justify-content: center;
  transition: transform .18s, box-shadow .18s, background .3s, color .3s; touch-action: none;
}
.hw-orb-root.dragging .hw-btn { cursor: grabbing; }
.hw-btn:hover { transform: scale(1.06); }
.hw-btn.off { filter: grayscale(.6) brightness(.8); }

.hw-ring { position: absolute; inset: 0; transform: rotate(-90deg); pointer-events: none; }
.hw-ring-bg { fill: none; stroke: var(--orb-ring-track); stroke-width: 4; }
.hw-ring-fg { fill: none; stroke-width: 4; stroke-linecap: round; transition: stroke-dashoffset .4s ease, stroke .3s; }

.hw-center { position: relative; display: flex; align-items: baseline; color: var(--orb-fg); font-weight: 800; }
.hw-val { font-size: 17px; line-height: 1; font-variant-numeric: tabular-nums; }
.hw-unit { font-size: 10px; margin-left: 1px; opacity: .8; }

.hw-off-dot { position: absolute; top: -2px; right: -2px; width: 11px; height: 11px; border-radius: 50%; background: #ff5e7d; border: 2px solid var(--orb-bg-2); }

/* 面板：紧贴球的细长条 */
.hw-panel {
  /* 面板主题令牌（默认=深色主题）*/
  --orb-track: rgba(255,255,255,.13);
  --orb-panel-shadow: 0 10px 28px rgba(0,0,0,.4);
  position: absolute; display: flex; flex-direction: row; align-items: stretch;
  min-width: 0; max-width: 94vw; height: 50px; padding: 0;
  background: color-mix(in srgb, var(--card, #1b1b26) 96%, transparent);
  border: 1px solid color-mix(in srgb, var(--line, #2f2f3d) 80%, transparent);
  border-radius: 25px; color: var(--txt, #eee);
  box-shadow: var(--orb-panel-shadow); backdrop-filter: blur(14px) saturate(1.2);
  z-index: 2681; overflow: hidden;
}
.hw-panel::-webkit-scrollbar { height: 6px; }
.hw-panel::-webkit-scrollbar-thumb { background: var(--line, #3a3a4a); border-radius: 3px; }

/* 细长条里的单项 */
.hw-item {
  flex: 0 0 auto; min-width: 78px; padding: 7px 12px; display: flex; flex-direction: column;
  justify-content: center; gap: 4px; border-right: 1px solid color-mix(in srgb, var(--line, #2f2f3d) 70%, transparent);
}
.hw-item:last-child { border-right: none; }
.hw-item.gpu { background: color-mix(in srgb, rgba(143,148,255,.08) 60%, transparent); }
.hw-i-head { display: flex; align-items: center; gap: 5px; flex-shrink: 0; }
.hw-i-name { font-size: 10px; font-weight: 600; color: var(--sub, #9ca2b3); white-space: nowrap; }
.hw-i-tmp { font-size: 9.5px; color: #8f94ff; font-variant-numeric: tabular-nums; }
.hw-i-tmp.hot { color: #ff8da0; }
.hw-i-off { font-size: 9px; color: #ff5e7d; }
.hw-i-val { font-size: 14px; font-weight: 800; color: var(--txt, #fff); line-height: 1; font-variant-numeric: tabular-nums; flex-shrink: 0; }
.hw-mini { height: 6px; border-radius: 3px; background: var(--orb-track, var(--bg-2, #2a2a38)); overflow: hidden; flex-shrink: 0; }
.hw-mini i { display: block; height: 100%; border-radius: 3px; transition: width .5s ease; filter: brightness(1.15) saturate(1.2); }

.hw-head { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; }
.hw-title { display: flex; align-items: center; gap: 6px; font-weight: 700; font-size: 13px; color: var(--txt, #f0f0f5); flex: 1; }
.hw-title svg { color: #8f94ff; }
.hw-live { display: flex; align-items: center; gap: 4px; font-size: 10px; color: #4ade80; font-weight: 600; }
.hw-live.off { color: #ff5e7d; }
.hw-dot { width: 7px; height: 7px; border-radius: 50%; background: currentColor; animation: hwBlink 1.4s ease-in-out infinite; }
@keyframes hwBlink { 0%,100% { opacity: 1 } 50% { opacity: .3 } }
.hw-x { background: transparent; border: none; color: var(--sub, #8b90a4); cursor: pointer; font-size: 17px; line-height: 1; padding: 0 4px; border-radius: 6px; }
.hw-x:hover { color: #fff; background: var(--bg-2, #262633); }

.hw-spark { margin-bottom: 10px; background: var(--bg-2, #16161f); border-radius: 8px; padding: 6px 6px 2px; }
.hw-spark-gpu { stroke: #4ade80; stroke-width: 1.4; }
.hw-spark-cpu { stroke: #6f9bff; stroke-width: 1.4; }
.hw-spark-leg { display: flex; gap: 12px; font-size: 9.5px; color: var(--sub, #7a8094); margin-top: 2px; }
.hw-spark-leg .gpu { color: #4ade80; }
.hw-spark-leg .cpu { color: #6f9bff; }

.hw-card { flex: 0 0 auto; width: 156px; background: color-mix(in srgb, var(--bg-2, #20202c) 60%, transparent); border: 1px solid var(--line, #2a2a38); border-radius: 10px; padding: 8px 10px; }
.hw-card.gpu { border-color: rgba(143,148,255,.3); }
.hw-card-top { display: flex; align-items: baseline; gap: 6px; }
.hw-name { flex: 1; min-width: 0; font-size: 11.5px; font-weight: 600; color: var(--txt, #e8e8ef); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.hw-num { font-size: 14px; font-weight: 800; color: #fff; font-variant-numeric: tabular-nums; }
.hw-meta { font-size: 9.5px; color: var(--sub, #7a8094); white-space: nowrap; }
.hw-meta.hot { color: #ff8da0; }
.hw-bar { height: 6px; background: var(--bg-2, #2a2a38); border-radius: 3px; overflow: hidden; margin-top: 6px; }
.hw-bar.thin { height: 4px; margin-top: 4px; }
.hw-fill { height: 100%; border-radius: 3px; transition: width .5s ease; }
.hw-cores { display: flex; align-items: flex-end; gap: 2px; height: 22px; margin-top: 6px; }
.hw-core { width: 5px; border-radius: 2px 2px 0 0; min-height: 3px; transition: height .4s ease; }
.hw-gpu-row { display: flex; justify-content: space-between; gap: 8px; font-size: 10px; color: var(--sub, #9ca2b3); margin-top: 6px; }

.hw-note { font-size: 11px; color: var(--sub, #7a8094); padding: 4px 0; text-align: center; }
.hw-foot { font-size: 9.5px; color: #5c6070; text-align: right; margin-top: 4px; font-variant-numeric: tabular-nums; }

.hw-pop-enter-active, .hw-pop-leave-active { transition: opacity .2s, transform .2s; }
.hw-pop-enter-from, .hw-pop-leave-to { opacity: 0; transform: translateY(8px) scale(.97); }

/* ---------- 浅色主题适配（html.light）---------- */
html.light .hw-btn {
  --orb-fg: #1d2129;
  --orb-bg-1: #ffffff;
  --orb-bg-2: #e6ebf3;
  --orb-gloss: rgba(255,255,255,.9);
  --orb-ring-track: rgba(20,26,40,.12);
  --orb-border: rgba(20,26,40,.08);
  --orb-shadow: 0 8px 22px rgba(30,45,80,.18), inset 0 1px 1px rgba(255,255,255,.9);
}
html.light .hw-panel {
  --orb-track: rgba(20,26,40,.12);
  --orb-panel-shadow: 0 12px 30px rgba(30,45,80,.18);
}
</style>

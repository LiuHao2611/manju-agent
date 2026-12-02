<script setup>
// 轻量 SVG 折线图（零依赖）：手机状态历史趋势
import { computed } from 'vue'
const props = defineProps({
  rows: { type: Array, default: () => [] },
  field: { type: String, default: 'cpu' },
  label: { type: String, default: '' },
  unit: { type: String, default: '' },
  color: { type: String, default: '#8a5cff' },
  max: { type: Number, default: 100 },
})
const W = 600, H = 160, PAD = 24
const pts = computed(() => {
  const rows = props.rows || []
  if (!rows.length) return ''
  return rows.map((r, i) => {
    const x = PAD + (i / Math.max(1, rows.length - 1)) * (W - 2 * PAD)
    const v = Math.max(0, Math.min(props.max, Number(r[props.field]) || 0))
    const y = H - PAD - (v / props.max) * (H - 2 * PAD)
    return `${x.toFixed(1)},${y.toFixed(1)}`
  }).join(' ')
})
const last = computed(() => {
  const rows = props.rows || []
  if (!rows.length) return null
  const v = rows[rows.length - 1][props.field]
  return v == null ? '—' : Number(v).toFixed(props.max <= 50 ? 1 : 0)
})
const has = computed(() => (props.rows || []).length > 1)
function fmtTime(ts) { return ts ? new Date(ts * 1000).toLocaleTimeString('zh-CN', { hour12: false }) : '' }
const t0 = computed(() => props.rows?.[0]?.ts ? fmtTime(props.rows[0].ts) : '')
const t1 = computed(() => props.rows?.length ? fmtTime(props.rows[props.rows.length - 1].ts) : '')
</script>

<template>
  <div class="trend">
    <div class="trend-head">
      <span class="tl">{{ label }}</span>
      <b class="tv" :style="{ color }">{{ last }}<small>{{ unit }}</small></b>
    </div>
    <svg :viewBox="`0 0 ${W} ${H}`" preserveAspectRatio="none" class="chart">
      <line v-for="g in [0,0.5,1]" :key="g" :x1="PAD" :x2="W-PAD"
        :y1="PAD + g*(H-2*PAD)" :y2="PAD + g*(H-2*PAD)" class="grid"/>
      <polyline v-if="has" :points="pts" fill="none" :stroke="color" stroke-width="2"
        stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/>
      <text v-if="!has" :x="W/2" :y="H/2" text-anchor="middle" class="empty">采集中…</text>
    </svg>
    <div class="trend-foot"><span>{{ t0 }}</span><span>{{ t1 }}</span></div>
  </div>
</template>

<style scoped>
.trend { padding:14px 16px; border:1px solid var(--line); border-radius:12px; background:var(--bg-2); min-width:0; }
.trend-head { display:flex; align-items:baseline; justify-content:space-between; margin-bottom:8px; }
.tl { font-size:12px; color:var(--sub); }
.tv { font-size:20px; font-weight:600; }
.tv small { font-size:11px; margin-left:2px; opacity:.8; }
.chart { width:100%; height:96px; display:block; overflow:visible; }
.grid { stroke:var(--line); stroke-width:.5; stroke-dasharray:3 4; }
.empty { fill:var(--sub); font-size:12px; }
.trend-foot { display:flex; justify-content:space-between; margin-top:6px; font-size:10px; color:var(--sub); }
</style>

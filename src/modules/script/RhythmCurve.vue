<template>
  <div class="rc">
    <div class="rc__head">
      <h4><span class="sci__idx">04</span>节奏曲线</h4>
      <span class="u2-mono u2-tiny u2-dim">{{ points.length }} 场</span>
    </div>

    <svg class="rc__svg" :viewBox="`0 0 ${W} ${H}`" preserveAspectRatio="none">
      <!-- 网格与强度刻度 -->
      <line v-for="g in gridY" :key="'g' + g" :x1="0" :x2="W" :y1="g.y" :y2="g.y" class="rc__grid" />
      <text v-for="g in gridY" :key="'t' + g" x="2" :y="g.y - 3" class="rc__axis">{{ g.label }}</text>

      <!-- 冲突强度面积 + 折线 -->
      <polygon v-if="points.length" :points="areaPoints" class="rc__area" />
      <polyline v-if="points.length" :points="linePoints" class="rc__line" />

      <!-- 场次节点 -->
      <g v-for="(p, i) in points" :key="'p' + i">
        <circle :cx="p.x" :cy="p.y" :r="i === currentSceneIndex ? 3.4 : 2" class="rc__dot" />
        <text :x="p.x" :y="H - 2" class="rc__scene" text-anchor="middle">{{ i + 1 }}</text>
      </g>

      <!-- 三钩子标记（文档 T7：叠加三钩子标记点） -->
      <g v-for="h in hooks" :key="h.key">
        <line :x1="h.x" :x2="h.x" :y1="8" :y2="H - 10" class="rc__hook-line" />
        <text
          :x="h.key === 'hook_open' ? 14 : (h.key === 'hook_mid' ? W / 2 : W - 14)"
          y="7"
          class="rc__hook-label"
          :text-anchor="h.key === 'hook_open' ? 'start' : (h.key === 'hook_end' ? 'end' : 'middle')"
        >{{ h.label }}</text>
      </g>
    </svg>

    <p class="rc__legend u2-tiny u2-dim">
      横轴=场序 · 纵轴=冲突强度（由节拍与台词估算，仅作提示）· 竖线=钩子位置
    </p>
    <p v-if="missingHooks.length" class="rc__warn u2-tiny">
      {{ missingHooks.join('、') }}还没写，成片容易在这里掉人。
    </p>
  </div>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  // [{ scene_id, index, beat, lines: [{ kind, emotion, text }] }]
  scenes: { type: Array, default: () => [] },
  // { hook_open, hook_mid, hook_end }
  episode: { type: Object, default: null },
  currentSceneIndex: { type: Number, default: -1 },
})

const W = 288
const H = 68
const TOP = 10
const BOTTOM = 14

/**
 * 冲突强度估算（启发式，非精确预测，符合文档 A12「只做提示」）：
 *   基础值 2 → 节拍含冲突词 +2、转折词 +1.5 → 对白/独白密度 +0..2 → 封顶 10
 * 不调用任何模型，纯本地计算。
 */
function intensity(scene) {
  let v = 2
  const beat = scene.beat || ''
  if (/冲突|争执|争吵|对峙|危机|追杀|暴力|逼|威胁/.test(beat)) v += 2
  if (/反转|揭示|真相|揭露|意外|突变|发现/.test(beat)) v += 1.5
  if (/悬念|危机|生死|决/.test(beat)) v += 1
  const lines = scene.lines || []
  const dialogue = lines.filter((l) => l.kind === 'dialogue').length
  const inner = lines.filter((l) => l.kind === 'inner' || l.kind === 'voiceover').length
  v += Math.min(2, dialogue * 0.25 + inner * 0.4)
  const emo = lines.map((l) => l.emotion || '').join('')
  if (/怒|怕|痛|颤|急/.test(emo)) v += 1
  return Math.max(0, Math.min(10, v))
}

const points = computed(() => {
  const n = props.scenes.length
  if (!n) return []
  return props.scenes.map((s, i) => {
    const x = n === 1 ? W / 2 : (i / (n - 1)) * (W - 8) + 4
    const v = intensity(s)
    const y = TOP + (1 - v / 10) * (H - TOP - BOTTOM)
    return { x, y, v }
  })
})

const linePoints = computed(() => points.value.map((p) => `${p.x},${p.y}`).join(' '))
const areaPoints = computed(() => {
  const ps = points.value
  if (!ps.length) return ''
  const base = H - BOTTOM
  return `${ps[0].x},${base} ${linePoints.value} ${ps[ps.length - 1].x},${base}`
})

const gridY = computed(() => [
  { y: TOP, label: '10' },
  { y: TOP + (H - TOP - BOTTOM) / 2, label: '5' },
  { y: H - BOTTOM + 1, label: '0' },
])

// 钩子按场序落在横轴上：开场=第1场、中段=中点、结尾=最后一场
const hooks = computed(() => {
  const n = points.value.length
  if (!n) return []
  const e = props.episode || {}
  return [
    { key: 'hook_open', label: '开场', x: points.value[0].x, filled: !!e.hook_open },
    { key: 'hook_mid', label: '反转', x: points.value[Math.floor((n - 1) / 2)].x, filled: !!e.hook_mid },
    { key: 'hook_end', label: '悬念', x: points.value[n - 1].x, filled: !!e.hook_end },
  ]
})

const missingHooks = computed(() => {
  const e = props.episode || {}
  const out = []
  if (!e.hook_open) out.push('开场')
  if (!e.hook_mid) out.push('中段反转')
  if (!e.hook_end) out.push('结尾悬念')
  return out
})
</script>

<style scoped>
.rc { padding: 14px; border-bottom: 1px solid var(--u2-line); }
.rc__head { display: flex; align-items: center; gap: 6px; margin-bottom: 8px; }
.rc__head h4 { display: flex; align-items: center; gap: 6px; font-size: 11px; font-weight: 600; color: var(--u2-ink-2); margin: 0; }
.rc__svg { display: block; width: 100%; height: 78px; overflow: visible; }
.rc__grid { stroke: var(--u2-line); stroke-width: 0.5; stroke-dasharray: 2 3; }
.rc__axis { fill: var(--u2-ink-4); font-size: 5px; font-family: var(--u2-f-mono); }
.rc__area { fill: var(--u2-primary-soft); opacity: 0.45; }
.rc__line { fill: none; stroke: var(--u2-primary); stroke-width: 1.3; stroke-linejoin: round; }
.rc__dot { fill: var(--u2-primary); }
.rc__scene { fill: var(--u2-ink-4); font-size: 6px; font-family: var(--u2-f-mono); }
.rc__hook-line { stroke: var(--u2-amber); stroke-width: 0.6; stroke-dasharray: 2 2; opacity: 0.8; }
.rc__hook-label { fill: var(--u2-amber); font-size: 6px; font-family: var(--u2-f-ui); }
.rc__legend { margin: 4px 0 0; line-height: 1.6; }
.rc__warn {
  margin: 6px 0 0; padding: 5px 7px;
  background: var(--u2-amber-soft); border-left: 2px solid var(--u2-amber);
  color: var(--u2-amber); line-height: 1.6;
}
</style>

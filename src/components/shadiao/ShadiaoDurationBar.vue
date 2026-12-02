<script setup>
// 时长合计条（设计文档 §3.3）：Σdur 与 TTS 估算双口径 + 缺内容行数
import { computed } from 'vue'
import { durationSummary } from '../../composables/useShadiaoData'

const props = defineProps({ rows: { type: Array, default: () => [] }, cps: { type: Number, default: 4.5 } })

const s = computed(() => durationSummary(props.rows, props.cps))
const emptyRows = computed(() => props.rows.filter((r) => !String(r.desc || '').trim() && !String(r.lines || '').trim()).length)
const pct = computed(() => {
  const m = s.value.maxDur
  return m > 0 ? Math.round((s.value.sumDur / m) * 100) : 0
})
const pct2 = computed(() => {
  const m = s.value.maxDur
  return m > 0 ? Math.round((s.value.ttsEst / m) * 100) : 0
})

function fmt(sec) {
  if (!Number.isFinite(sec) || sec <= 0) return '0.0s'
  return sec.toFixed(1) + 's'
}
</script>

<template>
  <div class="sd-durbar">
    <div class="sd-dur-item">
      <label>Σ 镜头时长</label>
      <b>{{ fmt(s.sumDur) }}</b>
      <div class="sd-bar"><i :style="{ width: pct + '%' }"></i></div>
    </div>
    <div class="sd-dur-item">
      <label>TTS 估算（{{ cps }} 字/秒）</label>
      <b>{{ fmt(s.ttsEst) }}</b>
      <div class="sd-bar alt"><i :style="{ width: pct2 + '%' }"></i></div>
    </div>
    <div class="sd-dur-tip">
      <span v-if="emptyRows" class="sd-warn">⚠ {{ emptyRows }} 行缺画面/台词</span>
      <span v-else>✅ 全部镜头有内容</span>
      <span class="sd-tip-sub">建议单集 1-3 分钟；台词 ≤30 字更自然</span>
    </div>
  </div>
</template>

<style scoped>
.sd-durbar { display: flex; align-items: center; gap: 18px; background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 8px 14px; flex-wrap: wrap; }
.sd-dur-item { min-width: 180px; }
.sd-dur-item label { font-size: 11px; color: var(--sub); display: block; }
.sd-dur-item b { font-size: 16px; }
.sd-bar { height: 5px; background: rgba(139, 147, 167, .18); border-radius: 3px; margin-top: 4px; overflow: hidden; }
.sd-bar i { display: block; height: 100%; background: var(--blue); border-radius: 3px; transition: width .2s; }
.sd-bar.alt i { background: var(--pink); }
.sd-dur-tip { display: flex; flex-direction: column; font-size: 12px; margin-left: auto; }
.sd-warn { color: var(--warn); }
.sd-tip-sub { color: var(--sub); font-size: 11px; margin-top: 2px; }
</style>

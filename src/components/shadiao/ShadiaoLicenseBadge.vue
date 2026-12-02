<script setup>
// 授权类型角标（设计文档 §4.3 / §3.2）
import { computed } from 'vue'
const props = defineProps({ license: { type: String, default: '' }, note: { type: String, default: '' } })

const MAP = {
  cc0: { text: 'CC0', cls: 'ok' },
  'cc-by': { text: 'CC-BY', cls: 'by' },
  'free-commercial': { text: '可商用', cls: 'by' },
  'free-with-credit': { text: '需署名', cls: 'warn' },
  'learning-only': { text: '仅学习', cls: 'dim' },
  'self-made': { text: '自制', cls: 'self' },
}
const badge = computed(() => MAP[props.license] || { text: props.license || '未知', cls: 'dim' })
</script>

<template>
  <span class="sd-license" :class="'is-' + badge.cls" :title="note || badge.text">{{ badge.text }}</span>
</template>

<style scoped>
.sd-license { display: inline-block; padding: 1px 7px; border-radius: 10px; font-size: 11px; line-height: 18px; white-space: nowrap; }
.is-ok { background: rgba(61, 220, 132, .16); color: var(--green); border: 1px solid rgba(61, 220, 132, .35); }
.is-by { background: rgba(77, 159, 255, .14); color: var(--blue); border: 1px solid rgba(77, 159, 255, .35); }
.is-warn { background: rgba(255, 176, 32, .14); color: var(--warn); border: 1px solid rgba(255, 176, 32, .35); }
.is-dim { background: rgba(139, 147, 167, .12); color: var(--sub); border: 1px solid rgba(139, 147, 167, .3); }
.is-self { background: rgba(255, 77, 141, .13); color: var(--pink); border: 1px solid rgba(255, 77, 141, .35); }
</style>

<template>
  <BaseEdge
    :id="id"
    :path="path"
    :marker-end="markerEnd"
    :style="edgeStyle"
  />
</template>

<script setup>
import { computed, inject } from 'vue'
import { BaseEdge, getBezierPath } from '@vue-flow/core'

const props = defineProps({
  id: { type: String, required: true },
  sourceX: Number, sourceY: Number,
  targetX: Number, targetY: Number,
  sourcePosition: String, targetPosition: String,
  data: { type: Object, default: () => ({}) },
  markerEnd: String,
  source: String, target: String,
  selected: { type: Boolean, default: false },
})

const selectedId = inject('vfSelectedId', null)

const path = computed(() => {
  const [p] = getBezierPath({
    sourceX: props.sourceX, sourceY: props.sourceY,
    targetX: props.targetX, targetY: props.targetY,
    sourcePosition: props.sourcePosition,
    targetPosition: props.targetPosition,
  })
  return p
})

const related = computed(() => {
  if (!selectedId?.value) return null
  // 多选高亮：节点 id 列表
  const sel = selectedId.value
  if (Array.isArray(sel)) {
    return sel.includes(props.source) || sel.includes(props.target)
  }
  return props.source === sel || props.target === sel
})

const dimmed = computed(() => {
  const sel = selectedId?.value
  if (!sel) return false
  if (Array.isArray(sel)) return sel.length > 0 && !related.value
  return !related.value
})

// 纯色 stroke —— 去掉 gradient defs / drop-shadow filter，性能最优
const edgeStyle = computed(() => {
  const c = props.data?.color || '#475569'
  const isHighlighted = related.value === true
  const isDim = dimmed.value
  return {
    stroke: c,
    strokeWidth: isHighlighted ? 2.2 : 1.2,
    strokeDasharray: '4 3',
    opacity: isDim ? 0.10 : (isHighlighted ? 0.95 : 0.55),
    transition: 'opacity 0.15s ease, stroke-width 0.15s ease',
  }
})
</script>

<template>
  <!-- 状态只有六种：草稿 / 待确认 / 就绪 / 生成中 / 失败 / 已锁定。
       新增状态必须回 docs/design/ui/README.md 第 4 节登记，否则会出现
       「同一个意思两种颜色」的认知漂移。 -->
  <span class="u2-status" :class="stateClass">{{ text }}</span>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  state: { type: String, default: 'draft' },
  /** 不传则用内置中文标签；传了以业务文案为准（如「4 镜待确认」） */
  label: { type: String, default: '' },
})

const LABELS = {
  draft: '草稿',
  review: '待确认',
  ready: '就绪',
  run: '生成中',
  fail: '失败',
  lock: '已锁定',
}

const text = computed(() => props.label || LABELS[props.state] || props.state)
const stateClass = computed(() =>
  props.state && props.state !== 'draft' ? `u2-status--${props.state}` : ''
)
</script>

<script setup>
import ResolutionCalculatorContent from './ResolutionCalculatorContent.vue'

const props = defineProps({
  visible: { type: Boolean, default: false },
})
const emit = defineEmits(['update:visible', 'apply', 'fav'])

function onApply(p) {
  emit('apply', p)
  emit('update:visible', false)
}
function onFav(p) {
  emit('fav', p)
}
function close() {
  emit('update:visible', false)
}
</script>

<template>
  <el-dialog
    :model-value="visible"
    title="分辨率计算器"
    width="420px"
    :align-center="true"
    :append-to-body="true"
    :close-on-click-modal="true"
    @update:model-value="$emit('update:visible', $event)"
  >
    <ResolutionCalculatorContent :visible="visible" @apply="onApply" @fav="onFav" />
  </el-dialog>
</template>

<script setup>
import PresetManagerContent from './PresetManagerContent.vue'

const props = defineProps({
  visible: { type: Boolean, default: false },
})
const emit = defineEmits(['update:visible'])

function close() {
  emit('update:visible', false)
}
</script>

<template>
  <el-dialog
    :model-value="visible"
    title="自定义快速预设"
    width="480px"
    :align-center="true"
    :append-to-body="true"
    :close-on-click-modal="true"
    @update:model-value="$emit('update:visible', $event)"
  >
    <PresetManagerContent :visible="visible" />
  </el-dialog>
</template>

<script setup>
import { ref, watch } from 'vue'
import PresetManagerContent from './PresetManagerContent.vue'
import AllPresetsContent from './AllPresetsContent.vue'
import ResolutionCalculatorContent from './ResolutionCalculatorContent.vue'

const props = defineProps({
  visible: { type: Boolean, default: false },
  w: { type: Number, default: 0 },
  h: { type: Number, default: 0 },
  chipClass: { type: String, default: 'size-chip' },
  initialTab: { type: String, default: 'fav' },
})
const emit = defineEmits(['update:visible', 'apply', 'fav'])

const tab = ref(props.initialTab)

watch(() => props.visible, (v) => {
  if (v) tab.value = props.initialTab
})
watch(() => props.initialTab, (k) => {
  if (props.visible) tab.value = k
})

function close() { emit('update:visible', false) }
function onApply(p) {
  emit('apply', p)
  close()
}
function onFav(p) { emit('fav', p) }
</script>

<template>
  <el-dialog
    :model-value="visible"
    title="尺寸预设"
    width="520px"
    :align-center="true"
    :append-to-body="true"
    :close-on-click-modal="true"
    @update:model-value="$emit('update:visible', $event)"
  >
    <div class="spm-body">
      <div class="spm-tabs">
        <button
          v-for="t in [
            { key: 'fav', label: '快速预设' },
            { key: 'all', label: '全部预设' },
            { key: 'calc', label: '分辨率计算器' },
          ]"
          :key="t.key"
          :class="['spm-tab', { active: tab === t.key }]"
          @click="tab = t.key"
        >{{ t.label }}</button>
      </div>

      <div class="spm-panel">
        <div v-show="tab === 'fav'" class="spm-panel-fav">
          <PresetManagerContent :visible="visible && tab === 'fav'" @apply="onApply" />
        </div>
        <div v-show="tab === 'all'" class="spm-panel-all">
          <AllPresetsContent :w="w" :h="h" :chip-class="chipClass" @apply="onApply" />
        </div>
        <div v-show="tab === 'calc'" class="spm-panel-calc">
          <ResolutionCalculatorContent :visible="visible && tab === 'calc'" @apply="onApply" @fav="onFav" />
        </div>
      </div>
    </div>
  </el-dialog>
</template>

<style scoped>
.spm-body { color: var(--txt); }
.spm-tabs {
  display: flex;
  gap: 6px;
  margin-bottom: 14px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
  padding-bottom: 10px;
}
.spm-tab {
  padding: 5px 12px;
  border-radius: 8px;
  border: 1px solid rgba(255, 255, 255, 0.10);
  background: rgba(255, 255, 255, 0.04);
  color: var(--sub);
  font-size: 12px;
  cursor: pointer;
  transition: .15s;
}
.spm-tab:hover { color: var(--txt); border-color: rgba(255,255,255,0.25); }
.spm-tab.active {
  background: linear-gradient(135deg, var(--pur), #b06bff);
  color: #fff;
  border-color: transparent;
}
.spm-panel { min-height: 220px; }
.spm-panel-fav :deep(.pm-body) { padding-top: 0; }
.spm-panel-all :deep(.szp-all) { max-height: 420px; }
.spm-panel-calc :deep(.rc-body) { padding-top: 0; }
</style>

<script setup>
import { computed, ref } from 'vue'
import {
  ALIGN_STEPS, ALIGN_STEP_TIPS,
  divDetail, alignLabel, useAlignStep, useSizeFavorites,
  buildPresetFromLabel,
} from '../composables/useSizePresets.js'
import SizePresetModal from './SizePresetModal.vue'

const props = defineProps({
  w: { type: Number, default: 0 },
  h: { type: Number, default: 0 },
  chipClass: { type: String, default: 'size-chip' },
})
const emit = defineEmits(['apply'])

const alignStore = useAlignStep()
const favStore = useSizeFavorites()

const modalVisible = ref(false)
const modalTab = ref('fav')

const quickList = computed(() => {
  const list = favStore.list || []
  return list
    .map(label => buildPresetFromLabel(label))
    .filter(Boolean)
})

function setStep(s) { alignStore.step = s }
function isAligned(p) { return divDetail(p.w, p.h, alignStore.step).ok }
function isActive(p) { return props.w === p.w && props.h === p.h }
function presetTitle(p) {
  const d = divDetail(p.w, p.h, alignStore.step)
  const a = alignLabel(p.w, p.h)
  if (d.ok) return `${p.w}、${p.h} 均被${alignStore.step}整除（满足 ${a} 对齐）`
  return `${p.w}×${p.h} 按${alignStore.step}档不对齐（实际满足 ${a}）——点击仍可选用`
}
function applyPreset(p) { emit('apply', p) }
function openModal(tab) {
  modalTab.value = tab
  modalVisible.value = true
}
</script>

<template>
  <div class="szp">
    <!-- 第一行：对齐档位 -->
    <div class="szp-align">
      <div class="szp-steps">
        <button
          v-for="s in ALIGN_STEPS"
          :key="s"
          class="step-chip"
          :class="{ active: alignStore.step === s }"
          :title="ALIGN_STEP_TIPS[s]"
          @click="setStep(s)"
        >{{ s }}</button>
      </div>
      <small class="szp-tip">{{ ALIGN_STEP_TIPS[alignStore.step] }}</small>
    </div>

    <!-- 第二行：快速预设 + 操作按钮 -->
    <div class="szp-quick">
      <div v-if="quickList.length" class="szp-qchips">
        <button
          v-for="p in quickList"
          :key="p.label"
          :class="[chipClass, { active: isActive(p) }]"
          :title="presetTitle(p)"
          @click="applyPreset(p)"
        >{{ p.label }}<i v-if="isAligned(p)" class="d64" title="按当前档位对齐">✓</i></button>
      </div>
      <div v-else class="szp-empty">暂无快速预设，点击「管理」添加</div>

      <div class="szp-actions">
        <button class="szp-btn" title="分辨率计算器" @click="openModal('calc')">🧮</button>
        <button class="szp-btn" title="自定义快速预设" @click="openModal('fav')">⚙</button>
        <button class="szp-btn" title="全部预设" @click="openModal('all')">⋯</button>
      </div>
    </div>

    <SizePresetModal
      v-model:visible="modalVisible"
      :w="w"
      :h="h"
      :chip-class="chipClass"
      :initial-tab="modalTab"
      @apply="applyPreset"
    />
  </div>
</template>

<style scoped>
.szp { width: 100%; }

.szp-align { margin-bottom: 8px; }
.szp-steps { display: flex; gap: 4px; }
.step-chip {
  min-width: 28px;
  padding: 2px 6px;
  border-radius: 5px;
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: rgba(255, 255, 255, 0.04);
  color: var(--sub);
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
  transition: .15s;
}
.step-chip:hover { color: var(--txt); border-color: rgba(255, 255, 255, 0.25); }
.step-chip.active {
  background: linear-gradient(135deg, var(--pur), #b06bff);
  color: #fff;
  border-color: transparent;
}
.szp-tip { display: block; margin-top: 4px; color: var(--sub); font-size: 11px; line-height: 1.4; }

.szp-quick { display: flex; align-items: flex-start; gap: 6px; }
.szp-qchips { display: flex; flex-wrap: wrap; gap: 5px; flex: 1; }
.szp-empty { color: var(--sub); font-size: 11px; line-height: 1.4; flex: 1; padding-top: 2px; }
.szp-actions { display: flex; gap: 4px; flex-shrink: 0; margin-top: 1px; }
.szp-btn {
  width: 24px; height: 24px;
  border-radius: 6px;
  border: 1px solid rgba(255,255,255,0.12);
  background: rgba(255,255,255,0.04);
  color: var(--sub);
  font-size: 12px;
  cursor: pointer;
  display: flex; align-items: center; justify-content: center;
}
.szp-btn:hover { color: var(--txt); border-color: rgba(255,255,255,0.25); background: rgba(255,255,255,0.08); }

.d64 { font-style: normal; font-size: 10px; margin-left: 3px; color: #34d399; opacity: .85; }
</style>

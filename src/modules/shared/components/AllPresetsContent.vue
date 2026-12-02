<script setup>
import { reactive } from 'vue'
import {
  SIZE_PRESET_GROUPS, divDetail, alignLabel, useAlignStep,
} from '../composables/useSizePresets.js'

const props = defineProps({
  w: { type: Number, default: 0 },
  h: { type: Number, default: 0 },
  chipClass: { type: String, default: 'size-chip' },
})
const emit = defineEmits(['apply'])

const alignStore = useAlignStep()
const openAll = reactive({})

function isAligned(p) { return divDetail(p.w, p.h, alignStore.step).ok }
function isActive(p) { return props.w === p.w && props.h === p.h }
function presetTitle(p) {
  const d = divDetail(p.w, p.h, alignStore.step)
  const a = alignLabel(p.w, p.h)
  if (d.ok) return `${p.w}、${p.h} 均被${alignStore.step}整除（满足 ${a} 对齐）`
  return `${p.w}×${p.h} 按${alignStore.step}档不对齐（实际满足 ${a}）——点击仍可选用`
}
function applyPreset(p) { emit('apply', p) }
function toggleGroup(key) { openAll[key] = !openAll[key] }
</script>

<template>
  <div class="szp-all">
    <div v-for="g in SIZE_PRESET_GROUPS" :key="g.key" class="szp-group">
      <div class="szp-ghead" @click="toggleGroup(g.key)">
        <span class="szp-arrow">{{ openAll[g.key] ? '▾' : '▸' }}</span>
        <span class="szp-gname">{{ g.label }}</span>
        <span class="szp-cnt">{{ g.presets.length }}</span>
      </div>
      <div v-show="openAll[g.key]" class="szp-tip-line">{{ g.tip }}</div>
      <div v-show="openAll[g.key]" class="szp-chips">
        <button
          v-for="p in g.presets"
          :key="g.key + '-' + p.label"
          :class="[chipClass, { active: isActive(p) }]"
          :title="presetTitle(p)"
          @click="applyPreset(p)"
        >{{ p.label }}<i v-if="isAligned(p)" class="d64" title="按当前档位对齐">✓</i></button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.szp-all { max-height: 480px; overflow-y: auto; }
.szp-group { border-top: 1px dashed rgba(255, 255, 255, 0.08); padding: 6px 0 2px; }
.szp-group:first-child { border-top: none; padding-top: 0; }
.szp-ghead {
  display: flex; align-items: center; gap: 6px;
  cursor: pointer; user-select: none;
  font-size: 12px; color: var(--txt);
}
.szp-ghead:hover { color: #b06bff; }
.szp-arrow { font-size: 10px; color: var(--sub); }
.szp-gname { font-weight: 600; }
.szp-cnt {
  font-size: 10px; color: var(--sub);
  background: rgba(255, 255, 255, 0.06);
  border-radius: 8px; padding: 0 6px;
}
.szp-tip-line { color: var(--sub); font-size: 11px; margin: 4px 0 6px; line-height: 1.4; }
.szp-chips { display: flex; flex-wrap: wrap; gap: 5px; margin-bottom: 4px; }
.d64 { font-style: normal; font-size: 10px; margin-left: 3px; color: #34d399; opacity: .85; }
</style>

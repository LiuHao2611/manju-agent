<script setup>
import { computed } from 'vue'
import {
  SIZE_PRESET_GROUPS, findPresetByLabel, buildPresetLabel, useSizeFavorites,
} from '../composables/useSizePresets.js'

const props = defineProps({
  visible: { type: Boolean, default: false },
})
const emit = defineEmits(['apply'])

const favStore = useSizeFavorites()

const favorites = computed(() => favStore.list || [])

function isFav(label) {
  return (favStore.list || []).includes(label)
}

function presetFor(label) {
  return findPresetByLabel(label) || buildPresetLabelFromLabel(label)
}

function buildPresetLabelFromLabel(label) {
  const m = String(label).match(/(\d+)\s*[xX×]\s*(\d+)/)
  if (!m) return null
  const w = Number(m[1]), h = Number(m[2])
  return { label, w, h, ratio: `${w}:${h}` }
}

function toggle(label) {
  const list = [...(favStore.list || [])]
  const idx = list.indexOf(label)
  if (idx >= 0) list.splice(idx, 1)
  else list.unshift(label)
  favStore.list = list
}

function remove(label) {
  const list = [...(favStore.list || [])]
  const idx = list.indexOf(label)
  if (idx >= 0) {
    list.splice(idx, 1)
    favStore.list = list
  }
}

function apply(label) {
  const p = presetFor(label)
  if (p) emit('apply', p)
}
</script>

<template>
  <div class="pm-body">
    <p class="pm-desc">勾选需要的尺寸，它们会显示在左侧参数栏的快速预设行。取消勾选则从快速行移除；点击已选中项可直接应用。</p>

    <div class="pm-section">
      <div class="pm-sec-title">已选中（快速预设）</div>
      <div v-if="!favorites.length" class="pm-empty">暂无，请从下方勾选</div>
      <div v-else class="pm-fav-chips">
        <span v-for="label in favorites" :key="label" class="pm-fav-chip" @click="apply(label)">
          {{ label }}
          <i class="pm-del" @click.stop="remove(label)">×</i>
        </span>
      </div>
    </div>

    <div class="pm-groups">
      <div v-for="g in SIZE_PRESET_GROUPS" :key="g.key" class="pm-group">
        <div class="pm-gname">{{ g.label }}</div>
        <div class="pm-chips">
          <button
            v-for="p in g.presets"
            :key="g.key + '-' + p.label"
            :class="['pm-chip', { active: isFav(p.label) }]"
            @click="toggle(p.label)"
          >
            <i v-if="isFav(p.label)" class="pm-check">✓</i>
            {{ p.label }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.pm-body { color: var(--txt); }
.pm-desc { color: var(--sub); font-size: 12px; margin: 0 0 14px; line-height: 1.5; }

.pm-section { margin-bottom: 16px; }
.pm-sec-title { font-size: 12px; font-weight: 600; margin-bottom: 8px; color: var(--txt); }
.pm-empty { color: var(--sub); font-size: 12px; padding: 8px 0; }
.pm-fav-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.pm-fav-chip {
  display: inline-flex; align-items: center; gap: 4px;
  background: rgba(139, 126, 216, 0.18);
  border: 1px solid var(--pur);
  color: #d4c8ff;
  border-radius: 10px;
  padding: 3px 8px;
  font-size: 12px;
  cursor: pointer;
}
.pm-fav-chip:hover { background: rgba(139, 126, 216, 0.28); }
.pm-del { cursor: pointer; font-style: normal; color: #ff8a8a; }

.pm-groups { max-height: 360px; overflow-y: auto; border-top: 1px dashed rgba(255,255,255,0.08); padding-top: 10px; }
.pm-group { margin-bottom: 14px; }
.pm-gname { font-size: 12px; color: var(--sub); margin-bottom: 6px; font-weight: 600; }
.pm-chips { display: flex; flex-wrap: wrap; gap: 5px; }
.pm-chip {
  padding: 4px 8px;
  border-radius: 8px;
  border: 1px solid rgba(255,255,255,0.10);
  background: rgba(255,255,255,0.04);
  color: var(--sub);
  font-size: 11px;
  cursor: pointer;
  display: inline-flex; align-items: center; gap: 3px;
}
.pm-chip:hover { border-color: rgba(255,255,255,0.25); color: var(--txt); }
.pm-chip.active { background: rgba(52, 211, 153, 0.12); color: #34d399; border-color: rgba(52,211,153,0.3); }
.pm-check { font-style: normal; font-size: 10px; }
</style>

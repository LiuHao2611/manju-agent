<script setup>
import { ref, computed, watch } from 'vue'
import {
  ALIGN_STEPS, CALC_RATIOS, calcResolution,
  buildPresetLabel, useSizeFavorites, useAlignStep,
} from '../composables/useSizePresets.js'

const props = defineProps({
  visible: { type: Boolean, default: false },
})
const emit = defineEmits(['apply', 'fav'])

const alignStore = useAlignStep()
const favStore = useSizeFavorites()

const base = ref(576)
const mode = ref('short')
const ratio = ref('16:9')
const step = ref(alignStore.step || 64)

watch(() => props.visible, (v) => {
  if (v) {
    step.value = alignStore.step || 64
    base.value = 576
    mode.value = 'short'
    ratio.value = '16:9'
  }
})

const result = computed(() => calcResolution({ base: base.value, mode: mode.value, ratio: ratio.value, step: step.value }))

function apply(orientation) {
  if (!result.value) return
  const r = orientation === 'landscape' ? result.value.landscape : result.value.portrait
  emit('apply', { w: r.w, h: r.h, ratio: result.value.ratio, label: buildPresetLabel(r.w, r.h) })
}

function addToFavorites(orientation) {
  if (!result.value) return
  const r = orientation === 'landscape' ? result.value.landscape : result.value.portrait
  const label = buildPresetLabel(r.w, r.h)
  const list = favStore.list || []
  if (!list.includes(label)) {
    favStore.list = [label, ...list]
  }
  emit('fav', { w: r.w, h: r.h, ratio: result.value.ratio, label })
}
</script>

<template>
  <div class="rc-body">
    <p class="rc-desc">输入一条边的像素值，选择比例与对齐步长，自动计算横屏/竖屏两种分辨率。</p>

    <div class="rc-row">
      <span class="rc-lab">基准模式</span>
      <div class="rc-segs">
        <button :class="['rc-seg', { active: mode === 'short' }]" @click="mode = 'short'">短边优先</button>
        <button :class="['rc-seg', { active: mode === 'long' }]" @click="mode = 'long'">长边优先</button>
      </div>
    </div>

    <div class="rc-row">
      <span class="rc-lab">像素值</span>
      <el-input-number v-model="base" :min="8" :max="8192" :step="step" style="width:140px" />
      <span class="rc-hint">px</span>
    </div>

    <div class="rc-row">
      <span class="rc-lab">画面比例</span>
      <div class="rc-ratios">
        <button
          v-for="r in CALC_RATIOS"
          :key="r.value"
          :class="['rc-ratio', { active: ratio === r.value }]"
          @click="ratio = r.value"
        >{{ r.label }}</button>
      </div>
    </div>

    <div class="rc-row">
      <span class="rc-lab">对齐步长</span>
      <div class="rc-steps">
        <button
          v-for="s in ALIGN_STEPS"
          :key="s"
          :class="['rc-step', { active: step === s }]"
          @click="step = s"
        >{{ s }}</button>
      </div>
    </div>

    <div v-if="result" class="rc-results">
      <div class="rc-card">
        <div class="rc-dir">横屏</div>
        <div class="rc-size">{{ result.landscape.w }} × {{ result.landscape.h }}</div>
        <div class="rc-ratio">{{ result.ratio }}</div>
        <div class="rc-actions">
          <button class="btn sm" @click="apply('landscape')">应用</button>
          <button class="btn sm ghost" @click="addToFavorites('landscape')">收藏</button>
        </div>
      </div>
      <div class="rc-card">
        <div class="rc-dir">竖屏</div>
        <div class="rc-size">{{ result.portrait.w }} × {{ result.portrait.h }}</div>
        <div class="rc-ratio">{{ result.ratio }}</div>
        <div class="rc-actions">
          <button class="btn sm" @click="apply('portrait')">应用</button>
          <button class="btn sm ghost" @click="addToFavorites('portrait')">收藏</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.rc-body { color: var(--txt); }
.rc-desc { color: var(--sub); font-size: 12px; margin: 0 0 14px; line-height: 1.5; }
.rc-row { display: flex; align-items: center; margin-bottom: 12px; gap: 10px; }
.rc-row:last-of-type { margin-bottom: 0; }
.rc-lab { width: 64px; font-size: 12px; color: var(--sub); flex-shrink: 0; }
.rc-hint { font-size: 12px; color: var(--sub); }

.rc-segs, .rc-steps { display: flex; gap: 6px; flex-wrap: wrap; }
.rc-seg, .rc-step {
  min-width: 34px;
  padding: 4px 8px;
  border-radius: 6px;
  border: 1px solid rgba(255,255,255,0.12);
  background: rgba(255,255,255,0.04);
  color: var(--sub);
  font-size: 11px;
  cursor: pointer;
}
.rc-seg:hover, .rc-step:hover { color: var(--txt); border-color: rgba(255,255,255,0.25); }
.rc-seg.active, .rc-step.active {
  background: linear-gradient(135deg, var(--pur), #b06bff);
  color: #fff;
  border-color: transparent;
}

.rc-ratios { display: flex; flex-wrap: wrap; gap: 5px; }
.rc-ratio {
  min-width: 40px;
  padding: 4px 8px;
  border-radius: 6px;
  border: 1px solid rgba(255,255,255,0.10);
  background: rgba(255,255,255,0.04);
  color: var(--sub);
  font-size: 11px;
  cursor: pointer;
}
.rc-ratio:hover { color: var(--txt); border-color: rgba(255,255,255,0.25); }
.rc-ratio.active {
  background: rgba(139, 126, 216, 0.22);
  color: #d4c8ff;
  border-color: var(--pur);
}

.rc-results { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 16px; }
.rc-card {
  background: rgba(255,255,255,0.04);
  border: 1px solid rgba(255,255,255,0.08);
  border-radius: 10px;
  padding: 12px;
  text-align: center;
}
.rc-dir { font-size: 11px; color: var(--sub); margin-bottom: 6px; }
.rc-size { font-size: 16px; font-weight: 700; color: var(--txt); margin-bottom: 2px; }
.rc-ratio { font-size: 11px; color: var(--sub); margin-bottom: 10px; }
.rc-actions { display: flex; gap: 6px; justify-content: center; }
</style>

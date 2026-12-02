<script setup>
import { ref, computed, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { useI2i } from '../composables/useI2i.js'

const { modes, mode, setMode, estCredits, comfyuiReady, ollamaReady, genMethod, setGenMethod } = useI2i()

// 两个玻璃滑块：genMethod（本地/在线）+ mode（8 个模式）
const methodRef = ref(null)
const methodPill = ref({ transform: 'translateX(0px)', width: '0px' })
const rootRef = ref(null)
const pillStyle = ref({ transform: 'translateX(0px)', width: '0px' })

function placePill(root, activeId, target) {
  if (!root) return
  const btn = root.querySelector(`[data-tab-id="${activeId}"]`)
  if (!btn) return
  const rr = root.getBoundingClientRect()
  const br = btn.getBoundingClientRect()
  target.value = { transform: `translateX(${br.left - rr.left}px)`, width: `${br.width}px` }
}
function updatePills() {
  placePill(methodRef.value, genMethod.value, methodPill)
  placePill(rootRef.value, mode.value, pillStyle)
}

watch([genMethod, mode], () => nextTick(updatePills))

const subtitleText = computed(() => mode.value === 'reverse'
  ? '提示词反推：上传参考图 → 阶段1 视觉理解初稿 → 阶段2 按选项润色；结果可编辑并一键送入文生图'
  : genMethod.value === 'online'
    ? '在线平台图生图：上传源图 + 选择平台模型，由云端引擎实时生成（真实引擎已接入）'
    : '基于 ComfyUI 工作流：局部重绘 · 扩图 · 高清放大 · 面部修复 · 风格迁移 · ControlNet · 提示词反推')

let ro = null
onMounted(() => {
  nextTick(() => {
    updatePills()
    if (methodRef.value) { ro = new ResizeObserver(updatePills); ro.observe(methodRef.value) }
    if (rootRef.value) { if (!ro) ro = new ResizeObserver(updatePills); ro.observe(rootRef.value) }
  })
  window.addEventListener('resize', updatePills)
})
onBeforeUnmount(() => {
  if (ro) ro.disconnect()
  window.removeEventListener('resize', updatePills)
})
</script>

<template>
  <div class="page-head">
    <div class="ph-left">
      <div class="ph-tabs-row">
        <!-- 生成方式：本地 ComfyUI / 在线平台（玻璃滑块）；反推模式与生成方式无关，隐藏 -->
        <div v-if="mode !== 'reverse'" class="segment-tabs gen-method" role="tablist" ref="methodRef">
          <span class="segment-pill" :style="methodPill" aria-hidden="true"></span>
          <button type="button" data-tab-id="local" :class="{ active: genMethod === 'local' }" @click="setGenMethod('local')">本地 ComfyUI</button>
          <button type="button" data-tab-id="online" :class="{ active: genMethod === 'online' }" @click="setGenMethod('online')">在线平台</button>
        </div>
        <!-- 8 个模式（玻璃滑块） -->
        <div class="segment-tabs mode-tabs" role="tablist" ref="rootRef">
          <span class="segment-pill" :style="pillStyle" aria-hidden="true"></span>
          <button
            v-for="m in modes"
            :key="m.key"
            :data-tab-id="m.key"
            role="tab"
            :class="{ active: mode === m.key }"
            :aria-selected="mode === m.key"
            @click="setMode(m.key)"
          >
            {{ m.label }}
          </button>
        </div>
      </div>
      <p class="page-subtitle" :key="genMethod">{{ subtitleText }}</p>
    </div>
    <div class="head-right">
      <div class="service-dots">
        <span class="dot" :class="{ on: comfyuiReady }" title="ComfyUI">ComfyUI</span>
        <span class="dot" :class="{ on: ollamaReady }" title="Ollama">Ollama</span>
      </div>
      <el-tag type="warning">预计消耗 {{ estCredits }} 积分</el-tag>
    </div>
  </div>
</template>

<style scoped>
/* 生成方式 + 模式滑块统一用全局 .segment-tabs 玻璃质感（见 i2i base.css） */
.gen-method { margin-right: 4px; }
.ph-tabs-row { flex-wrap: wrap; row-gap: 10px; }
</style>

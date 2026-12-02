<script setup>
import { ref, computed, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { useT2i } from '../composables/useT2i.js'
import T2iProgress from './T2iProgress.vue'

const { mode, comic } = useT2i()

const tabs = [
  { id: 't2i',    label: '文生图' },
  { id: 'online', label: '在线生图' },
  { id: 'comic',  label: '漫画创作' },
]

const rootRef = ref(null)
const pillStyle = ref({ transform: 'translateX(0px)', width: '0px' })

function updatePill() {
  const root = rootRef.value
  if (!root) return
  const activeBtn = root.querySelector(`[data-tab-id="${mode.value}"]`)
  if (!activeBtn) return
  const rootRect = root.getBoundingClientRect()
  const btnRect = activeBtn.getBoundingClientRect()
  const x = btnRect.left - rootRect.left
  pillStyle.value = {
    transform: `translateX(${x}px)`,
    width: `${btnRect.width}px`,
  }
}

watch(mode, () => nextTick(updatePill))

const subtitleText = computed(() => {
  if (mode.value === 't2i')    return '输入文字描述，调用本地 ComfyUI 真实出图'
  if (mode.value === 'online') return '调用在线图像模型（如火山 Seedream），需在设置中配置 API Key'
  return `输入故事，单次点击完整生成全部 ${comic.value?.panels ?? 4} 格漫画`
})

let ro = null
onMounted(() => {
  nextTick(() => {
    updatePill()
    if (rootRef.value) {
      ro = new ResizeObserver(updatePill)
      ro.observe(rootRef.value)
    }
  })
  window.addEventListener('resize', updatePill)
})
onBeforeUnmount(() => {
  if (ro) ro.disconnect()
  window.removeEventListener('resize', updatePill)
})
</script>

<template>
  <div class="page-head">
    <div class="ph-left">
      <div class="ph-tabs-row">
        <div class="segment-tabs" role="tablist" ref="rootRef">
          <span class="segment-pill" :style="pillStyle" aria-hidden="true"></span>
          <button
            v-for="t in tabs"
            :key="t.id"
            :data-tab-id="t.id"
            role="tab"
            :class="{ active: mode === t.id }"
            :aria-selected="mode === t.id"
            @click="mode = t.id"
          >
            {{ t.label }}
          </button>
        </div>
        <T2iProgress />
      </div>
      <p class="page-subtitle" :key="mode">{{ subtitleText }}</p>
    </div>
    <div class="premium-badge">
      <span class="dot"></span>
      本地生成 · 不计积分
    </div>
  </div>
</template>
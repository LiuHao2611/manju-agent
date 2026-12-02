<script setup>
import { onMounted, onActivated, nextTick } from 'vue'
import I2iHeader from '../modules/i2i/components/I2iHeader.vue'
import I2iSourcePanel from '../modules/i2i/components/I2iSourcePanel.vue'
import I2iResultsPanel from '../modules/i2i/components/I2iResultsPanel.vue'
import I2iPreviewDialog from '../modules/i2i/components/I2iPreviewDialog.vue'
import { useI2i } from '../modules/i2i/composables/useI2i.js'
import { consumePendingDrop } from '../modules/shared/dragToI2iIntent.js'
import '../modules/i2i/styles/base.css'

const { setMode, useAsSource, setSourceQueue } = useI2i()

// 消费「从文生图/在线生图拖拽投放」的意图：切到目标子页签 + 把选中的图片填为源图。
// 必须在 i2i 自己的 setup 上下文内调用 useI2i()——若在文生图页面里调，会把 i2i 的
// onMounted/onDeactivated 等钩子挂到别的页面组件上（越权副作用）。
function applyPendingDrop() {
  const drop = consumePendingDrop()
  if (!drop || !drop.items || !drop.items.length) return
  setMode(drop.modeKey)
  // 第一张立即作为源图，其余进入待处理队列
  const [first, ...rest] = drop.items
  if (rest.length) setSourceQueue(rest)
  // 等页签切换后的 DOM 稳定（inpaint 会重建蒙版 canvas）再载入源图
  nextTick(() => useAsSource(first))
}

onMounted(applyPendingDrop)
// keep-alive 缓存下再次进入时同样生效
onActivated(applyPendingDrop)
</script>

<template>
  <div class="i2i page">
    <I2iHeader />
    <div class="ws-grid">
      <I2iSourcePanel />
      <I2iResultsPanel />
    </div>
    <I2iPreviewDialog />
  </div>
</template>

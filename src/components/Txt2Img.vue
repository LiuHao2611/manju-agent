<script setup>
import { onMounted, onActivated } from 'vue'
import { useT2i } from '../modules/t2i/composables/useT2i.js'
import T2iHeader from '../modules/t2i/components/T2iHeader.vue'
import T2iLocalParams from '../modules/t2i/components/T2iLocalParams.vue'
import T2iOnlineParams from '../modules/t2i/components/T2iOnlineParams.vue'
import T2iComicPanel from '../modules/t2i/components/T2iComicPanel.vue'
import T2iResultsPanel from '../modules/t2i/components/T2iResultsPanel.vue'
import T2iPreviewDialog from '../modules/t2i/components/T2iPreviewDialog.vue'
import T2iDragLayer from '../modules/t2i/components/T2iDragLayer.vue'
import WorkflowImportDialog from '../modules/shared/components/WorkflowImportDialog.vue'
import '../modules/t2i/styles/base.css'

const { mode, wfImport, consumeT2iPrefill } = useT2i()

// 创意工坊「🎨 送文生图」桥接：进入本页时消费一次提示词预填（正/负面）
function applyPendingPrefill() { consumeT2iPrefill() }
onMounted(applyPendingPrefill)
onActivated(applyPendingPrefill)
</script>

<template>
  <div class="t2i page">
    <T2iHeader />

    <!-- 漫画创作：自包含布局（左参数 + 右结果） -->
    <T2iComicPanel v-if="mode === 'comic'" />

    <!-- 文生图 / 在线生图：左侧参数 + 右侧结果画廊 -->
    <div v-else class="ws-grid">
      <T2iLocalParams v-if="mode === 't2i'" />
      <T2iOnlineParams v-if="mode === 'online'" />
      <T2iResultsPanel />
    </div>

    <T2iPreviewDialog />
    <WorkflowImportDialog :wf="wfImport" scene="t2i" />

    <!-- 长按拖拽投放层：拖动结果缩略图 → 从页头下方拉出图生图子页签 → 投放即跳转并填图。
         漫画模式没有结果画廊，故不挂载。 -->
    <T2iDragLayer v-if="mode !== 'comic'" />
  </div>
</template>

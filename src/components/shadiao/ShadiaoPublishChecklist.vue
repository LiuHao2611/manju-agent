<script setup>
// 发布检查清单（设计文档 §3.5）：勾选持久化 shadiao_publish_check
import { shadiaoPublishCheck } from '../../composables/useShadiaoData'

defineProps({ items: { type: Array, default: () => [] } })

const doneCount = () => Object.values(shadiaoPublishCheck.done).filter(Boolean).length
</script>

<template>
  <div class="sd-clist">
    <div class="sd-clist-head">
      <span>发布前检查清单</span>
      <span class="sd-clist-count">{{ doneCount() }} / {{ items.length }} 完成</span>
    </div>
    <label v-for="it in items" :key="it.id" class="sd-cli" :class="{ on: shadiaoPublishCheck.done[it.id] }">
      <input type="checkbox" v-model="shadiaoPublishCheck.done[it.id]" />
      <span class="sd-cli-txt">{{ it.label }}</span>
    </label>
  </div>
</template>

<style scoped>
.sd-clist { display: flex; flex-direction: column; }
.sd-clist-head { display: flex; justify-content: space-between; align-items: center; font-size: 13px; font-weight: 600; margin-bottom: 8px; }
.sd-clist-count { font-size: 11px; color: var(--sub); font-weight: 400; }
.sd-cli { display: flex; align-items: flex-start; gap: 8px; padding: 6px 4px; border-radius: 8px; cursor: pointer; font-size: 12.5px; }
.sd-cli:hover { background: rgba(138, 92, 255, .07); }
.sd-cli.on .sd-cli-txt { color: var(--sub); text-decoration: line-through; }
.sd-cli input { margin-top: 2px; accent-color: var(--pur); }
</style>

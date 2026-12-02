<template>
  <div
    class="sub-node"
    :class="['seg-' + statusKey, { selected: selected }]"
    :style="nodeStyle"
  >
    <Handle type="target" :position="Position.Left" class="sub-handle target" :is-connectable="false" />
    <div class="sub-head">
      <div class="sub-idx" :style="{ background: hasVideo ? '#34d399' : '#22d3ee', color: '#0a0f1f' }">#{{ seg.seg_index }}</div>
      <div class="sub-title">
        <div class="seg-name">{{ seg.title || '片段' + seg.seg_index }}</div>
        <div class="seg-meta">
          <span class="meta-pill" :class="hasVideo ? 'ok' : 'pending'">{{ hasVideo ? '✓ 已生成视频' : '○ 待生成' }}</span>
        </div>
      </div>
    </div>
    <Handle type="source" :position="Position.Right" class="sub-handle source" :is-connectable="false" />
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { Handle, Position } from '@vue-flow/core'

const props = defineProps({
  data: { type: Object, required: true },
  selected: { type: Boolean, default: false },
})
const seg = computed(() => props.data.seg)
const hasVideo = computed(() => !!seg.value.video_url)
const statusKey = computed(() => hasVideo.value ? 'success' : 'empty')
const nodeStyle = computed(() => ({
  '--node-color': hasVideo.value ? '#34d399' : '#22d3ee',
  borderColor: hasVideo.value ? 'rgba(52, 211, 153, 0.45)' : 'rgba(34, 211, 238, 0.4)',
  background: hasVideo.value
    ? 'linear-gradient(180deg, rgba(20, 83, 45, 0.85) 0%, rgba(6, 78, 59, 0.92) 100%)'
    : 'linear-gradient(180deg, rgba(8, 47, 73, 0.85) 0%, rgba(7, 28, 56, 0.92) 100%)',
}))
</script>

<style scoped>
.sub-node {
  position: relative;
  width: 180px;
  min-width: 180px;
  max-width: 180px;
  border-radius: 10px;
  padding: 10px 12px;
  border: 1.5px solid;
  box-shadow: 0 6px 18px rgba(0, 0, 0, 0.4), inset 0 1px 0 rgba(255, 255, 255, 0.05);
  cursor: move;
  transition: transform 0.18s, box-shadow 0.18s;
}
.sub-node:hover { transform: translateY(-2px); box-shadow: 0 10px 24px rgba(0, 0, 0, 0.5); }
.sub-node.selected {
  transform: translateY(-2px);
  box-shadow: 0 12px 28px rgba(0, 0, 0, 0.55), 0 0 0 1.5px var(--node-color), 0 0 24px var(--node-color);
  z-index: 10;
}
.sub-head { display: flex; align-items: center; gap: 9px; }
.sub-idx {
  width: 28px; height: 28px;
  display: flex; align-items: center; justify-content: center;
  border-radius: 8px;
  font-family: ui-monospace, monospace;
  font-size: 11px;
  font-weight: 800;
  flex: 0 0 auto;
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.35), inset 0 1px 0 rgba(255, 255, 255, 0.15);
}
.sub-title { flex: 1; min-width: 0; }
.seg-name {
  font-size: 12px; font-weight: 700; color: #f8fafc;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  line-height: 1.25;
}
.seg-meta { margin-top: 4px; }
.meta-pill {
  display: inline-block;
  padding: 2px 7px;
  border-radius: 999px;
  font-size: 9.5px;
  font-weight: 700;
}
.meta-pill.ok { background: rgba(74, 222, 128, 0.18); color: #4ade80; border: 1px solid rgba(74, 222, 128, 0.4); }
.meta-pill.pending { background: rgba(34, 211, 238, 0.16); color: #22d3ee; border: 1px solid rgba(34, 211, 238, 0.4); }
.sub-handle {
  width: 8px; height: 8px;
  background: var(--node-color) !important;
  border: 2px solid #0a0f1f;
  border-radius: 50%;
  box-shadow: 0 0 6px var(--node-color);
  z-index: 2;
}
.sub-handle.target { left: -4px; }
.sub-handle.source { right: -4px; }
</style>

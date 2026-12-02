<template>
  <div
    class="sub-node"
    :class="{ selected: selected }"
    :style="{
      '--node-color': '#fbbf24',
      borderColor: 'rgba(251, 191, 36, 0.5)',
      background: 'linear-gradient(180deg, rgba(120, 53, 15, 0.85) 0%, rgba(67, 20, 7, 0.92) 100%)',
    }"
  >
    <Handle type="target" :position="Position.Left" class="sub-handle target" :is-connectable="false" />
    <div class="vid-thumb" v-if="seg.video_url">
      <video :src="seg.video_url" muted preload="metadata" class="vid-video" />
      <div class="vid-play">▶</div>
      <div class="vid-cap">#{{ seg.seg_index }}</div>
    </div>
    <div class="vid-thumb empty" v-else>
      <div class="vid-empty-icon">∅</div>
    </div>
    <div class="vid-foot">
      <div class="vid-title">{{ seg.title || ('片段' + seg.seg_index) }}</div>
      <div class="vid-tag">视频</div>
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
</script>

<style scoped>
.sub-node {
  position: relative;
  width: 180px;
  min-width: 180px;
  max-width: 180px;
  border-radius: 10px;
  border: 1.5px solid;
  box-shadow: 0 6px 18px rgba(0, 0, 0, 0.45), inset 0 1px 0 rgba(255, 255, 255, 0.05);
  cursor: move;
  transition: transform 0.18s, box-shadow 0.18s;
  overflow: hidden;
}
.sub-node:hover { transform: translateY(-2px); box-shadow: 0 10px 24px rgba(0, 0, 0, 0.55); }
.sub-node.selected {
  transform: translateY(-2px);
  box-shadow: 0 12px 28px rgba(0, 0, 0, 0.6), 0 0 0 1.5px var(--node-color), 0 0 24px var(--node-color);
  z-index: 10;
}
.vid-thumb { position: relative; width: 100%; height: 90px; background: #000; overflow: hidden; }
.vid-thumb.empty { display: flex; align-items: center; justify-content: center; background: rgba(0, 0, 0, 0.4); }
.vid-empty-icon { font-size: 28px; color: #475569; }
.vid-video { width: 100%; height: 100%; object-fit: cover; display: block; }
.vid-play {
  position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%);
  width: 36px; height: 36px;
  display: flex; align-items: center; justify-content: center;
  background: rgba(251, 191, 36, 0.85); color: #0a0f1f;
  border-radius: 50%; font-size: 14px; font-weight: 700;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.5);
}
.vid-cap {
  position: absolute; bottom: 4px; left: 4px;
  background: rgba(0, 0, 0, 0.78); color: #fbbf24;
  font-size: 9.5px; font-weight: 700;
  padding: 2px 6px; border-radius: 4px;
  font-family: ui-monospace, monospace;
}
.vid-foot {
  padding: 8px 10px 10px;
  display: flex; align-items: center; justify-content: space-between; gap: 6px;
}
.vid-title {
  flex: 1; min-width: 0;
  font-size: 11px; font-weight: 600; color: #f8fafc;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.vid-tag {
  font-size: 9px; font-weight: 700; color: #fbbf24;
  background: rgba(251, 191, 36, 0.18);
  border: 1px solid rgba(251, 191, 36, 0.4);
  padding: 1px 6px; border-radius: 999px; flex: 0 0 auto;
}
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

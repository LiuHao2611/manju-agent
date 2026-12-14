<template>
  <div class="sbg">
    <div
      v-for="s in shots"
      :key="s.shot_id"
      class="sbg__cell"
      :class="{ 'is-on': s.shot_id === currentId }"
      @click="$emit('select', s.shot_id)"
    >
      <div class="sbg__fr">
        <div class="sbg__gu" />
        <!-- 出场人数决定画面里的人形数量：1 人偏左、2 人对峙、3 人以上散开 -->
        <i
          v-for="(c, i) in (s.characters || []).slice(0, 3)"
          :key="c.character_id"
          class="sbg__who"
          :style="whoStyle(i, (s.characters || []).length)"
        />
        <span v-if="!s.characters?.length" class="sbg__none">无人</span>
        <span v-if="s.status === 'generating'" class="sbg__badge">生成中</span>
        <span v-else-if="s.qc_status === 'fail'" class="sbg__badge is-fail">质检未过</span>
      </div>
      <div class="sbg__cap">
        <span class="sbg__no">{{ s.index }}</span>
        <span class="sbg__mv">{{ sizeLabel(s.shot_size) }} · {{ moveLabel(s.camera_move) }}</span>
        <span class="sbg__dur">{{ (s.duration_ms / 1000).toFixed(1) }}s</span>
      </div>
    </div>

    <button v-if="shots.length" class="sbg__add" @click="$emit('add')">
      <span>＋</span>
      <em>加一镜</em>
    </button>
  </div>
</template>

<script setup>
import { moveLabel, sizeLabel } from './api.js'

defineProps({
  shots: { type: Array, default: () => [] },
  currentId: { type: String, default: '' },
})
defineEmits(['select', 'add'])

function whoStyle(i, total) {
  const pos = total <= 1
    ? [{ l: 42, h: 56, w: 16 }]
    : total === 2
      ? [{ l: 28, h: 58, w: 17 }, { l: 58, h: 52, w: 15 }]
      : [{ l: 18, h: 54, w: 15 }, { l: 43, h: 58, w: 16 }, { l: 68, h: 50, w: 14 }]
  const p = pos[i] || pos[0]
  return { left: p.l + '%', height: p.h + '%', width: p.w + '%' }
}
</script>

<style scoped>
.sbg {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 10px;
  padding: 16px;
}
.sbg__cell {
  border: 1px solid var(--u2-line);
  border-radius: 6px;
  overflow: hidden;
  background: var(--u2-panel);
  cursor: pointer;
}
.sbg__cell:hover { border-color: var(--u2-line-2); }
.sbg__cell.is-on { border-color: var(--u2-primary-dim); box-shadow: 0 0 0 1px var(--u2-primary-dim); }

.sbg__fr {
  aspect-ratio: 16 / 9;
  position: relative;
  overflow: hidden;
  background: linear-gradient(160deg, #241f1a 0%, #1b1613 55%, #221a16 100%);
}
.sbg__gu {
  position: absolute;
  inset: 0;
  background:
    linear-gradient(to right, transparent 33.2%, rgba(239, 231, 218, 0.06) 33.3%, transparent 33.5%),
    linear-gradient(to right, transparent 66.5%, rgba(239, 231, 218, 0.06) 66.6%, transparent 66.8%),
    linear-gradient(to bottom, transparent 33.2%, rgba(239, 231, 218, 0.06) 33.3%, transparent 33.5%);
}
.sbg__who {
  position: absolute;
  bottom: 8%;
  border-radius: 44% 44% 6% 6%;
  background: linear-gradient(180deg, #4a3e33, #2b241d);
}
.sbg__none {
  position: absolute;
  left: 50%;
  top: 50%;
  transform: translate(-50%, -50%);
  font-size: 9.5px;
  color: var(--u2-ink-4);
}
.sbg__badge {
  position: absolute;
  left: 5px;
  top: 5px;
  font-family: var(--u2-f-mono);
  font-size: 8.5px;
  padding: 1px 5px;
  border-radius: 2px;
  background: rgba(18, 16, 14, 0.85);
  color: var(--u2-run);
  border: 1px solid #3f4a5c;
}
.sbg__badge.is-fail { color: var(--u2-rose); border-color: #5a2f27; }

.sbg__cap {
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 6px 7px;
}
.sbg__no { font-family: var(--u2-f-mono); font-size: 9.5px; color: var(--u2-ink-3); }
.sbg__mv { font-size: 10px; color: var(--u2-ink-2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sbg__dur { margin-left: auto; font-family: var(--u2-f-mono); font-size: 9.5px; color: var(--u2-ink-4); }

.sbg__add {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 3px;
  min-height: 120px;
  border: 1px dashed var(--u2-line-2);
  border-radius: 6px;
  background: transparent;
  color: var(--u2-ink-3);
  cursor: pointer;
}
.sbg__add:hover { border-color: var(--u2-primary-dim); color: var(--u2-primary); }
.sbg__add span { font-size: 16px; line-height: 1; }
.sbg__add em { font-style: normal; font-size: 10.5px; }

@media (max-width: 1280px) {
  .sbg { grid-template-columns: repeat(3, 1fr); }
}
</style>

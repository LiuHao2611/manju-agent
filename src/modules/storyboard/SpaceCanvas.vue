<template>
  <div class="spc" :class="{ 'is-edit': editable }">
    <div class="spc__grid" ref="board" @click="onBoardClick">
      <!-- 房间轮廓：上墙 + 左右墙 -->
      <div class="spc__wall-top" />
      <div class="spc__wall-l" />
      <div class="spc__wall-r" />

      <!-- 固定标记 / 站位：可拖拽 -->
      <div
        v-for="m in marks"
        :key="m.mark_id"
        class="spc__mark"
        :class="['k-' + m.kind, { 'is-sel': selectedId === m.mark_id, 'is-lock': m.immutable }]"
        :style="posStyle(m)"
        :title="m.name + (m.immutable ? ' · 固定元素' : '')"
        @mousedown.stop="startDrag($event, 'marks', m)"
        @click.stop="$emit('select', { type: 'marks', id: m.mark_id, item: m })"
      >
        <span>{{ m.name }}</span>
      </div>

      <!-- 机位：锥形视野按 angle 旋转 -->
      <div
        v-for="s in spots"
        :key="s.spot_id"
        class="spc__spot"
        :class="{ 'is-sel': selectedId === s.spot_id }"
        :style="posStyle(s)"
        @mousedown.stop="startDrag($event, 'spots', s)"
        @click.stop="$emit('select', { type: 'spots', id: s.spot_id, item: s })"
      >
        <i class="spc__cone" :style="{ transform: `translate(-50%, -50%) rotate(${s.angle || 0}deg)` }" />
        <b class="spc__cam" :data-name="s.name" />
        <span class="spc__label">{{ s.name }}</span>
      </div>

      <div v-if="!marks.length && !spots.length" class="spc__hint">
        {{ editable ? '从下面加一个标记或机位，然后拖到想要的位置' : '这个场景还没有布局标记' }}
      </div>
    </div>

    <div class="spc__foot">
      <span class="u2-mono u2-tiny u2-dim">0,0 ─ 1,1 归一化坐标</span>
      <div class="u2-grow" />
      <span v-if="editable" class="u2-tiny u2-dim">拖动摆放 · 固定元素不可删</span>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'

const props = defineProps({
  marks: { type: Array, default: () => [] },
  spots: { type: Array, default: () => [] },
  editable: { type: Boolean, default: false },
  selectedId: { type: String, default: '' },
})
const emit = defineEmits(['select', 'move', 'add-at'])

const board = ref(null)
const dragging = ref(null)

function posStyle(item) {
  return { left: (item.x * 100) + '%', top: (item.y * 100) + '%' }
}

function startDrag(e, type, item) {
  if (!props.editable) return
  if (type === 'marks' && item.immutable) return  // 固定元素锁住，不能拖错
  dragging.value = { type, id: type === 'marks' ? item.mark_id : item.spot_id }
  emit('select', { type, id: dragging.value.id, item })
  window.addEventListener('mousemove', onDrag)
  window.addEventListener('mouseup', endDrag)
}

function onDrag(e) {
  if (!dragging.value || !board.value) return
  const r = board.value.getBoundingClientRect()
  const x = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width))
  const y = Math.max(0, Math.min(1, (e.clientY - r.top) / r.height))
  emit('move', { ...dragging.value, x, y })
}

function endDrag() {
  dragging.value = null
  window.removeEventListener('mousemove', onDrag)
  window.removeEventListener('mouseup', endDrag)
}

function onBoardClick(e) {
  if (!props.editable || dragging.value) return
  const r = e.currentTarget.getBoundingClientRect()
  const x = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width))
  const y = Math.max(0, Math.min(1, (e.clientY - r.top) / r.height))
  emit('add-at', { x, y })
}
</script>

<style scoped>
.spc { width: 100%; }
.spc__grid {
  position: relative;
  width: 100%;
  aspect-ratio: 16 / 10;
  border: 1px solid var(--u2-line);
  border-radius: 8px;
  overflow: hidden;
  background:
    repeating-linear-gradient(90deg, rgba(111,166,156,.07) 0 1px, transparent 1px 8%),
    repeating-linear-gradient(0deg, rgba(111,166,156,.07) 0 1px, transparent 1px 8%),
    radial-gradient(ellipse at 50% 20%, #241e19 0%, #17120f 70%);
}
.spc.is-edit .spc__grid { cursor: crosshair; }

.spc__wall-top {
  position: absolute; left: 0; right: 0; top: 0; height: 9%;
  background: linear-gradient(180deg, #2a221b, #1b1611);
  border-bottom: 2px solid #4a3e33;
}
.spc__wall-l, .spc__wall-r {
  position: absolute; top: 9%; bottom: 0; width: 1.5%;
  background: linear-gradient(90deg, #2a221b, #1b1611);
}
.spc__wall-l { left: 0; }
.spc__wall-r { right: 0; transform: scaleX(-1); }

.spc__mark {
  position: absolute;
  transform: translate(-50%, -50%);
  min-width: 34px; max-width: 90px;
  padding: 3px 6px;
  border: 1px solid #6b5844;
  border-radius: 3px;
  background: rgba(43, 35, 28, 0.92);
  color: var(--u2-ink-2);
  font-size: 9.5px;
  text-align: center;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  cursor: pointer;
}
.spc.is-edit .spc__mark { cursor: grab; }
.spc__mark.k-door { border-color: var(--u2-amber); background: rgba(80, 58, 26, 0.9); }
.spc__mark.k-window { border-color: var(--u2-blue, #4d9fff); background: rgba(30, 52, 78, 0.9); }
.spc__mark.k-stand { border-color: #7a6552; }
.spc__mark.is-sel { outline: 1px solid var(--u2-primary); outline-offset: 1px; }
.spc__mark.is-lock { cursor: not-allowed; }
.spc__mark.is-lock::after { content: " ⊘"; color: var(--u2-ink-4); }

.spc__spot {
  position: absolute;
  transform: translate(-50%, -50%);
  width: 18px; height: 18px;
  cursor: pointer;
}
.spc.is-edit .spc__spot { cursor: grab; }
.spc__cone {
  position: absolute; left: 50%; top: 50%;
  width: 86px; height: 86px;
  transform-origin: left center;
  background: conic-gradient(from -16deg, rgba(111,166,156,.16), transparent 32deg);
  clip-path: polygon(0 50%, 100% 0, 100% 100%);
  pointer-events: none;
}
.spc__cam {
  position: absolute; left: 50%; top: 50%;
  transform: translate(-50%, -50%);
  width: 9px; height: 9px;
  border-radius: 50%;
  background: var(--u2-primary);
  border: 1px solid #d8f0ea;
  box-shadow: 0 0 0 3px rgba(111,166,156,.18);
}
.spc__label {
  position: absolute; left: 14px; top: 50%;
  transform: translateY(-50%);
  font-size: 9px; color: var(--u2-ink-2);
  white-space: nowrap; pointer-events: none;
}
.spc__spot.is-sel .spc__label { color: var(--u2-primary); }
.spc__spot.is-sel .spc__cam { outline: 2px solid var(--u2-primary); outline-offset: 2px; }

.spc__hint {
  position: absolute; left: 50%; top: 58%;
  transform: translate(-50%, -50%);
  font-size: 11px; color: var(--u2-ink-4);
  text-align: center; white-space: nowrap;
}

.spc__foot {
  display: flex; align-items: center; gap: 8px;
  padding: 6px 2px;
}
</style>

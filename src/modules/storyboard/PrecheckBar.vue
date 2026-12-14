<template>
  <div class="pcb" :class="{ 'is-ok': !warns.length }">
    <template v-if="warns.length">
      <span class="pcb__sum"><b>{{ warns.length }}</b> 项待处理</span>
      <span v-for="(w, i) in warns.slice(0, 3)" :key="i" class="pcb__it" :class="'is-' + w.level">
        {{ w.text }}
      </span>
      <span v-if="warns.length > 3" class="pcb__more">还有 {{ warns.length - 3 }} 项</span>
      <div class="u2-grow" />
      <button class="pcb__btn" @click="$emit('jump', warns[0].shotIndexes[0])">定位第一处</button>
    </template>
    <template v-else>
      <span class="pcb__ok">连续性检查通过</span>
      <span class="pcb__hint">景别、运镜、出场都对得上</span>
    </template>
  </div>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  items: { type: Array, default: () => [] },
})
defineEmits(['jump'])

const warns = computed(() => props.items || [])
</script>

<style scoped>
.pcb {
  display: flex;
  align-items: center;
  gap: 14px;
  flex: none;
  padding: 7px 14px;
  font-size: 11.5px;
  background: var(--u2-amber-soft);
  border-bottom: 1px solid #4a3a20;
  color: #dcb473;
  overflow: hidden;
  white-space: nowrap;
}
.pcb.is-ok { background: transparent; border-bottom-color: var(--u2-line); color: var(--u2-ink-3); }
.pcb__sum b { font-family: var(--u2-f-mono); font-weight: 500; }
.pcb__it {
  padding: 1px 7px;
  border-radius: 2px;
  background: rgba(200, 146, 62, 0.14);
  border: 1px solid #55401f;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 42%;
}
.pcb__it.is-info { background: rgba(111, 166, 156, 0.1); border-color: var(--u2-primary-dim); color: var(--u2-primary); }
.pcb__more { color: var(--u2-ink-4); }
.pcb__btn {
  border: 1px solid #55401f;
  background: transparent;
  color: #dcb473;
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 2px;
  cursor: pointer;
}
.pcb__btn:hover { background: rgba(200, 146, 62, 0.18); }
.pcb__ok { color: var(--u2-primary); }
.pcb__hint { color: var(--u2-ink-4); font-size: 11px; }
</style>

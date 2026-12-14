<template>
  <nav class="sct">
    <div class="sct__sec">
      <div class="sct__hd">
        <span>剧集</span>
        <div class="u2-grow" />
        <button class="sct__add" title="新增一集" @click="$emit('add-episode')">＋</button>
      </div>
      <template v-for="(ep, i) in episodes" :key="ep.episode_id">
        <div
          class="sct__row"
          :class="{ 'is-on': ep.episode_id === currentEid && !currentSid }"
          @click="$emit('select-episode', ep.episode_id)"
        >
          <span class="sct__no">{{ String(i + 1).padStart(2, '0') }}</span>
          <span class="sct__ttl">{{ ep.title || '未命名' }}</span>
          <UiStatus :state="ep.locked ? 'lock' : statusOf(ep)" :label="''" />
        </div>
        <!-- 当前集展开场节点：三级结构在树里可见（文档 §4.3 唯一导航） -->
        <div v-if="ep.episode_id === currentEid" class="sct__scenes">
          <div
            v-for="(sc, j) in scenes"
            :key="sc.scene_id"
            class="sct__row sct__row--scene"
            :class="{ 'is-on': sc.scene_id === currentSid }"
            @click="$emit('select-scene', sc.scene_id)"
          >
            <span class="sct__no">└ {{ String(j + 1).padStart(2, '0') }}</span>
            <span class="sct__ttl">{{ sc.location || '未标地点' }}</span>
            <span class="u2-mono u2-tiny u2-dim">{{ (linesByScene[sc.scene_id] || []).length }}</span>
          </div>
        </div>
      </template>
      <div v-if="!episodes.length" class="sct__empty">还没有集，先新增一集</div>
    </div>

    <div class="sct__sec" v-if="characters.length">
      <div class="sct__hd">
        <span>人物</span><div class="u2-grow" />
        <button class="sct__link" title="人物关系图谱" @click="$emit('open-relations')">关系图</button>
        <span class="u2-tag">{{ characters.length }}</span>
      </div>
      <div
        v-for="c in characters"
        :key="c.character_id"
        class="sct__row sct__row--plain"
        style="cursor: pointer"
        @click="$emit('select-character', c.character_id)"
      >
        <span class="sct__dot" />
        <span class="sct__ttl">{{ c.name }}</span>
        <span v-if="c.role" class="u2-tag">{{ c.role }}</span>
      </div>
    </div>

    <div class="sct__sec">
      <div class="sct__hd"><span>事件表</span><div class="u2-grow" /></div>
      <div class="sct__row sct__row--plain" style="cursor: pointer" @click="$emit('open-events')">
        <span class="sct__dot" /><span class="sct__ttl">章节事件</span>
      </div>
    </div>

    <div class="u2-grow" />
    <div class="sct__foot">
      <div class="u2-row u2-tiny u2-dim">
        <span>{{ episodes.length }} 集</span>
        <div class="u2-grow" />
        <span class="u2-mono" title="全部剧集的场次总数">全集 {{ totalScenes }} 场</span>
      </div>
    </div>
  </nav>
</template>

<script setup>
import { computed } from 'vue'
import UiStatus from '../../components/ui/UiStatus.vue'

const props = defineProps({
  episodes: { type: Array, default: () => [] },
  characters: { type: Array, default: () => [] },
  currentEid: { type: String, default: '' },
  scenes: { type: Array, default: () => [] },
  currentSid: { type: String, default: '' },
  linesByScene: { type: Object, default: () => ({}) },
})
defineEmits(['select-episode', 'select-scene', 'select-character', 'open-relations', 'open-events', 'add-episode'])

const totalScenes = computed(() =>
  props.episodes.reduce((n, e) => n + (e.scene_count || 0), 0)
)

function statusOf(ep) {
  if (ep.status === 'confirmed' || ep.status === 'delivered') return 'ready'
  if ((ep.hook_open && ep.hook_end) || ep.scene_count > 0) return 'review'
  return 'draft'
}
</script>

<style scoped>
.sct {
  display: flex;
  flex-direction: column;
  min-height: 0;
  height: 100%;
  background: var(--u2-surface);
  border-right: 1px solid var(--u2-line);
}
.sct__sec { padding: 12px 8px 4px; }
.sct__hd {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 0 8px 6px;
  font-size: 10px;
  letter-spacing: 0.1em;
  color: var(--u2-ink-4);
  text-transform: uppercase;
}
.sct__add {
  width: 18px; height: 18px;
  border: 1px solid var(--u2-line-2);
  border-radius: 2px;
  background: transparent;
  color: var(--u2-ink-3);
  font-size: 11px;
  line-height: 1;
  cursor: pointer;
}
.sct__add:hover { color: var(--u2-ink); border-color: var(--u2-ink-4); background: var(--u2-panel); }

.sct__row {
  display: flex;
  align-items: center;
  gap: 7px;
  height: 30px;
  padding: 0 8px;
  border-radius: 2px;
  color: var(--u2-ink-2);
  font-size: 13px;
  cursor: pointer;
}
.sct__row:hover { background: var(--u2-panel); color: var(--u2-ink); }
.sct__row.is-on { background: var(--u2-raise); color: var(--u2-ink); }
.sct__row.is-on::before {
  content: "";
  width: 2px;
  height: 14px;
  margin-left: -8px;
  margin-right: 6px;
  background: var(--u2-primary);
  border-radius: 2px;
}
.sct__row--plain { cursor: default; height: 26px; }
.sct__no { font-family: var(--u2-f-mono); font-size: 10px; color: var(--u2-ink-4); width: 20px; }
.sct__ttl {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.sct__dot {
  width: 5px; height: 5px; border-radius: 50%;
  background: var(--u2-ink-4);
  margin-left: 4px;
}
.sct__scenes { margin-left: 12px; }
.sct__link { border: none; background: none; color: var(--u2-primary); font-family: var(--u2-f-ui); font-size: 10px; cursor: pointer; padding: 0 4px; }
.sct__row--scene { font-size: 11px; }
.sct__row--scene .sct__ttl { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sct__empty {
  padding: 10px 10px 14px;
  font-size: 11px;
  line-height: 1.6;
  color: var(--u2-ink-4);
}
.sct__foot {
  padding: 10px 14px;
  border-top: 1px solid var(--u2-line);
}
</style>

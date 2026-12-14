<template>
  <section class="bp">
    <div class="bp__head">
      <div class="bp__crumb u2-tiny u2-dim">人物小传 · 与 02 资产互相跳转</div>
      <div class="u2-grow" />
      <UiStatus :state="statusState" :label="statusLabel" />
    </div>

    <div class="bp__body">
      <!-- 角色选择（三级结构唯一导航：与剧本角色同源） -->
      <div class="bp__tabs">
        <button
          v-for="c in characters"
          :key="c.character_id"
          class="bp__tab"
          :class="{ 'is-on': c.character_id === currentId }"
          @click="$emit('select', c.character_id)"
        >{{ c.name }}</button>
        <div v-if="!characters.length" class="u2-tiny u2-dim">还没有剧本角色。</div>
      </div>

      <template v-if="currentId">
        <div v-for="f in FIELDS" :key="f.key" class="bp__field">
          <label class="u2-field__label">{{ f.label }}</label>
          <textarea
            v-if="f.rows"
            class="u2-textarea"
            :rows="f.rows"
            :value="bio?.[f.key] || ''"
            :disabled="locked"
            :placeholder="f.ph"
            @blur="save(f.key, $event)"
          />
          <input
            v-else
            class="u2-input"
            :value="bio?.[f.key] || ''"
            :disabled="locked"
            :placeholder="f.ph"
            @blur="save(f.key, $event)"
          />
        </div>

        <div class="bp__arc">
          <div class="u2-tiny u2-dim">人物弧光</div>
          <div class="bp__arc-line">
            <span class="bp__arc-node" v-for="(a, i) in ARC" :key="a.key">
              <i>{{ i + 1 }}</i>{{ a.label }}
            </span>
          </div>
        </div>

        <div class="bp__actions">
          <button class="u2-btn u2-btn--sm" :disabled="locked" @click="setStatus('confirmed')">
            {{ bio?.status === 'confirmed' ? '已确认' : '确认小传' }}
          </button>
          <button class="u2-btn u2-btn--sm" @click="setStatus(locked ? 'confirmed' : 'locked')">
            {{ locked ? '解锁小传' : '锁定小传' }}
          </button>
        </div>
        <p class="u2-tiny u2-dim" style="line-height: 1.7; margin-top: 8px">
          锁定后不会被后续重扩写覆盖。这里只读剧本角色，资产卡在 02 资产里维护。
        </p>
      </template>
    </div>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import UiStatus from '../../components/ui/UiStatus.vue'

const props = defineProps({
  characters: { type: Array, default: () => [] },
  bios: { type: Array, default: () => [] },
  currentId: { type: String, default: '' },
})
const emit = defineEmits(['select', 'save', 'status'])

const bio = computed(() => props.bios.find((b) => b.character_id === props.currentId) || null)
const locked = computed(() => bio.value?.status === 'locked')
const statusState = computed(() => locked.value ? 'lock' : (bio.value?.status === 'confirmed' ? 'ready' : 'draft'))
const statusLabel = computed(() => locked.value ? '已锁定' : (bio.value?.status === 'confirmed' ? '已确认' : '待确认'))

// 文档 A2：一句话定位/生平/核心动机/恐惧/弧光三段/口头禅与说话风格
const FIELDS = [
  { key: 'positioning', label: '一句话定位', ph: '这个角色是谁' },
  { key: 'life_story', label: '生平', rows: 3, ph: '他从哪里来，经历过什么' },
  { key: 'motivation', label: '核心动机', rows: 2, ph: '他真正想要什么' },
  { key: 'fear', label: '恐惧', rows: 2, ph: '他最怕失去什么' },
  { key: 'arc_start', label: '弧光 · 起点', ph: '故事开始时他是什么样' },
  { key: 'arc_turn', label: '弧光 · 转折', ph: '什么事让他改变' },
  { key: 'arc_end', label: '弧光 · 终点', ph: '故事结束时他成为谁' },
  { key: 'catchphrase', label: '口头禅', ph: '他反复说的话' },
  { key: 'speech_style', label: '说话风格', rows: 2, ph: '用词、节奏、语气' },
]
const ARC = [
  { key: 'arc_start', label: '起点' },
  { key: 'arc_turn', label: '转折' },
  { key: 'arc_end', label: '终点' },
]

function save(key, e) {
  const v = e.target.value.trim()
  if (v !== (bio.value?.[key] || '')) emit('save', props.currentId, { [key]: v })
}
function setStatus(status) {
  emit('status', props.currentId, status)
}
</script>

<style scoped>
.bp { display: flex; flex-direction: column; min-height: 0; height: 100%; overflow: hidden; }
.bp__head { display: flex; align-items: center; gap: 8px; padding: 10px 14px; border-bottom: 1px solid var(--u2-line); }
.bp__body { flex: 1; overflow-y: auto; padding: 14px; }
.bp__tabs { display: flex; flex-wrap: wrap; gap: 5px; margin-bottom: 16px; }
.bp__tab {
  border: 1px solid var(--u2-line); border-radius: 2px; background: var(--u2-void);
  color: var(--u2-ink-3); font-family: var(--u2-f-ui); font-size: 11px; padding: 4px 9px; cursor: pointer;
}
.bp__tab.is-on { border-color: var(--u2-primary); color: var(--u2-primary); }
.bp__field { margin-bottom: 12px; }
.bp__arc { padding: 10px 0; border-top: 1px solid var(--u2-line); }
.bp__arc-line { display: flex; gap: 6px; margin-top: 6px; }
.bp__arc-node {
  flex: 1; display: flex; align-items: center; gap: 5px;
  font-size: 10px; color: var(--u2-ink-3);
  border: 1px solid var(--u2-line); border-radius: 2px; padding: 5px;
}
.bp__arc-node i {
  font-style: normal; font-family: var(--u2-f-mono); font-size: 9px;
  color: var(--u2-primary); border: 1px solid var(--u2-primary-dim); border-radius: 50%;
  width: 14px; height: 14px; display: inline-flex; align-items: center; justify-content: center;
}
.bp__actions { display: flex; gap: 6px; padding-top: 10px; }
</style>

<template>
  <aside class="sci">
    <div class="sci__head">
      <h5>本集检查</h5>
      <div class="u2-grow" />
      <UiStatus :state="episode?.locked ? 'lock' : 'draft'" :label="episode?.locked ? '已锁定' : '编辑中'" />
    </div>

    <template v-if="episode">
      <div class="sci__sec">
        <h4><span class="sci__idx">01</span>三钩子</h4>
        <div v-for="h in HOOKS" :key="h.key" class="sci__hook">
          <div class="sci__hook-h">
            <span>{{ h.label }}</span>
            <span class="u2-mono u2-tiny">{{ h.window }}</span>
          </div>
          <div
            v-if="episode.locked"
            class="sci__hook-v"
            :class="{ 'is-missing': !episode[h.key] }"
          >{{ episode[h.key] || '未填写' }}</div>
          <textarea
            v-else
            class="sci__hook-input"
            :class="{ 'is-missing': !episode[h.key] }"
            rows="2"
            :value="episode[h.key] || ''"
            :placeholder="h.ph"
            @blur="saveHook(h.key, $event)"
          />
        </div>
      </div>

      <div class="sci__sec">
        <h4><span class="sci__idx">02</span>规模</h4>
        <div class="sci__kv"><span>场数</span><b>{{ stats.scenes }}</b></div>
        <div class="sci__kv"><span>台词</span><b>{{ stats.lines }}</b></div>
        <div class="sci__kv"><span>台词总时长</span><b>{{ stats.secs }}s</b></div>
        <div class="sci__meter">
          <i :style="{ width: Math.min(100, (stats.secs / 90) * 100) + '%' }" />
        </div>
        <div class="u2-tiny u2-dim" style="margin-top: 6px">
          目标 90s · {{ stats.secs >= 90 ? '已达标' : '还差 ' + (90 - stats.secs) + 's' }}
        </div>
      </div>

      <div class="sci__sec">
        <h4><span class="sci__idx">03</span>集信息</h4>
        <div class="u2-field">
          <label class="u2-field__label">集标题</label>
          <input
            class="u2-input"
            :value="episode.title || ''"
            :disabled="episode.locked"
            @blur="saveField('title', $event)"
          />
        </div>
        <div class="u2-field" style="margin-top: 8px">
          <label class="u2-field__label">定位（一句话）</label>
          <textarea
            class="u2-textarea"
            rows="2"
            :value="episode.one_line || ''"
            :disabled="episode.locked"
            placeholder="这一集在整部戏里起什么作用"
            @blur="saveField('one_line', $event)"
          />
        </div>
      </div>

      <RhythmCurve
        :scenes="rhythmScenes"
        :episode="episode"
        :current-scene-index="currentSceneIndex"
      />

      <div class="sci__sec sci__sec--last">
        <button
          class="u2-btn"
          :class="episode.locked ? 'u2-btn--primary' : ''"
          style="width: 100%"
          @click="$emit('toggle-lock')"
        >
          {{ episode.locked ? '解锁这一集' : '锁定这一集' }}
        </button>
        <p class="u2-tiny u2-dim" style="margin-top: 8px; line-height: 1.7">
          {{ episode.locked ? '锁定后，后续扩写不会覆盖这一集的内容。' : '定稿后锁定，避免被后续扩写覆盖。' }}
        </p>
      </div>
    </template>

    <div v-else class="sci__sec u2-tiny u2-dim">选中一集后显示检查项。</div>
  </aside>
</template>

<script setup>
import UiStatus from '../../components/ui/UiStatus.vue'
import { computed } from 'vue'
import RhythmCurve from './RhythmCurve.vue'

const props = defineProps({
  episode: { type: Object, default: null },
  stats: { type: Object, default: () => ({ scenes: 0, lines: 0, secs: 0 }) },
  scenes: { type: Array, default: () => [] },
  linesByScene: { type: Object, default: () => ({}) },
})

const emit = defineEmits(['patch-episode', 'toggle-lock'])

const rhythmScenes = computed(() =>
  (props.scenes || []).map((s) => ({
    ...s,
    lines: props.linesByScene?.[s.scene_id] || [],
  }))
)
const currentSceneIndex = computed(() => -1)

const HOOKS = [
  { key: 'hook_open', label: '开场', window: '0-15s', ph: '前 15 秒抓住人的那一句' },
  { key: 'hook_mid', label: '中段反转', window: '45-60s', ph: '翻盘或揭示，让人不敢快进' },
  { key: 'hook_end', label: '结尾悬念', window: '85-92s', ph: '留下一件没交代完的事' },
]

function saveHook(key, e) {
  const v = e.target.value.trim()
  if (v !== (props.episode?.[key] || '')) emit('patch-episode', { [key]: v })
}

function saveField(key, e) {
  const v = e.target.value.trim()
  if (v !== (props.episode?.[key] || '')) emit('patch-episode', { [key]: v })
}
</script>

<style scoped>
.sci {
  display: flex;
  flex-direction: column;
  min-height: 0;
  height: 100%;
  overflow-y: auto;
  background: var(--u2-surface);
  border-left: 1px solid var(--u2-line);
}
.sci__head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--u2-line);
  position: sticky;
  top: 0;
  background: var(--u2-surface);
  z-index: 2;
}
.sci__head h5 {
  font-size: 11px;
  font-weight: 500;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--u2-ink-3);
}
.sci__sec { padding: 14px; border-bottom: 1px solid var(--u2-line); }
.sci__sec--last { border-bottom: none; }
.sci__sec h4 {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  font-weight: 600;
  color: var(--u2-ink-2);
  margin-bottom: 10px;
}
.sci__idx { font-family: var(--u2-f-mono); font-size: 9px; color: var(--u2-ink-4); }

.sci__hook { margin-bottom: 10px; }
.sci__hook:last-child { margin-bottom: 0; }
.sci__hook-h {
  display: flex;
  justify-content: space-between;
  font-size: 10px;
  color: var(--u2-ink-3);
  margin-bottom: 3px;
}
.sci__hook-v {
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--u2-ink);
}
.sci__hook-v.is-missing { color: var(--u2-amber); }
.sci__hook-input {
  width: 100%;
  border: 1px solid var(--u2-line);
  border-radius: 2px;
  background: var(--u2-void);
  color: var(--u2-ink);
  font-family: var(--u2-f-ui);
  font-size: 12px;
  line-height: 1.6;
  padding: 4px 6px;
  resize: vertical;
}
.sci__hook-input:focus {
  outline: none;
  border-color: var(--u2-primary-dim);
  box-shadow: 0 0 0 2px var(--u2-primary-soft);
}
.sci__hook-input.is-missing { border-color: #55401f; background: var(--u2-amber-soft); }

.sci__kv {
  display: flex;
  justify-content: space-between;
  font-size: 11.5px;
  color: var(--u2-ink-3);
  padding: 2px 0;
}
.sci__kv b { font-family: var(--u2-f-mono); font-weight: 400; color: var(--u2-ink); }
.sci__meter {
  height: 3px;
  border-radius: 2px;
  background: var(--u2-raise);
  overflow: hidden;
  margin-top: 8px;
}
.sci__meter i { display: block; height: 100%; background: var(--u2-primary); }
</style>

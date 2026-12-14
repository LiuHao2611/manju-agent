<template>
  <div class="scp">
    <div v-if="!episode" class="scp__empty">
      <div class="u2-empty">
        <h4>还没有选中任何一集</h4>
        <p>从左边选一集开始写，或者先新增一集。每一集下面再拆场，场里写台词。</p>
        <button class="u2-btn u2-btn--solid" @click="$emit('add-episode')">新增一集</button>
      </div>
    </div>

    <article v-else class="u2-paper scp__paper">
      <div class="u2-paper__kicker">第 {{ episode.index }} 集 · 剧本</div>
      <h2 class="scp__title">{{ episode.title || '未命名' }}</h2>
      <div class="u2-paper__meta">
        <span>{{ scenes.length }} 场</span>
        <span>{{ totalLines }} 句</span>
        <span>{{ episode.status === 'draft' ? '草稿' : episode.status === 'confirmed' ? '已确认' : '已交付' }}</span>
        <span v-if="episode.locked">已锁定</span>
      </div>

      <!-- 三钩子：按 UI 文档 §5「缺钩子用琥珀写在正文位置，不弹窗」，三条全显 -->
      <div class="scp__hooks">
        <div
          v-for="h in HOOKS" :key="h.key"
          class="scp__hook" :class="{ 'is-missing': !episode[h.key] }"
        >
          <span class="scp__hook-k">{{ h.label }}</span>
          <span class="scp__hook-v">{{ episode[h.key] || h.ph }}</span>
        </div>
      </div>

      <!-- 场次标尺（UI 文档 §5 唯一亮点）：一集内各场按位置排布，点场跳到该场 -->
      <nav v-if="scenes.length" class="scp__ruler" aria-label="场次标尺">
        <span class="scp__ruler-label">场</span>
        <button
          v-for="sc in scenes" :key="sc.scene_id"
          class="scp__ruler-tick" :class="{ 'is-on': currentSceneId === sc.scene_id }"
          :title="`第 ${sc.index} 场 · ${sc.location || '未标地点'}`"
          @click="$emit('select-scene', sc.scene_id)"
        >{{ sc.index }}</button>
        <span class="scp__ruler-end">{{ scenes.length }} 场</span>
      </nav>

      <div v-for="(sc, si) in scenes" :key="sc.scene_id" class="scp__scene">
        <div class="u2-paper__slug">
          <span>
            场 {{ episode.index }}-{{ sc.index }}
            　{{ sc.location || '未标地点' }}
            <template v-if="sc.time_weather">　{{ sc.time_weather }}</template>
            <template v-if="sc.int_ext">　{{ sc.int_ext }}</template>
          </span>
          <span class="scp__slug-r">{{ lineCount(sc) }} 句</span>
        </div>

        <p v-if="sc.summary" class="scp__summary">{{ sc.summary }}</p>

        <div
          v-for="ln in linesOf(sc.scene_id)"
          :key="ln.line_id"
          class="u2-line"
          :class="{ 'is-editing': editingId === ln.line_id }"
        >
          <span class="u2-line__who">{{ ln.character_name || kindLabel(ln.kind) }}</span>

          <template v-if="editingId === ln.line_id">
            <textarea
              ref="editBox"
              v-model="editingText"
              class="scp__edit"
              rows="2"
              @keydown.enter.exact.prevent="commitLine(ln)"
              @keydown.esc.prevent="cancelEdit"
              @blur="commitLine(ln)"
            />
          </template>
          <span v-else class="u2-line__say" @click="startEdit(ln)">{{ ln.text }}</span>

          <span class="u2-line__cue">{{ lineCue(ln) }}</span>
        </div>

        <!-- 新增台词：不弹窗，直接在当前场末尾开一行 -->
        <div v-if="pendingScene === sc.scene_id" class="u2-line scp__pending">
          <select v-model="pendingWho" class="scp__who-select">
            <option value="">（动作）</option>
            <option v-for="c in characters" :key="c.character_id" :value="c.character_id">{{ c.name }}</option>
          </select>
          <input
            ref="pendingBox"
            v-model="pendingText"
            class="scp__edit"
            placeholder="写一句台词，回车保存，Esc 取消"
            @keydown.enter.prevent="commitPending(sc)"
            @keydown.esc.prevent="pendingScene = ''"
          />
          <span class="u2-line__cue">新</span>
        </div>

        <button
          v-if="!episode.locked"
          class="scp__add-line"
          @click="openPending(sc.scene_id)"
        >＋ 加一句台词</button>
      </div>

      <button v-if="!episode.locked" class="scp__add-scene" @click="$emit('add-scene')">
        ＋ 新增一场
      </button>
      <p v-else class="scp__locked-note">这一集已锁定，解锁后才能改。</p>
    </article>
  </div>
</template>

<script setup>
import { computed, nextTick, ref } from 'vue'
import { LINE_KINDS } from './api.js'

const props = defineProps({
  episode: { type: Object, default: null },
  scenes: { type: Array, default: () => [] },
  lines: { type: Object, default: () => ({}) },
  characters: { type: Array, default: () => [] },
  currentSceneId: { type: String, default: '' },
})
const HOOKS = [
  { key: 'hook_open', label: '开场', ph: '还没写开场钩子' },
  { key: 'hook_mid', label: '反转', ph: '还没写中段反转' },
  { key: 'hook_end', label: '悬念', ph: '还没写结尾悬念' },
]
/** 台词行右侧常显灰注：音色 · 情绪 · 语速（UI 文档 §5，缺项不显示） */
function lineCue(ln) {
  const bits = []
  if (ln.voice_name) bits.push(ln.voice_name)
  if (ln.emotion) bits.push(ln.emotion)
  if (ln.est_secs) bits.push(ln.est_secs + 's')
  return bits.join(' · ')
}

const emit = defineEmits(['patch-line', 'add-line', 'add-scene', 'add-episode', 'select-scene'])

const editingId = ref('')
const editingText = ref('')
const editBox = ref(null)

const pendingScene = ref('')
const pendingText = ref('')
const pendingWho = ref('')
const pendingBox = ref(null)

const totalLines = computed(() =>
  props.scenes.reduce((n, s) => n + (props.lines[s.scene_id] || []).length, 0)
)

function linesOf(sid) {
  return props.lines[sid] || []
}

function lineCount(sc) {
  return (props.lines[sc.scene_id] || []).length || sc.line_count || 0
}

function kindLabel(kind) {
  return LINE_KINDS.find((k) => k.value === kind)?.label || '旁白'
}

function startEdit(ln) {
  if (props.episode?.locked) return
  editingId.value = ln.line_id
  editingText.value = ln.text
  nextTick(() => editBox.value?.[0]?.focus?.())
}

function cancelEdit() {
  editingId.value = ''
  editingText.value = ''
}

function commitLine(ln) {
  const text = editingText.value.trim()
  if (!editingId.value) return
  if (text && text !== ln.text) emit('patch-line', { line_id: ln.line_id, text })
  cancelEdit()
}

function openPending(sid) {
  pendingScene.value = sid
  pendingText.value = ''
  pendingWho.value = ''
  nextTick(() => pendingBox.value?.[0]?.focus?.())
}

function commitPending(sc) {
  const text = pendingText.value.trim()
  if (!text) {
    pendingScene.value = ''
    return
  }
  emit('add-line', {
    scene_id: sc.scene_id,
    text,
    character_id: pendingWho.value || null,
    kind: pendingWho.value ? 'dialogue' : 'narration',
  })
  pendingScene.value = ''
  pendingText.value = ''
}
</script>

<style scoped>
.scp { padding: 24px; max-width: 780px; margin: 0 auto; }
.scp__empty { padding-top: 8vh; display: flex; justify-content: center; }
.scp__paper { padding-bottom: 22px; }
.scp__title { cursor: default; }

/* 三钩子：文字级提示（不在纸面上铺色块），缺的用琥珀字+左缘细线。
   文档要求「写在正文位置」，即融入正文而非做成三张卡片抢焦点。 */
.scp__hooks { display: flex; flex-direction: column; gap: 2px; margin-bottom: 12px; }
.scp__hook {
  display: flex; gap: 10px; align-items: baseline;
  padding: 2px 8px; border-left: 2px solid rgba(36, 30, 25, 0.18);
}
.scp__hook.is-missing { border-left-color: var(--u2-amber); }
.scp__hook.is-missing .scp__hook-v { color: var(--u2-paper-warn); }
.scp__hook-v { color: var(--u2-paper-ink); }
/* 场次标尺：本集场次的等距刻度，点刻度跳到该场（唯一导航） */
.scp__ruler {
  display: flex; align-items: center; gap: 4px;
  padding: 4px 0 10px; margin-bottom: 2px;
  border-bottom: 1px solid rgba(36, 30, 25, 0.12);
}
.scp__ruler-label, .scp__ruler-end {
  font-family: var(--u2-f-ui); font-size: 10px; color: var(--u2-paper-ink-2);
}
.scp__ruler-end { margin-left: auto; }
.scp__ruler-tick {
  min-width: 24px; min-height: 24px;
  border: 1px solid rgba(36, 30, 25, 0.25); border-radius: 2px;
  background: transparent; color: var(--u2-paper-ink-2);
  font-family: var(--u2-f-mono); font-size: 10px; cursor: pointer;
}
.scp__ruler-tick:hover { border-color: var(--u2-primary); color: var(--u2-paper-ink); }
.scp__ruler-tick.is-on { background: var(--u2-paper-ink); color: var(--u2-paper); border-color: var(--u2-paper-ink); }
.scp__hook-k {
  font-family: var(--u2-f-ui);
  font-size: 10px;
  letter-spacing: 0.08em;
  color: var(--u2-paper-ink-2);
  flex: none;
}
.scp__hook-v { font-size: 13px; line-height: 1.7; }
.scp__hook.is-missing .scp__hook-v { color: var(--u2-paper-warn); }

.scp__scene { margin-top: 4px; }
.scp__slug-r { font-family: var(--u2-f-ui); font-size: 10px; font-weight: 400; color: var(--u2-paper-ink-2); }
.scp__summary {
  font-size: 13px !important;
  line-height: 1.85 !important;
  color: var(--u2-paper-note);
  margin: 2px 0 8px !important;
  padding-left: 2px;
  border-left: 2px solid rgba(36, 30, 25, 0.14);
  padding-left: 10px;
}

.scp__edit {
  width: 100%;
  border: 1px solid rgba(36, 30, 25, 0.3);
  border-radius: 2px;
  background: var(--u2-paper-field);
  color: var(--u2-paper-ink);
  font-family: var(--u2-f-read);
  font-size: 14px;
  line-height: 1.8;
  padding: 4px 7px;
  resize: vertical;
  outline: none;
}
.scp__edit:focus { border-color: var(--u2-primary); box-shadow: 0 0 0 2px rgba(111, 166, 156, 0.2); }

.scp__pending { padding-top: 8px; }
.scp__who-select {
  font-family: var(--u2-f-ui);
  font-size: 11px;
  font-weight: 600;
  border: 1px solid rgba(36, 30, 25, 0.25);
  border-radius: 2px;
  background: var(--u2-paper-field);
  color: var(--u2-paper-ink);
  padding: 3px 4px;
  margin-top: 2px;
  max-width: 100%;
}

.scp__add-line,
.scp__add-scene {
  margin-top: 8px;
  border: 1px dashed rgba(36, 30, 25, 0.25);
  border-radius: 3px;
  background: transparent;
  color: var(--u2-paper-ink-2);
  font-family: var(--u2-f-ui);
  font-size: 11px;
  padding: 4px 10px;
  cursor: pointer;
}
.scp__add-line:hover,
.scp__add-scene:hover { border-color: rgba(36, 30, 25, 0.5); color: var(--u2-paper-ink); background: rgba(36, 30, 25, 0.04); }
.scp__add-scene { display: block; width: 100%; margin-top: 18px; padding: 8px; }

.scp__locked-note {
  margin-top: 18px !important;
  font-family: var(--u2-f-ui);
  font-size: 11px !important;
  color: var(--u2-paper-ink-2) !important;
  text-align: center;
}
</style>

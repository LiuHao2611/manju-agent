<template>
  <section class="se">
    <div class="se__head">
      <div class="se__crumb u2-tiny u2-dim">第 {{ episode?.index || 1 }} 集 · 第 {{ scene.index }} 场</div>
      <div class="u2-grow" />
      <UiStatus :state="scene.status === 'confirmed' ? 'ready' : 'draft'" :label="scene.status === 'confirmed' ? '已定稿' : '草稿'" />
    </div>

    <div class="se__paper">
      <!-- 场景头：内/外 · 地点 · 时间天气（文档 §4.1 场景头） -->
      <div class="se__slug">
        <select class="se__int" :value="scene.int_ext || 'INT'" :disabled="locked"
                title="内景 / 外景" @change="$emit('patch-scene', { int_ext: $event.target.value })">
          <option value="INT">内</option>
          <option value="EXT">外</option>
          <option value="INT/EXT">内外</option>
        </select>
        <input class="se__loc" :value="scene.location || ''" :disabled="locked"
               placeholder="地点" @blur="save('location', $event)" />
        <input class="se__time" :value="scene.time_weather || ''" :disabled="locked"
               placeholder="日 / 夜 · 天气" @blur="save('time_weather', $event)" />
      </div>

      <!-- 动作描述 -->
      <div class="se__field">
        <label class="u2-field__label">动作</label>
        <textarea class="se__action" :value="scene.action || ''" :disabled="locked"
                  rows="2" placeholder="这一场发生了什么（只写看得见的动作）"
                  @blur="save('action', $event)" />
      </div>

      <!-- 节拍：节奏曲线的输入源 -->
      <div class="se__field">
        <label class="u2-field__label">节拍</label>
        <textarea class="se__beat" :value="scene.beat || ''" :disabled="locked"
                  rows="2" placeholder="这一场的冲突、反转或悬念"
                  @blur="save('beat', $event)" />
      </div>

      <!-- 台词列表（文档 §4.1：台词行内：角色名 / 音色 / 类型） -->
      <div class="se__field">
        <div class="se__line-hd">
          <label class="u2-field__label">台词</label>
          <span class="u2-mono u2-tiny u2-dim">{{ lines.length }} 句</span>
        </div>
        <div v-for="(ln, i) in lines" :key="ln.line_id" class="se__line">
          <span class="se__no u2-mono">{{ i + 1 }}</span>
          <div class="se__line-main">
            <div class="se__line-top">
              <select class="se__kind" :value="ln.kind || 'dialogue'" :disabled="locked"
                      title="台词类型" @change="$emit('patch-line', ln.line_id, { kind: $event.target.value })">
                <option value="dialogue">对白</option>
                <option value="narration">旁白</option>
                <option value="voiceover">画外音</option>
                <option value="inner">内心</option>
              </select>
              <select class="se__char" :value="ln.character_id || ''" :disabled="locked"
                      title="说话角色" @change="$emit('patch-line', ln.line_id, { character_id: $event.target.value || null })">
                <option value="">未指定</option>
                <option v-for="c in characters" :key="c.character_id" :value="c.character_id">{{ c.name }}</option>
              </select>
              <input class="se__emo" :value="ln.emotion || ''" :disabled="locked"
                     title="情绪" placeholder="情绪" @blur="saveLine(ln, 'emotion', $event)" />
              <span class="u2-mono u2-tiny u2-dim">{{ (ln.est_secs || 2.4).toFixed(1) }}s</span>
            </div>
            <textarea class="se__text" :value="ln.text || ''" :disabled="locked"
                      rows="2" placeholder="台词内容" @blur="saveLine(ln, 'text', $event)" />
          </div>
        </div>
        <p v-if="!lines.length" class="u2-tiny u2-dim se__empty">还没有台词，点下方按钮加一句。</p>
        <button class="u2-btn u2-btn--sm" :disabled="locked" style="margin-top: 8px" @click="$emit('add-line')">＋ 加一句台词</button>
      </div>
    </div>
  </section>
</template>

<script setup>
import UiStatus from '../../components/ui/UiStatus.vue'

const props = defineProps({
  scene: { type: Object, required: true },
  episode: { type: Object, default: null },
  lines: { type: Array, default: () => [] },
  characters: { type: Array, default: () => [] },
  locked: { type: Boolean, default: false },
})
const emit = defineEmits(['patch-scene', 'patch-line', 'add-line'])

function save(key, e) {
  const v = e.target.value.trim()
  if (v !== (props.scene[key] || '')) emit('patch-scene', { [key]: v })
}
function saveLine(ln, key, e) {
  const v = e.target.value.trim()
  if (v !== (ln[key] || '')) emit('patch-line', ln.line_id, { [key]: v })
}
</script>

<style scoped>
.se { display: flex; flex-direction: column; min-height: 0; height: 100%; overflow: hidden; }
.se__head { display: flex; align-items: center; gap: 8px; padding: 10px 14px; border-bottom: 1px solid var(--u2-line); }
.se__crumb { font-family: var(--u2-f-mono); }
.se__paper { flex: 1; overflow-y: auto; padding: 18px; }
.se__slug { display: flex; gap: 8px; margin-bottom: 18px; }
.se__int, .se__char, .se__kind {
  border: 1px solid var(--u2-line); border-radius: 2px; background: var(--u2-void);
  color: var(--u2-ink); font-family: var(--u2-f-ui); font-size: 11px; padding: 3px 5px;
}
.se__int { width: 62px; }
.se__loc, .se__time, .se__emo {
  border: 1px solid var(--u2-line); border-radius: 2px; background: var(--u2-void);
  color: var(--u2-ink); font-family: var(--u2-f-ui); font-size: 12px; padding: 3px 6px;
}
.se__loc { flex: 1; min-width: 100px; }
.se__time { width: 110px; }
.se__field { margin-bottom: 16px; }
.se__action, .se__beat, .se__text {
  width: 100%; border: 1px solid var(--u2-line); border-radius: 2px;
  background: var(--u2-void); color: var(--u2-ink);
  font-family: var(--u2-f-ui); font-size: 12.5px; line-height: 1.7;
  padding: 6px 8px; resize: vertical; box-sizing: border-box;
}
.se__beat { border-left: 2px solid var(--u2-amber); }
.se__line-hd { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
.se__line-hd .u2-field__label { margin: 0; }
.se__line { display: flex; gap: 8px; padding: 8px 0; border-bottom: 1px dashed var(--u2-line); }
.se__no { color: var(--u2-ink-4); font-size: 10px; padding-top: 4px; }
.se__line-main { flex: 1; min-width: 0; }
.se__line-top { display: flex; align-items: center; gap: 5px; margin-bottom: 4px; }
.se__kind { width: 64px; }
.se__char { width: 96px; }
.se__emo { width: 78px; }
.se__text { margin: 0; }
.se__empty { padding: 8px 0 0; }
</style>

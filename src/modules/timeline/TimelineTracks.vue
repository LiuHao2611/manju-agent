<template>
  <div class="tlt">
    <div class="tlt__zoom">
      <span class="u2-tiny u2-dim">缩放</span>
      <input
        class="tlt__range"
        type="range"
        min="1"
        max="6"
        step="0.5"
        :value="zoom"
        @input="$emit('update:zoom', Number($event.target.value))"
      />
      <span class="u2-mono u2-tiny">{{ zoom.toFixed(1) }}×</span>
      <div class="u2-grow" />
      <span class="u2-tiny u2-dim">磁吸</span>
      <span class="u2-tag u2-tag--pk">场首 / 镜首</span>
      <span class="u2-tiny u2-dim">点击轨道定位播放头</span>
    </div>

    <div class="tlt__scroll">
      <div class="tlt__inner" :style="{ width: (100 * zoom) + '%' }">
        <!-- 标尺 -->
        <div class="tlt__ruler" @click="seek" @mousemove="hover">
          <span
            v-for="t in ticks.ticks"
            :key="t.ms"
            class="tlt__tick"
            :style="{ left: t.pct + '%' }"
          >{{ shortDur(t.ms) }}</span>
        </div>

        <!-- 场次分隔：贯穿所有轨道，读时间线时能看出「这是第几场」 -->
        <div class="tlt__scenes">
          <div
            v-for="g in data.scenes"
            :key="g.scene_id"
            class="tlt__scene"
            :style="{ left: (g.start_ms / data.duration_ms) * 100 + '%', width: ((g.end_ms - g.start_ms) / data.duration_ms) * 100 + '%' }"
          >
            <span>场 {{ g.index }} · {{ g.location || '—' }}</span>
          </div>
        </div>

        <!-- 轨道 -->
        <div
          v-for="tk in TRACKS"
          :key="tk.key"
          class="tlt__track"
        >
          <div class="tlt__hd">{{ tk.label }}</div>
          <div class="tlt__lane" @click="seek">
            <div v-if="!clipsOf(tk.key).length" class="tlt__empty">
              {{ tk.hint || '暂无内容' }}
            </div>
            <div
              v-for="c in clipsOf(tk.key)"
              :key="clipKey(tk.key, c)"
              class="tlt__clip"
              :class="[
                'is-' + tk.kind,
                { 'is-on': selectedId === clipKey(tk.key, c), 'is-fail': c.qc_status === 'fail' },
              ]"
              :style="clipStyle(c)"
              :title="clipTitle(tk.key, c)"
              @click.stop="select(tk.key, c, $event)"
            >
              {{ clipText(tk.key, c) }}
            </div>
          </div>
        </div>

        <!-- 播放头 -->
        <div class="tlt__play" :style="{ left: playheadPct + '%' }" />
      </div>
    </div>

    <!-- 时间码行 -->
    <div class="tlt__foot">
      <span class="u2-mono" style="font-size: 15px">{{ timecode(playheadMs) }}</span>
      <span class="u2-tiny u2-dim">播放头</span>
      <div class="u2-grow" />
      <span class="u2-tiny u2-dim">总长</span>
      <span class="u2-mono u2-tiny">{{ timecode(data.duration_ms) }}</span>
      <span class="u2-tag">{{ data.stats.shot_count }} 镜 · {{ data.stats.line_count }} 句</span>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { TRACKS, rulerTicks, shortDur, timecode } from './api.js'

const props = defineProps({
  data: { type: Object, required: true },
  zoom: { type: Number, default: 1 },
  playheadMs: { type: Number, default: 0 },
  selectedId: { type: String, default: '' },
})
const emit = defineEmits(['update:zoom', 'seek', 'select'])

const ticks = computed(() => rulerTicks(props.data.duration_ms || 1))

const playheadPct = computed(() => {
  const d = props.data.duration_ms || 1
  return Math.min(100, Math.max(0, (props.playheadMs / d) * 100))
})

function clipsOf(key) {
  return props.data.tracks[key] || []
}

function clipKey(trackKey, c) {
  return trackKey === 'v1' ? c.shot_id : c.line_id
}

function clipStyle(c) {
  const d = props.data.duration_ms || 1
  return {
    left: (c.start_ms / d) * 100 + '%',
    width: Math.max((c.dur_ms / d) * 100, 0.4) + '%',
  }
}

function clipText(trackKey, c) {
  if (trackKey === 'v1') return c.label
  return c.character_name ? `${c.character_name}：${c.text}` : c.text
}

function clipTitle(trackKey, c) {
  if (trackKey === 'v1') {
    return `镜 ${c.index} · ${c.dur_ms / 1000}s · ${c.status}${c.qc_status === 'fail' ? ' · 质检未过' : ''}`
  }
  return `${c.text}\n${c.start_ms / 1000}s - ${(c.start_ms + c.dur_ms) / 1000}s`
}

function seek(e) {
  const rect = e.currentTarget.getBoundingClientRect()
  const ratio = (e.clientX - rect.left) / rect.width
  emit('seek', Math.round(Math.max(0, Math.min(1, ratio)) * props.data.duration_ms))
}

function hover() { /* 预留：悬停时间提示 */ }

function select(trackKey, c, e) {
  e.stopPropagation()
  emit('select', { track: trackKey, id: clipKey(trackKey, c), clip: c })
  const rect = e.currentTarget.parentElement.getBoundingClientRect()
  const ratio = (e.clientX - rect.left) / rect.width
  emit('seek', Math.round(Math.max(0, Math.min(1, ratio)) * props.data.duration_ms))
}
</script>

<style scoped>
.tlt { display: flex; flex-direction: column; min-height: 0; flex: 1; }
.tlt__zoom {
  display: flex; align-items: center; gap: 8px;
  padding: 6px 14px;
  border-bottom: 1px solid var(--u2-line);
  flex: none;
}
.tlt__range { width: 120px; accent-color: var(--u2-primary); }

.tlt__scroll { flex: 1; min-height: 0; overflow: auto; padding-bottom: 8px; }
.tlt__inner { position: relative; min-width: 100%; }

.tlt__ruler {
  position: relative;
  height: 22px;
  margin-left: 82px;
  border-bottom: 1px solid var(--u2-line);
  cursor: crosshair;
}
.tlt__tick {
  position: absolute;
  top: 4px;
  transform: translateX(-50%);
  font-family: var(--u2-f-mono);
  font-size: 9px;
  color: var(--u2-ink-4);
  border-left: 1px solid var(--u2-line);
  padding-left: 4px;
  height: 14px;
  white-space: nowrap;
}

.tlt__scenes {
  position: relative;
  height: 18px;
  margin-left: 82px;
  border-bottom: 1px solid #251f1a;
}
.tlt__scene {
  position: absolute;
  top: 0; bottom: 0;
  border-left: 1px solid var(--u2-primary-dim);
  padding-left: 5px;
  display: flex; align-items: center;
  overflow: hidden;
}
.tlt__scene span {
  font-size: 9px; color: var(--u2-ink-4);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}

.tlt__track {
  display: grid;
  grid-template-columns: 82px 1fr;
  border-bottom: 1px solid #221c18;
}
.tlt__hd {
  display: flex; align-items: center;
  padding: 0 8px;
  font-family: var(--u2-f-mono);
  font-size: 9.5px;
  color: var(--u2-ink-3);
  border-right: 1px solid var(--u2-line);
  background: var(--u2-surface);
  height: 38px;
  position: sticky; left: 0; z-index: 2;
}
.tlt__lane {
  position: relative;
  height: 38px;
  background: #171310;
  cursor: crosshair;
}
.tlt__empty {
  position: absolute; left: 10px; top: 50%; transform: translateY(-50%);
  font-size: 9.5px; color: var(--u2-ink-4); pointer-events: none;
}

.tlt__clip {
  position: absolute;
  top: 5px; bottom: 5px;
  border-radius: 3px;
  border: 1px solid #4a3c31;
  background: linear-gradient(180deg, #2b231d, #221b16);
  font-size: 9.5px;
  color: var(--u2-ink-2);
  padding: 3px 6px;
  overflow: hidden;
  white-space: nowrap;
  display: flex; align-items: center;
  cursor: pointer;
}
.tlt__clip.is-v { border-color: #3d5a56; background: linear-gradient(180deg, #23322f, #1c2724); }
.tlt__clip.is-a { border-color: #4a3a26; background: linear-gradient(180deg, #2b2418, #221c12); }
.tlt__clip.is-s { border-color: #453a4a; background: linear-gradient(180deg, #271f2b, #1e1822); }
.tlt__clip.is-on { outline: 1px solid var(--u2-primary); outline-offset: -1px; }
.tlt__clip.is-fail { border-color: var(--u2-rose); }

.tlt__play {
  position: absolute;
  top: 22px; bottom: 0;
  width: 1px;
  background: var(--u2-rose);
  pointer-events: none;
  z-index: 3;
}
.tlt__play::before {
  content: "";
  position: absolute;
  top: 0; left: -4px;
  border-left: 4px solid transparent;
  border-right: 4px solid transparent;
  border-top: 5px solid var(--u2-rose);
}

.tlt__foot {
  display: flex; align-items: center; gap: 8px;
  padding: 8px 14px;
  border-top: 1px solid var(--u2-line);
  flex: none;
  background: var(--u2-surface);
}
</style>

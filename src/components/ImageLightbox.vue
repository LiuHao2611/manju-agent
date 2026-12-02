<script setup>
// 通用图片查看弹窗（el-dialog，对齐文生图 T2iPreviewDialog）：
// 右上角 ✕ / 点遮罩 / Esc 关闭；左舞台（滚轮缩放/拖拽/双击复位/左右切换）+ 右信息栏（段名/参数/中英提示词，可复制）。
import { ref, computed, watch } from 'vue'
import { toast } from '../store'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  images: { type: Array, default: () => [] }, // [{ url, label?, meta?: {engine?, model?, width?, height?, prompt?, negative?, zh?} }] 或 [url]
  startIndex: { type: Number, default: 0 },
  title: { type: String, default: '' },
})
const emit = defineEmits(['update:modelValue'])

const open = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v),
})
const norm = computed(() => (props.images || []).map((it) =>
  typeof it === 'string' ? { url: it, label: '', meta: null } : it))
const cur = ref(0)
const scale = ref(1)
const tx = ref(0)
const ty = ref(0)
const dragging = ref(false)
const showZh = ref(true)

const curImg = computed(() => norm.value[cur.value] || null)
const curMeta = computed(() => (curImg.value && curImg.value.meta) || null)

watch(() => props.modelValue, (v) => {
  if (v) {
    cur.value = Math.max(0, Math.min(norm.value.length - 1, props.startIndex || 0))
    reset()
  }
})
watch(() => props.startIndex, (v) => {
  if (open.value && norm.value.length) cur.value = Math.max(0, Math.min(norm.value.length - 1, v || 0))
})
watch(cur, () => reset())

function reset() { scale.value = 1; tx.value = 0; ty.value = 0 }
function prev() { if (norm.value.length > 1) cur.value = (cur.value - 1 + norm.value.length) % norm.value.length }
function next() { if (norm.value.length > 1) cur.value = (cur.value + 1) % norm.value.length }

function onWheel(e) {
  const d = e.deltaY > 0 ? 0.85 : 1.18
  scale.value = Math.max(0.2, Math.min(6, scale.value * d))
}
function onDblClick() {
  if (scale.value > 1.01) reset()
  else scale.value = 2.2
}
let sx = 0, sy = 0, ox = 0, oy = 0
function onDown(e) { dragging.value = true; sx = e.clientX; sy = e.clientY; ox = tx.value; oy = ty.value }
function onMove(e) { if (!dragging.value) return; tx.value = ox + (e.clientX - sx); ty.value = oy + (e.clientY - sy) }
function onUp() { dragging.value = false }

async function copyText(t, label = '内容') {
  if (!t) return
  try { await navigator.clipboard.writeText(t); toast.success(`已复制${label}`) }
  catch { toast.error('复制失败，请手动选择复制') }
}

const dlgTitle = computed(() => {
  const base = props.title || (curImg.value && curImg.value.label) || '图片预览'
  return norm.value.length > 1 ? `${base}（${cur.value + 1}/${norm.value.length}）` : base
})
</script>

<template>
  <el-dialog
    v-model="open"
    width="69%"
    top="3vh"
    align-center
    destroy-on-close
    class="ilb-dlg"
    :title="dlgTitle"
    :close-on-click-modal="true"
    :close-on-press-escape="true"
  >
    <div class="ilb-body" :class="{ 'has-side': !!curMeta }">
      <!-- 左：舞台 -->
      <div class="ilb-main">
        <button v-if="norm.length > 1" class="ilb-nav prev" title="上一张 (←)" @click="prev">❮</button>
        <button v-if="norm.length > 1" class="ilb-nav next" title="下一张 (→)" @click="next">❯</button>

        <div
          class="ilb-stage"
          @wheel.prevent="onWheel"
          @dblclick="onDblClick"
          @mousedown="onDown"
          @mousemove="onMove"
          @mouseup="onUp"
          @mouseleave="onUp"
        >
          <img
            v-if="curImg && curImg.url"
            :src="curImg.url"
            class="ilb-img"
            :class="{ dragging }"
            :style="{ transform: `translate(${tx}px, ${ty}px) scale(${scale})` }"
            draggable="false"
            alt="预览"
          />
          <div class="ilb-hint">滚轮缩放 · 拖拽平移 · 双击复位</div>
        </div>

        <!-- 底部缩略图条 -->
        <div v-if="norm.length > 1" class="ilb-thumbs">
          <img
            v-for="(it, i) in norm"
            :key="i"
            :src="it.url"
            :class="{ active: i === cur }"
            :title="it.label || ''"
            @click="cur = i"
          />
        </div>
      </div>

      <!-- 右：信息栏（对齐文生图 T2iPreviewDialog） -->
      <aside v-if="curMeta" class="ilb-side">
        <div class="ilb-side-head">
          <div class="ilb-side-label">{{ curImg.label || '参考图' }}</div>
          <div class="ilb-side-acts">
            <button v-if="curMeta.prompt" class="ilb-act" @click="copyText(curMeta.prompt, '正向提示词')">复制提示词</button>
            <button v-if="curMeta.negative" class="ilb-act" @click="copyText(curMeta.negative, '负向提示词')">复制负面</button>
          </div>
        </div>

        <!-- 参数 chips -->
        <div class="ilb-chips">
          <span v-if="curMeta.engine" class="chip"><b>引擎</b>{{ curMeta.engine }}</span>
          <span v-if="curMeta.model" class="chip"><b>模型</b>{{ curMeta.model }}</span>
          <span v-if="curMeta.width && curMeta.height" class="chip"><b>尺寸</b>{{ curMeta.width }}×{{ curMeta.height }}</span>
        </div>

        <div class="ilb-scroll">
          <!-- 中文原材料 -->
          <section v-if="curMeta.zh" class="ilb-block">
            <div class="ilb-bt" @click="showZh = !showZh">中文原材料
              <span class="ilb-fold">{{ showZh ? '收起 ▲' : '展开 ▼' }}</span>
            </div>
            <div v-show="showZh" class="ilb-txt pre">{{ curMeta.zh }}</div>
          </section>
          <!-- 正向提示词 -->
          <section v-if="curMeta.prompt" class="ilb-block">
            <div class="ilb-bt">正向提示词
              <button class="ilb-mini" @click="copyText(curMeta.prompt, '正向提示词')">复制</button>
            </div>
            <div class="ilb-txt pre">{{ curMeta.prompt }}</div>
          </section>
          <!-- 负向提示词 -->
          <section v-if="curMeta.negative" class="ilb-block">
            <div class="ilb-bt">负向提示词
              <button class="ilb-mini" @click="copyText(curMeta.negative, '负向提示词')">复制</button>
            </div>
            <div class="ilb-txt pre">{{ curMeta.negative }}</div>
          </section>
        </div>
      </aside>
    </div>
  </el-dialog>
</template>

<style scoped>
.ilb-dlg :deep(.el-dialog) {
  max-width: 1500px;
  background: #14141c;
  border: 1px solid rgba(255, 255, 255, .09);
  border-radius: 16px;
  overflow: hidden;
  box-shadow: 0 24px 80px rgba(0, 0, 0, .5);
}
.ilb-dlg :deep(.el-dialog__header) {
  padding: 10px 16px;
  margin: 0;
  border-bottom: 1px solid rgba(255, 255, 255, .07);
  background: rgba(255, 255, 255, .02);
}
.ilb-dlg :deep(.el-dialog__title) { font-size: 13px; font-weight: 700; color: var(--txt); }
.ilb-dlg :deep(.el-dialog__close) { color: var(--sub); font-size: 16px; }
.ilb-dlg :deep(.el-dialog__body) { padding: 0; }

.ilb-body { position: relative; height: 74vh; display: flex; }
.ilb-main { flex: 1; min-width: 0; display: flex; flex-direction: column; position: relative; }
.ilb-stage {
  position: relative; flex: 1; min-height: 0;
  display: flex; align-items: center; justify-content: center;
  background: radial-gradient(120% 120% at 50% 0%, #1a1a24 0%, #0c0c12 70%);
  overflow: hidden; cursor: grab; touch-action: none;
}
.ilb-stage:active { cursor: grabbing; }
.ilb-img {
  max-width: 94%; max-height: 94%;
  object-fit: contain;
  border-radius: 6px;
  box-shadow: 0 18px 80px rgba(0, 0, 0, .65);
  transition: transform .08s linear;
  will-change: transform;
  -webkit-user-drag: none;
}
.ilb-img.dragging { transition: none; }
.ilb-hint {
  position: absolute; bottom: 12px; left: 50%; transform: translateX(-50%);
  font-size: 11px; color: rgba(255, 255, 255, .55);
  background: rgba(0, 0, 0, .35); padding: 3px 10px; border-radius: 999px;
  pointer-events: none; white-space: nowrap;
}
.ilb-nav {
  position: absolute; top: 50%; transform: translateY(-50%);
  width: 42px; height: 66px; border-radius: 12px;
  border: 1px solid rgba(255, 255, 255, .14); background: rgba(15, 15, 22, .55);
  color: #fff; font-size: 20px; cursor: pointer; backdrop-filter: blur(6px);
  transition: .15s; z-index: 2;
}
.ilb-nav:hover { background: var(--pur); border-color: var(--pur); }
.ilb-nav.prev { left: 14px; }
.ilb-nav.next { right: 14px; }
.ilb-thumbs {
  display: flex; gap: 7px; justify-content: center;
  padding: 10px 16px; background: rgba(0, 0, 0, .35);
  overflow-x: auto;
}
.ilb-thumbs img {
  width: 54px; height: 54px; object-fit: cover;
  border-radius: 8px; border: 2px solid transparent;
  opacity: .55; cursor: pointer; transition: .15s; flex-shrink: 0;
}
.ilb-thumbs img:hover { opacity: 1; }
.ilb-thumbs img.active { border-color: var(--pur); opacity: 1; }

/* 右栏 */
.ilb-side {
  width: 300px; flex-shrink: 0;
  border-left: 1px solid rgba(255, 255, 255, .07);
  background: #101018; display: flex; flex-direction: column;
}
.ilb-side-head {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  padding: 12px 14px; border-bottom: 1px solid rgba(255, 255, 255, .06);
}
.ilb-side-label { font-size: 13px; font-weight: 700; color: var(--txt); }
.ilb-side-acts { display: flex; gap: 6px; }
.ilb-act {
  font-size: 11px; padding: 4px 10px; border-radius: 999px;
  border: 1px solid rgba(255, 255, 255, .12); background: rgba(255, 255, 255, .05);
  color: var(--sub); cursor: pointer; transition: .15s;
}
.ilb-act:hover { border-color: var(--pur); color: var(--txt); }
.ilb-chips { display: flex; flex-wrap: wrap; gap: 6px; padding: 10px 14px; border-bottom: 1px solid rgba(255, 255, 255, .06); }
.ilb-chips .chip {
  font-size: 11px; color: var(--sub); background: rgba(255, 255, 255, .05);
  padding: 3px 8px; border-radius: 6px;
}
.ilb-chips .chip b { color: var(--txt); margin-right: 5px; font-weight: 700; }
.ilb-scroll { flex: 1; overflow-y: auto; padding: 8px 14px 14px; }
.ilb-block { margin-top: 10px; }
.ilb-bt {
  font-size: 12px; font-weight: 700; color: var(--txt);
  display: flex; align-items: center; justify-content: space-between;
  margin-bottom: 6px; cursor: pointer;
}
.ilb-fold { font-size: 11px; color: var(--sub); font-weight: 400; }
.ilb-mini {
  font-size: 11px; border: none; background: none; color: var(--pur);
  cursor: pointer; padding: 0;
}
.ilb-txt.pre {
  font-size: 12px; line-height: 1.6; color: var(--sub);
  white-space: pre-wrap; word-break: break-word;
  background: rgba(255, 255, 255, .03); border-radius: 8px; padding: 8px 10px;
  max-height: 220px; overflow-y: auto; user-select: text;
}
</style>

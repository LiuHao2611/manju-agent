<script setup>
// 文生图 / 图生图 提示词输入框优化组件
// 取长补短自 sd-webui-prompt-all-in-one（自动高度 + 语法高亮 + 超强补全）、NovelAI（token 着色 + 计数）、Fooocus（极简自动高度）
// 特性：自动高度(auto-grow) / 语法高亮(逗号 token 分类着色 + 权重括号高亮) / 自动补全下拉(内置词库 + IME 不打扰)
//       / 词数·字数·token 估算 / 选中文字一键加权重 / 清空 / Ctrl(⌘)+Enter 提交 / 完整 v-model 兼容
//
// 2026-09-19 重构（修复长英文提示词“光标乱跑”/“没适配英文”）：
//   根因 = textarea 内部滚动条出现时吃掉 ~8px 宽度，而绝对定位的语法高亮镜像层（.pt-mirror）宽度不变，
//          高亮文字与实际输入文字逐行错位 → 点击/编辑时光标落点与所见文字不一致（长英文换行多时尤其明显）。
//   修复 = 滚动条移出对齐对：.pt-input > .pt-scroll(overflow-y:auto + scrollbar-gutter:stable) > .pt-pad(padding)
//          textarea 与 mirror 都位于滚动容器内容盒内（天然同宽同高），任何时刻严格对齐；
//          同时移除旧 autoGrow 的「height:auto 重测高」写法（该写法会把已滚动文本在每次输入时跳回顶部）。
//          光标跟随：caret 越出可视区时手动滚动 .pt-scroll（浏览器原生滚动兜底，两者互不冲突）。
import { ref, computed, watch, nextTick, onMounted } from 'vue'
import { LEXICON, CAT_COLOR } from './promptLexicon.js'
import PromptZoomDialog from './PromptZoomDialog.vue'

const props = defineProps({
  modelValue: { type: String, default: '' },
  placeholder: { type: String, default: '' },
  minRows: { type: Number, default: 3 },
  maxRows: { type: Number, default: 14 },
  showCounter: { type: Boolean, default: true },
  // 反向提示词等较小框：限制更低的最大行 + 弱化高亮
  compact: { type: Boolean, default: false },
  // 外部可注入额外补全词：[{ en, zh, cat }]
  extraSuggestions: { type: Array, default: () => [] },
})
const emit = defineEmits(['update:modelValue', 'submit'])

const LINE_H = 22
const PAD_Y = 20 // 上下内边距合计（与 CSS .pt-pad padding 一致）

const taRef = ref(null)
const scrollRef = ref(null)
const mirrorRef = ref(null)
const value = computed({
  get: () => props.modelValue || '',
  set: (v) => emit('update:modelValue', v ?? ''),
})

// 自动高度：textarea 是表单控件，height:auto 不会随内容长高（固有高度约 2 行），
// 必须显式按 scrollHeight 设高。滚动已由外层 .pt-scroll 承担，此处只改盒子高度、
// 不碰任何滚动位置 → 不会再有旧版「输入时跳回顶部」的副作用。
function autoGrow() {
  const el = taRef.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = el.scrollHeight + 'px'
}

// 光标跟随：textarea 不再内部滚动，由 .pt-scroll 承载；caret 越出可视区时把光标行滚回视野。
// 定位方式：textarea 的 value 不体现在子文本节点上（表单控件），无法用 Range 直接量光标；
// 改用布局与 textarea 完全一致的镜像层（.pt-mirror）按字符偏移定位光标行。
function ensureCaretVisible() {
  const el = taRef.value
  const sc = scrollRef.value
  const mirror = mirrorRef.value
  if (!el || !sc || !mirror) return
  const pos = el.selectionStart ?? el.value.length
  let top = 0
  let bottom = 0
  try {
    const walker = document.createTreeWalker(mirror, NodeFilter.SHOW_TEXT)
    let acc = 0
    let node = null
    while ((node = walker.nextNode())) {
      const len = node.nodeValue.length
      if (acc + len >= pos) {
        const r = document.createRange()
        r.setStart(node, Math.min(pos - acc, len))
        r.collapse(true)
        const rc = r.getBoundingClientRect()
        const scR = sc.getBoundingClientRect()
        top = rc.top - scR.top + sc.scrollTop
        bottom = rc.bottom - scR.top + sc.scrollTop
        break
      }
      acc += len
    }
  } catch (e) { return }
  if (top === 0 && bottom === 0) return
  const st = sc.scrollTop
  const ch = sc.clientHeight
  if (bottom > st + ch - 6) sc.scrollTop = bottom - ch + 18
  else if (top < st + 6) sc.scrollTop = Math.max(0, top - 18)
}

// —— 语法高亮 ——
const catMap = {}
LEXICON.concat(props.extraSuggestions || []).forEach((it) => {
  if (it && it.en) catMap[it.en.toLowerCase()] = it.cat
})
function catOf(word) {
  if (!word) return null
  return catMap[word.toLowerCase()] || null
}
function escapeHtml(s) {
  return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
}
function colorToken(raw) {
  // 权重包裹检测：(word) / [word] / (word:1.2)
  const m = raw.match(/^(\s*)([\(\[]+)(.*?)([\]\)]+)(:\d+(?:\.\d+)?)?(\s*)$/)
  if (m) {
    const inner = m[3]
    const weight = m[5] || ''
    const cat = catOf(inner.trim())
    const innerCls = cat ? `tk tk-${cat}` : 'tk'
    return (
      escapeHtml(m[1]) +
      '<span class="tk-wrap">' + escapeHtml(m[2]) + '</span>' +
      '<span class="' + innerCls + '">' + escapeHtml(inner) + '</span>' +
      '<span class="tk-wrap">' + escapeHtml(m[4] + weight) + '</span>' +
      escapeHtml(m[6])
    )
  }
  const cat = catOf(raw.trim())
  return cat ? '<span class="tk tk-' + cat + '">' + escapeHtml(raw) + '</span>' : '<span class="tk">' + escapeHtml(raw) + '</span>'
}
const highlighted = computed(() => {
  const text = value.value
  if (!text) return ''
  const tokens = text.split(',')
  let html = ''
  for (let i = 0; i < tokens.length; i++) {
    if (i > 0) html += '<span class="tk-sep">,</span>'
    html += colorToken(tokens[i])
  }
  return html + '\n' // 末行补换行，保证最后一行高度与 textarea 一致
})

// —— 自动补全 ——
const isComposing = ref(false)
const suggestOpen = ref(false)
const suggestItems = ref([])
const activeIdx = ref(0)
const suggestRange = ref(null) // { start, end } 当前 token 在全文中的区间
const zoomOpen = ref(false) // 放大编辑 + 在线翻译弹窗

function allSuggestions() {
  return LEXICON.concat(props.extraSuggestions || [])
}
function updateSuggest() {
  const el = taRef.value
  if (!el || isComposing.value) { suggestOpen.value = false; return }
  const pos = el.selectionStart ?? value.value.length
  const before = value.value.slice(0, pos)
  // 当前正在输入的 token：光标前最近一个分隔符(, ( [ 空格) 之后到光标
  let s = before.length - 1
  while (s >= 0 && !/[,([\s]/.test(before[s])) s--
  const token = before.slice(s + 1)
  if (!token || token.length < 1) { suggestOpen.value = false; return }
  const q = token.toLowerCase()
  const matched = allSuggestions()
    .filter((it) => it.en.toLowerCase().startsWith(q) || it.en.toLowerCase().includes(q) || (it.zh && it.zh.includes(token)))
    .slice(0, 8)
  if (!matched.length) { suggestOpen.value = false; return }
  suggestItems.value = matched
  activeIdx.value = 0
  suggestRange.value = { start: s + 1, end: pos }
  suggestOpen.value = true
}
function applySuggest(it) {
  const el = taRef.value
  if (!el || !suggestRange.value) return
  const { start, end } = suggestRange.value
  const insert = it.en
  const nv = value.value.slice(0, start) + insert + value.value.slice(end)
  value.value = nv
  suggestOpen.value = false
  nextTick(() => {
    const caret = start + insert.length
    el.focus()
    el.setSelectionRange(caret, caret)
    ensureCaretVisible()
  })
}

// —— 工具：清空（常驻页仅此一个按钮；翻译/加权重/放大全部收进 PromptZoomDialog） ——
function clearAll() {
  value.value = ''
  nextTick(() => taRef.value && taRef.value.focus())
}

// —— 计数 ——
const charCount = computed(() => value.value.length)
const tagCount = computed(() => (value.value ? value.value.split(',').filter((t) => t.trim()).length : 0))
const tokenCount = computed(() => {
  const en = (value.value.match(/[a-zA-Z0-9]+/g) || []).length
  const cn = (value.value.match(/[一-龥]/g) || []).length
  return Math.max(1, Math.round(en * 0.75 + cn * 0.6))
})

// —— 事件 ——
function onInput() {
  autoGrow()
  updateSuggest()
}
// 外部/modelValue 变化（含程序化写入：补全、加权重、清空）后同步高度
watch(
  () => props.modelValue,
  () => nextTick(autoGrow),
  { immediate: true }
)
// 刷新页面时提示词从本地同步恢复（初始即有长文本、无变化事件），
// 而 immediate 回调执行时 taRef 尚未挂载、autoGrow 直接退出 ——
// 故挂载后再量一次高度，保证恢复的长文本直接呈撑开状态（而非默认 3 行）。
onMounted(() => nextTick(autoGrow))
function onKeydown(e) {
  if (suggestOpen.value && suggestItems.value.length) {
    if (e.key === 'ArrowDown') { e.preventDefault(); activeIdx.value = (activeIdx.value + 1) % suggestItems.value.length; return }
    if (e.key === 'ArrowUp') { e.preventDefault(); activeIdx.value = (activeIdx.value - 1 + suggestItems.value.length) % suggestItems.value.length; return }
    if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); applySuggest(suggestItems.value[activeIdx.value]); return }
    if (e.key === 'Escape') { suggestOpen.value = false; return }
  }
  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
    e.preventDefault()
    emit('submit')
  }
}
</script>

<template>
  <div class="prompt-box" :class="{ compact, 'has-suggest': suggestOpen }">
    <div class="pt-input">
      <div ref="scrollRef" class="pt-scroll" :style="{ maxHeight: (maxRows * LINE_H + PAD_Y) + 'px' }">
        <div class="pt-pad">
          <div ref="mirrorRef" class="pt-mirror" v-html="highlighted"></div>
          <textarea
            ref="taRef"
            class="pt-area"
            v-model="value"
            :placeholder="placeholder"
            :style="{ minHeight: (minRows * LINE_H) + 'px' }"
            spellcheck="false"
            @input="onInput"
            @keydown="onKeydown"
            @keyup="ensureCaretVisible"
            @click="ensureCaretVisible"
            @compositionstart="isComposing = true"
            @compositionend="isComposing = false; nextTick(updateSuggest)"
          ></textarea>
        </div>
      </div>
      <!-- 放大图标：悬浮在文本框右下角，打开放大编辑 + 在线翻译弹窗 -->
      <button type="button" class="pt-zoom-fab" title="放大编辑 + 在线翻译" @click="zoomOpen = true">
        <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <circle cx="11" cy="11" r="7"></circle>
          <line x1="21" y1="21" x2="16.65" y2="16.65"></line>
        </svg>
      </button>
    </div>

    <div class="pt-bar">
      <div class="pt-tools">
        <button type="button" class="pt-tool" title="清空提示词" @click="clearAll">清空</button>
      </div>
      <div class="pt-count" v-if="showCounter">
        <span>{{ tagCount }} 词</span>
        <i class="dot">·</i>
        <span>{{ charCount }} 字</span>
        <i class="dot">·</i>
        <span>≈{{ tokenCount }} token</span>
      </div>
    </div>

    <div class="pt-suggest" v-if="suggestOpen">
      <div
        v-for="(it, i) in suggestItems"
        :key="it.en"
        class="pt-sg"
        :class="{ active: i === activeIdx }"
        @mousedown.prevent="applySuggest(it)"
        @mouseenter="activeIdx = i"
      >
        <span class="pt-sg-en" :style="{ color: CAT_COLOR[it.cat] || 'inherit' }">{{ it.en }}</span>
        <span class="pt-sg-zh" v-if="it.zh">{{ it.zh }}</span>
      </div>
    </div>

    <PromptZoomDialog
      v-model:visible="zoomOpen"
      :model-value="value"
      @update:model-value="(v) => (value = v)"
      :placeholder="placeholder"
      title="提示词 · 放大编辑 · 在线翻译"
    />
  </div>
</template>

<style scoped>
.prompt-box {
  position: relative;
  width: 100%;
}
.pt-input {
  position: relative;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.12));
  border-radius: 10px;
  background: var(--field, rgba(255, 255, 255, 0.04));
  overflow: hidden;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}
.prompt-box:focus-within .pt-input {
  border-color: var(--pur, #8b7ed8);
  box-shadow: 0 0 0 3px rgba(139, 126, 216, 0.18);
}
/* 滚动容器：滚动条在此层承载（移出对齐对），textareas 与 mirror 始终同宽 */
.pt-scroll {
  overflow-y: auto;
  overflow-x: hidden;
  scrollbar-gutter: stable;
}
/* 内边距承载层：mirror 的 inset 与此 padding 保持一致，正好覆盖 textarea 内容盒 */
.pt-pad {
  position: relative;
  padding: 10px 12px;
}
/* textarea 与 mirror 必须完全对齐：同字体、同行高、同断词、同盒模型 */
.pt-area,
.pt-mirror {
  margin: 0;
  padding: 0;
  border: 0;
  box-sizing: border-box;
  font-family: inherit;
  font-size: 14px;
  line-height: 22px;
  letter-spacing: normal;
  white-space: pre-wrap;
  word-break: break-word;
  overflow-wrap: break-word;
}
.pt-mirror {
  position: absolute;
  /* 仅用 inset 定位，绝不设 width:100% —— 否则 left/right 与 width 冲突，
     浏览器忽略 right，mirror 会比真实 textarea 宽约 12px，
     导致可见彩色文字右移、右侧文字点不到/选不中 */
  inset: 10px 12px;
  color: var(--txt, #e6e6e6);
  pointer-events: none;
  overflow: hidden;
  z-index: 1;
}
.pt-area {
  position: relative;
  display: block;
  width: 100%;
  color: transparent;
  background: transparent;
  caret-color: var(--txt, #e6e6e6);
  resize: none;
  overflow: hidden;
  outline: none;
  z-index: 2;
}
.pt-area::placeholder {
  color: var(--sub, #8a8a9a);
}
/* 放大图标：悬浮文本框右下角，避开滚动条 gutter（12px padding + 8px gutter） */
.pt-zoom-fab {
  position: absolute;
  right: 20px;
  bottom: 10px;
  z-index: 3;
  width: 22px;
  height: 22px;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 0;
  border-radius: 6px;
  background: rgba(255, 255, 255, 0.06);
  color: var(--sub, #9aa0aa);
  cursor: pointer;
  opacity: 0.7;
  transition: all 0.15s ease;
}
.pt-zoom-fab:hover {
  opacity: 1;
  color: var(--txt, #e6e6e6);
  background: rgba(139, 126, 216, 0.25);
}
/* —— 语法高亮配色（GitHub Dark 风格） —— */
.pt-mirror :deep(.tk) { color: var(--sub, #9aa0aa); }
.pt-mirror :deep(.tk-quality) { color: #7ee787; }
.pt-mirror :deep(.tk-style) { color: #d2a8ff; }
.pt-mirror :deep(.tk-light) { color: #ffd866; }
.pt-mirror :deep(.tk-color) { color: #79c0ff; }
.pt-mirror :deep(.tk-camera) { color: #ff9b72; }
.pt-mirror :deep(.tk-artist) { color: #ff7b9c; }
.pt-mirror :deep(.tk-comp) { color: #56d4dd; }
.pt-mirror :deep(.tk-mood) { color: #a5d6ff; }
.pt-mirror :deep(.tk-neg) { color: #ff7b72; }
.pt-mirror :deep(.tk-wrap) { color: #8b949e; }
.pt-mirror :deep(.tk-sep) { color: #6e7681; }

.pt-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 6px;
  min-height: 20px;
}
.pt-tools {
  display: flex;
  gap: 6px;
}
.pt-tool {
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: rgba(255, 255, 255, 0.04);
  color: var(--sub, #9aa0aa);
  font-size: 12px;
  padding: 3px 10px;
  border-radius: 7px;
  cursor: pointer;
  transition: all 0.15s ease;
}
.pt-tool:hover:not(:disabled) {
  color: var(--txt, #e6e6e6);
  border-color: rgba(255, 255, 255, 0.25);
  background: rgba(255, 255, 255, 0.08);
}
.pt-tool:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.pt-count {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  color: var(--sub, #8a8a9a);
  white-space: nowrap;
}
.pt-count .dot {
  opacity: 0.5;
  font-style: normal;
}
/* —— 自动补全下拉 —— */
.pt-suggest {
  position: absolute;
  left: 0;
  right: 0;
  top: 100%;
  margin-top: 4px;
  z-index: 50;
  background: var(--panel, #1e1e28);
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 10px;
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.45);
  overflow: hidden;
  max-height: 240px;
  overflow-y: auto;
}
.pt-sg {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 12px;
  cursor: pointer;
  font-size: 13px;
}
.pt-sg.active,
.pt-sg:hover {
  background: rgba(139, 126, 216, 0.16);
}
.pt-sg-en {
  font-weight: 600;
  color: var(--txt, #e6e6e6);
}
.pt-sg-zh {
  color: var(--sub, #8a8a9a);
  font-size: 12px;
}
</style>

<script setup>
// 提示词放大编辑 + 多引擎在线翻译弹窗（DeepL 式左右对照）
// - 左栏：原文/编辑区（放大编辑本体，加权重/快捷词组作用于此，完成时写回原框）
// - 右栏：译文区（可编辑微调，「采用译文」确认后替换左栏，可一键撤销）
// - 中间：翻译→（左→右）、←采用译文（右→左，用户确认后替换原文）、翻译并采用一键流
// - 翻译引擎徽标：后端多引擎降级链（ollama→argos→词库→mymemory）如实展示引擎/耗时/缓存
// - 翻译失败/超长时右栏显示提示，左栏原文绝不被错误串污染
// 2026-09-21 人性化重做：译文可微调、翻译并采用、复制译文、撤销采用、快捷词组（质量/光影/负面）
import { ref, watch, computed, nextTick } from 'vue'
import { post } from '../../../api.js'

const props = defineProps({
  visible: { type: Boolean, default: false },
  modelValue: { type: String, default: '' },
  placeholder: { type: String, default: '' },
  title: { type: String, default: '提示词 · 放大编辑 · 在线翻译' },
})
const emit = defineEmits(['update:visible', 'update:modelValue'])

const local = ref(props.modelValue || '')   // 左栏：原文/编辑区
const result = ref('')                       // 右栏：译文（可微调）
const translating = ref(false)
const msg = ref('')
const msgOk = ref(false)
const taRef = ref(null)
const canWrap = ref(false)
const engineLabel = ref('')                  // 翻译引擎徽标（如「本地AI · 2.4s · 缓存」）
const prevLocal = ref('')                    // 采用译文前的原文（撤销用）

// 打开时从来源框取最新文本，译文区清空，聚焦左栏
watch(
  () => props.visible,
  (v) => {
    if (v) {
      local.value = props.modelValue || ''
      result.value = ''
      msg.value = ''
      msgOk.value = false
      engineLabel.value = ''
      prevLocal.value = ''
      canWrap.value = false
      nextTick(() => taRef.value && taRef.value.focus())
      document.addEventListener('keydown', onKey)
      document.addEventListener('selectionchange', onDocSel)
      document.body.style.overflow = 'hidden'
    } else {
      document.removeEventListener('keydown', onKey)
      document.removeEventListener('selectionchange', onDocSel)
      document.body.style.overflow = ''
    }
  }
)
// 来源框被外部改动时同步进来（相等时跳过，避免回环）
watch(
  () => props.modelValue,
  (v) => {
    if (props.visible && v !== local.value) local.value = v || ''
  }
)
// 左栏编辑实时同步回来源框（完成时写回）
watch(local, (v) => {
  if (props.visible) emit('update:modelValue', v)
})

function onKey(e) {
  if (e.key === 'Escape') close()
}
function close() {
  emit('update:visible', false)
}

// —— 加权重（作用于左栏编辑区选中文字）——
function onSel() {
  const el = taRef.value
  canWrap.value = !!(el && el.selectionStart !== el.selectionEnd)
}
function onDocSel() {
  if (!props.visible) return
  onSel()
}
function wrapWeight() {
  const el = taRef.value
  if (!el) return
  const s = el.selectionStart
  const e = el.selectionEnd
  if (s === e) return
  const sel = local.value.slice(s, e)
  if (sel.startsWith('(') && sel.endsWith(')')) { onSel(); return }
  local.value = local.value.slice(0, s) + '(' + sel + ':1.1)' + local.value.slice(e)
  nextTick(() => {
    el.focus()
    el.setSelectionRange(s, s + sel.length + 5)
    onSel()
  })
}

// —— 快捷词组：在光标处（或末尾）插入常用 tag 组 ——
const PRESETS = [
  {
    label: '质量词', items: 'masterpiece, best quality, ultra-detailed, intricate details, sharp focus, 8k',
    tip: '通用质量增强词（追加到正向提示词）',
  },
  {
    label: '光影镜头', items: 'cinematic lighting, volumetric lighting, depth of field, golden hour, rim light',
    tip: '常用光影与镜头词汇',
  },
  {
    label: '负面常用', items: 'lowres, bad anatomy, bad hands, deformed, mutated, watermark, text, jpeg artifacts',
    tip: '通用反向提示词（建议插入到负向框）',
  },
]
function insertPreset(p) {
  const el = taRef.value
  const cur = local.value
  let pos = cur.length
  if (el && document.activeElement === el) pos = el.selectionEnd ?? cur.length
  const prefix = cur.trim() && pos >= cur.trimEnd().length ? (cur.endsWith(',') || cur.endsWith('，') ? ' ' : ', ') : (cur ? ' ' : '')
  local.value = cur.slice(0, pos) + prefix + p.items + cur.slice(pos)
  msg.value = '已插入「' + p.label + '」，可继续编辑或翻译'
  msgOk.value = true
  nextTick(() => {
    if (el) {
      el.focus()
      const caret = pos + prefix.length + p.items.length
      el.setSelectionRange(caret, caret)
    }
  })
}

// —— 在线翻译：左栏原文 → 右栏译文（不替换原文，采用需确认）——
const hasCjk = computed(() => /[\u4e00-\u9fff]/.test(local.value))
const translateLabel = computed(() => (hasCjk.value ? '中 → 英 →' : '英 → 中 →'))
const canTranslate = computed(() => local.value.trim().length > 0)

const ENGINE_NAMES = { ollama: '本地AI', argos: 'Argos离线', dict: '内置词库', mymemory: '网络翻译', none: '不可用' }

async function doTranslate() {
  const text = local.value
  if (!text.trim() || translating.value) return
  translating.value = true
  msg.value = ''
  msgOk.value = false
  engineLabel.value = ''
  try {
    const target = hasCjk.value ? 'en' : 'zh'
    const r = await post('/translate', { text, target })
    const out = (r && r.translated) || ''
    const eng = (r && r.engine) || 'none'
    if (!out || out === text) {
      result.value = ''
      const errs = (r && r.errors) || []
      msg.value = (text.length > 2000 ? '文本过长，翻译服务未返回结果（原文保留在左栏）'
        : '翻译未返回结果（原文保留在左栏）') + (errs.length ? '：' + errs[0] : '')
    } else {
      result.value = out
      const engTxt = ENGINE_NAMES[eng] || eng
      const t = r && r.took_ms ? (r.took_ms / 1000).toFixed(1) + 's' : ''
      engineLabel.value = engTxt + (t ? ' · ' + t : '') + (r && r.cached ? ' · 缓存' : '')
      if (eng === 'none') {
        msg.value = '全部翻译引擎不可用，原文保留在左栏'
      } else {
        msg.value = '译文已出现在右栏（' + engTxt + '），可微调后点「← 采用译文」'
        msgOk.value = true
      }
    }
  } catch (e) {
    result.value = ''
    msg.value = '翻译失败：' + (e.message || e) + '（原文保留在左栏）'
  } finally {
    translating.value = false
  }
}

// —— 翻译并采用：一键流（失败时原文保留，绝不污染）——
async function translateAdopt() {
  const before = local.value
  await doTranslate()
  if (result.value && msgOk.value) {
    prevLocal.value = before
    local.value = result.value
    msg.value = '已采用译文，可继续微调（可撤销）'
    msgOk.value = true
  }
}

// 右栏译文 → 左栏（用户确认替换，可撤销）
function adoptTranslation() {
  if (!result.value) return
  prevLocal.value = local.value
  local.value = result.value
  msg.value = '已采用译文，左栏可继续微调'
  msgOk.value = true
  nextTick(() => {
    if (taRef.value) {
      taRef.value.focus()
      const len = local.value.length
      taRef.value.setSelectionRange(len, len)
    }
  })
}

// 撤销采用：恢复采用前的原文
function undoAdopt() {
  if (!prevLocal.value) return
  local.value = prevLocal.value
  prevLocal.value = ''
  msg.value = '已撤销采用，恢复原文'
  msgOk.value = true
}

// 复制译文到剪贴板
async function copyResult() {
  if (!result.value) return
  try {
    await navigator.clipboard.writeText(result.value)
    msg.value = '译文已复制到剪贴板'
    msgOk.value = true
  } catch (e) {
    msg.value = '复制失败：' + (e.message || e)
    msgOk.value = false
  }
}

// 清空（弹窗内）：原文 + 译文一起清空，左栏清空会通过 watch 同步回来源框
function clearAll() {
  if (!local.value && !result.value) return
  local.value = ''
  result.value = ''
  prevLocal.value = ''
  msg.value = '已清空原文与译文'
  msgOk.value = true
  nextTick(() => {
    if (taRef.value) {
      taRef.value.focus()
      const len = local.value.length
      taRef.value.setSelectionRange(len, len)
    }
  })
}
</script>

<template>
  <Teleport to="body">
    <div v-if="visible" class="pz-mask" @click.self="close">
      <div class="pz-box" role="dialog" aria-modal="true">
        <header class="pz-head">
          <span class="pz-title">{{ title }}</span>
          <span class="pz-engine" v-if="engineLabel">{{ engineLabel }}</span>
          <button type="button" class="pz-close" title="关闭（Esc）" @click="close">✕</button>
        </header>

        <div class="pz-body">
          <!-- 左栏：原文 / 编辑 -->
          <div class="pz-col">
            <div class="pz-col-head">原文 · 编辑（完成时写回这里）</div>
            <div class="pz-presets" title="一键插入常用词组">
              <button
                v-for="p in PRESETS"
                :key="p.label"
                type="button"
                class="pz-chip"
                :title="p.tip"
                @click="insertPreset(p)"
              >+ {{ p.label }}</button>
            </div>
            <textarea
              ref="taRef"
              v-model="local"
              class="pz-area"
              :placeholder="placeholder"
              spellcheck="false"
              @select="onSel"
              @mouseup="onSel"
              @keyup="onSel"
            ></textarea>
          </div>

          <!-- 中间：翻译箭头 + 采用 -->
          <div class="pz-mid">
            <button
              type="button"
              class="pz-arrow"
              :disabled="!canTranslate || translating"
              title="把左栏原文翻译成右栏译文"
              @click="doTranslate"
            >{{ translating ? '…' : translateLabel }}</button>
            <button
              type="button"
              class="pz-arrow quick"
              :disabled="!canTranslate || translating"
              title="翻译成功后自动替换左栏（可撤销）"
              @click="translateAdopt"
            >⚡翻译并采用</button>
            <button
              type="button"
              class="pz-arrow back"
              :disabled="!result"
              title="把右栏译文复制到左栏（替换原文，可撤销）"
              @click="adoptTranslation"
            >← 采用译文</button>
            <button
              type="button"
              class="pz-arrow back"
              :disabled="!prevLocal"
              title="恢复采用译文前的原文"
              @click="undoAdopt"
            >↶ 撤销采用</button>
          </div>

          <!-- 右栏：译文（可微调） -->
          <div class="pz-col">
            <div class="pz-col-head">
              译文（可微调，采用前不会改动原文）
              <button type="button" class="pz-copy" :disabled="!result" title="复制译文" @click="copyResult">复制</button>
            </div>
            <textarea
              v-model="result"
              class="pz-area result"
              spellcheck="false"
              placeholder="点左边「翻译」看结果，原文不会被改动"
            ></textarea>
          </div>
        </div>

        <footer class="pz-foot">
          <span class="pz-msg" :class="{ ok: msgOk }" v-if="msg">{{ msg }}</span>
          <span class="pz-count">左 {{ local.length }} 字 · 右 {{ result.length }} 字</span>
          <div class="pz-acts">
            <button
              type="button"
              class="pz-btn"
              :disabled="!local && !result"
              title="清空原文与译文"
              @click="clearAll"
            >清空</button>
            <button
              type="button"
              class="pz-btn"
              :disabled="!canWrap"
              title="给左栏选中的文字加权重 (word:1.1)"
              @click="wrapWeight"
            >加权重</button>
            <button type="button" class="pz-btn primary" @click="close">完成</button>
          </div>
        </footer>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.pz-mask {
  position: fixed;
  inset: 0;
  z-index: 3000;
  background: rgba(0, 0, 0, 0.55);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 3vh 2vw;
}
.pz-box {
  width: 100%;
  max-width: 1200px;
  height: 92vh;
  display: flex;
  flex-direction: column;
  background: var(--panel, #1c1c26);
  border: 1px solid var(--border, rgba(255, 255, 255, 0.12));
  border-radius: 14px;
  box-shadow: 0 24px 64px rgba(0, 0, 0, 0.5);
  overflow: hidden;
}
.pz-head {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 18px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.08));
  flex: none;
}
.pz-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--txt, #e8e8ef);
  flex: 1;
  min-width: 0;
}
.pz-engine {
  font-size: 12px;
  color: var(--pur, #8b7ed8);
  background: color-mix(in srgb, var(--pur, #8b7ed8) 12%, transparent);
  border: 1px solid color-mix(in srgb, var(--pur, #8b7ed8) 30%, transparent);
  padding: 2px 10px;
  border-radius: 999px;
  white-space: nowrap;
}
.pz-close {
  border: 0;
  background: transparent;
  color: var(--sub, #8a8a9a);
  font-size: 15px;
  cursor: pointer;
  padding: 4px 8px;
  border-radius: 6px;
}
.pz-close:hover {
  color: var(--txt, #e8e8ef);
  background: rgba(255, 255, 255, 0.08);
}
.pz-body {
  flex: 1;
  min-height: 0;
  display: flex;
  gap: 10px;
  padding: 14px 18px;
}
.pz-col {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.pz-col-head {
  font-size: 12px;
  color: var(--sub, #8a8a9a);
  margin-bottom: 6px;
  padding-left: 2px;
  display: flex;
  align-items: center;
  gap: 8px;
}
.pz-presets {
  display: flex;
  gap: 6px;
  margin-bottom: 8px;
  flex-wrap: wrap;
}
.pz-chip {
  border: 1px dashed color-mix(in srgb, var(--pur, #8b7ed8) 45%, transparent);
  background: color-mix(in srgb, var(--pur, #8b7ed8) 8%, transparent);
  color: var(--pur, #8b7ed8);
  font-size: 12px;
  padding: 3px 10px;
  border-radius: 999px;
  cursor: pointer;
  transition: all 0.15s ease;
}
.pz-chip:hover {
  background: color-mix(in srgb, var(--pur, #8b7ed8) 20%, transparent);
}
.pz-copy {
  border: 1px solid var(--border, rgba(255, 255, 255, 0.14));
  background: transparent;
  color: var(--sub, #8a8a9a);
  font-size: 11px;
  padding: 1px 8px;
  border-radius: 6px;
  cursor: pointer;
}
.pz-copy:hover:not(:disabled) {
  color: var(--txt, #e8e8ef);
  border-color: var(--txt, #e8e8ef);
}
.pz-copy:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
.pz-mid {
  flex: none;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 8px;
  padding: 0 2px;
}
.pz-arrow {
  border: 1px solid var(--pur, #8b7ed8);
  background: color-mix(in srgb, var(--pur, #8b7ed8) 12%, transparent);
  color: var(--pur, #8b7ed8);
  font-size: 12px;
  padding: 8px 10px;
  border-radius: 8px;
  cursor: pointer;
  white-space: nowrap;
  transition: all 0.15s ease;
}
.pz-arrow:hover:not(:disabled) {
  background: color-mix(in srgb, var(--pur, #8b7ed8) 25%, transparent);
  color: var(--txt, #fff);
}
.pz-arrow.quick {
  border-style: dashed;
}
.pz-arrow.back {
  border-color: var(--border, rgba(255, 255, 255, 0.18));
  background: color-mix(in srgb, var(--txt, #ffffff) 5%, transparent);
  color: var(--sub, #b0b0c0);
}
.pz-arrow.back:hover:not(:disabled) {
  background: color-mix(in srgb, var(--txt, #ffffff) 12%, transparent);
  color: var(--txt, #e8e8ef);
}
.pz-arrow:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
.pz-area {
  flex: 1;
  width: 100%;
  box-sizing: border-box;
  resize: none;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.12));
  border-radius: 10px;
  background: var(--field, rgba(255, 255, 255, 0.04));
  color: var(--txt, #e8e8ef);
  font-family: inherit;
  font-size: 14px;
  line-height: 1.7;
  padding: 12px;
  outline: none;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}
.pz-area:focus {
  border-color: var(--pur, #8b7ed8);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--pur, #8b7ed8) 18%, transparent);
}
.pz-area::placeholder {
  color: var(--sub, #6a6a78);
}
.pz-area.result {
  background: color-mix(in srgb, var(--txt, #ffffff) 2%, transparent);
  color: var(--txt, #c8c8d4);
}
.pz-foot {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 18px;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.08));
  flex: none;
}
.pz-msg {
  flex: 1;
  min-width: 0;
  font-size: 12px;
  color: #ffb57a;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.pz-msg.ok {
  color: #7ee787;
}
.pz-count {
  font-size: 12px;
  color: var(--sub, #8a8a9a);
  white-space: nowrap;
}
.pz-acts {
  display: flex;
  gap: 8px;
  flex: none;
}
.pz-btn {
  border: 1px solid var(--border, rgba(255, 255, 255, 0.14));
  background: color-mix(in srgb, var(--txt, #ffffff) 6%, transparent);
  color: var(--txt, #e8e8ef);
  font-size: 13px;
  padding: 7px 16px;
  border-radius: 8px;
  cursor: pointer;
  transition: all 0.15s ease;
}
.pz-btn:hover:not(:disabled) {
  background: color-mix(in srgb, var(--txt, #ffffff) 10%, transparent);
  border-color: var(--border, rgba(255, 255, 255, 0.25));
}
.pz-btn.primary {
  background: var(--pur, #8b7ed8);
  border-color: transparent;
  color: #fff;
}
.pz-btn.primary:hover:not(:disabled) {
  background: color-mix(in srgb, var(--pur, #8b7ed8) 85%, #000);
}
.pz-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
/* 窄屏：左右栏改上下叠 */
@media (max-width: 860px) {
  .pz-body {
    flex-direction: column;
  }
  .pz-mid {
    flex-direction: row;
    justify-content: center;
  }
}
</style>

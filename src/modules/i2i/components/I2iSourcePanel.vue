<script setup>
import { ref, watch, nextTick, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { getSettings } from '../../../api'
import { useI2i } from '../composables/useI2i.js'
import { setPendingPromptT2i } from '../../shared/promptToT2iIntent.js'
import { useRouter } from 'vue-router'
import WorkflowImportDialog from '../../shared/components/WorkflowImportDialog.vue'
import PromptTextarea from '../../shared/components/PromptTextarea.vue'
import TemplateManagerModal from '../../shared/components/TemplateManagerModal.vue'
import SizePresetPicker from '../../shared/components/SizePresetPicker.vue'
import {
  divDetail, warnText, alignLabel, formatSizeTag, ratioLabel, snapTo, useAlignStep,
} from '../../shared/composables/useSizePresets.js'

const {
  mode, genModes, genMethod, setGenMethod,
  prompt, negative, strength, steps, cfg, sampler, scheduler, seedRandom, seed, count,
  scale, denoise, feathering, left, top, right, bottom, controlType, controlWeight, ipWeight, faceMethod,
  samplers, schedulers,
  sourceFile, sourceUrl, sourceQueue, styleFile, styleUrl, brushSize, eraser, maskPainted,
  generating, cancelling, progressMsg, progressPercent, lastTaskStatus,
  submitEdit, stopGenerate, reversePrompt, onHistoryTab, shiftSourceQueue,
  // 提示词反推（reverse）
  reverseResult, reverseLoading, reverseLanguage, reverseDetail, reverseStylePreset,
  reverseVisionModel, reverseTextModel, reverseModelOptions, reverseVisionOptions,
  reverseTextOptions, reverseVisionRecent, reverseTextRecent, reverseModelLoading,
  reverseModelNote, loadReverseModels, reverseRun,
  reverseHistory, loadReverseHistory, deleteReverseRecord, copyPrompt,
  // 在线图生图（阶段2）
  onlineProviders, onlineImgModels, onlineModelsLoading, onlineModelsNote,
  onlineState, onlineModelGroups, onlineRatios, onlineSizes, onlinePresets,
  onlineGenerating, onlineElapsed, onlineModelUsed, toggleOnlineOpts,
  loadOnlineModels, recordRecentOnlineModel, onlineApplyRatio, applyOnlinePreset, applyOnlineSize, generateOnlineEdit,
  // 本地 ComfyUI 模板（导入的自定义工作流）
  i2iTemplateId, i2iTemplateGroups, recordRecentI2iTemplate, i2iTemplatesLoading, i2iWfImport,
  editTimeout, editTimeoutMinutes,
  // 模板管理（预览 + 删除）
  i2iTemplates, templateManagerVisible, openTemplateManager,
  deleteI2iTemplate,
} = useI2i()

const { importVisible: i2iImportVisible } = i2iWfImport

// 图生图「超时(分钟)」默认值跟随推理监控页设置的全局 ComfyUI 出图超时（comfy.pollTimeout）。
// 仅当用户未自定义过（仍是旧默认 1800s）时同步，保留用户手动覆盖值。
onMounted(async () => {
  try {
    const s = await getSettings()
    const sec = Number(s['comfy.pollTimeout']) || 2400
    if (editTimeout.value === 1800) editTimeoutMinutes.value = Math.round(sec / 60)
  } catch (e) { /* best-effort */ }
})

const imgEl = ref(null)
const maskEl = ref(null)
const drawing = ref(false)

const alignStore = useAlignStep()
const sizeInfo = computed(() => {
  const w = Number(onlineState.width) || 0
  const h = Number(onlineState.height) || 0
  const step = alignStore.step || 64
  return {
    w, h, step,
    tag: formatSizeTag(w, h),
    ratioText: ratioLabel(w, h),
    ok: divDetail(w, h, step).ok,
    warn: warnText(w, h, step),
    align: alignLabel(w, h),
  }
})
function applyPreset(p) {
  onlineState.width = p.w
  onlineState.height = p.h
  onlineState.sizePreset = ''
}

// 当前选中模板的完整名称（供下拉框 title 悬停提示；下拉框本身占满整行避免截断）
const i2iTemplateName = computed(() => {
  const all = [...(i2iTemplateGroups?.recent || []), ...(i2iTemplateGroups?.all || [])]
  const t = all.find(x => x.id === i2iTemplateId.value)
  return t ? t.name : ''
})
function snapOnlineSize() {
  const step = alignStore.step || 64
  onlineState.width = snapTo(onlineState.width, step)
  onlineState.height = snapTo(onlineState.height, step)
}

function onSource(file) {
  if (!file.raw || !file.raw.type.startsWith('image/')) return
  if (sourceUrl.value) URL.revokeObjectURL(sourceUrl.value)
  sourceFile.value = file.raw
  sourceUrl.value = URL.createObjectURL(file.raw)
}
function onStyle(file) {
  if (!file.raw || !file.raw.type.startsWith('image/')) return
  if (styleUrl.value) URL.revokeObjectURL(styleUrl.value)
  styleFile.value = file.raw
  styleUrl.value = URL.createObjectURL(file.raw)
}
function onImgLoad() {
  const c = maskEl.value
  if (!c || !imgEl.value) return
  c.width = imgEl.value.naturalWidth
  c.height = imgEl.value.naturalHeight
  clearMask()
}
function maskPos(e) {
  const c = maskEl.value
  const r = c.getBoundingClientRect()
  const sx = c.width / r.width, sy = c.height / r.height
  return { x: (e.clientX - r.left) * sx, y: (e.clientY - r.top) * sy, sx }
}
function paintAt(x, y, sx) {
  const c = maskEl.value
  const ctx = c.getContext('2d')
  ctx.lineCap = 'round'; ctx.lineJoin = 'round'
  if (eraser.value) { ctx.globalCompositeOperation = 'destination-out'; ctx.fillStyle = 'rgba(0,0,0,1)' }
  else { ctx.globalCompositeOperation = 'source-over'; ctx.fillStyle = 'rgba(255,255,255,1)' }
  ctx.beginPath(); ctx.arc(x, y, Math.max(2, brushSize.value * sx), 0, Math.PI * 2); ctx.fill()
  maskPainted.value = true
}
function maskDown(e) { if (mode.value !== 'inpaint') return; drawing.value = true; const p = maskPos(e); paintAt(p.x, p.y, p.sx) }
function maskMove(e) { if (!drawing.value) return; const p = maskPos(e); paintAt(p.x, p.y, p.sx) }
function maskUp() { drawing.value = false }
function clearMask() {
  const c = maskEl.value; if (!c) return
  c.getContext('2d').clearRect(0, 0, c.width, c.height)
  maskPainted.value = false
}
function invertMask() {
  const c = maskEl.value; if (!c) return
  const ctx = c.getContext('2d')
  const d = ctx.getImageData(0, 0, c.width, c.height)
  for (let i = 3; i < d.data.length; i += 4) d.data[i] = 255 - d.data[i]
  ctx.putImageData(d, 0, 0); maskPainted.value = true
}
function maskBlob() {
  return new Promise(res => { if (maskEl.value) maskEl.value.toBlob(b => res(b), 'image/png'); else res(null) })
}

watch(mode, (k) => {
  if (k === 'inpaint') nextTick(() => clearMask())
  if (k === 'reverse') { loadReverseHistory(); loadReverseModels() }
}, { immediate: true })
// 切到在线模式时若已选平台但无模型列表，触发拉取
watch(genMethod, (k) => { if (k === 'online' && onlineState.provider && !onlineImgModels.value.length) loadOnlineModels() })

const router = useRouter()

// 反推结果一键送入文生图：登记意图 + 跳路由（Txt2Img 页面消费 useT2i.consumeT2iPrefill）
function useReverseForT2i() {
  if (!prompt.value && !negative.value) { ElMessage.warning('请先反推提示词'); return }
  setPendingPromptT2i({ prompt: prompt.value, negative: negative.value })
  router.push('/txt2img')
}
// 点击反推历史某条 → 回填到当前 prompt/negative 编辑区
function applyReverseHistory(h) {
  if (!h) return
  prompt.value = h.final_prompt || h.prompt || ''
  negative.value = h.final_negative || h.negative_prompt || negative.value
  reverseResult.value = h
}

async function generate() {
  if (mode.value === 'reverse') { reversePrompt(sourceFile.value); return }
  if (!sourceFile.value) { ElMessage.warning('请先上传源图'); return }
  if (mode.value === 'inpaint' && !maskPainted.value) { ElMessage.warning('请在图上涂抹需要重绘的区域'); return }
  if (mode.value === 'style' && !styleFile.value) { ElMessage.warning('风格迁移请先上传风格参考图'); return }
  const n = Math.min(4, Math.max(1, Number(count.value) || 1))
  const fd = new FormData()
  fd.append('image', sourceFile.value)
  fd.append('mode', mode.value)
  fd.append('template_id', i2iTemplateId.value || '')
  if (i2iTemplateId.value) recordRecentI2iTemplate(i2iTemplateId.value)
  fd.append('prompt', prompt.value || '')
  fd.append('negative', negative.value || '')
  fd.append('strength', String(strength.value))
  fd.append('steps', String(steps.value))
  fd.append('cfg', String(cfg.value))
  fd.append('sampler', sampler.value)
  fd.append('scheduler', scheduler.value)
  fd.append('seed', seedRandom.value ? '-1' : String(seed.value))
  fd.append('count', String(n))
  if (mode.value === 'inpaint') {
    const mb = await maskBlob(); if (mb) fd.append('mask', mb, 'mask.png')
  }
  if (mode.value === 'style' && styleFile.value) fd.append('ref', styleFile.value)
  if (mode.value === 'outpaint') {
    fd.append('left', String(left.value)); fd.append('top', String(top.value))
    fd.append('right', String(right.value)); fd.append('bottom', String(bottom.value))
    fd.append('feathering', String(feathering.value))
  }
  if (mode.value === 'upscale') {
    fd.append('scale', String(scale.value)); fd.append('denoise', String(denoise.value))
  }
  if (mode.value === 'facefix') fd.append('method', faceMethod.value)
  if (mode.value === 'controlnet') {
    fd.append('control_type', controlType.value); fd.append('control_weight', String(controlWeight.value))
  }
  fd.append('timeout', String(editTimeout.value))
  await submitEdit(fd)
}
</script>

<template>
  <div class="panel glass">
    <!-- 源图（本地/在线共用） -->
    <div class="param-group">
      <div class="g-title">源图（必填）</div>
      <el-upload drag :auto-upload="false" :show-file-list="false" :on-change="onSource" accept="image/*" class="up">
        <el-icon style="font-size:34px;color:var(--sub)"><Picture /></el-icon>
        <div class="el-upload__text">拖拽图片到此处，或 <em>点击上传</em></div>
      </el-upload>
      <div v-if="sourceQueue.length" class="queue-bar">
        <span class="muted">待处理队列：{{ sourceQueue.length }} 张</span>
        <button class="btn sm ghost" :disabled="generating" @click="shiftSourceQueue">切换到下一张</button>
      </div>

      <div v-if="sourceUrl" class="src-preview">
        <div class="canvas-wrap">
          <img ref="imgEl" :src="sourceUrl" @load="onImgLoad" alt="源图" />
          <canvas v-show="genMethod === 'local' && mode === 'inpaint'" ref="maskEl" class="mask-canvas"
            @mousedown.prevent="maskDown" @mousemove="maskMove" @mouseup="maskUp" @mouseleave="maskUp"></canvas>
        </div>
        <div v-if="genMethod === 'local' && mode === 'inpaint'" class="mask-tools">
          <span class="lab">笔刷 {{ brushSize }}</span>
          <el-slider v-model="brushSize" :min="5" :max="160" style="width:130px" />
          <button class="tool" :class="{ on: !eraser }" @click="eraser = false">画笔</button>
          <button class="tool" :class="{ on: eraser }" @click="eraser = true">橡皮</button>
          <button class="tool" @click="clearMask">清除</button>
          <button class="tool" @click="invertMask">反相</button>
        </div>
        <div v-if="genMethod === 'local' && mode === 'inpaint'" class="muted small">在图上涂抹需要重绘的区域（白色），遮罩外区域保持不变</div>
      </div>
    </div>

    <!-- 提示词反推（reverse）：独立于本地/在线生成方式，走在线视觉+文本模型 -->
    <template v-if="mode === 'reverse'">
      <div class="param-group">
        <div class="g-title">反推选项</div>
        <div class="param-row"><span class="lab">语言</span>
          <el-radio-group v-model="reverseLanguage.v" size="small">
            <el-radio-button value="zh">中文</el-radio-button>
            <el-radio-button value="en">英文</el-radio-button>
          </el-radio-group>
        </div>
        <div class="param-row"><span class="lab">详细度</span>
          <el-select v-model="reverseDetail.v" style="width:200px">
            <el-option label="简洁" value="concise" />
            <el-option label="标准" value="standard" />
            <el-option label="详细" value="detailed" />
          </el-select>
        </div>
        <div class="param-row"><span class="lab">风格</span>
          <el-select v-model="reverseStylePreset.v" style="width:200px">
            <el-option label="通用" value="general" />
            <el-option label="写实摄影" value="photoreal" />
            <el-option label="二次元" value="anime" />
            <el-option label="油画" value="oil" />
          </el-select>
        </div>
        <div class="muted small">阶段1：视觉理解初稿 → 阶段2：按选项润色文本</div>
      </div>

      <!-- 模型选择（两阶段分别选；在线模型，不准降级/不准本地） -->
      <div class="param-group">
      <div class="g-title">模型选择
        <el-button size="small" link type="primary" :loading="reverseModelLoading"
          @click="loadReverseModels">刷新</el-button>
      </div>
      <div class="param-row"><span class="lab">阶段1·视觉</span>
        <el-select v-model="reverseVisionModel.v" style="width:260px" filterable clearable allow-create
          placeholder="选能看图的模型（如 doubao-seed-1-6）" :loading="reverseModelLoading">
          <el-option-group v-if="reverseVisionRecent.length" label="最近使用">
            <el-option v-for="m in reverseVisionRecent" :key="'r-'+m" :label="m" :value="m">
              <span style="display:flex;align-items:center;justify-content:space-between;gap:10px;width:100%">
                <span>{{ m }}</span><span style="font-size:11px;color:#0ea5e9;background:#e0f2fe;padding:0 7px;border-radius:9px;flex:none">多模态</span>
              </span>
            </el-option>
          </el-option-group>
          <el-option-group label="全部模型">
            <el-option v-for="m in reverseVisionOptions" :key="m" :label="m" :value="m">
              <span style="display:flex;align-items:center;justify-content:space-between;gap:10px;width:100%">
                <span>{{ m }}</span><span style="font-size:11px;color:#0ea5e9;background:#e0f2fe;padding:0 7px;border-radius:9px;flex:none">多模态</span>
              </span>
            </el-option>
          </el-option-group>
        </el-select>
      </div>
      <div class="param-row"><span class="lab">阶段2·文本</span>
        <el-select v-model="reverseTextModel.v" style="width:260px" filterable clearable allow-create
          placeholder="选文本模型（如 deepseek-v4）" :loading="reverseModelLoading">
          <el-option-group v-if="reverseTextRecent.length" label="最近使用">
            <el-option v-for="m in reverseTextRecent" :key="'r-'+m" :label="m" :value="m">
              <span style="display:flex;align-items:center;justify-content:space-between;gap:10px;width:100%">
                <span>{{ m }}</span>
                <span v-if="reverseVisionOptions.includes(m)" style="font-size:11px;color:#0ea5e9;background:#e0f2fe;padding:0 7px;border-radius:9px;flex:none">多模态</span>
                <span v-else style="font-size:11px;color:#8b5cf6;background:#ede9fe;padding:0 7px;border-radius:9px;flex:none">文本</span>
              </span>
            </el-option>
          </el-option-group>
          <el-option-group label="全部模型">
            <el-option v-for="m in reverseTextOptions" :key="m" :label="m" :value="m">
              <span style="display:flex;align-items:center;justify-content:space-between;gap:10px;width:100%">
                <span>{{ m }}</span>
                <span v-if="reverseVisionOptions.includes(m)" style="font-size:11px;color:#0ea5e9;background:#e0f2fe;padding:0 7px;border-radius:9px;flex:none">多模态</span>
                <span v-else style="font-size:11px;color:#8b5cf6;background:#ede9fe;padding:0 7px;border-radius:9px;flex:none">文本</span>
              </span>
            </el-option>
          </el-option-group>
        </el-select>
      </div>
      <div class="muted small">
        在线模型（来自设置→在线图像生成账号）。选项右侧标签按模型<b>真实类型</b>标注：<b style="color:#0ea5e9">多模态</b>=能看图的视觉模型（阶段1 必用），<b style="color:#8b5cf6">文本</b>=纯文本润色模型。
        阶段2 下拉里若某模型也标「多模态」，说明它既能看图也能干文本（可酌情选用）。两者各自带「最近使用」分组、按类型分别记忆；下拉为空可手动输入模型 id；默认已自动选好能看图的视觉模型，不使用本地模型、不自动降级。
        <span v-if="reverseModelNote" class="rev-note">（{{ reverseModelNote }}）</span>
      </div>
      </div>

      <div class="param-group" v-if="reverseResult">
        <div class="g-title">反推结果（可编辑）</div>
        <PromptTextarea v-model="prompt" :min-rows="3" :max-rows="14" placeholder="反推出的正向提示词" />
        <div class="param-row" style="margin-top:10px;align-items:flex-start">
          <span class="lab" style="margin-top:6px">反向</span>
          <div style="flex:1">
            <PromptTextarea v-model="negative" :min-rows="2" :max-rows="8" compact placeholder="反推出的反向提示词" />
          </div>
        </div>
        <div class="act-row">
          <button class="btn ghost sm" @click="copyPrompt(prompt)">复制正向</button>
          <button class="btn ghost sm" @click="copyPrompt(negative)">复制反向</button>
        </div>
      </div>

      <div class="param-group">
        <div class="g-title">反推历史</div>
        <div v-if="!reverseHistory.length" class="muted small">暂无反推记录</div>
        <div v-else class="rev-history">
          <div v-for="h in reverseHistory" :key="h.rid" class="rev-item" @click="applyReverseHistory(h)">
            <div class="rev-text">{{ (h.final_prompt || h.prompt || '').slice(0, 90) }}</div>
            <div class="rev-meta">
              <span class="muted small">{{ (h.created_at || '').slice(0, 19) }}</span>
              <button class="btn ghost sm" @click.stop="deleteReverseRecord(h.rid)">删除</button>
            </div>
          </div>
        </div>
      </div>

      <div class="param-group">
        <button class="generate-btn" style="width:100%;justify-content:center" :disabled="reverseLoading" @click="generate">
          {{ reverseLoading ? '反推中…' : '反推提示词' }}
        </button>
        <div class="act-row">
          <button class="btn ghost" :disabled="!reverseResult" @click="useReverseForT2i">用于生图</button>
          <button class="btn ghost" @click="onHistoryTab('history')">编辑历史</button>
        </div>
        <div class="muted small" style="margin-top:8px">反推由在线视觉模型完成（阶段1 视觉理解 → 阶段2 文本润色），需在设置页配置在线 LLM 与视觉模型</div>
      </div>

      <!-- 运行窗口（思考流）：两阶段实时流式输出 -->
      <div class="param-group" v-if="reverseRun.running || reverseRun.stages.length || reverseRun.error">
        <div class="g-title">运行窗口（流式）
          <span v-if="reverseRun.running" class="rev-live">● 运行中</span>
        </div>
        <div v-if="reverseRun.error" class="rev-error">⚠ {{ reverseRun.error }}</div>
        <div v-for="s in reverseRun.stages" :key="s.stage" class="rev-stage" :class="{ failed: s.status === 'failed' }">
          <div class="rev-stage-head">
            <span class="rev-stage-ico">{{ s.stage === 1 ? '👁️' : '✍️' }}</span>
            <span class="rev-stage-title">阶段{{ s.stage }}·{{ s.stage === 1 ? '视觉反推' : '文本润色' }}</span>
            <span class="rev-stage-model">{{ s.model }}</span>
            <span class="rev-stage-status" :class="s.status">{{ s.status }}</span>
          </div>
          <div v-if="s.reasoning" class="rev-reasoning">{{ s.reasoning }}</div>
          <div class="rev-stream" :class="{ live: s.status === 'running' }">{{ s.text || (s.status === 'running' ? '等待模型输出…' : '') }}</div>
          <div v-if="s.status === 'done' && s.usage && (s.usage.completion_tokens || s.usage.total_tokens)" class="rev-usage">
            {{ s.usage.prompt_tokens || 0 }}↑ / {{ s.usage.completion_tokens || 0 }}↓ · {{ Math.round((s.usage.total_tokens||0)/1000*10)/10 }}k tok
          </div>
        </div>
        <div v-if="!reverseRun.stages.length && !reverseRun.error" class="muted small">点击「反推提示词」后，这里实时显示两阶段模型输出</div>
      </div>
    </template>

    <!-- 本地 ComfyUI 工作流 -->
    <template v-if="genMethod === 'local' && mode !== 'reverse'">
      <div class="param-group">
        <div class="g-title">工作流模板</div>
        <div class="tpl-row">
          <el-select v-model="i2iTemplateId" style="flex:1;min-width:0" placeholder="默认（内置流程）" clearable :loading="i2iTemplatesLoading"
            :title="i2iTemplateName || '选择工作流模板'" @change="recordRecentI2iTemplate">
            <el-option-group v-if="i2iTemplateGroups.recent.length" label="最近使用">
              <el-option v-for="t in i2iTemplateGroups.recent" :key="'r-' + t.id" :label="t.name" :value="t.id" />
            </el-option-group>
            <el-option-group label="全部模板">
              <el-option v-for="t in i2iTemplateGroups.all" :key="t.id" :label="t.name" :value="t.id" />
            </el-option-group>
          </el-select>
        </div>
        <div class="tpl-acts">
          <button class="btn sm ghost" @click="openTemplateManager">管理</button>
          <button class="btn sm ghost" @click="i2iImportVisible = true">导入模板</button>
        </div>
        <small class="muted" style="display:block;margin-top:4px">仅显示已导入的 ComfyUI 工作流模板；选中后按该模板出图，最近使用置顶。图生图模板需含 LoadImage 节点（源图自动注入）</small>
      </div>

      <transition name="modefade" mode="out-in">
      <div class="dyn" :key="mode">
        <!-- 风格参考图 -->
        <div class="param-group" v-if="mode === 'style'">
          <div class="g-title">风格参考图（必填）</div>
          <el-upload drag :auto-upload="false" :show-file-list="false" :on-change="onStyle" accept="image/*" class="up">
            <el-icon style="font-size:30px;color:var(--sub)"><Picture /></el-icon>
            <div class="el-upload__text">上传风格参考图</div>
          </el-upload>
          <div v-if="styleUrl" class="thumbs"><div class="thumb"><img :src="styleUrl" alt="风格" /></div></div>
          <div class="param-row" style="margin-top:10px">
            <span class="lab">风格强度</span>
            <el-slider v-model="ipWeight" :min="0.2" :max="1.2" :step="0.05" style="width:200px" />
            <span class="val">{{ ipWeight.toFixed(2) }}</span>
          </div>
        </div>

        <!-- 扩图边距 -->
        <div class="param-group" v-if="mode === 'outpaint'">
          <div class="g-title">扩展边距（像素）</div>
          <div class="param-row"><span class="lab">左</span><el-slider v-model="left" :min="0" :max="512" style="width:200px" /><span class="val">{{ left }}</span></div>
          <div class="param-row"><span class="lab">上</span><el-slider v-model="top" :min="0" :max="512" style="width:200px" /><span class="val">{{ top }}</span></div>
          <div class="param-row"><span class="lab">右</span><el-slider v-model="right" :min="0" :max="512" style="width:200px" /><span class="val">{{ right }}</span></div>
          <div class="param-row"><span class="lab">下</span><el-slider v-model="bottom" :min="0" :max="512" style="width:200px" /><span class="val">{{ bottom }}</span></div>
          <div class="param-row"><span class="lab">羽化</span><el-slider v-model="feathering" :min="0" :max="64" style="width:200px" /><span class="val">{{ feathering }}</span></div>
          <div class="muted small">羽化越大，原图与新增区域过渡越平滑</div>
        </div>

        <!-- 高清放大 -->
        <div class="param-group" v-if="mode === 'upscale'">
          <div class="g-title">放大设置</div>
          <div class="param-row"><span class="lab">倍数</span>
            <el-radio-group v-model="scale">
              <el-radio-button :value="2">2x</el-radio-button>
              <el-radio-button :value="4">4x</el-radio-button>
            </el-radio-group>
          </div>
          <div class="param-row"><span class="lab">细节增强</span>
            <el-slider v-model="denoise" :min="0" :max="0.4" :step="0.01" style="width:200px" />
            <span class="val">{{ denoise.toFixed(2) }}</span>
          </div>
          <div class="muted small">放大模型自动优选（4x-UltraSharp / RealESRGAN 等）；细节增强会在放大后追加一次轻量重绘</div>
        </div>

        <!-- 面部修复 -->
        <div class="param-group" v-if="mode === 'facefix'">
          <div class="g-title">修复方法</div>
          <el-radio-group v-model="faceMethod">
            <el-radio-button value="GFPGAN">GFPGAN</el-radio-button>
            <el-radio-button value="CodeFormer">CodeFormer</el-radio-button>
          </el-radio-group>
          <div class="muted small">需在 ComfyUI 安装对应节点并放入权重</div>
        </div>

        <!-- ControlNet -->
        <div class="param-group" v-if="mode === 'controlnet'">
          <div class="g-title">结构控制</div>
          <div class="param-row"><span class="lab">类型</span>
            <el-select v-model="controlType" style="width:200px">
              <el-option label="边缘 Canny" value="canny" />
              <el-option label="深度 Depth" value="depth" />
              <el-option label="姿态 OpenPose" value="openpose" />
              <el-option label="线稿 LineArt" value="lineart" />
              <el-option label="涂鸦 Scribble" value="scribble" />
            </el-select>
          </div>
          <div class="param-row"><span class="lab">控制强度</span>
            <el-slider v-model="controlWeight" :min="0.2" :max="2" :step="0.05" style="width:200px" />
            <span class="val">{{ controlWeight.toFixed(2) }}</span>
          </div>
        </div>

        <!-- 生成类通用参数 -->
        <div class="param-group" v-if="genModes.includes(mode)">
          <div class="g-title">提示词</div>
          <PromptTextarea v-model="prompt" :min-rows="3" :max-rows="14"
            placeholder="描述想要的改动，如：更暖的色调、增加雾气、换成夜晚" />
          <div class="param-row" style="margin-top:10px;align-items:flex-start">
            <span class="lab" style="margin-top:6px">反向</span>
            <div style="flex:1">
              <PromptTextarea v-model="negative" :min-rows="2" :max-rows="8" compact placeholder="不想要的元素" />
            </div>
          </div>
          <div class="param-row"><span class="lab">重绘幅度</span>
            <el-slider v-model="strength" :min="0" :max="1" :step="0.01" style="width:200px" />
            <span class="val">{{ strength.toFixed(2) }}</span>
          </div>
          <div class="param-row"><span class="lab">步数</span><el-input-number v-model="steps" :min="1" :max="60" :controls="false" style="width:90px" /></div>
          <div class="param-row"><span class="lab">CFG</span><el-input-number v-model="cfg" :min="1" :max="20" :step="0.5" :controls="false" style="width:90px" /></div>
          <div class="param-row"><span class="lab">采样器</span>
            <el-select v-model="sampler" style="width:200px"><el-option v-for="s in samplers" :key="s" :label="s" :value="s" /></el-select>
          </div>
          <div class="param-row"><span class="lab">调度器</span>
            <el-select v-model="scheduler" style="width:200px"><el-option v-for="s in schedulers" :key="s" :label="s" :value="s" /></el-select>
          </div>
          <div class="param-row"><span class="lab">种子</span>
            <el-switch v-model="seedRandom" active-text="随机" inactive-text="固定" />
            <el-input-number v-if="!seedRandom" v-model="seed" :controls="false" style="width:120px" />
          </div>
          <div class="param-row" v-if="mode !== 'facefix'"><span class="lab">批次数</span>
            <el-radio-group v-model="count">
              <el-radio-button :value="1">1</el-radio-button>
              <el-radio-button :value="2">2</el-radio-button>
              <el-radio-button :value="4">4</el-radio-button>
            </el-radio-group>
          </div>
        </div>
      </div>
      </transition>

      <!-- 本地操作 -->
      <div class="param-group">
        <div class="param-row" style="margin-bottom:10px"><span class="lab">超时(分钟)</span>
          <el-input-number v-model="editTimeoutMinutes" :min="1" :max="300" :step="1" style="width:110px" />
          <span class="val">后台 {{ editTimeoutMinutes }} 分钟跑不完自动停止并释放显存</span>
        </div>
      </div>
      <div class="generate-actions">
        <button class="generate-btn" style="width:100%;justify-content:center" :disabled="generating" @click="generate">
          {{ generating ? '处理中…' : '开始编辑' }}
        </button>
        <div class="act-row" v-if="genModes.includes(mode)">
          <button class="btn ghost" :disabled="!sourceFile" @click="reversePrompt(sourceFile)">反推提示词</button>
          <button class="btn ghost" @click="onHistoryTab('history')">编辑历史</button>
        </div>
        <div v-if="generating || lastTaskStatus" class="progress">
          <div class="lab">
            <span class="pm-msg">{{ progressMsg || (generating ? '正在处理…' : '') }}</span>
            <span class="pm-right">
              <span v-if="lastTaskStatus === 'failed'" class="status-tag failed">失败</span>
              <span v-else-if="lastTaskStatus === 'cancelled'" class="status-tag cancelled">已取消</span>
              <span v-else-if="lastTaskStatus === 'succeeded'">100%</span>
              <span v-else>{{ progressPercent }}%</span>
            </span>
          </div>
          <el-progress :percentage="lastTaskStatus === 'succeeded' ? 100 : progressPercent" :stroke-width="8"
            :color="['#8B7ED8', '#5A96E3']" :show-text="false"
            :status="lastTaskStatus === 'failed' ? 'exception' : (lastTaskStatus === 'cancelled' ? 'exception' : (lastTaskStatus === 'succeeded' ? 'success' : undefined))" />
          <div class="pm-actions" v-if="generating">
            <button class="btn ghost sm" @click="stopGenerate" :disabled="cancelling">
              {{ cancelling ? '取消中…' : '停止生成' }}
            </button>
          </div>
        </div>
      </div>
    </template>

    <!-- 在线平台图生图（阶段2 骨架；后端 /t2i/online/edit 当前为 stub） -->
    <template v-if="genMethod === 'online' && mode !== 'reverse'">
      <div class="param-group">
        <div class="g-title">平台</div>
        <el-select v-model="onlineState.provider" style="width:100%" @change="onlineState.model = ''">
          <el-option v-for="p in onlineProviders" :key="p.key" :label="p.name" :value="p.key" />
        </el-select>
        <small class="muted" style="display:block;margin-top:4px">{{ (onlineProviders.find(p => p.key === onlineState.provider) || {}).note || '' }}</small>
      </div>

      <div class="param-group">
        <div class="g-title">模型名</div>
        <div style="display:flex;gap:8px;align-items:center">
          <el-select v-model="onlineState.model" style="flex:1" placeholder="选择模型" filterable :loading="onlineModelsLoading">
            <el-option-group v-if="onlineModelGroups.recent.length" label="最近使用">
              <el-option v-for="m in onlineModelGroups.recent" :key="'r-' + m" :label="m" :value="m" />
            </el-option-group>
            <el-option-group label="全部模型">
              <el-option v-for="m in onlineModelGroups.rest" :key="m" :label="m" :value="m" />
            </el-option-group>
          </el-select>
          <el-button size="small" text :loading="onlineModelsLoading" @click="loadOnlineModels(true)">刷新</el-button>
        </div>
        <small class="muted" style="display:block;margin-top:2px">{{ onlineModelsNote || '切换平台或点击刷新可获取最新模型列表；默认 API Key 在 Settings→AI模型→图像生成→在线 中配置' }}</small>
      </div>

      <div class="param-group">
        <div class="g-title">提示词</div>
        <PromptTextarea v-model="onlineState.prompt" :min-rows="3" :max-rows="14"
          placeholder="描述想要的改动，如：更暖的色调、换成夜晚" />
        <div class="g-title" style="margin-top:10px">反向提示词</div>
        <PromptTextarea v-model="onlineState.negative" :min-rows="2" :max-rows="8" compact placeholder="不想要的元素（可选）" />
      </div>

      <div class="param-group">
        <div class="g-title">重绘幅度</div>
        <el-slider v-model="strength" :min="0" :max="1" :step="0.01" style="width:200px" />
        <span class="val">{{ strength.toFixed(2) }}</span>
      </div>

      <div class="param-group">
        <div class="g-title collapsible" @click="toggleOnlineOpts = !toggleOnlineOpts">
          <span class="fold-arrow">{{ toggleOnlineOpts ? '▸' : '▾' }}</span>图像参数
        </div>
        <div v-show="!toggleOnlineOpts" class="group-body">
          <div v-if="onlineState.provider !== 'volcano'" class="param-row">
            <span class="lab">比例</span>
            <div style="display:flex;gap:6px;flex-wrap:wrap">
              <button v-for="r in onlineRatios" :key="r" :class="['i2i-chip', { active: onlineState.ratio === r }]" @click="onlineApplyRatio(r)">{{ r }}</button>
            </div>
          </div>
          <div class="param-row" style="align-items:flex-start">
            <span class="lab" style="margin-top:4px">尺寸</span>
            <template v-if="onlineState.provider === 'volcano'">
              <div style="display:flex;gap:6px;flex-wrap:wrap">
                <button v-for="p in onlinePresets" :key="p" :class="['i2i-chip', { active: onlineState.sizePreset === p }]" @click="applyOnlinePreset(p)">{{ p }}</button>
              </div>
              <small class="muted" style="margin-left:6px">火山 Seedream 仅支持 2K/3K/4K 尺寸预设</small>
            </template>
            <template v-else>
              <div class="online-size-wrap">
                <div class="online-size-inputs">
                  <el-select v-model="onlineState.width" style="width:150px" @change="applyOnlineSize">
                    <el-option v-for="s in onlineSizes" :key="s.label" :label="`${s.label} (${s.w}×${s.h})`" :value="s.w" />
                  </el-select>
                  <span style="margin:0 6px">×</span>
                  <el-input-number v-model="onlineState.height" :min="64" :max="4096" :step="alignStore.step || 64" style="width:110px" />
                  <button class="i2i-chip snap-btn" :title="`按当前档位对齐到 ${alignStore.step || 64} 的整数倍`" @click="snapOnlineSize">⇄ {{ alignStore.step || 64 }}</button>
                </div>
                <div class="size-hint" style="margin-top:6px">
                  <span class="size-tag">{{ sizeInfo.tag }}</span>
                  <span class="ratio-text">{{ sizeInfo.ratioText }}</span>
                  <span v-if="sizeInfo.ok" class="size-badge ok" :title="`宽高均为 ${sizeInfo.step} 的整数倍（满足 ${sizeInfo.align} 对齐）`">✓ {{ sizeInfo.step }}对齐</span>
                  <span v-else class="size-badge warn" :title="`${sizeInfo.warn}；该尺寸实际满足 ${sizeInfo.align} 对齐，可点 ⇄ 对齐或切换档位`">⚠ {{ sizeInfo.warn }}</span>
                </div>
                <div style="margin-top:8px">
                  <SizePresetPicker :w="sizeInfo.w" :h="sizeInfo.h" chip-class="i2i-chip" @apply="applyPreset" />
                </div>
              </div>
            </template>
          </div>
          <div class="param-row">
            <span class="lab">水印</span>
            <el-switch v-model="onlineState.watermark" />
            <small class="muted" style="margin-left:6px">开启后平台会在图上加水印</small>
          </div>
          <div class="param-row">
            <span class="lab">张数</span>
            <el-input-number v-model="onlineState.count" :min="1" :max="4" style="width:220px" />
          </div>
          <div class="param-row">
            <span class="lab">种子</span>
            <el-input-number v-model="onlineState.seed" :min="-1" :max="999999999" style="width:220px" />
            <small class="muted" style="margin-left:6px">-1=随机</small>
          </div>
        </div>
      </div>

      <div class="generate-actions">
        <button class="generate-btn" style="width:100%;justify-content:center" :disabled="onlineGenerating" @click="generateOnlineEdit">
          {{ onlineGenerating ? '处理中…' : '开始在线图生图' }}
        </button>
        <div class="muted small" style="margin-top:8px">在线图生图由云端引擎实时生成，结果自动存入历史；若平台报错会如实提示</div>
      </div>
    </template>

    <WorkflowImportDialog :wf="i2iWfImport" scene="i2i" />
    <TemplateManagerModal
      v-model:visible="templateManagerVisible"
      scene="i2i"
      :templates="i2iTemplates"
      @delete="deleteI2iTemplate"
      @import="i2iImportVisible = true"
    />
  </div>
</template>

<style scoped>
.tpl-row { display: flex; align-items: center; }
.tpl-acts { display: flex; gap: 8px; margin-top: 6px; }
.progress .pm-msg {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  margin-right: 8px;
}
.progress .pm-right { flex: none; white-space: nowrap; }
.progress .pm-actions { margin-top: 8px; }
.progress .status-tag {
  margin-left: 8px;
  padding: 1px 8px;
  border-radius: 10px;
  font-size: 11px;
  font-weight: 600;
}
.progress .status-tag.failed { background: rgba(231,76,60,.15); color: #e74c3c; }
.progress .status-tag.cancelled { background: rgba(255,202,40,.15); color: #ffca28; }
.progress .status-tag.success { background: rgba(129,199,132,.15); color: #81c784; }
.i2i-chip {
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: rgba(255, 255, 255, 0.04);
  color: var(--sub);
  font-size: 12px;
  padding: 5px 10px;
  border-radius: 8px;
  cursor: pointer;
  transition: all 0.15s ease;
}
.i2i-chip:hover { color: var(--txt); border-color: rgba(255, 255, 255, 0.25); }
.i2i-chip.active {
  background: linear-gradient(135deg, var(--pur), #b06bff);
  color: #fff;
  border-color: transparent;
}
.queue-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 10px;
  padding: 8px 12px;
  border-radius: 10px;
  background: rgba(124, 108, 255, 0.1);
  border: 1px solid rgba(124, 108, 255, 0.18);
}
.online-size-wrap { width: 280px; }
.online-size-inputs { display: flex; align-items: center; flex-wrap: wrap; row-gap: 6px; }
.online-size-inputs .el-input-number { flex: none; }
.snap-btn { margin-left: 8px; font-weight: 600; }
.size-hint { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.size-tag { font-weight: 700; color: var(--txt); }
.ratio-text { color: var(--sub); font-size: 12px; }
.size-badge { font-size: 11px; padding: 2px 7px; border-radius: 10px; font-weight: 600; }
.size-badge.ok { color: #34d399; background: rgba(52, 211, 153, 0.12); }
.size-badge.warn { color: #fbbf24; background: rgba(251, 191, 36, 0.12); }

/* 提示词反推历史 */
.rev-history { display: flex; flex-direction: column; gap: 8px; }
.rev-item {
  border: 1px solid rgba(255, 255, 255, 0.1);
  background: rgba(255, 255, 255, 0.03);
  border-radius: 10px;
  padding: 8px 10px;
  cursor: pointer;
  transition: all 0.15s ease;
}
.rev-item:hover { border-color: rgba(124, 108, 255, 0.4); background: rgba(124, 108, 255, 0.08); }
.rev-text {
  font-size: 13px;
  color: var(--txt);
  line-height: 1.4;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.rev-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 6px;
  gap: 8px;
}
/* 反推·模型选择 / 运行窗口（思考流） */
.rev-note { color: #fbbf24; }
.rev-live { color: #34d399; font-weight: 600; margin-left: 8px; font-size: 12px; animation: revpulse 1.4s ease-in-out infinite; }
@keyframes revpulse { 0%,100% { opacity: 1 } 50% { opacity: .4 } }
.rev-error { color: #e74c3c; background: rgba(231,76,60,.12); border: 1px solid rgba(231,76,60,.3); border-radius: 8px; padding: 8px 10px; margin-bottom: 8px; font-size: 13px; }
.rev-stage { border: 1px solid rgba(255,255,255,.1); border-radius: 12px; padding: 10px 12px; margin-bottom: 10px; background: rgba(255,255,255,.03); }
.rev-stage.failed { border-color: rgba(231,76,60,.4); }
.rev-stage-head { display: flex; align-items: center; gap: 8px; font-size: 13px; }
.rev-stage-ico { font-size: 15px; }
.rev-stage-title { font-weight: 700; color: var(--txt); }
.rev-stage-model { color: var(--sub); font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; }
.rev-stage-status { font-size: 11px; padding: 1px 8px; border-radius: 10px; font-weight: 600; flex: none; }
.rev-stage-status.running { color: #8B7ED8; background: rgba(139,126,216,.15); }
.rev-stage-status.done { color: #81c784; background: rgba(129,199,132,.15); }
.rev-stage-status.failed { color: #e74c3c; background: rgba(231,76,60,.15); }
.rev-reasoning { margin-top: 8px; font-size: 12px; color: var(--sub); white-space: pre-wrap; max-height: 160px; overflow: auto; border-left: 2px solid rgba(139,126,216,.4); padding: 6px 10px; background: rgba(139,126,216,.06); border-radius: 6px; }
.rev-stream { margin-top: 8px; font-size: 13px; line-height: 1.55; color: var(--txt); white-space: pre-wrap; max-height: 240px; overflow: auto; font-family: ui-monospace, "SFMono-Regular", Menlo, Consolas, monospace; }
.rev-stream.live::after { content: '▋'; color: var(--pur); animation: revblink 1s step-start infinite; }
@keyframes revblink { 50% { opacity: 0 } }
.rev-usage { margin-top: 6px; font-size: 11px; color: var(--sub); font-family: ui-monospace, monospace; }
</style>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import {
  importTemplate, listUserTemplates, testUserTemplate, listReferenceWorkflows, getReferenceWorkflow, saveReferenceWorkflow,
  runTemplateProbe, getTemplateProbe, checkCapabilityUpgrade, snapshotTemplate, listTemplateSnapshots, rollbackTemplate,
} from '../api'

// 与 P0 production_intent.VALID_TASK_TYPES 严格对齐（同名覆盖注册进 P0 映射）
const TASK_META = {
  character_genesis: {
    label: '角色生成',
    scope: 'P3/P4 生产 · 角色卡/角色出图',
    desc: '导演链路生成角色时使用；会触发人脸锁（face lock）保证跨镜头一致性。',
  },
  scene_genesis: {
    label: '场景生成',
    scope: 'P3/P4 生产 · 场景概念图',
    desc: '导演链路生成场景/背景时使用。',
  },
  shot_txt2img: {
    label: '文生图',
    scope: 'P3/P4 生产 · 分镜出图',
    desc: '导演链路把分镜脚本转为单帧图像时使用（text-to-image）。',
  },
  shot_img2img: {
    label: '图生图',
    scope: 'P3/P4 生产 · 分镜重绘/迁移',
    desc: '导演链路基于参考图进行图像重绘或风格迁移时使用。',
  },
  shot_video_text2video: {
    label: '文生视频',
    scope: 'P3/P4 生产 · 分镜视频',
    desc: '导演链路把分镜脚本直接生成视频片段时使用。',
  },
  shot_video_with_anchor: {
    label: '带锚点视频',
    scope: 'P3/P4 生产 · 角色一致性视频',
    desc: '导演链路基于角色锚点/首帧生成保持角色一致性的视频时使用。',
  },
}
const VALID_TASK_TYPES = Object.keys(TASK_META)
const taskTypeOptions = VALID_TASK_TYPES.map((value) => ({
  value,
  label: `${TASK_META[value].label} (${value})`,
}))

const SAMPLE = {
  '1': { class_type: 'CheckpointLoaderSimple', inputs: { ckpt_name: '{{checkpoint}}' } },
  '2': { class_type: 'CLIPTextEncode', inputs: { text: '{{positive_prompt}}', clip: ['1', 1] } },
  '3': { class_type: 'CLIPTextEncode', inputs: { text: 'lowres, bad anatomy', clip: ['1', 1] } },
  '4': { class_type: 'EmptyLatentImage', inputs: { width: '{{width}}', height: '{{height}}', batch_size: 1 } },
  '5': {
    class_type: 'KSampler',
    inputs: {
      model: ['1', 0], positive: ['2', 0], negative: ['3', 0], latent_image: ['4', 0],
      seed: '{{seed}}', steps: '{{steps}}', cfg: '{{cfg_scale}}',
      sampler_name: 'dpmpp_2m', scheduler: 'karras', denoise: 1.0,
    },
  },
  '6': { class_type: 'VAEDecode', inputs: { samples: ['5', 0], vae: ['1', 2] } },
  '7': { class_type: 'SaveImage', inputs: { images: ['6', 0], filename_prefix: 'manju' } },
}

const taskType = ref('shot_txt2img')
const jsonText = ref('')
const importing = ref(false)
const importResult = ref(null)
const templates = ref([])
const loadingTpl = ref(false)
const testingId = ref('')
const testResult = ref(null)
const isDragging = ref(false)
const expandedTpl = ref(null)

// ---- T3.2 实测验证徽章 + T3.4 版本快照/回滚 ----
const probeMap = ref({})           // template_id -> {badge, verified, note, created_at}
const probingId = ref('')
const upgradeHint = ref('')        // 能力指纹升级提示（可用更高能力重新生成）
const snapshotsMap = ref({})       // template_id -> [{snapshot_id, kind, note, created_at}]
const snapshottingId = ref('')
const rollingBackId = ref('')

const ARCH_LABEL = { SD15: 'SD1.5', DiT: 'DiT（Flux/SD3/Wan）', Video: '视频' }

function archLabel(a) { return ARCH_LABEL[a] || a || 'SD1.5' }
function badgeText(b) { return { verified: '实测通过', failed: '实测失败', pending: '未实测' }[b] || '未实测' }

// ---- 参考图生成工作流（统一配置入口：生成页只读引用，不在生成现场选择/粘贴）----
const refWfOptions = ref([])      // 可选来源：内置 + 已导入模板（带 raw 才可选）
const refWfSel = ref('builtin')   // 当前选中：builtin / <template_id> / custom（历史自定义）
const refWfSaving = ref(false)
const refWfAnalysis = ref(null)   // 当前工作流的识别结果（模板/底模/采样/LoRA/节点）

function selToKey(sel) {
  const s = sel || {}
  if (s.source === 'template' && s.template_id) return s.template_id
  if (s.source === 'custom') return '__custom__'
  return 'builtin'
}

async function loadRefWorkflow() {
  try {
    const [a, b] = await Promise.all([listReferenceWorkflows(), getReferenceWorkflow()])
    refWfOptions.value = a.options || []
    refWfSel.value = selToKey(a.current || b.selection)
    refWfAnalysis.value = b.analysis || null
    // 历史自定义选择不在 options 里：补一项以免下拉显示为空
    if (refWfSel.value === '__custom__' && !refWfOptions.value.some((o) => o.id === '__custom__')) {
      refWfOptions.value = [...refWfOptions.value, { id: '__custom__', name: '自定义工作流（历史配置）', has_raw: true }]
    }
  } catch (e) {
    ElMessage.error('参考图工作流配置加载失败：' + (e.message || e))
  }
}

async function onRefWfChange() {
  if (refWfSaving.value) return
  refWfSaving.value = true
  try {
    const setting = refWfSel.value === 'builtin'
      ? { source: 'builtin' }
      : refWfSel.value === '__custom__'
        ? null  // 历史自定义无法在此重建：提示改回其他选项
        : { source: 'template', template_id: refWfSel.value }
    if (!setting) {
      ElMessage.warning('历史自定义工作流请重新选择一个模板或内置工作流')
      return
    }
    await saveReferenceWorkflow(setting)
    await loadRefWorkflow()
    ElMessage.success('已应用参考图生成工作流（生成页将使用它）')
  } catch (e) {
    ElMessage.error('保存失败：' + (e.message || e))
  } finally {
    refWfSaving.value = false
  }
}

function refNodeSummary(a) {
  if (!a || !a.nodes) return ''
  return a.nodes.map((n) => n.class_type).join(' / ')
}

function loadSample() {
  jsonText.value = JSON.stringify(SAMPLE, null, 2)
  ElMessage.info('已载入示例工作流（ComfyUI API 格式）')
}

// 归一化：ComfyUI 导出有 UI 格式({nodes:[...]}) 与 API 格式({prompt:{id:{...}}}) 两种，
// 后端 import_workflow 期望 API 格式（{node_id:{class_type,inputs}}）。这里做兼容转换。
function normalizeComfy(raw) {
  if (raw && raw.prompt && typeof raw.prompt === 'object') return raw.prompt
  if (raw && Array.isArray(raw.nodes)) {
    const out = {}
    raw.nodes.forEach((n) => {
      out[String(n.id)] = { class_type: n.type, inputs: n.inputs || {} }
    })
    return out
  }
  return raw
}

async function doImportFromText(text) {
  importing.value = true
  importResult.value = null
  testResult.value = null
  try {
    const raw = JSON.parse(text)
    const comfyJson = normalizeComfy(raw)
    const r = await importTemplate(taskType.value, comfyJson)
    importResult.value = r
    ElMessage.success('模板已注册进 P0 映射：' + r.template_id)
    await loadTemplates()
    await loadRefWorkflow()
  } catch (e) {
    ElMessage.error('导入失败: ' + (e.message || e))
  } finally {
    importing.value = false
  }
}

function onImport() {
  if (!jsonText.value.trim()) {
    ElMessage.warning('请先粘贴或拖入工作流 JSON')
    return
  }
  doImportFromText(jsonText.value)
}

function onFileSelect(e) {
  const file = e.target.files?.[0]
  if (!file) return
  readFile(file)
}

function readFile(file) {
  if (!file) return
  if (file.type && !file.type.includes('json') && !file.name.endsWith('.json')) {
    ElMessage.warning('请上传 JSON 格式的工作流文件')
    return
  }
  const reader = new FileReader()
  reader.onload = (ev) => {
    jsonText.value = ev.target.result
    ElMessage.success(`已读取文件：${file.name}`)
    doImportFromText(jsonText.value)
  }
  reader.onerror = () => ElMessage.error('读取文件失败')
  reader.readAsText(file)
}

function onDragOver(e) {
  e.preventDefault()
  isDragging.value = true
}
function onDragLeave(e) {
  e.preventDefault()
  isDragging.value = false
}
function onDrop(e) {
  e.preventDefault()
  isDragging.value = false
  const file = e.dataTransfer.files?.[0]
  if (file) {
    readFile(file)
    return
  }
  const text = e.dataTransfer.getData('text/plain')
  if (text) {
    jsonText.value = text
    ElMessage.success('已拖入 JSON 文本')
    doImportFromText(text)
  }
}

async function loadTemplates() {
  loadingTpl.value = true
  try {
    templates.value = await listUserTemplates()
  } catch (e) {
    templates.value = []
    ElMessage.error('加载模板列表失败: ' + (e.message || e))
  } finally {
    loadingTpl.value = false
  }
  loadAllProbes()
  onUpgradeCheck()
}

async function loadAllProbes() {
  // T3.2：按已注册模板批量读取最近一次实测徽章
  for (const t of templates.value) {
    try {
      const p = await getTemplateProbe(t.template_id)
      if (p) probeMap.value[t.template_id] = p
    } catch (e) { /* 忽略单项失败 */ }
  }
}

async function onUpgradeCheck() {
  // T3.2：能力指纹升级检测（新权重/新显卡/新节点 → 提示可用更高能力重新生成）
  try {
    const r = await checkCapabilityUpgrade()
    upgradeHint.value = r && r.upgraded ? '检测到环境能力升级（新权重/显卡/节点），可用更高能力重新生成模板产物' : ''
  } catch (e) { upgradeHint.value = '' }
}

async function onProbe(tid) {
  // T3.2：真实跑最小 probe（16 步小图），成功/失败均落库并前端可见
  probingId.value = tid
  try {
    const r = await runTemplateProbe(tid)
    probeMap.value[tid] = { badge: r.badge, verified: r.verified, note: r.note, fingerprint: r.fingerprint }
    const okBadge = r.badge === 'verified'
    if (okBadge) ElMessage.success('实测通过：' + r.note)
    else ElMessage.warning('实测未通过：' + r.note)
  } catch (e) {
    ElMessage.error('实测验证失败: ' + (e.message || e))
  } finally {
    probingId.value = ''
  }
}

async function loadSnapshots(tid) {
  // T3.4：读取某模板快照时间线
  try {
    snapshotsMap.value[tid] = await listTemplateSnapshots(tid)
  } catch (e) {
    snapshotsMap.value[tid] = []
  }
}

async function onSnapshot(tid) {
  // T3.4：为当前模板建版本快照
  snapshottingId.value = tid
  try {
    const r = await snapshotTemplate(tid)
    ElMessage.success('已生成快照：' + r.snapshot_id)
    await loadSnapshots(tid)
  } catch (e) {
    ElMessage.error('快照失败: ' + (e.message || e))
  } finally {
    snapshottingId.value = ''
  }
}

async function onRollback(tid, snapId) {
  // T3.4：回滚到指定快照（写回 user_custom，无需重启后端；触发 T1.3 mtime 缓存失效）
  rollingBackId.value = tid + ':' + snapId
  try {
    const r = await rollbackTemplate(tid, snapId)
    if (r && r.rolled_back) {
      ElMessage.success('已回滚到快照 ' + snapId)
      await loadTemplates()
    } else {
      ElMessage.error('回滚失败：' + ((r && r.reason) || '未知'))
    }
  } catch (e) {
    ElMessage.error('回滚失败: ' + (e.message || e))
  } finally {
    rollingBackId.value = ''
  }
}

function fmtTs(ts) {
  if (!ts) return ''
  const d = new Date(Number(ts) * 1000)
  if (isNaN(d.getTime())) return String(ts)
  const p = (n) => (n < 10 ? '0' + n : '' + n)
  return p(d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + p(d.getHours()) + ':' + p(d.getMinutes())
}

async function onTest(tid) {
  testingId.value = tid
  testResult.value = null
  try {
    const r = await testUserTemplate(tid)
    testResult.value = r
    ElMessage.success('校验通过：' + r.template_id + ' · 节点数 ' + r.node_count)
  } catch (e) {
    ElMessage.error('校验失败: ' + (e.message || e))
  } finally {
    testingId.value = ''
  }
}

function toggleExpand(tid) {
  expandedTpl.value = expandedTpl.value === tid ? null : tid
}

function taskLabel(tid) {
  return TASK_META[tid]?.label || tid
}

function taskScope(tid) {
  return TASK_META[tid]?.scope || ''
}

function taskDesc(tid) {
  return TASK_META[tid]?.desc || ''
}

function shortPath(p) {
  if (!p) return ''
  const parts = p.split(/[\\/]/)
  return '...' + (parts.length > 3 ? parts.slice(-3).join('/') : p)
}

function schemaDetail(schema) {
  if (!schema) return []
  return Object.entries(schema).map(([k, v]) => ({ name: k, type: v?.type || 'string', required: !!v?.required }))
}

onMounted(() => {
  loadTemplates()
  loadRefWorkflow()
})
</script>

<template>
  <div class="tmpl-editor">
    <!-- T3.2 能力指纹升级提示（新权重/显卡/节点 → 可用更高能力重新生成）-->
    <div v-if="upgradeHint" class="te-upgrade-hint">
      <span class="te-upgrade-icon">⚡</span>
      <span>{{ upgradeHint }}</span>
    </div>

    <!-- ③ 参考图生成工作流（统一配置入口：角色卡/资产页的一键生成都使用这里选定的工作流）-->
    <div class="te-refwf">
      <div class="te-sec-h">③ 参考图生成工作流</div>
      <div class="te-refwf-row">
        <span class="te-refwf-k">选择工作流</span>
        <el-select v-model="refWfSel" size="small" style="min-width:260px" :loading="refWfSaving" @change="onRefWfChange">
          <el-option
            v-for="o in refWfOptions" :key="o.id" :value="o.id"
            :label="o.name + (o.source === 'template' && !o.has_raw ? '（无原始工作流，不可选）' : '')"
            :disabled="o.source === 'template' && !o.has_raw" />
        </el-select>
        <span class="muted">选中即保存；兼容文生图/图生图/checkpoint/unet/LoRA（后端自动识别）</span>
      </div>
      <div v-if="refWfAnalysis && !refWfAnalysis.error" class="te-refwf-analysis">
        <span>模板 {{ refWfAnalysis.template_name }}</span>
        <el-tag size="small" type="info">{{ refWfAnalysis.mode }}</el-tag>
        <span v-if="refWfAnalysis.model">底模 {{ refWfAnalysis.model.type }} / {{ refWfAnalysis.model.name || '自动' }}</span>
        <span v-if="refWfAnalysis.sampler">采样 {{ refWfAnalysis.sampler.class_type }} · steps {{ refWfAnalysis.sampler.steps }} · cfg {{ refWfAnalysis.sampler.cfg }}</span>
        <span v-if="refWfAnalysis.size">尺寸 {{ refWfAnalysis.size.width || '-' }}×{{ refWfAnalysis.size.height || '-' }}</span>
        <span v-if="refWfAnalysis.loras && refWfAnalysis.loras.length">LoRA {{ refWfAnalysis.loras.map((l) => l.name).join('、') }}</span>
        <span v-if="refNodeSummary(refWfAnalysis)" class="muted">节点：{{ refNodeSummary(refWfAnalysis) }}</span>
      </div>
      <div v-else-if="refWfAnalysis && refWfAnalysis.error" class="te-refwf-err">当前工作流无法识别：{{ refWfAnalysis.error }}</div>
    </div>

    <div class="te-grid">
      <!-- 左：导入区 -->
      <div class="te-col">
        <div class="te-sec-h">① 导入 ComfyUI 工作流</div>
        <div class="field">
          <label>注册为 task_type（同名覆盖 P0 系统模板）</label>
          <el-select v-model="taskType" style="width:100%">
            <el-option v-for="t in taskTypeOptions" :key="t.value" :label="t.label" :value="t.value" />
          </el-select>
          <div class="te-hint">
            当前选择：<strong>{{ taskLabel(taskType) }}</strong> — {{ taskScope(taskType) }}。{{ taskDesc(taskType) }}
          </div>
        </div>

        <div class="field">
          <div class="te-row-between">
            <label>工作流 JSON（仅支持 ComfyUI API / Prompt 格式）</label>
            <div class="te-row-actions">
              <input ref="fileInput" type="file" accept=".json,application/json" id="tmpl-file-input" style="display:none" @change="onFileSelect" />
              <button class="sp-btn" @click="$refs.fileInput?.click()">选择文件</button>
              <button class="sp-btn" @click="loadSample">载入示例</button>
            </div>
          </div>

          <div
            class="te-dropzone"
            :class="{ dragging: isDragging }"
            @dragover.prevent="onDragOver"
            @dragleave.prevent="onDragLeave"
            @drop.prevent="onDrop"
          >
            <textarea
              ref="jsonArea"
              v-model="jsonText"
              spellcheck="false"
              class="te-json"
              placeholder="把 ComfyUI 的 API 格式工作流 JSON 粘贴到这里，或直接把 .json 文件拖入此区域。注意：不支持 UI 画布格式（带 nodes/links/widgets_values）。导出时请右键 → Save (API Format)。"
            ></textarea>
            <div class="te-drop-hint">
              <span class="te-drop-icon">⬇</span>
              支持拖拽 .json 文件 / 文本到此处
            </div>
          </div>

          <div class="te-format-hint muted">
            提示：ComfyUI 画布直接 Save 出来的是 UI 格式，导入会失败。请右键 → Save (API Format) 后再拖入。
          </div>
        </div>

        <el-button type="primary" :loading="importing" @click="onImport">
          {{ importing ? '解析注册中…' : '解析并注册为语义模板' }}
        </el-button>

        <div v-if="importResult" class="te-result">
          <div class="te-r-head">✓ 注册成功</div>
          <div class="te-r-line">
            <span class="te-r-k">模板 ID</span>
            <code>{{ importResult.template_id }}</code>
            <span class="te-badge" :class="{ ok: importResult.usable_by_director }">
              {{ importResult.usable_by_director ? '导演链路可用' : '导演链路不可见' }}
            </span>
            <span v-if="importResult.architecture" class="te-badge arch">{{ archLabel(importResult.architecture) }}</span>
          </div>
          <div class="te-r-line">
            <span class="te-r-k">落盘路径</span>
            <code class="muted">{{ shortPath(importResult.path) }}</code>
          </div>
          <div class="te-r-line">
            <span class="te-r-k">节点数</span>
            <code>{{ importResult.node_count }}</code>
          </div>
          <div class="te-r-sub">
            自动识别占位符（{{ (importResult.detected_placeholders || []).length }}）：
          </div>
          <div class="te-chips">
            <span v-for="p in (importResult.detected_placeholders || [])" :key="p" class="te-chip">{{ p }}</span>
            <span v-if="!(importResult.detected_placeholders || []).length" class="muted">无（未识别到标准字段）</span>
          </div>
        </div>
      </div>

      <!-- 右：已注册模板列表 -->
      <div class="te-col">
        <div class="te-sec-h">② 已注册的用户模板（user_custom）</div>
        <div v-loading="loadingTpl">
          <div v-if="!templates.length" class="te-empty muted">暂无已注册模板。在左侧导入一个吧。</div>

          <div v-for="t in templates" :key="t.template_id" class="te-tpl-card" :class="{ expanded: expandedTpl === t.template_id }">
            <div class="te-tpl-h" @click="toggleExpand(t.template_id)">
              <div class="te-tpl-title">
                <span class="te-tpl-label">{{ taskLabel(t.template_id) }}</span>
                <code class="te-tpl-id">{{ t.template_id }}</code>
              </div>
              <div class="te-tpl-badges">
                <span class="te-badge">{{ t.node_count }} 节点</span>
                <span v-if="t.architecture" class="te-badge arch">{{ archLabel(t.architecture) }}</span>
                <span class="te-badge" :class="{ ok: t.usable_by_director, warn: !t.usable_by_director }">
                  {{ t.usable_by_director ? '导演链路可用' : '导演链路不可见' }}
                </span>
                <span
                  v-if="probeMap[t.template_id]"
                  class="te-badge"
                  :class="{ ok: probeMap[t.template_id].badge === 'verified', warn: probeMap[t.template_id].badge === 'failed' }">
                  实测：{{ badgeText(probeMap[t.template_id].badge) }}
                </span>
              </div>
            </div>

            <div class="te-tpl-scope">{{ taskScope(t.template_id) }}</div>

            <div class="te-tpl-row">
              <span class="te-tpl-k">节点类型：</span>
              <span v-if="(t.class_types || []).length" class="te-class-types">
                {{ (t.class_types || []).slice(0, 6).join(' · ') }}
                <span v-if="(t.class_types || []).length > 6" class="muted">+{{ (t.class_types || []).length - 6 }}</span>
              </span>
              <span v-else class="muted">—</span>
            </div>

            <div class="te-tpl-row">
              <span class="te-tpl-k">占位符：</span>
              <div class="te-chips">
                <span v-for="p in (t.placeholders || [])" :key="p" class="te-chip ghost" :title="(t.placeholder_schema || {})[p]?.description">
                  {{ p }}
                </span>
                <span v-if="!(t.placeholders || []).length" class="muted">无占位符（导演无法注入参数）</span>
              </div>
            </div>

            <div v-if="expandedTpl === t.template_id" class="te-tpl-detail">
              <div class="te-tpl-desc">{{ taskDesc(t.template_id) }}</div>

              <!-- T3.2 实测徽章 note -->
              <div v-if="probeMap[t.template_id]" class="te-probe-note"
                   :class="{ ok: probeMap[t.template_id].badge === 'verified', bad: probeMap[t.template_id].badge === 'failed' }">
                <span class="te-probe-note-k">实测结果：</span>
                <span>{{ probeMap[t.template_id].note || badgeText(probeMap[t.template_id].badge) }}</span>
              </div>

              <div v-if="(t.placeholder_schema || {}) && Object.keys(t.placeholder_schema || {}).length" class="te-schema">
                <div class="te-schema-h">占位符 schema</div>
                <div v-for="s in schemaDetail(t.placeholder_schema)" :key="s.name" class="te-schema-row">
                  <code class="te-schema-name">{{ s.name }}</code>
                  <span class="te-schema-type">{{ s.type }}</span>
                  <span v-if="s.required" class="te-schema-required">必填</span>
                </div>
              </div>

              <!-- T3.4 版本快照 + 回滚 -->
              <div class="te-snapshots">
                <div class="te-schema-h">版本快照（{{ (snapshotsMap[t.template_id] || []).length }}）</div>
                <div v-if="!(snapshotsMap[t.template_id] || []).length" class="muted">暂无快照，点击下方「保存快照」建立基准。</div>
                <div v-for="s in (snapshotsMap[t.template_id] || [])" :key="s.snapshot_id" class="te-snap-row">
                  <code class="te-snap-id">{{ s.snapshot_id.slice(0, 8) }}</code>
                  <span class="te-snap-kind">{{ s.kind }}</span>
                  <span class="te-snap-note muted">{{ s.note || '—' }}</span>
                  <span class="te-snap-ts muted">{{ fmtTs(s.created_at) }}</span>
                  <button class="sp-btn ghost" :disabled="rollingBackId === t.template_id + ':' + s.snapshot_id"
                          @click="onRollback(t.template_id, s.snapshot_id)">
                    {{ rollingBackId === t.template_id + ':' + s.snapshot_id ? '回滚中…' : '回滚' }}
                  </button>
                </div>
              </div>

              <div class="te-tpl-path muted" title="{{ t.path }}">路径：{{ shortPath(t.path) }}</div>
            </div>

            <div class="te-tpl-actions">
              <button class="sp-btn" :disabled="testingId === t.template_id" @click="onTest(t.template_id)">
                {{ testingId === t.template_id ? '校验中…' : '验证可用' }}
              </button>
              <button class="sp-btn" :disabled="probingId === t.template_id" @click="onProbe(t.template_id)">
                {{ probingId === t.template_id ? '实测中…' : '实测验证' }}
              </button>
              <button class="sp-btn ghost" :disabled="snapshottingId === t.template_id"
                      @click="onSnapshot(t.template_id); loadSnapshots(t.template_id)">
                {{ snapshottingId === t.template_id ? '快照中…' : '保存快照' }}
              </button>
              <button class="sp-btn ghost" @click="toggleExpand(t.template_id)">
                {{ expandedTpl === t.template_id ? '收起详情' : '查看详情' }}
              </button>
            </div>
          </div>
        </div>

        <div v-if="testResult" class="te-result">
          <div class="te-r-head">✓ 校验通过：{{ testResult.template_id }}</div>
          <div class="te-r-line"><span class="te-r-k">节点数</span><code>{{ testResult.node_count }}</code></div>
          <pre class="te-test-json">{{ JSON.stringify(testResult.schema, null, 2) }}</pre>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.tmpl-editor { color: var(--txt); }
/* ③ 参考图生成工作流配置块 */
.te-refwf { border: 1px solid var(--line); border-radius: 10px; background: var(--card-2); padding: 12px 14px; margin-bottom: 16px; display: flex; flex-direction: column; gap: 8px; }
.te-refwf-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.te-refwf-k { font-size: 12px; color: var(--sub); white-space: nowrap; }
.te-refwf-analysis { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; font-size: 12px; color: var(--txt); background: var(--bg-2); border-radius: 8px; padding: 8px 10px; }
.te-refwf-err { font-size: 12px; color: #f87171; background: rgba(248,113,113,.08); border: 1px solid rgba(248,113,113,.35); border-radius: 8px; padding: 8px 10px; }
/* 左宽右窄：导入区需要放 JSON 编辑器和按钮行 */
.te-grid { display: grid; grid-template-columns: 1.4fr 1fr; gap: 20px; align-items: start; }
.te-col { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.te-sec-h { font-size: 13px; font-weight: 700; color: var(--txt); margin-bottom: 4px; }
.field { display: flex; flex-direction: column; gap: 8px; }
.field label { font-size: 12px; color: var(--sub); line-height: 1.4; }
.te-hint { font-size: 12px; color: var(--sub); line-height: 1.5; padding: 8px 10px; background: var(--card-2); border-radius: 8px; border: 1px solid var(--line); }
.te-row-between { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.te-row-actions { display: flex; gap: 8px; flex-shrink: 0; }
/* 拖放区：独立块，清晰边框，文本区占满 */
.te-dropzone {
  display: flex;
  flex-direction: column;
  gap: 6px;
  border: 1px dashed var(--line);
  border-radius: 10px;
  padding: 8px;
  background: var(--bg-2);
  transition: border-color .15s, box-shadow .15s;
}
.te-dropzone.dragging { border-color: var(--pur); box-shadow: 0 0 0 2px rgba(139,92,246,.25); background: rgba(139,92,246,.06); }
.te-json {
  background: var(--card);
  color: var(--txt);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 10px 12px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  line-height: 1.55;
  min-height: 260px;
  height: 320px;
  resize: vertical;
  box-sizing: border-box;
  width: 100%;
}
.te-json:focus { outline: none; border-color: var(--pur); }
.te-drop-hint {
  align-self: center;
  font-size: 11px;
  color: var(--sub);
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 0;
}
.te-drop-icon { font-size: 14px; opacity: .7; }
.te-format-hint { font-size: 11px; color: var(--sub); line-height: 1.4; padding-left: 4px; }
.sp-btn { border: 1px solid var(--line); background: var(--card); color: var(--txt); border-radius: 8px; padding: 5px 14px; cursor: pointer; font-size: 12px; transition: background .12s; }
.sp-btn:hover { background: var(--card-2); border-color: var(--pur); }
.sp-btn:disabled { opacity: .5; cursor: not-allowed; }
.sp-btn.ghost { background: transparent; }
.te-result { margin-top: 10px; border: 1px solid rgba(74,222,128,.4); background: rgba(74,222,128,.07); border-radius: 10px; padding: 12px; }
.te-r-head { font-size: 12.5px; color: #4ade80; font-weight: 700; margin-bottom: 8px; }
.te-r-line { font-size: 12px; margin-bottom: 6px; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.te-r-k { color: var(--sub); min-width: 58px; }
.te-r-sub { font-size: 12px; color: var(--sub); margin: 10px 0 6px; }
.te-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.te-chip { font-size: 11px; padding: 2px 8px; border-radius: 6px; background: var(--pur); color: #fff; }
.te-chip.ghost { background: var(--bg-2); color: var(--sub); border: 1px solid var(--line); }
.te-empty { padding: 20px 0; }

/* 右侧模板卡片 */
.te-tpl-card { background: var(--card-2); border: 1px solid var(--line); border-radius: 10px; padding: 12px; margin-bottom: 10px; cursor: pointer; transition: border-color .12s, background .12s; }
.te-tpl-card:hover { border-color: var(--pur); background: var(--card); }
.te-tpl-card.expanded { border-color: var(--pur); }
.te-tpl-h { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; margin-bottom: 6px; }
.te-tpl-title { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.te-tpl-label { font-size: 14px; font-weight: 700; color: var(--txt); }
.te-tpl-id { font-size: 11px; color: var(--sub); }
.te-tpl-badges { display: flex; gap: 6px; flex-wrap: wrap; flex-shrink: 0; }
.te-badge { font-size: 11px; padding: 2px 8px; border-radius: 6px; background: var(--sub); color: #fff; }
.te-badge.ok { background: rgba(74,222,128,.85); color: #052e16; }
.te-badge.warn { background: rgba(251,191,36,.85); color: #451a03; }
.te-tpl-scope { font-size: 11px; color: var(--sub); margin-bottom: 8px; }
.te-tpl-row { font-size: 12px; margin-bottom: 6px; display: flex; gap: 6px; line-height: 1.5; }
.te-tpl-k { color: var(--sub); white-space: nowrap; }
.te-class-types { color: var(--txt); word-break: break-word; }
.te-tpl-detail { margin-top: 10px; padding-top: 10px; border-top: 1px dashed var(--line); }
.te-tpl-desc { font-size: 12px; color: var(--sub); line-height: 1.5; margin-bottom: 10px; }
.te-schema { background: var(--bg-2); border-radius: 8px; padding: 10px; margin-bottom: 8px; }
.te-schema-h { font-size: 11px; color: var(--sub); margin-bottom: 6px; }
.te-schema-row { display: flex; align-items: center; gap: 8px; margin-bottom: 4px; font-size: 12px; }
.te-schema-name { color: var(--txt); }
.te-schema-type { color: var(--sub); }
.te-schema-required { font-size: 10px; color: #f87171; border: 1px solid rgba(248,113,113,.4); border-radius: 4px; padding: 0 4px; }
.te-tpl-path { font-size: 11px; word-break: break-all; }
.te-tpl-actions { display: flex; gap: 8px; margin-top: 12px; }
.te-test-json { max-height: 200px; overflow: auto; white-space: pre-wrap; word-break: break-all; background: var(--bg-2); border-radius: 8px; padding: 10px; font-size: 11px; color: var(--sub); font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; margin-top: 8px; }
code { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
.muted { color: var(--sub); font-size: 12px; }
@media (max-width: 1100px) {
  .te-grid { grid-template-columns: 1fr; }
  .te-row-between { gap: 8px; }
}
@media (max-width: 480px) {
  .te-row-actions { width: 100%; justify-content: flex-end; }
  .te-tpl-h { flex-direction: column; }
}
</style>

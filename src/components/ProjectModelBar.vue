<script setup>
// 顶部全局创作模型条（2026-09-18 重构）
// - 资产初始化（stage='create'）展示完整条：在线/本地创作切换 + 在线 LLM/生图 或 本地 LLM/ComfyUI 模板
// - 其他 stage（planning/video/img）保持原「平台 + 模型」简洁选择
// - 所有模型选择统一收口到本组件：扩写/九域/提取/参考图生成一律从顶部全局配置读取，
//   页面内其他模型下拉/切换已删除（Assets.vue / ReferenceGenPanel 不再各自选模型）
import { ref, computed, watch, onMounted } from 'vue'
import { usePersistedState } from '../composables/usePersist'
import { useCreateMode } from '../composables/useCreateMode'
import { getLocalModels, t2iOnlineProviders, t2iOnlineModels, listReferenceWorkflows, saveReferenceWorkflow } from '../api'

const props = defineProps({
  stage: { type: String, required: true }, // 'create' | 'planning' | 'video' | 'img'
})

const STAGE_LABELS = { create: '创作', planning: '策划', video: '视频', img: '图像' }
const stageLabel = computed(() => STAGE_LABELS[props.stage] || props.stage)
const isCreate = computed(() => props.stage === 'create')

// 全局创作模式：online 在线创作 / local 本地创作（持久化单例，全站共享）
const { mode } = useCreateMode()

// 平台选项（与 Settings 对齐）
const providerOptions = [
  { key: 'siliconflow', name: '硅基流动', note: 'DeepSeek / Qwen 等开源模型' },
  { key: 'volcano', name: '火山引擎', note: '豆包系列模型' },
  { key: 'dashscope', name: '阿里百炼', note: '通义千问系列' },
  { key: 'hunyuan', name: '腾讯混元', note: '混元大模型' },
  { key: 'openai', name: 'OpenAI 兼容', note: '自定义 API 地址' },
]
const currentProviderNote = computed(() => {
  const p = providerOptions.find(x => x.key === provider.value)
  return p ? p.note : ''
})

// 各平台默认 API 地址
const DEFAULT_BASE = {
  siliconflow: 'https://api.siliconflow.cn/v1',
  volcano: 'https://ark.cn-beijing.volces.com/api/v3',
  dashscope: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
  hunyuan: 'https://api.hunyuan.cloud.tencent.com/v1',
  openai: 'https://api.openai.com/v1',
}

// ── 全局 Settings ──
const settings = usePersistedState('wn_settings', {})

const cfg = computed(() => {
  const ms = settings.modelSettings
  if (!ms || !ms[props.stage]) return { provider: '', baseUrl: '', apiKey: '', model: '' }
  const sec = ms[props.stage]
  return {
    provider: sec.online?.provider || sec.provider || '',
    baseUrl: sec.online?.baseUrl || '',
    apiKey: sec.online?.apiKey || '',
    model: sec.online?.model || '',
  }
})

// 确保 modelSettings 及当前 stage 小节存在，返回该小节（原地修改由 usePersistedState 深度 watch 自动持久化）
function ensureStageSection() {
  if (!settings.modelSettings) settings.modelSettings = {}
  if (!settings.modelSettings[props.stage]) {
    settings.modelSettings[props.stage] = { provider: 'local', local: {}, online: {} }
  }
  const sec = settings.modelSettings[props.stage]
  if (!sec.online) sec.online = {}
  if (!sec.local) sec.local = {}
  return sec
}

// ── 在线 LLM（文本大模型）──
const provider = computed({
  get: () => cfg.value.provider,
  set: (v) => {
    const sec = ensureStageSection()
    const oldVal = sec.online.provider
    sec.online.provider = v
    sec.provider = v
    const cur = sec.online.baseUrl || ''
    const oldDefault = DEFAULT_BASE[oldVal] || ''
    const newDefault = DEFAULT_BASE[v] || ''
    if (!cur || cur === oldDefault) sec.online.baseUrl = newDefault
    sec.online.model = ''
  },
})

const modelText = ref(cfg.value.model || '')
watch(() => cfg.value.model, (v) => {
  if (modelText.value !== v) modelText.value = v || ''
})

const model = computed({
  get: () => modelText.value,
  set: (v) => {
    modelText.value = v || ''
    const sec = ensureStageSection()
    sec.online.model = v || ''
    if (v && provider.value) recordRecentModel(provider.value, v)
  },
})

// ── 最近使用模型（LLM）──
const recentModels = usePersistedState('wn_recent_models_' + props.stage, {})
function recordRecentModel(prov, mod) {
  if (!prov || !mod) return
  const cur = recentModels[prov] || []
  const next = [mod, ...cur.filter(x => x !== mod)].slice(0, 6)
  recentModels[prov] = next
}

const modelGroups = computed(() => {
  const recent = (recentModels[provider.value] || [])
  const rest = []
  if (modelText.value && !recent.includes(modelText.value)) {
    rest.push(modelText.value)
  }
  return { recent, rest }
})

// ── 在线生图模型（文生图 / 图生图，持久化到 settings.modelSettings.create.online.t2i）──
const imgProviders = ref([])
const imgProviderOptions = computed(() => {
  let list = imgProviders.value || []
  if (t2iProvider.value && !list.find((p) => p.key === t2iProvider.value)) {
    list = [{ key: t2iProvider.value, name: t2iProvider.value }, ...list]
  }
  return list
})
const imgModels = ref([])
const imgLoading = ref(false)
const imgNote = ref('')

const t2iProvider = computed({
  get: () => ensureStageSection().online.t2i?.provider || '',
  set: (v) => {
    const sec = ensureStageSection()
    if (!sec.online.t2i) sec.online.t2i = {}
    sec.online.t2i.provider = v || ''
    sec.online.t2i.model = ''
    imgModels.value = []
    if (v) loadImgModels()
  },
})
const t2iModel = computed({
  get: () => ensureStageSection().online.t2i?.model || '',
  set: (v) => {
    const sec = ensureStageSection()
    if (!sec.online.t2i) sec.online.t2i = {}
    sec.online.t2i.model = v || ''
  },
})

async function loadImgProviders() {
  try {
    const r = await t2iOnlineProviders()
    imgProviders.value = r.providers || []
    if (!t2iProvider.value && imgProviders.value.length) {
      const sec = ensureStageSection()
      if (!sec.online.t2i) sec.online.t2i = {}
      sec.online.t2i.provider = imgProviders.value[0].key
      loadImgModels()
    } else if (t2iProvider.value) {
      loadImgModels()
    }
  } catch (_) { imgNote.value = '生图平台列表拉取失败，请手动输入' }
}
async function loadImgModels() {
  if (!t2iProvider.value) { imgModels.value = []; return }
  imgLoading.value = true
  imgNote.value = ''
  try {
    const r = await t2iOnlineModels({ provider: t2iProvider.value })
    let list = r.models || []
    if (t2iModel.value && !list.includes(t2iModel.value)) list = [t2iModel.value, ...list]
    imgModels.value = list
    if (!t2iModel.value && list.length) t2iModel.value = list[0]
  } catch (_) { imgModels.value = []; imgNote.value = '模型列表拉取失败，请手动输入' }
  finally { imgLoading.value = false }
}

// ── 本地创作：本地 LLM（Ollama）──
const localModels = ref(['qwen2.5:7b'])
const localModel = computed({
  get: () => ensureStageSection().local.model || '',
  set: (v) => {
    const sec = ensureStageSection()
    sec.local.model = v || ''
  },
})
async function loadLocalModels() {
  try {
    const models = await getLocalModels()
    if (Array.isArray(models) && models.length) {
      localModels.value = models
      if (!localModel.value && models.length) localModel.value = models[0]
    }
  } catch (_) { /* 保持静态 fallback */ }
}

// ── 本地创作：ComfyUI 模板选择（写后端 settings.reference.workflow，参考图生成即用）──
const templateOptions = ref([])
const templateNote = ref('')
const templateCurrent = ref('') // 当前选中模板 id（'' = builtin）
async function loadTemplates() {
  try {
    const r = await listReferenceWorkflows()
    templateOptions.value = (r.options || []).filter((o) => o.has_raw)
    const cur = r.current || {}
    templateCurrent.value = cur.source === 'template' ? (cur.template_id || '') : 'builtin'
  } catch (e) {
    templateNote.value = '模板列表加载失败：' + (e.message || e)
  }
}
async function changeTemplate(id) {
  const opt = templateOptions.value.find((o) => o.id === id)
  if (!opt) return
  templateNote.value = ''
  try {
    const setting = opt.source === 'template'
      ? { source: 'template', template_id: opt.id }
      : { source: 'builtin' }
    await saveReferenceWorkflow(setting)
    templateCurrent.value = id
    templateNote.value = '已切换工作流：' + opt.name
  } catch (e) {
    templateNote.value = '保存失败：' + (e.message || e)
  }
}

// 切换创作模式：本地 → 拉本地模型与模板；在线 → 拉生图平台
watch(() => mode.value, (v) => {
  if (!isCreate.value) return
  if (v === 'local') {
    loadLocalModels()
    loadTemplates()
  } else {
    if (!imgProviders.value.length) loadImgProviders()
  }
})

// ── LLM 模型列表加载（在线文本模型）──
const modelsLoading = ref(false)
const modelsNote = ref('')
const fetchedModels = ref([])

async function refreshModels() {
  if (!provider.value) return
  modelsLoading.value = true
  modelsNote.value = ''
  try {
    const isLlm = props.stage === 'create' || props.stage === 'planning'
    const url = isLlm ? '/api/v1/llm/online/models' : '/api/v1/t2i/online/models'
    const r = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        provider: provider.value,
        apiBase: cfg.value.baseUrl || '',
        apiKey: cfg.value.apiKey || '',
      }),
    })
    const j = await r.json()
    if (j.code === 0 && j.data && j.data.models && j.data.models.length) {
      fetchedModels.value = j.data.models
      if (j.data.note) modelsNote.value = j.data.note
    } else {
      modelsNote.value = '该平台暂未提供模型列表，请手动输入模型名'
    }
  } catch {
    modelsNote.value = '模型列表拉取失败，请手动输入模型名'
  } finally {
    modelsLoading.value = false
  }
}

watch(provider, (v) => {
  fetchedModels.value = []
  modelsNote.value = ''
  if (v) refreshModels()
})

watch(() => cfg.value.provider, (v) => {
  if (v && !fetchedModels.value.length) refreshModels()
}, { immediate: true })

const allModelGroups = computed(() => {
  const recent = (recentModels[provider.value] || []).filter(m => m)
  const fetched = fetchedModels.value || []
  const fetchedSet = new Set(fetched)
  const cur = modelText.value
  if (cur && !recent.includes(cur) && !fetchedSet.has(cur)) {
    fetchedSet.add(cur)
    fetched.unshift(cur)
  }
  const rest = fetched.filter(m => !recent.includes(m))
  return { recent, rest }
})

// 初始加载（仅 create 模式需要）
onMounted(() => {
  if (!isCreate.value) return
  if (mode.value === 'local') {
    loadLocalModels()
    loadTemplates()
  } else {
    loadImgProviders()
  }
})
</script>

<template>
  <div class="model-bar" :class="{ 'create-bar': isCreate }">
    <template v-if="!isCreate">
      <span class="bar-label">{{ stageLabel }} 模型</span>
      <div class="bar-field">
        <span class="field-label">平台</span>
        <el-select v-model="provider" placeholder="选择平台" size="small" style="width:150px">
          <el-option v-for="p in providerOptions" :key="p.key" :label="p.name" :value="p.key" />
        </el-select>
        <span v-if="currentProviderNote" class="provider-note">{{ currentProviderNote }}</span>
      </div>
      <div class="bar-field">
        <span class="field-label">模型</span>
        <div class="model-pick">
          <el-select v-model="model" placeholder="选择或输入模型名" size="small" filterable allow-create
            default-first-option style="width:220px" :loading="modelsLoading" :teleported="false">
            <el-option-group v-if="allModelGroups.recent.length" label="最近使用">
              <el-option v-for="m in allModelGroups.recent" :key="'r-'+m" :label="m" :value="m" />
            </el-option-group>
            <el-option-group v-if="allModelGroups.rest.length" label="全部模型">
              <el-option v-for="m in allModelGroups.rest" :key="'a-'+m" :label="m" :value="m" />
            </el-option-group>
          </el-select>
          <el-button size="small" text :loading="modelsLoading" @click="refreshModels" title="从云端拉取最新模型列表">
            <el-icon><Refresh /></el-icon>
          </el-button>
        </div>
        <span v-if="modelsNote" class="models-note">{{ modelsNote }}</span>
      </div>
    </template>

    <!-- 资产初始化（create）：在线/本地创作切换 + 全局模型选择（页面内其他模型选择已删除） -->
    <template v-else>
      <span class="bar-label">创作模型</span>
      <div class="bar-field mode-switch">
        <span class="field-label">创作</span>
        <el-radio-group v-model="mode.value" size="small">
          <el-radio-button label="online">在线创作</el-radio-button>
          <el-radio-button label="local">本地创作</el-radio-button>
        </el-radio-group>
        <span class="provider-note" v-if="mode.value === 'online'">文本大模型 + 生图模型（文生图/图生图）</span>
        <span class="provider-note" v-else>Ollama 本地 LLM + ComfyUI 本地出图</span>
      </div>

      <!-- 在线创作：LLM + 生图 -->
      <template v-if="mode.value === 'online'">
        <div class="bar-field">
          <span class="field-label">LLM 平台</span>
          <el-select v-model="provider" placeholder="选择平台" size="small" style="width:150px">
            <el-option v-for="p in providerOptions" :key="p.key" :label="p.name" :value="p.key" />
          </el-select>
          <span v-if="currentProviderNote" class="provider-note">{{ currentProviderNote }}</span>
        </div>
        <div class="bar-field">
          <span class="field-label">LLM 模型</span>
          <div class="model-pick">
            <el-select v-model="model" placeholder="选择或输入模型名" size="small" filterable allow-create
              default-first-option style="width:210px" :loading="modelsLoading" :teleported="false">
              <el-option-group v-if="allModelGroups.recent.length" label="最近使用">
                <el-option v-for="m in allModelGroups.recent" :key="'r-'+m" :label="m" :value="m" />
              </el-option-group>
              <el-option-group v-if="allModelGroups.rest.length" label="全部模型">
                <el-option v-for="m in allModelGroups.rest" :key="'a-'+m" :label="m" :value="m" />
              </el-option-group>
            </el-select>
            <el-button size="small" text :loading="modelsLoading" @click="refreshModels" title="从云端拉取最新模型列表">
              <el-icon><Refresh /></el-icon>
            </el-button>
          </div>
        </div>
        <div class="bar-field">
          <span class="field-label">生图平台</span>
          <el-select v-model="t2iProvider" placeholder="选择平台" size="small" style="width:150px" :teleported="false">
            <el-option v-for="p in imgProviderOptions" :key="p.key" :label="p.name" :value="p.key" />
          </el-select>
        </div>
        <div class="bar-field">
          <span class="field-label">生图模型</span>
          <el-select v-model="t2iModel" placeholder="选择或输入模型名" size="small" filterable allow-create
            default-first-option style="width:210px" :loading="imgLoading" :teleported="false">
            <el-option v-for="m in imgModels" :key="m" :label="m" :value="m" />
          </el-select>
          <span v-if="imgNote" class="models-note">{{ imgNote }}</span>
        </div>
      </template>

      <!-- 本地创作：本地 LLM + ComfyUI 模板 -->
      <template v-else>
        <div class="bar-field">
          <span class="field-label">本地 LLM</span>
          <el-select v-model="localModel" placeholder="选择 Ollama 模型" size="small" filterable allow-create
            default-first-option style="width:210px" :teleported="false">
            <el-option v-for="m in localModels" :key="m" :label="m" :value="m" />
          </el-select>
          <span class="provider-note">Ollama 本地文本模型（扩写/九域/提取）</span>
        </div>
        <div class="bar-field">
          <span class="field-label">ComfyUI 模板</span>
          <el-select v-model="templateCurrent" placeholder="选择工作流模板" size="small" style="width:230px"
            :teleported="false" @change="changeTemplate">
            <el-option v-for="o in templateOptions" :key="o.id" :label="o.name" :value="o.id" />
          </el-select>
          <span v-if="templateNote" class="models-note">{{ templateNote }}</span>
          <span class="provider-note">参考图链式生成（文生图/图生图由模板能力决定）</span>
        </div>
      </template>
    </template>
  </div>
</template>

<style scoped>
.model-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 16px;
  border-radius: 12px;
  border: 1px solid var(--line);
  background: color-mix(in srgb, var(--card) 70%, transparent);
  backdrop-filter: blur(8px);
  flex-wrap: wrap;
}
.create-bar { row-gap: 6px; }
.bar-label {
  font-size: 13px;
  font-weight: 700;
  color: var(--txt);
  white-space: nowrap;
  letter-spacing: .04em;
  text-transform: uppercase;
}
.bar-field {
  display: flex;
  align-items: center;
  gap: 6px;
}
.field-label {
  font-size: 12px;
  color: var(--sub);
  white-space: nowrap;
}
.provider-note {
  font-size: 11px;
  color: var(--sub);
  white-space: nowrap;
  max-width: 220px;
  overflow: hidden;
  text-overflow: ellipsis;
}
.model-pick {
  display: flex;
  align-items: center;
  gap: 4px;
}
.models-note {
  font-size: 11px;
  color: var(--sub);
  white-space: nowrap;
  max-width: 200px;
  overflow: hidden;
  text-overflow: ellipsis;
}
.mode-switch { border-right: 1px dashed var(--line); padding-right: 12px; }
</style>

<script setup>
// 资产初始化（P1）· 2026-09-18 全量重建版
// 恢复说明：此前文件被脚本误删（仅剩 57 行），本文件基于 14:44 构建产物（index-BCM3w9It.js）
// 反解恢复：模板/样式/逻辑逐段转写自编译产物（含第四波 UI 重构：跳过剩余→ops、左侧栏折叠、
// story-view 只读弹窗、参考图生成目标下拉、角色弹窗 Tab 化），并应用本轮用户诉求：
// ① 删除「上传参考图 / 新建角色」功能（上传接口保留，UI 入口全删）；
// ② 模型选择统一收口顶部「创作模型条」（ProjectModelBar），页面内「本地模型回退」下拉已删；
// ③ 创作模式（在线/本地）由顶部切换，模型调用一律从顶部全局配置读取（buildModelConfig）；
// ④ 恶性 BUG 修复：开始逐项提取不再自动调用模型，任何模型调用仅由用户手动触发。
import { ref, computed, watch, reactive, onMounted, onUnmounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  listAssets, listProjectAssets, deleteAsset, pruneAssetRefs, archiveClearProjectAssets,
  assetRefCheck, getProject, listSegments, getStoryVersion, getDetailedStory,
  getNineDomains, analyzeNineDomains, commitStory, expandStory, extractOneAsset,
  batchCreateProjectAssets, getExtractDraft, saveExtractDraft, clearExtractDraft,
  importRole, importScene, importProp, getAssetsReferenceStatus,
} from '../api'
import { useConfirm } from '../composables/useConfirm'
import { usePersistedState } from '../composables/usePersist'
import { createMode } from '../composables/useCreateMode'
import * as ws from '../ws'
import { parseDocx } from '../parseDocx'
import ProjectModelBar from './ProjectModelBar.vue'
import ReferenceGenPanel from './ReferenceGenPanel.vue'
import RoleEditorModal from './RoleEditorModal.vue'
import AssetDetailModal from './AssetDetailModal.vue'
import ImageLightbox from './ImageLightbox.vue'

const route = useRoute()
const confirm = useConfirm().open
const alertError = useConfirm().alertError
const toast = ElMessage

const pid = route.params.id

// 资产类型元数据（key 对应 project.assets 键，type 对应后端资产类型）
const ASSET_TYPES = [
  { key: 'characters', type: 'role', label: '角色', icon: '👤' },
  { key: 'scenes', type: 'scene', label: '场景', icon: '🏙️' },
  { key: 'props', type: 'prop', label: '道具', icon: '📦' },
]
const TYPE_KEY_OF = Object.fromEntries(ASSET_TYPES.map((t) => [t.key, t.type]))
const TYPE_OF_KEY = Object.fromEntries(ASSET_TYPES.map((t) => [t.type, t.key]))

// 角色定位元数据
const ROLE_TYPES = [
  { value: 'protagonist', label: '主角' },
  { value: 'supporting', label: '配角' },
  { value: 'antagonist', label: '反派' },
]

const PLACEHOLDER_IMG = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='200' height='200'%3E%3Cdefs%3E%3ClinearGradient id='g' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0' stop-color='%231e2230'/%3E%3Cstop offset='1' stop-color='%232a3042'/%3E%3C/linearGradient%3E%3C/defs%3E%3Crect width='200' height='200' fill='url(%23g)'/%3E%3Ctext x='50%25' y='55%25' dominant-baseline='middle' text-anchor='middle' fill='%236b7283' font-size='70'%3E🖼️%3C/text%3E%3C/svg%3E"

const project = reactive({ title: '我的项目', assets: { characters: [], scenes: [], props: [] } })
const tab = ref('characters')           // 类型 tab：characters/scenes/props
const scope = ref('project')            // project 本集 / global 全集
const search = ref('')
const tagFilter = ref('')
const loading = ref(false)
// ── 受控图片查看（仿文生图弹窗）：支持参考图集多图左右切换 ──
const lbOpen = ref(false)
const lbImages = ref([])
const lbIndex = ref(0)
const openLightbox = (url, images = null, index = 0) => {
  if (images && images.length) {
    lbImages.value = images
    lbIndex.value = Math.max(0, Math.min(images.length - 1, index))
  } else {
    lbImages.value = [{ url, label: '' }]
    lbIndex.value = 0
  }
  lbOpen.value = true
}
const onPreviewEmit = (p) => {
  if (typeof p === 'string') openLightbox(p)
  else if (p && p.url) openLightbox(p.url, p.images, p.index || 0)
}

// ── 编辑弹窗 ──
const roleOpen = ref(false)
const editingRole = ref(null)
const detailOpen = ref(false)
const detailAsset = ref(null)

function openDetail(asset) {
  if (asset.type === 'role') { openRole(asset); return }
  detailAsset.value = asset
  detailOpen.value = true
}
function openRole(asset) {
  editingRole.value = asset
  roleOpen.value = true
}
function onDetailSaved(updated) {
  if (!updated) return
  if (updated.deleted || updated._reused) { openDetail(null); return }
  const list = project.assets[tab.value] || []
  const idx = list.findIndex((a) => a.id === updated.id)
  if (idx > -1) list[idx] = { ...list[idx], name: updated.name, prompt: updated.description }
}
function onRoleSaved(updated) {
  const desc = updated.raw?.description ?? updated.prompt ?? updated.voice ?? ''
  const merged = { ...updated, description: desc }
  const list = project.assets.characters
  const idx = list.findIndex((a) => a.id === updated.id)
  if (idx > -1) list[idx] = { ...list[idx], ...merged }
  if (editingRole.value && editingRole.value.id === updated.id) editingRole.value = { ...editingRole.value, ...merged }
}

// ── 资产归一化与展示 ──
function normalizeAsset(a) {
  const tags = Array.isArray(a.tags) ? a.tags : []
  const { desc } = splitPrompt(a.description || '')
  return {
    id: a.asset_id,
    name: a.name,
    url: a.cover_url || PLACEHOLDER_IMG,
    prompt: desc,
    type: a.type,
    isGlobal: a.is_global !== 0,
    roleType: a.role_type,
    hasFeature: a.type === 'role' && a.cover_url && !a.cover_url.includes('placeholder'),
    tags,
    raw: a,
  }
}
function splitPrompt(desc) {
  // 与后端一致：描述第一段视为出图提示词（简单拆分，保持与历史实现兼容）
  return { desc: String(desc || '').split('\n')[0] || '' }
}
const currentTabAssets = computed(() => project.assets[tab.value] || [])
const filteredAssets = computed(() => {
  let list = currentTabAssets.value
  const q = search.value.trim().toLowerCase()
  if (q) list = list.filter((a) => a.name.toLowerCase().includes(q) || a.prompt.toLowerCase().includes(q))
  const t = tagFilter.value.trim().toLowerCase()
  return t ? list.filter((a) => a.tags.some((x) => x.toLowerCase().includes(t))) : list
})
const tagOptions = computed(() => {
  const s = new Set()
  currentTabAssets.value.forEach((a) => a.tags.forEach((t) => s.add(t)))
  return Array.from(s).filter(Boolean).slice(0, 20)
})
const currentTabLabel = computed(() => ASSET_TYPES.find((t) => t.key === tab.value)?.label || '')
const emptyTitle = computed(() => (scope.value === 'global' ? '全集暂无' + currentTabLabel.value : '本集暂无' + currentTabLabel.value))
const emptyDesc = computed(() => (scope.value === 'global'
  ? '切换到「本集」上传后再复用，或在此上传到全集作为跨项目共享资产。'
  : '资产由左侧「从剧本提取资产」生成，或在角色卡中完善设定。'))

// 状态角标
const STATUS_LABEL = { ready: '就绪', review: '待审', draft: '草稿', failed: '失败' }
const statusLabel = (s) => STATUS_LABEL[s] || s
const TYPE_ICON = { role: '👤', scene: '🏙️', prop: '📦' }
const typeIcon = (t) => TYPE_ICON[t] || '🗂️'
const typeLabel = (t) => ASSET_TYPES.find((x) => x.type === t)?.label || t

// ── 数据加载 ──
async function loadProjectTitle() {
  try {
    const p = await getProject(pid)
    if (p && p.name) project.title = p.name
  } catch (e) { console.warn('project title load failed:', e.message) }
  await loadAssets()
}
async function loadAssets() {
  loading.value = true
  try {
    const type = TYPE_KEY_OF[tab.value]
    let list = []
    if (scope.value === 'project') list = await listProjectAssets(pid)
    else list = await listAssets(type).then((r) => r.filter((x) => x.is_global !== 0))
    project.assets.characters = list.filter((a) => a.type === 'role').map(normalizeAsset)
    project.assets.scenes = list.filter((a) => a.type === 'scene').map(normalizeAsset)
    project.assets.props = list.filter((a) => a.type === 'prop').map(normalizeAsset)
    loadRefStatus()
  } catch (e) {
    toast('资产库加载失败：' + e.message)
  } finally {
    loading.value = false
  }
}
watch([scope, tab], () => {
  editingRole.value = null
  search.value = ''
  tagFilter.value = ''
  loadAssets()
})

// ── 删除 / 清空 / 复用 ──
async function removeAsset(index) {
  if (scope.value === 'global') { toast('全集资产不可在本页删除（影响所有项目）'); return }
  const asset = filteredAssets.value[index]
  if (!asset) return
  let refCount = 0
  try { refCount = (await assetRefCheck(asset.id, true).catch(() => ({ count: 0 })))?.count || 0 } catch (_) {}
  const warn = refCount > 0 ? `\n⚠️ 该资产被 ${refCount} 个分镜引用，删除将级联清理这些引用！` : ''
  const go = await confirm({
    title: '删除资产',
    message: `确定删除本集资产「${asset.name}」？\n关联的分镜 @引用 将失效。${warn}`,
    danger: true,
  })
  if (!go) return
  try {
    await deleteAsset(asset.id)
    await pruneAssetRefs(pid, { assetId: asset.id })
    const list = project.assets[tab.value]
    const idx = list.findIndex((a) => a.id === asset.id)
    if (idx > -1) list.splice(idx, 1)
    if (editingRole.value && editingRole.value.id === asset.id) editingRole.value = null
    toast('已删除')
  } catch (e) {
    toast('删除失败: ' + e.message)
  }
}

const clearing = ref(false)
async function clearAllAssets() {
  if (scope.value !== 'project' || clearing.value) return
  const count = (project.assets.characters?.length || 0) + (project.assets.scenes?.length || 0) + (project.assets.props?.length || 0)
  if (!count) { toast('本集暂无资产可清空'); return }
  const go = await confirm({
    title: '清空本集资产',
    message: `将把本集 ${count} 个资产移入「全集」档案库。\n\n· 不会删除资产：身份卡、阶段与 512 维向量、参考图、磁盘图片全部保留；\n· 本集列表随即清空，可重新扩写剧本并重新提取资产；\n· 需要时切到「全集」，用「复用至本集」原样导回。\n\n⚠️ 本集分镜中对这些资产的 @引用 将失去对应资产。`,
    danger: true,
  })
  if (!go) return
  clearing.value = true
  try {
    const r = await archiveClearProjectAssets(pid)
    editingRole.value = null
    await loadAssets()
    toast('已移入全集档案库 ' + (r?.moved || 0) + ' 个资产（未删除，可在「全集」复用回本集）')
  } catch (e) {
    toast('清空失败: ' + e.message)
  } finally {
    clearing.value = false
  }
}
async function reuseToLocal(asset) {
  if (scope.value !== 'global') return
  loading.value = true
  try {
    let r
    if (asset.type === 'role') r = await importRole(asset.id, pid)
    else if (asset.type === 'scene') r = await importScene(asset.id, pid)
    else r = await importProp(asset.id, pid)
    toast('已复用「' + (r?.name || asset.name) + '」到本集')
    await loadAssets()
  } catch (e) {
    toast('复用失败: ' + e.message)
  } finally {
    loading.value = false
  }
}

// ── 阶段状态机：导入 → 扩写 → 九域 → 提取 → 资产运营 ──
const storyVersion = ref(1)
const storyHas = ref(false)
const expandBusy = ref(false)
const importOpen = ref(false)
const storyText = ref('')
const detailedStory = ref(null)
const storySummary = ref(null)
const detailedOpen = ref(true)
const asideCollapsed = ref(true)
const storyViewOpen = ref(false)
const ready = ref(false)

const STAGES = [
  { key: 'import', label: '导入剧本', icon: '📥' },
  { key: 'expand', label: '剧本扩写', icon: '✨' },
  { key: 'nine', label: '九域分析', icon: '🧭' },
  { key: 'extract', label: '提取资产', icon: '🚀' },
  { key: 'ops', label: '资产运营', icon: '🖼️' },
]
const STAGE_ORDER = STAGES.map((s) => s.key)

const hasDetailed = computed(() => !!detailedStory.value)
const hasNine = computed(() => !!nineDomains.value)
const hasAssets = computed(() => {
  const c = project.assets.characters || []
  const s = project.assets.scenes || []
  const p = project.assets.props || []
  return c.length + s.length + p.length > 0
})
const stage = computed(() => {
  if (extractQueue.value.length && (pendingCount.value > 0 || extractQueue.value.some((x) => x.status === 'done'))) return 'extract'
  if (hasAssets.value) return 'ops'
  if (storyHas.value) {
    if (hasDetailed.value) {
      if (hasNine.value) return 'nine'
      return 'expand'
    }
    return 'expand'
  }
  return 'import'
})
const canExpand = computed(() => !expandState.running && !expandBusy.value)
const canExtract = computed(() => hasNine.value && !expandState.running && !extract.loading)
const canContinueExtract = computed(() => {
  if (!hasDetailed.value) return false
  const setting = detailedStory.value?.setting || {}
  const total = (setting.characters || []).length + (setting.scenes || []).length + (setting.props || []).length
  if (!total) return false
  const created = (project.assets.characters || []).length + (project.assets.scenes || []).length + (project.assets.props || []).length
  return created < total
})
const createdAssetCount = computed(() => {
  const c = project.assets?.characters || []
  const s = project.assets?.scenes || []
  const p = project.assets?.props || []
  return c.length + s.length + p.length
})
const canSkipRemaining = computed(() => stage.value === 'extract' && (pendingCount.value > 0 || extractQueue.value.some((x) => x.status === 'done')) && createdAssetCount.value > 0 && !wizard.busy)

function stageStateOf(key) {
  const cur = STAGE_ORDER.indexOf(stage.value)
  const idx = STAGE_ORDER.indexOf(key)
  return idx < cur ? 'done' : idx === cur ? 'active' : 'locked'
}
const stageSteps = computed(() => STAGES.map((s) => ({ ...s, state: stageStateOf(s.key) })))
function stageStepTitle(s) {
  return s.state === 'done' ? s.label + '（已完成）' : s.state === 'active' ? s.label + '（当前步骤）' : s.label + '（待完成）'
}

const storyLoading = ref(false)
function loadDetailed() {
  storyLoading.value = true
  return getDetailedStory(pid).then((r) => {
    if (r && r.has_detailed) { detailedStory.value = r.detailed_story; storySummary.value = r.summary || null }
    else { detailedStory.value = null; storySummary.value = null }
  }).catch(() => {}).finally(() => { storyLoading.value = false })
}

// ── 九域分析 ──
const nineDomains = ref(null)
const nineModel = ref('')
const nineUpdatedAt = ref(null)
const nineAnalyzing = ref(false)
function nineScoreCls(score) {
  const n = Number(score) || 0
  return n >= 7 ? 'nine-high' : n >= 4 ? 'nine-mid' : 'nine-low'
}
function loadNine() {
  return getNineDomains(pid).then((r) => {
    if (r && r.has_result && r.domains) { nineDomains.value = r.domains; nineModel.value = r.model || ''; nineUpdatedAt.value = r.updated_at || null }
    else nineDomains.value = null
  }).catch(() => {})
}
async function onAnalyzeNine() {
  if (nineAnalyzing.value) return
  nineAnalyzing.value = true
  try {
    const cfg = buildModelConfig()
    const r = await analyzeNineDomains(pid, { model_config: cfg })
    if (r && r.domains && r.domains.length) {
      nineDomains.value = r.domains
      nineModel.value = r.meta?.model || ''
      nineUpdatedAt.value = Math.floor(Date.now() / 1000)
    } else {
      await alertError({ title: '九域分析失败', message: '九域分析未产出有效结果，请检查模型是否可用' })
    }
  } catch (e) {
    nineAnalyzing.value = false
    await alertError({ title: '九域分析失败', message: e.message || String(e) })
  } finally {
    nineAnalyzing.value = false
  }
}

const CRITICAL_NINE_KEYS = ['character', 'hook']
const nineCompleting = ref('')
const expandedNineKey = ref(null)
function onNineToggle(key, e) { if (e.target.open) expandedNineKey.value = key; else if (expandedNineKey.value === key) expandedNineKey.value = null }
const NINE_MISSING_SUMMARY = '（模型未返回该域分析）'
function isNineMissing(d) { return !!d && d.summary === NINE_MISSING_SUMMARY || (d && d.summary === '') }
async function onCompleteDomain(key) {
  if (nineCompleting.value) return
  nineCompleting.value = key
  try {
    const j = await fetch('/api/v1/projects/' + pid + '/story/nine-domains/complete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ key }),
    }).then((r) => r.json())
    if (!j || j.code !== 0) throw new Error(j && j.message || '补全失败')
    const domain = j.data && j.data.domain
    if (!domain) throw new Error('模型未返回该域的有效结果')
    nineDomains.value = (nineDomains.value || []).map((d) => d.key === key ? domain : d)
  } catch (e) {
    await alertError({ title: '九域补全失败', message: e.message || String(e) })
  } finally {
    nineCompleting.value = ''
  }
}
function nineVerdictOf(domains) {
  const weak = Array.isArray(domains) ? domains.filter((d) => (Number(d && d.score) || 0) < 4) : []
  const weakKeys = weak.map((d) => d.key)
  const critical = weak.filter((d) => CRITICAL_NINE_KEYS.includes(d.key))
  return {
    pass: weak.length < 3 && critical.length === 0,
    weakKeys,
    weakNames: weak.map((d) => d.name || d.key),
    criticalKeys: critical.map((d) => d.key),
  }
}
const nineVerdict = computed(() => (nineDomains.value ? nineVerdictOf(nineDomains.value) : null))

// 九域关键词高亮：从各域 summary 提取 2-4 字中文词，在剧本描述里标注对应域
const _NINE_STOP = new Set(['我们','你们','他们','这个','那个','一个','没有','就是','还是','但是','因为','所以','如果','虽然','不过','然后','已经','可以','可能','应该','需要','必须','或者','而且','并且','以及','对于','关于','通过','进行','使用','认为','觉得','知道','看到','听到','想到','出来','下来','上去','过来','过去','起来','开始','结束','完成','继续','保持','发生','出现','存在','具有','属于','成为','作为','等等','之类','什么','怎么','为什么','哪里','哪个','哪些','这样','那样','如何','为何','何时','何地','何人','其一','其二','其三','其四','其五','其六','其七','其八','其九'])
const nineKeywords = computed(() => {
  if (!nineDomains.value) return []
  const out = []
  for (const d of nineDomains.value) {
    const txt = (d.summary || '') + '。' + (d.advice || '')
    // 按标点分句
    const segs = txt.split(/[，。！？；：、,!.?;:\s]+/)
    const seen = new Set()
    for (const seg of segs) {
      // 提取 2-4 字中文词
      const words = seg.match(/[\u4e00-\u9fa5]{2,4}/g) || []
      for (const w of words) {
        if (_NINE_STOP.has(w)) continue
        if (w.length < 2 || w.length > 4) continue
        if (seen.has(w)) continue
        seen.add(w)
        out.push({ word: w, key: d.key, name: d.name, score: d.score })
      }
    }
  }
  // 去重（同词多域取第一个）
  const map = new Map()
  for (const k of out) if (!map.has(k.word)) map.set(k.word, k)
  return [...map.values()]
})
const _nineHlCache = new Map()
function highlightNine(text) {
  if (!text || !nineKeywords.value.length) return text
  if (_nineHlCache.has(text)) return _nineHlCache.get(text)
  let out = String(text)
  // 按词长降序替换（避免短词先替换导致长词匹配不到）
  const sorted = [...nineKeywords.value].sort((a, b) => b.word.length - a.word.length)
  for (const k of sorted) {
    // 转义正则特殊字符
    const esc = k.word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    const cls = k.score >= 7 ? 'nine-hl-good' : (k.score >= 4 ? 'nine-hl-mid' : 'nine-hl-bad')
    out = out.replace(new RegExp(esc, 'g'), '<mark class="nine-hl ' + cls + '" title="九域·' + k.name + '（' + k.score + '分）">' + k.word + '</mark>')
  }
  _nineHlCache.set(text, out)
  return out
}


const nineCompareBase = ref(null)
const nineCompareText = computed(() => {
  if (!nineCompareBase.value || !nineDomains.value) return ''
  const base = nineCompareBase.value
  const cur = nineDomains.value
  const items = base.map((d) => {
    const f = cur.find((x) => x.key === d.key)
    return { name: d.name || d.key, before: Number(d.score) || 0, after: Number(f && f.score) || 0 }
  })
  const up = items.filter((i) => i.after > i.before).length
  const down = items.filter((i) => i.after < i.before).length
  const detail = items.map((i) => i.name + ' ' + i.before + '→' + i.after).join('、')
  return '复评对比（' + up + ' 域提升 / ' + down + ' 域回落）：' + detail
})
// 针对单个域按建议重新扩写
async function reExpandOneDomain(d) {
  if (!d || nineAnalyzing.value || expandState.running) return
  if (!d.advice && !d.summary) { toast('该域无优化建议，无法重扩写'); return }
  nineCompareBase.value = nineDomains.value.map((x) => ({ key: x.key, name: x.name, score: x.score }))
  toast('按「' + (d.name || d.key) + '」域建议重新扩写，完成后自动复评')
  const hints = [{ key: d.key, name: d.name || d.key, advice: d.advice || d.summary || '' }]
  const previous = detailedStory.value ? JSON.stringify(detailedStory.value) : null
  await runExpand(hints, previous, null)
  if (detailedStory.value && expandState.status === 'done') await onAnalyzeNine()
  else nineCompareBase.value = null
}

async function reExpandWithHints() {
  if (!nineDomains.value || nineAnalyzing.value) return
  const verdict = nineVerdictOf(nineDomains.value)
  if (verdict.pass) { toast('九域评估已通过，无需重新扩写'); return }
  const hints = nineDomains.value.filter((d) => verdict.weakKeys.includes(d.key)).map((d) => ({
    key: d.key, name: d.name || d.key, advice: d.advice || d.summary || '',
  }))
  nineCompareBase.value = nineDomains.value.map((d) => ({ key: d.key, name: d.name, score: d.score }))
  toast('已按 ' + verdict.weakKeys.length + ' 个不合格域的建议重新扩写，完成后将自动复评')
  const previous = detailedStory.value ? JSON.stringify(detailedStory.value) : null
  await runExpand(hints, previous, null)
  if (detailedStory.value && expandState.status === 'done') await onAnalyzeNine()
  else nineCompareBase.value = null
}

// ── 剧本导入（左侧面板）──
const extract = reactive({
  open: false,
  step: 'source',
  loading: false,
  storySource: 'project',
  pastedStory: '',
  segmentCount: 0,
  dragOver: false,
  dragCounter: 0,
  uploadedFileName: '',
})
const extractFileInput = ref(null)
const extractFileInputRef = ref(null)
function clickExtractFile() { extractFileInputRef.value?.click() }
function onExtractFileChange(e) {
  const f = e.target.files && e.target.files[0]
  if (f) readExtractFile(f)
  e.target.value = ''
}
function onDragEnter(e) { e.preventDefault(); extract.dragCounter++; extract.dragOver = true }
function onDragOver(e) { e.preventDefault() }
function onDragLeave(e) { e.preventDefault(); extract.dragCounter--; if (extract.dragCounter <= 0) extract.dragCounter = 0; extract.dragOver = false }
function onDrop(e) {
  e.preventDefault()
  extract.dragCounter = 0
  extract.dragOver = false
  const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0]
  if (f) readExtractFile(f)
}
async function readExtractFile(file) {
  const name = (file.name || '').toLowerCase()
  try {
    if (name.endsWith('.docx')) {
      const buf = await file.arrayBuffer()
      const text = await parseDocx(buf)
      if (!text.trim()) throw new Error('未从 .docx 中解析出任何文本')
      extract.pastedStory = text.trim()
      extract.uploadedFileName = file.name
      toast('已导入剧本：' + file.name + '（' + text.length + ' 字）')
      return
    }
    if (!['.txt', '.md', '.srt'].some((x) => name.endsWith(x))) throw new Error('仅支持 .txt / .md / .srt / .docx 文件')
    const reader = new FileReader()
    reader.onload = () => {
      let text = String(reader.result || '')
      if (name.endsWith('.srt')) text = text.split(/\r?\n/).filter((l) => !/^\d+$/.test(l.trim()) && !/-->/.test(l)).join('\n')
      extract.pastedStory = text.trim()
      extract.uploadedFileName = file.name
      toast('已导入剧本：' + file.name + '（' + text.length + ' 字）')
    }
    reader.onerror = () => toast('文件读取失败，请重试')
    reader.readAsText(file, 'utf-8')
  } catch (e) {
    toast('剧本导入失败：' + (e.message || '未知错误'))
  }
}
function nameExists(name) {
  const s = String(name).trim().toLowerCase()
  if (!s) return false
  return [...project.assets.characters, ...project.assets.scenes, ...project.assets.props].some((a) => a.name.toLowerCase() === s)
}
const sourceLabel = computed(() => extract.storySource === 'project'
  ? '项目已导入场次/分镜（' + (extract.segmentCount || 0) + ' 个场次）'
  : extract.uploadedFileName ? '上传文件：' + extract.uploadedFileName : '粘贴剧本/故事全文')
function loadStory() {
  return getStoryVersion(pid).then((r) => {
    storyVersion.value = r.story_version || 1
    storyHas.value = !!r.has_story
    if (r.story_text) storyText.value = r.story_text
    if (!extract.pastedStory && r.story_snippet) extract.pastedStory = r.story_snippet
  }).catch(() => {})
}
function initExtract() {
  extract.step = 'source'
  extract.storySource = 'project'
  extract.pastedStory = ''
  extract.segmentCount = 0
  extract.dragOver = false
  extract.dragCounter = 0
  extract.uploadedFileName = ''
  try {
    return listSegments(pid).then((items) => { extract.segmentCount = items?.length || 0 })
  } catch (e) { console.warn('load segments count failed:', e.message) }
}

// ── 剧本扩写 ──
const expandState = reactive({
  running: false, steps: [], cursor: -1, progress: 0, stepName: '', done: false,
  model: '', traceId: '', elapsedSec: 0, logs: [], status: '', failReason: '',
})
let expandTimer = null
let expandSub = null
function appendExpandLog(msg) {
  const now = new Date()
  const t = String(now.getHours()).padStart(2, '0') + ':' + String(now.getMinutes()).padStart(2, '0') + ':' + String(now.getSeconds()).padStart(2, '0')
  expandState.logs.push({ time: t, msg })
  if (expandState.logs.length > 60) expandState.logs.splice(0, expandState.logs.length - 60)
}
async function runExpand(revisionHints = null, previousOutput = null, parentLogId = null) {
  const story = (extract.pastedStory || storyText.value || '').trim()
  if (!story) { toast('请先粘贴剧本，再进行扩写'); return }
  if (story.length < 30) { toast('剧本内容过短（不足 30 字），扩写无法产出有效分场，请补充后重试'); return }
  expandState.running = true
  expandState.done = false
  expandState.steps = ['解析原文', '生成设定总表', '生成分场描述', '导演校验']
  expandState.cursor = -1
  expandState.progress = 0
  expandState.stepName = '启动中…'
  expandState.model = ''
  expandState.traceId = ''
  expandState.elapsedSec = 0
  expandState.logs = []
  expandState.status = 'running'
  expandState.failReason = ''
  expandBusy.value = true
  appendExpandLog('开始剧本扩写（原文 ' + story.length + ' 字）')
  if (!ws.wsConnected()) appendExpandLog('⚠️ WebSocket 未连接，实时步骤进度可能不可用（结果仍会正常返回）')
  expandTimer = setInterval(() => { expandState.elapsedSec++ }, 1000)
  try {
    const saved = await commitStory(pid, story)
    storyVersion.value = saved.story_version || storyVersion.value + 1
    storyHas.value = true
    appendExpandLog('剧本已保存（v' + storyVersion.value + '）')
  } catch (e) {
    toast('保存剧本失败：' + e.message)
    appendExpandLog('❌ 保存剧本失败：' + e.message)
    expandState.running = false
    expandState.status = 'failed'
    expandState.failReason = '保存剧本失败：' + e.message
    expandBusy.value = false
    if (expandTimer) clearInterval(expandTimer); expandTimer = null
    return
  }
  const cfg = buildModelConfig() || {}
  if (cfg.model) expandState.model = cfg.model
  expandSub = ws.subscribe('expand-' + pid, (evt, data) => {
    if (evt === 'start' || evt === 'step') {
      if (data.steps) expandState.steps = data.steps
      if (typeof data.step === 'number') expandState.cursor = data.step
      if (data.step_name) expandState.stepName = data.step_name
      if (typeof data.progress === 'number') expandState.progress = data.progress
      if (data.model) expandState.model = data.model
      if (data.trace_id) expandState.traceId = data.trace_id
      if (evt === 'step' && data.log) appendExpandLog(data.log)
    } else if (evt === 'log') {
      if (data.log) appendExpandLog(data.log)
    } else if (evt === 'completed') {
      expandState.progress = 1
      expandState.stepName = '完成'
    } else if (evt === 'failed') {
      expandState.status = 'failed'
      expandState.stepName = '失败'
      expandState.failReason = data.log || data.reason || '未知失败原因'
      appendExpandLog('❌ ' + expandState.failReason)
    }
  })
  try {
    const r = await expandStory(pid, {
      story, model_config: cfg, revision_hints: revisionHints || null,
      previous_output: previousOutput || null, parent_log_id: parentLogId || null,
    })
    if (r.detailed_story) {
      expandState.cursor = expandState.steps.length - 1
      expandState.progress = 1
      expandState.stepName = '完成'
      expandState.done = true
      expandState.status = 'done'
      if (r.trace_id) expandState.traceId = r.trace_id
      const fallback = r.meta?.fallback
      if (fallback) {
        appendExpandLog('⚠️ 本次扩写使用启发式模板兜底（' + fallback + '），结果为规则解析而非模型生成')
        toast.warn('扩写完成，但模型不可用/解析失败，本次为模板兜底结果（详见日志）')
      }
      detailedStory.value = r.detailed_story
      const setting = r.detailed_story.setting || {}
      const scenes = r.detailed_story.scenes || []
      storySummary.value = {
        characters_count: setting.characters?.length || 0,
        scenes_in_setting_count: setting.scenes?.length || 0,
        props_count: setting.props?.length || 0,
        scene_chapters_count: scenes.length,
        tone: setting.tone || '', theme: setting.theme || '', conflict: setting.conflict || '',
      }
      detailedOpen.value = true
      importOpen.value = false
      const sync = r.identity_sync || {}
      if (Array.isArray(sync.synced) && sync.synced.length) {
        appendExpandLog('已自动同步 ' + sync.synced.length + ' 个角色身份卡（仅填空卡）')
        toast('✨ 剧本扩写完成，已自动同步 ' + sync.synced.length + ' 个角色身份卡（服装/发型/体型）')
      } else if (!fallback) {
        toast('✨ 剧本扩写完成，已生成详细剧本（设定总表 + 分场描述）')
      }
      appendExpandLog('✅ 扩写完成：' + (setting.characters?.length || 0) + ' 角色 / ' + scenes.length + ' 分场，总耗时 ' + expandState.elapsedSec + 's')
      loadStory()
    } else {
      expandState.status = 'failed'
      expandState.failReason = '扩写未产出有效结果（请检查模型是否可用）'
      toast.error('扩写未产出有效结果，请检查模型是否可用')
      expandState.stepName = '未产出结果'
      appendExpandLog('❌ ' + expandState.failReason)
    }
  } catch (e) {
    expandState.status = 'failed'
    expandState.failReason = e.message || String(e)
    expandState.stepName = '失败'
    toast.error('剧本扩写失败：' + (e.message || e))
    appendExpandLog('❌ 剧本扩写失败：' + (e.message || e))
  } finally {
    expandState.running = false
    expandBusy.value = false
    if (expandTimer) clearInterval(expandTimer); expandTimer = null
    if (expandSub) { expandSub(); expandSub = null }
  }
}

// ── 逐项提取资产（向导）──
const wizard = reactive({ batchMode: false, batchIndex: 0, batchTotal: 0, busy: false, feedback: '', started: false })
const extractQueue = ref([])
const activeQueueKey = ref('')
const activeItem = computed(() => extractQueue.value.find((q) => q.key === activeQueueKey.value) || null)
// 正在提取的资产名（从 activeQueueKey 'role:沈青梧' 提取 name）
const activeExtractName = computed(() => {
  if (!activeQueueKey.value) return ''
  const parts = activeQueueKey.value.split(':')
  return parts.length > 1 ? parts.slice(1).join(':') : activeQueueKey.value
})
const runningRefIds = ref([])
function onRunningRefIds(ids) { runningRefIds.value = ids || [] }
const activeExtractKind = computed(() => {
  if (!activeQueueKey.value) return ''
  return activeQueueKey.value.split(':')[0]
})
const QUEUE_KINDS = [
  { kind: 'role', label: '角色', src: () => (detailedStory.value?.setting?.characters || []).map((c) => ({ name: c.name })) },
  { kind: 'scene', label: '场景', src: () => (detailedStory.value?.setting?.scenes || []).map((c) => ({ name: c.name })) },
  { kind: 'prop', label: '道具', src: () => (detailedStory.value?.setting?.props || []).map((c) => ({ name: c.name })) },
]
const queueGroups = computed(() => QUEUE_KINDS.map(({ kind, label, src }) => {
  const items = extractQueue.value.filter((q) => q.kind === kind)
  return {
    kind, label, items,
    done: items.filter((q) => q.status === 'done' || q.status === 'created' || q.status === 'skipped').length,
  }
}))
const extractStats = computed(() => {
  const q = extractQueue.value
  return {
    total: q.length,
    done: q.filter((x) => x.status === 'done').length,
    created: q.filter((x) => x.status === 'created').length,
    pending: q.filter((x) => x.status === 'pending').length,
    skipped: q.filter((x) => x.status === 'skipped').length,
  }
})
const pendingCount = computed(() => extractQueue.value.filter((x) => x.status === 'pending').length)
function toggleGroupAll(g) {
  const doneItems = g.items.filter((x) => x.status === 'done' || x.status === 'created')
  const allChecked = doneItems.length > 0 && doneItems.every((x) => x.checked)
  doneItems.forEach((x) => { if (x.status === 'done') x.checked = !allChecked })
}
const checkedDoneItems = computed(() => extractQueue.value.filter((x) => x.status === 'done' && x.checked && x.card && lenOf(x.card.prompt) >= 10))
const checkedDoneCount = computed(() => checkedDoneItems.value.length)
const totalToExtract = computed(() => {
  const set = detailedStory.value?.setting || {}
  return (set.characters || []).length + (set.scenes || []).length + (set.props || []).length
})
async function batchCreateSelected() { // 多选批量创建（用户手动触发）
  const items = checkedDoneItems.value
  if (!items.length) { toast('先勾选已生成（✓）且提示词达标的资产'); return }
  wizard.busy = true
  try {
    const payloads = items.map((it) => toAssetPayload(it))
    const r = await batchCreateProjectAssets(pid, payloads)
    const ok = r.count || 0
    items.forEach((it) => { it.status = 'created'; it.checked = false })
    persistDraft()
    await loadAssets()
    toast('批量创建完成：' + ok + ' 个资产已创建' + (r.skipped && r.skipped.length ? '（跳过已存在 ' + r.skipped.length + '）' : ''))
    nextPending()
  } catch (e) {
    await alertError({ title: '批量创建失败', message: String(e?.message || e) })
  } finally {
    wizard.busy = false
  }
}
const kindLabel = (k) => ({ role: '角色', scene: '场景', prop: '道具' }[k] || k)
const wizardStatusText = (it) => ({ pending: '待提取', loading: '生成中…', done: '已生成', created: '已创建', skipped: '已跳过' }[it.status] || it.status)
function queueSrc(kind) {
  const q = QUEUE_KINDS.find((x) => x.kind === kind)
  return q ? q.src() : []
}
function buildExtractQueue() {
  const items = []
  QUEUE_KINDS.forEach(({ kind }) => {
    queueSrc(kind).forEach((it) => {
      const exists = nameExists(it.name)
      items.push({ key: kind + ':' + it.name, kind, name: it.name, status: exists ? 'created' : 'pending', card: null, meta: {}, checked: false })
    })
  })
  extractQueue.value = items
  const firstPending = items.find((x) => x.status === 'pending')
  activeQueueKey.value = firstPending ? firstPending.key : items[0] ? items[0].key : ''
}
function pickQueueItem(key) {
  if (wizard.busy) return
  activeQueueKey.value = key
  wizard.feedback = ''
}
function nextPending() {
  const idx = extractQueue.value.findIndex((q) => q.key === activeQueueKey.value)
  const next = extractQueue.value.find((q, i) => i > idx && q.status === 'pending')
  activeQueueKey.value = (next || extractQueue.value.find((q) => q.status === 'pending') || {}).key || ''
}
function toAssetPayload(it) {
  const card = it.card || {}
  const type = it.kind === 'role' ? 'role' : it.kind === 'scene' ? 'scene' : 'prop'
  const payload = {
    name: (card.name || it.name || '').trim(),
    type,
    role_type: type === 'role' ? card.role_type || 'supporting' : undefined,
    description: card.description || '',
    tags: [],
    prompt: (card.prompt || '').trim() || undefined,
    consistency_sentence: (card.consistency_sentence || '').trim() || undefined,
  }
  if (type === 'role' && card.identity_card_draft && (card.identity_card_draft.outfit || card.identity_card_draft.hairstyle || card.identity_card_draft.body_type)) {
    const d = card.identity_card_draft
    payload.identity_card_draft = {
      outfit: (d.outfit || '').trim(), hairstyle: (d.hairstyle || '').trim(), body_type: (d.body_type || '').trim(),
      age: (d.age || '').trim(), gender: (d.gender || '').trim(), face: (d.face || '').trim(),
    }
  }
  return payload
}
async function genOneAsset(item, compact) {
  item.status = 'loading'
  const feedback = wizard.feedback.trim()
  try {
    const r = await extractOneAsset(pid, {
      kind: item.kind, name: item.name, existing: item.card || undefined,
      feedback: feedback || undefined, compact: compact || undefined,
    })
    item.card = r.asset || {}
    item.meta = r.meta || {}
    item.status = 'done'
    wizard.feedback = ''
    persistDraft()
    if ((item.meta.missing || []).length && !compact) {
      toast.warn('已生成，但缺字段：' + item.meta.missing.join('、') + '（可追问补全）')
    }
    return { ok: true, it: item }
  } catch (e) {
    item.status = 'pending'
    if (!compact) await alertError({ title: '资产提取失败', message: String(e?.message || e) })
    return { ok: false, it: item, error: String(e?.message || e) }
  }
}
async function genActive() { // 用户手动触发生成（禁止自动调用）
  const it = activeItem.value
  if (!it || wizard.busy) return
  if (it.status === 'created') { toast('该资产已创建'); return }
  if (!wizard.feedback.trim() && it.card) toast.warn('未填写优化要求，将按原设定重新生成一次；如需调整请先输入要求')
  wizard.busy = true
  await genOneAsset(it, false)
  wizard.busy = false
}
async function genBatchAll() { // 用户手动触发批量生成
  if (wizard.busy) return
  const items = extractQueue.value.filter((x) => x.status === 'pending')
  if (!items.length) { toast('没有待生成的资产，都已生成或已创建'); return }
  wizard.busy = true
  wizard.batchMode = true
  let ok = 0, fail = 0
  const errors = []
  for (let i = 0; i < items.length; i++) {
    const it = items[i]
    activeQueueKey.value = it.key
    wizard.batchIndex = i + 1
    wizard.batchTotal = items.length
    const r = await genOneAsset(it, true)
    if (r.ok) ok++; else { fail++; if (errors.length < 3) errors.push(it.name + '：' + (r.error || '').slice(0, 60)) }
  }
  wizard.busy = false
  wizard.batchMode = false
  wizard.batchIndex = 0
  wizard.batchTotal = 0
  persistDraft()
  if (fail) toast.warn('⚡ 一键生成完成：成功 ' + ok + ' · 失败 ' + fail + (errors.length ? '（' + errors.join('；') + '）' : ''))
  else toast('⚡ 一键生成完成：' + ok + ' 张已生成，可逐张确认创建或追问')
}
async function confirmActive() { // 用户手动确认创建
  const it = activeItem.value
  if (!it || !it.card || wizard.busy) return
  if ((it.card.prompt || '').trim().length < 10) {
    toast('生图提示词不足 10 字，无法生成可用参考图；请完善提示词或在反馈中补充后重新生成')
    return
  }
  wizard.busy = true
  try {
    const r = await batchCreateProjectAssets(pid, [toAssetPayload(it)])
    if (r.count) { it.status = 'created'; toast('已创建资产：' + it.name); persistDraft(); await loadAssets(); nextPending() }
    else if ((r.skipped || []).length) { it.status = 'created'; toast('资产已存在，跳过创建：' + it.name); persistDraft(); await loadAssets(); nextPending() }
    else toast('未创建（资产数据为空？）')
  } catch (e) {
    await alertError({ title: '创建资产失败', message: String(e?.message || e) })
  } finally {
    wizard.busy = false
  }
}
function skipActive() { // 用户手动跳过单条
  const it = activeItem.value
  if (!it || wizard.busy) return
  it.status = 'skipped'
  persistDraft()
  nextPending()
}
async function skipAllRemainingDirect() { // 空队列未开始时：直接把扩写剧本未建项全部跳过 → ops
  if (!canExtract.value || wizard.busy) return
  const unbuilt = extractQueue.value.length === 0
  if (unbuilt) buildExtractQueue()
  const n = extractQueue.value.filter((x) => x.status === 'pending').length
  const go = await confirm({
    title: '只要已建资产？',
    message: `扩写剧本共 ${extractQueue.value.length} 项，已建 ${createdAssetCount.value} 个。
剩余 ${n} 项将标记「已跳过」，直接进入资产运营。
（之后可在资产运营点「继续逐项提取」回来补充）`,
  })
  if (!go) return
  wizard.started = true
  extractQueue.value.forEach((it) => { if (it.status === 'pending' || it.status === 'done') it.status = 'skipped' })
  persistDraft()
  toast('⏭ 已跳过剩余提取，进入资产运营，可一键生成参考图')
}
async function skipRemainingExtract() { // 用户手动跳过剩余 → 资产运营
  const n = pendingCount.value
  if (!n || wizard.busy) return
  const go = await confirm({
    title: '跳过剩余提取？',
    message: `剩余 ${n} 项资产将标记为「已跳过」，不再逐项提取。\n已创建 ${createdAssetCount.value} 个资产不受影响，进入资产运营后可一键生成参考图。\n（之后可在资产运营阶段点「继续逐项提取」回来补充）`,
  })
  if (!go) return
  extractQueue.value.forEach((it) => { if (it.status === 'pending' || it.status === 'done') it.status = 'skipped' })
  persistDraft()
  toast('⏭ 已跳过剩余提取，进入资产运营，可一键生成参考图')
}
const identityDraftText = computed(() => {
  const it = activeItem.value
  const d = it && it.card && it.card.identity_card_draft
  return d ? [d.outfit || '', d.hairstyle || '', d.body_type || ''].join('\n') : ''
})
function onIdentityDraftInput(e) {
  const it = activeItem.value
  if (!it || !it.card) return
  const lines = String(e.target.value || '').split('\n')
  const d = it.card.identity_card_draft || {}
  it.card.identity_card_draft = {
    outfit: (lines[0] || '').trim(), hairstyle: (lines[1] || '').trim(), body_type: (lines[2] || '').trim(),
    age: d.age || '', gender: d.gender || '', face: d.face || '',
  }
}
const lenOf = (v) => String(v || '').trim().length
const promptOk = computed(() => {
  const it = activeItem.value
  return !!it && it.card && lenOf(it.card.prompt) >= 10
})
const genBtnTitle = computed(() => {
  if (wizard.busy) return '生成中，请稍候…'
  const it = activeItem.value
  if (!it) return '请先选择要提取的资产项'
  return it.card ? '按当前设定 + 优化要求重新生成资产卡（描述/提示词/一致性锚点/身份卡草稿）' : '调用模型生成资产卡（描述/提示词/一致性锚点/身份卡草稿）'
})
const expandBtnTitle = computed(() => {
  if (expandState.running) return '剧本扩写中，请稍候…'
  if (extract.storySource === 'paste') {
    const n = (extract.pastedStory || '').trim().length
    return n ? '剧本已录入 ' + n + ' 字（≥30 字可扩写）' : '请先粘贴完整剧本（≥30 字）'
  }
  return '使用项目已导入场次扩写（共 ' + extract.segmentCount + ' 个场次）'
})
function startWizard() { // 仅进入提取向导，绝不自动调用模型（2026-09-18 用户红线）
  if (!canExtract.value) { toast('请先完成剧本扩写与九域分析，再提取资产'); return }
  buildExtractQueue()
  wizard.started = true
  persistDraft()
  const first = extractQueue.value.find((x) => x.status === 'pending')
  if (first) activeQueueKey.value = first.key
}
function persistDraft() {
  try {
    const snapshot = extractQueue.value.map((q) => ({
      key: q.key, kind: q.kind, name: q.name,
      status: q.status === 'loading' ? 'pending' : q.status, card: q.card || null, meta: q.meta || {},
    }))
    saveExtractDraft(pid, snapshot).catch(() => {})
    // 2026-09-18 修：全终态（无 pending/done）也保留 draft——刷新后 restore 置 wizard.started=true，
    // 否则用户「跳过剩余」后刷新又会被 stage 新分支拉回 extract（死循环）。
  } catch (_) {}
}
async function restoreExtractDraft() {
  try {
    const r = await getExtractDraft(pid)
    if (!r || !r.has_draft || !Array.isArray(r.queue) || !r.queue.length) return
    const restored = r.queue.map((q) => ({
      key: q.key, kind: q.kind, name: q.name,
      status: q.status === 'loading' ? 'pending' : q.status || 'pending', card: q.card || null, meta: q.meta || {},
    }))
    extractQueue.value = restored
    const first = restored.find((q) => q.status === 'done') || restored.find((q) => q.status === 'pending')
    activeQueueKey.value = first ? first.key : restored[0] ? restored[0].key : ''
    wizard.started = true
    const done = restored.filter((q) => q.status === 'done').length
    const created = restored.filter((q) => q.status === 'created').length
    if (done || created) toast('↻ 已恢复提取进度：' + done + ' 张已生成待确认 · ' + created + ' 张已创建')
  } catch (_) {}
}

// ── 参考图生成（右侧面板：胶囊多选目标，默认全部资产）──
// refTargets：空数组 = 全选（默认）；非空 = 显式勾选集合；点「全部资产」胶囊恢复全选
const refTargets = ref([])
const refStatusMap = ref({}) // asset_id → {count, chain_count, complete}（参考图链式完成度）
const refBatchIds = computed(() => {
  const all = filteredAssets.value.map((a) => a.id).filter(Boolean)
  return refTargets.value.length === 0 ? all : refTargets.value.filter((id) => all.includes(id))
})
const refAllSelected = computed(() => {
  const all = filteredAssets.value.map((a) => a.id).filter(Boolean)
  return all.length > 0 && all.every((id) => isTargetOn(id))
})
const refSelectedCount = computed(() => refBatchIds.value.length)
function isTargetOn(id) {
  return refTargets.value.length === 0 || refTargets.value.includes(id)
}
function toggleRefAsset(id) {
  if (refNoneSelected.value) {
    // 全不选态：点某个胶囊 = 只选这一个
    refTargets.value = [id]
  } else if (refTargets.value.length === 0) {
    // 全选态：点某个胶囊 = 从全选里排除它（转显式集合）
    const all = filteredAssets.value.map((a) => a.id).filter(Boolean)
    refTargets.value = all.filter((x) => x !== id)
  } else {
    refTargets.value = refTargets.value.includes(id)
      ? refTargets.value.filter((x) => x !== id)
      : [...refTargets.value, id]
  }
}
function selectAllRef() { refTargets.value = [] }
// 全不选：refTargets 非空且等于全部 id
const refNoneSelected = computed(() => {
  const all = filteredAssets.value.map((a) => a.id).filter(Boolean)
  return all.length > 0 && refTargets.value.length === all.length && all.every((id) => refTargets.value.includes(id))
})
function toggleSelectAllRef() {
  if (refNoneSelected.value) {
    refTargets.value = []
  } else {
    refTargets.value = filteredAssets.value.map((a) => a.id).filter(Boolean)
  }
}
function invertRefSelection() {
  const all = filteredAssets.value.map((a) => a.id)
  const current = refBatchIds.value
  refTargets.value = all.filter((id) => !current.includes(id))
}
function selectIncompleteRef() {
  refTargets.value = filteredAssets.value.filter((a) => !isRefComplete(a.id)).map((a) => a.id)
  if (refTargets.value.length === filteredAssets.value.length) refTargets.value = []
}
function isRefComplete(id) { return !!(refStatusMap.value[id] && refStatusMap.value[id].complete) }
const refAssetsMeta = computed(() => filteredAssets.value.map((a) => ({
  id: a.id,
  name: a.name || '',
  promptLen: (a.prompt || a.description || '').trim().length,
  refComplete: isRefComplete(a.id),
})))
async function loadRefStatus() {
  try {
    const r = await getAssetsReferenceStatus(pid)
    const m = {}
    for (const it of r.items || []) if (it && it.asset_id) m[it.asset_id] = it
    refStatusMap.value = m
  } catch (_) { /* 完成度拉取失败不影响主流程 */ }
}
watch(refTargets, (v) => {
  const all = filteredAssets.value.map((a) => a.id).filter(Boolean)
  if (v.length && !v.some((id) => all.includes(id))) refTargets.value = []
})
function onRefGenDone() { loadAssets(); loadRefStatus() }

// ── 全局模型配置（顶部「创作模型条」唯一来源）──
const settings = usePersistedState('wn_settings', {})
function buildModelConfig() {
  const mode = createMode.value === 'local' ? 'local' : 'online'
  const sec = settings.modelSettings?.create
  if (mode === 'local') {
    const localCfg = sec?.local || {}
    return { provider: 'local', model: localCfg.model || '', force_local: true }
  }
  if (!sec) return { provider: 'local', model: '', apiBase: '', apiKey: '' }
  const online = sec.online || {}
  return {
    provider: online.provider || sec.provider || 'local',
    model: online.model || '',
    apiBase: online.baseUrl || '',
    apiKey: online.apiKey || '',
  }
}

// ── 挂载 / 卸载 ──
onMounted(async () => {
  await loadProjectTitle()
  await Promise.allSettled([loadStory(), loadDetailed(), loadNine()])
  if (hasDetailed.value) importOpen.value = false
  initExtract()
  // 扩写运行中恢复
  try {
    const j = await fetch('/api/v1/llm-logs?kind=expand&project_id=' + encodeURIComponent(pid) + '&status=running&limit=5').then((r) => r.json())
    if ((j.data && j.data.logs || []).find((x) => x.kind === 'expand')) {
      expandState.running = true
      expandState.status = 'running'
      expandState.stepName = '恢复中…（刷新前扩写仍在后端执行）'
      appendExpandLog('↻ 检测到刷新前的扩写调用仍在执行，已恢复进度监听，结果出现后自动展示')
      expandSub = ws.subscribe('expand-' + pid, (evt, data) => {
        if (evt === 'start' || evt === 'step') {
          if (data.steps) expandState.steps = data.steps
          if (typeof data.step === 'number') expandState.cursor = data.step
          if (data.step_name) expandState.stepName = data.step_name
          if (typeof data.progress === 'number') expandState.progress = data.progress
          if (data.model) expandState.model = data.model
          if (data.trace_id) expandState.traceId = data.trace_id
          if (data.log) appendExpandLog(data.log)
        } else if (evt === 'log') {
          if (data.log) appendExpandLog(data.log)
        } else if (evt === 'completed') { expandState.progress = 1; expandState.stepName = '完成' }
        else if (evt === 'failed') {
          expandState.status = 'failed'; expandState.stepName = '失败'
          expandState.failReason = data.log || data.reason || '未知失败原因'
          appendExpandLog('❌ ' + expandState.failReason)
        }
      })
      const poll = async () => {
        if (!expandState.running) return
        try {
          const r = await getDetailedStory(pid)
          if (r && r.has_detailed) {
            detailedStory.value = r.detailed_story
            storySummary.value = r.summary || null
            detailedOpen.value = true
            importOpen.value = false
            expandState.cursor = expandState.steps.length - 1
            expandState.progress = 1
            expandState.stepName = '完成'
            expandState.done = true
            expandState.status = 'done'
            expandState.running = false
            appendExpandLog('✅ 恢复完成：刷新前发起的扩写已产出详细剧本')
            loadStory(); loadNine()
            if (expandSub) { expandSub(); expandSub = null }
            return
          }
        } catch (_) {}
        setTimeout(poll, 4000)
      }
      setTimeout(poll, 2000)
    }
  } catch (_) {}
  // 九域运行中恢复 + 轮询补拉
  if (!nineDomains.value) {
    ;(async () => {
      let probe = 0
      try {
        const j = await fetch('/api/v1/llm-logs?kind=nine&project_id=' + encodeURIComponent(pid) + '&status=running&limit=5').then((r) => r.json())
        if ((j.data && j.data.logs || []).find((x) => x.kind === 'nine')) nineAnalyzing.value = true
      } catch (_) {}
      while (!nineDomains.value && probe < 15) {
        probe++
        try {
          const r = await getNineDomains(pid)
          if (r && r.has_result && r.domains) {
            nineDomains.value = r.domains
            nineModel.value = r.model || ''
            nineUpdatedAt.value = r.updated_at || null
            nineAnalyzing.value = false
            return
          }
        } catch (_) {}
        await new Promise((resolve) => setTimeout(resolve, 3000))
      }
      nineAnalyzing.value = false
    })()
  }
  await restoreExtractDraft()
  ready.value = true
})
onUnmounted(() => {
  if (expandTimer) clearInterval(expandTimer); expandTimer = null
  if (expandSub) { expandSub(); expandSub = null }
})
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div class="head-top">
        <h1 class="p5-title">🖼 资产初始化</h1>
        <ProjectModelBar stage="create" class="head-model" />
        <div class="head-actions">
          <div class="tabs">
            <div class="tab" :class="{ on: scope === 'project' }" @click="scope = 'project'">本集</div>
            <div class="tab" :class="{ on: scope === 'global' }" @click="scope = 'global'">全集</div>
          </div>
          <div class="tabs">
            <div v-for="t in ASSET_TYPES" :key="t.key" class="tab" :class="{ on: tab === t.key }" @click="tab = t.key">{{ t.label }}</div>
          </div>
        </div>
      </div>
      <p class="cold">{{ project.title }} · 资产由「从剧本提取资产」生成；进入资产运营后，可在右侧一键生成角色参考图</p>
    </div>

    <div class="assets-layout">
      <!-- 左侧栏收起触发器（资产运营阶段常驻，单按钮切折叠/展开） -->
      <template v-if="ready && stage === 'ops'">
        <button
          type="button"
          class="aside-trigger"
          :title="asideCollapsed ? '展开「从剧本提取资产」栏' : '收起「从剧本提取资产」栏'"
          @click="asideCollapsed = !asideCollapsed"
        >
          <span class="at-ico">📝</span>
          <span class="at-label">资产提取</span>
          <span class="at-arrow">{{ asideCollapsed ? '▶' : '◀' }}</span>
        </button>
      </template>

      <!-- 左侧：从剧本提取资产（非 ops 阶段始终展开；ops 阶段可折叠） -->
      <aside v-if="ready && (stage !== 'ops' || !asideCollapsed)" class="extract-panel">
        <div class="ep-head">
          <h2 class="ep-title">📝 从剧本提取资产</h2>
          <div class="ep-ver">
            <span>剧本 v{{ storyVersion }}</span>
            <span class="ver-dot" :class="{ on: storyHas }">{{ storyHas ? '已保存' : '未保存' }}</span>
          </div>
          <button v-if="stage === 'ops'" type="button" class="btn sm ghost ep-collapse" @click="asideCollapsed = true">◀ 折叠</button>
        </div>

        <div class="stage-stepper">
          <div v-for="s in stageSteps" :key="s.key" class="stage-step" :class="'st-' + s.state" :title="stageStepTitle(s)">
            <span class="st-ico">{{ s.state === 'done' ? '✓' : s.icon }}</span>
            <span>{{ s.label }}</span>
          </div>
        </div>

        <div class="extract-panel-inner">
          <template v-if="ready">
            <!-- 资产运营：完成摘要 + 只读浏览入口 -->
            <div v-if="stage === 'ops'" class="ops-summary">
              <div class="ops-summary-title">✅ 资产提取完成</div>
              <div class="ops-summary-meta">本集已建资产：角色 {{ project.assets.characters.length }} · 场景 {{ project.assets.scenes.length }} · 道具 {{ project.assets.props.length }}</div>
              <div class="ops-summary-acts">
                <button type="button" class="btn sm ghost" @click="storyViewOpen = true">📖 查看扩写与九域（只读）</button>
              </div>
            </div>

            <!-- 提取向导 -->
            <div v-else-if="stage === 'extract'" class="extract-wizard">
              <!-- 未开始向导：明确两个入口（开始提取 / 只要已建跳过剩余） -->
              <div v-if="!wizard.started && !extractQueue.length" class="ew-entry">
                <div class="ew-entry-t">扩写剧本已就绪，接下来怎么处理这 {{ totalToExtract }} 项资产？</div>
                <div class="ew-entry-acts">
                  <button type="button" class="btn-premium" :disabled="!canExtract" @click="startWizard">✨ 开始逐项提取（{{ totalToExtract }}）</button>
                  <button type="button" class="btn sm ghost" :disabled="!canExtract" @click="skipAllRemainingDirect">⏭ 只要已建的 {{ createdAssetCount }} 个，跳过剩余直达运营</button>
                </div>
                <p class="ew-entry-hint muted">逐项提取：每个资产单独调模型生成，可追问、可确认、可跳过；只要已建资产可一键跳过剩余，之后随时回来补。</p>
              </div>
              <template v-else>
              <p class="ew-tip muted">逐项提取：每个资产单独调用模型生成，可输入优化要求反复追问；确认后创建为本集资产。</p>
              <div class="ew-queue">
                <div v-for="g in queueGroups" :key="g.kind" class="ew-group">
                  <div class="ew-group-label">{{ g.label }}<span class="ew-group-n">{{ g.done }}/{{ g.items.length }}</span>
                    <button type="button" class="ew-group-all" @click.stop="toggleGroupAll(g)" title="全选/全不选本组已生成项">全选</button>
                  </div>
                  <div class="ew-items">
                    <button
                      v-for="it in g.items"
                      :key="it.key"
                      type="button"
                      class="ew-item"
                      :class="{ on: activeQueueKey === it.key, done: it.status === 'done', created: it.status === 'created', skipped: it.status === 'skipped', loading: it.status === 'loading' }"
                      @click="pickQueueItem(it.key)"
                      :title="it.status === 'created' ? '已创建' : it.name"
                    >
                      <span
                        v-if="it.status === 'done'"
                        class="ew-cb"
                        :class="{ on: it.checked }"
                        @click.stop="it.checked = !it.checked"
                        :title="it.checked ? '取消勾选' : '勾选后可批量创建'"
                      >{{ it.checked ? '☑' : '☐' }}</span>
                      <span class="ew-ico">{{ it.status === 'created' ? '✅' : it.status === 'done' ? '✓' : it.status === 'loading' ? '⏳' : it.status === 'skipped' ? '⏭' : '○' }}</span>
                      <span class="ew-name">{{ it.name }}</span>
                    </button>
                  </div>
                </div>
              </div>

              <div v-if="activeItem" class="ew-work">
                <div class="ew-work-head">
                  <span class="ew-type">{{ kindLabel(activeItem.kind) }}</span>
                  <span class="ew-name">{{ activeItem.name }}</span>
                  <span class="ew-st" :class="activeItem.status">{{ wizardStatusText(activeItem) }}</span>
                </div>
                <template v-if="activeItem.card">
                  <div class="ew-field">
                    <label>描述 <span class="ew-len" :class="{ bad: lenOf(activeItem.card.description) > 0 && lenOf(activeItem.card.description) < 10 }">{{ lenOf(activeItem.card.description) }} 字</span></label>
                    <textarea rows="3" v-model="activeItem.card.description"></textarea>
                  </div>
                  <div class="ew-field">
                    <label>生图提示词 <span class="ew-len" :class="{ bad: lenOf(activeItem.card.prompt) < 10 }">{{ lenOf(activeItem.card.prompt) }} 字（≥10）</span></label>
                    <textarea rows="4" v-model="activeItem.card.prompt"></textarea>
                  </div>
                  <div class="ew-field">
                    <label>一致性锚点</label>
                    <textarea rows="2" v-model="activeItem.card.consistency_sentence"></textarea>
                  </div>
                  <div v-if="activeItem.kind === 'role'" class="ew-field">
                    <label>身份卡草稿（服装/发型/体型）</label>
                    <textarea rows="3" :value="identityDraftText" @input="onIdentityDraftInput" placeholder="outfit / hairstyle / body_type，参考图提示词锚定来源"></textarea>
                  </div>
                  <div v-if="(activeItem.meta.missing || []).length" class="ew-missing">⚠ 缺失字段：{{ activeItem.meta.missing.join('、') }}（可输入优化要求追问补全）</div>
                </template>
                <div class="ew-field ew-feedback">
                  <textarea v-model="wizard.feedback" placeholder="不满意？输入优化要求后点「重新生成」，如：服装改为深色大衣、去掉疤痕、场景加霓虹灯…"></textarea>
                </div>
                <div class="ew-acts">
                  <button
                    type="button"
                    class="btn-premium"
                    :disabled="wizard.busy"
                    :title="genBtnTitle"
                    @click="genActive"
                  >
                    <template v-if="wizard.busy && wizard.batchMode">⏳ 一键生成 {{ wizard.batchIndex }}/{{ wizard.batchTotal }}…</template>
                    <template v-else-if="wizard.busy">⏳ 生成中…</template>
                    <template v-else-if="activeItem.card">🔁 按反馈重新生成</template>
                    <template v-else>✨ 生成资产卡</template>
                  </button>
                  <button
                    type="button"
                    class="btn-premium"
                    :disabled="wizard.busy || !pendingCount"
                    title="依次自动生成所有未生成的资产卡（精简上下文，不重复全量 Prompt）"
                    @click="genBatchAll"
                  >⚡ 一键生成全部{{ pendingCount ? '（' + pendingCount + '）' : '' }}</button>
                  <button
                    v-if="checkedDoneCount"
                    type="button"
                    class="btn sm"
                    :disabled="wizard.busy"
                    :title="'勾选了 ' + checkedDoneCount + ' 个已生成资产，一键批量创建（提示词不足 10 字的自动排除）'"
                    @click="batchCreateSelected"
                  >🗂 批量创建所选（{{ checkedDoneCount }}）</button>
                  <button
                    v-if="activeItem.card"
                    type="button"
                    class="btn sm"
                    :disabled="wizard.busy || !promptOk"
                    :title="promptOk ? '创建为本集资产卡（身份卡草稿一并落库）' : '生图提示词不足 10 字，先完善或「按反馈重新生成」'"
                    @click="confirmActive"
                  >✅ 确认创建</button>
                  <button v-if="activeItem.card" type="button" class="btn sm ghost" :disabled="wizard.busy" @click="skipActive">⏭ 跳过</button>
                  <button
                    v-if="canSkipRemaining"
                    type="button"
                    class="btn sm ghost"
                    :disabled="wizard.busy"
                    title="跳过剩余 N 项提取，直接进入资产运营，可一键生成资产参考图（之后可「继续逐项提取」回来补充）"
                    @click="skipRemainingExtract"
                  >⏭ 跳过剩余（{{ pendingCount }}）→ 一键生成参考图</button>
                </div>
              </div>
              <div v-else class="ew-empty">点击上方清单项开始逐项提取</div>
              </template>
            </div>

            <!-- 导入 / 扩写 / 九域：剧本导入面板 -->
            <div v-else-if="stage === 'import' || stage === 'expand' || stage === 'nine'">
              <div v-if="hasDetailed && !importOpen" class="import-folded" @click="importOpen = true">
                <span class="if-icon">📥</span>
                <span class="if-text">剧本 v{{ storyVersion }} 已导入并扩写</span>
                <span class="if-act"><span class="link">▸ 展开只读</span></span>
              </div>
              <div v-show="!hasDetailed || importOpen" class="import-open" :class="{ 'import-readonly': hasDetailed }">
                <!-- 只读剧本视图 -->
                <div v-if="hasDetailed" class="import-ro">
                  <div class="ro-head">
                    <span class="ro-title">只读剧本</span>
                    <button type="button" class="btn sm ghost ro-fold" @click="importOpen = false">▾ 折叠</button>
                  </div>
                  <div class="ro-row"><span class="ro-label">剧本来源</span><span class="ro-val">{{ sourceLabel }}</span></div>
                  <div class="ro-row"><span class="ro-label">原始剧本</span><pre class="ro-story">{{ storyText || extract.pastedStory || '（无剧本内容）' }}</pre></div>
                  <div class="ro-row"><span class="ro-label">落库位置</span><span class="ro-val">项目剧本库 · projects/{{ pid }} · story_text（v{{ storyVersion }}）</span></div>
                </div>
                <!-- 导入表单 -->
                <template v-else>
                  <div class="extract-source">
                    <label class="extract-option" :class="{ on: extract.storySource === 'project' }">
                      <input type="radio" value="project" v-model="extract.storySource" :disabled="hasDetailed" />
                      <div>
                        <div class="opt-title">使用项目已导入的场次/分镜</div>
                        <div class="opt-desc">共 {{ extract.segmentCount }} 个场次；将读取所有片段的场景描述与分镜文本进行分析</div>
                      </div>
                    </label>
                    <label class="extract-option" :class="{ on: extract.storySource === 'paste' }">
                      <input type="radio" value="paste" v-model="extract.storySource" :disabled="hasDetailed" />
                      <div>
                        <div class="opt-title">粘贴剧本/故事全文</div>
                        <div class="opt-desc">适用于尚未进行分场拆解的项目</div>
                      </div>
                    </label>
                  </div>
                  <div v-if="extract.storySource === 'paste'" class="extract-drop">
                    <textarea
                      v-model="extract.pastedStory"
                      class="extract-story"
                      :class="{ over: extract.dragOver }"
                      :disabled="hasDetailed"
                      placeholder="在此粘贴完整剧本或故事…"
                      @dragenter.prevent="onDragEnter"
                      @dragover.prevent="onDragOver"
                      @dragleave.prevent="onDragLeave"
                      @drop.prevent="onDrop"
                    ></textarea>
                    <div v-if="!extract.pastedStory.trim() && !extract.dragOver" class="extract-drop-hint">
                      <span>📎 拖入 .txt / .md / .srt / .docx 文件到此处</span>
                      <span class="sub">或直接粘贴文本</span>
                    </div>
                    <div v-if="extract.dragOver" class="extract-drop-hint over">松开即可导入</div>
                    <input ref="extractFileInputRef" type="file" accept=".txt,.md,.srt,.docx" style="display:none" @change="onExtractFileChange" />
                    <div class="extract-formats">
                      <span>支持格式：txt / markdown / srt（自动剔除时间轴） / docx（纯前端 OOXML 解压）</span>
                      <span class="link" @click="clickExtractFile">点击选择文件</span>
                    </div>
                    <div v-if="extract.uploadedFileName" class="extract-file-tag">
                      <span>📄 {{ extract.uploadedFileName }}</span>
                      <span class="link" @click="extract.uploadedFileName = ''; extract.pastedStory = ''">清除</span>
                    </div>
                  </div>
                </template>

                <!-- 扩写进度 -->
                <div v-if="expandState.running || expandState.status" class="expand-progress">
                  <div class="ep-head">
                    <span class="ep-title">
                      <template v-if="expandState.status === 'done'">✅ 剧本扩写完成</template>
                      <template v-else-if="expandState.status === 'failed'">❌ 剧本扩写失败</template>
                      <template v-else>✨ 剧本扩写中…</template>
                    </span>
                    <span>已耗时 {{ expandState.elapsedSec }}s</span>
                  </div>
                  <div class="ep-bar">
                    <div class="ep-fill" :class="{ 'ep-fail': expandState.status === 'failed' }" :style="{ width: expandState.progress * 100 + '%' }"></div>
                  </div>
                  <ol class="ep-steps">
                    <li v-for="(s, i) in expandState.steps" :key="i" :class="{ done: expandState.status === 'done' || i < expandState.cursor, active: expandState.status !== 'done' && i === expandState.cursor }">
                      <span>{{ expandState.status === 'done' || i < expandState.cursor ? '✓' : i === expandState.cursor ? '▶' : '○' }}</span>
                      <span>{{ s }}</span>
                    </li>
                  </ol>
                  <div class="ep-meta">
                    <span>{{ expandState.stepName }}<template v-if="expandState.model"> · 模型 {{ expandState.model }}</template></span>
                    <span v-if="expandState.steps.length">{{ Math.max(0, expandState.cursor + 1) }}/{{ expandState.steps.length }}</span>
                  </div>
                  <div v-if="expandState.status === 'failed' && expandState.failReason" class="ep-failreason">失败原因：{{ expandState.failReason }}</div>
                  <div v-if="expandState.traceId" class="ep-trace">trace_id: {{ expandState.traceId }}</div>
                </div>
              </div>
            </div>
          </template>
        </div>

        <!-- 吸底操作（按阶段） -->
        <div class="modal-acts">
          <template v-if="stage === 'import' || stage === 'expand'">
            <button v-if="expandState.running" type="button" class="btn sm ghost" disabled>✨ 扩写中…</button>
            <button
              v-else
              type="button"
              class="btn sm ghost"
              :disabled="!canExpand || (extract.storySource === 'paste' && !extract.pastedStory.trim())"
              :title="expandBtnTitle"
              @click="runExpand"
            >✨ 剧本扩写</button>
          </template>
          <template v-else-if="stage === 'nine'">
            <span class="stage-hint">🧭 九域结果见右侧，满意后进提取</span>
            <button
              type="button"
              class="btn-premium"
              :disabled="!canExtract"
              @click="startWizard"
            >🚀 开始逐项提取</button>
          </template>
          <template v-else-if="stage === 'extract'">
            <template v-if="extractQueue.length">
              <span class="stage-hint">✅ 已生成 {{ extractStats.done }} · 已创建 {{ extractStats.created }} · 待提取 {{ extractStats.pending }}</span>
              <button
                v-if="canSkipRemaining"
                type="button"
                class="btn sm ghost"
                title="跳过剩余 N 项提取，直接进入资产运营，可一键生成资产参考图"
                @click="skipRemainingExtract"
              >⏭ 跳过剩余（{{ pendingCount }}）→ 资产运营</button>
            </template>
            <button
              v-else
              type="button"
              class="btn-premium"
              :disabled="!canExtract"
              title="需先完成剧本扩写与九域分析"
              @click="startWizard"
            >🚀 开始逐项提取</button>
          </template>
          <template v-else-if="stage === 'ops'">
            <button v-if="canContinueExtract" type="button" class="btn sm ghost" @click="startWizard">➕ 继续逐项提取</button>
            <span v-else class="stage-hint">✅ 资产提取完成，本集资产见右侧</span>
          </template>
        </div>
      </aside>

      <!-- 中间：资产区 -->
      <div class="assets-main">
        <!-- 详细剧本（扩写产出）+ 九域：仅非资产运营阶段展示（ops 经 story-view 只读弹窗查看） -->
        <div v-if="(detailedStory || storyLoading) && stage !== 'ops'" class="detailed-panel" :class="{ open: detailedOpen }">
          <div class="dp-header" @click="detailedOpen = !detailedOpen">
            <span class="dp-title">📖 详细剧本（扩写产出）</span>
            <span v-if="storySummary" class="dp-meta"> 角色 {{ storySummary.characters_count }} · 场景 {{ storySummary.scenes_in_setting_count }} · 道具 {{ storySummary.props_count }} · 分场 {{ storySummary.scene_chapters_count }}</span>
            <div class="dp-actions">
              <template v-if="detailedStory">
                <button v-if="!nineAnalyzing && !nineDomains && stage === 'nine'" type="button" class="btn sm nine-btn" @click.stop="onAnalyzeNine">🧭 九域分析</button>
                <button v-else-if="!nineAnalyzing && nineDomains" type="button" class="btn sm ghost" @click.stop="onAnalyzeNine">🔄 重新分析</button>
                <span v-else-if="nineAnalyzing && !nineDomains" class="nine-loading">🧭 九域分析中…</span>
              </template>
            </div>
            <span class="dp-toggle">{{ detailedOpen ? '▾' : '▸' }}</span>
          </div>
          <!-- 九域分析独立区块（不与剧本扩写混在一起） -->
          <div v-if="nineDomains && detailedStory && stage === 'nine'" class="nine-panel">
            <div class="nine-panel-head">
              <span class="dp-section-title">🧭 九域分析<template v-if="nineModel"> · 模型 {{ nineModel }}</template><template v-if="nineUpdatedAt"> · {{ new Date(nineUpdatedAt * 1000).toLocaleString() }}</template></span>

            </div>
            <div v-if="nineVerdict" class="nine-verdict" :class="nineVerdict.pass ? 'nv-pass' : 'nv-fail'">
              <span v-if="nineVerdict.pass" class="nv-text">✅ 九域评估通过</span>
              <span v-else class="nv-text">⚠ 需优化 {{ nineVerdict.weakKeys.length }} 个域：{{ nineVerdict.weakNames.join('、') }}</span>
              <button v-if="!nineVerdict.pass && stage === 'nine' && !nineAnalyzing && !expandState.running" type="button" class="btn sm nv-rebtn" @click.stop="reExpandWithHints">🔄 按建议重新扩写</button>
              <span v-else-if="!nineVerdict.pass && (nineAnalyzing || expandState.running)" class="nv-text">优化中…</span>
            </div>
            <div v-if="nineCompareText" class="nine-compare">📊 {{ nineCompareText }}</div>
            <div class="nine-grid">
              <div v-for="d in nineDomains" :key="d.key" class="nine-card" :class="nineScoreCls(d.score)">
                <div class="nine-head">
                  <span class="nine-ico">{{ d.icon }}</span>
                  <span class="nine-name">{{ d.name }}</span>
                  <span class="nine-score" :title="'评分 ' + d.score + ' / 10'">★ {{ d.score }}<template v-if="Number(d.score) === 0"> · 未返回</template></span>
                </div>
                <div class="nine-summary">{{ d.summary }}</div>
                <details
                  v-if="d.detail || d.advice || isNineMissing(d) || Number(d.score) < 7"
                  :open="expandedNineKey === d.key"
                  @toggle="onNineToggle(d.key, )"
                >
                  <summary>详情与建议</summary>
                  <p v-if="d.detail" class="nine-text">{{ d.detail }}</p>
                  <p v-if="d.advice" class="nine-advice">💡 {{ d.advice }}</p>
                  <div class="nine-acts">
                    <button
                      v-if="isNineMissing(d)"
                      type="button"
                      class="btn sm nine-complete-btn"
                      :disabled="nineCompleting === d.key"
                      @click.stop="onCompleteDomain(d.key)"
                    >{{ nineCompleting === d.key ? '补全中…' : '🔁 补全该域' }}</button>
                    <button
                      v-if="!nineAnalyzing && !expandState.running && Number(d.score) < 7"
                      type="button"
                      class="btn sm nine-reone-btn"
                      @click.stop="reExpandOneDomain(d)"
                    >🔄 按此域重扩写</button>
                  </div>
                </details>
              </div>
            </div>
          </div>
          <div v-if="detailedOpen && detailedStory" class="dp-body">
            <div v-if="storySummary && (storySummary.tone || storySummary.theme || storySummary.conflict)" class="dp-section">
              <div class="dp-section-title">设定 · 总基调</div>
              <div class="dp-tone-grid">
                <div v-if="storySummary.tone" class="dp-tone-item"><span class="muted">基调</span> {{ storySummary.tone }}</div>
                <div v-if="storySummary.theme" class="dp-tone-item"><span class="muted">主题</span> {{ storySummary.theme }}</div>
                <div v-if="storySummary.conflict" class="dp-tone-item"><span class="muted">核心冲突</span> {{ storySummary.conflict }}</div>
              </div>
            </div>


            <div v-if="detailedStory.setting?.characters?.length" class="dp-section">
              <div class="dp-section-title">设定 · 角色（{{ detailedStory.setting.characters.length }}）</div>
              <div class="dp-char-grid">
                <div
                  v-for="(c, i) in detailedStory.setting.characters"
                  :key="'dc_' + i"
                  class="dp-char-chip" :class="{ extracting: activeExtractKind === 'role' && activeExtractName === c.name, 'dp-char-chip-empty': !c.desc }"
                  :title="c.desc || '（未生成描述，请重新触发扩写）'"
                >
                  <span class="dp-char-name">{{ c.name || '—' }}</span>
                  <span v-if="c.role" class="dp-char-role">{{ c.role }}</span>
                  <span v-if="c.desc" class="dp-char-desc">{{ c.desc }}</span>
                </div>
              </div>
            </div>
            <div v-if="detailedStory.setting?.scenes?.length" class="dp-section">
              <div class="dp-section-title">设定 · 场景（{{ detailedStory.setting.scenes.length }}）</div>
              <div class="dp-char-list">
                <div v-for="(c, i) in detailedStory.setting.scenes" :key="'dss_' + i" class="dp-char-item" :class="{ extracting: activeExtractKind === 'scene' && activeExtractName === c.name }">
                  <span class="dp-char-name">{{ c.name || '—' }}</span>
                  <span v-if="c.desc" class="dp-char-desc">{{ c.desc }}</span>
                </div>
              </div>
            </div>
            <div v-if="detailedStory.setting?.props?.length" class="dp-section">
              <div class="dp-section-title">设定 · 道具（{{ detailedStory.setting.props.length }}）</div>
              <div class="dp-char-list">
                <div v-for="(c, i) in detailedStory.setting.props" :key="'dp_' + i" class="dp-char-item" :class="{ extracting: activeExtractKind === 'prop' && activeExtractName === c.name }" :title="c.consistency_sentence || ''">
                  <span class="dp-char-name">{{ c.name || '—' }}</span>
                  <span v-if="c.description" class="dp-char-desc">{{ c.description }}</span>
                </div>
              </div>
            </div>
            <div v-if="detailedStory.scenes?.length" class="dp-section">
              <div class="dp-section-title">分场描述（{{ detailedStory.scenes.length }}）</div>
              <div class="dp-scene-list">
                <div v-for="(sc, i) in detailedStory.scenes" :key="'sc_' + i" class="dp-scene-card">
                  <div class="dp-scene-head">
                    <span class="dp-scene-idx">第 {{ i + 1 }} 场</span>
                    <span class="dp-scene-title">{{ sc.title || '（无标题）' }}</span>
                  </div>
                  <div class="dp-scene-meta">
                    <span v-if="sc.location"><span class="muted">地点</span> {{ sc.location }}</span>
                    <span v-if="sc.time"><span class="muted">时间</span> {{ sc.time }}</span>
                    <span v-if="sc.weather"><span class="muted">天气</span> {{ sc.weather }}</span>
                  </div>
                  <div v-if="sc.characters?.length"><span class="muted">出场</span> {{ sc.characters.join('、') }}</div>
                  <div v-if="sc.beat"><span class="muted">节拍</span> {{ sc.beat }}</div>
                  <div v-if="sc.description" class="dp-scene-desc" v-html="highlightNine(sc.description)"></div>
                  <div v-if="sc.dialogue" class="dp-scene-dialogue"><template v-if="Array.isArray(sc.dialogue)"><div v-for="(dlg,di) in sc.dialogue" :key="di" class="dp-dialogue-line"><span class="dlg-who">{{ dlg.who }}：</span><span class="dlg-line">{{ dlg.line }}</span></div></template><template v-else><div v-for="(line,li) in String(sc.dialogue).split(String.fromCharCode(10)).filter(Boolean)" :key="li" class="dp-dialogue-line"><span v-if="line.includes(String.fromCharCode(65306))" class="dlg-who">{{ line.split(String.fromCharCode(65306))[0] }}：</span><span class="dlg-line">{{ line.includes(String.fromCharCode(65306)) ? line.split(String.fromCharCode(65306)).slice(1).join(String.fromCharCode(65306)) : line }}</span></div></template></div>
                  <div v-if="sc.summary" class="dp-scene-summary">{{ sc.summary }}</div>
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- 空态引导 -->
        <div v-if="ready && stage !== 'ops' && !detailedStory && !storyLoading" class="stage-empty">
          <div class="stage-empty-icon">{{ stage === 'import' ? '📥' : '✨' }}</div>
          <div class="stage-empty-title">{{ stage === 'import' ? '开始：导入剧本并扩写' : '等待剧本扩写' }}</div>
          <div class="stage-empty-desc">请先在左侧粘贴剧本并点击「✨ 剧本扩写」；扩写完成后将依次进入九域分析 → 提取资产 → 资产运营。</div>
        </div>

        <!-- 提取阶段：已创建资产实时预览 -->
        <div v-if="ready && stage === 'extract'" class="extract-created">
          <div class="extract-created-head">
            <span class="ec-title">📦 已创建资产<span v-if="currentTabAssets.length" class="ec-count">{{ currentTabAssets.length }}</span></span>
            <span class="ec-sub muted">确认创建的资产卡实时展示在这里，可点击预览；进入资产运营后即可生成参考图</span>
          </div>
          <div v-if="currentTabAssets.length" class="extract-grid">
            <div v-for="a in currentTabAssets" :key="a.id" class="asset-card" :class="{ 'ref-generating': runningRefIds.includes(a.id) }" @click="openDetail(a)">
              <div class="thumb-wrap">
                <img :src="a.url" loading="lazy" draggable="false" @click.stop="openLightbox(a.url)" />
                <span v-if="a.roleType" class="badge role" :class="a.roleType">{{ (ROLE_TYPES.find((r) => r.value === a.roleType) || {}).label || a.roleType }}</span>
                <span class="badge type-ico">{{ typeIcon(a.type) }}</span>
                <span v-if="a.isGlobal" class="badge global">全集</span>
                <span v-if="!a.prompt || !a.prompt.trim()" class="badge prompt-missing">⚠ 提示词缺失</span>
                <span v-else-if="a.raw && a.raw.status" class="badge state" :class="a.raw.status">{{ statusLabel(a.raw.status) }}</span>
                <div class="thumb-overlay">
                  <button class="card-act" title="预览大图" @click.stop="openLightbox(a.url)">👁</button>
                  <button class="card-act" :title="a.type === 'role' ? '编辑角色' : '编辑资产'" @click.stop="openDetail(a)">✎</button>
                </div>
              </div>
              <div class="info">
                <div class="name" :title="a.name">{{ a.name }}</div>
                <div class="meta">
                  <template v-if="a.tags.length">
                    <span v-for="t in a.tags.slice(0, 2)" :key="t" class="tag-chip" :title="t">{{ t }}</span>
                  </template>
                  <span v-else class="type-label">{{ typeLabel(a.type) }}</span>
                </div>
              </div>
            </div>
          </div>
          <div v-else class="extract-created-empty">暂无已创建资产 —— 左侧生成资产卡并点「✅ 确认创建」后实时展示在这里</div>
        </div>

        <!-- 资产运营：工具栏 + 网格 -->
        <div v-if="ready && stage === 'ops'" class="ops-main">
          <div class="toolbar">
            <div class="search-box">
              <span class="search-icon">🔍</span>
              <input v-model="search" class="search-input" placeholder="搜索资产名称 / 描述…" />
            </div>
            <div v-if="tagOptions.length" class="tag-bar">
              <span class="tag" :class="{ on: !tagFilter }" @click="tagFilter = ''">全部</span>
              <span v-for="t in tagOptions" :key="t" class="tag" :class="{ on: tagFilter === t }" @click="tagFilter = tagFilter === t ? '' : t">{{ t }}</span>
            </div>
            <div class="spacer"></div>
            <button
              v-if="scope === 'project'"
              class="btn import-btn"
              style="border-color:#f56c6c;color:#f56c6c"
              :disabled="clearing"
              @click="clearAllAssets"
              title="把本集全部资产移入全集档案库（不删除，可在全集复用导回）；⚠ 本集分镜对资产的引用将失效"
            >🗄 清空档案资产{{ clearing ? '…' : '' }}</button>
          </div>

          <div v-if="loading && !currentTabAssets.length" class="skeleton-grid">
            <div v-for="i in 6" :key="i" class="skeleton-card">
              <div class="skeleton-thumb"></div>
              <div class="skeleton-line"></div>
              <div class="skeleton-line short"></div>
            </div>
          </div>
          <div v-else class="asset-grid">
            <div
              v-for="(a, idx) in filteredAssets"
              :key="a.id"
              class="asset-card"
              @click="openDetail(a)"
            >
              <div class="thumb-wrap">
                <img :src="a.url" loading="lazy" draggable="false" @click.stop="openLightbox(a.url)" />
                <span v-if="a.roleType" class="badge role" :class="a.roleType">{{ (ROLE_TYPES.find((r) => r.value === a.roleType) || {}).label || a.roleType }}</span>
                <span class="badge type-ico">{{ typeIcon(a.type) }}</span>
                <span v-if="a.isGlobal" class="badge global">全集</span>
                <span v-if="!a.prompt || !a.prompt.trim()" class="badge prompt-missing">⚠ 提示词缺失</span>
                <span v-else-if="a.raw && a.raw.status" class="badge state" :class="a.raw.status">{{ statusLabel(a.raw.status) }}</span>
                <div class="thumb-overlay">
                  <button class="card-act" title="预览大图" @click.stop="openLightbox(a.url)">👁</button>
                  <button class="card-act" :title="a.type === 'role' ? '编辑角色' : '编辑资产'" @click.stop="openDetail(a)">✎</button>
                  <button v-if="scope === 'global'" class="card-act" title="复用至本集" @click.stop="reuseToLocal(a)">⤵</button>
                  <button v-else class="card-act danger" title="删除" @click.stop="removeAsset(idx)">🗑</button>
                </div>
              </div>
              <div class="info">
                <div class="name" :title="a.name">{{ a.name }}</div>
                <div class="meta">
                  <template v-if="a.tags.length">
                    <span v-for="t in a.tags.slice(0, 2)" :key="t" class="tag-chip" :title="t">{{ t }}</span>
                  </template>
                  <span v-else class="type-label">{{ typeLabel(a.type) }}</span>
                </div>
              </div>
            </div>
            <div v-if="!filteredAssets.length && !loading" class="empty">没有匹配「{{ search || tagFilter }}」的资产，换个关键词试试。</div>
          </div>
        </div>

        <!-- 右侧：参考图生成（资产运营阶段） -->
      </div>

      <!-- 右侧：参考图生成（资产运营阶段；与资产区并排，宽屏三区横排） -->
      <aside v-if="stage === 'ops'" class="ref-queue-panel">
        <div class="rq-head">
          <span class="rq-title">🎯 参考图生成</span>
          <span v-if="refSelectedCount" class="rq-selected-count">已选 {{ refSelectedCount }} 个</span>
        </div>
        <div class="rq-target">
          <span class="rq-label">生成目标</span>
          <div class="rq-chips">
            <button type="button" class="rq-chip rq-chip-all" :class="{ on: refAllSelected }"
              :title="refNoneSelected ? '全不选状态，点恢复全选' : '点切换全选/全不选'" @click="toggleSelectAllRef">
              {{ refNoneSelected ? "⬜ 全不选" : (refAllSelected ? "✅ 全选" : "🔘 已选 " + refBatchIds.length + " 个") }}（{{ filteredAssets.length }}）
            </button>
            <button v-for="a in filteredAssets" :key="a.id" type="button" class="rq-chip"
              :class="{ on: isTargetOn(a.id) && !refNoneSelected, done: isRefComplete(a.id) }"
              :title="(isRefComplete(a.id) ? '✓ 已生成完整参考图 · ' : '') + '点击' + (isTargetOn(a.id) ? '取消' : '选择')"
              @click="toggleRefAsset(a.id)">
              {{ typeLabel(a.type) }} · {{ a.name }}<template v-if="isRefComplete(a.id)"> ✓</template>
            </button>
          </div>
        </div>
        <ReferenceGenPanel :pid="pid" :asset-ids="refBatchIds" :assets-meta="refAssetsMeta" @generated="onRefGenDone" @update:runningIds="onRunningRefIds" />
      </aside>
    </div>

    <!-- 扩写剧本与九域（只读）弹窗 -->
    <div v-if="storyViewOpen" class="modal-mask" @click.self="storyViewOpen = false">
      <div class="modal-box wide story-view" @click.stop>
        <h3>📖 扩写剧本（只读）</h3>
        <!-- 九域独立区块 -->
        <div v-if="nineDomains" class="sv-nine-panel">
          <div class="sv-title">🧭 九域分析
            <span v-if="nineVerdict" class="sv-verdict" :class="nineVerdict.pass ? 'sv-pass' : 'sv-fail'">{{ nineVerdict.pass ? '✅ 评估通过' : '⚠ 需优化 ' + nineVerdict.weakKeys.length + ' 个域' }}</span>
          </div>
          <div class="nine-grid">
            <div v-for="d in nineDomains" :key="d.key" class="nine-card" :class="nineScoreCls(d.score)">
              <div class="nine-head">
                <span class="nine-ico">{{ d.icon }}</span>
                <span class="nine-name">{{ d.name }}</span>
                <span class="nine-score" :title="'评分 ' + d.score + ' / 10'">★ {{ d.score }}<template v-if="Number(d.score) === 0"> · 未返回</template></span>
              </div>
              <div class="nine-summary">{{ d.summary }}</div>
              <details v-if="d.detail || d.advice">
                <summary>详情与建议</summary>
                <p v-if="d.detail" class="nine-text">{{ d.detail }}</p>
                <p v-if="d.advice" class="nine-advice">💡 {{ d.advice }}</p>
              </details>
            </div>
          </div>
        </div>
        <div class="story-view-body">
          <div v-if="storySummary && (storySummary.tone || storySummary.theme || storySummary.conflict)" class="sv-section">
            <div class="sv-title">设定 · 总基调</div>
            <div class="sv-tone-grid">
              <div v-if="storySummary.tone" class="sv-tone-item"><span class="muted">基调</span> {{ storySummary.tone }}</div>
              <div v-if="storySummary.theme" class="sv-tone-item"><span class="muted">主题</span> {{ storySummary.theme }}</div>
              <div v-if="storySummary.conflict" class="sv-tone-item"><span class="muted">核心冲突</span> {{ storySummary.conflict }}</div>
            </div>
          </div>
          <div v-if="detailedStory?.setting?.characters?.length" class="sv-section">
            <div class="sv-title">设定 · 角色（{{ detailedStory.setting.characters.length }}）</div>
            <div class="sv-char-list">
              <div v-for="(c, i) in detailedStory.setting.characters" :key="'svc_' + i" class="sv-char">
                <span class="sv-char-name">{{ c.name || '—' }}</span>
                <span v-if="c.role" class="sv-char-role">{{ c.role }}</span>
                <span v-if="c.desc" class="sv-char-desc">{{ c.desc }}</span>
              </div>
            </div>
          </div>
          <div v-if="detailedStory?.setting?.scenes?.length" class="sv-section">
            <div class="sv-title">设定 · 场景（{{ detailedStory.setting.scenes.length }}）</div>
            <div class="sv-char-list">
              <div v-for="(c, i) in detailedStory.setting.scenes" :key="'svs_' + i" class="sv-char">
                <span class="sv-char-name">{{ c.name || '—' }}</span>
                <span v-if="c.desc" class="sv-char-desc">{{ c.desc }}</span>
              </div>
            </div>
          </div>
          <div v-if="detailedStory?.setting?.props?.length" class="sv-section">
            <div class="sv-title">设定 · 道具（{{ detailedStory.setting.props.length }}）</div>
            <div class="sv-char-list">
              <div v-for="(c, i) in detailedStory.setting.props" :key="'svp_' + i" class="sv-char">
                <span class="sv-char-name">{{ c.name || '—' }}</span>
                <span v-if="c.description" class="sv-char-desc">{{ c.description }}</span>
              </div>
            </div>
          </div>
          <div v-if="detailedStory?.scenes?.length" class="sv-section">
            <div class="sv-title">分场描述（{{ detailedStory.scenes.length }}）</div>
            <div class="sv-scene-list">
              <div v-for="(sc, i) in detailedStory.scenes" :key="'svsc_' + i" class="sv-scene">
                <div class="sv-scene-head">
                  <span class="sv-scene-idx">第 {{ i + 1 }} 场</span>
                  <span class="sv-scene-title">{{ sc.title || '（无标题）' }}</span>
                </div>
                <div class="sv-scene-meta">
                  <span v-if="sc.location"><span class="muted">地点</span> {{ sc.location }}</span>
                  <span v-if="sc.time"><span class="muted">时间</span> {{ sc.time }}</span>
                  <span v-if="sc.weather"><span class="muted">天气</span> {{ sc.weather }}</span>
                </div>
                <div v-if="sc.characters?.length"><span class="muted">出场</span> {{ sc.characters.join('、') }}</div>
                <div v-if="sc.beat"><span class="muted">节拍</span> {{ sc.beat }}</div>
                <div v-if="sc.description" class="sv-scene-desc">{{ sc.description }}</div>
                <div v-if="sc.dialogue" class="sv-scene-dialogue"><template v-if="Array.isArray(sc.dialogue)"><div v-for="(dlg,di) in sc.dialogue" :key="di" class="dp-dialogue-line"><span class="dlg-who">{{ dlg.who }}：</span><span class="dlg-line">{{ dlg.line }}</span></div></template><template v-else><div v-for="(line,li) in String(sc.dialogue).split(String.fromCharCode(10)).filter(Boolean)" :key="li" class="dp-dialogue-line"><span v-if="line.includes(String.fromCharCode(65306))" class="dlg-who">{{ line.split(String.fromCharCode(65306))[0] }}：</span><span class="dlg-line">{{ line.includes(String.fromCharCode(65306)) ? line.split(String.fromCharCode(65306)).slice(1).join(String.fromCharCode(65306)) : line }}</span></div></template></div>
                <div v-if="sc.summary" class="sv-scene-summary">{{ sc.summary }}</div>
              </div>
            </div>
          </div>
        </div>
        <div class="modal-acts">
          <button type="button" class="btn sm" @click="storyViewOpen = false">关闭</button>
        </div>
      </div>
    </div>

    <!-- 受控图片查看（仿文生图弹窗） -->
    <ImageLightbox v-model="lbOpen" :images="lbImages" :start-index="lbIndex" />

    <!-- 角色 / 资产编辑弹窗 -->
    <RoleEditorModal v-model="roleOpen" :role="editingRole" :project-id="pid" @saved="onRoleSaved" @preview="onPreviewEmit" />
    <AssetDetailModal v-model="detailOpen" :asset="detailAsset" :project-id="pid" @saved="onDetailSaved" @preview="onPreviewEmit" />
  </div>
</template>

<style scoped>
/* ── 布局 ── */
.page { padding: 0 24px 24px; }
.page-head { display: flex; flex-direction: column; align-items: stretch; gap: 8px; position: sticky; top: 0; z-index: 30; margin: 4px 0 10px; padding: 10px 0 8px; background: var(--bg, #101319); }
@media (max-width: 1100px) { .page-head { position: relative; } }
.page-head h1 { margin: 0; font-size: 20px; white-space: nowrap; }
.head-top { display: flex; align-items: center; gap: 16px; flex-wrap: wrap; }
.head-model { flex: 1 1 auto; min-width: 0; justify-content: center; }
.cold { font-size: 12px; color: var(--sub); font-weight: 400; }
.muted { color: var(--sub); font-size: 13px; }
.head-actions { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.tabs { display: flex; gap: 6px; background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 4px; }
.tab { padding: 6px 12px; border-radius: 8px; font-size: 13px; color: var(--sub); cursor: pointer; transition: .15s; white-space: nowrap; }
.tab:hover { color: var(--txt); }
.tab.on { background: var(--card-2); color: var(--txt); }
.toolbar { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-bottom: 14px; }

/* ── 详细剧本面板 ── */
.detailed-panel { background: var(--card); border: 1px solid var(--line); border-radius: 12px; overflow: hidden; flex-shrink: 0; }
.detailed-panel.open { box-shadow: 0 2px 12px #0000000f; }
.dp-header { display: flex; align-items: center; gap: 12px; padding: 12px 16px; cursor: pointer; -webkit-user-select: none; user-select: none; }
.dp-header:hover { background: var(--card-2); }
.dp-title { font-weight: 600; font-size: 14px; }
.dp-meta { font-size: 13px; color: var(--sub); }
.dp-toggle { margin-left: auto; font-size: 12px; color: var(--sub); }
.dp-body { padding: 0 16px 16px; display: flex; flex-direction: column; gap: 18px; max-height: 480px; overflow-y: auto; }
.dp-empty { padding: 12px 16px; }
.dp-section { display: flex; flex-direction: column; gap: 8px; }
.dp-section-title { font-size: 12px; font-weight: 600; color: var(--sub); text-transform: uppercase; letter-spacing: .5px; border-bottom: 1px solid var(--line); padding-bottom: 6px; }
.dp-tone-grid { display: flex; flex-wrap: wrap; gap: 12px; }
.dp-tone-item { font-size: 13px; background: var(--card-2); padding: 6px 10px; border-radius: 8px; }
.dp-tone-item .muted { margin-right: 6px; }
.dp-char-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 8px; }
.dp-char-chip { display: flex; align-items: baseline; gap: 6px; flex-wrap: wrap; background: var(--card-2); padding: 8px 12px; border-radius: 10px; border: 1px solid transparent; transition: .15s; }
.dp-char-chip:hover { border-color: var(--pur); }
.dp-char-chip-empty { opacity: .6; border-style: dashed; border-color: var(--line); }
.dp-char-chip .dp-char-name { font-weight: 600; font-size: 13px; }
.dp-char-chip .dp-char-role { font-size: 11px; padding: 1px 6px; background: var(--card); border-radius: 4px; }
.dp-char-chip .dp-char-desc { width: 100%; font-size: 12px; color: var(--sub); line-height: 1.6; white-space: pre-wrap; word-break: break-word; }
.dp-char-list { display: flex; flex-direction: column; gap: 4px; }
.dp-char-item { display: flex; align-items: baseline; gap: 8px; font-size: 13px; padding: 4px 8px; border-radius: 6px; }
.dp-char-item:hover { background: var(--card-2); }
.dp-char-name { font-weight: 500; white-space: nowrap; }
.dp-char-role { white-space: nowrap; }
.dp-char-desc { color: var(--sub); overflow: hidden; text-overflow: ellipsis; }
.dp-scene-list { display: flex; flex-direction: column; gap: 10px; }
.dp-scene-card { background: var(--card-2); border-radius: 10px; padding: 12px 14px; display: flex; flex-direction: column; gap: 6px; }
.dp-scene-head { display: flex; align-items: baseline; gap: 8px; }
.dp-scene-idx { font-size: 12px; color: var(--sub); background: var(--card); border: 1px solid var(--line); border-radius: 6px; padding: 2px 8px; white-space: nowrap; }
.dp-scene-title { font-weight: 600; font-size: 14px; }
.dp-scene-meta { font-size: 13px; color: var(--txt); }
.dp-scene-meta .muted { margin-right: 6px; }
.dp-scene-summary { font-size: 13px; color: var(--sub); line-height: 1.6; white-space: pre-wrap; margin-top: 4px; border-top: 1px dashed var(--line); padding-top: 8px; }
.dp-scene-desc { font-size: 12.5px; color: var(--txt); line-height: 1.7; white-space: pre-wrap; word-break: break-word; background: var(--card); border: 1px solid var(--line); border-radius: 8px; padding: 8px 10px; }
.nine-hl { padding: 0 2px; border-radius: 3px; cursor: help; }
.nine-hl-good { background: rgba(74,222,128,.25); }
.nine-hl-mid { background: rgba(250,204,21,.25); }
.nine-hl-bad { background: rgba(248,113,113,.25); }
.nine-reone-btn { margin-top: 6px; font-size: 11px; padding: 3px 8px; }
.nine-panel { margin: 8px 0 12px; padding: 10px 12px; background: var(--card-2); border: 1px solid var(--line); border-radius: 10px; }
.nine-panel-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
.sv-nine-panel { margin: 12px 0; padding: 12px; background: var(--card-2); border: 1px solid var(--line); border-radius: 10px; }
.dp-scene-dialogue { font-size: 12.5px; color: var(--pur); line-height: 1.6; white-space: pre-wrap; }
.dp-dialogue-line { font-size: 12.5px; line-height: 1.7; }
.dlg-who { color: var(--pur, #8a5cff); font-weight: 600; }
.dlg-line { color: var(--txt); }
.dp-actions { display: inline-flex; align-items: center; gap: 8px; margin-left: auto; }
.nine-btn { border-color: var(--pur); color: var(--pur); }
.nine-loading { font-size: 12px; color: var(--sub); animation: nine-blink 1.2s infinite; }

/* ── 九域 ── */
.nine-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-top: 10px; }
.nine-card { border: 1px solid var(--line); border-radius: 12px; padding: 10px 12px; background: var(--card-2); }
.nine-complete-btn { margin-top: 6px; color: var(--pur); border-color: var(--pur); }
.nine-complete-btn:disabled { opacity: .55; cursor: not-allowed; }
.nine-head { display: flex; align-items: center; gap: 6px; margin-bottom: 6px; }
.nine-ico { font-size: 16px; }
.nine-name { font-weight: 700; font-size: 13px; }
.nine-score { margin-left: auto; font-size: 12px; font-weight: 700; }
.nine-high .nine-score { color: #2ecc71; }
.nine-mid .nine-score { color: #f39c12; }
.nine-low .nine-score { color: #e74c3c; }
.nine-summary { font-size: 12px; color: var(--txt); line-height: 1.5; }
.nine-detail { margin-top: 6px; font-size: 12px; }
.nine-detail summary { cursor: pointer; color: var(--sub); -webkit-user-select: none; user-select: none; }
.nine-text { color: var(--txt); line-height: 1.6; margin: 6px 0 4px; white-space: pre-wrap; }
.nine-advice { color: var(--pur); line-height: 1.6; margin: 4px 0 0; }
.nine-verdict { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 9px 12px; border-radius: 10px; margin-bottom: 12px; font-size: 12.5px; }
.nine-verdict.nv-pass { background: #4ade801a; border: 1px solid rgba(74, 222, 128, .35); color: #4ade80; }
.nine-verdict.nv-fail { background: #ef444414; border: 1px solid rgba(239, 68, 68, .35); color: #f87171; }
.nine-verdict .nv-text { flex: 1 1 auto; }
.nine-verdict .nv-rebtn { flex: 0 0 auto; }
.nine-compare { font-size: 11.5px; padding: 6px 12px; margin-bottom: 12px; background: var(--bg-2); border-radius: 8px; line-height: 1.5; }

/* ── 主布局 ── */
.assets-layout { display: flex; gap: 16px; align-items: flex-start; }
.extract-panel { width: 380px; height: calc(100vh - 220px); max-height: calc(100vh - 220px); overflow: hidden; flex: 0 0 auto; display: flex; flex-direction: column; gap: 12px; padding: 16px; border: 1px solid var(--line); border-radius: 14px; background: var(--card); }
.ep-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-shrink: 0; }
.ep-title { margin: 0; font-size: 16px; }
.ep-ver { font-size: 12px; color: var(--sub); display: flex; align-items: center; gap: 8px; }
.ver-dot { font-size: 11px; padding: 1px 8px; border-radius: 20px; background: var(--bg-2); border: 1px solid var(--line); color: var(--sub); }
.ver-dot.on { color: #4ade80; border-color: #4ade8066; background: #4ade801a; }
.ep-collapse { flex-shrink: 0; }
.extract-panel-inner { flex: 1 1 auto; min-width: 0; min-height: 0; overflow-y: auto; }
.assets-main { flex: 1 1 auto; min-width: 0; display: flex; flex-direction: column; gap: 14px; height: calc(100vh - 220px); overflow-y: auto; padding-right: 2px; }
/* 竖排断点：仅平板/窄窗口（<960px）折叠为单列；桌面宽度保持 左栏+资产区+右侧参考图 三区横排 */
/* 注意：选择器加 .assets-layout 前缀提升特异性，防止被后面 .ref-queue-panel/.extract-panel 详细定义覆盖 */
@media (max-width: 960px) {
  .assets-layout { flex-direction: column; }
  .assets-layout .extract-panel, .assets-layout .ref-queue-panel { position: static; width: 100%; height: auto; max-height: none; }
  .assets-layout .extract-panel { overflow: visible; }
  .assets-layout .extract-panel-inner { overflow-y: visible; }
  .assets-layout .assets-main { flex: 1 1 auto; min-height: 0; overflow-y: auto; padding-right: 0; }
  .assets-layout .aside-trigger { width: 100%; flex-direction: row; justify-content: center; height: auto; padding: 8px 0; }
  .assets-layout .aside-trigger .at-label { writing-mode: initial; }
}

/* ── 剧本导入 ── */
.extract-source { display: flex; flex-direction: column; gap: 10px; }
.extract-option { display: flex; align-items: flex-start; gap: 10px; padding: 12px; border-radius: 10px; border: 1px solid var(--line); cursor: pointer; transition: .15s; }
.extract-option.on { border-color: var(--pur); background: #8a5cff14; }
.extract-option input { margin-top: 3px; }
.opt-title { font-weight: 700; font-size: 14px; }
.opt-desc { font-size: 12px; color: var(--sub); margin-top: 2px; }
.extract-story { width: 100%; min-height: 80px; max-height: 160px; background: var(--bg-2); color: var(--txt); border: 1px solid var(--line); border-radius: 10px; padding: 12px; font-size: 13px; resize: vertical; }
.extract-story.over { border-color: var(--blue); background: #3b82f614; }
.extract-drop { position: relative; }
.extract-drop-hint { position: absolute; top: 0; right: 0; bottom: 0; left: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; pointer-events: none; color: var(--sub); font-size: 13px; text-align: center; gap: 4px; padding: 12px; }
.extract-drop-hint .sub { font-size: 12px; opacity: .8; }
.extract-drop-hint.over { color: var(--blue); font-weight: 700; }
.extract-formats { display: flex; align-items: center; justify-content: space-between; margin-top: 8px; font-size: 11px; color: var(--sub); opacity: .85; }
.extract-formats .link { color: var(--blue); cursor: pointer; }
.extract-file-tag { display: flex; align-items: center; justify-content: space-between; margin-top: 8px; padding: 6px 10px; background: var(--bg-2); border: 1px solid var(--line); border-radius: 8px; font-size: 12px; color: var(--sub); }
.extract-file-tag .link { color: var(--red); cursor: pointer; }

/* ── 导入折叠 / 只读 ── */
.import-folded { display: flex; align-items: center; gap: 8px; padding: 10px 12px; border: 1px dashed var(--line); border-radius: 12px; background: #4ade800f; cursor: pointer; margin-bottom: 10px; transition: .15s; }
.import-folded:hover { border-color: #4ade8080; background: #4ade801a; }
.import-folded .if-icon { font-size: 16px; }
.import-folded .if-text { flex: 1 1 auto; font-size: 12.5px; font-weight: 600; color: var(--txt); }
.import-folded .if-act { font-size: 12px; }
.import-folded .link { color: var(--blue); cursor: pointer; }
.import-ro { display: flex; flex-direction: column; gap: 10px; padding: 4px 0 12px; }
.import-ro .ro-head { display: flex; align-items: center; justify-content: space-between; }
.import-ro .ro-title { font-size: 12px; font-weight: 600; color: var(--sub); }
.import-ro .ro-fold { font-size: 11px; padding: 2px 8px; }
.import-ro .ro-row { display: flex; flex-direction: column; gap: 4px; }
.import-ro .ro-label { font-size: 11px; font-weight: 600; color: var(--sub); }
.import-ro .ro-val { font-size: 12px; color: var(--txt); word-break: break-all; }
.import-ro .ro-story { margin: 0; padding: 10px 12px; max-height: 220px; overflow: auto; background: var(--bg-2); border: 1px solid var(--line); border-radius: 10px; font-size: 12px; line-height: 1.7; color: var(--txt); white-space: pre-wrap; word-break: break-word; font-family: Consolas, Courier New, monospace; }
.import-open.import-readonly textarea, .import-open.import-readonly select, .import-open.import-readonly .extract-option { opacity: .65; cursor: not-allowed; }

/* ── 扩写进度 ── */
.expand-progress { margin-top: 10px; }
.ep-head { display: flex; justify-content: space-between; align-items: center; font-size: 12px; margin-bottom: 4px; }
.ep-title { font-weight: 600; }
.ep-bar { height: 5px; border-radius: 4px; background: var(--bg); overflow: hidden; }
.ep-fill { height: 100%; background: var(--grad, linear-gradient(135deg, #8a5cff, #4f8bf7)); transition: width .3s; }
.ep-fill.ep-fail { background: #e4483a; }
.ep-steps { list-style: none; margin: 6px 0 0; padding: 0; display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: 11px; color: var(--sub); }
.ep-steps li { display: flex; align-items: center; gap: 4px; }
.ep-steps li.done { color: #2fa46a; }
.ep-steps li.active { color: var(--txt); font-weight: 600; }
.ep-meta { display: flex; justify-content: space-between; align-items: center; margin-top: 5px; font-size: 11px; color: var(--sub); }
.ep-failreason { margin-top: 5px; font-size: 11px; color: #e4483a; }
.ep-trace { margin-top: 3px; font-size: 10px; color: var(--sub); }

/* ── 阶段步进器 ── */
.stage-stepper { display: flex; gap: 4px; padding: 8px 0 10px; border-bottom: 1px solid var(--line); margin-bottom: 10px; flex-wrap: nowrap; }
.stage-step { flex: 1 1 0; min-width: 0; display: flex; flex-direction: column; align-items: center; gap: 3px; padding: 5px 2px; border-radius: 10px; font-size: 10.5px; color: var(--sub); transition: .15s; cursor: default; }
.stage-step .st-ico { width: 22px; height: 22px; border-radius: 50%; display: flex; align-items: center; justify-content: center; background: var(--bg-2); border: 1px solid var(--line); font-size: 11px; line-height: 1; }
.stage-step.st-active { color: var(--txt); background: #8a5cff1a; }
.stage-step.st-active .st-ico { background: var(--grad, linear-gradient(135deg, #8a5cff, #4f8bf7)); color: #fff; border-color: transparent; }
.stage-step.st-done { color: var(--txt); }
.stage-step.st-done .st-ico { background: #4ade8029; border-color: #4ade8066; color: #4ade80; }
.stage-step.st-locked { opacity: .5; }
.stage-hint { font-size: 12px; line-height: 1.5; display: inline-block; padding: 4px 0; }

/* ── 提取向导 ── */
.extract-wizard { display: flex; flex-direction: column; gap: 12px; }
.ew-tip { font-size: 12px; line-height: 1.5; }
.ew-len { font-size: 11px; color: var(--sub); margin-left: 8px; font-weight: 400; }
.ew-len.bad { color: #ff7a7a; }
.ew-queue { display: flex; flex-direction: column; gap: 10px; max-height: 300px; overflow-y: auto; padding-right: 2px; }
.ew-entry { border: 1px solid var(--line); border-radius: 14px; padding: 18px; background: var(--card); margin-bottom: 12px; }
.ew-entry-t { font-size: 14px; font-weight: 700; color: var(--txt); margin-bottom: 12px; }
.ew-entry-acts { display: flex; gap: 10px; flex-wrap: wrap; }
.ew-entry-hint { font-size: 12px; margin-top: 10px; }
.ew-group-label { font-size: 12px; font-weight: 600; margin-bottom: 6px; display: flex; justify-content: space-between; align-items: center; }
.ew-group-n { color: var(--sub); font-weight: 400; font-size: 11px; }
.ew-items { display: flex; flex-wrap: wrap; gap: 6px; }
.ew-item { display: flex; align-items: center; gap: 5px; padding: 4px 10px; border: 1px solid var(--line); border-radius: 14px; background: var(--card-2); color: var(--txt); font-size: 12px; cursor: pointer; transition: .15s; }
.ew-item:hover { border-color: var(--pur); }
.ew-item.on { border-color: var(--pur); color: var(--pur); background: color-mix(in srgb, var(--pur) 10%, transparent); }
.ew-item.done { border-color: #3aa76d80; }
.ew-item.created { opacity: .55; }
.ew-item.skipped { opacity: .45; text-decoration: line-through; }
.ew-item.loading { border-color: var(--pur); animation: ew-pulse 1s infinite; }
.ew-cb { font-size: 18px; color: var(--sub); line-height: 1; cursor: pointer; padding: 2px 4px; border-radius: 4px; transition: .15s; } .ew-cb:hover { background: var(--card-2); }
.ew-cb.on { color: #3aa76d; }
.ew-ico { font-size: 11px; }
.ew-name { max-width: 120px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ew-work { border: 1px solid var(--line); border-radius: 12px; padding: 10px; background: var(--card); display: flex; flex-direction: column; gap: 8px; }
.ew-work-head { display: flex; align-items: center; gap: 8px; }
.ew-type { font-size: 10px; padding: 1px 7px; border-radius: 9px; background: color-mix(in srgb, var(--pur) 14%, transparent); color: var(--pur); white-space: nowrap; }
.ew-work-head .ew-name { font-weight: 600; font-size: 13px; max-width: 180px; }
.ew-st { margin-left: auto; font-size: 11px; color: var(--sub); }
.ew-st.done, .ew-st.created { color: #3aa76d; }
.ew-st.loading { color: var(--pur); }
.ew-st.skipped { color: var(--sub); }
.ew-field label { display: block; font-size: 11px; color: var(--sub); margin-bottom: 3px; }
.ew-field textarea { width: 100%; box-sizing: border-box; background: var(--panel); border: 1px solid var(--line); border-radius: 8px; color: var(--txt); font-size: 12px; line-height: 1.5; padding: 6px 8px; resize: vertical; font-family: inherit; }
.ew-missing { font-size: 11px; color: #e08f2e; }
.ew-feedback textarea { min-height: 52px; border: 1px dashed var(--pur); }
.ew-acts { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
.ew-empty { padding: 20px 0; text-align: center; font-size: 12px; color: var(--sub); }

/* ── 通用按钮 ── */
.btn { border: 0; border-radius: 10px; padding: 6px 12px; font-size: 12px; cursor: pointer; }
.btn.sm { font-size: 12px; padding: 5px 10px; }
.btn:not(.ghost) { background: var(--grad); color: #fff; font-weight: 700; }
.btn.ghost { background: transparent; border: 1px solid var(--line); color: var(--sub); }
.btn.ghost:hover { border-color: var(--pink); color: var(--pink); }
.btn:disabled { opacity: .5; cursor: not-allowed; }
.btn-premium { background: var(--grad); color: #fff; border: 0; border-radius: 10px; padding: 8px 16px; font-size: 13px; font-weight: 700; cursor: pointer; }
.btn-premium:disabled { opacity: .5; cursor: not-allowed; }
.modal-acts { display: flex; justify-content: flex-end; gap: 10px; margin-top: 16px; flex-shrink: 0; }

/* ── 弹窗 ── */
.modal-mask { position: fixed; top: 0; right: 0; bottom: 0; left: 0; background: #000000b3; display: flex; align-items: center; justify-content: center; z-index: 50; }
.modal { max-width: 90vw; max-height: 90vh; }
.modal img { max-width: 90vw; max-height: 90vh; border-radius: 12px; }
.modal-box { background: var(--card); border: 1px solid var(--line); border-radius: 14px; padding: 20px; width: 320px; max-height: 85vh; overflow-y: auto; }
.modal-box.wide { width: 680px; }
.modal-box h3 { margin: 0 0 16px; font-size: 16px; }
.input { width: 100%; background: var(--bg-2); color: var(--txt); border: 1px solid var(--line); border-radius: 6px; padding: 6px 8px; font-size: 13px; margin-bottom: 4px; outline: none; }
.input:focus { border-color: var(--pur); }
.link { color: var(--blue); cursor: pointer; }

/* ── 资产运营：摘要 / 触发器 ── */
.ops-summary { display: flex; flex-direction: column; gap: 10px; padding: 14px 12px; border: 1px solid var(--line); border-radius: 14px; background: var(--card); }
.ops-summary-title { font-size: 14px; font-weight: 700; }
.ops-summary-meta { font-size: 12px; color: var(--sub); }
.ops-summary-acts { display: flex; flex-wrap: wrap; gap: 6px; }
.aside-trigger { align-self: stretch; flex: 0 0 auto; width: 44px; height: calc(100vh - 220px); max-height: calc(100vh - 220px); display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; padding: 10px 4px; border: 1px solid var(--line); border-radius: 14px; background: var(--card); cursor: pointer; transition: .15s; color: var(--txt); }
.aside-trigger:hover { border-color: var(--pur); background: var(--card-2); }
.at-ico { font-size: 16px; }
.at-label { writing-mode: vertical-rl; font-size: 12.5px; font-weight: 600; letter-spacing: 2px; }
.at-arrow { font-size: 12px; color: var(--sub); }

/* ── 空态 / 提取已创建 ── */
.stage-empty { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; height: 100%; min-height: 260px; text-align: center; padding: 24px; }
.stage-empty-icon { font-size: 34px; }
.stage-empty-title { font-size: 15px; font-weight: 700; color: var(--txt); }
.stage-empty-desc { font-size: 12.5px; color: var(--sub); max-width: 420px; line-height: 1.6; }
.extract-created { flex-shrink: 0; border: 1px solid var(--line); border-radius: 12px; background: var(--card); padding: 12px 14px; }
.extract-created-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; }
.ec-title { font-size: 14px; font-weight: 700; color: var(--txt); display: flex; align-items: center; gap: 6px; }
.ec-count { font-size: 11px; background: color-mix(in srgb, var(--pur) 14%, transparent); color: var(--pur); border-radius: 10px; padding: 0 7px; }
.ec-sub { font-size: 11.5px; }
.extract-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 10px; }
.extract-created-empty { border: 1px dashed var(--line); border-radius: 10px; padding: 22px 14px; text-align: center; font-size: 12.5px; color: var(--sub); }

/* ── 搜索 / 标签 ── */
.spacer { flex: 1; }
.search-box { position: relative; width: 260px; }
.search-icon { position: absolute; left: 10px; top: 50%; transform: translateY(-50%); font-size: 12px; }
.search-input { width: 100%; background: var(--card); color: var(--txt); border: 1px solid var(--line); border-radius: 10px; padding: 7px 12px 7px 30px; font-size: 13px; outline: none; }
.search-input:focus { border-color: var(--pur); }
.tag-bar { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
.tag-bar .tag { font-size: 12px; padding: 4px 10px; border-radius: 20px; background: var(--card); border: 1px solid var(--line); color: var(--sub); cursor: pointer; transition: .15s; }
.tag-bar .tag.on { background: var(--pur); color: #fff; border-color: var(--pur); }
.import-btn { background: var(--card); border: 1px solid var(--line); color: var(--txt); }
.import-btn:hover { border-color: var(--pur); color: var(--pur); }

/* ── 资产卡 ── */
.skeleton-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 16px; }
.skeleton-card { background: var(--card); border: 1px solid var(--line); border-radius: 14px; overflow: hidden; padding: 10px; }
.skeleton-thumb { aspect-ratio: 1; background: var(--bg-2); border-radius: 10px; animation: pulse 1.4s infinite; }
.skeleton-line { height: 14px; background: var(--bg-2); border-radius: 6px; margin-top: 10px; animation: pulse 1.4s infinite; }
.skeleton-line.short { width: 60%; }
.asset-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 16px; }
.asset-card { position: relative; background: var(--card); border: 1px solid var(--line); border-radius: 14px; overflow: hidden; transition: .18s; cursor: pointer; }
.asset-card:hover { border-color: var(--pur); transform: translateY(-3px); box-shadow: 0 10px 26px #00000047; }
.thumb-wrap { position: relative; aspect-ratio: 3 / 4; background: var(--bg-2); }
.thumb-wrap img { width: 100%; height: 100%; object-fit: cover; cursor: zoom-in; -webkit-user-drag: none; -webkit-user-select: none; user-select: none; }
.thumb-overlay { position: absolute; left: 0; right: 0; bottom: 0; display: flex; align-items: center; justify-content: center; gap: 10px; padding: 26px 0 12px; background: linear-gradient(180deg, transparent, rgba(0, 0, 0, .74)); opacity: 0; transform: translateY(8px); transition: .18s; z-index: 2; }
.asset-card:hover .thumb-overlay { opacity: 1; transform: translateY(0); }
.card-act { width: 32px; height: 32px; display: inline-flex; align-items: center; justify-content: center; border: 0; border-radius: 10px; background: #ffffff29; color: #fff; font-size: 14px; cursor: pointer; -webkit-backdrop-filter: blur(6px); backdrop-filter: blur(6px); transition: .15s; }
.card-act:hover { background: var(--grad); transform: scale(1.08); }
.card-act.danger:hover { background: #e4483a; }
.badge { position: absolute; font-size: 10px; padding: 2px 8px; border-radius: 999px; font-weight: 700; z-index: 3; letter-spacing: .3px; }
.badge.global { left: 8px; bottom: 8px; background: #00000080; color: var(--txt); -webkit-backdrop-filter: blur(4px); backdrop-filter: blur(4px); }
.badge.role { left: 8px; top: 8px; }
.badge.role.protagonist { background: #ff4d8deb; color: #fff; }
.badge.role.supporting { background: #4d9fffeb; color: #fff; }
.badge.role.antagonist { background: #ffb020eb; color: #000; }
.badge.type-ico { left: 8px; top: 8px; background: #00000080; color: var(--txt); -webkit-backdrop-filter: blur(4px); backdrop-filter: blur(4px); }
.badge.prompt-missing { right: 8px; top: 8px; background: #ff3b54f2; color: #fff; box-shadow: 0 0 0 2px #ffffff40; }
.badge.state { right: 8px; top: 8px; -webkit-backdrop-filter: blur(4px); backdrop-filter: blur(4px); }
.badge.state.ready { background: #2fa46aeb; color: #fff; }
.badge.state.review { background: #4d9fffeb; color: #fff; }
.badge.state.draft { background: #788096d9; color: #fff; }
.badge.state.failed { background: #e4483aeb; color: #fff; }
.info { padding: 10px 12px 11px; }
.info .name { font-size: 13px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.info .meta { display: flex; align-items: center; gap: 6px; margin-top: 5px; min-height: 18px; }
.info .tag-chip { font-size: 10px; padding: 1px 8px; border-radius: 999px; background: var(--bg-2); color: var(--sub); border: 1px solid var(--line); max-width: 96px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.info .type-label { font-size: 11px; color: var(--sub); }
.empty { text-align: center; color: var(--sub); padding: 50px 0; }

/* ── 右侧参考图面板 ── */
.ref-queue-panel { width: 300px; height: calc(100vh - 220px); max-height: calc(100vh - 220px); overflow: hidden; flex: 0 0 auto; display: flex; flex-direction: column; gap: 10px; padding: 14px; border: 1px solid var(--line); border-radius: 14px; background: var(--bg-2); box-shadow: 0 10px 30px #00000059; }
.ref-queue-panel .rgp { flex: 1 1 auto; min-height: 0; }
.rq-head { display: flex; align-items: center; justify-content: space-between; }
.rq-title { font-size: 14px; font-weight: 700; }
.rq-target { display: flex; flex-direction: column; align-items: stretch; gap: 6px; } .rq-chips { max-height: none !important; overflow: visible !important; }
.rq-label { font-size: 12.5px; color: var(--sub); flex-shrink: 0; }
.rq-target-select { flex: 1 1 auto; min-width: 0; }
.rq-target-tag { font-size: 12px; color: var(--pur); cursor: pointer; padding: 2px 8px; border: 1px solid var(--line); border-radius: 20px; background: var(--card-2); }
/* 生成目标胶囊（2026-09-18 下拉框 → 多选胶囊，默认全选） */
.rq-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.rq-chip { display: inline-flex; align-items: center; gap: 4px; max-width: 100%; padding: 7px 14px; font-size: 13px; line-height: 1.4; border: 1px solid var(--line); border-radius: 20px; background: var(--card); color: var(--sub); cursor: pointer; transition: .15s; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; } .rq-chip-util { padding: 4px 10px; font-size: 11px; color: var(--pur); border-color: color-mix(in srgb, var(--pur) 30%, transparent); }
.rq-chip:hover { border-color: var(--pur); color: var(--txt); }
.rq-chip.on { border-color: var(--pur); background: color-mix(in srgb, var(--pur) 16%, var(--card)); color: var(--txt); box-shadow: 0 0 0 1px var(--pur) inset; }
.rq-chip.done { border-style: dashed; }
.rq-chip.done.on { border-style: solid; }
.rq-chip-all { font-weight: 600; }
.rq-selected-count { font-size: 11.5px; color: var(--sub); }

/* ── story-view 只读弹窗 ── */
.story-view { width: 760px; max-width: 92vw; }
.story-view-body { display: flex; flex-direction: column; gap: 14px; }
.sv-section { border: 1px solid var(--line); border-radius: 12px; padding: 10px 12px; background: var(--card-2); }
.sv-title { font-size: 13px; font-weight: 700; margin-bottom: 8px; display: flex; align-items: center; gap: 8px; }
.sv-verdict { font-size: 11.5px; font-weight: 400; padding: 1px 8px; border-radius: 20px; }
.sv-pass { color: var(--ok, #4ade80); background: #4ade801a; }
.sv-fail { color: var(--warn, #f0a020); background: #f0a0201f; }
.sv-tone-grid { display: flex; flex-direction: column; gap: 6px; }
.sv-tone-item { font-size: 12.5px; line-height: 1.6; }
.sv-char-list { display: flex; flex-direction: column; gap: 6px; }
.sv-char { font-size: 12.5px; line-height: 1.6; }
.sv-char-name { font-weight: 600; margin-right: 6px; }
.sv-char-role { font-size: 11.5px; margin-right: 6px; }
.sv-char-desc { color: var(--sub); }
.sv-scene-list { display: flex; flex-direction: column; gap: 10px; }
.sv-scene { border-top: 1px dashed var(--line); padding-top: 8px; font-size: 12.5px; line-height: 1.65; }
.sv-scene-head { display: flex; gap: 8px; align-items: baseline; }
.sv-scene-idx { color: var(--sub); flex-shrink: 0; }
.sv-scene-title { font-weight: 600; }
.sv-scene-meta { font-size: 12px; }
.sv-scene-desc { white-space: pre-wrap; }
.sv-scene-dialogue { color: var(--pur); }
.sv-scene-summary { color: var(--sub); }

/* ── keyframes ── */
@keyframes pulse { 0% { opacity: .6 } 50% { opacity: 1 } to { opacity: .6 } }
@keyframes nine-blink { 50% { opacity: .4 } }
@keyframes ew-pulse { 50% { opacity: .5 } }
/* 提取中流动边框动画 */
.dp-char-chip.extracting::after, .dp-char-item.extracting::after {
  content: '⏳ 正在提取…';
  position: absolute;
  top: -6px;
  right: -6px;
  font-size: 10px;
  background: var(--pur);
  color: #fff;
  padding: 1px 6px;
  border-radius: 8px;
  white-space: nowrap;
}
/* 参考图生成中流动动画 */
.ref-generating { position: relative; }
.ref-generating::after {
  content: '⏳ 生成参考图…';
  position: absolute;
  top: 6px;
  left: 6px;
  font-size: 10px;
  background: var(--blue);
  color: #fff;
  padding: 2px 8px;
  border-radius: 8px;
  z-index: 2;
  white-space: nowrap;
}
/* 提取中走马灯流动边框（绕边旋转光线，不闪烁） */
/* 走马灯流动边框：SVG rect 描边动画 */
.dp-char-chip.extracting, .dp-char-item.extracting,
.ref-generating {
  position: relative;
  border: 2px solid transparent;
}
.dp-char-chip.extracting::before, .dp-char-item.extracting::before,
.ref-generating::before {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: inherit;
  pointer-events: none;
  background: url("data:image/svg+xml,%3Csvg xmlns=%27http://www.w3.org/2000/svg%27 width=%27100%25%27 height=%27100%25%27%3E%3Cdefs%3E%3Cfilter id=%27g%27 x=%27-50%25%27 y=%27-50%25%27 width=%27200%25%27 height=%27200%25%27%3E%3CfeGaussianBlur stdDeviation=%273%27 result=%27b%27/%3E%3CfeMerge%3E%3CfeMergeNode in=%27b%27/%3E%3CfeMergeNode in=%27SourceGraphic%27/%3E%3C/feMerge%3E%3C/filter%3E%3C/defs%3E%3Crect width=%2799%25%27 height=%2799%25%27 x=%270.5%27 y=%270.5%27 rx=%278%27 fill=%27none%27 stroke=%27%23a855f7%27 stroke-width=%273%27 filter=%27url(%23g)%27 stroke-dasharray=%2780 400%27 stroke-dashoffset=%270%27%3E%3Canimate attributeName=%27stroke-dashoffset%27 from=%270%27 to=%27-480%27 dur=%272s%27 repeatCount=%27indefinite%27/%3E%3C/rect%3E%3C/svg%3E") no-repeat center;
  background-size: 100% 100%;
  z-index: 1;
}
.ref-generating::before {
  background: url("data:image/svg+xml,%3Csvg xmlns=%27http://www.w3.org/2000/svg%27 width=%27100%25%27 height=%27100%25%27%3E%3Cdefs%3E%3Cfilter id=%27g%27 x=%27-50%25%27 y=%27-50%25%27 width=%27200%25%27 height=%27200%25%27%3E%3CfeGaussianBlur stdDeviation=%273%27 result=%27b%27/%3E%3CfeMerge%3E%3CfeMergeNode in=%27b%27/%3E%3CfeMergeNode in=%27SourceGraphic%27/%3E%3C/feMerge%3E%3C/filter%3E%3C/defs%3E%3Crect width=%2799%25%27 height=%2799%25%27 x=%270.5%27 y=%270.5%27 rx=%278%27 fill=%27none%27 stroke=%27%233b82f6%27 stroke-width=%273%27 filter=%27url(%23g)%27 stroke-dasharray=%2780 400%27 stroke-dashoffset=%270%27%3E%3Canimate attributeName=%27stroke-dashoffset%27 from=%270%27 to=%27-480%27 dur=%272s%27 repeatCount=%27indefinite%27/%3E%3C/rect%3E%3C/svg%3E") no-repeat center;
}
.dp-char-chip.extracting::after, .dp-char-item.extracting::after,
.ref-generating::after { z-index: 2; }
.ew-group-all { font-size: 11px; padding: 1px 8px; border-radius: 8px; border: 1px solid var(--line); background: var(--card-2); color: var(--sub); cursor: pointer; margin-left: auto; }
.ew-group-all:hover { border-color: var(--pur); color: var(--pur); }
.ew-group-label { display: flex; align-items: center; gap: 6px; }
</style>



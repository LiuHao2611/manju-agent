// 模拟 useWorkflowImport.js 中的校验逻辑，跑一遍用户给的图像编辑固定尺寸.json
const fs = require('fs')
const path = require('path')

// 直接复制 useWorkflowImport.js 里的相关函数（独立验证，不依赖 ESM）
const SAMPLER_TYPES = [
  'KSampler', 'KSamplerAdvanced',
  'SamplerCustom', 'SamplerCustomAdvanced',
  'UltimateSDUpscale',
]
const NEW_SAMPLER_HELPER_TYPES = [
  'KSamplerSelect', 'CFGGuider', 'RandomNoise', 'BasicScheduler', 'KarrasScheduler', 'ExponentialScheduler', 'SD3Scheduler', 'BetaSamplingScheduler', 'AlignYourStepsScheduler',
]
const IMAGE_OUTPUT_TYPES = ['SaveImage', 'PreviewImage']
const MODEL_LOADER_TYPES = [
  'CheckpointLoaderSimple', 'CheckpointLoader', 'CheckpointLoaderNF4',
  'unCLIPCheckpointLoader', 'DiffusersLoader', 'UNETLoader',
]
const WIDGET_NAMES_BY_TYPE = {
  LoadImage: ['image', 'upload'],
  SaveImage: ['filename_prefix'],
  KSampler: ['seed', 'control_after_generate', 'steps', 'cfg', 'sampler_name', 'scheduler', 'denoise'],
}
function widgetNamesFor(nodeType) { return WIDGET_NAMES_BY_TYPE[nodeType] || null }
function uiToApiFormat(ui) {
  if (!ui || typeof ui !== 'object' || !Array.isArray(ui.nodes)) return ui
  const links = Array.isArray(ui.links) ? ui.links : []
  const linkById = new Map()
  for (const l of links) {
    if (!Array.isArray(l) || l.length < 5) continue
    linkById.set(l[0], { src: String(l[1]), srcSlot: l[2], dst: String(l[3]), dstSlot: l[4], type: l[5] })
  }
  const api = {}
  for (const n of ui.nodes) {
    if (!n || typeof n !== 'object' || n.id == null || !n.type) continue
    const id = String(n.id)
    const inputs = {}
    let wIdx = 0
    const inArr = Array.isArray(n.inputs) ? n.inputs : []
    const wvs = Array.isArray(n.widgets_values) ? n.widgets_values : []
    for (const inp of inArr) {
      if (!inp || !inp.name) continue
      const linkId = inp.link
      if (linkId != null && linkById.has(linkId)) {
        inputs[inp.name] = [linkById.get(linkId).src, linkById.get(linkId).srcSlot]
      } else if (inp.widget) {
        if (wIdx < wvs.length) { inputs[inp.name] = wvs[wIdx]; wIdx += 1 }
      }
    }
    const fallbackNames = widgetNamesFor(n.type) || null
    let fallbackIdx = 0
    while (wIdx < wvs.length) {
      if (!fallbackNames || fallbackIdx >= fallbackNames.length) break
      const name = fallbackNames[fallbackIdx]
      if (!(name in inputs)) inputs[name] = wvs[wIdx]
      wIdx += 1; fallbackIdx += 1
    }
    const meta = {}
    if (n.title) meta.title = n.title
    if (n.order != null) meta.order = n.order
    if (Array.isArray(n.pos)) meta.pos = n.pos
    const apiNode = { class_type: n.type, inputs }
    if (Object.keys(meta).length) apiNode._meta = meta
    api[id] = apiNode
  }
  return api
}
function wfNodes(text) {
  const obj = JSON.parse(text)
  if (!obj || typeof obj !== 'object') return {}
  if (obj.prompt && typeof obj.prompt === 'object') return obj.prompt
  if (Array.isArray(obj.nodes)) return uiToApiFormat(obj)
  return obj
}
function findNodeIds(nodes, classTypes) {
  const set = new Set(classTypes)
  return Object.entries(nodes).filter(([, n]) => n && typeof n === 'object' && set.has(n.class_type)).map(([id]) => String(id))
}

const text = fs.readFileSync(path.resolve('D:/AI/json/宗师工作流们/图像编辑固定尺寸.json'), 'utf8')
const nodes = wfNodes(text)
console.log('节点总数:', Object.keys(nodes).length)

const samplerIds = findNodeIds(nodes, SAMPLER_TYPES)
const outputIds = findNodeIds(nodes, IMAGE_OUTPUT_TYPES)
const loaderIds = findNodeIds(nodes, MODEL_LOADER_TYPES)
const newHelperIds = findNodeIds(nodes, NEW_SAMPLER_HELPER_TYPES)
const newSamplerEntryIds = newHelperIds.filter((id) => {
  const t = nodes[id] && nodes[id].class_type
  return t === 'KSamplerSelect' || t === 'CFGGuider' || t === 'RandomNoise'
})
const hasNewSamplerPipeline =
  findNodeIds(nodes, ['SamplerCustom', 'SamplerCustomAdvanced']).length > 0 &&
  newSamplerEntryIds.length > 0
const hasSampler = samplerIds.length > 0 || hasNewSamplerPipeline

console.log('samplerIds:', samplerIds)
console.log('outputIds:', outputIds)
console.log('loaderIds:', loaderIds)
console.log('hasNewSamplerPipeline:', hasNewSamplerPipeline, 'newSamplerEntryIds:', newSamplerEntryIds)
console.log('hasSampler:', hasSampler)

const samplerLikeIds = Array.from(new Set([
  ...samplerIds,
  ...findNodeIds(nodes, ['SamplerCustom', 'SamplerCustomAdvanced']),
]))
const idSet = new Set(Object.keys(nodes))
const isMissingLink = (val) => Array.isArray(val) && val.length >= 1 && !idSet.has(String(val[0]))
let missing = []
for (const nid of samplerLikeIds) {
  const inputs = nodes[nid] && nodes[nid].inputs
  if (!inputs) continue
  for (const [k, v] of Object.entries(inputs)) {
    if (isMissingLink(v)) missing.push('采样器 ' + nid + ' 输入「' + k + '」引用不存在节点 ' + v[0])
  }
}
const skip = new Set([...SAMPLER_TYPES, 'SamplerCustom', 'SamplerCustomAdvanced'])
for (const [nid, node] of Object.entries(nodes)) {
  if (!node || !node.inputs) continue
  if (skip.has(node.class_type)) continue
  for (const [k, v] of Object.entries(node.inputs)) {
    if (isMissingLink(v)) missing.push('节点 ' + nid + '(' + node.class_type + ') 输入「' + k + '」引用不存在节点 ' + v[0])
  }
}
console.log('断链数:', missing.length)
if (missing.length) console.log(missing.slice(0, 5))

const hasLoadImage = Object.values(nodes).some((n) => n && n.class_type === 'LoadImage')
console.log('hasLoadImage:', hasLoadImage)
console.log('=== 校验结果:', (hasSampler && outputIds.length && loaderIds.length && hasLoadImage && missing.length === 0) ? '通过' : '不通过')

// 把 ComfyUI 工作流（模板的 workflow 字段）转换成 Vue Flow 节点/边，
// 并按「实际生图执行顺序」布局。
//
// 关键：执行顺序 = 拓扑序（依赖先于被依赖者），与 server/ai_local.py 的
// _workflow_node_order 完全一致（DFS 后序 + 环保护），保证流程图顺序 = 真实生图顺序。
import { Position } from '@vue-flow/core'

// 兼容两种格式：
//  - API 格式（扁平 dict）：{ id: { class_type, inputs:{k:[nid,slot]}, _meta:{title} } }
//  - UI Save 格式（ComfyUI 点 Save 保存的 .json）：{ nodes:[...], links:[...] }
export function parseWorkflow(raw) {
  if (!raw) return null
  let obj = null
  if (typeof raw === 'object' && raw !== null) obj = raw
  else {
    try { obj = JSON.parse(raw) } catch { return null }
  }
  if (!obj || typeof obj !== 'object') return null
  if (Array.isArray(obj.nodes) && Array.isArray(obj.links)) return uiSaveToApi(obj)
  return obj // 视为 API 格式
}

function findLinkByLinkId(links, linkId) {
  for (const l of links) {
    // [linkId, originId, originSlot, targetId, targetSlot, type]
    if (l[0] === linkId) return l
  }
  return null
}

// ComfyUI UI Save → API 格式（轻量转换，仅解析输入连线）
function uiSaveToApi(ui) {
  const api = {}
  const linksByTarget = {}
  for (const l of ui.links) {
    const [, srcId, srcSlot, tgtId, tgtSlot] = l
    if (!linksByTarget[tgtId]) linksByTarget[tgtId] = {}
    linksByTarget[tgtId][tgtSlot] = [String(srcId), srcSlot]
  }
  for (const n of ui.nodes) {
    const inputs = {}
    const rawInputs = n.inputs || {}
    if (Array.isArray(rawInputs)) {
      // new ComfyUI UI Save: inputs is an array of { name, type, link };
      // linked entries become [srcId, srcSlot]; widget literals live in widgets_values (not mapped here)
      for (const it of rawInputs) {
        if (it && typeof it === 'object' && it.link != null) {
          const found = findLinkByLinkId(ui.links, it.link)
          if (found) inputs[it.name] = [String(found[1]), found[2]]
        }
      }
    } else {
      for (const k of Object.keys(rawInputs)) {
        const v = rawInputs[k]
        if (Array.isArray(v) && v.length && typeof v[0] === 'object' && v[0].link != null) {
          const found = findLinkByLinkId(ui.links, v[0].link)
          if (found) inputs[k] = [String(found[1]), found[2]]
          else inputs[k] = v[0]
        } else if (Array.isArray(v) && v.length && typeof v[0] === 'object' && 'links' in v[0]) {
          const found = findLinkByLinkId(ui.links, v[0].links)
          if (found) inputs[k] = [String(found[1]), found[2]]
          else inputs[k] = v[0]
        } else {
          inputs[k] = v
        }
      }
    }
    api[String(n.id)] = {
      class_type: n.type,
      inputs,
      _meta: n.title ? { title: n.title } : (n._meta || {}),
    }
  }
  return api
}

// 拓扑执行顺序（节点 id 列表）—— 与后端 _workflow_node_order 等价
export function topoOrder(wf) {
  if (!wf || typeof wf !== 'object') return []
  const depMap = {}
  for (const nid of Object.keys(wf)) {
    const node = wf[nid]
    const deps = []
    if (node && typeof node === 'object') {
      const inputs = node.inputs
      if (inputs && typeof inputs === 'object') {
        for (const v of Object.values(inputs)) {
          if (Array.isArray(v) && v.length >= 1) {
            const head = String(v[0])
            if (head in wf) deps.push(head)
          }
        }
      }
    }
    depMap[nid] = deps
  }
  const order = []
  const state = {} // 0 未访问 1 访问中 2 已归位
  const dfs = (nid) => {
    const st = state[nid] || 0
    if (st === 2) return
    if (st === 1) return // 环保护
    state[nid] = 1
    for (const d of (depMap[nid] || [])) dfs(d)
    state[nid] = 2
    order.push(nid)
  }
  for (const nid of Object.keys(wf)) dfs(nid)
  // 兜底：把（环中）未被归位的节点也补上，保证全部渲染
  for (const nid of Object.keys(wf)) if (!order.includes(nid)) order.push(nid)
  return order
}

const NOTABLE_KEYS = [
  'model_name', 'ckpt_name', 'unet_name', 'sampler_name', 'scheduler',
  'seed', 'steps', 'cfg', 'denoise', 'width', 'height', 'image', 'vae_name',
  'lora_name', 'positive', 'negative', 'model',
]

// 前台参数 → 中文标签（用于流程图上标注「会被注入的节点」）。
// 顺序即图例中芯片的展示顺序。
export const INJECT_PARAM_LABELS = {
  prompt: '提示词',
  negative: '负向词',
  steps: '步数',
  seed: '种子',
  cfg: 'CFG',
  sampler: '采样器',
  scheduler: '调度器',
  denoise: '重绘幅度',
  width: '宽',
  height: '高',
  resolution: '分辨率',
  batch_size: '批次',
  scale: '放大倍数',
  checkpoint: '底模',
  source: '源图',
  res_aspect_ratio: '比例',
  res_megapixels: '百万像素',
  res_multiple: '对齐倍数',
}
const INJECT_PARAM_ORDER = Object.keys(INJECT_PARAM_LABELS)

// 用户可在节点卡片里「绑定到前台表单」的标准参数。
// prompt/negative：绑到 CLIPTextEncode.text → 前台提示词/负向词框（绑成 {{prompt}}/
// {{negative}} 占位符后由后端 _fill_placeholders 填充；_inject_t2i_prompts 对已是
// 占位符的节点会跳过，两者不冲突）。
// 其余：steps/cfg/width/height/batch_size 绑成对应数字占位符。
// 与 BINDABLE_PARAM_KEYS 顺序保持一致，给 UI 的下拉使用。
export const BINDABLE_PARAMS = {
  prompt: '正提示词',
  negative: '负向词',
  steps: '步数',
  cfg: 'CFG',
  width: '宽',
  height: '高',
  batch_size: '批次',
  scale: '放大倍数',
  res_aspect_ratio: '比例',
  res_megapixels: '百万像素',
  res_multiple: '对齐倍数',
}
export const BINDABLE_PARAM_KEYS = Object.keys(BINDABLE_PARAMS)

// 解绑兜底用的默认参数值：当节点输入在「导入时就已是 {{param}} 占位符」、
// 本会话从未绑定过（没有原值字面量备份）时，「解绑」会回退到对应参数的默认值，
// 保证解绑永远可用、且回退后是一个具体可生图的数值（而非再次弹「无法解绑」错误）。
// 默认值取该参数在 ComfyUI 节点的常见缺省（如 EmptyLatentImage 宽高默认 512）。
export const BINDABLE_DEFAULTS = {
  prompt: '',
  negative: '',
  steps: 20,
  cfg: 8,
  width: 512,
  height: 512,
  batch_size: 1,
  scale: 2,
  res_aspect_ratio: '9:16 (Portrait Widescreen)',
  res_megapixels: 1.5,
  res_multiple: 32,
}
export function defaultForParam(paramKey) {
  if (paramKey && paramKey in BINDABLE_DEFAULTS) return BINDABLE_DEFAULTS[paramKey]
  return 512
}

// 节点输入 → 可绑定前台参数：默认输入名 itself 若在 BINDABLE_PARAMS；
// 特例：CLIPTextEncode.text 等应绑到 prompt/negative（输入名与参数名不同）。
const BINDABLE_INPUT_MAP = {
  'CLIPTextEncode.text': ['prompt', 'negative'],
  'CLIPTextEncodeNC.text': ['prompt', 'negative'],
  // Qwen-image2.1 专用文本编码器：prompt/negative_prompt 分别对应前台正/负提示词。
  // 后端 _inject_t2i_prompts 会自动注入，这里同时放开手动绑定，方便用户看到「可绑」。
  'TextEncodeQwenImage21.prompt': ['prompt'],
  'TextEncodeQwenImage21.negative_prompt': ['negative'],
  // Qwen 链路的正向文本实际存于上游字符串节点（如 PrimitiveStringMultiline），
  // 绑定其 value 为 {{prompt}} 后：后端 _inject_t2i_prompts 跳过占位符节点，
  // 由 _fill_placeholders 用前台提示词填充 —— 与 CLIPTextEncode.text 同机制。
  'PrimitiveStringMultiline.value': ['prompt'],
  'PrimitiveString.value': ['prompt'],
  // 数值型 Primitive 节点（PrimitiveFloat/PrimitiveInt 等）的输入名统一为 value，
  // 与前台参数同名映射不成立 → 显式放开：可绑到任意数值型前台参数。
  // 典型用途：高清放大模板里「放大倍数」PrimitiveFloat 绑到前台「放大倍数(scale)」，
  // 「边分块数」同样绑到 scale（tile = 图宽 × 放大倍数 ÷ 边分块数，两者同源可保持 tile 恒定）。
  'PrimitiveFloat.value': ['scale', 'steps', 'cfg', 'width', 'height', 'batch_size'],
  // ResolutionSelector 三参数：绑成 {{res_*}} 占位符，后端 _inject_resolution_selector
  // 用前台 res_selector 表单值覆盖（含占位符），由 ComfyUI 自行算出 width/height。
  'ResolutionSelector.aspect_ratio': ['res_aspect_ratio'],
  'ResolutionSelector.megapixels': ['res_megapixels'],
  'ResolutionSelector.multiple': ['res_multiple'],
}
export function getBindableParams(classType, inputKey) {
  const key = `${classType || ''}.${inputKey}`
  if (BINDABLE_INPUT_MAP[key]) return BINDABLE_INPUT_MAP[key]
  if (BINDABLE_PARAMS[inputKey]) return [inputKey]
  return []
}

// 检测「生图时会被前台参数注入」的节点。返回 { [nodeId]: [paramKey, ...] }。
// 与 server/ai_local.py 的注入逻辑保持一致：
//   - 提示词/负向词：注入到采样器（KSampler* 直连，或 CFGGuider 经 conditioning
//     透传节点回溯）所连的 CLIPTextEncode 节点
//     （_inject_t2i_prompts 无条件覆盖，除非该节点文本本身已是占位符）。
//   - steps/seed/cfg/sampler/scheduler/denoise/width/height/batch_size/checkpoint：
//     仅当节点输入值里写了 {{param}} 占位符才由 _fill_placeholders 注入。
//   - 图生图（i2i）：首个 LoadImage 节点的 image 会被源图注入。
function detectInjections(api, scene) {
  const inject = {}
  const add = (nid, key) => { (inject[nid] ||= new Set()).add(key) }
  const ct = (n) => (n && n.class_type) || ''

  // 提示词 / 负向词：沿采样器 positive/negative 连线回溯 → CLIPTextEncode
  // 覆盖两类采样架构（与 server/ai_local.py _inject_t2i_prompts 保持一致）：
  //   - 传统：KSampler* 直连 CLIPTextEncode
  //   - 新式（Flux2 / SamplerCustomAdvanced）：CFGGuider → ReferenceLatent /
  //     ConditioningZeroOut 等透传节点 → CLIPTextEncode
  const COND_PASS_TYPES = new Set([
    'ReferenceLatent', 'ConditioningZeroOut', 'ConditioningCombine',
    'ConditioningConcat', 'ConditioningAverage', 'ConditioningSetTimestepRange',
    'ConditioningSetMask', 'ConditioningSetArea', 'ConditioningSetAreaPercentage',
    'ConditioningSetAreaStrength', 'FluxGuidance',
  ])
  const traceText = (link, seen = new Set()) => {
    if (!Array.isArray(link) || !link.length) return null
    const nid = String(link[0])
    if (seen.has(nid)) return null
    seen.add(nid)
    const n = api[nid]
    if (!n) return null
    const c = ct(n)
    // Qwen-image2.1 的 TextEncodeQwenImage21 也输出 conditioning，应视为文本编码终点
    if (c.includes('CLIPTextEncode') || c === 'TextEncodeQwenImage21') return nid
    if (COND_PASS_TYPES.has(c) || c.includes('Conditioning')) {
      for (const [k, v] of Object.entries(n.inputs || {})) {
        if (!k.toLowerCase().startsWith('conditioning')) continue
        const r = traceText(v, seen)
        if (r) return r
      }
    }
    return null
  }
  for (const n of Object.values(api)) {
    const c = ct(n)
    if (!(c.startsWith('KSampler') || c.includes('CFGGuider'))) continue
    const ins = n.inputs || {}
    for (const [linkKey, param] of [['positive', 'prompt'], ['negative', 'negative']]) {
      const tgt = traceText(ins[linkKey])
      if (!tgt) continue
      const tn = api[tgt]
      if (param === 'prompt' && tn && ct(tn) === 'TextEncodeQwenImage21') {
        // Qwen 链路：正向文本实际存于上游字符串节点（PrimitiveString* 等），
        // 后端 _inject_t2i_prompts 覆盖其 value；负向写入 TextEncodeQwenImage21
        // 自身 negative_prompt widget —— 前端标注点必须与后端注入点一致，
        // 否则用户打开「提示词」节点看不到任何绑定提示。
        add(tgt, 'negative')
        const pv = tn.inputs && tn.inputs.prompt
        const upId = Array.isArray(pv) && pv.length ? String(pv[0]) : null
        const up = upId ? api[upId] : null
        if (up && /String|Text/i.test(ct(up))) add(upId, 'prompt')
        else add(tgt, 'prompt')
      } else {
        add(tgt, param)
      }
    }
  }

  // 占位符注入：扫描每个节点输入里的 {{param}}
  const ph = /\{\{(\w+)\}\}/g
  for (const [nid, n] of Object.entries(api)) {
    const ins = n.inputs || {}
    for (const v of Object.values(ins)) {
      if (typeof v !== 'string') continue
      let m
      ph.lastIndex = 0
      while ((m = ph.exec(v))) {
        const key = m[1]
        if (key in INJECT_PARAM_LABELS) add(nid, key)
      }
    }
  }

  // ResolutionSelector：前端提交 res_selector（比例/百万像素/对齐倍数），
  // 后端 _inject_resolution_selector 直接改写该节点 widgets_values，最终决定出图宽高。
  for (const [nid, n] of Object.entries(api)) {
    if (ct(n) === 'ResolutionSelector') {
      add(nid, 'res_aspect_ratio')
      add(nid, 'res_megapixels')
      add(nid, 'res_multiple')
    }
  }

  // 采样器节点：seed/steps/cfg/sampler/scheduler/denoise 均会被前台参数覆盖
  //（后端 txt2img_generate 在 res_selector 注入后，继续往 KSampler 写这些参数）。
  for (const [nid, n] of Object.entries(api)) {
    const c = ct(n)
    if (c.startsWith('KSampler') || c.includes('CFGGuider')) {
    // new UI Save (inputs as array): widget inputs (seed/steps/cfg...) have no link,
    // so uiSaveToApi does not map them into inputs; but KSampler/CFGGuider always
    // carry these params and the backend always overrides them, so mark unconditionally.
    for (const key of ['seed', 'steps', 'cfg', 'sampler', 'scheduler', 'denoise']) add(nid, key)
    }
  }

  // 图生图源图
  if (scene === 'i2i') {
    for (const [nid, n] of Object.entries(api)) {
      if (ct(n) === 'LoadImage') { add(nid, 'source'); break }
    }
  }

  // 规整为有序数组
  const out = {}
  for (const [nid, set] of Object.entries(inject)) {
    out[nid] = INJECT_PARAM_ORDER.filter((k) => set.has(k))
  }
  return out
}

// 把每个节点的 inputs 拆成可视化用的结构：
//   inputs: [{ key, kind: 'link'|'literal'|'bound', value, type, param?, bindableParams? }]
//   bound: 当前被「绑到前台表单」的 input 集合（值含 {{param}} 占位符）
//   bindable: 当前是字面值 + 可绑定前台参数的 input 集合（显示「绑定」按钮）
function computeInputDetails(api) {
  const out = {}
  const placeholder = /\{\{(\w+)\}\}/g
  for (const [nid, n] of Object.entries(api)) {
    if (!n || typeof n !== 'object') continue
    const inputs = n.inputs && typeof n.inputs === 'object' ? n.inputs : {}
    const items = []
    const bound = []
    const bindable = []
    for (const [k, v] of Object.entries(inputs)) {
      if (Array.isArray(v)) {
        // 来自其他节点的连线（输入被占据，不可手动改）
        items.push({ key: k, kind: 'link', value: `[#${v[0]}]`, raw: v })
        continue
      }
      const bindableParams = getBindableParams(n.class_type, k)
      if (typeof v === 'string') {
        // 检测是否已是 {{param}} 占位符
        let isBound = false
        let boundParam = null
        placeholder.lastIndex = 0
        let m
        while ((m = placeholder.exec(v))) {
          if (BINDABLE_PARAMS[m[1]]) { isBound = true; boundParam = m[1]; break }
        }
        if (isBound) {
          items.push({ key: k, kind: 'bound', param: boundParam, value: v, type: 'string', raw: v, bindableParams })
          bound.push(k)
          continue
        }
      }
      // 字面值：判断是否可绑定
      const type = inferValueType(v)
      const isBindable = bindableParams.length > 0 && (typeof v === 'number' || typeof v === 'string')
      const item = { key: k, kind: 'literal', value: v, type, raw: v, bindable: isBindable, bindableParams }
      items.push(item)
      if (isBindable) bindable.push(k)
    }
    out[nid] = { inputs: items, bound, bindable }
  }
  return out
}

function inferValueType(v) {
  if (typeof v === 'number') return Number.isInteger(v) ? 'int' : 'float'
  if (typeof v === 'boolean') return 'bool'
  if (typeof v === 'string') {
    if (v.length > 80) return 'long'
    return 'string'
  }
  return 'unknown'
}

// 由 workflow 构建 Vue Flow 的 nodes / edges。
// 布局：按「执行层级（最长依赖路径）」从左到右分层，x=层级、y=层内序号，
// 因此流程图从左到右 = 生图执行顺序（上游先于下游）；每个节点带 #N 执行序号徽标。
// scene: 't2i' | 'i2i' —— 仅影响图生图源图注入节点的标注。
// handlers: { onBind, onUnbind, onClearImage } —— 由 TemplateManagerModal 注入，节点点击触发。
export function buildGraph(wf, scene = 't2i', handlers = null) {
  const api = parseWorkflow(wf)
  if (!api) return { nodes: [], edges: [], error: '无法解析工作流' }
  const order = topoOrder(api)
  if (!order.length) return { nodes: [], edges: [] }
  const injectMap = detectInjections(api, scene)
  const detailMap = computeInputDetails(api)
  const onBind = handlers && typeof handlers.onBind === 'function' ? handlers.onBind : null
  const onUnbind = handlers && typeof handlers.onUnbind === 'function' ? handlers.onUnbind : null
  const onClearImage = handlers && typeof handlers.onClearImage === 'function' ? handlers.onClearImage : null

  const depMap = {}
  for (const nid of order) {
    const node = api[nid]
    const deps = []
    const inputs = node && node.inputs
    if (inputs && typeof inputs === 'object') {
      for (const [k, v] of Object.entries(inputs)) {
        if (Array.isArray(v) && v.length >= 1) {
          const head = String(v[0])
          if (head in api) deps.push({ id: head, key: k, slot: v[1] })
        }
      }
    }
    depMap[nid] = deps
  }

  // 层级 = 到该节点的最长依赖路径
  const level = {}
  for (const nid of order) {
    const deps = depMap[nid]
    level[nid] = deps.length ? Math.max(...deps.map((d) => level[d.id] ?? 0)) + 1 : 0
  }

  const byLevel = {}
  for (const nid of order) (byLevel[level[nid]] ||= []).push(nid)

  const stepIndex = {}
  order.forEach((nid, i) => { stepIndex[nid] = i + 1 })

  const LEVEL_GAP = 300
  const ROW_GAP = 150
  const MX = 40
  const MY = 30

  const nodes = []
  for (const lvl of Object.keys(byLevel)) {
    byLevel[lvl].forEach((nid, i) => {
      const node = api[nid] || {}
      const ct = node.class_type || ''
      const title = (node._meta && node._meta.title) || ''
      const inputs = node.inputs || {}
      const shown = []
      for (const k of NOTABLE_KEYS) if (k in inputs) shown.push(k)
      const summaryKeys = shown.length ? shown.slice(0, 4) : Object.keys(inputs).slice(0, 3)
      const detail = detailMap[nid] || { inputs: [], bound: [], bindable: [] }
      nodes.push({
        id: nid,
        type: 'workflow',
        position: { x: MX + Number(lvl) * LEVEL_GAP, y: MY + i * ROW_GAP },
        data: {
          nodeId: nid,
          step: stepIndex[nid],
          classType: ct,
          title,
          summary: summaryKeys.join(', '),
          inject: injectMap[nid] || [],
          inputs: detail.inputs,
          bound: detail.bound,
          bindable: detail.bindable,
          onBind, onUnbind, onClearImage,
        },
      })
    })
  }

  const edges = []
  for (const nid of order) {
    for (const d of depMap[nid]) {
      edges.push({
        id: `${d.id}->${nid}:${d.key}`,
        source: d.id,
        target: nid,
        sourceHandle: 'out',
        targetHandle: 'in',
        label: d.key,
        style: { stroke: '#5b6b8c', strokeWidth: 1.4, strokeDasharray: '5 4' },
        data: { key: d.key, slot: d.slot },
      })
    }
  }
  return { nodes, edges, error: null }
}

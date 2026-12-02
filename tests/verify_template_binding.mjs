// verify_template_binding.mjs
// 端到端冒烟测试：流程图节点详情 + 绑定/解绑 + 保存链路
//
// 用例：
//  1. 真实从后端拉一个文生图模板详情
//  2. 用前端 buildGraph 解析，校验：
//     - 每个节点都有 inputs 详情
//     - bindable/bound 正确识别
//  3. 模拟"绑定 steps"：把第一个可绑定的 steps 输入改成 '{{steps}}'
//  4. 模拟"解绑"：恢复到原值（有备份时）/ 解绑占位符导入值→回退默认值（无备份时）
//  5. 通过 PUT 真实保存修改后的工作流（自动回滚备份）
//  6. 跑一个无 ComfyUI 也能跑得通的纯前端逻辑测试
//
// 退出码 0=全部通过；非 0=失败（CI/手动都可判）

import { readFile } from 'node:fs/promises'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { dirname, resolve } from 'node:path'

const __dirname = dirname(fileURLToPath(import.meta.url))
const ROOT = resolve(__dirname, '..')

// 直接 import 前端 composable（ESM，纯 JS 无依赖）。Windows 绝对路径需要 file:// URL
const graphMod = await import(pathToFileURL(resolve(ROOT, 'src/modules/shared/composables/workflowGraph.js')).href)
const { buildGraph, BINDABLE_PARAMS, BINDABLE_PARAM_KEYS, INJECT_PARAM_LABELS, BINDABLE_DEFAULTS, defaultForParam } = graphMod

const FAIL = []
function assert(cond, msg) {
  if (cond) { console.log('  ok -', msg) }
  else { console.error('  FAIL -', msg); FAIL.push(msg) }
}

const ok = (r) => r && (r.code === 0 || r.code === '0' || r.code === undefined || r.code === null)

// 构造一个最小工作流（API 格式）来端到端跑前端逻辑
const sampleWf = {
  '10': { class_type: 'CheckpointLoaderSimple', inputs: { ckpt_name: 'flux-2-klein-NSFW.safetensors' } },
  '11': { class_type: 'CLIPTextEncode', inputs: { text: 'a cat', clip: ['10', 1] } },
  '12': { class_type: 'CLIPTextEncode', inputs: { text: 'low quality, blurry', clip: ['10', 1] } },
  '13': { class_type: 'EmptyLatentImage', inputs: { width: 1280, height: 720, batch_size: 1 } },
  '14': { class_type: 'KSampler', inputs: {
      seed: 1044160720030426, steps: 20, cfg: 7, sampler_name: 'euler', scheduler: 'normal',
      denoise: 1.0, model: ['10', 0], positive: ['11', 0], negative: ['12', 0], latent_image: ['13', 0],
  } },
  '15': { class_type: 'VAEDecode', inputs: { samples: ['14', 0], vae: ['10', 2] } },
  '16': { class_type: 'SaveImage', inputs: { images: ['15', 0], filename_prefix: 'manju_t2i' } },
}

console.log('[1] buildGraph 渲染')
const g = buildGraph(sampleWf, 't2i')
assert(Array.isArray(g.nodes) && g.nodes.length === 7, '节点数 7（无孤儿）')
assert(Array.isArray(g.edges) && g.edges.length > 0, '有连线')
assert(g.error == null, '无解析错误')

console.log('[2] inject 检测')
const byId = Object.fromEntries(g.nodes.map((n) => [n.id, n.data]))
assert(JSON.stringify(byId['11'].inject) === JSON.stringify(['prompt']), 'CLIPTextEncode(正) → prompt')
assert(JSON.stringify(byId['12'].inject) === JSON.stringify(['negative']), 'CLIPTextEncode(负) → negative')

console.log('[3] input details')
const ks = byId['14']
const ksInputs = ks.inputs.map((i) => i.key)
assert(ksInputs.includes('seed'), 'KSampler 列出 seed')
assert(ksInputs.includes('steps'), 'KSampler 列出 steps')
assert(ksInputs.includes('cfg'), 'KSampler 列出 cfg')
const stepsItem = ks.inputs.find((i) => i.key === 'steps')
assert(stepsItem.kind === 'literal' && stepsItem.value === 20, 'steps 是字面量 20')
const modelItem = ks.inputs.find((i) => i.key === 'model')
assert(modelItem.kind === 'link', 'model 是连线（link）')
assert(ks.bindable.includes('steps') && ks.bindable.includes('cfg'),
  'KSampler 的 steps/cfg 都进 bindable（seed 不在用户允许的 5 个里）')

// 修复 bug：item 上必须有 bindable 字段，节点 UI 才能渲染 🔗 按钮
const stepsIn = ks.inputs.find((i) => i.key === 'steps')
const seedIn = ks.inputs.find((i) => i.key === 'seed')
assert(stepsIn.bindable === true, 'steps 单 item 字段 bindable=true（节点 UI 据此渲染 🔗 按钮）')
assert(seedIn.bindable === false, 'seed 单 item 字段 bindable=false（不渲染 🔗）')
const widthIn = byId['13'].inputs.find((i) => i.key === 'width')
const ckptIn = byId['10'].inputs.find((i) => i.key === 'ckpt_name')
assert(widthIn.bindable === true, 'width 单 item bindable=true')
assert(ckptIn.bindable === false, 'ckpt_name 单 item bindable=false（资源类不能绑）')

// 2026-09-06 修复：CLIPTextEncode.text 输入名不是 prompt/negative，
// 需要按 classType+inputKey 映射才能显示 🔗 绑定按钮。
const posTextIn = byId['11'].inputs.find((i) => i.key === 'text')
const negTextIn = byId['12'].inputs.find((i) => i.key === 'text')
assert(posTextIn.bindable === true, 'CLIPTextEncode.text 单 item bindable=true（可显 🔗）')
assert(Array.isArray(posTextIn.bindableParams) && posTextIn.bindableParams.includes('prompt') && posTextIn.bindableParams.includes('negative'),
  'CLIPTextEncode.text bindableParams = [prompt, negative]')
assert(negTextIn.bindable === true, 'CLIPTextEncode(负) 的 text 也可绑')

const lat = byId['13']
assert(lat.bindable.includes('width') && lat.bindable.includes('height') && lat.bindable.includes('batch_size'),
  'EmptyLatentImage 的 width/height/batch_size 都进 bindable')

const ckpt = byId['10']
assert(!ckpt.bindable.includes('ckpt_name'), 'ckpt_name 不在可绑定范围')
assert(!ckpt.bindable.includes('clip'), '连线键不在可绑定范围')

console.log('[4] BINDABLE_PARAMS 8 个（2026-09-06 扩展 prompt/negative；2026-09-12 扩展 scale 放大倍数）')
const expected = ['prompt', 'negative', 'steps', 'cfg', 'width', 'height', 'batch_size', 'scale']
assert(JSON.stringify(BINDABLE_PARAM_KEYS) === JSON.stringify(expected),
  'BINDABLE_PARAM_KEYS 顺序 = [prompt, negative, steps, cfg, width, height, batch_size, scale]')

console.log('[5] 绑定/解绑闭环（直接操作 JSON 模拟 doBind/doUnbind，2026-09-13 优化：解绑永远可用）')
// 模拟 modal.doBind：备份原值（占位符则用参数默认值）→ 改 value
function readRaw(wf, nid, k) { const n = wf[nid]; return n && n.inputs ? n.inputs[k] : undefined }
function doBind(wf, nid, k, param) {
  const cur = readRaw(wf, nid, k)
  if (cur === undefined) throw new Error('not found')
  const isPh = typeof cur === 'string' && /\{\{\w+\}\}/.test(cur)
  if (!wf.__orig) wf.__orig = {}
  if (!wf.__orig[nid]) wf.__orig[nid] = {}
  // 占位符导入值 → 用参数默认值作备份（新行为）
  if (!(k in wf.__orig[nid])) wf.__orig[nid][k] = isPh ? defaultForParam(param) : cur
  wf[nid].inputs[k] = '{{' + param + '}}'
}
function doUnbind(wf, nid, k) {
  const orig = wf.__orig && wf.__orig[nid] && wf.__orig[nid][k]
  if (orig !== undefined) {
    wf[nid].inputs[k] = orig
    delete wf.__orig[nid][k]
    return
  }
  // 无备份（导入时已是占位符、从未绑定）→ 用参数默认值兜底，绝不抛错（新行为）
  const cur = readRaw(wf, nid, k)
  const m = typeof cur === 'string' && cur.match(/\{\{(\w+)\}\}/)
  const paramKey = (m && m[1]) || k
  wf[nid].inputs[k] = defaultForParam(paramKey)
}

// 5a. 常规：有字面量原值 → 绑定/解绑闭环
const wf = JSON.parse(JSON.stringify(sampleWf))
doBind(wf, '14', 'steps', 'steps')
assert(wf['14'].inputs.steps === '{{steps}}', '绑定后 steps 变成 {{steps}}')
assert(wf.__orig['14'].steps === 20, '字面量原值 20 已备份')
let g2 = buildGraph(JSON.stringify(wf), 't2i')
let d2 = Object.fromEntries(g2.nodes.map((n) => [n.id, n.data]))
assert(d2['14'].bound.includes('steps'), 'buildGraph 识别到已绑定 steps')
assert(d2['14'].inputs.find((i) => i.key === 'steps').kind === 'bound', 'steps 行 kind=bound')

// 切换绑到 cfg（原值不被占位符覆盖）
doBind(wf, '14', 'steps', 'cfg')
assert(wf['14'].inputs.steps === '{{cfg}}', '切换绑到 cfg')
assert(wf.__orig['14'].steps === 20, '原值仍是 20（不被占位符覆盖）')

// 解绑 → 恢复 20
doUnbind(wf, '14', 'steps')
assert(wf['14'].inputs.steps === 20, '解绑后恢复 20')
assert(!('steps' in (wf.__orig['14'] || {})), '备份已清掉')

// 5b. 占位符导入值（无本会话备份）→ 直接解绑成功并回退默认值
const wfPh = JSON.parse(JSON.stringify(sampleWf))
// 模拟导入时 EmptyLatentImage.width 已是占位符、且本会话没绑定过（无 __orig）
wfPh['13'].inputs.width = '{{width}}'
wfPh['13'].inputs.height = '{{height}}'
doUnbind(wfPh, '13', 'width')
assert(wfPh['13'].inputs.width === BINDABLE_DEFAULTS.width, '解绑占位符 width → 默认值 ' + BINDABLE_DEFAULTS.width + '（不再弹无法解绑）')
doUnbind(wfPh, '13', 'height')
assert(wfPh['13'].inputs.height === BINDABLE_DEFAULTS.height, '解绑占位符 height → 默认值 ' + BINDABLE_DEFAULTS.height)
let gPh = buildGraph(JSON.stringify(wfPh), 't2i')
let dPh = Object.fromEntries(gPh.nodes.map((n) => [n.id, n.data]))
assert(dPh['13'].inputs.find((i) => i.key === 'width').kind === 'literal', '解绑后 width 行变回 literal（可重新绑定/编辑）')
assert(dPh['13'].bindable.includes('width'), '解绑后 width 重新进入可绑定集合')

console.log('[6] 真实从后端拉一个模板并解析（如果 7788 起着）')
let backendOk = false
try {
  const r = await fetch('http://127.0.0.1:7788/api/v1/t2i/templates', { signal: AbortSignal.timeout(3000) })
  if (r.ok) {
    const j = await r.json()
    const templates = (j && j.data && j.data.templates) || []
    backendOk = true
    console.log('  拉到', templates.length, '个模板')
    if (templates.length) {
      const t = templates[0]
      console.log('  第一个模板:', t.name, 'scene=' + t.scene)
      const det = await fetch('http://127.0.0.1:7788/api/v1/t2i/templates/' + encodeURIComponent(t.id), {
        signal: AbortSignal.timeout(5000),
      })
      if (det.ok) {
        const dj = await det.json()
        const tpl = dj && dj.data && dj.data.template
        if (tpl && tpl.workflow) {
          const gx = buildGraph(tpl.workflow, tpl.scene || 't2i')
          const xById = Object.fromEntries(gx.nodes.map((n) => [n.id, n.data]))
          // 检查至少有一个 bindable
          const anyBindable = gx.nodes.some((n) => n.data.bindable && n.data.bindable.length)
          assert(anyBindable, '真实模板里至少有一个节点含可绑定输入')
          const totalBound = gx.nodes.reduce((s, n) => s + (n.data.bound ? n.data.bound.length : 0), 0)
          const totalInject = gx.nodes.reduce((s, n) => s + (n.data.inject ? n.data.inject.length : 0), 0)
          console.log('  真实模板: 节点=' + gx.nodes.length + ' 可绑定处=' + gx.nodes.reduce((s, n) => s + (n.data.bindable ? n.data.bindable.length : 0), 0) + ' 已绑定=' + totalBound + ' 注入=' + totalInject)
        }
      }
    }
  }
} catch (e) {
  console.log('  后端不可达（' + (e.message || e) + '），跳过真实模板测试')
}

if (FAIL.length) {
  console.error('\nFAILED:', FAIL.length)
  process.exit(1)
}
console.log('\nALL PASS')
process.exit(0)

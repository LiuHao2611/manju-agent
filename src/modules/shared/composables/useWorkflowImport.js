import { ref, reactive, computed } from 'vue'
import { ElMessage } from 'element-plus'
import { useConfirm } from '../../../composables/useConfirm.js'
import { t2iTemplatesCreate } from '../../../api.js'

/**
 * 导入自定义 ComfyUI 工作流模板（文生图 / 图生图 共用，单一实现）。
 *
 * 模板统一存后端 settings.t2iTemplates（mode=custom），
 * 因此文生图与图生图共享同一个模板库，导入一次两个页面都能选到。
 *
 * @param {object} opts
 * @param {'t2i'|'i2i'} opts.scene  场景；i2i 会校验工作流必须含 LoadImage 节点
 * @param {Function} opts.onImported 导入成功后回调（刷新本场景模板列表）
 * @param {Function} opts.onSelect   导入成功后回写选中模板 id
 */
export function useWorkflowImport(opts = {}) {
  const scene = opts.scene === 'i2i' ? 'i2i' : 't2i'
  const onImported = typeof opts.onImported === 'function' ? opts.onImported : null
  const onSelect = typeof opts.onSelect === 'function' ? opts.onSelect : null

  const importVisible = ref(false)
  const importSubmitting = ref(false)
  const wfDragOver = ref(false)
  const wfFileInput = ref(null)
  const wfFileName = ref('')
  const importForm = reactive({
    name: '',
    category: '自定义',
    workflowText: '',
    width: 1024,
    height: 576,
    steps: 20,
    cfg: 7,
    sampler: 'euler',
    scheduler: 'normal',
    denoise: scene === 'i2i' ? 0.65 : 1,
    checkpoint: '',
    negative: '',
    style_suffix: '',
  })

  function clearWfFile() {
    importForm.workflowText = ''
    wfFileName.value = ''
    if (wfFileInput.value) wfFileInput.value.value = ''
  }

  function fileNameToTemplateName(name) {
    if (!name) return ''
    return name.replace(/\.json$/i, '').replace(/[\-_]workflow$|[\-_]wf$/i, '').trim()
  }

  function readWfFile(file) {
    if (!file) return
    wfFileName.value = file.name
    const reader = new FileReader()
    reader.onload = () => {
      if (typeof reader.result !== 'string') return
      importForm.workflowText = reader.result
      // 拖入文件后自动按文件名填充模板名（仅在用户未手动填写时）
      if (!importForm.name.trim()) {
        importForm.name = fileNameToTemplateName(file.name)
      }
      // 从工作流提取核心采样参数并回填到底层 form（后端优先读取 workflow 真实值，
      // 这里仅作为展示摘要的数据源与兜底 fallback）
      const summary = extractWfSummary(importForm.workflowText)
      if (summary) {
        if (summary.width != null) importForm.width = summary.width
        if (summary.height != null) importForm.height = summary.height
        if (summary.steps != null) importForm.steps = summary.steps
        if (summary.cfg != null) importForm.cfg = summary.cfg
        if (summary.samplerName != null) importForm.sampler = summary.samplerName
        if (summary.scheduler != null) importForm.scheduler = summary.scheduler
        if (summary.denoise != null) importForm.denoise = summary.denoise
        if (summary.checkpoint != null) importForm.checkpoint = summary.checkpoint
      }
    }
    reader.readAsText(file)
  }

  function onWfFileSelect(e) {
    readWfFile(e.target.files && e.target.files[0])
  }

  function onWfDrop(e) {
    wfDragOver.value = false
    readWfFile(e.dataTransfer.files && e.dataTransfer.files[0])
  }

  function pickWfFile() {
    if (wfFileInput.value) wfFileInput.value.click()
  }

  /** 节点类型常量（与 ComfyUI 节点 class_type 严格一致） */
  // 采样器类：KSampler/KSamplerAdvanced 是标准采样器；
  // SamplerCustom / SamplerCustomAdvanced 是 ComfyUI 0.8+ 的「自定义采样器」入口节点
  // （配套 KSamplerSelect + CFGGuider + RandomNoise + Flux2Scheduler 等节点用），
  // 单独加进白名单，避免新版工作流被前端误判成「无采样器」而拒绝导入。
  const SAMPLER_TYPES = [
    'KSampler', 'KSamplerAdvanced',
    'SamplerCustom', 'SamplerCustomAdvanced',
  ]
  // 新式采样器配套：只要任一存在就视为「有采样器架构」
  const NEW_SAMPLER_HELPER_TYPES = [
    'KSamplerSelect', 'CFGGuider', 'RandomNoise', 'BasicScheduler', 'KarrasScheduler', 'ExponentialScheduler', 'SD3Scheduler', 'BetaSamplingScheduler', 'AlignYourStepsScheduler',
  ]
  const IMAGE_OUTPUT_TYPES = ['SaveImage', 'PreviewImage']
  // 模型加载节点：任一存在即可（KSampler.model 通常接这些节点的 0 号输出）
  const MODEL_LOADER_TYPES = [
    'CheckpointLoaderSimple', 'CheckpointLoader', 'CheckpointLoaderNF4',
    'unCLIPCheckpointLoader', 'DiffusersLoader', 'UNETLoader',
  ]
  // 「图像处理执行节点」：不做扩散采样，直接把 IMAGE 处理成 IMAGE 的执行器
  // （超分 / 放大 / 修复 / 插帧 / 人脸修复等）。这类工作流**天然没有 KSampler**
  // （实例：LoadImage → ImageScaleBy → SeedVR2VideoUpscaler → SaveImage，即「SeedVR2 视频超分放大」），
  // 属于完全合法的可执行生图链路，不能按「缺少采样器」拒绝导入。
  // 说明：UltimateSDUpscale 原先被硬塞进 SAMPLER_TYPES 绕过误判，属打补丁；
  // 现在独立成类 + 名称正则兜底，避免每遇到一个新放大器节点就再补一次白名单
  // （2026-09-13 真实故障：Zimage_瑶光_放大.json 导入被「缺少采样器节点」拦死）。
  const IMAGE_PROCESS_TYPES = [
    'UltimateSDUpscale', 'UltimateSDUpscaleNoUpscale',
    'ImageUpscaleWithModel', 'SeedVR2VideoUpscaler',
  ]
  // 名称正则兜底：匹配「放大器 / 超分 / 修复 / 插帧」语义的自定义节点
  // （SeedVR2VideoUpscaler、RealESRGAN_*、SwinIR、CodeFormer、GFPGAN、RIFE VFI ...）。
  // 不匹配纯缩放节点（ImageScale / ImageScaleBy）与图像输入 / 输出节点，避免把
  // 「LoadImage → ImageScaleBy → SaveImage」这类空转链路当成可执行生图链路。
  const IMAGE_PROCESS_RE = /(upscal|super\s?res|seedvr|esrgan|swinir|codeformer|gfpgan|interpolat|\brife\b|restorenet|enhancer)/i

  /** 是否是「图像处理执行节点」（放大器 / 超分 / 修复类，可替代采样器产出图像） */
  function isImageProcessorClass(ct) {
    if (!ct) return false
    if (/Loader$/i.test(ct)) return false // 纯加载器（如 UpscaleModelLoader）不是执行节点
    return IMAGE_PROCESS_TYPES.includes(ct) || IMAGE_PROCESS_RE.test(ct)
  }

  /** 是否是「权重 / 模型加载节点」（底模、DiT、VAE、超分模型、LoRA 等） */
  function isModelLoaderClass(ct) {
    if (!ct) return false
    if (MODEL_LOADER_TYPES.includes(ct)) return true
    if (/^LoadImage/.test(ct)) return false // 图像输入节点不是权重加载节点
    // 自定义 / 第三方权重加载器命名不统一（SeedVR2LoadDiTModel、SeedVR2LoadVAEModel、
    // WanVideoModelLoader、UnetLoaderGGUF ...）：统一按「Loader 家族」+「Load<大写字母>」识别。
    return /Loader/i.test(ct) || /Load[A-Z]/.test(ct)
  }

  /**
   * 把 ComfyUI UI Save 格式（{nodes:[], links:[], ...}）自动转换为 API 格式
   * （{id: {class_type, inputs, _meta?}}）。
   *
   * UI 格式 vs API 格式差异：
   *   - 节点在 `nodes[]` 数组里，类型字段是 `type` 而非 `class_type`
   *   - 链接在 `links[]` 平铺数组：`[id, srcId, srcSlot, dstId, dstSlot, type]`
   *     节点的输入通过 `inputs[].link = id` 引用
   *   - 控件值集中在 `widgets_values[]`，按 widgets 在 inputs 中的顺序取
   *
   * 新版 ComfyUI（UI 7.5+）约定：`inputs[]` 里只列 link 输入，widget 输入只把
   * 值放在 `widgets_values[]` 里、不带名字。这里用节点类型 → widget 名序列的对照表
   * 把「裸值」恢复为带名的 inputs。未知类型回退到 `value0/value1/...`，
   * 至少保证链路完整、校验通过；具体后端能否识别由该自定义节点自己负责。
   */
  // 已知节点类型 → widget 名序列（顺序与 comfy-core INPUT_TYPES().required 一致）
  // 仅列本项目里高频出现的节点；遇到未知类型用 value0/value1 回退
  const WIDGET_NAMES_BY_TYPE = {
    LoadImage: ['image', 'upload'],
    LoadImageMask: ['image', 'channel'],
    SaveImage: ['filename_prefix'],
    PreviewImage: [],
    PreviewAny: ['frame_rate'],
    CLIPTextEncode: ['text'],
    CLIPTextEncodeSDXL: ['text', 'text2'],
    KSampler: ['seed', 'control_after_generate', 'steps', 'cfg', 'sampler_name', 'scheduler', 'denoise'],
    KSamplerAdvanced: ['noise_seed', 'steps', 'cfg', 'sampler_name', 'scheduler', 'start_at_step', 'end_at_step', 'return_with_leftover_noise', 'add_noise'],
    CheckpointLoaderSimple: ['ckpt_name'],
    CheckpointLoader: ['ckpt_name', 'config_name'],
    unCLIPCheckpointLoader: ['ckpt_name'],
    DiffusersLoader: ['model_path'],
    UNETLoader: ['unet_name', 'weight_dtype'],
    VAELoader: ['vae_name'],
    CLIPLoader: ['clip_name', 'type'],
    LoraLoader: ['lora_name', 'strength_model', 'strength_clip'],
    LoraLoaderModelOnly: ['lora_name', 'strength_model'],
    ControlNetLoader: ['control_net_name'],
    UpscaleModelLoader: ['model_name'],
    ImageScale: ['width', 'height', 'upscale_method', 'crop'],
    EmptyLatentImage: ['width', 'height', 'batch_size'],
    EmptyFlux2LatentImage: ['width', 'height', 'batch_size', 'sigma'],
    PrimitiveFloat: ['value'],
    PrimitiveInt: ['value'],
    PrimitiveString: ['value'],
    PrimitiveStringMultiline: ['value'],
    PrimitiveBoolean: ['value'],
    ComfyMathExpression: ['expression'],
    ComfyMathFloat: ['expression'],
    StringConcatenate: ['delimiter', 'separator'],
    'Fast Groups Bypasser': ['bypassed'],
    'Seed (rgthree)': ['seed', 'control_after_generate'],
    ModelSamplingAuraFlow: ['shift'],
    ConditioningZeroOut: [],
    GetImageSize: [],
  }

  function widgetNamesFor(nodeType) {
    return WIDGET_NAMES_BY_TYPE[nodeType] || null
  }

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

      // 第一遍：link 输入 + 旧式 widget 输入（inputs[] 里带 widget 字段）
      // 新版 UI（7.5+）通常 inputs[] 只有 link，widget 在 widgets_values
      for (const inp of inArr) {
        if (!inp || !inp.name) continue
        const linkId = inp.link
        if (linkId != null && linkById.has(linkId)) {
          inputs[inp.name] = [linkById.get(linkId).src, linkById.get(linkId).srcSlot]
        } else if (inp.widget) {
          if (wIdx < wvs.length) {
            inputs[inp.name] = wvs[wIdx]
            wIdx += 1
          }
        }
      }

      // 第二遍：补齐「inputs[] 没列、但 widgets_values 还有剩余值」的情况（新版 UI 约定）
      // 用节点类型 → widget 名序列还原名字。未知类型 / 无对照表 → 丢弃剩余值
      // （新版 ComfyUI 偶尔给一些隐藏/可选控件存默认值，转 API 后这些 key 后端不认识会报错）
      const fallbackNames = widgetNamesFor(n.type) || null
      let fallbackIdx = 0
      while (wIdx < wvs.length) {
        if (!fallbackNames || fallbackIdx >= fallbackNames.length) break
        const name = fallbackNames[fallbackIdx]
        if (!(name in inputs)) inputs[name] = wvs[wIdx]
        wIdx += 1
        fallbackIdx += 1
      }

      // 保留 UI 画布元信息，供模板预览还原「用户画布视觉顺序」。
      //   - order：UI Save 格式独有（节点在画布上的排布序号），是预览排序的首选依据。
      //   - pos：画布坐标，兜底排序用（order 缺失时按从上到下、从左到右还原）。
      // API Export 格式导入时这两个字段都没有，后端会退回拓扑排序（按数据流执行顺序）。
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

  /**
   * 取节点字典，自动识别三种格式：
   *   - {"prompt": {…}} ComfyUI API Export
   *   - {"nodes":[], "links":[], …} ComfyUI UI Save（自动转 API）
   *   - 裸 {…} 节点字典
   */
  function wfNodes(text) {
    const obj = JSON.parse(text)
    if (!obj || typeof obj !== 'object') return {}
    if (obj.prompt && typeof obj.prompt === 'object') return obj.prompt
    // UI Save 格式特征：有 nodes[] 数组
    if (Array.isArray(obj.nodes)) return uiToApiFormat(obj)
    return obj
  }

  /**
   * 从已载入的工作流文本提取可读摘要，供导入弹窗只读展示。
   * 兼容 API Export 与 UI Save 两种格式（经 wfNodes 统一转 API 格式）。
   */
  function extractWfSummary(text) {
    let nodes
    try {
      nodes = wfNodes(text)
    } catch (e) {
      return null
    }
    const all = Object.entries(nodes).filter(([, n]) => n && typeof n === 'object')
    const byClass = (types) => all.filter(([, n]) => types.includes(n.class_type))
    const firstByClass = (types) => byClass(types)[0]

    const samplerTypes = ['KSampler', 'KSamplerAdvanced', 'SamplerCustom', 'SamplerCustomAdvanced']
    const samplerNode = firstByClass(samplerTypes)
    const latentTypes = ['EmptyLatentImage', 'EmptyFlux2LatentImage']
    const latentNode = firstByClass(latentTypes)
    const loaderTypes = ['CheckpointLoaderSimple', 'CheckpointLoader', 'CheckpointLoaderNF4', 'unCLIPCheckpointLoader', 'DiffusersLoader', 'UNETLoader']
    // 标准底模加载器优先；找不到则回退到「权重加载节点」——且优先主模型
    // （DiT / UNet 等），排除 VAE / CLIP / LoRA 这类次要组件加载器，
    // 否则「底模」卡片会显示成 VAE 权重名（SeedVR2 放大链里 VAE 加载器 id 更小，
    // 而 JS 对象数字键按 id 升序枚举，会先命中它）。
    const loaderNode = firstByClass(loaderTypes)
      || all.find(([, n]) => isModelLoaderClass(n.class_type) && !/(vae|clip|lora|controlnet)/i.test(n.class_type || ''))
      || all.find(([, n]) => isModelLoaderClass(n.class_type))
    const loraNodes = byClass(['LoraLoader', 'LoraLoaderModelOnly'])

    function linkedNodeId(v) {
      return Array.isArray(v) && v.length >= 1 && typeof v[0] === 'string' ? String(v[0]) : null
    }
    function textOfLink(link) {
      const nid = linkedNodeId(link)
      if (!nid || !nodes[nid]) return ''
      const n = nodes[nid]
      if (n.class_type === 'CLIPTextEncode' || n.class_type === 'CLIPTextEncodeSDXL') {
        return n.inputs?.text || ''
      }
      return ''
    }

    let positiveText = ''
    let negativeText = ''
    const samplerInp = samplerNode?.[1]?.inputs
    if (samplerInp) {
      positiveText = textOfLink(samplerInp.positive)
      negativeText = textOfLink(samplerInp.negative)
    }

    const samplerData = samplerNode?.[1]
    // 无采样器的图像处理工作流（放大器 / 超分 / 修复）：执行节点就是处理器本身
    const processorNode = all.find(([, n]) => isImageProcessorClass(n.class_type))
    const samplerInputs = samplerData?.inputs || {}
    const latentInputs = latentNode?.[1]?.inputs || {}

    const toNum = (v) => {
      if (typeof v === 'number') return v
      if (typeof v === 'string' && /^-?\d+(\.\d+)?$/.test(v.trim())) return parseFloat(v)
      return null
    }

    // 权重 / 模型名：按常见权重输入键取字符串值（只认字符串，避免把连线 [id, slot] 当模型名）。
    // 兼容自定义节点（SeedVR2LoadDiTModel.model / UpscaleModelLoader.model_name 等）。
    const WEIGHT_INPUT_KEYS = [
      'ckpt_name', 'model_path', 'unet_name', 'model_name', 'dit_name',
      'model', 'vae_name', 'clip_name', 'lora_name',
    ]
    const weightNameOf = (node) => {
      const ins = (node && node.inputs) || {}
      for (const k of WEIGHT_INPUT_KEYS) {
        const v = ins[k]
        if (typeof v === 'string' && v.trim()) return v.trim()
      }
      return ''
    }

    return {
      valid: true,
      nodeCount: all.length,
      samplerType: samplerData?.class_type || '',
      samplerId: samplerNode?.[0] || '',
      // 执行节点信息：有采样器时是采样器；无采样器（放大 / 超分工作流）时是处理器节点
      hasSampler: !!samplerData,
      executorType: samplerData?.class_type || processorNode?.[1]?.class_type || '',
      width: toNum(latentInputs.width),
      height: toNum(latentInputs.height),
      steps: toNum(samplerInputs.steps),
      cfg: toNum(samplerInputs.cfg),
      samplerName: samplerInputs.sampler_name || '',
      scheduler: samplerInputs.scheduler || '',
      denoise: toNum(samplerInputs.denoise),
      checkpoint: weightNameOf(loaderNode?.[1]) || all.map(([, n]) => weightNameOf(n)).find(Boolean) || '',
      loras: loraNodes.map(([id, n]) => ({
        id,
        name: n.inputs?.lora_name || '',
        strength: toNum(n.inputs?.strength_model),
      })),
      positiveText,
      negativeText,
      hasLoadImage: all.some(([, n]) => n.class_type === 'LoadImage'),
      keyNodes: all.slice(0, 50).map(([id, n]) => ({ id, class_type: n.class_type || '', title: n._meta?.title || '' })),
    }
  }

  const wfSummary = computed(() =>
    importForm.workflowText ? extractWfSummary(importForm.workflowText) : null
  )

  /** 在工作流里找出某个 class_type 的所有节点 id（保持顺序，与后端注入顺序一致） */
  function findNodeIds(nodes, classTypes) {
    const set = new Set(classTypes)
    return Object.entries(nodes)
      .filter(([, n]) => n && typeof n === 'object' && set.has(n.class_type))
      .map(([id]) => String(id))
  }

  /**
   * 收集「图像输入节点的残留文件名」。
   * ComfyUI 导出工作流时，LoadImage.image 会带出上次用的图片文件名（如 abc.png）。
   * 这些只在导入时是历史残留，运行时 i2i 会被源图覆盖、t2i 不用 LoadImage，
   * 但会让人误以为「被绑死」，故导入时询问、在模板管理节点流里可单独清除。
   *
   * 兼容两种格式：
   *   - API 节点字典：node.class_type==='LoadImage' 且 inputs.image 为非空字符串
   *   - UI Save 格式（{nodes:[...]}）：node.type==='LoadImage' 且 widgets_values[0] 为非空字符串
   *     对应 WIDGET_NAMES_BY_TYPE 中 LoadImage: ['image', 'upload']，image 在 widgets 第 0 位。
   */
  function collectResidualLoadImages(apiNodes) {
    const names = []
    const isResidual = (v) => typeof v === 'string' && v.trim() !== ''
    if (apiNodes && Array.isArray(apiNodes.nodes)) {
      // UI Save 格式
      for (const n of apiNodes.nodes) {
        if (!n || n.type !== 'LoadImage') continue
        const wvs = Array.isArray(n.widgets_values) ? n.widgets_values : []
        if (isResidual(wvs[0])) names.push(wvs[0])
      }
    } else if (apiNodes && typeof apiNodes === 'object') {
      // API 节点字典
      for (const n of Object.values(apiNodes)) {
        if (!n || typeof n !== 'object' || n.class_type !== 'LoadImage') continue
        const img = n.inputs && n.inputs.image
        if (isResidual(img)) names.push(img)
      }
    }
    return names
  }

  /** 把收集到的残留文件名清空（原处改为空字符串，就地修改 apiNodes） */
  function stripLoadImageFiles(apiNodes) {
    const clear = (v) => typeof v === 'string' && v.trim() !== ''
    if (apiNodes && Array.isArray(apiNodes.nodes)) {
      for (const n of apiNodes.nodes) {
        if (!n || n.type !== 'LoadImage') continue
        if (!Array.isArray(n.widgets_values)) continue
        if (clear(n.widgets_values[0])) n.widgets_values[0] = ''
      }
    } else if (apiNodes && typeof apiNodes === 'object') {
      for (const n of Object.values(apiNodes)) {
        if (!n || typeof n !== 'object' || n.class_type !== 'LoadImage') continue
        if (n.inputs && clear(n.inputs.image)) n.inputs.image = ''
      }
    }
  }

  /**
   * 校验工作流结构。从源头拦截会让 ComfyUI /prompt 报低错的「坏模板」：
   *   1. JSON 必须可解析；
   *   2. 至少 1 个节点（空工作流直接拒）；
   *   3. 至少 1 个「执行节点」：采样器（KSampler / KSamplerAdvanced / SamplerCustom*）
   *      **或** 图像处理执行节点（放大器 / 超分 / 修复，如 SeedVR2VideoUpscaler /
   *      UltimateSDUpscale / ImageUpscaleWithModel），否则链路上产不出图像；
   *   4. 至少 1 个图片输出（SaveImage/PreviewImage），否则后端取不到产物；
   *   5. 含采样器时至少 1 个权重加载节点，否则采样器 model 链接一定缺
   *      （纯图像处理工作流不要求——它的权重由处理器自带加载器提供）；
   *   6. 所有 link 引用 [nid, idx] 的 nid 必须真实存在于工作流中。
   *
   * opts.requireLoadImage：i2i 场景强求 LoadImage 节点（源图注入位）；
   *                       t2i 场景不强求（文生图用 EmptyLatentImage）。
   */
  function validateWorkflow(text, opts = {}) {
    const requireLoadImage = !!opts.requireLoadImage
    let nodes
    try {
      nodes = wfNodes(text)
    } catch (e) {
      ElMessage.warning('工作流 JSON 解析失败：' + (e.message || e))
      return false
    }
    if (!nodes || typeof nodes !== 'object' || Object.keys(nodes).length === 0) {
      ElMessage.warning('工作流为空：请粘贴或拖入有效的 ComfyUI 工作流 JSON')
      return false
    }
    const allNodes = Object.values(nodes).filter((n) => n && typeof n === 'object')
    const samplerIds = findNodeIds(nodes, SAMPLER_TYPES)
    const outputIds = findNodeIds(nodes, IMAGE_OUTPUT_TYPES)
    // 权重加载节点：白名单 + 「Loader 家族 / Load<大写字母>」通用识别
    const loaderIds = Object.entries(nodes)
      .filter(([, n]) => n && typeof n === 'object' && isModelLoaderClass(n.class_type))
      .map(([id]) => String(id))
    // 图像处理执行节点（放大器 / 超分 / 修复类）：无采样器工作流的合法执行器
    const processorIds = Object.entries(nodes)
      .filter(([, n]) => n && typeof n === 'object' && isImageProcessorClass(n.class_type))
      .map(([id]) => String(id))
    // 新式采样器架构（ComfyUI 0.8+）：
    // 单独靠 KSamplerSelect / CFGGuider 不算"采样器执行节点"，
    // 必须配 SamplerCustomAdvanced / SamplerCustom 才算完整可执行。
    const newHelperIds = findNodeIds(nodes, NEW_SAMPLER_HELPER_TYPES)
    const newSamplerEntryIds = newHelperIds.filter((id) => {
      const t = nodes[id] && nodes[id].class_type
      return t === 'KSamplerSelect' || t === 'CFGGuider' || t === 'RandomNoise'
    })
    const hasNewSamplerPipeline =
      findNodeIds(nodes, ['SamplerCustom', 'SamplerCustomAdvanced']).length > 0 &&
      newSamplerEntryIds.length > 0
    const hasSampler = samplerIds.length > 0 || hasNewSamplerPipeline
    const hasProcessor = processorIds.length > 0

    // 执行节点 = 采样器（扩散生图）或图像处理执行节点（放大 / 超分 / 修复）。
    // 两者都没有 → 这条链路不可能产出图像（例：LoadImage → SaveImage 空转）。
    if (!hasSampler && !hasProcessor) {
      ElMessage.warning(
        '工作流缺少可执行节点：既没有采样器（KSampler / SamplerCustomAdvanced），' +
        '也没有图像处理节点（如 SeedVR2VideoUpscaler / UltimateSDUpscale / ImageUpscaleWithModel），无法执行生图'
      )
      return false
    }
    if (outputIds.length === 0) {
      ElMessage.warning('工作流缺少图片输出节点（SaveImage 或 PreviewImage），无法导出结果')
      return false
    }
    // 模型加载节点：仅「含采样器」时强制（采样器必须有底模 / 权重来源）。
    // 纯图像处理工作流（无采样器）的权重由处理器自带的加载器提供，不按底模白名单要求，
    // 否则 SeedVR2 这类工作流会被误判成「缺底模」而拒绝导入。
    if (hasSampler && loaderIds.length === 0) {
      ElMessage.warning('工作流缺少模型加载节点（如 CheckpointLoaderSimple），采样器将无法获得底模')
      return false
    }
    if (requireLoadImage) {
      const hasLoadImage = allNodes.some((n) => n.class_type === 'LoadImage')
      if (!hasLoadImage) {
        ElMessage.warning('图生图工作流必须包含 LoadImage 节点（源图会自动注入第一个 LoadImage 的 image 输入）')
        return false
      }
    }

    // link 完整性：所有 [nid, idx] 引用的 nid 必须真实存在。
    // 优先级：先校验采样器 inputs（最致命），再扫所有节点 inputs 给出首条错误。
    const idSet = new Set(Object.keys(nodes))
    const isMissingLink = (val) => Array.isArray(val) && val.length >= 1 && !idSet.has(String(val[0]))
    // 「采样器节点」= 老式标准采样器 + 新式 SamplerCustom* 入口
    const samplerLikeIds = Array.from(new Set([
      ...samplerIds,
      ...findNodeIds(nodes, ['SamplerCustom', 'SamplerCustomAdvanced']),
    ]))
    for (const nid of samplerLikeIds) {
      const inputs = nodes[nid] && nodes[nid].inputs
      if (!inputs || typeof inputs !== 'object') continue
      for (const [k, v] of Object.entries(inputs)) {
        if (isMissingLink(v)) {
          ElMessage.warning(
            '工作流链接断链：采样器节点 ' + nid + ' 的输入「' + k + '」引用了不存在的节点 ' + String(v[0]) +
            '。请在 ComfyUI 中修复后再导出 API JSON'
          )
          return false
        }
      }
    }
    // 全量扫描：除采样器外的任意节点断链也直接拒，避免导入后某一环报错却定位不到
    const skipInFullScan = new Set([
      ...SAMPLER_TYPES,
      'SamplerCustom', 'SamplerCustomAdvanced',
    ])
    for (const [nid, node] of Object.entries(nodes)) {
      if (!node || typeof node !== 'object' || !node.inputs || typeof node.inputs !== 'object') continue
      if (skipInFullScan.has(node.class_type)) continue
      for (const [k, v] of Object.entries(node.inputs)) {
        if (isMissingLink(v)) {
          ElMessage.warning(
            '工作流链接断链：节点 ' + nid + '（' + (node.class_type || '?') + '）的输入「' + k +
            '」引用了不存在的节点 ' + String(v[0])
          )
          return false
        }
      }
    }
    return true
  }

  async function submitImport() {
    if (!importForm.name.trim()) {
      ElMessage.warning('请填写模板名称')
      return
    }
    if (!importForm.workflowText.trim()) {
      ElMessage.warning('请粘贴或拖入 ComfyUI 工作流 JSON')
      return
    }
    if (!validateWorkflow(importForm.workflowText.trim(), { requireLoadImage: scene === 'i2i' })) return
    // UI Save 格式「原样」传给后端：由后端 _ui_save_to_api_nodes 用 ComfyUI /object_info
    // 动态还原 widget 参数。
    // 原因：前端 WIDGET_NAMES_BY_TYPE 只覆盖常见节点，遇到自定义节点
    // （ImageScaleByAspectRatio V2 / PurgeVRAM V2 / ColorAdapter 等）会丢弃 widgets_values，
    // 导致导入后 ComfyUI 报 "Required input is missing: xxx"。
    // 后端有 ComfyUI 连接，能查 /object_info 拿到真实输入名序列，转换更准确。
    // API 格式（已是标准节点字典）也原样传，无需转换。
    let apiNodes
    try {
      const raw = JSON.parse(importForm.workflowText.trim())
      apiNodes = Array.isArray(raw && raw.nodes) ? raw : wfNodes(importForm.workflowText.trim())
    } catch (e) {
      ElMessage.warning('工作流 JSON 解析失败：' + (e.message || e))
      return
    }
    if (importSubmitting.value) return
    importSubmitting.value = true
    try {
      // 导入时检测「图像输入节点的残留文件名」，询问是否清除（避免用户误以为被绑死）。
      // 注意：apiNodes 在 UI Save 格式下是原始对象（含 nodes[]），必须就地改后再 stringify。
      const residual = collectResidualLoadImages(apiNodes)
      if (residual.length) {
        const preview = residual.slice(0, 3).join('、') + (residual.length > 3 ? ' 等' : '')
        const ok = await useConfirm().open({
          title: '清除残留图片',
          message:
            '检测到 ' + residual.length + ' 个图像输入节点带有残留文件名（' + preview + '）。\n' +
            '这些只是导入时带出的历史图片，运行时会被左侧上传的源图覆盖，但会让人误以为被绑死。\n\n' +
            '是否清除这些残留文件名？',
          confirmText: '清除',
          cancelText: '保留',
        })
        if (ok) stripLoadImageFiles(apiNodes)
      }
      const r = await t2iTemplatesCreate({
        name: importForm.name.trim(),
        category: importForm.category.trim() || '自定义',
        mode: 'custom',
        workflow: JSON.stringify(apiNodes),
        width: importForm.width,
        height: importForm.height,
        steps: importForm.steps,
        cfg: importForm.cfg,
        sampler: importForm.sampler,
        scheduler: importForm.scheduler,
        denoise: importForm.denoise,
        checkpoint: importForm.checkpoint,
        negative: importForm.negative,
        style_suffix: importForm.style_suffix,
      })
      const tpl = (r && r.template) || {}
      ElMessage.success('模板「' + (tpl.name || importForm.name) + '」已导入并选用')
      importVisible.value = false
      clearWfFile()
      if (onImported) await onImported()
      if (tpl.id && onSelect) onSelect(tpl.id)
    } catch (e) {
      // 导入失败文案可能很长：后端在 ComfyUI 离线时会抛 WidgetValuesLostError，
      // 点明「哪个节点的控件参数无法还原 + 需要启动 ComfyUI 重新导入」。
      // toast 一闪而过根本看不全，故用「必须点确定才消失」的弹窗。
      useConfirm().alertError({ title: '导入失败', message: e.message || String(e) })
    } finally {
      importSubmitting.value = false
    }
  }

  return {
    scene,
    importVisible, importSubmitting, wfDragOver, wfFileInput, wfFileName,
    importForm, clearWfFile, onWfFileSelect, onWfDrop, pickWfFile, submitImport,
    wfSummary, extractWfSummary,
  }
}

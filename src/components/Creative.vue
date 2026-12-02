<script setup>
import { ref, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { useConfirm } from '../composables/useConfirm.js'
import { usePersistedState } from '../composables/usePersist'
import { LEXICON } from '../data/creativeLexicon'
import {
  creativeInspire, creativePolish, creativeGenerate, t2iGenerate,
  creativeInspireImageUpload, creativeImg2StoryUpload,
  creativeHookSave, creativeHookList, creativeGenHistory, creativeGenHistoryDelete,
  creativeLexPending, creativeLexPendingCount, creativeLexReview, creativeLexSubmit, creativeLexRecall,
  creativeLexPersonal, creativeLexPersonalSave, creativeLexPersonalRemove,
  creativeLexFavoriteToggle, creativeLexFavorites,
  creativeWordStat, creativeWordStats,
  creativeDirectorCheck, creativeDirectorEval, creativeAdoptionsRecent,
} from '../api.js'
import DictionaryGalaxy3D from './DictionaryGalaxy3D.vue'
import WorkbenchFrame from './creative/WorkbenchFrame.vue'
import CollectionPage from './creative/CollectionPage.vue'
import SpaceIcon from './creative/SpaceIcon.vue'
import { useRecentLexiconGroups } from '../composables/useRecentLexiconGroups.js'

defineOptions({ name: 'Creative' })

// 统一确认/提示弹窗（项目铁律：禁止 ElMessage 替代弹窗，ElMessageBox build 后不渲染）
const confirm = useConfirm()

// ============================================================
// 持久化状态：组合台 + Tab/筛选（刷新不丢，多组件同步）
// ============================================================
const craft = usePersistedState('wn_creative_state', {
  selected: [],          // 已选词条（按添加顺序，可拖拽）
  activeTab: 'workbench',   // workbench(创作工作台) | browse | compose | inspire | review | mylib
  activeGroup: '全部',   // 当前一级分类
  activeSub: '全部',     // 当前子分类
  search: '',            // 搜索词（中英）
  view: 'galaxy',        // galaxy | list —— 词典浏览视图模式（2026-09-05 宇宙视图重构）
})

// 最近使用分类（用于 3D 视图默认展示前 3 颗星球）
const recentLex = useRecentLexiconGroups()
const recentTop3 = computed(() => recentLex.top(3, groupList.value.filter(g => g !== '全部').slice(0, 3)))

// 3D 视图专用数据：按 search 过滤后的全分组词条（不再按 activeGroup/activeSub 过滤 —— 3D 是导航视图）
// 2026-09-05 升级：模糊匹配（子序列），解决「substr 拼错就搜不到」的问题
function fuzzyMatch(q, text) {
  if (!q) return true
  if (!text) return false
  const Q = q.toLowerCase()
  const T = text.toLowerCase()
  if (T.includes(Q)) return true  // 精确子串（高分）
  // 子序列匹配：q 的字符按顺序出现在 t 中（容忍拼写顺序/缺字）
  let i = 0
  for (let k = 0; k < T.length && i < Q.length; k++) {
    if (T[k] === Q[i]) i++
  }
  return i === Q.length
}

const galaxyGroups = computed(() => {
  const q = (craft.search || '').trim()
  const out = []
  for (const g of LEXICON) {
    const items = []
    // 子分类聚合（给 3D 宇宙视图渲染"卫星"）：只统计搜索命中的词条数
    const subMap = new Map()
    for (const s of g.subs) {
      const subName = s.sub || '未细分'
      let hit = 0
      for (const it of s.items) {
        if (!q || fuzzyMatch(q, it.zh) || fuzzyMatch(q, it.en)) {
          items.push({ ...it, key: `${g.group}|${s.sub || ''}|${it.zh}|${it.en}`, sub: subName })
          hit++
        }
      }
      if (hit) {
        const prev = subMap.get(subName)
        if (prev) prev.count += hit
        else subMap.set(subName, { name: subName, count: hit })
      }
    }
    if (items.length) out.push({ name: g.group, count: items.length, items, subs: [...subMap.values()] })
  }
  return out
})

// 3D 视图 → 添加词条（同时标记该分类为最近使用）
const onGalaxyAdd = (it, sourceRect) => {
  addToComposeWithStat(it, sourceRect)
  if (it && it._group) recentLex.touch(it._group)
}
// 3D 视图聚焦某星球 → 也标记最近使用
const onGalaxyFocus = (name) => {
  if (name) recentLex.touch(name)
}
// 3D 视图 WebGL 不可用 → 自动降级到 2D 列表
const onGalaxyFail = () => { craft.view = 'list' }

// ============================================================
// 数据派生：分类树 + 当前可见词条
// ============================================================
const groupList = computed(() => ['全部', ...LEXICON.map(g => g.group)])

const subList = computed(() => {
  if (craft.activeGroup === '全部') return ['全部']
  const g = LEXICON.find(x => x.group === craft.activeGroup)
  if (!g) return ['全部']
  const subs = g.subs.map(s => s.sub || '未细分')
  return ['全部', ...subs]
})

// 把 group/sub 拍平为 (zh, en, hot, neg, group, sub) 列表，应用搜索
const currentItems = computed(() => {
  const out = []
  for (const g of LEXICON) {
    if (craft.activeGroup !== '全部' && g.group !== craft.activeGroup) continue
    for (const s of g.subs) {
      const subName = s.sub || '未细分'
      if (craft.activeSub !== '全部' && subName !== craft.activeSub) continue
      for (const it of s.items) {
        out.push({
          key: `${g.group}|${subName}|${it.zh}|${it.en}`,
          zh: it.zh,
          en: it.en,
          hot: !!it.hot,
          neg: !!it.neg,
          group: g.group,
          sub: subName,
        })
      }
    }
  }
  const q = (craft.search || '').trim()
  if (q) {
    return out.filter(it => fuzzyMatch(q, it.zh) || fuzzyMatch(q, it.en))
  }
  return out
})

const selectedSet = computed(() => new Set(craft.selected.map(x => x.key)))

// ============================================================
// 选中 / 取消 / 拖拽 / 清空
// ============================================================
const addToCompose = (it) => {
  if (selectedSet.value.has(it.key)) {
    ElMessage.info('已在组合台中：' + it.zh)
    return
  }
  craft.selected.push({
    key: it.key,
    zh: it.zh,
    en: it.en,
    hot: it.hot,
    neg: it.neg,
    group: it.group,
    sub: it.sub,
  })
  ElMessage.success('已加入组合台：' + it.zh)
}

const removeFromCompose = (key) => {
  const idx = craft.selected.findIndex(x => x.key === key)
  if (idx >= 0) craft.selected.splice(idx, 1)
}

const clearCompose = () => {
  if (craft.selected.length === 0) return
  craft.selected.splice(0, craft.selected.length)
  ElMessage.success('组合台已清空')
}

// 拖拽排序
const dragIdx = ref(null)
const onDragStart = (idx, e) => {
  dragIdx.value = idx
  // 让 dragstart 在 chip 本身也能拖
  if (e && e.dataTransfer) e.dataTransfer.effectAllowed = 'move'
}
const onDragOver = (e) => {
  e.preventDefault()
  if (e.dataTransfer) e.dataTransfer.dropEffect = 'move'
}
const onDrop = (idx) => {
  const from = dragIdx.value
  dragIdx.value = null
  if (from === null || from === idx) return
  const item = craft.selected.splice(from, 1)[0]
  craft.selected.splice(idx, 0, item)
}
const onDragEnd = () => { dragIdx.value = null }

// ============================================================
// 双语提示词输出（正面词 / 负面词 自动分离）
// ============================================================
const positiveItems = computed(() => craft.selected.filter(x => !x.neg))
const negativeItems = computed(() => craft.selected.filter(x => x.neg))

const zhPrompt = computed(() => positiveItems.value.map(x => x.zh).join('，'))
const enPrompt = computed(() => {
  // 润色优先：点过「AI 润色」后改用整段润色结果，取消润色即回退为词条拼接版
  const polished = ins.polished && ins.polished.en_prompt
  return polished ? polished : positiveItems.value.map(x => x.en).join(', ')
})
const negPrompt = computed(() => negativeItems.value.map(x => x.en).join(', '))

const copy = async (text, label) => {
  if (!text) { ElMessage.warning('暂无可复制内容（' + label + '）'); return }
  try {
    await navigator.clipboard.writeText(text)
    ElMessage.success('已复制' + label)
  } catch {
    const ta = document.createElement('textarea')
    ta.value = text
    ta.style.position = 'fixed'
    ta.style.left = '-9999px'
    document.body.appendChild(ta)
    ta.select()
    try { document.execCommand('copy') } catch { /* ignore */ }
    document.body.removeChild(ta)
    ElMessage.success('已复制' + label)
  }
}

// ============================================================
// 任务 4：AI 润色（在线 DeepSeek 把词条洗成完整提示词段落）
// 走在线而非 /ai/polish（后者是「场景描述→中文分镜脚本」，且按 settings 可能落到
// 本地小模型，容易把用户精挑的词条洗成空泛套话）。
// ============================================================
const polishing = ref(false)
const polishPrompt = async () => {
  if (polishing.value) return
  if (positiveItems.value.length === 0) {
    ElMessage.warning('组合台没有正面词条，先去选词')
    return
  }
  polishing.value = true
  try {
    ins.polished = await creativePolish({ items: craft.selected.slice(0, 60) })
    ElMessage.success('润色完成，英文提示词已替换为完整段落')
  } catch (e) {
    ElMessage.error('润色失败：' + (e.message || e))
  } finally {
    polishing.value = false
  }
}
const cancelPolish = () => {
  ins.polished = null
  ElMessage.info('已恢复为词条拼接版提示词')
}

// 出图试效果：工坊只负责拼词（设计决策②），出图复用现有本地文生图管线入队，
// 不在工坊内自建生成逻辑；enhance=false 避免模型二次扩充洗掉用户精挑的词条。
const generating = ref(false)
const tryGenerate = async () => {
  if (generating.value) return
  if (!enPrompt.value) { ElMessage.warning('提示词为空，先选词条'); return }
  generating.value = true
  try {
    await t2iGenerate({
      prompt: enPrompt.value,
      negative: negPrompt.value,
      width: 1024,
      height: 1024,
      steps: 20,
      cfg: 7.0,
      count: 1,
      seed: -1,
      enhance: false,
      style: '写实',
    })
    ElMessage.success('已提交出图，去「文生图」页或任务中心看结果')
  } catch (e) {
    ElMessage.error('出图失败：' + (e.message || e))
  } finally {
    generating.value = false
  }
}

// ============================================================
// 任务 5：灵感触发（在线 DeepSeek「灵感企划官」→ 三类灵感卡）
// ============================================================
// 灵感产物独立持久化：模式 / 结果 / 收藏 / 我的配方（刷新不丢）
const ins = usePersistedState('wn_creative_inspire', {
  mode: 'word_combo',   // word_combo | theme
  theme: '',            // 主题模式的一句话输入
  polished: null,       // AI 润色结果（非空则覆盖组合台的英文提示词输出）
  result: null,         // 最近一次灵感结果
  favorites: [],        // 收藏的灵感卡（带来源词条，便于回工坊调整）
  recipes: [],          // 我的配方：{ id, name, items, created_at }
})

const inspiring = ref(false)

const inspire = async () => {
  if (inspiring.value) return
  if (ins.mode === 'word_combo' && craft.selected.length === 0) {
    ElMessage.warning('请先在「词典浏览」选中词条，再到「组合台」点灵感触发')
    return
  }
  if (ins.mode === 'theme' && !ins.theme.trim()) {
    ElMessage.warning('请输入一句话主题')
    return
  }
  craft.activeTab = 'inspire'
  inspiring.value = true
  try {
    const body = ins.mode === 'theme'
      ? { mode: 'theme', theme: ins.theme.trim() }
      : { mode: 'word_combo', items: craft.selected.slice(0, 40) }
    ins.result = await creativeInspire(body)
    ElMessage.success('灵感已生成（' + (ins.result.used || '在线模型') + '）')
  } catch (e) {
    ElMessage.error('灵感生成失败：' + (e.message || e))
  } finally {
    inspiring.value = false
  }
}

// ---- 收藏灵感卡（带来源词条，便于回工坊调整／反查灵感从哪组词来）----
const favKey = (type, card) => type + '|' + (card.title || '')
const isFav = (type, card) => ins.favorites.some(f => f.key === favKey(type, card))
const toggleFav = (type, card) => {
  const key = favKey(type, card)
  const idx = ins.favorites.findIndex(f => f.key === key)
  if (idx >= 0) {
    ins.favorites.splice(idx, 1)
    ElMessage.info('已取消收藏')
  } else {
    ins.favorites.push({
      key,
      type,
      card: JSON.parse(JSON.stringify(card)),
      source: (ins.result && ins.result.source_items) || [],
      created_at: Date.now(),
    })
    ElMessage.success('已收藏到「我的收藏」')
  }
}

// ---- 我的配方（词条组合快照，可一键载入回组合台）----
// 原 dialog 模式已废：顶部「📋 我的配方」/ 灵感卡「<SpaceIcon name="clipboard" /> 存为配方」都改为切到「我的配方」tab。
const recipeName = ref('')
// 「<SpaceIcon name="clipboard" /> 存为配方」（灵感卡 tab 内）→ 直接保存当前组合（带命名/自动命名）+ 弹「已存为配方」提示，
// 再切到「我的配方」tab 看结果。修复前只切 tab 不保存，用户点完以为没反应（2026-09-10 修复）。
const openSaveRecipe = async () => {
  if (craft.selected.length === 0) {
    confirm.alertError({ title: '组合台为空', message: '请先在「词典浏览」选中词条，再到「我的配方」标签页保存。' })
    return
  }
  await confirmSaveRecipe()
  craft.activeTab = 'recipes'
}
// 「我的配方」tab 内「保存当前组合」：async + try/catch + useConfirm().ok 显式反馈
// 根因：旧版同步函数 + ElMessage.success，若 push 异常或 ElMessage 不可用则静默失败、用户「没提示」。
const confirmSaveRecipe = async () => {
  if (craft.selected.length === 0) {
    confirm.alertError({ title: '组合台为空', message: '请先在「词典浏览」选中词条。' })
    return
  }
  const name = (recipeName.value || '').trim() || ('配方 ' + new Date().toLocaleString('zh-CN'))
  try {
    ins.recipes.push({
      id: 'r' + Date.now(),
      name,
      items: JSON.parse(JSON.stringify(craft.selected)),
      created_at: Date.now(),
    })
    recipeName.value = ''
    await confirm.alertInfo({ title: '已存为配方', message: `「${name}」已保存到「我的配方」标签页，可随时点「载入」回组合台。` })
  } catch (e) {
    confirm.alertError({ title: '保存配方失败', message: String(e?.message || e) })
  }
}
const loadRecipe = (r) => {
  craft.selected.splice(0, craft.selected.length, ...JSON.parse(JSON.stringify(r.items || [])))
  craft.activeTab = 'compose'
  ElMessage.success('已载入配方：' + r.name)
}
const removeRecipe = (id) => {
  const idx = ins.recipes.findIndex(r => r.id === id)
  if (idx >= 0) { ins.recipes.splice(idx, 1); ElMessage.info('配方已删除') }
}

// ============================================================
// 统计
// ============================================================
const positiveCount = computed(() => positiveItems.value.length)
const negativeCount = computed(() => negativeItems.value.length)

// ============================================================
// 任务 1·下游落地：剧情卡一键 → creative_hooks（持久化为剧本钩子）
// ============================================================
const savingHook = ref(false)
const saveStoryAsHook = async (c) => {
  if (!c || !c.title) { ElMessage.warning('剧情卡为空'); return }
  savingHook.value = true
  try {
    const sourceItems = (ins.result && ins.result.source_items) || []
    await creativeHookSave({
      title: c.title,
      characters: c.character || '',
      conflict: c.conflict || '',
      hook: c.hook || '',
      source_items: sourceItems,
    })
    ElMessage.success('已存为钩子：' + c.title)
  } catch (e) {
    ElMessage.error('存钩子失败：' + (e.message || e))
  } finally {
    savingHook.value = false
  }
}

const applyMoodAsStyleAnchor = (c) => {
  if (!c) return
  const anchorText = (c.atmosphere || '') + '，' + (c.style_guide || '')
  const anchorKey = 'ANCHOR|' + (c.title || anchorText.slice(0, 30))
  if (craft.selected.find((x) => x.key === anchorKey)) {
    ElMessage.info('该情绪锚已加入组合台')
    return
  }
  craft.selected.push({
    key: anchorKey,
    zh: c.title + '（情绪锚）',
    en: anchorText.slice(0, 200),
    hot: false,
    neg: false,
    group: '风格锚',
    sub: '灵感→情绪',
  })
  ElMessage.success('已加入组合台：「' + c.title + '」风格锚')
}

const submittingSuggestions = ref(false)
const submitSuggestionsAsCandidates = async () => {
  const list = (ins.result && ins.result.suggested_assets) || []
  if (!list.length) { ElMessage.warning('本轮没有建议资产'); return }
  submittingSuggestions.value = true
  try {
    let n = 0
    for (const a of list.slice(0, 5)) {
      const zh = String(a).trim().slice(0, 80)
      if (!zh) continue
      try {
        await creativeLexSubmit({ zh, group_name: '建议沉淀', source: 'inspire_backflow', confidence: 0.6 })
        n++
      } catch (e) { /* 容错 */ }
    }
    ElMessage.success('已提交 ' + n + ' 条建议沉淀入审核队列')
    pendingCount.value = await creativeLexPendingCount().catch(() => 0)
  } finally {
    submittingSuggestions.value = false
  }
}

// 任务 1·下游：画面卡 → 直接把 en_prompt 加入组合台（作为一条参考正向词）
const applyVisualToCompose = (c) => {
  if (!c || !c.en_prompt) { ElMessage.warning('画面卡为空'); return }
  const key = 'VISUAL|' + (c.title || c.en_prompt.slice(0, 30))
  if (craft.selected.find((x) => x.key === key)) {
    ElMessage.info('该画面卡已在组合台中')
    return
  }
  craft.selected.push({
    key,
    zh: c.title + '（画面卡参考）',
    en: c.en_prompt,
    hot: false,
    neg: false,
    group: '画面卡',
    sub: '灵感→画面',
  })
  craft.activeTab = 'compose'
  ElMessage.success('已把画面卡英文提示词加入组合台，可直接出图')
}

// ============================================================
// 任务 2：灵感触发第三实体 — 看图触发（multipart 上传，温度 0.8）
// ============================================================
const imageFile = ref(null)
const imagePreview = ref('')
const onPickInspireImage = (e) => {
  const f = (e.target.files && e.target.files[0]) || null
  if (!f) return
  if (!/^image\//.test(f.type || '')) {
    ElMessage.error('请选择图片文件'); return
  }
  imageFile.value = f
  const reader = new FileReader()
  reader.onload = (ev) => { imagePreview.value = String(ev.target?.result || '') }
  reader.readAsDataURL(f)
}
const clearInspireImage = () => { imageFile.value = null; imagePreview.value = '' }
const inspiringByImage = ref(false)
const inspireFromImage = async () => {
  if (!imageFile.value) { ElMessage.warning('请先选一张参考图'); return }
  if (inspiringByImage.value) return
  inspiringByImage.value = true
  try {
    ins.result = await creativeInspireImageUpload(imageFile.value)
    ins.mode = 'image'
    craft.activeTab = 'inspire'
    ElMessage.success('看图灵感已生成（temperature 0.8）')
    pendingCount.value = await creativeLexPendingCount().catch(() => pendingCount.value)
  } catch (e) {
    ElMessage.error('看图灵感失败：' + (e.message || e))
  } finally {
    inspiringByImage.value = false
  }
}

// ============================================================
// 任务 3：从图到故事（设计思路 §6.2）
// ============================================================
const storyFile = ref(null)
const storyPreview = ref('')
const onPickStoryImage = (e) => {
  const f = (e.target.files && e.target.files[0]) || null
  if (!f) return
  if (!/^image\//.test(f.type || '')) { ElMessage.error('请选择图片文件'); return }
  storyFile.value = f
  const reader = new FileReader()
  reader.onload = (ev) => { storyPreview.value = String(ev.target?.result || '') }
  reader.readAsDataURL(f)
}
const clearStoryImage = () => { storyFile.value = null; storyPreview.value = '' }
const storyResult = ref(null)
const storyBusy = ref(false)
// storyDialog / openStoryDialog 已废（2026-09-10 迁入 tab）；保留 storyResult / storyFile / storyPreview 供 tab 面板渲染
const runImg2Story = async () => {
  if (!storyFile.value) { ElMessage.warning('请先选一张图'); return }
  if (storyBusy.value) return
  storyBusy.value = true
  try {
    storyResult.value = await creativeImg2StoryUpload(storyFile.value)
    ElMessage.success('从图到故事已生成（4 区：人物/场景/钩子/分镜）')
  } catch (e) {
    ElMessage.error('从图到故事失败：' + (e.message || e))
  } finally {
    storyBusy.value = false
  }
}
const recallStoryAsCandidates = async () => {
  if (!storyResult.value) return
  const items = (storyResult.value.plot_hook || []).map((s) => ({ zh: String(s).slice(0, 40) }))
  if (!items.length) { ElMessage.warning('没有可回流收录的钩子'); return }
  try {
    await creativeLexRecall({ items })
    ElMessage.success('已把 ' + items.length + ' 条钩子进审核队列（待人工 review）')
    pendingCount.value = await creativeLexPendingCount().catch(() => pendingCount.value)
  } catch (e) { ElMessage.error('收录失败：' + (e.message || e)) }
}

// ============================================================
// 生成历史（2026-09-05）：后端 creative_gen_history 每次生成全量落库，
// 不论是否采纳。此处提供查看 / 载入复用 / 删除。
// ============================================================
// histDialog / openHistory 已废（2026-09-10 迁入 tab）；切 tab 时直接在 tab click 调 loadHistory()
const histLoading = ref(false)
const histItems = ref([])
const histTotal = ref(0)
const histKind = ref('')   // '' 全部 | inspire | inspire_image | img2story | polish
const HIST_KIND_LABEL = { inspire: '灵感触发', inspire_image: '看图灵感', img2story: '图生故事', polish: 'AI 润色' }

const loadHistory = async () => {
  histLoading.value = true
  try {
    const r = await creativeGenHistory({ kind: histKind.value, limit: 100 })
    histItems.value = r.items || []
    histTotal.value = r.total || 0
  } catch (e) {
    ElMessage.error('生成历史加载失败：' + (e.message || e))
  } finally {
    histLoading.value = false
  }
}
const switchHistKind = (k) => { histKind.value = k; loadHistory() }

// 历史条目摘要预览（卡片标题 / 润色文首句 / 故事摘要）
const histPreview = (it) => {
  const r = it.result || {}
  if (r.cards) {
    const titles = []
    for (const k of ['visual', 'story', 'mood']) {
      for (const c of (r.cards[k] || [])) { if (c.title) titles.push(c.title) }
    }
    return titles.slice(0, 4).join(' / ') || '(无卡片标题)'
  }
  if (r.en_prompt) return String(r.en_prompt).slice(0, 120)
  if (r.summary) return String(r.summary).slice(0, 120)
  return ''
}
const histTime = (ts) => {
  if (!ts) return ''
  const d = new Date(Number(ts) * 1000)
  const p = (n) => String(n).padStart(2, '0')
  return (d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + p(d.getHours()) + ':' + p(d.getMinutes())
}

// 载入复用：灵感类直接载入灵感卡视图；图生故事切到「从图到故事」tab；润色复制提示词
// 原 histDialog / storyDialog 已废：改为切 tab 模式
const reuseHistory = (it) => {
  const r = it.result || {}
  if (it.kind === 'inspire' || it.kind === 'inspire_image') {
    if (!r.cards) { ElMessage.warning('该条历史没有灵感卡数据'); return }
    ins.result = r
    craft.activeTab = 'inspire'
    ElMessage.success('已载入历史灵感卡（' + histTime(it.created_at) + '），可继续收藏 / 存钩子 / 存配方')
  } else if (it.kind === 'img2story') {
    storyResult.value = r
    storyFile.value = null
    storyPreview.value = ''
    craft.activeTab = 'story'
    ElMessage.success('已载入历史「从图到故事」结果')
  } else if (it.kind === 'polish') {
    copy(r.en_prompt || '', '润色提示词')
  }
}
const removeHistory = async (it) => {
  const okDel = await useConfirm().open({
    title: '删除生成历史',
    message: '确定删除这条「' + (HIST_KIND_LABEL[it.kind] || it.kind) + ' · ' + (it.title || '') + '」历史记录吗？删除后不可恢复。',
    confirmText: '删除',
    cancelText: '取消',
  })
  if (!okDel) return
  try {
    await creativeGenHistoryDelete(it.gen_id)
    histItems.value = histItems.value.filter((x) => x.gen_id !== it.gen_id)
    histTotal.value = Math.max(0, histTotal.value - 1)
    ElMessage.success('已删除')
  } catch (e) {
    ElMessage.error('删除失败：' + (e.message || e))
  }
}

// ============================================================
// 任务 4：词条审核待办（个人词条库中审核）
// ============================================================
const pendingItems = ref([])
const pendingBusy = ref(false)
const pendingCount = ref(0)
const editDialogVisible = ref(false)
async function refreshPending() {
  pendingBusy.value = true
  try {
    const r = await creativeLexPending('pending', '')
    pendingItems.value = r.items || []
    pendingCount.value = (r.items || []).length || (r.count || 0)
  } catch (e) {
    // 静默
  } finally {
    pendingBusy.value = false
  }
}
async function refreshPendingCount() {
  try { pendingCount.value = await creativeLexPendingCount() } catch {}
}
async function reviewOne(it, action) {
  try {
    await creativeLexReview({
      pending_id: it.pending_id,
      action,
      edits: { zh: it.zh, en: it.en || '', group_name: it.group_name || '未分类' },
    })
    ElMessage.success('已处理：' + action)
    await refreshPending()
  } catch (e) {
    ElMessage.error('审核失败：' + (e.message || e))
  }
}
const editingPending = ref(null)
function openEditPending(it) { editingPending.value = JSON.parse(JSON.stringify(it)); editDialogVisible.value = true }
async function saveEditPending() {
  const it = editingPending.value
  if (!it) return
  try {
    await creativeLexReview({
      pending_id: it.pending_id,
      action: 'modify',
      edits: { zh: it.zh, en: it.en, group_name: it.group_name },
    })
    ElMessage.success('已修改并入正式词库')
    editingPending.value = null
    await refreshPending()
  } catch (e) { ElMessage.error('修改失败：' + (e.message || e)) }
}

// ============================================================
// 任务 5：词条动态增长（前端加权 + 上报 add/adopt/success）
// ============================================================
const wordStats = ref([])
async function refreshWordStats() {
  try {
    const r = await creativeWordStats(50)
    wordStats.value = r.items || []
  } catch {}
}
const scoreMap = computed(() => {
  const m = {}
  for (const w of wordStats.value || []) {
    m[(w.zh || '').trim()] = (w.score || 0)
  }
  return m
})

const addToComposeWithStat = (it, sourceRect) => {
  // 连击系统：3s 内连续加词条
  const now = Date.now()
  if (now - lastAddTime < 3000) comboCount.value++
  else comboCount.value = 1
  lastAddTime = now
  comboVisible.value = true
  clearTimeout(comboTimer)
  comboTimer = setTimeout(() => { comboVisible.value = false; comboCount.value = 0 }, 2800)

  addToCompose(it)
  // 飞入动效（所有入口统一触发）
  if (it && it.zh) flyToCompose(sourceRect, it.zh, comboCount.value)
  creativeWordStat({ zh: it.zh, en: it.en, group_name: it.group, kind: 'add' }).catch(() => {})
  // 2D / 3D 任一入口加词，都把所在 group 推到最近使用（下次 3D 默认放大展示）
  if (it && it.group) recentLex.touch(it.group)
}

// ============================================================
// 游戏化：词条飞入组合台动效 + 连击提示
// ============================================================
const comboCount = ref(0)
const comboVisible = ref(false)
let comboTimer = null
let lastAddTime = 0

function flyToCompose(sourceRect, itemZh, combo) {
  // 目标：组合台 tab 按钮
  const target = document.querySelector('.tab-compose')
  const tr = target ? target.getBoundingClientRect()
    : { left: window.innerWidth - 120, top: 60, width: 80, height: 30 }
  const tx = tr.left + tr.width / 2
  const ty = tr.top + tr.height / 2
  const sx = sourceRect ? sourceRect.left + sourceRect.width / 2 : window.innerWidth / 2
  const sy = sourceRect ? sourceRect.top + sourceRect.height / 2 : window.innerHeight / 2

  const fly = document.createElement('div')
  fly.className = 'fly-chip'
  fly.textContent = itemZh
  if (combo >= 8) fly.classList.add('gold')
  else if (combo >= 5) fly.classList.add('purple')
  else if (combo >= 3) fly.classList.add('blue')
  document.body.appendChild(fly)
  fly.style.left = sx + 'px'
  fly.style.top = sy + 'px'

  // 抛物线弧高
  const mx = sx + (tx - sx) / 2
  const my = Math.min(sy, ty) - 60 - Math.random() * 60
  const anim = fly.animate([
    { left: sx + 'px', top: sy + 'px', transform: 'translate(-50%,-50%) scale(1)', opacity: 1 },
    { left: mx + 'px', top: my + 'px', transform: 'translate(-50%,-50%) scale(1.25)', opacity: 1, offset: 0.55 },
    { left: tx + 'px', top: ty + 'px', transform: 'translate(-50%,-50%) scale(0.25)', opacity: 0.4 }
  ], { duration: 550 + Math.random() * 150, easing: 'cubic-bezier(0.45, 0, 0.8, 0.4)' })
  anim.onfinish = () => {
    fly.remove()
    if (target) {
      target.classList.remove('bounce')
      void target.offsetWidth
      target.classList.add('bounce')
    }
  }
}

const toggleFavWithEval = (type, card) => {
  const wasOn = isFav(type, card)
  toggleFav(type, card)
  if (!wasOn) {
    const src = (ins.result && ins.result.source_items) || []
    creativeDirectorEval({
      card_type: type,
      card_title: card.title,
      card_json: card,
      source_items: src,
      action: 'fav',
    }).catch(() => {})
    creativeWordStat({
      zh: (card.title || '').slice(0, 60),
      group_name: '灵感卡',
      kind: 'adopt',
    }).catch(() => {})
  }
}

// ============================================================
// 任务 6：导演冲突检查（出图前）+ 采纳后点评
// ============================================================
async function directorPrecheck() {
  if (!craft.selected.length) {
    return { passed: true, issues: [] }
  }
  try {
    const r = await creativeDirectorCheck({ items: craft.selected })
    if (!r.passed && (r.issues || []).length) {
      const lines = (r.issues || []).map((i) => '· [' + (i.level || 'hint') + '] ' + i.msg).join('\n')
      const ok = await useConfirm().open({
        title: '组合冲突检查',
        message: '导演提示：\n' + lines + '\n\n是否继续出图？',
        confirmText: '继续出图',
        cancelText: '回工坊改',
        danger: false,
      })
      if (!ok) return { passed: false, cancelled: true, issues: r.issues || [] }
    }
    return { passed: true, issues: r.issues || [] }
  } catch (e) {
    return { passed: true, issues: [], err: String(e.message || e) }
  }
}

const tryGenerateWithCheck = async () => {
  const r = await directorPrecheck()
  if (r && r.cancelled) return
  await tryGenerate()
  for (const it of positiveItems.value.slice(0, 30)) {
    creativeWordStat({ zh: it.zh, en: it.en, group_name: it.group, kind: 'success' }).catch(() => {})
  }
}

// ============================================================
// 任务 7：我的词库 + 词条收藏
// ============================================================
const personalItems = ref([])
const personalBusy = ref(false)
const personalForm = ref({ zh: '', en: '', group_name: '我的词库', tags: '' })
async function refreshPersonal() {
  personalBusy.value = true
  try {
    const r = await creativeLexPersonal()
    personalItems.value = r.items || []
  } catch (e) {
    // 静默
  } finally {
    personalBusy.value = false
  }
}
async function submitPersonal() {
  if (!personalForm.value.zh.trim()) { ElMessage.warning('中文名必填'); return }
  try {
    await creativeLexPersonalSave({
      zh: personalForm.value.zh.trim(),
      en: personalForm.value.en.trim(),
      group_name: personalForm.value.group_name.trim() || '我的词库',
      tags: personalForm.value.tags.split(/[,，\s]+/).filter(Boolean),
    })
    ElMessage.success('已加入我的词库')
    personalForm.value = { zh: '', en: '', group_name: '我的词库', tags: '' }
    await refreshPersonal()
  } catch (e) { ElMessage.error('保存失败：' + (e.message || e)) }
}
async function removePersonal(pid) {
  try {
    await creativeLexPersonalRemove({ pid })
    ElMessage.success('已移除')
    await refreshPersonal()
  } catch (e) { ElMessage.error('移除失败：' + (e.message || e)) }
}

const addPersonalToCompose = (it) => {
  if (!it || !it.zh) return
  const key = 'PERSONAL|' + it.pid
  if (craft.selected.find((x) => x.key === key)) {
    ElMessage.info('已在组合台中')
    return
  }
  craft.selected.push({
    key,
    zh: it.zh,
    en: it.en || '',
    hot: false,
    neg: false,
    group: it.group_name || '我的',
    sub: '个人词库',
  })
  ElMessage.success('已加入组合台：' + it.zh)
  creativeWordStat({ zh: it.zh, en: it.en, group_name: it.group_name, kind: 'add' }).catch(() => {})
}

const favWords = ref([])
const mlTab = ref('mine')
async function refreshFavWords() {
  try {
    const r = await creativeLexFavorites()
    favWords.value = r.items || []
  } catch {}
}
async function toggleFavWord(it) {
  try {
    const r = await creativeLexFavoriteToggle({ zh: it.zh, en: it.en || '', group_name: it.group || '' })
    ElMessage.success(r.favored ? '已收藏：' + it.zh : '已取消收藏')
    await refreshFavWords()
  } catch (e) { ElMessage.error('收藏失败：' + (e.message || e)) }
}
const isFavWord = (zh) => favWords.value.some((w) => w.zh === zh)

// recallDialog 已废（2026-09-10 迁入 tab）；保留 recallInput / submittingRecall / submitManualRecall 供 tab 面板调用
const recallInput = ref('')
const submittingRecall = ref(false)
async function submitManualRecall() {
  if (!recallInput.value.trim()) { ElMessage.warning('请输入词条'); return }
  submittingRecall.value = true
  try {
    const lines = recallInput.value.split(/[\n\r]+/).map((s) => s.trim()).filter(Boolean)
    const items = lines.map((zh) => ({ zh }))
    await creativeLexRecall({ items })
    ElMessage.success('已提交 ' + items.length + ' 条入审核队列')
    recallInput.value = ''
    pendingCount.value = await creativeLexPendingCount().catch(() => pendingCount.value)
  } catch (e) { ElMessage.error('提交失败：' + (e.message || e))
  } finally { submittingRecall.value = false }
}

// ============================================================
// 启动初始化（按需懒加载）
// ============================================================
onMounted(() => {
  refreshPendingCount()
  refreshWordStats().catch(() => {})
  refreshFavWords().catch(() => {})
  refreshPersonal().catch(() => {})
})

</script>

<template>
  <div class="craft-page page">
    <!-- 顶部标题栏已删除（用户 2026-09-10）：5 个工具按钮全部归属到下方 tab，不另设臃肿头部 -->
    <div class="tabs">
      <div class="tab" :class="{ active: craft.activeTab === 'workbench' }" @click="craft.activeTab = 'workbench'">
        <SpaceIcon name="rocket" /> 创作工作台
      </div>
      <div class="tab" :class="{ active: craft.activeTab === 'browse' }" @click="craft.activeTab = 'browse'">
        <SpaceIcon name="book" /> 词典浏览
      </div>
      <div class="tab tab-compose" :class="{ active: craft.activeTab === 'compose' }" @click="craft.activeTab = 'compose'">
        <SpaceIcon name="layers" /> 组合台（{{ craft.selected.length }}）
      </div>
      <div class="tab" :class="{ active: craft.activeTab === 'inspire' }" @click="craft.activeTab = 'inspire'">
        <SpaceIcon name="bulb" /> 灵感卡
      </div>
      <div class="tab review" :class="{ active: craft.activeTab === 'review' }" @click="craft.activeTab = 'review'; refreshPending()">
        <SpaceIcon name="shield" /> 审核中心 <span v-if="pendingCount" class="dot-red">{{ pendingCount }}</span>
      </div>
      <div class="tab" :class="{ active: craft.activeTab === 'mylib' }" @click="craft.activeTab = 'mylib'; refreshPersonal()">
        <SpaceIcon name="database" /> 我的词库
      </div>
      <div class="tab" :class="{ active: craft.activeTab === 'collection' }" @click="craft.activeTab = 'collection'">
        <SpaceIcon name="bookmark" /> 灵感收藏
      </div>
      <div class="tab" :class="{ active: craft.activeTab === 'favorites' }" @click="craft.activeTab = 'favorites'">
        <SpaceIcon name="star" /> 我的收藏<span v-if="ins.favorites.length" class="dot-num">{{ ins.favorites.length }}</span>
      </div>
      <div class="tab" :class="{ active: craft.activeTab === 'recipes' }" @click="craft.activeTab = 'recipes'">
        <SpaceIcon name="clipboard" /> 我的配方<span v-if="ins.recipes.length" class="dot-num">{{ ins.recipes.length }}</span>
      </div>
      <div class="tab" :class="{ active: craft.activeTab === 'history' }" @click="craft.activeTab = 'history'; loadHistory()">
        <SpaceIcon name="clock" /> 生成历史<span v-if="histTotal" class="dot-num">{{ histTotal }}</span>
      </div>
      <div class="tab" :class="{ active: craft.activeTab === 'recall' }" @click="craft.activeTab = 'recall'">
        <SpaceIcon name="download" /> 反推入库
      </div>
      <div class="tab" :class="{ active: craft.activeTab === 'story' }" @click="craft.activeTab = 'story'">
        <SpaceIcon name="image" /> 从图到故事
      </div>
    </div>

    <!-- ============= Tab 0：创作工作台（2026-10-18 迁移：自研 Workbench → WorkBuddy 官方前端 iframe） ============= -->
    <div v-show="craft.activeTab === 'workbench'" class="workbench-pane">
      <workbench-frame />
    </div>

    <!-- ============= Tab 6：灵感收藏 / 我的配方（M4-1 联动闭环） ============= -->
    <!-- 用 v-if 而非 v-show：切到该 Tab 时重新挂载 → onMounted 重新拉取，
         保证「收藏后切 Tab 即刻可见」（手册 M4-1），无需刷新整页 -->
    <div v-if="craft.activeTab === 'collection'" class="collection-pane">
      <CollectionPage />
    </div>

    <!-- ============= Tab 8：⭐ 我的收藏（原顶部按钮「⭐ 我的收藏」迁入） ============= -->
    <div v-show="craft.activeTab === 'favorites'" class="favorites-pane">
      <div class="pane-inner">
        <div class="pane-head">
          <span class="pane-title"><SpaceIcon name="star" /> 我的收藏</span>
          <span class="muted">{{ ins.favorites.length }} 条</span>
        </div>
        <div v-if="ins.favorites.length" class="fav-list">
          <div v-for="f in ins.favorites" :key="f.key" class="fav-item">
            <span class="ftype" :class="f.type">{{ { visual: '画面', story: '剧情', mood: '情绪' }[f.type] || f.type }}</span>
            <div class="fav-body">
              <div class="fav-title">{{ f.card.title }}</div>
              <div class="fav-sub">{{ f.card.zh_desc || f.card.character || f.card.atmosphere || '' }}</div>
              <div v-if="(f.source || []).length" class="fav-src">来源词条：{{ f.source.join('、') }}</div>
            </div>
            <button class="btn del sm" @click="toggleFav(f.type, f.card)">移除</button>
          </div>
        </div>
        <div v-else class="empty" style="padding:30px">还没有收藏，在灵感卡右上角点 ☆ 即可收藏</div>
      </div>
    </div>

    <!-- ============= Tab 9：📋 我的配方（原顶部按钮「📋 我的配方」迁入；含保存表单） ============= -->
    <div v-show="craft.activeTab === 'recipes'" class="recipes-pane">
      <div class="pane-inner">
        <div class="pane-head">
          <span class="pane-title"><SpaceIcon name="clipboard" /> 我的配方</span>
          <span class="muted">{{ ins.recipes.length }} 条 · 组合台 {{ craft.selected.length }} 个词条</span>
        </div>
        <div class="recipe-save">
          <el-input v-model="recipeName" placeholder="配方名称（留空自动命名）" style="flex:1" />
          <button class="btn pink sm" :disabled="!craft.selected.length" @click="confirmSaveRecipe">保存当前组合</button>
        </div>
        <div v-if="!craft.selected.length" class="muted" style="margin:6px 0 14px;font-size:12px">组合台为空，先去「词典浏览」选词条</div>
        <el-divider content-position="left">已存配方（{{ ins.recipes.length }}）</el-divider>
        <div v-if="ins.recipes.length" class="recipe-list">
          <div v-for="r in ins.recipes" :key="r.id" class="recipe-item">
            <div class="recipe-body">
              <div class="recipe-name">{{ r.name }}</div>
              <div class="recipe-items">{{ (r.items || []).map(x => x.zh).join('、') }}</div>
            </div>
            <button class="btn ghost sm" @click="loadRecipe(r)">载入</button>
            <button class="btn del sm" @click="removeRecipe(r.id)">删除</button>
          </div>
        </div>
        <div v-else class="empty" style="padding:24px">还没有配方，选好词条后存一个</div>
      </div>
    </div>

    <!-- ============= Tab 10：🕘 生成历史（原顶部按钮「🕘 生成历史」迁入） ============= -->
    <div v-show="craft.activeTab === 'history'" class="history-pane">
      <div class="pane-inner">
        <div class="pane-head">
          <span class="pane-title"><SpaceIcon name="clock" /> 生成历史</span>
          <span class="muted">共 {{ histTotal }} 条</span>
        </div>
        <div class="hist-filter">
          <span class="hf" :class="{ on: histKind === '' }" @click="switchHistKind('')">全部</span>
          <span class="hf" :class="{ on: histKind === 'inspire' }" @click="switchHistKind('inspire')">灵感触发</span>
          <span class="hf" :class="{ on: histKind === 'inspire_image' }" @click="switchHistKind('inspire_image')">看图灵感</span>
          <span class="hf" :class="{ on: histKind === 'img2story' }" @click="switchHistKind('img2story')">图生故事</span>
          <span class="hf" :class="{ on: histKind === 'polish' }" @click="switchHistKind('polish')">AI 润色</span>
        </div>
        <div v-if="histLoading" class="empty" style="padding:24px">加载中…</div>
        <div v-else-if="histItems.length" class="hist-list">
          <div v-for="it in histItems" :key="it.gen_id" class="hist-item">
            <div class="hist-main">
              <div class="hist-top">
                <span class="hist-kind">{{ HIST_KIND_LABEL[it.kind] || it.kind }}</span>
                <span class="hist-title">{{ it.title || '(无标题)' }}</span>
                <span class="hist-time">{{ histTime(it.created_at) }}</span>
              </div>
              <div class="hist-preview">{{ histPreview(it) }}</div>
              <div class="hist-meta muted">模型 {{ it.model || '—' }}<template v-if="(it.input || {}).theme"> · 主题「{{ it.input.theme }}」</template></div>
            </div>
            <div class="hist-actions">
              <button class="btn blue sm" @click="reuseHistory(it)">
                {{ it.kind === 'polish' ? '<SpaceIcon name="copy" /> 复制' : '<SpaceIcon name="download" /> 载入' }}
              </button>
              <button class="btn del sm" @click="removeHistory(it)">删除</button>
            </div>
          </div>
        </div>
        <div v-else class="empty" style="padding:24px">还没有生成历史，去「灵感卡」触发一次即自动存档</div>
      </div>
    </div>

    <!-- ============= Tab 11：⬇ 反推入库（原顶部按钮「⬇ 反推入库」迁入） ============= -->
    <div v-show="craft.activeTab === 'recall'" class="recall-pane">
      <div class="pane-inner">
        <div class="pane-head">
          <span class="pane-title"><SpaceIcon name="download" /> 反推 / 润色产新词入库</span>
        </div>
        <div class="recall-body">
          <p class="muted">图反推、润色新产出的词条，逐行粘贴进来，提交后进入审核待办队列，人工过一道再进正式词库。</p>
          <el-input v-model="recallInput" type="textarea" :rows="8" placeholder="一行一个词条，例如：&#10;胶片颗粒&#10;柔光质感&#10;赛博霓虹" />
          <div style="margin-top:12px;display:flex;gap:10px;justify-content:flex-end">
            <button class="btn pink sm" :disabled="submittingRecall" @click="submitManualRecall">
              {{ submittingRecall ? '提交中…' : '提交进审核队列' }}
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- ============= Tab 12：📷 从图到故事（原顶部按钮「📷 从图到故事」迁入） ============= -->
    <div v-show="craft.activeTab === 'story'" class="story-pane">
      <div class="pane-inner">
        <div class="pane-head">
          <span class="pane-title"><SpaceIcon name="image" /> 从图到故事（灵感看图）</span>
        </div>
        <div class="s2s-body">
          <div class="s2s-upload">
            <input ref="storyInput" type="file" accept="image/*" hidden @change="onPickStoryImage" />
            <button class="btn ghost sm" @click="$refs.storyInput.click()">📂 选择一张图</button>
            <div v-if="storyPreview" class="s2s-prev" :style="{ backgroundImage: 'url(' + storyPreview + ')' }"></div>
            <div v-if="storyPreview && !storyResult" style="margin-top:10px">
              <button class="btn pink sm" :disabled="storyBusy" @click="runImg2Story">
                {{ storyBusy ? '看图讲故事中…' : '<SpaceIcon name="rocket" /> 看图讲故事' }}
              </button>
            </div>
          </div>
          <div v-if="storyResult" class="s2s-result">
            <div class="s2s-block">
              <div class="s2s-h"><SpaceIcon name="user" /> 人物小传</div>
              <div class="s2s-txt">{{ storyResult.character_brief }}</div>
            </div>
            <div class="s2s-block">
              <div class="s2s-h"><SpaceIcon name="film" /> 场景设定</div>
              <div class="s2s-txt">{{ storyResult.scene_setup }}</div>
            </div>
            <div class="s2s-block">
              <div class="s2s-h"><SpaceIcon name="sparkles" /> 剧情钩子</div>
              <ul class="s2s-list">
                <li v-for="(h, i) in (storyResult.plot_hook || [])" :key="i">{{ h }}</li>
              </ul>
            </div>
            <div class="s2s-block">
              <div class="s2s-h"><SpaceIcon name="film" /> 分镜灵感</div>
              <div v-for="(s, i) in (storyResult.shot_inspiration || [])" :key="i" class="shot-item">
                <b>{{ s.beat }}</b> · {{ s.shot }} · {{ s.camera }}：{{ s.action }}
              </div>
            </div>
            <div v-if="storyResult.summary" class="s2s-summary">{{ storyResult.summary }}</div>
            <button class="btn green sm" style="margin-top:10px" @click="recallStoryAsCandidates"><SpaceIcon name="download" /> 把钩子收进审核队列</button>
          </div>
        </div>
      </div>
    </div>

    <!-- ============= Tab 1：词典浏览（2026-09-05 重构：宇宙视图 + 2D 回退） ============= -->
    <div v-show="craft.activeTab === 'browse'" class="browse-pane">
      <!-- 工具栏（两视图共用）：视图切换 + 搜索 -->
      <div class="browse-toolbar">
        <div class="view-toggle">
          <span :class="{ on: craft.view === 'galaxy' }" @click="craft.view = 'galaxy'"><SpaceIcon name="galaxy" /> 宇宙</span>
          <span :class="{ on: craft.view === 'list' }" @click="craft.view = 'list'"><SpaceIcon name="list" /> 列表</span>
        </div>
        <el-input
          v-model="craft.search"
          placeholder="搜索词条（中/英）"
          clearable
          style="width:280px"
        />
        <span class="muted browse-meta">
          <template v-if="craft.view === 'galaxy' && craft.search">匹配 {{ galaxyGroups.length }} 颗星球 · {{ galaxyGroups.reduce((a, g) => a + g.count, 0) }} 词</template>
          <template v-else-if="craft.view === 'galaxy'">{{ galaxyGroups.length }} 颗星球 · {{ galaxyGroups.reduce((a, g) => a + g.count, 0) }} 词</template>
          <template v-else-if="craft.search">{{ currentItems.length }} 个匹配</template>
          <template v-else>{{ currentItems.length }} 词 · 分类 {{ craft.activeGroup }} · {{ craft.activeSub }}</template>
        </span>
      </div>

      <!-- 3D 宇宙视图 -->
      <div v-show="craft.view === 'galaxy'" class="galaxy-wrap">
        <DictionaryGalaxy3D
          :groups="galaxyGroups"
          :selected-set="selectedSet"
          :score-map="scoreMap"
          :initial-recent="recentTop3"
          :search-query="craft.search"
          @add="onGalaxyAdd"
          @focus="onGalaxyFocus"
          @webgl-fail="onGalaxyFail"
        />
      </div>

      <!-- 2D 列表视图（回退 / 低性能 / 偏好） -->
      <div v-show="craft.view === 'list'" class="browse-2d">
        <aside class="cat-tree-pane">
          <div class="cat-section">
            <div class="cat-title">一级分类</div>
            <div
              v-for="g in groupList" :key="g"
              class="cat-node" :class="{ active: craft.activeGroup === g }"
              @click="craft.activeGroup = g; craft.activeSub = '全部'"
            >{{ g }}</div>
          </div>
          <div v-if="subList.length > 1" class="cat-section">
            <div class="cat-title">子分类</div>
            <div
              v-for="s in subList" :key="s"
              class="cat-node sub" :class="{ active: craft.activeSub === s }"
              @click="craft.activeSub = s"
            >{{ s }}</div>
          </div>
        </aside>

        <section class="words-pane">
          <div v-if="currentItems.length" class="word-grid">
            <div
              v-for="it in currentItems" :key="it.key"
              class="word-card" :class="{ selected: selectedSet.has(it.key), neg: it.neg }"
            >
              <div class="word-main">
                <div class="word-zh">{{ it.zh }}</div>
                <div class="word-en">{{ it.en }}</div>
              </div>
              <div class="word-tags">
                <span v-if="it.hot" class="wtag hot">高频</span>
                <span v-if="it.neg" class="wtag neg">负面</span>
              </div>
              <button
                class="word-add"
                :class="{ added: selectedSet.has(it.key) }"
                @click="addToComposeWithStat(it, $event.currentTarget.getBoundingClientRect())"
              >
                {{ selectedSet.has(it.key) ? '✓ 已加入' : '＋ 加入组合台' }}
                <span v-if="scoreMap[it.zh]" class="score-badge" :title="'使用热度：' + scoreMap[it.zh]">🔥{{ scoreMap[it.zh] }}</span>
              </button>
            </div>
          </div>
          <div v-else class="empty">
            <div style="font-size:42px;margin-bottom:8px">🔍</div>
            <div>{{ craft.search ? '没搜到匹配的词条，换个关键词试试' : '该分类下暂无词条' }}</div>
          </div>
        </section>
      </div>
    </div>

    <!-- ============= Tab 2：组合台 ============= -->
    <div v-show="craft.activeTab === 'compose'" class="compose-pane">
      <div class="chips-bar">
        <div class="chips-title">
          <span style="font-weight:700">已选词条（{{ craft.selected.length }}）</span>
          <span class="muted" style="font-size:12px;margin-left:8px">
            {{ positiveCount }} 个正面 · {{ negativeCount }} 个负面 · 可拖拽排序
          </span>
        </div>
        <button class="btn ghost sm" :disabled="!craft.selected.length" @click="clearCompose">清空</button>
      </div>

      <div v-if="craft.selected.length" class="chips">
        <div
          v-for="(it, idx) in craft.selected" :key="it.key"
          class="chip" :class="{ neg: it.neg, dragging: dragIdx === idx }"
          draggable="true"
          @dragstart="onDragStart(idx, $event)"
          @dragover="onDragOver"
          @drop="onDrop(idx)"
          @dragend="onDragEnd"
        >
          <span class="chip-idx">{{ idx + 1 }}</span>
          <span class="chip-text">{{ it.neg ? '🚫 ' : '' }}{{ it.zh }}</span>
          <span class="chip-en">{{ it.en }}</span>
          <span class="chip-del" @click="removeFromCompose(it.key)">×</span>
        </div>
      </div>
      <div v-else class="empty">
        <div style="font-size:42px;margin-bottom:8px"><SpaceIcon name="image" /></div>
        <div>还没选词条，到「词典浏览」点点点～</div>
      </div>

      <el-divider content-position="left">生成的双语提示词</el-divider>

      <div class="prompt-block" :class="{ polished: !!ins.polished }">
        <div class="prompt-head">
          <div>
            <span style="font-weight:700">英文提示词</span>
            <span v-if="ins.polished" class="pb-badge ai"><SpaceIcon name="sparkles" /> AI 润色版</span>
            <span class="muted" style="margin-left:8px">
              给模型（{{ ins.polished ? '整段' : positiveCount + ' 词' }} · {{ enPrompt.length }} 字符）
            </span>
          </div>
          <div style="display:flex;gap:8px">
            <button v-if="ins.polished" class="btn del sm" @click="cancelPolish">取消润色</button>
            <button class="btn ghost sm" :disabled="!enPrompt" @click="copy(enPrompt, '英文提示词')"><SpaceIcon name="copy" /> 复制</button>
          </div>
        </div>
        <div class="prompt-text">{{ enPrompt || '— 暂无 —' }}</div>
        <div v-if="ins.polished" class="polish-note">
          <div v-if="ins.polished.zh_prompt"><b>画面说明：</b>{{ ins.polished.zh_prompt }}</div>
          <div v-if="ins.polished.note"><b>润色说明：</b>{{ ins.polished.note }}</div>
          <div v-if="(ins.polished.added || []).length"><b>补充修饰：</b>{{ ins.polished.added.join('、') }}</div>
        </div>
      </div>

      <div v-if="zhPrompt" class="prompt-block">
        <div class="prompt-head">
          <div>
            <span style="font-weight:700">中文提示词</span>
            <span class="muted" style="margin-left:8px">给人看（{{ zhPrompt.length }} 字符）</span>
          </div>
          <button class="btn ghost sm" @click="copy(zhPrompt, '中文提示词')"><SpaceIcon name="copy" /> 复制</button>
        </div>
        <div class="prompt-text">{{ zhPrompt }}</div>
      </div>

      <div v-if="negPrompt" class="prompt-block neg-block">
        <div class="prompt-head">
          <div>
            <span style="font-weight:700;color:var(--pink)">负面提示词</span>
            <span class="muted" style="margin-left:8px">出图时一起发给模型（{{ negativeCount }} 词）</span>
          </div>
          <button class="btn ghost sm" @click="copy(negPrompt, '负面提示词')"><SpaceIcon name="copy" /> 复制</button>
        </div>
        <div class="prompt-text neg-text">{{ negPrompt }}</div>
      </div>

      <div class="compose-actions">
        <button class="btn sm" :disabled="!craft.selected.length || polishing" @click="polishPrompt">
          {{ polishing ? '润色中…' : '<SpaceIcon name="sparkles" /> AI 润色' }}
        </button>
        <button class="btn blue sm" :disabled="!enPrompt || generating" @click="tryGenerateWithCheck">
          {{ generating ? '提交中…' : '🧪 出图试效果' }}
        </button>
        <button class="btn pink sm" :disabled="!craft.selected.length" @click="inspire">💡 灵感触发</button>
      </div>
    </div>

    <!-- ============= Tab 3：灵感卡（在线 DeepSeek「灵感企划官」）============= -->
    <div v-show="craft.activeTab === 'inspire'" class="inspire-pane">
      <!-- 触发区 -->
      <div class="inspire-bar">
        <div class="mode-pill">
          <span class="mp" :class="{ on: ins.mode === 'word_combo' }" @click="ins.mode = 'word_combo'">词条组合</span>
          <span class="mp" :class="{ on: ins.mode === 'theme' }" @click="ins.mode = 'theme'">一句话主题</span>
          <span class="mp" :class="{ on: ins.mode === 'image' }" @click="ins.mode = 'image'">📷 看图触发</span>
        </div>
        <el-input
          v-if="ins.mode === 'theme'"
          v-model="ins.theme"
          type="textarea" :rows="2"
          placeholder="例如：一个在雨夜重逢的初恋，十年后身份悬殊"
          style="flex:1;max-width:520px"
        />
        <div v-else-if="ins.mode === 'image'" class="img-trigger">
          <input ref="imageInput" type="file" accept="image/*" hidden @change="onPickInspireImage" />
          <button class="btn ghost sm" @click="$refs.imageInput.click()">📂 选择参考图</button>
          <span v-if="imagePreview" class="img-thumb" :style="{ backgroundImage: 'url(' + imagePreview + ')' }"></span>
          <button v-if="imagePreview" class="btn del sm" @click="clearInspireImage">清除</button>
          <span class="muted" v-if="!imagePreview">上传一张参考图，模型看着图联想画面 / 剧情 / 情绪（temperature 0.8）</span>
          <button v-if="imagePreview" class="btn pink sm" :disabled="inspiringByImage" @click="inspireFromImage">
            {{ inspiringByImage ? '看图联想中…' : '💡 看图触发' }}
          </button>
        </div>
        <div v-else class="src-hint muted">
          来源：组合台 {{ craft.selected.length }} 个词条
        </div>
        <button class="btn pink" :disabled="inspiring" @click="inspire">
          {{ inspiring ? '灵感生成中…' : '💡 灵感触发' }}
        </button>
      </div>

      <!-- 生成中 -->
      <div v-if="inspiring" class="inspire-loading">
        <div class="spinner" />
        <div class="muted">灵感企划官正在构思画面 / 剧情 / 情绪…（推理模型，约 20-60 秒）</div>
      </div>

      <!-- 结果 -->
      <template v-else-if="ins.result">
        <div v-if="(ins.result.caution || []).length" class="caution-box">
          <b>⚠ 导演提示</b>
          <div v-for="(c, i) in ins.result.caution" :key="i" class="caution-item">{{ c }}</div>
        </div>

        <div class="card-cols">
          <!-- 画面卡 -->
          <div class="card-col">
            <div class="col-head visual"><SpaceIcon name="film" /> 画面卡 <span class="cnt">{{ (ins.result.cards.visual || []).length }}</span></div>
            <div v-for="(c, i) in (ins.result.cards.visual || [])" :key="'v' + i" class="icard">
              <div class="icard-head">
                <span class="icard-title">{{ c.title }}</span>
                <span class="fav" :class="{ on: isFav('visual', c) }" @click="toggleFavWithEval('visual', c)">
                  {{ isFav('visual', c) ? '★' : '☆' }}
                </span>
              </div>
              <div class="icard-desc">{{ c.zh_desc }}</div>
              <div class="icard-en">{{ c.en_prompt }}</div>
              <div class="icard-foot">
                <span class="down">{{ c.downstream }}</span>
                <button class="btn ghost sm" @click="copy(c.en_prompt, '画面卡提示词')"><SpaceIcon name="copy" /> 复制</button>
                <button class="btn blue sm" @click="applyVisualToCompose(c)">＋ 加组合台</button>
              </div>
            </div>
            <div v-if="!(ins.result.cards.visual || []).length" class="col-empty">本轮无画面卡</div>
          </div>

          <!-- 剧情卡 -->
          <div class="card-col">
            <div class="col-head story"><SpaceIcon name="book" /> 剧情卡 <span class="cnt">{{ (ins.result.cards.story || []).length }}</span></div>
            <div v-for="(c, i) in (ins.result.cards.story || [])" :key="'s' + i" class="icard">
              <div class="icard-head">
                <span class="icard-title">{{ c.title }}</span>
                <span class="fav" :class="{ on: isFav('story', c) }" @click="toggleFavWithEval('story', c)">
                  {{ isFav('story', c) ? '★' : '☆' }}
                </span>
              </div>
              <div class="icard-line"><b>人物</b>{{ c.character }}</div>
              <div class="icard-line"><b>冲突</b>{{ c.conflict }}</div>
              <div class="icard-line hook"><b>钩子</b>{{ c.hook }}</div>
              <div class="icard-foot">
                <button class="btn ghost sm"
                  @click="copy('【' + c.title + '】\n人物：' + c.character + '\n冲突：' + c.conflict + '\n钩子：' + c.hook, '剧情卡')">
                  <SpaceIcon name="copy" /> 复制
                </button>
                <button class="btn green sm" :disabled="savingHook" @click="saveStoryAsHook(c)">
                  {{ savingHook ? '存档中…' : '💾 存为钩子' }}
                </button>
              </div>
            </div>
            <div v-if="!(ins.result.cards.story || []).length" class="col-empty">本轮无剧情卡</div>
          </div>

          <!-- 情绪卡 -->
          <div class="card-col">
            <div class="col-head mood">🎭 情绪卡 <span class="cnt">{{ (ins.result.cards.mood || []).length }}</span></div>
            <div v-for="(c, i) in (ins.result.cards.mood || [])" :key="'m' + i" class="icard">
              <div class="icard-head">
                <span class="icard-title">{{ c.title }}</span>
                <span class="fav" :class="{ on: isFav('mood', c) }" @click="toggleFavWithEval('mood', c)">
                  {{ isFav('mood', c) ? '★' : '☆' }}
                </span>
              </div>
              <div class="icard-line"><b>氛围</b>{{ c.atmosphere }}</div>
              <div class="icard-line"><b>风格</b>{{ c.style_guide }}</div>
              <div class="icard-foot">
                <button class="btn ghost sm" @click="copy(c.atmosphere, '情绪基调词')"><SpaceIcon name="copy" /> 复制基调</button>
                <button class="btn purple sm" @click="applyMoodAsStyleAnchor(c)">＋ 加为风格锚</button>
              </div>
            </div>
            <div v-if="!(ins.result.cards.mood || []).length" class="col-empty">本轮无情绪卡</div>
          </div>
        </div>

        <div v-if="(ins.result.suggested_assets || []).length" class="assets-box">
          <b>🧩 建议沉淀为资产</b>
          <div class="asset-chips">
            <span v-for="(a, i) in ins.result.suggested_assets" :key="i" class="achip">{{ a }}</span>
          </div>
          <div style="margin-top:10px">
            <button class="btn green sm" :disabled="submittingSuggestions" @click="submitSuggestionsAsCandidates">
              {{ submittingSuggestions ? '提交中…' : '<SpaceIcon name="download" /> 建议沉淀入审核队列' }}
            </button>
          </div>
        </div>

        <div class="inspire-meta">
          <span class="muted">模型 {{ ins.result.model }} · 来源词条 {{ (ins.result.source_items || []).length }} 个</span>
          <button class="btn ghost sm" @click="openSaveRecipe"><SpaceIcon name="clipboard" /> 存为配方</button>
        </div>
      </template>

      <!-- 空态 -->
      <div v-else class="empty inspire-empty">
        <div style="font-size:64px;margin-bottom:16px">💡</div>
        <div style="font-size:20px;font-weight:800">灵感触发</div>
        <div class="muted" style="margin-top:10px;max-width:520px;line-height:1.7">
          选「词条组合」用组合台的词触发，或切「一句话主题」直接描述。在线 DeepSeek
          （灵感企划官）输出三类卡：画面 / 剧情 / 情绪，每张可收藏、整组可存为配方。
        </div>
        <div style="margin-top:24px;display:flex;gap:10px">
          <button class="btn blue sm" @click="craft.activeTab = 'browse'">先去选词条</button>
          <button class="btn pink sm" @click="craft.activeTab = 'compose'" :disabled="!craft.selected.length">
            看看组合台 ({{ craft.selected.length }})
          </button>
        </div>
      </div>
    </div>

    <!-- favDialog / recipeDialog / histDialog 已废（2026-09-10 用户要求顶部按钮迁入 tab），内容已迁到上方 3 个 tab 面板 -->

    <!-- ============= Tab 4：审核中心（任务 4·个人词条库审核）============= -->
    <div v-show="craft.activeTab === 'review'" class="review-pane">
      <div class="rp-head">
        <span class="muted">图反推 / 润色产新词 / 灵感回流，先沉淀到审核待办，人工过一道再进正式词条库。</span>
        <button class="btn ghost sm" :disabled="pendingBusy" @click="refreshPending">🔄 刷新</button>
      </div>

      <div v-if="pendingItems.length" class="pending-list">
        <div v-for="it in pendingItems" :key="it.pending_id" class="pending-item">
          <div class="pi-main">
            <div class="pi-zh">{{ it.zh }}</div>
            <div class="pi-en">{{ it.en || '—' }}</div>
            <div class="pi-meta">
              <span class="pi-src">{{ it.source || 'manual' }}</span>
              <span v-if="it.group_name" class="pi-group">{{ it.group_name }}</span>
              <span v-if="it.similar_word" class="pi-sim">近义「{{ it.similar_word }}」</span>
            </div>
          </div>
          <div class="pi-actions">
            <button class="btn green sm" @click="reviewOne(it, 'approve')">✓ 通过</button>
            <button class="btn purple sm" @click="openEditPending(it)">✎ 修改</button>
            <button class="btn ghost sm" @click="reviewOne(it, 'personal')">仅入我的词库</button>
            <button class="btn del sm" @click="reviewOne(it, 'reject')">✕ 驳回</button>
          </div>
        </div>
      </div>
      <div v-else class="empty">
        <div style="font-size:42px;margin-bottom:8px">✅</div>
        <div>审核队列已清空，新词条会在这里出现</div>
      </div>
    </div>

    <!-- ============= Tab 5：我的词库（任务 7）============= -->
    <div v-show="craft.activeTab === 'mylib'" class="mylib-pane">
      <div class="ml-head">
        <span style="font-weight:700">我的词库</span>
        <span class="muted" style="margin-left:8px">{{ personalItems.length }} 条 · 收藏 {{ favWords.length }} 条</span>
      </div>

      <div class="ml-form">
        <el-input v-model="personalForm.zh" placeholder="中文名（必填）" style="width:200px" />
        <el-input v-model="personalForm.en" placeholder="英文提示词" style="width:220px" />
        <el-input v-model="personalForm.group_name" placeholder="分组" style="width:140px" />
        <el-input v-model="personalForm.tags" placeholder="标签（逗号分隔）" style="width:180px" />
        <button class="btn green sm" @click="submitPersonal">＋ 添加</button>
      </div>

      <el-tabs v-model="mlTab" class="ml-tabs">
        <el-tab-pane label="我的词条" name="mine">
          <div v-if="personalItems.length" class="ml-grid">
            <div v-for="it in personalItems" :key="it.pid" class="ml-card">
              <div class="ml-zh">{{ it.zh }}</div>
              <div class="ml-en">{{ it.en || '—' }}</div>
              <div class="ml-meta">
                <span class="ml-group">{{ it.group_name }}</span>
                <span v-if="it.is_pinned" class="ml-pin">📌</span>
              </div>
              <div class="ml-actions">
                <button class="btn ghost sm" @click="addPersonalToCompose(it)">＋ 入组合台</button>
                <button class="btn del sm" @click="removePersonal(it.pid)">删除</button>
              </div>
            </div>
          </div>
          <div v-else class="empty" style="padding:24px">词库空空，添加几条常用词吧</div>
        </el-tab-pane>
        <el-tab-pane label="收藏词条" name="fav">
          <div v-if="favWords.length" class="ml-grid">
            <div v-for="w in favWords" :key="w.fav_id" class="ml-card">
              <div class="ml-zh">{{ w.zh }}</div>
              <div class="ml-en">{{ w.en || '—' }}</div>
              <div class="ml-meta"><span class="ml-group">{{ w.group_name || '收藏' }}</span></div>
              <div class="ml-actions">
                <button class="btn del sm" @click="toggleFavWord(w)">取消收藏</button>
              </div>
            </div>
          </div>
          <div v-else class="empty" style="padding:24px">还没有收藏的词条</div>
        </el-tab-pane>
      </el-tabs>
    </div>

    <!-- storyDialog / recallDialog 已废（2026-09-10 用户要求顶部按钮迁入 tab），内容已迁到上方 2 个 tab 面板 -->

    <!-- 编辑待审词条（任务 4·修改通过） -->
    <el-dialog v-model="editDialogVisible" title="✎ 修改并入库" width="520px" align-center>
      <div v-if="editingPending" class="edit-body">
        <div class="edit-row">
          <label>中文名</label>
          <el-input v-model="editingPending.zh" />
        </div>
        <div class="edit-row">
          <label>英文提示词</label>
          <el-input v-model="editingPending.en" type="textarea" :rows="2" />
        </div>
        <div class="edit-row">
          <label>分组</label>
          <el-input v-model="editingPending.group_name" />
        </div>
        <div style="margin-top:12px;display:flex;gap:10px;justify-content:flex-end">
          <button class="btn ghost sm" @click="editingPending = null">取消</button>
          <button class="btn green sm" @click="saveEditPending">修改并入库</button>
        </div>
      </div>
    </el-dialog>

    <!-- 连击提示浮层 -->
    <Transition name="combo-pop">
      <div v-if="comboVisible && comboCount > 1" class="combo-badge" :class="{ gold: comboCount >= 8, purple: comboCount >= 5 && comboCount < 8 }">
        🔥 Combo ×{{ comboCount }}
      </div>
    </Transition>
  </div>
</template>

<style scoped>
/* ===== 页面整体 ===== */
.craft-page {
  display: flex; flex-direction: column; height: 100%;
  /* 局部调色板（深色默认）：浅色经 html.light .craft-page 重映射 */
  --c-surface: #13131a;
  --c-raised: #1a1a22;
  --c-hover: #22222c;
  --c-border: #262630;
  --c-border-strong: #3a3a48;
  --c-muted: #8a8a99;
  --c-soft: rgba(255,255,255,.05);
  --c-soft-2: rgba(255,255,255,.02);
}

/* ===== 顶部标题栏已废（2026-09-10）：.craft-head / .head-tools 样式随之移除 ===== */

/* ===== Tab 内容面板通用（2026-09-10 5 个迁入 tab 共用）===== */
.favorites-pane, .recipes-pane, .history-pane, .recall-pane, .story-pane {
  flex: 1; min-height: 0; padding: 0 18px 18px; overflow: auto;
}
.pane-inner {
  max-width: 860px; margin: 0 auto;
  background: var(--c-raised);
  border: 1px solid var(--c-border);
  border-radius: 10px;
  padding: 18px 20px;
}
.pane-head {
  display: flex; align-items: baseline; justify-content: space-between;
  margin-bottom: 14px; padding-bottom: 10px; border-bottom: 1px solid var(--c-border);
}
.pane-title { font-size: 16px; font-weight: 700; color: var(--txt); }
.pane-head .muted { font-size: 12px; }

/* 配方 tab 内的保存行（复用原 .recipe-save 样式）*/
.recipe-save {
  display: flex; gap: 8px; align-items: center;
  background: var(--c-soft); border-radius: 8px; padding: 10px; margin-bottom: 4px;
}

/* 生成历史 tab 内的筛选条（复用原 .hist-filter 样式）*/
.hist-filter {
  display: flex; gap: 6px; align-items: center;
  background: var(--c-soft); border-radius: 8px; padding: 8px; margin-bottom: 12px;
}
.hist-filter .hf {
  padding: 4px 12px; border-radius: 999px; cursor: pointer; font-size: 12px;
  color: var(--c-muted); background: transparent;
}
.hist-filter .hf:hover { background: var(--c-hover); color: var(--txt); }
.hist-filter .hf.on { background: var(--c-soft-2); color: var(--txt); border: 1px solid var(--c-border-strong); }

/* ===== Tabs ===== */
.tabs {
  display: flex; gap: 4px;
  background: var(--c-raised);
  padding: 4px;
  border-radius: 12px;
  border: 1px solid var(--c-border);
  width: fit-content; max-width: calc(100vw - 36px);
  margin: 14px 18px 16px;
  flex-wrap: wrap;  /* 2026-09-10：12 个 tab 允许换行，避免单行过宽 */
}
.tab {
  padding: 7px 16px;
  border-radius: 999px;
  cursor: pointer;
  font-size: 13px;
  color: var(--c-muted);
  transition: all .15s;
  user-select: none;
}
.tab:hover:not(.active) { color: var(--txt); background: var(--c-soft); }
.tab.active {
  background: linear-gradient(135deg, #8a5cff, #6a82ff);
  color: #fff;
  font-weight: 600;
  box-shadow: 0 4px 12px rgba(138, 92, 255, 0.22);
}

/* ===== Tab 1: 词典浏览（2026-09-05 重构：工具栏 + 宇宙/列表双视图）===== */
.browse-pane {
  display: flex;
  flex-direction: column;
  gap: 12px;
  flex: 1;
  min-height: 0;
}

/* ===== Tab 0: 创作工作台（2026-10-18：承载 WorkBuddy 官方前端 iframe，全出血铺满）===== */
.workbench-pane {
  flex: 1;
  min-height: 0;
  display: flex;
  margin: 0 -24px -24px;   /* 抵消 .page 的 24px 内边距，工作台贴边铺满 */
  overflow: hidden;
}
.browse-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.view-toggle {
  display: inline-flex;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 999px;
  padding: 3px;
  gap: 2px;
}
.view-toggle span {
  font-size: 12px;
  padding: 5px 14px;
  border-radius: 999px;
  cursor: pointer;
  color: var(--sub);
  transition: all .18s;
}
.view-toggle span:hover { color: var(--txt); }
.view-toggle span.on {
  background: linear-gradient(135deg, #8a5cff, #6a82ff);
  color: #fff;
  font-weight: 600;
  box-shadow: 0 4px 12px rgba(138, 92, 255, 0.22);
}
.browse-meta { font-size: 12px; margin-left: auto; }
.galaxy-wrap {
  flex: 1;
  min-height: 520px;
  border-radius: 14px;
  overflow: hidden;
  border: 1px solid var(--line);
  box-shadow:
    inset 0  0 0 1px var(--c-soft-2),
    0  8px 32px rgba(124, 92, 255, 0.12);
}
.browse-2d {
  display: flex;
  gap: 14px;
  flex: 1;
  min-height: 0;
}
.cat-tree-pane {
  width: 220px;
  flex: 0 0 220px;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 12px 10px;
  overflow-y: auto;
  max-height: calc(100vh - 220px);
}
.cat-section + .cat-section { margin-top: 12px; padding-top: 12px; border-top: 1px dashed var(--line); }
.cat-title {
  font-size: 11px;
  color: var(--sub);
  letter-spacing: 1px;
  text-transform: uppercase;
  padding: 4px 8px;
  margin-bottom: 6px;
}
.cat-node {
  padding: 7px 10px;
  border-radius: 7px;
  cursor: pointer;
  font-size: 13px;
  color: var(--txt);
  margin-bottom: 2px;
  transition: 0.15s;
  user-select: none;
}
.cat-node:hover { background: var(--card-2); }
.cat-node.active { background: linear-gradient(135deg, #8a5cff, #6a82ff); color: #fff; font-weight: 600; }
.cat-node.sub { font-size: 12px; padding-left: 22px; color: var(--sub); }
.cat-node.sub.active { background: var(--c-raised); color: var(--txt); border-left: 3px solid #8a5cff; padding-left: 19px; }

.words-pane { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.words-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12px;
  gap: 12px;
  flex-wrap: wrap;
}
.words-title { font-size: 16px; font-weight: 700; }

.word-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 10px;
  overflow-y: auto;
  padding-bottom: 12px;
  align-content: start;
}
.word-card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 10px 12px;
  transition: 0.15s;
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-height: 96px;
}
.word-card:hover { border-color: var(--pur); transform: translateY(-1px); box-shadow: 0 6px 16px rgba(0,0,0,.25); }
.word-card.selected { border-color: var(--green); background: rgba(61, 220, 132, 0.08); }
.word-card.neg { border-color: rgba(255, 77, 141, 0.3); }
.word-card.neg.selected { background: rgba(255, 77, 141, 0.06); border-color: var(--pink); }

.word-main { flex: 1; }
.word-zh { font-weight: 700; font-size: 14px; color: var(--txt); }
.word-en { font-size: 11px; color: var(--sub); margin-top: 2px; line-height: 1.4; word-break: break-word; }
.word-tags { display: flex; gap: 4px; min-height: 16px; }
.wtag { font-size: 10px; padding: 1px 6px; border-radius: 4px; font-weight: 700; }
.wtag.hot { background: rgba(255, 176, 32, 0.18); color: var(--warn); }
.wtag.neg { background: rgba(255, 77, 141, 0.18); color: var(--pink); }

.word-add {
  background: var(--card-2);
  border: 1px solid var(--line);
  color: var(--txt);
  padding: 5px 0;
  border-radius: 6px;
  font-size: 12px;
  cursor: pointer;
  transition: 0.15s;
  font-weight: 600;
}
.word-add:hover { border-color: var(--green); color: var(--green); }
.word-add.added { background: var(--green); color: #fff; border-color: var(--green); cursor: default; }

/* ===== Tab 2: 组合台 ===== */
.compose-pane { display: flex; flex-direction: column; gap: 14px; }
.chips-bar { display: flex; justify-content: space-between; align-items: center; }
.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  padding: 14px;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 12px;
  min-height: 80px;
}
.chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: var(--card-2);
  border: 1px solid var(--line);
  padding: 6px 10px 6px 4px;
  border-radius: 18px;
  font-size: 12px;
  cursor: grab;
  user-select: none;
  transition: 0.15s;
}
.chip:hover { border-color: var(--pur); }
.chip.neg { border-color: var(--pink); background: rgba(255, 77, 141, 0.08); }
.chip.dragging { opacity: 0.4; }
.chip:active { cursor: grabbing; }
.chip-idx {
  display: inline-flex;
  width: 22px; height: 22px;
  align-items: center;
  justify-content: center;
  background: var(--pink);
  color: #fff;
  border-radius: 50%;
  font-weight: 700;
  font-size: 11px;
  flex: 0 0 22px;
}
.chip-text { color: var(--txt); font-weight: 600; }
.chip-en { color: var(--sub); font-size: 11px; }
.chip-del {
  color: var(--sub);
  cursor: pointer;
  font-size: 16px;
  padding: 0 4px;
  font-weight: 700;
  border-radius: 50%;
  line-height: 1;
}
.chip-del:hover { color: var(--pink); }

.prompt-block {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 14px 16px;
}
.prompt-block.neg-block { border-color: rgba(255, 77, 141, 0.35); }
.prompt-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
.prompt-text {
  background: var(--bg-2);
  padding: 12px 14px;
  border-radius: 8px;
  font-family: 'Cascadia Code', 'Fira Code', Consolas, monospace;
  font-size: 13px;
  line-height: 1.7;
  word-break: break-word;
  color: var(--txt);
  max-height: 200px;
  overflow-y: auto;
}
.prompt-text.neg-text { color: var(--pink); }

/* 润色态：整段提示词（区别于词条拼接版）*/
.prompt-block.polished { border-color: rgba(138, 92, 255, 0.45); }
.pb-badge {
  font-size: 10px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 5px;
  margin-left: 6px;
}
.pb-badge.ai { background: rgba(138, 92, 255, 0.18); color: var(--pur); }
.polish-note {
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px dashed var(--line);
  font-size: 12px;
  color: var(--sub);
  line-height: 1.7;
}
.polish-note b { color: var(--txt); font-weight: 600; }

.compose-actions { display: flex; gap: 10px; justify-content: flex-end; padding-top: 8px; }

/* ===== Tab 3: 灵感卡 ===== */
.inspire-pane { flex: 1; display: flex; flex-direction: column; gap: 14px; min-height: 0; }
.inspire-empty { padding: 60px 20px; }
.inspire-empty .muted { font-size: 14px; }

/* 触发区 */
.inspire-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 12px 14px;
  flex-wrap: wrap;
}
.mode-pill {
  display: flex;
  gap: 4px;
  background: var(--card-2);
  padding: 3px;
  border-radius: 9px;
  border: 1px solid var(--line);
}
.mode-pill .mp {
  padding: 6px 14px;
  border-radius: 7px;
  font-size: 12px;
  color: var(--sub);
  cursor: pointer;
  transition: 0.15s;
  user-select: none;
}
.mode-pill .mp:hover:not(.on) { color: var(--txt); }
.mode-pill .mp.on { background: var(--grad); color: #fff; font-weight: 700; }
.src-hint { font-size: 13px; }

/* 生成中 */
.inspire-loading {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 16px;
  padding: 60px 20px;
}
.spinner {
  width: 42px;
  height: 42px;
  border: 3px solid var(--card-2);
  border-top-color: var(--pink);
  border-radius: 50%;
  animation: craft-spin 0.9s linear infinite;
}
@keyframes craft-spin { to { transform: rotate(360deg); } }

/* 导演提示（词条冲突 / 风格跳跃风险）*/
.caution-box {
  background: rgba(255, 176, 32, 0.08);
  border: 1px solid rgba(255, 176, 32, 0.35);
  border-radius: 10px;
  padding: 10px 14px;
  font-size: 13px;
}
.caution-box b { color: var(--warn); }
.caution-item { color: var(--sub); margin-top: 4px; line-height: 1.6; }

/* 三列卡片 */
.card-cols {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  align-items: start;
}
@media (max-width: 1100px) { .card-cols { grid-template-columns: 1fr; } }
.card-col {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.col-head {
  font-weight: 700;
  font-size: 13px;
  display: flex;
  align-items: center;
  gap: 6px;
  padding-bottom: 8px;
  border-bottom: 1px dashed var(--line);
}
.col-head.visual { color: var(--blue); }
.col-head.story { color: var(--pur); }
.col-head.mood { color: var(--pink); }
.col-head .cnt {
  background: var(--card-2);
  color: var(--sub);
  border-radius: 8px;
  padding: 1px 7px;
  font-size: 11px;
  font-weight: 600;
}

.icard {
  background: var(--card-2);
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.icard-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; }
.icard-title { font-weight: 700; font-size: 13px; color: var(--txt); }
.fav { cursor: pointer; font-size: 16px; color: var(--sub); line-height: 1; user-select: none; }
.fav:hover { color: var(--warn); }
.fav.on { color: var(--warn); }
.icard-desc { font-size: 12px; color: var(--txt); line-height: 1.7; }
.icard-en {
  font-size: 11px;
  color: var(--sub);
  font-family: 'Cascadia Code', 'Fira Code', Consolas, monospace;
  line-height: 1.6;
  background: var(--bg-2);
  padding: 8px 10px;
  border-radius: 6px;
  word-break: break-word;
  max-height: 150px;
  overflow-y: auto;
}
.icard-line { font-size: 12px; color: var(--txt); line-height: 1.6; }
.icard-line b {
  display: inline-block;
  min-width: 34px;
  color: var(--sub);
  font-weight: 600;
  font-size: 11px;
}
.icard-line.hook { color: var(--warn); }
.icard-foot {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-top: 2px;
}
.icard-foot .down { font-size: 11px; color: var(--sub); flex: 1; line-height: 1.4; }
.col-empty { color: var(--sub); font-size: 12px; text-align: center; padding: 16px 0; }

/* 建议资产 */
.assets-box {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 12px 14px;
  font-size: 13px;
}
.asset-chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.achip {
  background: var(--card-2);
  border: 1px solid var(--line);
  color: var(--sub);
  padding: 4px 10px;
  border-radius: 12px;
  font-size: 12px;
}

.inspire-meta { display: flex; justify-content: space-between; align-items: center; }

/* 收藏 / 配方弹窗 */
.fav-list, .recipe-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: 60vh;
  overflow-y: auto;
}
.fav-item, .recipe-item {
  display: flex;
  align-items: center;
  gap: 10px;
  background: var(--card-2);
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 10px 12px;
}
.ftype {
  flex: 0 0 auto;
  font-size: 11px;
  font-weight: 700;
  padding: 3px 8px;
  border-radius: 6px;
}
.ftype.visual { background: rgba(77, 159, 255, 0.18); color: var(--blue); }
.ftype.story { background: rgba(138, 92, 255, 0.18); color: var(--pur); }
.ftype.mood { background: rgba(255, 77, 141, 0.18); color: var(--pink); }
.fav-body, .recipe-body { flex: 1; min-width: 0; }
.fav-title, .recipe-name { font-weight: 700; font-size: 13px; }
.fav-sub {
  font-size: 12px;
  color: var(--sub);
  margin-top: 3px;
  line-height: 1.5;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.fav-src, .recipe-items { font-size: 11px; color: var(--sub); margin-top: 4px; line-height: 1.5; }
.recipe-save { display: flex; gap: 8px; align-items: center; }

/* 生成历史弹窗 */
.hist-filter { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; flex-wrap: wrap; }
.hf {
  font-size: 12px; padding: 4px 12px; border-radius: 999px; cursor: pointer;
  background: var(--card-2); border: 1px solid var(--line); color: var(--sub);
  transition: all .15s;
}
.hf:hover { color: var(--txt); transform: translateY(-1px); }
.hf.on { background: rgba(255, 77, 141, 0.16); border-color: var(--pink); color: var(--pink); font-weight: 700; }
.hist-list { display: flex; flex-direction: column; gap: 10px; max-height: 60vh; overflow-y: auto; }
.hist-item {
  display: flex; align-items: center; gap: 12px;
  background: var(--card-2); border: 1px solid var(--line);
  border-radius: 10px; padding: 10px 12px;
}
.hist-main { flex: 1; min-width: 0; }
.hist-top { display: flex; align-items: center; gap: 8px; }
.hist-kind {
  flex: 0 0 auto; font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 6px;
  background: rgba(77, 159, 255, 0.18); color: var(--blue);
}
.hist-title {
  font-weight: 700; font-size: 13px;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.hist-time { flex: 0 0 auto; margin-left: auto; font-size: 11px; color: var(--sub); font-variant-numeric: tabular-nums; }
.hist-preview {
  font-size: 12px; color: var(--sub); margin-top: 4px; line-height: 1.5;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}
.hist-meta { font-size: 11px; margin-top: 3px; }
.hist-actions { flex: 0 0 auto; display: flex; gap: 6px; }

/* ===== 空态 ===== */
.empty {
  padding: 60px 20px;
  text-align: center;
  color: var(--sub);
  background: var(--card);
  border: 1px dashed var(--line);
  border-radius: 12px;
  flex: 1;
}

/* 按钮色：purple（风格锚/编辑） */
.btn.purple { background: linear-gradient(90deg, #8a5cff, #b06bff); box-shadow: 0 6px 16px rgba(138,92,255,.3); }

/* 看图触发缩略图 */
.img-trigger { display: flex; align-items: center; gap: 10px; flex: 1; flex-wrap: wrap; }
.img-thumb {
  width: 48px; height: 48px; border-radius: 8px; background-size: cover; background-position: center;
  border: 1px solid var(--line); flex: 0 0 auto;
}

/* Tab 红点 */
.tab.review { position: relative; }
.dot-red {
  background: #ff5f5f; color: #fff; font-size: 11px; font-weight: 700;
  border-radius: 999px; padding: 1px 7px; margin-left: 6px; line-height: 1.5;
}
/* Tab 数字徽标（收藏/配方/历史计数，2026-09-10 新增）*/
.dot-num {
  background: var(--c-soft-2); color: var(--txt); font-size: 11px; font-weight: 600;
  border-radius: 999px; padding: 1px 7px; margin-left: 6px; line-height: 1.5;
  border: 1px solid var(--c-border);
}

/* 词条使用热度徽标 */
.score-badge { font-size: 10px; margin-left: 6px; opacity: .8; }

/* ===== Tab 4：审核中心 ===== */
.review-pane { display: flex; flex-direction: column; gap: 14px; }
.rp-head { display: flex; justify-content: space-between; align-items: center; }
.pending-list { display: flex; flex-direction: column; gap: 10px; }
.pending-item {
  display: flex; justify-content: space-between; align-items: center; gap: 14px;
  background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 12px 16px;
}
.pi-main { min-width: 0; }
.pi-zh { font-weight: 700; font-size: 14px; }
.pi-en { font-size: 12px; color: var(--sub); margin-top: 2px; word-break: break-all; }
.pi-meta { display: flex; gap: 8px; margin-top: 6px; flex-wrap: wrap; }
.pi-src, .pi-group, .pi-sim {
  font-size: 11px; padding: 2px 8px; border-radius: 6px; background: var(--card-2); color: var(--sub);
}
.pi-src { color: var(--blue); }
.pi-sim { color: var(--pur); }
.pi-actions { display: flex; gap: 6px; flex: 0 0 auto; flex-wrap: wrap; }

/* ===== Tab 5：我的词库 ===== */
.mylib-pane { display: flex; flex-direction: column; gap: 14px; }
.ml-head { display: flex; align-items: center; }
.ml-form { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
.ml-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 12px; }
.ml-card {
  background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 12px 14px;
  display: flex; flex-direction: column; gap: 6px;
}
.ml-zh { font-weight: 700; font-size: 14px; }
.ml-en { font-size: 12px; color: var(--sub); word-break: break-all; }
.ml-meta { display: flex; gap: 8px; align-items: center; }
.ml-group { font-size: 11px; padding: 2px 8px; border-radius: 6px; background: var(--card-2); color: var(--sub); }
.ml-pin { font-size: 12px; }
.ml-actions { display: flex; gap: 6px; margin-top: 4px; }

/* ===== 从图到故事弹窗 ===== */
.s2s-body { display: flex; flex-direction: column; gap: 14px; }
.s2s-upload { display: flex; flex-direction: column; gap: 10px; align-items: flex-start; }
.s2s-prev {
  width: 100%; max-height: 240px; border-radius: 10px; background-size: contain; background-repeat: no-repeat;
  background-position: center; background-color: var(--bg-2); border: 1px solid var(--line);
}
.s2s-result { display: flex; flex-direction: column; gap: 12px; }
.s2s-block { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; }
.s2s-h { font-weight: 700; font-size: 13px; margin-bottom: 6px; color: var(--pur); }
.s2s-txt { font-size: 13px; line-height: 1.7; color: var(--txt); white-space: pre-wrap; }
.s2s-list { margin: 0; padding-left: 18px; font-size: 13px; line-height: 1.7; }
.shot-item { font-size: 13px; line-height: 1.6; padding: 4px 0; border-bottom: 1px dashed var(--line); }
.shot-item:last-child { border-bottom: none; }
.s2s-summary { font-size: 13px; color: var(--sub); font-style: italic; }

/* ===== 反推入库 / 编辑弹窗 ===== */
.recall-body p { margin-top: 0; line-height: 1.6; }
.edit-body { display: flex; flex-direction: column; gap: 12px; }
.edit-row { display: flex; align-items: center; gap: 10px; }
.edit-row label { width: 80px; flex: 0 0 80px; font-size: 13px; color: var(--sub); }

/* ===== 浅色主题（html.light）：重映射局部调色板 ===== */
html.light .craft-page {
  --c-surface: #ffffff;
  --c-raised: #f2f3f6;
  --c-hover: #e8eaf0;
  --c-border: #d8dbe2;
  --c-border-strong: #b9bfca;
  --c-muted: #666e7d;
  --c-soft: rgba(0,0,0,.05);
  --c-soft-2: rgba(0,0,0,.02);
}

/* ============================================================
   游戏化动效：飞入词条 / 组合台弹跳 / 连击徽章
   ============================================================ */
:global(.fly-chip) {
  position: fixed;
  z-index: 99999;
  pointer-events: none;
  padding: 5px 12px;
  border-radius: 999px;
  background: linear-gradient(135deg, rgba(138, 92, 255, 0.85), rgba(255, 109, 181, 0.75));
  color: #fff;
  font-size: 12px;
  font-weight: 700;
  white-space: nowrap;
  box-shadow: 0 0 16px rgba(138, 92, 255, 0.6), 0 4px 12px rgba(0, 0, 0, 0.4);
  will-change: left, top, transform, opacity;
}
:global(.fly-chip.blue) {
  background: linear-gradient(135deg, rgba(77, 159, 255, 0.9), rgba(109, 181, 255, 0.8));
  box-shadow: 0 0 20px rgba(77, 159, 255, 0.7), 0 4px 12px rgba(0, 0, 0, 0.4);
}
:global(.fly-chip.purple) {
  background: linear-gradient(135deg, rgba(168, 85, 247, 0.95), rgba(217, 70, 239, 0.85));
  box-shadow: 0 0 24px rgba(168, 85, 247, 0.8), 0 4px 14px rgba(0, 0, 0, 0.45);
}
:global(.fly-chip.gold) {
  background: linear-gradient(135deg, rgba(251, 191, 36, 0.95), rgba(245, 158, 11, 0.9));
  box-shadow: 0 0 28px rgba(251, 191, 36, 0.9), 0 4px 16px rgba(0, 0, 0, 0.5);
  color: #4a2c00;
}

.tab-compose.bounce {
  animation: tabBounce 0.45s cubic-bezier(0.34, 1.56, 0.64, 1);
}
@keyframes tabBounce {
  0% { transform: scale(1); }
  40% { transform: scale(1.18); box-shadow: 0 0 20px rgba(138, 92, 255, 0.6); }
  100% { transform: scale(1); }
}

.combo-badge {
  position: fixed;
  top: 110px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 99998;
  padding: 8px 22px;
  border-radius: 999px;
  background: linear-gradient(135deg, rgba(255, 109, 181, 0.9), rgba(138, 92, 255, 0.85));
  color: #fff;
  font-size: 16px;
  font-weight: 800;
  letter-spacing: 0.5px;
  box-shadow: 0 0 30px rgba(255, 109, 181, 0.6), 0 6px 18px rgba(0, 0, 0, 0.4);
  pointer-events: none;
}
.combo-badge.purple {
  background: linear-gradient(135deg, rgba(168, 85, 247, 0.95), rgba(217, 70, 239, 0.9));
  box-shadow: 0 0 36px rgba(168, 85, 247, 0.8), 0 6px 20px rgba(0, 0, 0, 0.45);
}
.combo-badge.gold {
  background: linear-gradient(135deg, rgba(251, 191, 36, 0.95), rgba(245, 158, 11, 0.9));
  color: #4a2c00;
  box-shadow: 0 0 42px rgba(251, 191, 36, 0.9), 0 6px 22px rgba(0, 0, 0, 0.5);
}
.combo-pop-enter-active, .combo-pop-leave-active { transition: all 0.3s ease; }
.combo-pop-enter-from { opacity: 0; transform: translateX(-50%) translateY(-20px) scale(0.8); }
.combo-pop-leave-to { opacity: 0; transform: translateX(-50%) translateY(-10px) scale(1.05); }

</style>
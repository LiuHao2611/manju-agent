<template>
  <div class="llm-drawer" :class="{ open: open }">
    <!-- 折叠触发条（不占位 fixed） -->
    <div class="llm-tab" @click="open = !open" title="模型调用日志（侧边栏）">
      <span class="llm-tab-text" :class="{ on: open }">模型日志</span>
      <span class="llm-tab-dot" v-if="liveCount > 0"></span>
    </div>

    <!-- 抽屉面板 -->
    <div class="llm-panel" v-if="open" :style="{ width: panelWidth + 'px' }">
      <div class="llm-resize" :class="{ active: resizing }" @pointerdown="onResizeStart" title="拖动调整宽度"></div>
      <div class="llm-head">
        <div class="llm-title">
          <span class="llm-title-icon">⚡</span>
          <span>模型调用日志</span>
          <span class="llm-live" v-if="liveCount > 0">{{ liveCount }} 进行中</span>
        </div>
        <div class="llm-head-acts">
          <label class="llm-auto" title="新消息自动滚动到底部">
            <input type="checkbox" v-model="autoScroll" /> 跟随
          </label>
          <button class="llm-clear" title="清空当前视图" @click="clearView">清空</button>
          <button class="llm-close" title="收起" @click="open = false">›</button>
        </div>
      </div>

      <div class="llm-tabs">
        <button
          v-for="t in TABS"
          :key="t.key"
          class="llm-tab-btn"
          :class="{ on: activeTab === t.key }"
          @click="activeTab = t.key"
        >{{ t.label }}<span class="llm-tab-n" v-if="countBy(t.key)">{{ countBy(t.key) }}</span></button>
      </div>

      <div class="llm-body" ref="bodyEl">
        <div v-if="conversations.length === 0" class="llm-empty">
          <div class="llm-empty-icon">📡</div>
          <div>暂无模型调用记录</div>
          <div class="llm-empty-sub">{{ currentPid ? ('当前项目 · ' + currentPid.slice(0, 8)) + '：剧本扩写 / 九域分析 / 润色 / 灵感 / 看图 / 参考图都会实时展示在这里' : '剧本扩写 / 九域分析 / 润色 / 灵感 / 看图 / 参考图都会实时展示在这里' }}</div>
        </div>

        <template v-for="conv in conversations" :key="conv.root.id">
          <div class="llm-conv">
            <!-- 对话根：首次调用 -->
            <div
              class="llm-item"
              :class="[ 'st-' + conv.root.status, { expanded: expandedId === conv.root.id } ]"
            >
              <div class="llm-item-head" @click="toggleExpand(conv.root)">
                <div class="llm-item-line1">
                  <span class="llm-kind">{{ kindLabel(conv.root.kind) }}</span>
                  <span class="llm-op" :title="conv.root.op_label">{{ conv.root.op_label }}</span>
                  <span class="llm-badge llm-badge-reply" v-if="conv.children.length">对话 {{ conv.children.length }} 条追问</span>
                  <span class="llm-badge llm-badge-retry" v-if="conv.root.retry_count > 0">🔁 重试 ×{{ conv.root.retry_count }}</span>
                </div>
                <div class="llm-item-line2">
                  <span class="llm-time">{{ fmtTime(conv.root.started_at) }}</span>
                  <span class="llm-model" v-if="conv.root.model" :title="conv.root.model">{{ conv.root.model }}</span>
                  <span class="llm-dur" v-if="conv.root.duration_ms">{{ (conv.root.duration_ms / 1000).toFixed(1) }}s</span>
                  <span class="llm-st" :class="conv.root.status">{{ statusText(conv.root.status) }}</span>
                  <span class="llm-arrow">{{ expandedId === conv.root.id ? '▾' : '▸' }}</span>
                </div>
              </div>

              <div class="llm-item-detail" v-if="expandedId === conv.root.id">
                <div class="llm-detail-block" v-if="chainOf(conv.root).length">
                  <div class="llm-detail-title">各段生成明细（真实 Prompt，逐段可复制）<span class="llm-len">{{ chainOf(conv.root).length }} 段</span></div>
                  <div class="llm-chain">
                    <div v-for="(c, i) in chainOf(conv.root)" :key="i" class="llm-chain-item">
                      <div class="llm-chain-head">
                        <span class="llm-chain-idx">段{{ i + 1 }}/{{ chainOf(conv.root).length }}</span>
                        <span class="llm-chain-kind">{{ c.label }}</span>
                        <span class="llm-chain-meta">{{ c.engine || '' }}<template v-if="c.model"> · {{ c.model }}</template><template v-if="c.width && c.height"> · {{ c.width }}×{{ c.height }}</template></span>
                        <button class="llm-copy" @click.stop="copyText(c.prompt)">复制</button>
                      </div>
                      <pre class="llm-pre">{{ c.prompt }}</pre>
                      <div class="llm-chain-neg" v-if="c.negative">负面：{{ c.negative }}</div>
                    </div>
                  </div>
                </div>

                <div class="llm-detail-block" v-if="conv.root.steps && conv.root.steps.length">
                  <div class="llm-detail-title">流程步骤</div>
                  <div class="llm-steps">
                    <span v-for="(s, i) in conv.root.steps" :key="i" class="llm-step" :class="{ cur: i === conv.root.steps.length - 1 && conv.root.status === 'running' }">{{ s }}</span>
                  </div>
                </div>

                <div class="llm-detail-block" v-if="conv.root.prompt">
                  <div class="llm-detail-title">完整请求 Prompt <span class="llm-len">{{ conv.root.prompt.length }} 字</span>
                    <button class="llm-copy" @click.stop="copyText(conv.root.prompt)">复制</button>
                  </div>
                  <pre class="llm-pre">{{ conv.root.prompt }}</pre>
                </div>

                <div class="llm-detail-block" v-if="conv.root.reasoning">
                  <div class="llm-detail-title">模型思考（reasoning）<span class="llm-len">{{ conv.root.reasoning.length }} 字</span>
                    <button class="llm-copy" @click.stop="copyText(conv.root.reasoning)">复制</button>
                  </div>
                  <pre class="llm-pre llm-pre-reasoning">{{ conv.root.reasoning }}</pre>
                </div>

                <div class="llm-detail-block" v-if="conv.root.output">
                  <div class="llm-detail-title">
                    模型输出（一字不漏）<span class="llm-len">{{ conv.root.output.length }} 字</span>
                    <template v-if="jsonOf(conv.root).ok">
                      <button class="llm-copy" @click.stop="toggleJson(conv.root.id)">{{ isJsonOpen(conv.root.id) ? '折叠' : '展开全文' }}</button>
                      <button class="llm-copy" @click.stop="copyText(jsonOf(conv.root).text)">复制 JSON</button>
                    </template>
                    <button v-else class="llm-copy" @click.stop="copyText(conv.root.output)">复制</button>
                  </div>
                  <pre v-if="jsonOf(conv.root).ok" class="llm-pre llm-pre-json" :class="{ open: isJsonOpen(conv.root.id) }">{{ jsonOf(conv.root).text }}</pre>
                  <pre v-else class="llm-pre">{{ conv.root.output }}</pre>
                </div>

                <div class="llm-detail-block" v-if="conv.root.error">
                  <div class="llm-detail-title llm-err-title">失败原因
                    <button class="llm-copy" @click.stop="copyText(conv.root.error)">复制</button>
                  </div>
                  <pre class="llm-pre llm-pre-err">{{ conv.root.error }}</pre>
                </div>

                <div class="llm-detail-meta">
                  <span v-if="conv.root.provider">引擎：{{ conv.root.provider }}</span>
                  <span v-if="conv.root.parent_id">追问链：{{ shortId(conv.root.parent_id) }}</span>
                  <span v-if="conv.root.retry_of">重试自：{{ shortId(conv.root.retry_of) }}</span>
                </div>

                <!-- 追问对话区：同一对话内的追问气泡 -->
                <div v-if="conv.children.length" class="llm-conv-children">
                  <div class="llm-conv-tag">追问对话 · {{ conv.children.length }} 条</div>
                  <div
                    v-for="ch in conv.children"
                    :key="ch.id"
                    class="llm-reply"
                    :class="[ 'st-' + ch.status, { expanded: expandedId === ch.id } ]"
                  >
                    <div class="llm-reply-head" @click="toggleExpand(ch)">
                      <span class="llm-kind">{{ kindLabel(ch.kind) }}</span>
                      <span class="llm-op" :title="ch.op_label">{{ ch.op_label }}</span>
                      <span class="llm-badge llm-badge-parent">↳ 追问</span>
                      <span class="llm-badge llm-badge-retry" v-if="ch.retry_count > 0">🔁 重试 ×{{ ch.retry_count }}</span>
                      <span class="llm-st" :class="ch.status">{{ statusText(ch.status) }}</span>
                      <span class="llm-arrow">{{ expandedId === ch.id ? '▾' : '▸' }}</span>
                    </div>

                    <div class="llm-item-detail" v-if="expandedId === ch.id">
                      <div class="llm-detail-block" v-if="ch.logs && ch.logs.length">
                        <div class="llm-detail-title">过程日志</div>
                        <div class="llm-logs">
                          <div v-for="(lg, i) in ch.logs" :key="i" class="llm-log-line">{{ lg }}</div>
                        </div>
                      </div>

                      <div class="llm-detail-block" v-if="ch.prompt">
                        <div class="llm-detail-title">完整请求 Prompt <span class="llm-len">{{ ch.prompt.length }} 字</span>
                          <button class="llm-copy" @click.stop="copyText(ch.prompt)">复制</button>
                        </div>
                        <pre class="llm-pre">{{ ch.prompt }}</pre>
                      </div>

                      <div class="llm-detail-block" v-if="ch.reasoning">
                        <div class="llm-detail-title">模型思考（reasoning）<span class="llm-len">{{ ch.reasoning.length }} 字</span>
                          <button class="llm-copy" @click.stop="copyText(ch.reasoning)">复制</button>
                        </div>
                        <pre class="llm-pre llm-pre-reasoning">{{ ch.reasoning }}</pre>
                      </div>

                      <div class="llm-detail-block" v-if="ch.output">
                        <div class="llm-detail-title">
                          模型输出（一字不漏）<span class="llm-len">{{ ch.output.length }} 字</span>
                          <template v-if="jsonOf(ch).ok">
                            <button class="llm-copy" @click.stop="toggleJson(ch.id)">{{ isJsonOpen(ch.id) ? '折叠' : '展开全文' }}</button>
                            <button class="llm-copy" @click.stop="copyText(jsonOf(ch).text)">复制 JSON</button>
                          </template>
                          <button v-else class="llm-copy" @click.stop="copyText(ch.output)">复制</button>
                        </div>
                        <pre v-if="jsonOf(ch).ok" class="llm-pre llm-pre-json" :class="{ open: isJsonOpen(ch.id) }">{{ jsonOf(ch).text }}</pre>
                        <pre v-else class="llm-pre">{{ ch.output }}</pre>
                      </div>

                      <div class="llm-detail-block" v-if="ch.error">
                        <div class="llm-detail-title llm-err-title">失败原因
                          <button class="llm-copy" @click.stop="copyText(ch.error)">复制</button>
                        </div>
                        <pre class="llm-pre llm-pre-err">{{ ch.error }}</pre>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { useRoute } from 'vue-router'
import { subscribe, wsConnected } from '../ws'

const open = ref(false)
// 面板宽度可拖拽（2026-09-17 晚新增）：默认 430，拖动左缘改宽，localStorage 持久化
const panelWidth = ref((() => { try { return Math.min(Math.max(Number(localStorage.getItem('llm_drawer_width')) || 430, 320), 960) } catch { return 430 } })())
const resizing = ref(false)
function onResizeStart(e) {
  resizing.value = true
  const startX = e.clientX
  const startW = panelWidth.value
  const move = (ev) => {
    const w = startW + (startX - ev.clientX)
    panelWidth.value = Math.min(Math.max(w, 320), Math.min(960, (window.innerWidth || 1280) - 40))
  }
  const up = () => {
    resizing.value = false
    window.removeEventListener('pointermove', move)
    window.removeEventListener('pointerup', up)
    try { localStorage.setItem('llm_drawer_width', String(panelWidth.value)) } catch (e) { /* ignore */ }
  }
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', up)
  e.preventDefault()
}
const autoScroll = ref(true)
const activeTab = ref('all')
const expandedId = ref(null)
const bodyEl = ref(null)

const items = ref([]) // 新在前

// 按当前项目区分：项目页内只显示该项目模型调用（首页/项目中心等无 pid 场景显示全部）
const route = useRoute()
const currentPid = computed(() => {
  const p = route.params && route.params.id
  return (typeof p === 'string' && p.length > 0) ? p : ''
})

const KIND_META = {
  expand: { label: '剧本扩写', tab: 'expand' },
  nine: { label: '九域分析', tab: 'nine' },
  refine: { label: '润色', tab: 'refine' },
  inspire: { label: '灵感', tab: 'inspire' },
  inspire_image: { label: '看图', tab: 'inspire' },
  story_from_image: { label: '看图', tab: 'inspire' },
  refimage: { label: '参考图', tab: 'refimage' },
  extract: { label: '资产提取', tab: 'extract' },
  other: { label: '其他', tab: 'other' },
}
const TABS = [
  { key: 'all', label: '全部' },
  { key: 'expand', label: '剧本扩写' },
  { key: 'nine', label: '九域分析' },
  { key: 'extract', label: '资产提取' },
  { key: 'refine', label: '润色' },
  { key: 'inspire', label: '灵感/看图' },
  { key: 'refimage', label: '参考图' },
]

function kindLabel(k) {
  return (KIND_META[k] || KIND_META.other).label
}
function tabOf(k) {
  return (KIND_META[k] || KIND_META.other).tab
}

const filtered = computed(() => {
  const tab = activeTab.value
  const list = items.value
  if (tab === 'all') return list
  return list.filter((r) => tabOf(r.kind) === tab)
})

// 对话分组：parent 在当前列表中的记录作为其追问子项，聚合成「一次调用 + 追问对话」
const conversations = computed(() => {
  const list = filtered.value
  const byId = new Map(list.map((r) => [r.id, r]))
  const childrenMap = new Map()
  for (const r of list) {
    if (r.parent_id && byId.has(r.parent_id)) {
      const arr = childrenMap.get(r.parent_id) || []
      arr.push(r)
      childrenMap.set(r.parent_id, arr)
    }
  }
  const roots = list.filter((r) => !(r.parent_id && byId.has(r.parent_id)))
  return roots.map((root) => ({
    root,
    // 追问按时间正序（list 新在前，故 reverse）
    children: (childrenMap.get(root.id) || []).slice().reverse(),
  }))
})

function countBy(tab) {
  if (tab === 'all') return items.value.length
  return items.value.filter((r) => tabOf(r.kind) === tab).length
}

const liveCount = computed(() => items.value.filter((r) => r.status === 'running').length)

function statusText(s) {
  return { running: '进行中', done: '完成', failed: '失败' }[s] || s
}

// 各段生成明细：从 meta.chain 解析（参考图任务后端逐段写入真实 Prompt）
function chainOf(r) {
  if (!r || !r.meta || !Array.isArray(r.meta.chain)) return []
  return r.meta.chain
}
function fmtTime(ts) {
  if (!ts) return ''
  const d = new Date(ts * 1000)
  const p = (n) => String(n).padStart(2, '0')
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}
function shortId(id) {
  return id ? String(id).slice(0, 8) : ''
}

// ---- JSON 格式化（2026-09-17 深夜：模型输出标准化展示 + 可操作）----
const _jsonCache = new WeakMap()
function jsonOf(r) {
  if (_jsonCache.has(r)) return _jsonCache.get(r)
  let text = String(r.output || '').trim()
  let parsed = null
  if (text) {
    // 剥离 ```json ... ``` 代码围栏后尝试解析
    const m = text.match(/```(?:json)?\s*([\s\S]*?)```/)
    const cand = m ? m[1].trim() : text
    try { parsed = JSON.parse(cand) } catch (e) { parsed = null }
  }
  const res = parsed
    ? { ok: true, text: JSON.stringify(parsed, null, 2) }
    : { ok: false, text }
  _jsonCache.set(r, res)
  return res
}
const jsonOpenIds = ref(new Set())
function isJsonOpen(id) { return jsonOpenIds.value.has(id) }
function toggleJson(id) {
  const s = new Set(jsonOpenIds.value)
  if (s.has(id)) s.delete(id); else s.add(id)
  jsonOpenIds.value = s
}

// ---- 复制（clipboard 优先，fallback execCommand）----
async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text || '')
  } catch (e) {
    try {
      const ta = document.createElement('textarea')
      ta.value = text || ''
      ta.style.position = 'fixed'
      ta.style.opacity = '0'
      document.body.appendChild(ta)
      ta.select()
      document.execCommand('copy')
      document.body.removeChild(ta)
    } catch (e2) { /* ignore */ }
  }
}

function upsert(id, patch) {
  const idx = items.value.findIndex((r) => r.id === id)
  if (idx >= 0) {
    const cur = items.value[idx]
    // 流式 token 追加
    let out = cur.output || ''
    let reason = cur.reasoning || ''
    if (patch._appendContent) { out += patch._appendContent; delete patch._appendContent }
    if (patch._appendReasoning) { reason += patch._appendReasoning; delete patch._appendReasoning }
    items.value[idx] = { ...cur, ...patch, output: patch.output !== undefined ? patch.output : out, reasoning: patch.reasoning !== undefined ? patch.reasoning : reason }
  } else {
    items.value.unshift({ ...patch, output: patch.output || '', reasoning: patch.reasoning || '', logs: patch.logs || [], steps: patch.steps || [], retry_count: patch.retry_count || 0 })
  }
  if (items.value.length > 200) items.value.splice(200)
  if (autoScroll.value && open.value) {
    nextTick(() => {
      if (bodyEl.value) bodyEl.value.scrollTop = bodyEl.value.scrollHeight
    })
  }
}

function onWsEvent(event, data) {
  if (!data || !data.id) return
  // 项目页内只接收当前项目的调用事件（其他项目调用不混入）
  if (currentPid.value && data.project_id && data.project_id !== currentPid.value) return
  const id = data.id
  if (event === 'start') {
    upsert(id, {
      id, kind: data.kind, op_label: data.op_label, op_key: data.op_key,
      project_id: data.project_id, parent_id: data.parent_id,
      provider: data.provider, model: data.model, status: 'running',
      started_at: data.started_at, steps: [], logs: [], retry_count: 0,
    })
    // running 的 child（追问/单段重生成）必须自动展开，否则藏在父记录下看不到
    if (data.parent_id) expandedId.value = id
  } else if (event === 'token') {
    if (data.kind === 'reasoning') upsert(id, { _appendReasoning: data.text })
    else upsert(id, { _appendContent: data.text })
  } else if (event === 'update') {
    const patch = { ...data }
    delete patch.id
    upsert(id, patch)
  } else if (event === 'done') {
    upsert(id, { status: 'done' })  } else if (event === 'failed') {
    upsert(id, { status: 'failed', error: data.error || '' })
  } else if (event === 'retry') {
    const cur = items.value.find((r) => r.id === id)
    upsert(id, { retry_count: data.retry_count || (cur ? cur.retry_count + 1 : 1) })
    if (data.msg) {
      const cur2 = items.value.find((r) => r.id === id)
      const logs = cur2 ? [...(cur2.logs || []), data.msg] : [data.msg]
      upsert(id, { logs })
    }
  } else if (event === 'log') {
    // 步骤与过程日志双写（2026-09-18 根治）：根记录展示「流程步骤」(steps)、
    // 追问气泡展示「过程日志」(logs)，二者同源，保证实时视图与刷新恢复一致
    // （steps_json 为权威持久化，restore() 时同源回填）
    const cur = items.value.find((r) => r.id === id)
    const steps = cur ? [...(cur.steps || []), data.msg] : [data.msg]
    const logs = cur ? [...(cur.logs || []), data.msg] : [data.msg]
    upsert(id, { steps, logs })
  }
}

function toggleExpand(r) {
  expandedId.value = expandedId.value === r.id ? null : r.id
}

function clearView() {
  items.value = []
}

// 刷新恢复：拉历史 + 标记 running
async function restore() {
  try {
    const q = currentPid.value ? ('project_id=' + encodeURIComponent(currentPid.value) + '&') : ''
    const resp = await fetch('/api/v1/llm-logs?' + q + 'limit=60')
    const j = await resp.json()
    const logs = (j.data && j.data.logs) || []
    const fresh = []
    for (let i = logs.length - 1; i >= 0; i--) {
      const L = logs[i]
      fresh.push({
        id: L.id, kind: L.kind, op_label: L.op_label, op_key: L.op_key,
        project_id: L.project_id, parent_id: L.parent_id, provider: L.provider,
        model: L.model, status: L.status, retry_count: L.retry_count || 0,
        prompt: L.prompt_text || '', output: L.output_text || '',
        reasoning: L.reasoning_text || '', error: L.error_text || '',
        started_at: L.started_at, duration_ms: L.duration_ms,
        steps: (() => { try { return JSON.parse(L.steps_json || '[]') } catch { return [] } })(),
        logs: (() => { try { return JSON.parse(L.steps_json || '[]') } catch { return [] } })(),
        meta: (() => { try { return JSON.parse(L.meta_json || '{}') } catch { return null } })(),
      })
    }
    items.value = fresh
  } catch (e) {
    /* 后端未启动/网络错误时静默 */
  }
}

let unsub = null
// 切换项目（或进出项目页）时清空当前视图并按新项目重拉
watch(currentPid, () => {
  items.value = []
  activeTab.value = 'all'
  expandedId.value = null
  restore()
})
// 有追问的对话组默认展开根（第一次出现时），让对话结构一眼可见
watch(conversations, (list) => {
  if (expandedId.value) return
  const withChildren = list.find((c) => c.children.length)
  if (withChildren) expandedId.value = withChildren.root.id
}, { immediate: true })

onMounted(() => {
  restore()
  unsub = subscribe('llm-logs', onWsEvent)
  // WS 重连后拉一次（补齐断线期间）
  const t = setInterval(() => {
    if (wsConnected()) restore()
  }, 30000)
  // 不再需要额外清理：interval 随组件卸载清除
  onBeforeUnmount(() => {
    clearInterval(t)
  })
})
onBeforeUnmount(() => {
  if (unsub) unsub()
})
</script>

<style scoped>
.llm-drawer {
  position: fixed;
  top: 0;
  right: 0;
  height: 100vh;
  z-index: 3000;
  pointer-events: none;
}
.llm-drawer.open { pointer-events: auto; }

/* 折叠触发条 */
.llm-tab {
  position: absolute;
  top: 50%;
  right: 0;
  transform: translateY(-50%);
  width: 18px;
  height: 120px;
  background: var(--card, #fff);
  border: 1px solid var(--line, rgba(0,0,0,.12));
  border-right: none;
  border-radius: 8px 0 0 8px;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  pointer-events: auto;
  box-shadow: -2px 0 8px rgba(0,0,0,.08);
  z-index: 3001;
}
.llm-tab-text {
  writing-mode: vertical-rl;
  font-size: 11px;
  color: var(--sub, #8b93a7);
  letter-spacing: 2px;
  user-select: none;
}
.llm-tab-text.on { color: var(--pur, #7c5cff); }
.llm-tab-dot {
  position: absolute;
  top: 6px;
  right: 4px;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #ff5f5f;
  box-shadow: 0 0 6px rgba(255,95,95,.8);
}

/* 面板：全页面允许选中复制任何文字（覆盖全局 style.css user-select:none） */
.llm-panel {
  position: absolute;
  top: 0;
  right: 0;
  width: 430px;
  max-width: calc(100vw - 24px);
  height: 100vh;
  box-sizing: border-box;
  background: var(--card, #fff);
  border-left: 1px solid var(--line, rgba(0,0,0,.12));
  box-shadow: -8px 0 24px rgba(0,0,0,.12);
  display: flex;
  flex-direction: column;
  pointer-events: auto;
  box-sizing: border-box;
  -webkit-user-select: text;
  -moz-user-select: text;
  -ms-user-select: text;
  user-select: text;
}
.llm-panel * { -webkit-user-select: text; -moz-user-select: text; -ms-user-select: text; user-select: text; }
.llm-panel .llm-resize,
.llm-panel .llm-arrow,
.llm-panel .llm-copy,
.llm-panel .llm-tab-btn,
.llm-panel .llm-clear,
.llm-panel .llm-close,
.llm-panel .llm-auto input { -webkit-user-select: none; -moz-user-select: none; -ms-user-select: none; user-select: none; }

.llm-resize {
  position: absolute;
  left: 0;
  top: 0;
  width: 6px;
  height: 100%;
  cursor: col-resize;
  z-index: 3002;
  user-select: none;
}
.llm-resize:hover, .llm-resize.active { background: var(--pur, #7c5cff); opacity: .5; }
.llm-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 12px 8px;
  border-bottom: 1px solid var(--line, rgba(0,0,0,.1));
  flex-shrink: 0;
}
.llm-title {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 14px;
  font-weight: 600;
  color: var(--txt, #222);
}
.llm-title-icon { font-size: 15px; }
.llm-live {
  font-size: 11px;
  font-weight: 500;
  color: var(--pur, #7c5cff);
  background: color-mix(in srgb, var(--pur, #7c5cff) 12%, transparent);
  padding: 1px 7px;
  border-radius: 10px;
}
.llm-head-acts { display: flex; align-items: center; gap: 8px; font-size: 12px; }
.llm-auto { display: flex; align-items: center; gap: 4px; color: var(--sub, #8b93a7); cursor: pointer; }
.llm-clear, .llm-close {
  border: 1px solid var(--line, rgba(0,0,0,.12));
  background: transparent;
  color: var(--sub, #8b93a7);
  font-size: 12px;
  padding: 2px 8px;
  border-radius: 6px;
  cursor: pointer;
}
.llm-clear:hover { color: #e05555; border-color: #e05555; }
.llm-close { font-size: 15px; padding: 0 9px; }

.llm-tabs {
  display: flex;
  gap: 5px;
  padding: 8px 10px;
  overflow-x: auto;
  border-bottom: 1px solid var(--line, rgba(0,0,0,.08));
  flex-shrink: 0;
  scrollbar-width: none;
}
.llm-tabs::-webkit-scrollbar { display: none; }
.llm-tab-btn {
  white-space: nowrap;
  font-size: 12px;
  padding: 3px 10px;
  border-radius: 14px;
  border: 1px solid var(--line, rgba(0,0,0,.12));
  background: transparent;
  color: var(--sub, #8b93a7);
  cursor: pointer;
  display: flex;
  align-items: center;
  gap: 4px;
}
.llm-tab-btn.on {
  color: var(--pur, #7c5cff);
  border-color: var(--pur, #7c5cff);
  background: color-mix(in srgb, var(--pur, #7c5cff) 10%, transparent);
}
.llm-tab-n {
  font-size: 10px;
  background: color-mix(in srgb, var(--pur, #7c5cff) 15%, transparent);
  color: var(--pur, #7c5cff);
  border-radius: 8px;
  padding: 0 5px;
}

.llm-body {
  flex: 1;
  overflow-y: auto;
  padding: 8px 10px 30px;
}
.llm-empty {
  text-align: center;
  color: var(--sub, #8b93a7);
  padding: 50px 16px;
  font-size: 13px;
}
.llm-empty-icon { font-size: 30px; margin-bottom: 10px; }
.llm-empty-sub { font-size: 11px; margin-top: 6px; opacity: .75; }

.llm-conv { margin-bottom: 10px; }
.llm-item {
  border: 1px solid var(--line, rgba(0,0,0,.1));
  border-radius: 10px;
  background: color-mix(in srgb, var(--card-2, #20242e) 60%, transparent);
  overflow: hidden;
}
.llm-item.st-running { border-color: color-mix(in srgb, var(--pur, #7c5cff) 40%, transparent); }
.llm-item.st-failed { border-color: color-mix(in srgb, #e05555 45%, transparent); }
.llm-item-head { padding: 8px 10px; cursor: pointer; }
.llm-item-line1 { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.llm-kind {
  font-size: 10px;
  padding: 1px 7px;
  border-radius: 9px;
  background: color-mix(in srgb, var(--pur, #7c5cff) 14%, transparent);
  color: var(--pur, #7c5cff);
  white-space: nowrap;
}
.llm-op {
  font-size: 13px;
  font-weight: 500;
  color: var(--txt, #222);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 200px;
}
.llm-badge {
  font-size: 10px;
  padding: 0 6px;
  border-radius: 8px;
  white-space: nowrap;
}
.llm-badge-parent { background: color-mix(in srgb, #3aa76d 16%, transparent); color: #3aa76d; }
.llm-badge-reply { background: color-mix(in srgb, #3aa76d 16%, transparent); color: #3aa76d; }
.llm-badge-retry { background: color-mix(in srgb, #e08f2e 16%, transparent); color: #c77a1e; }
.llm-item-line2 {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 5px;
  font-size: 11px;
  color: var(--sub, #8b93a7);
}
.llm-model {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 120px;
}
.llm-st {
  margin-left: auto;
  font-weight: 600;
  font-size: 11px;
}
.llm-st.running { color: var(--pur, #7c5cff); }
.llm-st.done { color: #3aa76d; }
.llm-st.failed { color: #e05555; }
.llm-arrow { color: var(--sub, #8b93a7); font-size: 11px; }

.llm-item-detail { padding: 0 10px 10px; border-top: 1px dashed var(--line, rgba(0,0,0,.1)); }
.llm-detail-block { margin-top: 10px; }
.llm-detail-title {
  font-size: 11px;
  font-weight: 600;
  color: var(--sub, #8b93a7);
  margin-bottom: 4px;
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.llm-err-title { color: #e05555; }
.llm-len { font-weight: 400; opacity: .7; }
.llm-copy {
  border: 1px solid var(--line, rgba(0,0,0,.14));
  background: transparent;
  color: var(--sub, #8b93a7);
  font-size: 10.5px;
  padding: 0 7px;
  border-radius: 8px;
  cursor: pointer;
  line-height: 1.7;
}
.llm-copy:hover { color: var(--pur, #7c5cff); border-color: var(--pur, #7c5cff); }
.llm-pre {
  margin: 0;
  padding: 8px 10px;
  background: var(--panel, #14161c);
  border-radius: 8px;
  font-size: 11.5px;
  line-height: 1.55;
  color: var(--txt, #333);
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 260px;
  overflow: auto;
  font-family: Consolas, 'Courier New', monospace;
}
/* JSON 输出：默认折叠，点击「展开全文」全高展示 */
.llm-pre-json { max-height: 260px; }
.llm-pre-json.open { max-height: none; }
.llm-pre-reasoning { background: color-mix(in srgb, #e08f2e 7%, var(--panel, #14161c)); }
.llm-pre-err { background: color-mix(in srgb, #e05555 8%, var(--panel, #14161c)); color: #c84444; }
.llm-steps { display: flex; flex-wrap: wrap; gap: 5px; }
.llm-step {
  font-size: 11px;
  padding: 2px 9px;
  border-radius: 10px;
  background: var(--panel, #14161c);
  color: var(--sub, #8b93a7);
}
.llm-step.cur { color: var(--pur, #7c5cff); background: color-mix(in srgb, var(--pur, #7c5cff) 12%, transparent); }

/* 各段生成明细 */
.llm-chain { display: flex; flex-direction: column; gap: 6px; }
.llm-chain-item { border: 1px solid var(--line, rgba(0,0,0,.1)); border-radius: 8px; padding: 6px 8px; background: var(--panel, #14161c); }
.llm-chain-head { display: flex; align-items: center; gap: 6px; font-size: 11px; flex-wrap: wrap; }
.llm-chain-idx { font-weight: 700; color: var(--pur, #7c5cff); }
.llm-chain-kind { font-weight: 600; color: var(--txt, #333); }
.llm-chain-meta { color: var(--sub, #8b93a7); font-size: 10.5px; margin-right: auto; }
.llm-chain-item .llm-pre { margin-top: 6px; max-height: 180px; font-size: 11px; }
.llm-chain-neg { font-size: 10.5px; color: var(--sub, #8b93a7); margin-top: 4px; word-break: break-word; }
.llm-logs { max-height: 140px; overflow: auto; }
.llm-log-line {
  font-size: 11.5px;
  color: var(--txt, #444);
  padding: 2px 0;
  border-bottom: 1px dashed var(--line, rgba(0,0,0,.07));
}
.llm-detail-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 10px;
  font-size: 10.5px;
  color: var(--sub, #8b93a7);
}

/* 追问对话区 */
.llm-conv-children {
  margin-top: 10px;
  padding: 4px 0 2px 12px;
  border-left: 2px solid color-mix(in srgb, #3aa76d 40%, transparent);
  background: color-mix(in srgb, #3aa76d 4%, transparent);
  border-radius: 0 8px 8px 0;
}
.llm-conv-tag {
  font-size: 10.5px;
  font-weight: 600;
  color: #3aa76d;
  margin-bottom: 6px;
  letter-spacing: .5px;
}
.llm-reply {
  border: 1px solid var(--line, rgba(0,0,0,.1));
  border-radius: 8px;
  background: var(--card, #fff);
  margin-bottom: 6px;
  overflow: hidden;
}
.llm-reply.st-running { border-color: color-mix(in srgb, var(--pur, #7c5cff) 40%, transparent); }
.llm-reply.st-failed { border-color: color-mix(in srgb, #e05555 45%, transparent); }
.llm-reply-head {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  padding: 7px 9px;
  cursor: pointer;
}
.llm-reply-head .llm-op { font-size: 12px; max-width: 170px; }
.llm-reply .llm-item-detail { background: transparent; }

/* 深色主题下 color-mix 兜底 */
@supports not (background: color-mix(in srgb, red 50%, transparent)) {
  .llm-item { background: var(--card-2, #20242e); }
  .llm-tab-btn.on { background: rgba(124, 92, 255, .12); }
  .llm-live { background: rgba(124, 92, 255, .12); }
  .llm-conv-children { border-left-color: #3aa76d; background: rgba(58, 167, 109, .05); }
}
</style>

<template>
  <div class="wf-admin">
    <!-- 顶部 HUD 栏 -->
    <div class="wf-hud">
      <div class="wf-brand">
<img class="wf-logo" src="data:image/png;base64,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" alt="WF" />
        <div>
          <div class="wf-title">WARFRAME <span class="wf-sep">//</span> LINK DEBUGGER</div>
          <div class="wf-sub">卡片链路调试台 · 原始结果 → 提取结果 → 卡片预览</div>
        </div>
      </div>
      <div class="wf-hud-right">
        <span class="wf-chip">GATE {{ meta?.rate_gate_min_interval ?? '–' }}s</span>
        <span class="wf-chip amber">COOLDOWN {{ meta?.fail_cooldown ?? '–' }}s</span>
        <span class="wf-chip muted">更新于 {{ lastUpdated ? lastUpdated.toLocaleTimeString() : "—" }}</span>
        <button class="wf-btn" @click="load" :disabled="loading">↻ REFRESH</button>
      </div>
    </div>

    <!-- 子页签：链路调试（原有）/ 口令对照表 / 战甲外号对照表（2026-09-24 新增） -->
    <div class="wf-subtabs">
      <button :class="{ active: sub === 'debug' }" @click="sub = 'debug'">🛠 链路调试</button>
      <button :class="{ active: sub === 'commands' }" @click="sub = 'commands'">🔑 口令对照表</button>
      <button :class="{ active: sub === 'aliases' }" @click="sub = 'aliases'">🎭 战甲外号对照表</button>
    </div>

    <div v-if="err" class="wf-alert">⚠ {{ err }}</div>

    <!-- 内容区：链路调试 / 口令对照表 / 战甲外号对照表（固定头 + 内部滚动） -->
    <div class="wf-body">
    <!-- 链路调试：原有卡片链路调试台 -->
    <template v-if="sub === 'debug'">
    <!-- API 缓存总览：每个外部源的缓存命中/剩余 TTL/用途 -->
    <div class="wf-overview">
      <div class="wf-ov-title">◆ API 缓存总览</div>
      <div class="wf-ov-grid">
        <div v-for="a in apis" :key="a.key" class="wf-ov-card">
          <div class="wf-ov-head">
            <span class="wf-ov-name">{{ a.name }}</span>
            <span class="wf-ov-kind">{{ a.kind }}</span>
          </div>
          <div class="wf-ov-url">{{ a.url }}</div>
          <div class="wf-ov-purpose">{{ a.purpose }}</div>
          <div class="wf-ov-meta">
            <span v-if="a.cache && a.cache.cached" class="wf-ov-cache hit">
              ● 缓存中 · 剩 {{ a.cache.remaining_sec }}s
            </span>
            <span v-else class="wf-ov-cache miss">○ 未缓存</span>
            <span class="wf-ov-ttl">TTL {{ a.ttl }}s · 超时 {{ a.timeout }}s</span>
          </div>
        </div>
      </div>
    </div>

    <!-- 树形：顶层数据源分组，叶子是具体卡片链路 -->
    <div class="wf-tree">
      <div v-for="g in groups" :key="g.key" class="wf-group">
        <div class="wf-group-head">
          <span class="wf-group-tw">▾</span>
          <span class="wf-group-label">{{ g.label }}</span>
          <span class="wf-group-api"><b>{{ g.method }}</b> {{ g.url }}</span>
          <span class="wf-group-note">{{ g.note }}</span>
        </div>

        <div v-for="c in g.items" :key="c.key" class="wf-node" :class="{ open: results[c.key] }">
          <div class="wf-node-row">
            <span class="wf-node-tw">├─</span>
            <div class="wf-node-main">
              <div class="wf-node-name">
                {{ c.name }}
                <span class="wf-node-cmd">{{ c.cmd }}</span>
                <span class="wf-node-dim">{{ c.card_template }} 模板</span>
              </div>
              <div class="wf-node-desc">{{ c.desc }}</div>
              <div class="wf-node-apis">
                <div v-for="a in c.apis" :key="a.name" class="wf-api">
                  <span class="wf-api-method">{{ a.method }}</span>
                  <span class="wf-api-url">{{ a.url }}</span>
                  <span class="wf-api-params">timeout {{ a.timeout }}s · ttl {{ a.ttl }}s</span>
                </div>
                <div v-if="!c.apis || !c.apis.length" class="wf-api none">⊘ 无外呼（本地数据）</div>
              </div>
            </div>
            <!-- 未展开：RUN 按钮；已展开：纯符号折叠按钮 -->
            <button v-if="!results[c.key]" class="wf-btn primary" @click="run(c)" :disabled="!!running[c.key]">
              {{ running[c.key] ? '◉…' : '▶ RUN' }}
            </button>
            <button v-else class="wf-btn icon-btn" @click="collapse(c)" title="折叠结果">✕</button>
          </div>

          <!-- 三步结果（横排） -->
          <div v-if="results[c.key]" class="wf-steps">
            <template v-if="results[c.key].ok">
              <div class="wf-step">
                <div class="wf-step-h cyan"><span class="wf-step-n">01</span> RAW · 原始源数据
                  <span class="wf-step-time">{{ results[c.key].elapsed_ms }}ms</span></div>
                <pre class="wf-pre">{{ fmtRaw(results[c.key].steps.raw) }}</pre>
              </div>
              <div class="wf-step">
                <div class="wf-step-h amber"><span class="wf-step-n">02</span> EXTRACTED · 提取结果</div>
                <pre class="wf-pre">{{ fmtExt(results[c.key].steps.extracted) }}</pre>
              </div>
              <div class="wf-step">
                <div class="wf-step-h green"><span class="wf-step-n">03</span> CARD · 卡片预览</div>
                <div v-if="results[c.key].steps.card" class="wf-card-img">
                  <img :src="results[c.key].steps.card" :alt="c.name"
                       title="点击放大" @click="openZoom(c, results[c.key].steps.card)" />
                </div>
                <div v-else class="wf-noimg">卡片未产出（QQ 侧会降级纯文本）</div>
              </div>
            </template>
            <div v-else class="wf-step red">
              <div class="wf-step-h red"><span class="wf-step-n">✕</span> FAILED</div>
              <pre class="wf-pre">{{ results[c.key].error }}</pre>
            </div>
          </div>
        </div>
      </div>
    </div>
    </template><!-- /链路调试 -->

    <!-- 口令对照表（2026-09-24 新增）：离线 curated 文档，从 /api/qq/warframe/commands 拉取 -->
    <div v-else-if="sub === 'commands'" class="wf-ref">
      <div class="wf-ref-bar">
        <input v-model="cmdFilter" class="wf-input" placeholder="过滤：口令 / 别名 / 说明…" />
        <span class="wf-ref-count">{{ filteredCommands.length }} 条口令</span>
      </div>
      <div class="wf-ref-scroll">
        <table class="wf-ref-table">
          <thead>
            <tr><th>分组</th><th>口令</th><th>别名 / 同义</th><th>说明</th><th>示例</th></tr>
          </thead>
          <tbody>
            <tr v-for="(c, i) in filteredCommands" :key="i">
              <td class="wf-grp">{{ c.group }}</td>
              <td class="wf-cmd">{{ c.cmd }}</td>
              <td class="wf-aliases">{{ c.aliases }}</td>
              <td class="wf-desc">{{ c.desc }}</td>
              <td class="wf-ex">{{ c.example }}</td>
            </tr>
          </tbody>
        </table>
        <div v-if="!filteredCommands.length" class="wf-ref-empty">没有匹配「{{ cmdFilter }}」的口令</div>
      </div>
    </div>

    <!-- 战甲外号对照表（2026-09-24 新增）：解析 战甲别名全表.md，从 /api/qq/warframe/aliases 拉取 -->
    <div v-else-if="sub === 'aliases'" class="wf-ref">
      <div class="wf-ref-bar">
        <input v-model="aliasFilter" class="wf-input" placeholder="过滤：战甲名 / 外号…" />
        <span class="wf-ref-count">{{ filteredAliasTotal }} 条战甲</span>
      </div>
      <div class="wf-ref-scroll">
        <div v-for="sec in filteredAliasSections" :key="sec.section" class="wf-alias-sec">
          <div class="wf-alias-sec-h">{{ sec.section }}（{{ sec.rows.length }}）</div>
          <table class="wf-ref-table">
            <thead>
              <tr><th>战甲（官方英文名）</th><th>外号 / 别名</th></tr>
            </thead>
            <tbody>
              <tr v-for="(r, i) in sec.rows" :key="i">
                <td class="wf-cmd">{{ r.name }}</td>
                <td>
                  <span v-for="a in r.aliases" :key="a" class="wf-alias-tag">{{ a }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="!filteredAliasTotal" class="wf-ref-empty">没有匹配「{{ aliasFilter }}」的战甲</div>
      </div>
    </div>
    </div><!-- /wf-body -->
    </div><!-- /wf-admin -->

  <!-- 卡片放大预览弹窗（参考文生图 T2iPreviewDialog） -->
  <el-dialog v-model="zoomVisible" :width="zoomWidth" top="4vh" align-center
             class="wf-zoom-dlg" destroy-on-close>
    <template #header>
      <span class="wf-zoom-title">{{ zoomTitle }} · 卡片预览</span>
    </template>
    <div class="wf-zoom-stage">
      <img v-if="zoomUrl" :src="zoomUrl" alt="放大预览" />
    </div>
  </el-dialog>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { BRIDGE_BASE } from '../qqEndpoint.js'

// 后端 bridge 地址（手机上的官方机器人 8081；2026-11-29 前是本机 8080 的 Docker 容器）
const QB = BRIDGE_BASE
// 统一请求封装：带 JSON 头、错误归一化为 Error
async function wfReq(path, opts = {}) {
  const r = await fetch(QB + path, {
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' }, ...opts,
  })
  if (!r.ok) {
    let msg = 'HTTP ' + r.status
    try { const b = await r.json(); if (b && b.error) msg = String(b.error) } catch (_) {}
    throw new Error(msg)
  }
  return r.json()
}

const loading = ref(false)
const err = ref('')
const chains = ref([])
const chainGroups = ref([])
const apis = ref([])
const lastUpdated = ref(null)
const meta = ref(null)
const running = reactive({})
const results = reactive({})

// 把扁平 chains 按 chain_group 重新聚合成树形分组
const groups = computed(() => {
  const m = {}
  for (const g of chainGroups.value) m[g.key] = { ...g, items: [] }
  for (const c of chains.value) {
    if (m[c.group]) m[c.group].items.push(c)
  }
  return Object.values(m)
})

// ===================== 子页签：口令对照表 / 战甲外号对照表 =====================
const sub = ref('debug')            // 当前子页签：debug | commands | aliases
const cmdFilter = ref('')           // 口令过滤词
const aliasFilter = ref('')         // 战甲外号过滤词
const commands = ref([])            // 口令对照表原始数据
const aliasSections = ref([])       // 战甲外号对照表原始数据（按分组）

// 口令对照表：按 分组/口令/别名/说明/示例 模糊过滤
const filteredCommands = computed(() => {
  const q = cmdFilter.value.trim().toLowerCase()
  if (!q) return commands.value
  return commands.value.filter(c =>
    [c.group, c.cmd, c.aliases, c.desc, c.example]
      .some(v => String(v || '').toLowerCase().includes(q)))
})

// 战甲外号对照表：按 战甲名 / 外号 过滤，仅保留含匹配行的分组（分组整体不丢）
const filteredAliasSections = computed(() => {
  const q = aliasFilter.value.trim().toLowerCase()
  if (!q) return aliasSections.value
  return aliasSections.value
    .map(sec => ({
      ...sec,
      rows: sec.rows.filter(r =>
        r.name.toLowerCase().includes(q) ||
        (r.aliases || []).some(a => a.toLowerCase().includes(q))),
    }))
    .filter(sec => sec.rows.length)
})

// 当前过滤后战甲总数（跨分组求和）
const filteredAliasTotal = computed(() =>
  filteredAliasSections.value.reduce((n, s) => n + (s.rows?.length || 0), 0))

// 拉取口令对照表（离线 curated 文档）
async function loadCommands() {
  try {
    const r = await wfReq('/api/qq/warframe/commands')
    commands.value = (r && r.commands) || []
  } catch (e) {
    console.warn('[WarframeAdminPanel] loadCommands failed', e)
  }
}

// 拉取战甲外号对照表（解析 战甲别名全表.md）
async function loadAliases() {
  try {
    const r = await wfReq('/api/qq/warframe/aliases')
    aliasSections.value = (r && r.sections) || []
  } catch (e) {
    console.warn('[WarframeAdminPanel] loadAliases failed', e)
  }
}

// 格式化原始源数据（JSON 美化）
function fmtRaw(raw) {
  if (!raw) return '(无)'
  return JSON.stringify(raw, null, 2)
}
// 格式化提取结果（字符串原样，对象 JSON 美化）
function fmtExt(ext) {
  if (!ext) return '(无)'
  return typeof ext === 'string' ? ext : JSON.stringify(ext, null, 2)
}

// 加载接口清单 + 分组 + 限流元信息
async function load() {
  loading.value = true; err.value = ''
  try {
    const r = await wfReq('/api/qq/warframe/apis')
    if (r.ok === false) { err.value = r.error || '加载失败'; return }
    chains.value = r.chains || []
    chainGroups.value = r.chain_groups || []
    apis.value = r.apis || []
    lastUpdated.value = new Date()
    meta.value = { rate_gate_min_interval: r.rate_gate_min_interval, fail_cooldown: r.fail_cooldown }
  } catch (e) { err.value = String(e.message || e) }
  finally { loading.value = false }
}

// 跑完整链路：raw → extracted → card，结果按链路 key 存到 results
async function run(c) {
  running[c.key] = true; delete results[c.key]
  try {
    results[c.key] = await wfReq('/api/qq/warframe/preview?name=' + encodeURIComponent(c.key), { method: 'POST' })
  } catch (e) {
    results[c.key] = { ok: false, error: String(e.message || e) }
  } finally { running[c.key] = false }
}

// 折叠：清空该链路的展开结果，回到 RUN 按钮
function collapse(c) {
  delete results[c.key]
}



// 卡片放大预览：点卡片图弹出全屏 dialog（参考文生图预览）
const zoomVisible = ref(false)
const zoomUrl = ref('')
const zoomTitle = ref('')
const zoomWidth = '70%'
function openZoom(c, url) {
  zoomTitle.value = c.name || '卡片预览'
  zoomUrl.value = url
  zoomVisible.value = true
}

onMounted(() => {
  load()
  loadCommands()
  loadAliases()
})
</script>

<style>
/* Warframe 面板主题变量：随 html.dark / html.light 自动适配。
   放全局（非 scoped）是因为 el-dialog 会被 teleport 到 body，scoped 变量无法穿透。 */
:root {
  --wf-bg: #1e3642;
  --wf-panel: #2c4351;
  --wf-inset: #243a47;
  --wf-accent: #e8d55d;
  --wf-accent-ink: #1e3642;
  --wf-text: #ffffff;
  --wf-cyan: #7fd4e8;
  --wf-green: #7fe8a0;
  --wf-red: #ff8a8a;
  --wf-sub: #8ba3bd;
  --wf-line: rgba(232,213,93,.15);
  --wf-line-strong: rgba(232,213,93,.4);
  --wf-line-soft: rgba(232,213,93,.1);
  --wf-logo-filter: brightness(0) invert(1) drop-shadow(0 0 4px rgba(232,213,93,.4));
  --wf-shadow: rgba(0,0,0,.5);
  --wf-overlay-shadow: rgba(0,0,0,.6);
}
html.light {
  --wf-bg: #f4f6f9;
  --wf-panel: #ffffff;
  --wf-inset: #eaeef3;
  --wf-accent: #a9801a;
  --wf-accent-ink: #ffffff;
  --wf-text: #1c2733;
  --wf-cyan: #15788f;
  --wf-green: #147a44;
  --wf-red: #c0392b;
  --wf-sub: #4a5a6b;
  --wf-line: rgba(169,128,26,.22);
  --wf-line-strong: rgba(169,128,26,.45);
  --wf-line-soft: rgba(169,128,26,.1);
  --wf-logo-filter: none;
  --wf-shadow: rgba(20,30,45,.12);
  --wf-overlay-shadow: rgba(20,30,45,.2);
}
</style>

<style scoped>
/* ===== Warframe 管理面板样式（Lotus 主题，深浅色自动适配） ===== */
.wf-admin { padding: 0; color: var(--wf-text);
  font-family: Roboto, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif;
  background: var(--wf-bg);
  border: 1px solid var(--wf-line);
  height: calc(100vh - 240px);
  display: flex; flex-direction: column; overflow: hidden;
  box-shadow: var(--wf-shadow) 2px 2px 4px; }

/* 顶部 HUD 横幅：logo + 标题 + 右侧限流/冷却/刷新 */
.wf-hud { flex: 0 0 auto; display: flex; align-items: center; gap: 14px; padding: 14px 18px;
  background: var(--wf-panel); border-bottom: 2px solid var(--wf-line-strong);
  position: relative; z-index: 20; }
.wf-brand { display: flex; align-items: center; gap: 12px; min-width: 0; }
.wf-logo { height: 34px; width: auto; display: block; flex: 0 0 auto; filter: var(--wf-logo-filter); }
.wf-title { font-size: 16px; font-weight: 900; letter-spacing: 3px; color: var(--wf-text);
  text-transform: uppercase; }
.wf-sub { font-size: 11px; color: color-mix(in srgb, var(--wf-text) 60%, transparent); margin-top: 3px; letter-spacing: 1px; }
.wf-hud-right { display: flex; align-items: center; gap: 10px; margin-left: auto; }

/* 右上角状态小标签（限流间隔 / 失败冷却） */
.wf-chip { font-size: 11px; color: var(--wf-text); border: 1px solid var(--wf-line);
  padding: 5px 12px; letter-spacing: 1.5px; text-transform: uppercase; font-weight: 700;
  background: var(--wf-panel); }
.wf-chip.amber { color: var(--wf-accent); border-color: var(--wf-line-strong); }
.wf-chip.muted { color: var(--wf-sub); border-color: color-mix(in srgb, var(--wf-sub) 30%, transparent); }

/* 按钮：复刻官方 Button 组件——面板色底、大写字重900、悬停变金、底部金线从中间展开 */
.wf-btn { position: relative; padding: .55rem 1.1rem; cursor: pointer;
  background: var(--wf-panel); color: color-mix(in srgb, var(--wf-text) 80%, transparent); border: none; outline: none;
  font-family: inherit; font-size: .82rem; font-weight: 900; letter-spacing: 1.5px;
  text-transform: uppercase; overflow: hidden; transition: color .2s; }
.wf-btn:after { content: ""; position: absolute; bottom: 0; left: 50%;
  transform: translateX(-50%); width: 0; height: 2px; background: var(--wf-accent); transition: width .15s ease; }
.wf-btn:hover:not(:disabled) { color: var(--wf-accent); }
.wf-btn:hover:not(:disabled):after { width: 100%; }
.wf-btn:hover:not(:disabled):before { content: ""; position: absolute; bottom: 0; left: 50%;
  transform: translateX(-50%) translateY(10%); width: 200%; height: 100%; pointer-events: none;
  background: radial-gradient(ellipse at 50% 100%,
    color-mix(in srgb, var(--wf-accent) 50%, transparent) 0%,
    color-mix(in srgb, var(--wf-accent) 25%, transparent) 20%,
    color-mix(in srgb, var(--wf-accent) 12%, transparent) 35%, transparent 75%); }
.wf-btn:disabled { opacity: .5; cursor: wait; }
.wf-btn.primary { background: var(--wf-panel); }
/* API 缓存总览区 */
.wf-overview { margin: 16px 18px 0; }
.wf-ov-title { font-size: 11px; font-weight: 900; letter-spacing: 2px;
  color: var(--wf-accent); text-transform: uppercase; margin-bottom: 8px; }
.wf-ov-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 8px; }
.wf-ov-card { background: var(--wf-inset); border: 1px solid var(--wf-line); padding: 9px 11px; }
.wf-ov-head { display: flex; align-items: center; gap: 8px; }
.wf-ov-name { font-size: 12px; font-weight: 700; color: var(--wf-text); }
.wf-ov-kind { margin-left: auto; font-size: 10px; color: var(--wf-accent);
  border: 1px solid var(--wf-line-strong); padding: 0 6px; }
.wf-ov-url { font-size: 10.5px; color: var(--wf-sub); font-family: 'Consolas', monospace;
  margin-top: 4px; word-break: break-all; }
.wf-ov-purpose { font-size: 11px; color: var(--wf-sub); margin-top: 3px; }
.wf-ov-meta { display: flex; gap: 10px; align-items: center; margin-top: 6px;
  font-size: 10.5px; }
.wf-ov-cache.hit { color: var(--wf-green); }
.wf-ov-cache.miss { color: var(--wf-sub); }
.wf-ov-ttl { color: var(--wf-accent); margin-left: auto; }

/* 纯符号折叠按钮：小方块、无文字 */
.wf-btn.icon-btn { width: 32px; height: 32px; padding: 0; line-height: 1;
  font-size: 14px; color: color-mix(in srgb, var(--wf-text) 70%, transparent); }
.wf-btn.icon-btn:hover { color: var(--wf-accent); }

.wf-alert { flex: 0 0 auto; margin-top: 14px; color: var(--wf-red);
  border: 1px solid color-mix(in srgb, var(--wf-red) 40%, transparent);
  background: color-mix(in srgb, var(--wf-red) 10%, transparent); padding: 10px 14px; font-size: 13px; }

/* ===== 树形接口列表 ===== */
.wf-tree { display: flex; flex-direction: column; gap: 12px; margin: 16px 18px 18px; }
.wf-group { background: var(--wf-inset); border: 1px solid var(--wf-line-soft); overflow: hidden; }
.wf-group-head { display: flex; align-items: center; gap: 10px; padding: 10px 14px;
  background: var(--wf-panel); border-left: 3px solid var(--wf-accent); }
.wf-group-tw { color: var(--wf-accent); font-size: 12px; }
.wf-group-label { font-size: 13px; font-weight: 900; color: var(--wf-text); letter-spacing: 1.5px;
  text-transform: uppercase; }
.wf-group-api { font-size: 11px; color: color-mix(in srgb, var(--wf-text) 60%, transparent); font-family: 'Consolas', monospace; }
.wf-group-api b { color: var(--wf-accent); margin-right: 5px; font-weight: 700; }
.wf-group-note { margin-left: auto; font-size: 11px; color: color-mix(in srgb, var(--wf-text) 40%, transparent); }

.wf-node { border-bottom: 1px solid color-mix(in srgb, var(--wf-text) 12%, transparent); padding: 11px 14px 11px 30px;
  position: relative; }
.wf-node:last-child { border-bottom: none; }
.wf-node.open { background: color-mix(in srgb, var(--wf-accent) 5%, transparent); }
.wf-node.open:before { content: ""; position: absolute; top: 0; right: 0; width: 12px; height: 12px;
  background: var(--wf-accent); clip-path: polygon(100% 0, 0 0, 100% 100%); }
.wf-node-row { display: flex; align-items: flex-start; gap: 12px; }
.wf-node-tw { color: var(--wf-accent); font-size: 13px; flex: 0 0 auto; padding-top: 2px; }
.wf-node-main { flex: 1; min-width: 0; }
.wf-node-name { font-size: 13.5px; font-weight: 700; color: var(--wf-text); }
.wf-node-cmd { font-size: 11px; color: var(--wf-accent); margin-left: 10px; font-weight: 400; }
.wf-node-dim { font-size: 10px; color: color-mix(in srgb, var(--wf-text) 40%, transparent); margin-left: 10px; }
.wf-node-desc { font-size: 11.5px; color: color-mix(in srgb, var(--wf-text) 60%, transparent); margin-top: 3px; }
.wf-node-apis { display: flex; flex-direction: column; gap: 4px; margin-top: 8px; }
.wf-api { display: flex; align-items: center; gap: 8px; font-size: 10.5px;
  font-family: 'Consolas', monospace; }
.wf-api-method { color: var(--wf-green); border: 1px solid color-mix(in srgb, var(--wf-green) 40%, transparent);
  padding: 0 6px; font-weight: 700; font-size: 10px; }
.wf-api-url { color: color-mix(in srgb, var(--wf-text) 60%, transparent); word-break: break-all; }
.wf-api-params { color: var(--wf-accent); margin-left: auto; white-space: nowrap; }
.wf-api.none { color: color-mix(in srgb, var(--wf-text) 35%, transparent); }

/* 点击 RUN 后横排三阶段结果：原始数据 / 提取结果 / 卡片预览 */
.wf-steps { margin-top: 14px; border-top: 1px solid var(--wf-line); padding-top: 14px;
  display: grid; grid-template-columns: 1.05fr 1fr 1.15fr; gap: 14px; align-items: start; }
.wf-step { display: flex; flex-direction: column; gap: 6px; }
.wf-step-h { font-size: 11px; font-weight: 900; letter-spacing: 2px;
  display: flex; align-items: center; gap: 8px; text-transform: uppercase; }
.wf-step-h.cyan { color: var(--wf-cyan); }
.wf-step-h.amber { color: var(--wf-accent); }
.wf-step-h.green { color: var(--wf-green); }
.wf-step-h.red { color: var(--wf-red); }
.wf-step-n { border: 1px solid currentColor; padding: 1px 7px; font-weight: 900; }
.wf-step-time { margin-left: auto; opacity: .7; font-weight: 400; }
.wf-pre { font-family: 'Consolas', monospace; font-size: 11px; line-height: 1.55; color: color-mix(in srgb, var(--wf-text) 70%, transparent);
  background: var(--wf-bg); border: 1px solid var(--wf-line);
  padding: 10px; margin: 0; overflow: auto; max-height: 380px;
  white-space: pre-wrap; word-break: break-all; }
.wf-card-img { display: flex; justify-content: center;
  border: 1px solid color-mix(in srgb, var(--wf-green) 35%, transparent); padding: 10px; background: var(--wf-bg); }
.wf-card-img img { display: block; margin: 0 auto;
  max-width: 100%; max-height: 460px; width: auto; height: auto; object-fit: contain; }
.wf-card-img img { cursor: zoom-in; transition: .15s; }
.wf-card-img img:hover { filter: brightness(1.1); }

/* 放大弹窗：Warframe 面板（随主题切换深浅） */
.wf-zoom-dlg :deep(.el-dialog) {
  background: var(--wf-bg); border: 1px solid color-mix(in srgb, var(--wf-accent) 30%, transparent);
  border-radius: 0; overflow: hidden; box-shadow: 0 24px 80px var(--wf-overlay-shadow);
}
.wf-zoom-dlg :deep(.el-dialog__header) {
  padding: 12px 16px; margin: 0; border-bottom: 1px solid var(--wf-line);
  background: var(--wf-panel);
}
.wf-zoom-title { font-size: 13px; font-weight: 900; color: var(--wf-text);
  letter-spacing: 1.5px; text-transform: uppercase; }
.wf-zoom-dlg :deep(.el-dialog__headerbtn) { top: 12px; }
.wf-zoom-dlg :deep(.el-dialog__close) { color: var(--wf-accent); }
.wf-zoom-dlg :deep(.el-dialog__body) { padding: 16px; }
.wf-zoom-stage { display: flex; align-items: center; justify-content: center;
  max-height: 80vh; overflow: auto; }
.wf-zoom-stage img { max-width: 100%; max-height: 80vh; object-fit: contain;
  box-shadow: 0 8px 40px var(--wf-shadow); }
.wf-noimg { font-size: 12px; color: color-mix(in srgb, var(--wf-text) 40%, transparent); padding: 12px; text-align: center;
  border: 1px dashed color-mix(in srgb, var(--wf-text) 25%, transparent); }

/* 内容滚动区（固定头：HUD + 子页签；仅此处滚动） */
.wf-body { flex: 1 1 auto; min-height: 0; overflow-y: auto; overflow-x: hidden; }

/* 子页签：链路调试 / 口令对照表 / 战甲外号对照表 */
.wf-subtabs { flex: 0 0 auto; display: flex; gap: 8px; padding: 12px 18px;
  background: var(--wf-bg); border-bottom: 1px solid var(--wf-line-soft); }
.wf-subtabs button { position: relative; padding: .5rem 1rem; cursor: pointer;
  background: transparent; color: color-mix(in srgb, var(--wf-text) 60%, transparent);
  border: 1px solid var(--wf-line); outline: none;
  font-family: inherit; font-size: .82rem; font-weight: 700; letter-spacing: 1px;
  transition: color .15s, border-color .15s, background .15s; }
.wf-subtabs button:hover { color: var(--wf-accent); border-color: var(--wf-line-strong); }
.wf-subtabs button.active { color: var(--wf-accent-ink); background: var(--wf-accent); border-color: var(--wf-accent); }

/* 通用对照表容器：过滤条固定 + 表格区滚动 */
.wf-ref { display: flex; flex-direction: column; height: 100%; box-sizing: border-box;
  padding: 16px 18px 18px; }
.wf-ref-bar { flex: 0 0 auto; display: flex; align-items: center; gap: 12px; margin-bottom: 12px; }
.wf-input { flex: 1; min-width: 0; padding: 9px 12px; background: var(--wf-inset); color: var(--wf-text);
  border: 1px solid var(--wf-line); outline: none;
  font-family: inherit; font-size: 13px; }
.wf-input:focus { border-color: var(--wf-accent); }
.wf-input::placeholder { color: var(--wf-sub); }
.wf-ref-count { flex: 0 0 auto; font-size: 11px; color: var(--wf-accent); white-space: nowrap; letter-spacing: 1px; }
.wf-ref-scroll { flex: 1 1 auto; min-height: 0; overflow: auto; }

/* 对照表表格 */
.wf-ref-table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
.wf-ref-table th { position: sticky; top: 0; text-align: left; padding: 8px 10px;
  background: var(--wf-panel); color: var(--wf-accent); font-weight: 900; letter-spacing: 1px;
  text-transform: uppercase; border-bottom: 2px solid var(--wf-line-strong); z-index: 1; }
.wf-ref-table td { padding: 8px 10px; border-bottom: 1px solid color-mix(in srgb, var(--wf-text) 12%, transparent);
  color: color-mix(in srgb, var(--wf-text) 85%, transparent); vertical-align: top; }
.wf-ref-table tbody tr:hover td { background: color-mix(in srgb, var(--wf-accent) 7%, transparent); }
.wf-grp { color: var(--wf-cyan); white-space: nowrap; }
.wf-cmd { color: var(--wf-accent); font-family: 'Consolas', monospace; font-weight: 700; white-space: nowrap; }
.wf-aliases { color: color-mix(in srgb, var(--wf-text) 70%, transparent); }
.wf-desc { color: color-mix(in srgb, var(--wf-text) 70%, transparent); }
.wf-ex { color: color-mix(in srgb, var(--wf-text) 55%, transparent); font-family: 'Consolas', monospace; white-space: nowrap; }

/* 战甲外号分组 */
.wf-alias-sec { margin-bottom: 18px; }
.wf-alias-sec-h { font-size: 12px; font-weight: 900; letter-spacing: 1.5px; color: var(--wf-accent);
  text-transform: uppercase; margin-bottom: 6px; padding: 6px 10px;
  border-left: 3px solid var(--wf-accent); background: linear-gradient(90deg, color-mix(in srgb, var(--wf-accent) 14%, transparent), transparent); }
.wf-alias-tag { display: inline-block; margin: 2px 4px 2px 0; padding: 3px 9px;
  font-size: 11.5px; color: var(--wf-text); background: var(--wf-panel); border: 1px solid var(--wf-line); }

.wf-ref-empty { padding: 20px; text-align: center; color: color-mix(in srgb, var(--wf-text) 40%, transparent); font-size: 13px; }

.wf-grid, .wf-chain { display: none; }
</style>

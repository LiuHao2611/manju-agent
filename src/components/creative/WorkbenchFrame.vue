<script setup>
/**
 * 创意工坊 · 创作工作台（2026-10-18 迁移）
 *
 * 原自研 Workbench.vue 已整体下线，改为承载 WorkBuddy 本地版前端（官方构建产物）：
 *   - 静态页面：workbuddy_ui/app（index.html + assets + expert-marketplace + playbook）
 *   - 宿主服务：workbuddy_ui/server.py → http://127.0.0.1:8900（默认端口，WB_LOCAL_PORT 可覆盖）
 *   - 主服务（8099）提供 /api/workbuddy-ui/status 与 /ensure，未启动时按需拉起
 *
 * 为什么用 iframe：WorkBuddy 是独立构建的 React SPA，资源/路由/接口全以站点根为基准，
 * 无法并入 Vue 构建产物；iframe 是唯一能保持官方 DOM 与交互像素级一致的承载方式。
 */
import { ref, onMounted, onBeforeUnmount } from 'vue'

defineOptions({ name: 'CreativeWorkbenchFrame' })

const DEFAULT_URL = 'http://127.0.0.1:8900/app'

const appUrl = ref(DEFAULT_URL)
const ready = ref(false)
const loading = ref(false)
const error = ref('')
let retryTimer = null

function errText(e) {
  return e && e.message ? e.message : String(e)
}

async function fetchStatus() {
  const r = await fetch('/api/workbuddy-ui/status', { cache: 'no-store' })
  if (!r.ok) throw new Error('status HTTP ' + r.status)
  return await r.json()
}

async function ensureServer() {
  const r = await fetch('/api/workbuddy-ui/ensure', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: '{}',
  })
  const data = await r.json().catch(() => ({}))
  if (!r.ok || !data.running) {
    throw new Error(data.error || ('ensure HTTP ' + r.status))
  }
  return data
}

async function boot() {
  clearTimeout(retryTimer)
  error.value = ''
  loading.value = true
  let st = null
  try {
    st = await fetchStatus()
  } catch (e) {
    // 非 8099 托管场景（如 vite dev 5173）没有该端点：直接挂默认地址，由服务自身反馈
    if (/404/.test(errText(e))) {
      appUrl.value = DEFAULT_URL
      ready.value = true
      loading.value = false
      return
    }
  }
  try {
    if (st && st.running) {
      appUrl.value = st.app_url || DEFAULT_URL
      ready.value = true
      loading.value = false
      return
    }
    const data = await ensureServer()
    appUrl.value = data.app_url || (st && st.app_url) || DEFAULT_URL
    ready.value = true
    loading.value = false
  } catch (e) {
    loading.value = false
    error.value = errText(e)
    retryTimer = setTimeout(() => { if (!ready.value) boot() }, 5000)
  }
}

onMounted(boot)
onBeforeUnmount(() => clearTimeout(retryTimer))
</script>

<template>
  <div class="wb-frame">
    <iframe
      v-if="ready"
      :src="appUrl"
      class="wb-frame-iframe"
      title="WorkBuddy 工作台"
      allow="clipboard-read; clipboard-write; fullscreen; microphone; camera"
      referrerpolicy="no-referrer"
    />
    <div v-else class="wb-frame-state">
      <div v-if="loading" class="wb-frame-spinner" aria-hidden="true"></div>
      <div class="wb-frame-title">
        {{ loading ? '正在启动 WorkBuddy 工作台…' : '工作台服务未就绪' }}
      </div>
      <div v-if="!loading" class="wb-frame-desc">
        {{ error || '本地 WorkBuddy UI（127.0.0.1:8900）未运行。' }}
      </div>
      <button v-if="!loading" class="btn" @click="boot">重新启动</button>
      <code v-if="!loading" class="wb-frame-cmd">python workbuddy_ui/server.py</code>
    </div>
  </div>
</template>

<style scoped>
.wb-frame {
  flex: 1;
  min-height: 0;
  width: 100%;
  position: relative;
  display: flex;
  background: var(--c-obsidian, #0f1115);
}
.wb-frame-iframe {
  width: 100%;
  height: 100%;
  border: 0;
  display: block;
  background: #fff;
}
.wb-frame-state {
  flex: 1;
  min-height: 320px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  color: var(--txt);
  background: var(--c-raised, #1a1a22);
  border-radius: 12px;
  border: 1px dashed var(--c-border, #262630);
}
.wb-frame-title { font-size: 15px; font-weight: 700; }
.wb-frame-desc { font-size: 12px; color: var(--c-muted, #8a8a99); max-width: 520px; text-align: center; line-height: 1.6; padding: 0 20px; }
.wb-frame-cmd {
  font-size: 11px;
  color: var(--c-muted, #8a8a99);
  background: var(--c-soft, rgba(255, 255, 255, .05));
  border: 1px solid var(--c-border, #262630);
  border-radius: 6px;
  padding: 4px 10px;
}
.wb-frame-spinner {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  border: 2px solid rgba(138, 92, 255, .25);
  border-top-color: #8a5cff;
  animation: wb-spin .8s linear infinite;
}
@keyframes wb-spin { to { transform: rotate(360deg); } }
</style>

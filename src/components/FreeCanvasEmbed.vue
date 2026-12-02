<script setup>
// 自由画布 · 主项目内嵌页（2026-09-23 晚 2.0）
// 用户要求：内嵌页永远只展示「自由画布首页」（官方 SPA 项目列表页 /projects?fc=1）；
// 任何打开画布的操作（点项目卡片/新建项目/其它跳向 /canvas 的动作）→ 自动新页签全屏打开；
// 首页内嵌状态下 iframe 永远不能停留在画布（检测到 /canvas 立即回列表页）。
import { ref, onMounted, onBeforeUnmount } from 'vue'

const HOME_URL = '/projects?fc=1'
const iframeRef = ref(null)
let timer = null

// 打开自由画布首页（新页签）
const openHomeFull = () => {
  window.open('/free-canvas?project=360946133116448768', '_blank')
}

// 轮询 iframe 内 URL：一旦进入画布路由 → 新页签全屏打开 + iframe 立即重置回列表首页
const checkCanvasUrl = () => {
  try {
    const w = iframeRef.value?.contentWindow
    if (!w || !w.location) return
    const href = w.location.href || ''
    if (href.includes('/canvas')) {
      // 新页签打开画布（真实用户点击时 window.open 有手势，必然新标签全屏）
      window.open(href, '_blank')
      // iframe 立即回列表首页（永远不在内嵌态停留画布）
      const f = iframeRef.value
      if (f) f.src = HOME_URL
    }
  } catch (e) {
    // 跨域/瞬时异常忽略（同源 8099 正常情况下可读）
  }
}

onMounted(() => {
  timer = setInterval(checkCanvasUrl, 400)
})
onBeforeUnmount(() => {
  if (timer) clearInterval(timer)
})
</script>

<template>
  <div class="fc-embed-root">
    <div class="fc-embed-bar">
      <button class="fc-embed-back" @click="$router.push('/')">‹ 返回首页</button>
      <span class="fc-embed-title">自由画布</span>
      <span class="fc-embed-hint">官方 updream 前端 · 内嵌仅展示首页（项目列表）· 打开画布自动新页签全屏</span>
      <span class="fc-embed-spacer" />
      <button class="fc-embed-open" @click="openHomeFull">⛶ 打开自由画布（新页签）</button>
    </div>
    <iframe ref="iframeRef" :src="HOME_URL" class="fc-embed-frame" title="自由画布首页" />
  </div>
</template>

<style scoped>
.fc-embed-root {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: var(--bg, #0f1115);
}
.fc-embed-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 8px 14px;
  background: var(--panel, #1a1d24);
  border-bottom: 1px solid var(--line, rgba(255, 255, 255, 0.08));
  flex: none;
}
.fc-embed-back,
.fc-embed-open {
  border: 1px solid var(--line, rgba(255, 255, 255, 0.12));
  background: transparent;
  color: var(--text, #e8eaed);
  border-radius: 8px;
  padding: 5px 12px;
  font-size: 13px;
  cursor: pointer;
  white-space: nowrap;
  transition: background 0.15s ease;
}
.fc-embed-back:hover,
.fc-embed-open:hover {
  background: var(--line, rgba(255, 255, 255, 0.08));
}
.fc-embed-open {
  background: var(--pur, #7c5cff);
  border-color: transparent;
  color: #fff;
}
.fc-embed-open:hover {
  background: var(--pur2, #9375ff);
}
.fc-embed-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--text, #e8eaed);
  white-space: nowrap;
}
.fc-embed-hint {
  font-size: 12px;
  color: var(--text2, #9aa1ad);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.fc-embed-spacer {
  flex: 1;
}
.fc-embed-frame {
  flex: 1;
  min-height: 0;
  width: 100%;
  border: 0;
  background: #0a0a0a;
}
</style>

<script setup>
import { useRoute } from 'vue-router'
import { computed } from 'vue'
import SideBar from './components/SideBar.vue'
import TopBar from './components/TopBar.vue'
import DirectorOrb from './components/DirectorOrb.vue'
import HardwareMonitor from './components/HardwareMonitor.vue'
import P5Celebrate from './components/P5Celebrate.vue'
import ConfirmDialog from './components/ConfirmDialog.vue'
import LlmLogDrawer from './components/LlmLogDrawer.vue'
import { toastState } from './store'

// ============================================================================
// 页面切换过渡（纯 CSS 过渡 · 根治「路由内容 opacity 停在 0」黑屏）
// ----------------------------------------------------------------------------
// 背景：此前用 JS 钩子 + :css="false" 手动管理过渡（曾为修复 out-in + keep-alive
// 的「进场组件永不插入」bug）。该方案在本环境暴露新问题：enter 钩子设置的
// 内联 opacity 被 after-enter 清理后，若过渡未真正完成，computed opacity 会停在
// 0 —— 表现为「DOM 完整、JS 无错、截图全黑」（实测所有路由页面中招）。
//
// 修复：改用浏览器原生 CSS 过渡（name="p5-page"，移除 :css="false" 与全部 JS
// 钩子）。CSS 过渡由 Vue 在过渡结束后自动移除 enter-from/leave-to 类，元素必然
// 回到自然状态（opacity 1），不存在「停在中间态」的挂起路径。keep-alive 仍在
// transition 外层（缓存语义不变），默认同时模式不依赖离场完成，规避历史 bug。
// 主题差异（P5 异形斜切 / 夜城扫描线）由 style.css 的 .p5-page-* 规则接管。
// ============================================================================


const route = useRoute()
const showLlmDrawer = computed(() => route.path.startsWith('/projects/'))
const pid = computed(() => route.params.id || '')


// keep-alive 白名单（响应式 · 基于当前路由）：
// - 创作者三类工具页（始终缓存）：Txt2Img / Img2Img / Creative
// - 五阶段页（仅在 /projects/:id/* 时缓存，离开到项目中心主页 /projects 时清空缓存）：
//   AssetsPhase / PlanningPhase / FragmentEditorPhase / ProductionPhase / CanvasPhase
//
// 缓存机制说明（回答「缓存路径」）：
//   1. 数据载体：Vue 3 `<keep-alive>` 内存里的组件实例缓存（DOM+状态+已加载数据都在内存中）
//   2. 缓存键：组件 `defineOptions({ name })`（见各阶段组件首行）
//   3. 缓存作用域：当前项目内 `/projects/:id/*`；用户点侧栏「项目中心」回到 `/projects` 列表页，
//      `cachedViews` 立即把五个阶段名剔除 → keep-alive 检测到 name 不在 include 列表 → 销毁缓存实例 → 下次再进入该项目页面走全新挂载、重新拉取数据
//   4. 持久性：纯内存，刷新浏览器即清空（不写 localStorage/sessionStorage，符合侧栏 tab「刷新即重置」语义）
//   5. 跨项目保护：必须先回 /projects 才能切换项目；进入新项目即全新挂载，无 stale-data 风险
const TOOL_NAMES = ['Txt2Img', 'Img2Img', 'Creative']
const PHASE_NAMES = ['AssetsPhase', 'PlanningPhase', 'FragmentEditorPhase', 'ProductionPhase', 'CanvasPhase']

const cachedViews = computed(() => {
  const p = route.path
  // /projects/:id/*（含 ProjectEntry /projects/:id）→ 缓存五个阶段页
  if (p.startsWith('/projects/')) {
    return [...TOOL_NAMES, ...PHASE_NAMES]
  }
  // 其他（含 /projects 列表、首页 /、任务中心 /tasks、/settings 等）→ 不缓存阶段页
  return TOOL_NAMES
})
</script>

<template>
  <div id="app-shell">
    <SideBar :pid="pid" />
    <div class="app-right">
      <TopBar :pid="pid" />
      <main class="main">
        <router-view v-slot="{ Component }">
          <keep-alive :include="cachedViews" :max="5">
            <transition name="p5-page">
              <component :is="Component" />
            </transition>
          </keep-alive>
        </router-view>
      </main>
    </div>
    <div class="toast-wrap">
      <transition-group name="fade">
        <div v-if="toastState.msg" :key="toastState.msg" class="toast" :class="'toast-' + toastState.type">{{ toastState.msg }}</div>
      </transition-group>
    </div>
    <!-- 导演 Agent 悬浮球（仅在五个阶段页显示，组件内按路由自判） -->
    <DirectorOrb />
    <!-- 本地硬件占用实时悬浮球（全局，所有页面显示） -->
    <HardwareMonitor />
    <!-- P5 主题 · 任务完成予告状通知 + 星爆（仅 t-p5 激活时生效） -->
    <P5Celebrate />
    <!-- 全局自研确认弹窗（替代浏览器原生 confirm，支持点外部/Esc 关闭） -->
    <ConfirmDialog />
    <!-- 模型调用全量日志侧边栏（默认折叠不占位，后端执行/前端实时可视化） -->
    <LlmLogDrawer v-if="showLlmDrawer" />
  </div>
</template>

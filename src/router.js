import { createRouter, createWebHistory } from 'vue-router'
import ProjectsList from './components/ProjectsList.vue'
import Home from './components/Home.vue'
import TaskCenter from './components/TaskCenter.vue'
import BatchT2i from './components/BatchT2i.vue'
import ProjectFragmentEditor from './components/ProjectFragmentEditor.vue'
import MemoirDirectorBoard from './components/MemoirDirectorBoard.vue'
import MemoirList from './components/MemoirList.vue'
import Assets from './components/Assets.vue'
import ProjectEntry from './components/ProjectEntry.vue'
import Canvas from './components/Canvas.vue'
import Txt2Img from './components/Txt2Img.vue'
import Img2Img from './components/Img2Img.vue'
import Creative from './components/Creative.vue'
import GlobalAssets from './components/GlobalAssets.vue'
// [2026-09-23] 自由画布已由 web_app.py 直接托管官方 updream 画布前端（/free-canvas），旧 Vue 自研模块已迁移至 _deleted/ 标记删除
import ProjectPlanning from './components/ProjectPlanning.vue'
import ProductionStage from './components/ProductionStage.vue'
import LoraTrain from './components/LoraTrain.vue'
import History from './components/History.vue'
import Membership from './components/Membership.vue'
import MyData from './components/MyData.vue'
import Messages from './components/Messages.vue'
import Help from './components/Help.vue'
// 界面语言 v2 组件基线验收页（docs/design/ui/README.md 第 4 节）
import UiKit from './pages/UiKit.vue'
import V2Projects from './pages/V2Projects.vue'
import ScriptWorkbench from './pages/ScriptWorkbench.vue'
import StoryboardWorkbench from './pages/StoryboardWorkbench.vue'
import TimelineWorkbench from './pages/TimelineWorkbench.vue'
import GenerationWorkbench from './pages/GenerationWorkbench.vue'
import AudioWorkbench from './pages/AudioWorkbench.vue'
import AssetsWorkbench from './pages/AssetsWorkbench.vue'
import Logs from './components/Logs.vue'
import Settings from './components/Settings.vue'
import SystemManager from './components/SystemManager.vue'
import QQBridgePanel from './components/QQBridgePanel.vue'
import QQOfficialPanel from './components/QQOfficialPanel.vue'
import QQOfficialConsole from './components/QQOfficialConsole.vue'
import CustomPage from './pages/CustomPage/index.vue'
import FreeCanvasEmbed from './components/FreeCanvasEmbed.vue'
import ShadiaoHome from './components/ShadiaoHome.vue'
import { useModuleFlags } from './composables/useModuleFlags'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: Home },
    { path: '/projects', component: ProjectsList },
    { path: '/projects/:id/script', component: ScriptWorkbench },
    { path: '/projects/:id/storyboard', component: StoryboardWorkbench },
    { path: '/projects/:id/timeline', component: TimelineWorkbench },
    { path: '/projects/:id/generation', component: GenerationWorkbench },
    { path: '/projects/:id/audio', component: AudioWorkbench },
    { path: '/projects/:id/assets-v2', component: AssetsWorkbench },
    { path: '/tasks', component: TaskCenter },
    // 生图计划批量下发：跨切面工具页，与 /tasks 同级，不挂 moduleKey
    // （避免被业务模块灰度开关误杀：计划执行期间页面必须始终可达）
    { path: '/batch-t2i', component: BatchT2i },
    // 人生回忆录入口 → 打开示例回忆录项目
    { path: '/memoir', component: MemoirList, meta: { moduleKey: 'memoir' } },
    { path: '/txt2img', component: Txt2Img, meta: { moduleKey: 'creative' } },
    { path: '/img2img', component: Img2Img, meta: { moduleKey: 'creative' } },
    { path: '/creative', component: Creative, meta: { moduleKey: 'creative' } },
    { path: '/global-assets', component: GlobalAssets, meta: { moduleKey: 'assets' } },
    // [2026-09-23] 自由画布内嵌页（主项目内 iframe 官方画布；点「打开画布」才新页签全屏）
    { path: '/free-canvas-embed', component: FreeCanvasEmbed },
    // [2026-09-23] /free-canvas 已由 web_app.py 托管官方画布前端，Vue 路由不再接管（SideBar 走内嵌页）
    // 沙雕动画创作：旁路前端模块（纯手搓，零模型调用，V0.1 不挂 moduleKey 避免灰度误杀）
    { path: '/shadiao', component: ShadiaoHome },
    { path: '/lora-train', component: LoraTrain },
    { path: '/history', component: History },
    { path: '/membership', component: Membership },
    { path: '/my-data', component: MyData },
    { path: '/messages', component: Messages },
    { path: '/help', component: Help },
    { path: '/ui-kit', component: UiKit },
    { path: '/v2', component: V2Projects },
    { path: '/logs', component: Logs },
    { path: '/settings', component: Settings },
    { path: '/projects/:id/planning', component: ProjectPlanning, meta: { moduleKey: 'planning' } },
    { path: '/projects/:id/editor', component: ProjectFragmentEditor, meta: { moduleKey: 'fragment-editor' } },
    { path: '/projects/:id/production', component: ProductionStage, meta: { moduleKey: 'production' } },
    { path: '/projects/:id/assets', component: Assets, meta: { moduleKey: 'assets' } },
    { path: '/projects/:id/canvas', component: Canvas, meta: { moduleKey: 'canvas' } },
    // 服务与版本管理器
    { path: '/system', component: SystemManager },
    // QQ 机器人管理后台（桥接 qq_bridge 8080 配置接口，配置存于 qq_bridge/.env）
    { path: '/qq-bridge', component: QQBridgePanel },
    // QQ 官方机器人（第二个机器人：独立 APPID，与 NapCat 页面互不干扰）
    // 新版控制台：复用 SnowLuma WebUI 前端 + 本地适配层（8097），数据来自手机生产环境
    { path: '/qq-official', component: QQOfficialConsole },
    // 旧版控制台（自研 7 页签），保留可随时回退对比
    { path: '/qq-official-legacy', component: QQOfficialPanel },
    // 页面自定义（UI 沙盒 + 所见即所得编辑器；独立模块，不依赖业务模块开关）
    { path: '/custom-page', component: CustomPage },
    // 项目统一入口：按 current_phase 自动跳转到进行中阶段
    { path: '/projects/:id', component: ProjectEntry },
    { path: '/memoir/:id', component: MemoirDirectorBoard, meta: { moduleKey: 'memoir' } },
    { path: '/project/:id', redirect: (to) => ({ path: '/projects/' + to.params.id }) },
    { path: '/project/:id/memoir', redirect: (to) => ({ path: '/memoir/' + to.params.id }) },
    { path: '/:pathMatch(.*)*', component: Home },
  ],
})

export default router

// 导航守卫：拦截已停用的业务模块（运行时灰度开关 → 轻量回退）
let _flagsLoaded = false
router.beforeEach(async (to, from, next) => {
  const mk = to.meta && to.meta.moduleKey
  if (mk) {
    const fm = useModuleFlags()
    if (!_flagsLoaded) {
      _flagsLoaded = true
      await fm.loadFlags()
    }
    if (!fm.isEnabled(mk)) {
      return next({ path: '/system', query: { disabled: mk } })
    }
  }
  next()
})

// 阶段记忆守卫：进入项目内任一阶段页时，记录"上次进入的阶段"。
// 首次打开项目（无记录）→ ProjectEntry 跳 P1；之后每次打开 → 跳上次阶段。
const STAGE_BY_SUBPATH = {
  assets: 1,
  planning: 2,
  editor: 3,
  production: 4,
  canvas: 5,
}
router.afterEach((to) => {
  const m = to.path.match(/^\/projects\/([^/]+)\/(assets|planning|editor|production|canvas)\/?$/)
  if (m) {
    try {
      localStorage.setItem('manju_last_stage_' + m[1], String(STAGE_BY_SUBPATH[m[2]]))
    } catch (e) { /* localStorage 不可用时静默 */ }
  }
})


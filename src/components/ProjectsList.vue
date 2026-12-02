<script setup>
import { ref, computed, onMounted } from 'vue'
import { Search, Plus } from '@element-plus/icons-vue'
import { useConfirm } from '../composables/useConfirm'
import { usePersistedState } from '../composables/usePersist'
import { useRouter } from 'vue-router'
import {
  listProjects, createProject, createSegment, deleteProject, fmtTime, coverStyle,
  STATUS_TXT,
} from '../api'
import { toast } from '../store'
import { mockHome } from '../mock'

const router = useRouter()

const projects = ref([])
const loading = ref(false)

// 顶部筛选组 / 时间组（统一 pill 选项卡语言，与项目全局 tabs 一致）
const filters = [
  { key: 'all', label: '全部' },
  { key: 'short', label: '短剧' },
  { key: 'memoir', label: '回忆录' },
  { key: 'fav', label: '收藏' },
  { key: 'draft', label: '草稿' },
]
const dates = [
  { key: 'today', label: '今天' },
  { key: 'week', label: '最近7天' },
  { key: 'all', label: '全部时间' },
]

// 全局操作记忆：筛选/时间/搜索/排序/视图模式 刷新不丢失
const ui = usePersistedState('wn_project_list_ui', {
  filter: 'all',
  dateFilter: 'all',
  search: '',
  sortBy: 'recent',
  viewMode: 'grid',
})
const favorites = ref(new Set(JSON.parse(localStorage.getItem('wn_fav') || '[]')))

const inferType = (p) => (p.project_type === 'memoir' ? 'memoir' : 'short')

const adaptProject = (p) => ({
  id: p.project_id,
  title: p.name,
  type: inferType(p),
  status: p.is_draft ? 'draft' : 'done',
  scene_count: p.progress || 0,
  created_at: (p.created_at || 0) * 1000,
  updated_at: (p.updated_at || 0) * 1000,
  raw: p,
})

const load = async () => {
  loading.value = true
  try {
    const data = await listProjects({ limit: 100 })
    if (Array.isArray(data) && data.length) {
      projects.value = data.map(adaptProject)
      loading.value = false
      return
    }
  } catch (e) {
    console.warn('project list backend failed, fallback to mock', e.message)
  }
  projects.value = (mockHome.recent || []).map((p) => ({ ...p, type: inferType(p) }))
  loading.value = false
}

// ---------- 新建项目弹窗 ----------
const createVisible = ref(false)
const createLoading = ref(false)
const createFormRef = ref(null)

const form = ref({
  name: '',
  description: '',
  ratio: '16:9',
})

const formRules = {
  name: [{ required: true, message: '请输入项目名称', trigger: 'blur' }],
}

const resetForm = () => {
  form.value.name = ''
  form.value.description = ''
  form.value.ratio = '16:9'
}

const onOpenCreate = () => {
  resetForm()
  createVisible.value = true
}

const onCreateProject = async () => {
  const valid = await createFormRef.value.validate().catch(() => false)
  if (!valid) return
  createLoading.value = true
  try {
    const p = await createProject({
      name: form.value.name.trim() || '未命名项目',
      description: form.value.description,
      project_type: 'short_drama',
      ratio: form.value.ratio,
      resolution: '720p',
      preset_id: 'flash-long',
      is_draft: 1,
    })

    // 同步创建首个片段，将项目中心核心参数提前落库
    try {
      await createSegment(p.project_id, {
        title: '片段一',
        duration: 12,
        resolution: '720p',
        ratio: form.value.ratio,
        audio_enabled: 1,
        asset_humanize: 1,
        return_last_frame: 0,
        shot_count: 3,
      })
    } catch (segErr) {
      console.warn('auto create segment failed', segErr)
    }

    createVisible.value = false
    toast('项目创建成功')
    router.push('/projects/' + p.project_id)
  } catch (e) {
    toast('创建失败: ' + (e.message || e))
  } finally {
    createLoading.value = false
  }
}

const open = (id) => router.push('/projects/' + id)
const onDelete = async (p) => {
  const confirm = useConfirm().open
  if (!await confirm({ title: '删除项目', message: '确定删除项目「' + p.title + '」？', danger: true })) return
  try {
    await deleteProject(p.id)
    toast('已删除')
    load()
  } catch (e) {
    toast('删除失败: ' + (e.message || e))
  }
}
const toggleFav = (p) => {
  const s = favorites.value
  if (s.has(p.id)) s.delete(p.id); else s.add(p.id)
  favorites.value = new Set(s)
  localStorage.setItem('wn_fav', JSON.stringify([...s]))
  toast(s.has(p.id) ? '已收藏' : '已取消收藏')
}

const DAY_MS = 24 * 60 * 60 * 1000
const nowMs = () => Date.now()
const startOfTodayMs = () => {
  const d = new Date()
  d.setHours(0, 0, 0, 0)
  return d.getTime()
}

const filtered = computed(() => {
  let list = projects.value
  if (ui.filter === 'short') list = list.filter((p) => p.type === 'short')
  else if (ui.filter === 'memoir') list = list.filter((p) => p.type === 'memoir')
  else if (ui.filter === 'fav') list = list.filter((p) => favorites.value.has(p.id))
  else if (ui.filter === 'draft') list = list.filter((p) => (p.status || 'draft') === 'draft')

  if (ui.dateFilter === 'today') {
    const start = startOfTodayMs()
    list = list.filter((p) => (p.updated_at || 0) >= start || (p.created_at || 0) >= start)
  } else if (ui.dateFilter === 'week') {
    const start = nowMs() - 7 * DAY_MS
    list = list.filter((p) => (p.updated_at || 0) >= start || (p.created_at || 0) >= start)
  }

  if (ui.search.trim()) {
    const q = ui.search.trim().toLowerCase()
    list = list.filter((p) => (p.title || '').toLowerCase().includes(q))
  }
  list = [...list]
  if (ui.sortBy === 'name') list.sort((a, b) => (a.title || '').localeCompare(b.title || '', 'zh'))
  else if (ui.sortBy === 'progress') list.sort((a, b) => (b.scene_count || 0) - (a.scene_count || 0))
  else list.sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0))
  return list
})

onMounted(load)
</script>

<template>
  <div class="pc-page">
    <!-- 顶部：标题 + 新建 -->
    <header class="pc-head">
      <div class="pc-head__left">
        <h1 class="pc-title">我的项目</h1>
        <p class="pc-sub">本地离线 · 免费 AI 漫剧生成工作台</p>
      </div>
      <button class="btn pc-new" @click="onOpenCreate">
        <el-icon><Plus /></el-icon><span>新建项目</span>
      </button>
    </header>

    <!-- 工具栏：筛选 / 时间 / 搜索 / 排序 / 视图 -->
    <div class="pc-toolbar">
      <div class="pc-toolbar__left">
        <div class="pc-tabs">
          <button v-for="t in filters" :key="t.key" class="pc-tab" :class="{ active: ui.filter === t.key }" @click="ui.filter = t.key">{{ t.label }}</button>
        </div>
        <div class="pc-tabs pc-tabs--sub">
          <button v-for="d in dates" :key="d.key" class="pc-tab" :class="{ active: ui.dateFilter === d.key }" @click="ui.dateFilter = d.key">{{ d.label }}</button>
        </div>
      </div>
      <div class="pc-toolbar__right">
        <el-input v-model="ui.search" class="pc-search" placeholder="搜索项目名…" clearable :prefix-icon="Search" />
        <el-select v-model="ui.sortBy" class="pc-sort" placeholder="排序">
          <el-option label="最近" value="recent" />
          <el-option label="名称" value="name" />
          <el-option label="进度" value="progress" />
        </el-select>
        <div class="pc-tabs">
          <button class="pc-tab" :class="{ active: ui.viewMode === 'grid' }" @click="ui.viewMode = 'grid'">▦ 网格</button>
          <button class="pc-tab" :class="{ active: ui.viewMode === 'list' }" @click="ui.viewMode = 'list'">☰ 列表</button>
        </div>
      </div>
    </div>

    <!-- 加载中 -->
    <div v-if="loading" class="pc-loading">
      <div class="spinner" />
      <p>正在加载项目…</p>
    </div>

    <!-- 网格视图 -->
    <div v-else-if="ui.viewMode === 'grid' && filtered.length" class="pc-grid">
      <article v-for="p in filtered" :key="p.id" class="pc-card" @click="open(p.id)">
        <div class="pc-card__cover" :style="coverStyle(p.id)">
          <span class="pc-card__type">{{ p.type === 'memoir' ? '回忆录' : '短剧' }}</span>
          <span class="pc-card__badge" :class="p.status">{{ STATUS_TXT[p.status] || '草稿' }}</span>
          <button class="pc-card__fav" :class="{ on: favorites.has(p.id) }" :title="favorites.has(p.id) ? '取消收藏' : '收藏'" @click.stop="toggleFav(p)">★</button>
          <div class="pc-card__open">打开项目 →</div>
        </div>
        <div class="pc-card__body">
          <h3 class="pc-card__title">{{ p.title }}</h3>
          <div class="pc-card__meta">
            <span>{{ p.scene_count }} 镜头</span>
            <span>{{ fmtTime(p.updated_at) }}</span>
          </div>
        </div>
      </article>
    </div>

    <!-- 列表视图 -->
    <div v-else-if="ui.viewMode === 'list' && filtered.length" class="pc-list">
      <div v-for="p in filtered" :key="p.id" class="pc-row" @click="open(p.id)">
        <div class="pc-row__thumb" :style="coverStyle(p.id)">{{ p.title.slice(0, 1) }}</div>
        <div class="pc-row__info">
          <div class="pc-row__title">{{ p.title }}</div>
          <div class="pc-row__meta">{{ p.type === 'memoir' ? '回忆录' : '短剧' }} · {{ p.scene_count }} 镜头 · {{ fmtTime(p.updated_at) }}</div>
        </div>
        <span class="pc-row__status" :class="p.status">{{ STATUS_TXT[p.status] || '草稿' }}</span>
        <button class="pc-row__del" @click.stop="onDelete(p)">删除</button>
      </div>
    </div>

    <!-- 空状态 -->
    <div v-else class="pc-empty">
      <div class="pc-empty__icon">📁</div>
      <p class="pc-empty__title">暂无项目</p>
      <p class="pc-empty__sub">创建一个新的短剧或回忆录，开始你的 AI 漫剧之旅</p>
      <button class="btn" @click="onOpenCreate">＋ 新建项目</button>
    </div>

    <!-- 新建项目弹窗 -->
    <el-dialog
      v-model="createVisible"
      title="新建项目"
      width="520"
      :close-on-click-modal="false"
      destroy-on-close
      align-center
      append-to-body
      class="create-dialog"
    >
      <el-form ref="createFormRef" :model="form" :rules="formRules" label-position="top" class="create-form">
        <el-form-item label="项目名称" prop="name">
          <el-input v-model="form.name" placeholder="给项目起个名字" maxlength="40" show-word-limit clearable />
        </el-form-item>
        <el-form-item label="项目描述（选填）">
          <el-input v-model="form.description" type="textarea" :rows="2" placeholder="一句话描述这部作品" />
        </el-form-item>
        <el-form-item label="画面比例">
          <el-select v-model="form.ratio" style="width: 100%">
            <el-option label="16:9 横屏" value="16:9" />
            <el-option label="9:16 竖屏" value="9:16" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="createVisible = false">取消</el-button>
          <el-button type="primary" :loading="createLoading" @click="onCreateProject">立即创建</el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
/* 容器 + 环境光背景（沿用项目全局 ambient 风格，全 token 化） */
.pc-page { position: relative; min-height: 100%; padding: 22px 26px 28px; }
.pc-page::before {
  content: "";
  position: fixed;
  inset: 0;
  pointer-events: none;
  z-index: 0;
  background:
    radial-gradient(ellipse 80% 50% at 15% 10%, rgba(138, 92, 255, .08), transparent 55%),
    radial-gradient(ellipse 60% 40% at 85% 90%, rgba(77, 159, 255, .06), transparent 50%),
    radial-gradient(ellipse 50% 30% at 50% 0%, rgba(201, 168, 108, .04), transparent 45%);
}

/* ---- 顶部 ---- */
.pc-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin: 0 0 18px;
  padding: 0 0 16px;
  border-bottom: 1px solid var(--line);
}
.pc-title { margin: 0 0 6px; font-size: 22px; font-weight: 800; color: var(--txt); letter-spacing: .02em; }
.pc-sub { margin: 0; font-size: 13px; color: var(--sub); }
.pc-new { height: 40px; padding: 0 20px; }

/* ---- 工具栏 ---- */
.pc-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 14px; margin-bottom: 20px; flex-wrap: wrap; }
.pc-toolbar__left, .pc-toolbar__right { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }

/* pill 选项卡（与项目全局 tabs 语言一致：active 用 --pur 填充） */
.pc-tabs { display: inline-flex; gap: 4px; padding: 4px; background: var(--card-2); border: 1px solid var(--line); border-radius: 12px; }
.pc-tab {
  padding: 7px 16px;
  border: 0;
  background: transparent;
  border-radius: 9px;
  font-size: 13px;
  font-weight: 600;
  color: var(--sub);
  cursor: pointer;
  transition: all .2s ease;
  white-space: nowrap;
}
.pc-tab:hover:not(.active) { color: var(--txt); }
.pc-tab.active { color: #fff; background: var(--pur); box-shadow: 0 2px 8px rgba(0, 0, 0, .25); }
.pc-tabs--sub { padding: 3px; }
.pc-tabs--sub .pc-tab { padding: 5px 12px; font-size: 12px; }

/* 搜索 / 排序（Element Plus 控件，自动深浅色适配） */
.pc-search { width: 200px; }
.pc-sort { width: 120px; }

/* ---- 网格卡片（玻璃拟态） ---- */
.pc-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 18px; }
.pc-card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 16px;
  overflow: hidden;
  cursor: pointer;
  transition: transform .18s ease, border-color .18s, box-shadow .18s;
}
.pc-card:hover { transform: translateY(-4px); border-color: var(--pur); box-shadow: 0 14px 32px rgba(0, 0, 0, .22); }
.pc-card__cover { position: relative; height: 140px; display: flex; align-items: center; justify-content: center; }
.pc-card__type {
  position: absolute; top: 10px; left: 10px;
  padding: 3px 10px; border-radius: 999px;
  font-size: 11px; font-weight: 700; color: #fff;
  background: rgba(0, 0, 0, .45); backdrop-filter: blur(4px);
}
.pc-card__badge {
  position: absolute; top: 10px; right: 10px;
  padding: 3px 10px; border-radius: 999px;
  font-size: 11px; font-weight: 700; color: var(--sub);
  background: rgba(0, 0, 0, .5); backdrop-filter: blur(4px);
}
.pc-card__badge.done { color: var(--green); }
.pc-card__badge.rendering { color: var(--blue); }
.pc-card__fav {
  position: absolute; bottom: 10px; right: 10px;
  width: 32px; height: 32px; border-radius: 50%;
  border: 1px solid rgba(255, 255, 255, .15);
  background: rgba(0, 0, 0, .4); color: var(--sub);
  font-size: 16px; cursor: pointer;
  display: flex; align-items: center; justify-content: center;
  transition: all .15s ease;
}
.pc-card__fav:hover { color: var(--warn); border-color: var(--warn); transform: scale(1.08); }
.pc-card__fav.on { color: var(--warn); border-color: var(--warn); }
.pc-card__open {
  position: absolute; inset: auto 0 0 0;
  padding: 10px; text-align: center;
  font-size: 13px; font-weight: 700; color: #fff;
  background: linear-gradient(to top, rgba(0, 0, 0, .55), transparent);
  opacity: 0; transform: translateY(8px);
  transition: all .2s ease;
}
.pc-card:hover .pc-card__open { opacity: 1; transform: translateY(0); }
.pc-card__body { padding: 14px 16px; }
.pc-card__title { margin: 0 0 6px; font-size: 15px; font-weight: 700; color: var(--txt); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.pc-card__meta { display: flex; justify-content: space-between; font-size: 12px; color: var(--sub); }

/* ---- 列表视图 ---- */
.pc-list { display: flex; flex-direction: column; gap: 10px; }
.pc-row {
  display: flex; align-items: center; gap: 14px;
  background: var(--card); border: 1px solid var(--line);
  border-radius: 12px; padding: 12px 16px;
  cursor: pointer; transition: all .18s ease;
}
.pc-row:hover { border-color: var(--pur); transform: translateY(-2px); box-shadow: 0 6px 18px rgba(0, 0, 0, .14); }
.pc-row__thumb { width: 48px; height: 48px; border-radius: 10px; display: flex; align-items: center; justify-content: center; font-weight: 800; color: #fff; font-size: 18px; flex-shrink: 0; }
.pc-row__info { flex: 1; min-width: 0; }
.pc-row__title { font-size: 14px; font-weight: 700; color: var(--txt); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.pc-row__meta { font-size: 12px; color: var(--sub); margin-top: 3px; }
.pc-row__status { font-size: 12px; font-weight: 700; color: var(--sub); flex-shrink: 0; }
.pc-row__status.done { color: var(--green); }
.pc-row__del {
  background: transparent; border: 1px solid var(--line); color: var(--sub);
  border-radius: 8px; padding: 5px 12px; font-size: 12px; cursor: pointer;
  transition: all .15s ease; flex-shrink: 0;
}
.pc-row__del:hover { border-color: var(--pink); color: var(--pink); background: rgba(255, 77, 141, .08); }

/* ---- 空状态 ---- */
.pc-empty { text-align: center; padding: 70px 20px; color: var(--sub); }
.pc-empty__icon { font-size: 48px; opacity: .5; margin-bottom: 12px; }
.pc-empty__title { font-size: 17px; font-weight: 700; color: var(--txt); margin: 0 0 6px; }
.pc-empty__sub { font-size: 13px; margin: 0 0 18px; }

/* ---- 加载 ---- */
.pc-loading { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 14px; padding: 90px 0; }
.pc-loading p { color: var(--sub); font-size: 13px; margin: 0; }
.spinner { width: 38px; height: 38px; border: 4px solid var(--line); border-top-color: var(--pur); border-radius: 50%; animation: pc-spin .8s linear infinite; }
@keyframes pc-spin { to { transform: rotate(360deg); } }

/* ---- 新建项目弹窗（Element Plus，token 化保证深浅色） ---- */
:global(.create-dialog) { --el-dialog-bg-color: var(--card); --el-dialog-border-radius: 16px; }
:global(.create-dialog .el-dialog__header) { margin-right: 0; padding: 20px 24px 12px; border-bottom: 1px solid var(--line); }
:global(.create-dialog .el-dialog__title) { color: var(--txt); font-weight: 700; font-size: 16px; }
:global(.create-dialog .el-dialog__body) { padding: 20px 24px 8px; }
:global(.create-dialog .el-dialog__footer) { padding: 12px 24px 20px; border-top: 1px solid var(--line); }
:global(.create-dialog .el-form-item__label) { color: var(--sub); font-size: 12px; padding-bottom: 4px; }
.dialog-footer { display: flex; justify-content: flex-end; gap: 10px; }
</style>

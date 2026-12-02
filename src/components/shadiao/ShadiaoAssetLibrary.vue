<script setup>
// 素材库（设计文档 §3.2）：12 大类竖向分类栏 + 搜索 + 标签/授权/收藏筛选 + 卡片网格 + 统计条 + 详情/导入
// 性能版：分页（每页48）+ 局部滚动容器 + 音频/GIF 卡片内预览
import { ref, computed, watch } from 'vue'
import { useConfirm } from '../../composables/useConfirm'
import {
  shadiaoAllAssets, shadiaoFavs, toggleFav, refreshUsedCount,
  copyText, LICENSE_OPTIONS,
} from '../../composables/useShadiaoData'
import { SHADIAO_CATEGORIES } from '../../data/shadiaoAssets'
import ShadiaoAssetCard from './ShadiaoAssetCard.vue'
import ShadiaoAssetDetailDrawer from './ShadiaoAssetDetailDrawer.vue'
import ShadiaoImportDrawer from './ShadiaoImportDrawer.vue'

const confirm = useConfirm()

const activeCat = ref('all')
const search = ref('')
const tagSel = ref('')
const licSel = ref('')
const favOnly = ref(false)
const showLearning = ref(true)
const detailAsset = ref(null)
const importOpen = ref(false)

const catTabs = computed(() => {
  const counts = {}
  shadiaoAllAssets.value.forEach((a) => { counts[a.category] = (counts[a.category] || 0) + 1 })
  return [{ key: 'all', label: '全部', icon: '🗂', hint: '全部分类' }, ...SHADIAO_CATEGORIES.map((c) => ({ ...c, count: counts[c.key] || 0 }))]
})

const allTags = computed(() => {
  const s = new Set()
  shadiaoAllAssets.value.forEach((a) => (Array.isArray(a.tags) ? a.tags : []).forEach((t) => s.add(t)))
  return [...s].sort()
})

const filtered = computed(() => {
  const q = search.value.trim().toLowerCase()
  return shadiaoAllAssets.value.filter((a) => {
    if (activeCat.value !== 'all' && a.category !== activeCat.value) return false
    if (tagSel.value && !(Array.isArray(a.tags) ? a.tags : []).includes(tagSel.value)) return false
    if (licSel.value && a.license !== licSel.value) return false
    if (favOnly.value && !shadiaoFavs.ids.includes(a.id)) return false
    if (!showLearning.value && a.license === 'learning-only') return false
    if (q) {
      const tg = Array.isArray(a.tags) ? a.tags : []
      const hay = `${a.name} ${a.id} ${tg.join(' ')}`.toLowerCase()
      if (!hay.includes(q)) return false
    }
    return true
  })
})

// ---- 分页（性能核心：全量 3600+ 只渲染当前页 48 张；必须在 filtered 之后定义） ----
const PAGE_SIZE = 48
const page = ref(1)
const totalPages = computed(() => Math.max(1, Math.ceil(filtered.value.length / PAGE_SIZE)))
const paged = computed(() => {
  const start = (page.value - 1) * PAGE_SIZE
  return filtered.value.slice(start, start + PAGE_SIZE)
})
watch([activeCat, search, tagSel, licSel, favOnly, showLearning], () => { page.value = 1 })
watch(totalPages, (tp) => { if (page.value > tp) page.value = tp })

const stat = computed(() => {
  const total = shadiaoAllAssets.value.length
  const user = shadiaoAllAssets.value.filter((a) => a.isUser).length
  const fx = shadiaoAllAssets.value.filter((a) => (Array.isArray(a.tags) ? a.tags : []).includes('fx-打斗')).length
  const shown = filtered.value.length
  return { total, user, fx, shown }
})

// 事件委托（capture）：初次挂载时元素监听器可能失效，捕获阶段必达
function onAnyInput(e) {
  const t = e.target
  if (t && t.classList && t.classList.contains('sd-search')) {
    search.value = t.value
  }
}

async function onCopy(asset) {
  const ok = await copyText('@' + asset.name)
  if (ok) await confirm.alertInfo({ title: '已复制', message: `已复制 @${asset.name}，可粘贴到分镜表格。` })
  else await confirm.alertError({ title: '复制失败', message: '剪贴板不可用，请手动复制。' })
}

function onFav(asset) { toggleFav(asset.id) }

function openImport() { importOpen.value = true }
function onImported() { refreshUsedCount() }

function goPage(p) { if (p >= 1 && p <= totalPages.value) page.value = p }
</script>

<template>
  <div class="sd-library" @input.capture="onAnyInput">
    <!-- 统计条 -->
    <div class="sd-statbar">
      <span>共 {{ stat.total }} 项素材</span>
      <span>· 用户已登记 {{ stat.user }}</span>
      <span>· 特效套件 {{ stat.fx }}</span>
      <span>· 当前显示 {{ stat.shown }}</span>
      <span class="sd-stat-note">分页每页 {{ PAGE_SIZE }} 张 · 真实角色已在「角色模板」分类</span>
    </div>

    <div class="sd-lib-body">
      <!-- 左侧分类栏 -->
      <aside class="sd-cats">
        <button v-for="c in catTabs" :key="c.key" class="sd-cat" :class="{ active: activeCat === c.key }" :title="c.hint" @click="activeCat = c.key">
          <span class="sd-cat-ic">{{ c.icon }}</span>
          <span class="sd-cat-lb">{{ c.label }}</span>
          <span v-if="c.count !== undefined" class="sd-cat-n">{{ c.count }}</span>
        </button>
        <div class="sd-cat-spacer"></div>
        <button class="sd-cat add" @click="openImport">＋ 登记素材</button>
      </aside>

      <!-- 右侧：工具条 + 网格（局部滚动容器） -->
      <div class="sd-main">
        <div class="sd-toolbar">
          <input class="sd-search" placeholder="搜索名称 / ID / 标签…" :value="search" @input="search = $event.target.value" @keyup="search = $event.target.value" />
          <el-select v-model="tagSel" placeholder="标签筛选" clearable style="width:150px">
            <el-option v-for="t in allTags" :key="t" :value="t" :label="t" />
          </el-select>
          <el-select v-model="licSel" placeholder="授权类型" clearable style="width:140px">
            <el-option v-for="o in LICENSE_OPTIONS" :key="o.value" :value="o.value" :label="o.label" />
          </el-select>
          <button class="sd-tbtn" :class="{ active: favOnly }" @click="favOnly = !favOnly">⭐ 收藏</button>
          <button class="sd-tbtn" @click="showLearning = !showLearning">仅学习素材 {{ showLearning ? '显示中' : '隐藏' }}</button>
        </div>

        <div class="sd-scroll">
          <div v-if="paged.length" class="sd-grid">
            <ShadiaoAssetCard
              v-for="a in paged" :key="a.id" :asset="a"
              :fav="shadiaoFavs.ids.includes(a.id)"
              @preview="detailAsset = a" @copy="onCopy(a)" @fav="onFav(a)"
            />
          </div>
          <div v-else class="sd-empty">
            <div class="sd-empty-ic">🔍</div>
            <div>没有匹配的素材</div>
            <div class="sd-empty-sub">试试换关键词 / 清空筛选；或「登记素材」加入新素材</div>
            <div class="sd-empty-ch">
              <span>去渠道清单收集（CC0 / 可商用 / 自制）：</span>
              <a href="https://github.com/twitter/twemoji" target="_blank" rel="noopener">Twemoji（CC-BY 4.0 表情）</a>
              <a href="https://openmoji.org/" target="_blank" rel="noopener">OpenMoji（CC BY-SA 4.0）</a>
              <a href="https://kenney.nl/assets" target="_blank" rel="noopener">Kenney（CC0 游戏素材）</a>
              <a href="https://openclipart.org/" target="_blank" rel="noopener">Openclipart（CC0）</a>
              <a href="https://opengameart.org/" target="_blank" rel="noopener">OpenGameArt</a>
            </div>
          </div>
        </div>

        <!-- 分页条 -->
        <div class="sd-pager">
          <button class="sd-pg" :disabled="page <= 1" @click="goPage(page - 1)">‹ 上一页</button>
          <span class="sd-pg-info">第 {{ page }} / {{ totalPages }} 页 · 每页 {{ PAGE_SIZE }} 张</span>
          <button class="sd-pg" :disabled="page >= totalPages" @click="goPage(page + 1)">下一页 ›</button>
        </div>
      </div>
    </div>

    <ShadiaoAssetDetailDrawer :asset="detailAsset" @close="detailAsset = null" />
    <ShadiaoImportDrawer v-model="importOpen" @added="onImported" />
  </div>
</template>

<style scoped>
.sd-library { display: flex; flex-direction: column; gap: 10px; }
.sd-statbar { font-size: 12px; color: var(--sub); padding: 6px 12px; background: var(--panel); border: 1px solid var(--line); border-radius: 10px; }
.sd-stat-note { opacity: .75; margin-left: 8px; }
.sd-lib-body { display: flex; gap: 12px; height: calc(100vh - 300px); min-height: 420px; }
.sd-cats { width: 150px; flex-shrink: 0; display: flex; flex-direction: column; gap: 2px; background: var(--panel); border: 1px solid var(--line); border-radius: 12px; padding: 8px; overflow-y: auto; }
.sd-cat { display: flex; align-items: center; gap: 8px; padding: 7px 9px; border: none; background: transparent; color: var(--txt); border-radius: 8px; cursor: pointer; font-size: 13px; text-align: left; }
.sd-cat:hover { background: rgba(138, 92, 255, .1); }
.sd-cat.active { background: var(--grad); color: #fff; }
.sd-cat-ic { font-size: 15px; }
.sd-cat-lb { flex: 1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.sd-cat-n { font-size: 11px; color: var(--sub); background: rgba(139, 147, 167, .15); border-radius: 8px; padding: 0 6px; }
.sd-cat.active .sd-cat-n { color: #fff; background: rgba(255, 255, 255, .2); }
.sd-cat-spacer { flex: 1; }
.sd-cat.add { border-top: 1px dashed var(--line); margin-top: 6px; padding-top: 9px; color: var(--pink); }
.sd-main { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.sd-toolbar { display: flex; gap: 8px; margin-bottom: 12px; flex-wrap: wrap; }
.sd-search { height: 32px; padding: 0 12px; border-radius: 8px; border: 1px solid var(--line); background: var(--panel); color: var(--txt); font-size: 13px; outline: none; width: 220px; box-sizing: border-box; }
.sd-search:focus { border-color: var(--pink); }
.sd-search::placeholder { color: var(--sub); }
.sd-tbtn { background: var(--panel); border: 1px solid var(--line); color: var(--sub); border-radius: 8px; padding: 4px 12px; font-size: 12px; cursor: pointer; }
.sd-tbtn.active { color: var(--warn); border-color: var(--warn); }
/* 局部滚动容器：素材多时只滚网格区，页面稳定不卡 */
.sd-scroll { flex: 1; min-height: 0; overflow-y: auto; padding-right: 6px; }
.sd-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(168px, 1fr)); gap: 12px; }
.sd-pager { display: flex; align-items: center; justify-content: center; gap: 14px; margin-top: 12px; padding: 8px 0; }
.sd-pg { background: var(--panel); border: 1px solid var(--line); color: var(--txt); border-radius: 8px; padding: 5px 14px; font-size: 12px; cursor: pointer; }
.sd-pg:disabled { opacity: .4; cursor: not-allowed; }
.sd-pg-info { font-size: 12px; color: var(--sub); }
.sd-empty { text-align: center; padding: 80px 0; color: var(--sub); }
.sd-empty-ic { font-size: 44px; margin-bottom: 8px; }
.sd-empty-sub { font-size: 12px; opacity: .8; margin-top: 4px; }
.sd-empty-ch { margin-top: 14px; font-size: 12px; line-height: 1.9; }
.sd-empty-ch span { opacity: .7; margin-right: 4px; }
.sd-empty-ch a { color: var(--pink); text-decoration: none; margin: 0 6px; white-space: nowrap; }
.sd-empty-ch a:hover { text-decoration: underline; }
</style>

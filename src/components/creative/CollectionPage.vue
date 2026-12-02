<template>
  <div class="col-page">
    <div class="col-tabs">
      <div class="col-tab" :class="{ active: tab === 'collection' }" @click="tab = 'collection'; load()">灵感收藏</div>
      <div class="col-tab" :class="{ active: tab === 'recipe' }" @click="tab = 'recipe'; loadRecipes()">我的配方</div>
    </div>

    <!-- 灵感收藏 -->
    <div v-show="tab === 'collection'" class="col-body">
      <div v-if="loading" class="muted">加载中…</div>
      <div v-else-if="!items.length" class="empty">
        暂无收藏。在创作工作台「成品区 / 节点」点【收藏到灵感】，灵感会落到这里，可带词条来源落入项目。
      </div>
      <div v-else class="col-list">
        <div v-for="it in items" :key="it.item_id" class="col-card">
          <div class="col-head">
            <span class="col-type">{{ it.item_type }}</span>
            <span v-if="it.project_id" class="col-inproj">已落项目 · {{ it.purpose || '未指定用途' }}</span>
            <span class="col-time">{{ fmt(it.created_at) }}</span>
          </div>
          <div class="col-zh">{{ it.content?.zh || it.content?.title || it.content?.prompt_zh || '（无标题）' }}</div>
          <div class="col-en">{{ it.content?.en || it.content?.prompt_en || it.content?.en_prompt || '' }}</div>
          <div v-if="it.origin_tags?.length" class="col-tags">
            <span v-for="t in it.origin_tags" :key="t.zh" class="ctag">{{ t.zh }}</span>
          </div>
          <div class="col-actions">
            <button class="btn sm" :disabled="!!it.project_id" @click="openFall(it)">落入项目</button>
            <button class="btn sm danger" @click="delItem(it)">删除</button>
          </div>
        </div>
      </div>
    </div>

    <!-- 我的配方 -->
    <div v-show="tab === 'recipe'" class="col-body">
      <div class="recipe-new">
        <el-input v-model="recipeName" placeholder="配方名称" style="width:200px" />
        <el-input v-model="recipeNote" placeholder="说明（可选）" style="width:240px" />
        <button class="btn sm pink" :disabled="!recipeName.trim()" @click="saveRecipe">保存配方</button>
      </div>
      <div v-if="!recipes.length" class="empty">暂无配方。</div>
      <div v-else class="col-list">
        <div v-for="r in recipes" :key="r.recipe_id" class="col-card">
          <div class="col-head"><span class="col-type">配方</span><span class="col-time">{{ fmt(r.created_at) }}</span></div>
          <div class="col-zh">{{ r.name }}</div>
          <div class="col-en">{{ r.note }}</div>
          <div v-if="r.tag_ids?.length" class="col-tags"><span v-for="t in r.tag_ids" :key="t" class="ctag">{{ t }}</span></div>
          <div class="col-actions"><button class="btn sm danger" @click="delRecipe(r)">删除</button></div>
        </div>
      </div>
    </div>

    <!-- 落入项目弹窗 -->
    <el-dialog v-model="fallOpen" title="落入项目（带词条来源）" width="440px">
      <div class="muted" style="margin-bottom:10px">
        {{ fallItem?.item_type }}：{{ fallItem?.content?.zh || fallItem?.content?.title || '（无标题）' }}
      </div>
      <el-select v-model="fallProject" placeholder="选择短剧项目" style="width:100%;margin-bottom:10px" :loading="projLoading">
        <el-option v-for="p in projects" :key="p.project_id" :label="p.name" :value="p.project_id" />
      </el-select>
      <el-select v-model="fallPurpose" placeholder="落入用途" style="width:100%">
        <el-option v-for="u in PURPOSES" :key="u" :label="u" :value="u" />
      </el-select>
      <template #footer>
        <button class="btn sm" @click="fallOpen = false">取消</button>
        <button class="btn sm pink" :disabled="!fallProject" @click="confirmFall">确定落入</button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { get } from '../../api.js'
import {
  creativeCollectionList, creativeCollectionDelete, creativeCollectionFall,
  creativeRecipeList, creativeRecipeSave, creativeRecipeDelete,
} from '../../api.js'
import { useConfirm } from '../../composables/useConfirm.js'

const confirm = useConfirm()
const tab = ref('collection')
const loading = ref(false)
const items = ref([])
const recipes = ref([])

const recipeName = ref('')
const recipeNote = ref('')

const fallOpen = ref(false)
const fallItem = ref(null)
const fallProject = ref('')
const fallPurpose = ref('')
const projects = ref([])
const projLoading = ref(false)

const PURPOSES = ['角色卡', '分镜提示词', '画面参考', '情绪参考', '剧情钩子']

function fmt(ts) {
  if (!ts) return ''
  const d = new Date(Number(ts) * 1000)
  if (isNaN(d)) return String(ts)
  return d.toLocaleString('zh-CN', { hour12: false })
}

async function load() {
  loading.value = true
  try {
    const r = await creativeCollectionList('', 100)
    items.value = r.items || []
  } catch (e) {
    confirm.alertError({ title: '加载收藏失败', message: String(e?.message || e) })
  } finally {
    loading.value = false
  }
}

async function loadRecipes() {
  try {
    const r = await creativeRecipeList(100)
    recipes.value = r.items || []
  } catch (e) {
    confirm.alertError({ title: '加载配方失败', message: String(e?.message || e) })
  }
}

function delItem(it) {
  confirm.open({
    title: '删除收藏',
    message: '确定删除这条灵感收藏？此操作不可撤销。',
    confirmText: '删除',
    onConfirm: async () => {
      await creativeCollectionDelete(it.item_id)
      items.value = items.value.filter((x) => x.item_id !== it.item_id)
    },
  })
}

function delRecipe(r) {
  confirm.open({
    title: '删除配方',
    message: '确定删除配方「' + r.name + '」？',
    confirmText: '删除',
    onConfirm: async () => {
      await creativeRecipeDelete(r.recipe_id)
      recipes.value = recipes.value.filter((x) => x.recipe_id !== r.recipe_id)
    },
  })
}

async function saveRecipe() {
  if (!recipeName.value.trim()) return
  try {
    await creativeRecipeSave({ name: recipeName.value.trim(), note: recipeNote.value, tag_ids: [] })
    recipeName.value = ''
    recipeNote.value = ''
    await loadRecipes()
  } catch (e) {
    confirm.alertError({ title: '保存配方失败', message: String(e?.message || e) })
  }
}

async function openFall(it) {
  fallItem.value = it
  fallProject.value = ''
  fallPurpose.value = ''
  fallOpen.value = true
  projLoading.value = true
  try {
    const r = await get('/projects?limit=50').catch(() => ({ items: [] }))
    projects.value = (r.items || r.projects || []).map((p) => ({
      project_id: p.project_id || p.id,
      name: p.name || p.title || (p.project_id || p.id),
    }))
  } catch (e) {
    projects.value = []
  } finally {
    projLoading.value = false
  }
}

async function confirmFall() {
  if (!fallProject.value || !fallItem.value) return
  try {
    const r = await creativeCollectionFall(fallItem.value.item_id, {
      project_id: fallProject.value,
      purpose: fallPurpose.value,
    })
    Object.assign(fallItem.value, {
      project_id: r.project_id,
      purpose: r.purpose,
    })
    fallOpen.value = false
  } catch (e) {
    confirm.alertError({ title: '落入项目失败', message: String(e?.message || e) })
  }
}

onMounted(load)
</script>

<style scoped>
.col-page { display: flex; flex-direction: column; height: 100%; color: var(--txt); }
.col-tabs { display: flex; gap: 4px; padding: 10px 14px 0; border-bottom: 1px solid var(--line); }
.col-tab { padding: 8px 14px; cursor: pointer; font-size: 14px; color: var(--sub); border-bottom: 2px solid transparent; }
.col-tab.active { color: var(--txt); border-bottom-color: var(--el-color-primary); }
.col-body { flex: 1; overflow-y: auto; padding: 14px; }
.muted { color: var(--sub); font-size: 13px; }
.empty { color: var(--sub); font-size: 13px; padding: 30px 10px; text-align: center; }
.col-list { display: flex; flex-direction: column; gap: 10px; }
.col-card { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; }
.col-head { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
.col-type { font-size: 11px; padding: 1px 7px; border-radius: 10px; background: var(--el-color-primary); color: #fff; }
.col-inproj { font-size: 11px; color: var(--el-color-success); }
.col-time { font-size: 11px; color: var(--sub); margin-left: auto; }
.col-zh { color: var(--txt); font-size: 14px; }
.col-en { color: var(--sub); font-size: 12px; margin-top: 3px; white-space: pre-wrap; word-break: break-word; }
.col-tags { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 6px; }
.ctag { font-size: 11px; padding: 1px 6px; border-radius: 6px; background: var(--bg-2); border: 1px solid var(--line); color: var(--txt); }
.col-actions { display: flex; gap: 6px; margin-top: 8px; }
.recipe-new { display: flex; gap: 8px; margin-bottom: 12px; flex-wrap: wrap; }

.btn { background: var(--card-2); color: var(--txt); border: 1px solid var(--line); border-radius: 8px; padding: 7px 12px; cursor: pointer; font-size: 13px; }
.btn:hover { filter: brightness(1.12); }
.btn.sm { padding: 5px 10px; font-size: 12px; }
.btn.pink { background: var(--el-color-primary); border-color: var(--el-color-primary); color: #fff; }
.btn.danger { background: color-mix(in srgb, var(--el-color-danger) 16%, transparent); border-color: var(--el-color-danger); color: var(--el-color-danger); }
.btn:disabled { opacity: 0.5; cursor: not-allowed; filter: none; }
</style>

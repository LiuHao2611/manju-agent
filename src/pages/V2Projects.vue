<template>
  <div class="v2p u2-root">
    <header class="v2p__top">
      <div class="v2p__brand">
        <b>万能短剧</b>
        <span class="u2-mono">界面 v2 · 暗房</span>
      </div>
      <div class="u2-grow" />
      <span class="u2-tiny u2-dim">选一个项目开始，或从项目中心新建</span>
      <a class="u2-btn u2-btn--ghost u2-btn--sm" href="/projects">旧版项目中心</a>
    </header>

    <div class="v2p__body">
      <div v-if="loading" class="v2p__hint">正在读项目…</div>

      <div v-else-if="error" class="v2p__hint is-err">
        {{ error }}
        <button class="u2-btn u2-btn--sm" style="margin-left: 10px" @click="load">重试</button>
      </div>

      <div v-else-if="!projects.length" class="v2p__empty">
        <div class="u2-empty">
          <h4>还没有项目</h4>
          <p>新版工作台按「剧本 → 分镜 → 后期」三级结构组织内容。先去项目中心建一个。</p>
          <a class="u2-btn u2-btn--solid" href="/projects">去项目中心</a>
        </div>
      </div>

      <template v-else>
        <div class="v2p__hd">
          <h1>项目</h1>
          <span class="u2-mono u2-tiny u2-dim">{{ projects.length }} 个</span>
          <div class="u2-grow" />
          <input v-model="q" class="u2-input v2p__search" placeholder="搜索项目名" />
        </div>

        <div class="v2p__grid">
          <article
            v-for="p in filtered"
            :key="p.project_id"
            class="v2p__card"
            :class="{ 'is-legacy': p.content_structure !== 'v2' }"
          >
            <div class="v2p__meta">
              <span class="u2-tag u2-tag--pk">三级结构</span>
              <span class="u2-mono u2-tiny u2-dim">{{ p.project_type || 'short_drama' }}</span>
            </div>
            <h3>{{ p.name || '未命名项目' }}</h3>
            <div class="v2p__acts">
              <a class="u2-btn u2-btn--sm u2-btn--solid" :href="`/projects/${p.project_id}/script`">写剧本</a>
              <a class="u2-btn u2-btn--sm" :href="`/projects/${p.project_id}/assets-v2`">管资产</a>
              <a class="u2-btn u2-btn--sm" :href="`/projects/${p.project_id}/storyboard`">排分镜</a>
              <a class="u2-btn u2-btn--sm" :href="`/projects/${p.project_id}/generation`">去生成</a>
              <a class="u2-btn u2-btn--sm" :href="`/projects/${p.project_id}/audio`">配音</a>
              <a class="u2-btn u2-btn--sm" :href="`/projects/${p.project_id}/timeline`">进后期</a>
            </div>
          </article>
        </div>
      </template>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { listProjects } from '../api.js'

const projects = ref([])
const loading = ref(true)
const error = ref('')
const q = ref('')

const filtered = computed(() => {
  const k = q.value.trim().toLowerCase()
  if (!k) return projects.value
  return projects.value.filter((p) => (p.name || '').toLowerCase().includes(k))
})

async function load() {
  loading.value = true
  error.value = ''
  try {
    const list = await listProjects({ page: 1, page_size: 60 })
    // 后端列表接口暂不返回 content_structure（白名单在编译产物里），
    // 因此这里只按最近更新排序；项目是否为旧结构由目标页自己判定并显示只读视图。
    projects.value = [...list].sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0))
  } catch (e) {
    error.value = e?.message || '读不到项目列表'
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.v2p {
  position: fixed; inset: 0; z-index: 3300;
  display: flex; flex-direction: column;
  background: var(--u2-void);
  color: var(--u2-ink);
  font-family: var(--u2-f-ui);
}
.v2p__top {
  display: flex; align-items: center; gap: 14px;
  height: 46px; flex: none; padding: 0 16px;
  background: var(--u2-surface);
  border-bottom: 1px solid var(--u2-line);
}
.v2p__brand { display: flex; align-items: baseline; gap: 8px; }
.v2p__brand b { font-size: 13px; font-weight: 600; }
.v2p__brand span { font-size: 9px; color: var(--u2-ink-4); }

.v2p__body {
  flex: 1; min-height: 0; overflow-y: auto;
  padding: 30px 34px 70px;
  max-width: 1160px; width: 100%; margin: 0 auto;
}
.v2p__hd {
  display: flex; align-items: center; gap: 10px;
  margin-bottom: 18px;
}
.v2p__hd h1 {
  font-family: var(--u2-f-read);
  font-size: 26px; font-weight: 600; letter-spacing: 0.03em;
}
.v2p__search { width: 200px; }

.v2p__grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 12px;
}
.v2p__card {
  display: flex; flex-direction: column; gap: 8px;
  padding: 14px;
  background: var(--u2-panel);
  border: 1px solid var(--u2-line);
  border-radius: var(--u2-r-card);
}
.v2p__card:hover { border-color: var(--u2-line-2); }

.v2p__meta { display: flex; align-items: center; gap: 8px; }
.v2p__card h3 {
  font-size: 14px; font-weight: 600;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.v2p__acts { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-top: 2px; }

.v2p__hint { padding: 40px 0; font-size: 12px; color: var(--u2-ink-3); }
.v2p__hint.is-err { color: var(--u2-rose); }
.v2p__empty { padding-top: 6vh; display: flex; justify-content: center; }

@media (max-width: 720px) {
  .v2p__body { padding: 20px 16px 60px; }
  .v2p__search { width: 130px; }
}
</style>

<script setup>
// 历史记录筛选栏（2026-09-21，文生图/图生图共用）
// 设计：UI 自包含、状态上提。父组件（t2i / i2i composable）掌握筛选状态与防抖/加载逻辑，
// 本组件只负责渲染控件并把交互通过事件回传，避免两页各写一份 120+ 行样式与逻辑。
// props：
//   templates   工作流模板列表 [{id, name}]
//   searchInput 搜索框绑定值（v-model:searchInput）
//   templateId  已选模板 id（v-model:templateId，''=全部）
//   sort        'newest' | 'oldest'（v-model:sort）
//   active      是否有任一筛选生效（决定是否显示「清除筛选」）
// emits：search-input / search-clear / search-enter / pick-template / toggle-sort / reset
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'

const props = defineProps({
  templates: { type: Array, default: () => [] },
  searchInput: { type: String, default: '' },
  templateId: { type: String, default: '' },
  sort: { type: String, default: 'newest' },
  active: { type: Boolean, default: false },
})
const emit = defineEmits([
  'update:searchInput', 'update:templateId', 'update:sort',
  'search-input', 'search-clear', 'search-enter', 'pick-template', 'toggle-sort', 'reset',
])

const tplOpen = ref(false)
const tplDdRef = ref(null)
const searchFocused = ref(false)

const tplLabel = computed(() => {
  if (!props.templateId) return '全部模板'
  const t = (props.templates || []).find((x) => x.id === props.templateId)
  return t ? t.name : '已选模板'
})

function onSearch(v) {
  emit('update:searchInput', v)
  emit('search-input', v)
}
function clearSearch() {
  emit('update:searchInput', '')
  emit('search-clear')
}
function pickTpl(id) {
  tplOpen.value = false
  emit('update:templateId', id)
  emit('pick-template', id)
}
function onDocPointer(e) {
  if (tplOpen.value && tplDdRef.value && !tplDdRef.value.contains(e.target)) tplOpen.value = false
}
function onDocKey(e) {
  if (e.key === 'Escape' && tplOpen.value) tplOpen.value = false
}
onMounted(() => {
  window.addEventListener('pointerdown', onDocPointer)
  window.addEventListener('keydown', onDocKey)
})
onBeforeUnmount(() => {
  window.removeEventListener('pointerdown', onDocPointer)
  window.removeEventListener('keydown', onDocKey)
})
</script>

<template>
  <div class="hist-filterbar">
    <!-- 关键词搜索：350ms 防抖在父 composable 处理；Enter 立即、Esc/× 清空 -->
    <div class="hf-search" :class="{ focused: searchFocused }">
      <svg class="hf-search-ico" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <circle cx="11" cy="11" r="7"></circle>
        <line x1="21" y1="21" x2="16.65" y2="16.65"></line>
      </svg>
      <input
        :value="searchInput"
        type="text"
        placeholder="搜索提示词 / 负面词…"
        spellcheck="false"
        @input="onSearch($event.target.value)"
        @keydown.enter.prevent="emit('search-enter')"
        @keydown.esc.prevent="clearSearch"
        @focus="searchFocused = true"
        @blur="searchFocused = false"
      />
      <button v-if="searchInput" type="button" class="hf-search-clear" title="清空搜索（Esc）" @click="clearSearch">✕</button>
    </div>

    <!-- 工作流模板筛选：按生成时选用的模板精确过滤 -->
    <div class="hf-dd" ref="tplDdRef">
      <button
        type="button"
        class="hf-pill"
        :class="{ active: templateId }"
        :title="templateId ? '按模板「' + tplLabel + '」筛选，点击更换' : '按生成时选用的工作流模板筛选'"
        @click="tplOpen = !tplOpen"
      >
        <span class="hf-pill-label">{{ tplLabel }}</span>
        <span class="hf-caret" :class="{ up: tplOpen }">▾</span>
      </button>
      <div v-if="tplOpen" class="hf-menu">
        <button type="button" class="hf-menu-item" :class="{ active: !templateId }" @click="pickTpl('')">
          <span class="hf-menu-name">全部模板</span>
          <span v-if="!templateId" class="hf-menu-check">✓</span>
        </button>
        <button
          v-for="t in templates"
          :key="t.id"
          type="button"
          class="hf-menu-item"
          :class="{ active: templateId === t.id }"
          :title="t.name"
          @click="pickTpl(t.id)"
        >
          <span class="hf-menu-name">{{ t.name }}</span>
          <span v-if="templateId === t.id" class="hf-menu-check">✓</span>
        </button>
        <div v-if="!(templates && templates.length)" class="hf-menu-empty">还没有导入的工作流模板</div>
      </div>
    </div>

    <!-- 排序：最新 / 最早一键翻转 -->
    <button
      type="button"
      class="hf-pill"
      :class="{ active: sort !== 'newest' }"
      :title="sort === 'newest' ? '当前最新优先，点击切换为最早优先' : '当前最早优先，点击切换回最新优先'"
      @click="emit('toggle-sort')"
    >{{ sort === 'newest' ? '最新优先' : '最早优先' }}</button>

    <button v-if="active" type="button" class="hf-reset" title="恢复默认（全部记录 · 最新优先）" @click="emit('reset')">清除筛选</button>
  </div>
</template>

<style scoped>
/* ========== 历史筛选栏（文生图/图生图共用）==========
   胶囊控件 + 紫色强调，与全局按钮/弹窗设计语言一致 */
.hist-filterbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin: 10px 0 14px;
}
.hf-search {
  position: relative;
  display: flex;
  align-items: center;
  width: 250px;
  max-width: 100%;
  height: 32px;
  border: 1px solid var(--line, rgba(255, 255, 255, 0.1));
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.04);
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}
.hf-search:hover { border-color: rgba(255, 255, 255, 0.22); }
.hf-search.focused {
  border-color: #8B7ED8;
  box-shadow: 0 0 0 3px rgba(139, 126, 216, 0.16);
}
.hf-search-ico {
  flex: none;
  margin: 0 6px 0 12px;
  color: var(--sub, #8a8a9a);
  pointer-events: none;
}
.hf-search input {
  flex: 1;
  min-width: 0;
  height: 100%;
  border: 0;
  outline: none;
  background: transparent;
  color: var(--txt, #e6e6e6);
  font-size: 12.5px;
  padding-right: 26px;
}
.hf-search input::placeholder { color: var(--sub, #6a6a78); }
.hf-search-clear {
  position: absolute;
  right: 8px;
  width: 18px;
  height: 18px;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 0;
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.1);
  color: var(--sub, #9aa0aa);
  font-size: 10px;
  cursor: pointer;
  transition: all 0.12s ease;
}
.hf-search-clear:hover { background: rgba(255, 255, 255, 0.2); color: var(--txt, #e6e6e6); }
.hf-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  padding: 0 14px;
  border: 1px solid var(--line, rgba(255, 255, 255, 0.1));
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.04);
  color: var(--sub, #b0b0c0);
  font-size: 12.5px;
  cursor: pointer;
  max-width: 260px;
  transition: all 0.15s ease;
}
.hf-pill:hover { border-color: rgba(255, 255, 255, 0.24); color: var(--txt, #e6e6e6); }
.hf-pill.active {
  border-color: rgba(139, 126, 216, 0.55);
  background: rgba(139, 126, 216, 0.14);
  color: #a99df0;
}
.hf-pill-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.hf-caret {
  font-size: 10px;
  opacity: 0.7;
  transition: transform 0.15s ease;
}
.hf-caret.up { transform: rotate(180deg); }
.hf-dd { position: relative; }
.hf-menu {
  position: absolute;
  top: calc(100% + 6px);
  left: 0;
  z-index: 80;
  min-width: 230px;
  max-width: 320px;
  max-height: 300px;
  overflow-y: auto;
  background: var(--panel, #1e1e28);
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 12px;
  box-shadow: 0 14px 38px rgba(0, 0, 0, 0.5);
  padding: 5px;
}
.hf-menu-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  width: 100%;
  padding: 8px 12px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--txt, #e6e6e6);
  font-size: 12.5px;
  text-align: left;
  cursor: pointer;
  transition: background 0.12s ease;
}
.hf-menu-item:hover { background: rgba(139, 126, 216, 0.14); }
.hf-menu-item.active { color: #a99df0; font-weight: 600; }
.hf-menu-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.hf-menu-check { flex: none; opacity: 0.9; }
.hf-menu-empty {
  padding: 12px;
  font-size: 12px;
  color: var(--sub, #8a8a9a);
  text-align: center;
}
.hf-reset {
  border: 0;
  background: transparent;
  color: #a99df0;
  font-size: 12px;
  cursor: pointer;
  padding: 4px 8px;
  border-radius: 7px;
  transition: background 0.12s ease;
}
.hf-reset:hover { background: rgba(139, 126, 216, 0.14); text-decoration: underline; }
</style>

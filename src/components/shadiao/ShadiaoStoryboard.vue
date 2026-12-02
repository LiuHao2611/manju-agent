<script setup>
// 分镜编排（设计文档 §3.3）：草稿 CRUD + 行编辑 + 时长双口径 + CSV(UTF-8 BOM)/JSON 导出 + CSV 文件/粘贴导入
import { ref, computed, watch } from 'vue'
import { useConfirm } from '../../composables/useConfirm'
import {
  shadiaoStoryboards, shadiaoSettings, newStoryboard, duplicateStoryboard, removeStoryboard,
  emptyRow, rowsToCsv, csvToRows, downloadText, refreshUsedCount, SHADIAO_CSV_HEADER,
} from '../../composables/useShadiaoData'
import ShadiaoStoryTable from './ShadiaoStoryTable.vue'
import ShadiaoDurationBar from './ShadiaoDurationBar.vue'

const confirm = useConfirm()

const active = computed(() => shadiaoStoryboards.items.find((s) => s.id === shadiaoStoryboards.activeId) || null)
const fileInput = ref(null)
const pasteOpen = ref(false)
const pasteText = ref('')

function select(id) { shadiaoStoryboards.activeId = id }

async function onNew() {
  const title = await confirm.prompt({ title: '新建分镜草稿', value: `沙雕测试集${(shadiaoStoryboards.items.length || 0) + 1}`, placeholder: '草稿标题' })
  if (title === null) return
  const sb = newStoryboard(title || '未命名草稿')
  sb.rows.push(emptyRow())
}

async function onDuplicate() {
  if (!active.value) return
  const cp = duplicateStoryboard(active.value.id)
  if (cp) await confirm.alertInfo({ title: '已复制', message: `已创建草稿「${cp.title}」。` })
}

async function onDelete() {
  if (!active.value) return
  const ok = await confirm.open({ title: '删除草稿', message: `确定删除「${active.value.title}」吗？共 ${active.value.rows.length} 行，删除不可恢复。`, danger: true })
  if (!ok) return
  removeStoryboard(active.value.id)
}

function onExportCsv() {
  if (!active.value) return
  const csv = rowsToCsv(active.value.rows)
  downloadText(`${shadiaoSettings.prefix}${active.value.title}.csv`, csv, 'text/csv;charset=utf-8')
  confirm.alertInfo({ title: '已导出 CSV', message: '已导出 UTF-8 BOM 编码 CSV（Excel 直接打开不乱码）。' })
}

function onExportJson() {
  if (!active.value) return
  downloadText(`${shadiaoSettings.prefix}${active.value.title}.json`, JSON.stringify({ title: active.value.title, rows: active.value.rows }, null, 2), 'application/json;charset=utf-8')
}

async function onImportFile(e) {
  const f = e.target.files && e.target.files[0]
  if (!f) return
  const text = await f.text()
  await doImport(text)
  e.target.value = ''
}

async function onImportPaste() {
  if (!pasteText.value.trim()) return
  await doImport(pasteText.value)
  pasteOpen.value = false
  pasteText.value = ''
}

async function doImport(text) {
  if (!active.value) { await confirm.alertError({ title: '导入失败', message: '请先新建或选择一个草稿。' }); return }
  const rows = csvToRows(text)
  if (!rows.length) { await confirm.alertError({ title: '导入失败', message: '未解析到有效行。请确认列头包含：镜号,景别,画面描述,角色,表情动作,台词,音效,BGM,时长,转场。' }); return }
  const mode = active.value.rows.length ? '追加' : '导入'
  const ok = await confirm.open({ title: `CSV ${mode}`, message: `解析到 ${rows.length} 行。当前草稿已有 ${active.value.rows.length} 行，将${mode === '追加' ? '追加到末尾' : '载入'}。确定？` })
  if (!ok) return
  if (mode === '导入') active.value.rows = rows
  else rows.forEach((r) => active.value.rows.push(r))
  active.value.updatedAt = Date.now()
  await confirm.alertInfo({ title: `${mode}完成`, message: `已${mode} ${rows.length} 行分镜。` })
}

function addRow() {
  if (!active.value) return
  active.value.rows.push(emptyRow())
  active.value.updatedAt = Date.now()
}

// 行变更 → 刷新素材引用计数
watch(() => active.value ? JSON.stringify(active.value.rows.map((r) => [r.desc, r.chars, r.sfx, r.bgm])) : '', () => refreshUsedCount(), { deep: true })
</script>

<template>
  <div class="sd-story">
    <div class="sd-story-body">
      <!-- 左侧草稿列表 -->
      <aside class="sd-sb-list">
        <div class="sd-sb-head">
          <span>分镜草稿</span>
          <button class="sd-mini" title="新建" @click="onNew">＋</button>
        </div>
        <div v-if="shadiaoStoryboards.items.length" class="sd-sb-items">
          <div
            v-for="sb in shadiaoStoryboards.items" :key="sb.id"
            class="sd-sb-item" :class="{ active: sb.id === shadiaoStoryboards.activeId }" @click="select(sb.id)"
          >
            <div class="sd-sb-title">{{ sb.title }}</div>
            <div class="sd-sb-sub">{{ (sb.rows || []).length }} 行 · {{ sb.updatedAt ? new Date(sb.updatedAt).toLocaleTimeString() : '' }}</div>
            <div class="sd-sb-ops">
              <button title="复制草稿" @click.stop="onDuplicate">⧉</button>
              <button title="删除草稿" class="del" @click.stop="onDelete">✕</button>
            </div>
          </div>
        </div>
        <div v-else class="sd-sb-empty">还没有草稿<br />点「＋」新建</div>
      </aside>

      <!-- 右侧编辑器 -->
      <div v-if="active" class="sd-sb-main">
        <div class="sd-sb-toolbar">
          <input v-model="active.title" class="sd-title" />
          <button class="sd-btn ghost" @click="onDuplicate">⧉ 复制</button>
          <button class="sd-btn ghost" @click="onDelete">🗑 删除</button>
          <span class="sd-spacer"></span>
          <button class="sd-btn ghost" @click="fileInput.click()">📥 导入 CSV</button>
          <input ref="fileInput" type="file" accept=".csv,text/csv" style="display:none" @change="onImportFile" />
          <button class="sd-btn ghost" @click="pasteOpen = true">📋 粘贴导入</button>
          <button class="sd-btn ghost" @click="onExportJson">🧾 JSON</button>
          <button class="sd-btn primary" @click="onExportCsv">⬇ 导出 CSV</button>
        </div>

        <ShadiaoDurationBar :rows="active.rows" :cps="shadiaoSettings.cps" />
        <ShadiaoStoryTable :rows="active.rows" @change="active.updatedAt = Date.now()" />

        <div class="sd-sb-foot">
          <button class="sd-btn ghost" @click="addRow">＋ 添加一行</button>
          <span class="sd-csv-hint">CSV 列头：{{ SHADIAO_CSV_HEADER.join(' / ') }}（音效多选用 | 分隔）</span>
        </div>
      </div>
      <div v-else class="sd-sb-empty-main">
        <div class="sd-empty-ic">🎬</div>
        <div>从左侧新建分镜草稿开始编排</div>
      </div>
    </div>

    <el-dialog :model-value="pasteOpen" title="粘贴 CSV 导入" width="460px" @close="pasteOpen = false">
      <textarea v-model="pasteText" rows="10" class="sd-paste" placeholder="粘贴 CSV 文本（含列头）"></textarea>
      <template #footer>
        <button class="sd-dlg-btn ghost" @click="pasteOpen = false">取消</button>
        <button class="sd-dlg-btn primary" @click="onImportPaste">解析导入</button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.sd-story { display: flex; flex-direction: column; gap: 10px; }
.sd-story-body { display: flex; gap: 12px; min-height: 520px; }
.sd-sb-list { width: 200px; flex-shrink: 0; background: var(--panel); border: 1px solid var(--line); border-radius: 12px; padding: 8px; display: flex; flex-direction: column; }
.sd-sb-head { display: flex; justify-content: space-between; align-items: center; font-size: 13px; font-weight: 600; margin-bottom: 6px; }
.sd-mini { width: 22px; height: 22px; border-radius: 6px; border: none; background: var(--grad); color: #fff; cursor: pointer; font-size: 13px; }
.sd-sb-items { display: flex; flex-direction: column; gap: 6px; overflow-y: auto; }
.sd-sb-item { position: relative; padding: 7px 9px; border: 1px solid var(--line); border-radius: 9px; cursor: pointer; }
.sd-sb-item:hover { border-color: var(--pur); }
.sd-sb-item.active { border-color: var(--pink); background: rgba(255, 77, 141, .07); }
.sd-sb-title { font-size: 13px; font-weight: 600; }
.sd-sb-sub { font-size: 11px; color: var(--sub); margin-top: 2px; }
.sd-sb-ops { position: absolute; top: 6px; right: 6px; display: none; gap: 3px; }
.sd-sb-item:hover .sd-sb-ops { display: flex; }
.sd-sb-ops button { width: 19px; height: 19px; border-radius: 5px; border: 1px solid var(--line); background: var(--card); color: var(--sub); font-size: 10px; cursor: pointer; }
.sd-sb-ops button.del:hover { color: var(--pink); }
.sd-sb-empty { color: var(--sub); font-size: 12px; text-align: center; padding: 30px 0; line-height: 1.7; }
.sd-sb-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 10px; }
.sd-sb-toolbar { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.sd-title { flex: 1; min-width: 160px; background: transparent; border: none; border-bottom: 1px solid var(--line); color: var(--txt); font-size: 16px; font-weight: 600; padding: 4px 2px; }
.sd-title:focus { outline: none; border-bottom-color: var(--pink); }
.sd-spacer { flex: 1; }
.sd-btn { border-radius: 8px; padding: 6px 13px; font-size: 12px; cursor: pointer; border: none; }
.sd-btn.primary { background: var(--grad); color: #fff; }
.sd-btn.ghost { background: var(--panel); color: var(--txt); border: 1px solid var(--line); }
.sd-btn.ghost:hover { border-color: var(--pur); }
.sd-sb-foot { display: flex; align-items: center; gap: 12px; }
.sd-csv-hint { font-size: 11px; color: var(--sub); }
.sd-sb-empty-main { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; color: var(--sub); background: var(--panel); border: 1px dashed var(--line); border-radius: 12px; }
.sd-empty-ic { font-size: 40px; margin-bottom: 8px; }
.sd-paste { width: 100%; box-sizing: border-box; background: var(--panel); border: 1px solid var(--line); border-radius: 8px; color: var(--txt); padding: 8px; font-size: 12px; resize: vertical; }
.sd-dlg-btn { border-radius: 8px; padding: 6px 14px; font-size: 13px; cursor: pointer; border: none; }
.sd-dlg-btn.primary { background: var(--grad); color: #fff; }
.sd-dlg-btn.ghost { background: transparent; color: var(--sub); border: 1px solid var(--line); }
</style>

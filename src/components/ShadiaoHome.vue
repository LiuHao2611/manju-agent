<script setup>
// 沙雕动画创作 · 模块壳（设计文档 §3.1）：顶部条 + 使用说明折叠 + 常驻摘要 + 5 Tab
import { ref, computed, watch } from 'vue'
import {
  shadiaoAllAssets, shadiaoStoryboards, shadiaoPipelineDone, refreshUsedCount,
} from '../composables/useShadiaoData'
import ShadiaoAssetLibrary from './shadiao/ShadiaoAssetLibrary.vue'
import ShadiaoStoryboard from './shadiao/ShadiaoStoryboard.vue'
import ShadiaoPipelineGuide from './shadiao/ShadiaoPipelineGuide.vue'
import ShadiaoPublishCenter from './shadiao/ShadiaoPublishCenter.vue'
import ShadiaoSettingsPanel from './shadiao/ShadiaoSettingsPanel.vue'
import ShadiaoRigger from './shadiao/ShadiaoRigger.vue'

const activeTab = ref(new URLSearchParams(location.search).get('tab') || 'library')
watch(activeTab, (t) => {
  const u = new URLSearchParams(location.search)
  u.set('tab', t)
  history.replaceState(null, '', '?' + u.toString())
})
const showUsage = ref(false)

// 常驻摘要
const summary = computed(() => {
  const done = Object.values(shadiaoPipelineDone.steps).filter(Boolean).length
  const sb = shadiaoStoryboards.items.length
  const rows = shadiaoStoryboards.items.reduce((n, s) => n + (s.rows || []).length, 0)
  const sbDur = shadiaoStoryboards.items.reduce((n, s) => n + (s.rows || []).reduce((m, r) => m + (Number(r.dur) || 0), 0), 0)
  return {
    assets: shadiaoAllAssets.value.length,
    sb, rows, sbDur: sbDur.toFixed(1),
    pipeline: `${done}/8`,
  }
})
</script>

<template>
  <div class="shadiao-page">
    <div class="sd-page-head">
      <div class="sd-page-title">
        <span class="sd-logo">🧃</span>
        <div>
          <h2>沙雕动画创作</h2>
          <p>一条龙出片 · 纯手搓零模型（V0.1）· 素材库 / 分镜 / 向导 / 发布全链路</p>
        </div>
      </div>
      <div class="sd-summary">
        <span title="素材总数">🧩 素材 {{ summary.assets }}</span>
        <span title="分镜草稿数">📋 草稿 {{ summary.sb }}（{{ summary.rows }} 行 · Σ{{ summary.sbDur }}s）</span>
        <span title="向导完成步数">🚀 向导 {{ summary.pipeline }} 步</span>
      </div>
      <button class="sd-usage-toggle" @click="showUsage = !showUsage">📖 使用说明 {{ showUsage ? '▴' : '▾' }}</button>
    </div>

    <el-collapse-transition>
      <div v-show="showUsage" class="sd-usage">
        <ol>
          <li><b>素材库</b>：12 大类素材（V0.1 占位清单，V0.2 真实 CC0 入库）；角色可看<b>部件拼装</b>与<b>换装槽位</b>；打斗特效用 <code>fx-打斗</code> 标签筛选。</li>
          <li><b>分镜编排</b>：表格里用 <code>@素材名</code> 引用素材（悬停可预览引用、📎 可插入）；音效多选 <code>|</code> 分隔；导出 CSV 为 UTF-8 BOM（Excel 不乱码）。</li>
          <li><b>制作向导</b>：8 步纯手搓流程，命令模板可一键复制；步骤 4 含「部位动效三手法」「景别↔缩放映射」。</li>
          <li><b>发布中心</b>：五平台规范对照 + 发布前检查清单（勾选自动保存）。</li>
          <li><b>设置</b>：音色/语速/默认时长/前缀；数据导出与清空仅影响本地。</li>
        </ol>
      </div>
    </el-collapse-transition>

    <el-tabs v-model="activeTab" class="sd-tabs">
      <el-tab-pane label="🧩 素材库" name="library"><ShadiaoAssetLibrary /></el-tab-pane>
      <el-tab-pane label="🔧 角色拼装" name="rigger"><ShadiaoRigger /></el-tab-pane>
      <el-tab-pane label="🎬 分镜编排" name="storyboard"><ShadiaoStoryboard /></el-tab-pane>
      <el-tab-pane label="🧭 制作向导" name="guide"><ShadiaoPipelineGuide /></el-tab-pane>
      <el-tab-pane label="🚀 发布中心" name="publish"><ShadiaoPublishCenter /></el-tab-pane>
      <el-tab-pane label="⚙️ 设置" name="settings"><ShadiaoSettingsPanel /></el-tab-pane>
    </el-tabs>
  </div>
</template>

<style scoped>
.shadiao-page { display: flex; flex-direction: column; gap: 12px; padding: 4px 0 24px; height: 100%; min-height: 0; }
.sd-page-head { flex: 0 0 auto; display: flex; align-items: center; gap: 16px; flex-wrap: wrap; background: var(--card); border: 1px solid var(--line); border-radius: 14px; padding: 12px 16px; }
.sd-usage { flex: 0 0 auto; background: var(--panel); border: 1px solid var(--line); border-radius: 12px; padding: 12px 18px; font-size: 12.5px; }
.sd-page-title { display: flex; align-items: center; gap: 10px; }
.sd-logo { font-size: 30px; }
.sd-page-title h2 { margin: 0; font-size: 17px; }
.sd-page-title p { margin: 2px 0 0; font-size: 12px; color: var(--sub); }
.sd-summary { display: flex; gap: 8px; margin-left: auto; flex-wrap: wrap; }
.sd-summary span { font-size: 11.5px; color: var(--sub); background: var(--panel); border: 1px solid var(--line); padding: 3px 9px; border-radius: 20px; }
.sd-usage-toggle { background: transparent; border: 1px solid var(--line); color: var(--sub); font-size: 12px; border-radius: 8px; padding: 4px 10px; cursor: pointer; }
.sd-usage-toggle:hover { color: var(--txt); border-color: var(--pur); }
.sd-usage { background: var(--panel); border: 1px solid var(--line); border-radius: 12px; padding: 12px 18px; font-size: 12.5px; }
.sd-usage ol { margin: 0; padding-left: 20px; display: flex; flex-direction: column; gap: 5px; }
.sd-usage code { background: rgba(138, 92, 255, .12); color: var(--pur); padding: 0 4px; border-radius: 4px; }
.sd-tabs :deep(.el-tabs__item) { font-size: 13px; }
/* 页签栏固定不滚，仅内容区内部滚动 */
.sd-tabs { flex: 1 1 auto; min-height: 0; display: flex; flex-direction: column; }
.sd-tabs :deep(.el-tabs__header) { margin-bottom: 8px; flex: 0 0 auto; }
.sd-tabs :deep(.el-tabs__content) { flex: 1 1 auto; min-height: 0; overflow-y: auto; overflow-x: hidden; }
</style>

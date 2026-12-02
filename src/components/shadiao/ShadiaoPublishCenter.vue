<script setup>
// 发布中心（设计文档 §3.5）：平台对照表 + 检查清单 + 分发工具 + 规范来源折叠
import { SHADIAO_PLATFORMS, SHADIAO_PUBLISH_CHECKLIST, SHADIAO_DISTRIBUTORS } from '../../data/platformsSpec'
import ShadiaoPlatformSpecTable from './ShadiaoPlatformSpecTable.vue'
import ShadiaoPublishChecklist from './ShadiaoPublishChecklist.vue'
</script>

<template>
  <div class="sd-publish">
    <div class="sd-pub-grid">
      <section class="sd-panel">
        <h3>📊 五平台发布规范</h3>
        <ShadiaoPlatformSpecTable :platforms="SHADIAO_PLATFORMS" />
        <el-collapse class="sd-src" style="margin-top:10px">
          <el-collapse-item title="平台规范来源（官方 URL）" name="src">
            <div v-for="p in SHADIAO_PLATFORMS" :key="p.key" class="sd-src-line">
              <b>{{ p.name }}</b>：<a :href="p.source" target="_blank" rel="noopener">{{ p.source }}</a>
            </div>
          </el-collapse-item>
        </el-collapse>
      </section>

      <section class="sd-panel">
        <h3>✅ 发布前检查</h3>
        <ShadiaoPublishChecklist :items="SHADIAO_PUBLISH_CHECKLIST" />
      </section>
    </div>

    <section class="sd-panel">
      <h3>🚀 多平台分发工具</h3>
      <div class="sd-dist">
        <div v-for="d in SHADIAO_DISTRIBUTORS" :key="d.name" class="sd-dist-card">
          <b>{{ d.name }}</b>
          <p>{{ d.desc }}</p>
          <a :href="d.url" target="_blank" rel="noopener">访问官网 ↗</a>
        </div>
        <div class="sd-dist-card dim">
          <b>手动逐平台发布</b>
          <p>免费零工具；按左侧规范表逐平台上传，耗时较长。</p>
          <span>V0.1 推荐</span>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.sd-publish { display: flex; flex-direction: column; gap: 12px; }
.sd-pub-grid { display: grid; grid-template-columns: 2fr 1fr; gap: 12px; align-items: start; }
@media (max-width: 1100px) { .sd-pub-grid { grid-template-columns: 1fr; } }
.sd-panel { background: var(--card); border: 1px solid var(--line); border-radius: 14px; padding: 14px 16px; }
.sd-panel h3 { margin: 0 0 12px; font-size: 14px; }
.sd-src-line { font-size: 12px; padding: 3px 0; overflow-wrap: anywhere; }
.sd-src-line a { color: var(--blue); }
.sd-dist { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 10px; }
.sd-dist-card { border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; background: var(--panel); }
.sd-dist-card b { font-size: 13px; }
.sd-dist-card p { font-size: 12px; color: var(--sub); margin: 5px 0 8px; }
.sd-dist-card a { color: var(--pur); font-size: 12px; }
.sd-dist-card.dim span { font-size: 11px; color: var(--warn); }
</style>

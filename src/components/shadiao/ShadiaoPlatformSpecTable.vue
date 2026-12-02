<script setup>
// 五平台发布规范对照表（设计文档 §3.5）
defineProps({ platforms: { type: Array, default: () => [] } })

// §3.5 V0.1.1：国内平台硬约束列（标题字数/分区/合集/可见性），platformsSpec.js hardRules
function hardText(p) {
  const h = p.hardRules || {}
  return [
    h.titleLimit && `标题：${h.titleLimit}`,
    h.category && `分区/标签：${h.category}`,
    h.collection && `合集：${h.collection}`,
    h.visibility && `可见性：${h.visibility}`,
  ].filter(Boolean).join('；') || '官方未公开（投稿前后台确认）'
}
</script>

<template>
  <table class="sd-tbl">
    <thead>
      <tr>
        <th>平台</th><th>标题/分区/合集/可见性（硬约束）</th><th>时长</th><th>比例</th><th>分辨率</th><th>封面</th><th>激励门槛</th><th>审核要点</th>
      </tr>
    </thead>
    <tbody>
      <tr v-for="p in platforms" :key="p.key">
        <td class="sd-plat"><b>{{ p.icon }} {{ p.name }}</b></td>
        <td class="sd-hard">{{ hardText(p) }}</td>
        <td>{{ p.fields.duration }}</td>
        <td>{{ p.fields.ratio }}</td>
        <td>{{ p.fields.resolution }}</td>
        <td>{{ p.fields.cover }}</td>
        <td>{{ p.fields.incentive }}</td>
        <td class="sd-review">{{ p.fields.review }}</td>
      </tr>
    </tbody>
  </table>
  <p class="sd-note">来源：各平台官方创作者规范页（见右上角「平台规范来源」折叠区）；标注「投稿前后台确认」的字段为平台未公开项，不编造数值。</p>
</template>

<style scoped>
.sd-tbl { width: 100%; border-collapse: collapse; font-size: 12px; }
.sd-tbl th { text-align: left; padding: 7px 9px; color: var(--sub); font-weight: 600; border-bottom: 1px solid var(--line); white-space: nowrap; }
.sd-tbl td { padding: 7px 9px; border-bottom: 1px solid var(--line); vertical-align: top; }
.sd-plat { white-space: nowrap; }
.sd-review { min-width: 220px; }
.sd-note { margin: 10px 0 0; font-size: 11px; color: var(--sub); }
</style>

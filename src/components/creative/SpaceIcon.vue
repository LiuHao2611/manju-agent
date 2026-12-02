<script setup>
// =============================================================
// SpaceX 风格线稿图标集（2026-10-12）
// 设计规范：24×24 viewBox / 1.5px stroke / currentColor / 几何精确 / 零填充 / 零阴影
// 灵感来源：spacex.com 幽灵按钮 + D-DIN 工业 stencil 美学
// =============================================================
defineProps({
  name: { type: String, required: true },
  size: { type: [Number, String], default: 14 },
})
</script>

<template>
  <svg
    :width="size" :height="size" viewBox="0 0 24 24" fill="none"
    stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"
    class="space-icon" aria-hidden="true"
  >
    <!-- 火箭/工作台 -->
    <template v-if="name === 'rocket'">
      <path d="M12 2c2.5 2.5 3.5 6 3.5 9.5L12 14.5 8.5 11.5C8.5 8 9.5 4.5 12 2z" />
      <path d="M8.5 11.5L5 14l2.5.5M15.5 11.5L19 14l-2.5.5" />
      <path d="M12 14.5v4M10.5 18.5l1.5 3 1.5-3" />
    </template>
    <!-- 词典/书本 -->
    <template v-else-if="name === 'book'">
      <path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2V5z" />
      <path d="M4 19a2 2 0 0 1 2-2h13M9 7h6M9 10h4" />
    </template>
    <!-- 组合台/叠层 -->
    <template v-else-if="name === 'layers'">
      <path d="M12 3l9 5-9 5-9-5 9-5z" />
      <path d="M3 13l9 5 9-5" />
    </template>
    <!-- 灵感/灯泡 -->
    <template v-else-if="name === 'bulb'">
      <path d="M9 18h6M10 21h4" />
      <path d="M12 3a6 6 0 0 0-4 10.5c.8.8 1 1.5 1 2.5h6c0-1 .2-1.7 1-2.5A6 6 0 0 0 12 3z" />
    </template>
    <!-- 审核/盾牌勾 -->
    <template v-else-if="name === 'shield'">
      <path d="M12 3l8 3v6c0 4.5-3.5 8-8 9-4.5-1-8-4.5-8-9V6l8-3z" />
      <path d="M9 12l2 2 4-4" />
    </template>
    <!-- 我的词库/数据库 -->
    <template v-else-if="name === 'database'">
      <ellipse cx="12" cy="5" rx="8" ry="2.5" />
      <path d="M4 5v14c0 1.4 3.6 2.5 8 2.5s8-1.1 8-2.5V5" />
      <path d="M4 12c0 1.4 3.6 2.5 8 2.5s8-1.1 8-2.5" />
    </template>
    <!-- 书签/灵感收藏 -->
    <template v-else-if="name === 'bookmark'">
      <path d="M6 3h12v18l-6-4-6 4V3z" />
    </template>
    <!-- 五角星/我的收藏 -->
    <template v-else-if="name === 'star'">
      <path d="M12 3l2.7 5.8 6.3.7-4.7 4.3 1.3 6.2L12 16.8 6.4 20l1.3-6.2L3 9.5l6.3-.7L12 3z" />
    </template>
    <!-- 剪贴板/配方 -->
    <template v-else-if="name === 'clipboard'">
      <rect x="5" y="4" width="14" height="17" rx="2" />
      <path d="M9 4a2 2 0 0 1 6 0M9 11h6M9 15h4" />
    </template>
    <!-- 时钟/历史 -->
    <template v-else-if="name === 'clock'">
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" />
    </template>
    <!-- 下载箭头/反推 -->
    <template v-else-if="name === 'download'">
      <path d="M12 4v12M6 11l6 6 6-6M4 20h16" />
    </template>
    <!-- 图片/从图到故事 -->
    <template v-else-if="name === 'image'">
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <circle cx="9" cy="10" r="1.5" />
      <path d="M3 17l5-5 4 4 3-3 6 6" />
    </template>
    <!-- 宇宙/星系 -->
    <template v-else-if="name === 'galaxy'">
      <circle cx="12" cy="12" r="3" />
      <ellipse cx="12" cy="12" rx="10" ry="4" transform="rotate(-20 12 12)" />
      <ellipse cx="12" cy="12" rx="10" ry="4" transform="rotate(30 12 12)" />
    </template>
    <!-- 列表 -->
    <template v-else-if="name === 'list'">
      <path d="M8 6h13M8 12h13M8 18h13" />
      <circle cx="4" cy="6" r="1" />
      <circle cx="4" cy="12" r="1" />
      <circle cx="4" cy="18" r="1" />
    </template>
    <!-- 十字准星/聚焦 -->
    <template v-else-if="name === 'crosshair'">
      <circle cx="12" cy="12" r="7" />
      <path d="M12 2v4M12 18v4M2 12h4M18 12h4" />
    </template>
    <!-- 星门/门户 -->
    <template v-else-if="name === 'portal'">
      <circle cx="12" cy="12" r="9" />
      <circle cx="12" cy="12" r="4" />
      <path d="M12 8v8M8 12h8" />
    </template>
    <!-- 自转/刷新 -->
    <template v-else-if="name === 'refresh'">
      <path d="M20 12a8 8 0 1 1-2.3-5.6" />
      <path d="M20 3v4h-4" />
    </template>
    <!-- 左箭头/返回 -->
    <template v-else-if="name === 'arrow-left'">
      <path d="M19 12H5M11 6l-6 6 6 6" />
    </template>
    <!-- 加号 -->
    <template v-else-if="name === 'plus'">
      <path d="M12 5v14M5 12h14" />
    </template>
    <!-- 闪光/AI -->
    <template v-else-if="name === 'sparkles'">
      <path d="M12 3l1.8 4.2L18 9l-4.2 1.8L12 15l-1.8-4.2L6 9l4.2-1.8L12 3z" />
      <path d="M19 15l.9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9L19 15z" />
    </template>
    <!-- 复制 -->
    <template v-else-if="name === 'copy'">
      <rect x="9" y="9" width="12" height="12" rx="2" />
      <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
    </template>
    <!-- 胶片/剧情卡 -->
    <template v-else-if="name === 'film'">
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4" />
    </template>
    <!-- 搜索 -->
    <template v-else-if="name === 'search'">
      <circle cx="11" cy="11" r="7" />
      <path d="M21 21l-4.3-4.3" />
    </template>
    <!-- 用户/人物 -->
    <template v-else-if="name === 'user'">
      <circle cx="12" cy="8" r="4" />
      <path d="M4 21c0-4 3.5-6 8-6s8 2 8 6" />
    </template>
  </svg>
</template>

<style scoped>
.space-icon {
  display: inline-block;
  vertical-align: -2px;
  flex-shrink: 0;
}
</style>

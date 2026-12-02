/**
 * useGalleryLayout - 画廊布局切换 Composable
 *
 * 参考 macOS Photos / Google Photos / Pinterest 的多布局模式
 * 支持 4 种布局：Grid（网格）| Masonry（瀑布流）| Compact（紧凑）| List（列表）
 *
 * 使用方式：
 * ```js
 * const { layout, layoutMode, setLayout, layoutOptions } = useGalleryLayout()
 * ```
 *
 * 布局模式说明：
 * - grid:     等大正方形网格（默认，当前项目原有布局）
 * - masonry:  瀑布流（CSS column-count 实现，兼容性最佳）
 * - compact:  紧凑网格（更小卡片，更高信息密度）
 * - list:     列表模式（横向卡片，左侧图+右侧信息）
 *
 * 持久化：localStorage key = 'wn_gallery_layout'
 */

import { ref, computed } from 'vue'

const STORAGE_KEY = 'wn_gallery_layout'

// 布局模式定义
export const LAYOUT_MODES = {
  grid: {
    value: 'grid',
    label: '网格',
    icon: '⊞', // 网格图标（Unicode）
    description: '等大正方形网格'
  },
  masonry: {
    value: 'masonry',
    label: '瀑布流',
    icon: '▦', // 不等高图标
    description: 'Pinterest 风格瀑布流'
  },
  compact: {
    value: 'compact',
    label: '紧凑',
    icon: '▢', // 小方块图标
    description: '高密度小卡片'
  },
  list: {
    value: 'list',
    label: '列表',
    icon: '☰', // 列表图标
    description: '横向详细信息列表'
  },
  album: {
    value: 'album',
    label: '相册',
    icon: '🖼', // 相册图标
    description: '手机相册式：按时间 / 模板 / 相册夹浏览，justified 铺满 + 虚拟滚动'
  }
}

// 布局模式列表（用于渲染切换按钮）
export const LAYOUT_MODE_LIST = Object.values(LAYOUT_MODES)

export function useGalleryLayout() {
  // 从 localStorage 读取或使用默认值
  const savedLayout = localStorage.getItem(STORAGE_KEY)
  const layoutMode = ref(savedLayout && LAYOUT_MODES[savedLayout] ? savedLayout : 'grid')

  // 当前布局对象
  const layout = computed(() => LAYOUT_MODES[layoutMode.value] || LAYOUT_MODES.grid)

  // 切换布局
  function setLayout(mode) {
    if (LAYOUT_MODES[mode]) {
      layoutMode.value = mode
      localStorage.setItem(STORAGE_KEY, mode)
    }
  }

  // 循环切换（用于按钮点击）
  function cycleLayout() {
    const modes = Object.keys(LAYOUT_MODES)
    const currentIndex = modes.indexOf(layoutMode.value)
    const nextIndex = (currentIndex + 1) % modes.length
    setLayout(modes[nextIndex])
  }

  return {
    layoutMode,       // ref<string> 当前布局模式值
    layout,           // computed 当前布局对象 {value, label, icon, description}
    setLayout,        // (mode: string) => void
    cycleLayout,      // () => void 循环切换
    layoutOptions: LAYOUT_MODE_LIST,  // 全部布局选项
    LAYOUT_MODES      // 布局模式定义（导出供模板使用）
  }
}

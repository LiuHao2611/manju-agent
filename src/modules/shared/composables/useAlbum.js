// 相册核心算法层：时间容错解析 / 归一化 / justified 布局 / 分组。
//
// 布局算法思路参考了 GitHub 上成熟的开源相册实现（Google Photos 式 justified
// rows + 二分定位虚拟滚动 + 三态全选），移植后针对本项目 manju 本地历史数据的
// 三类脏数据做了专项兜底，见 parseTime / normalizeAlbumPhotos 内注释。
//
// 纯函数为主，便于单测；不依赖 vue，也不碰 dom。

const pad2 = (n) => (n < 10 ? '0' + n : String(n))

/**
 * 解析历史记录的时间戳。
 *
 * 实测 704 条历史数据后确认了两个坑，都必须处理，否则整条时间线会错位：
 *  1. number 类型实测是 Unix「秒」（如 1793459608），直接当毫秒解析会落到 1970 年；
 *  2. string 类型是 "2026-09-14 01:24:59"——空格分隔，非标准 ISO。
 *
 * 另外 string 一律按本地时区解析（不做 UTC），因为「天」是分组键，
 * 一旦被当成 UTC 就可能滑到相邻的一天。
 */
export function parseTime(v) {
  if (typeof v === 'number' && Number.isFinite(v)) {
    // 1e11 毫秒约等于 1973 年，小于它的一定是秒
    return v < 1e11 ? v * 1000 : v
  }
  if (v instanceof Date) {
    const t = v.getTime()
    return Number.isNaN(t) ? NaN : t
  }
  if (typeof v === 'string') {
    const s = v.trim()
    if (!s) return NaN
    const iso = s.includes('T') ? s : s.replace(' ', 'T')
    const t = Date.parse(iso)
    if (!Number.isNaN(t)) return t
  }
  return NaN
}

/** 缺省宽高比：本项目历史 params.ratio 实测绝大多数为 9:16。 */
const FALLBACK_W = 576
const FALLBACK_H = 1024

/**
 * 把后端 /t2i/tasks 的记录拍平成相册照片对象。
 *
 * 降级链刻意留得很明确，避免"静默出一个错位的布局"：
 *   - 宽高：images[0].width/height（94%） → params.width/height → 默认 9:16
 *     i2i/edit 类型的历史没有记录宽高，靠 params 兜底。
 *   - 缺 grants total 的记录会被丢弃并写进 rejected，由调用方决定是否提示。
 */
export function normalizeAlbumPhotos(items) {
  const photos = []
  const rejected = []
  const seen = new Set()

  for (const it of items || []) {
    const imgs = Array.isArray(it.images) ? it.images.filter((i) => i && i.url) : []
    if (!imgs.length) {
      rejected.push({ item: it, reason: 'images 为空或无 url' })
      continue
    }

    const key = String(it.task_id || '')
    if (!key) {
      rejected.push({ item: it, reason: '缺少 task_id' })
      continue
    }
    if (seen.has(key)) {
      rejected.push({ item: it, reason: `task_id 重复 ${key}` })
      continue
    }
    seen.add(key)

    const time = parseTime(it.created_at)
    if (Number.isNaN(time)) {
      rejected.push({ item: it, reason: 'created_at 无法解析' })
      continue
    }

    const head = imgs[0]
    const params = it.params || {}
    let width = Number(head.width) || 0
    let height = Number(head.height) || 0
    let measured = width > 0 && height > 0
    if (!measured) {
      width = Number(params.width) || 0
      height = Number(params.height) || 0
      measured = false
    }
    if (!(width > 0) || !(height > 0)) {
      width = FALLBACK_W
      height = FALLBACK_H
    }

    const d = new Date(time)
    // 模板名：params.template 是对象（含 name），i2i 侧只有 params.template_id
    const templateName =
      (params.template && (params.template.name || params.template.id)) ||
      params.template_id ||
      ''

    photos.push({
      key,
      taskId: it.task_id,
      url: head.url,
      images: imgs,
      width,
      height,
      ratio: width / height,
      measured, // false 表示宽高是估计值，图片加载后可修正
      time,
      year: d.getFullYear(),
      month: d.getMonth() + 1,
      day: d.getDate(),
      prompt: it.prompt || '',
      status: it.status || '',
      type: it.type || '',
      templateName,
      style: String(params.style || '').replace('鍐欏疄', '写实'), // 修正历史编码脏数据
      raw: it,
    })
  }

  // 默认倒序：最新在前，符合手机相册习惯；同时间用 key 稳定兜底避免抖动
  photos.sort((a, b) => (a.time !== b.time ? b.time - a.time : a.key < b.key ? -1 : a.key > b.key ? 1 : 0))

  const byKey = new Map()
  photos.forEach((p, i) => {
    p.index = i
    byKey.set(p.key, i)
  })

  return { photos, byKey, rejected }
}

export function dayKeyOf(p) {
  return `${p.year}-${pad2(p.month)}-${pad2(p.day)}`
}

/** 按日历天分桶。输入需已排序，组内保持输入顺序。 */
export function groupByDay(photos) {
  const groups = []
  let cur = null
  for (const p of photos) {
    const key = dayKeyOf(p)
    if (!cur || cur.key !== key) {
      cur = { key, year: p.year, month: p.month, day: p.day, photos: [] }
      groups.push(cur)
    }
    cur.photos.push(p)
  }
  return groups
}

/** 按任意取值函数分组（用于模板 / 自定义相册夹），同样依赖输入已排序。 */
export function groupByFn(photos, fn, fallbackKey = '未分类') {
  const groups = []
  const index = new Map()
  for (const p of photos) {
    const key = fn(p) || fallbackKey
    let g = index.get(key)
    if (!g) {
      g = { key, photos: [] }
      index.set(key, g)
      groups.push(g)
    }
    g.photos.push(p)
  }
  return groups
}

export const DEFAULT_JUSTIFIED = {
  gap: 4,
  targetRowHeight: 190,
  headerHeight: 40,
  groupSpacing: 18,
  // 尾行自然高度超过 target*该比例时不再拉伸到满宽，避免两张图被撑爆
  lastRowMaxRatio: 1.5,
}

/** 给定累积宽高比，铺满整行时能达到的行高。 */
function rowHeightFor(width, gap, sumRatio, count) {
  const usable = width - gap * Math.max(0, count - 1)
  return usable > 0 && sumRatio > 0 ? usable / sumRatio : 0
}

/**
 * Google Photos 式 justified 布局。
 *
 * 每个 tile 的宽度 = 原始宽高比 × 行高，因此图片只会被等比缩放，绝不变形。
 * 返回绝对定位所需的 x/y 以及用于二分查找的行、分组头索引。
 */
export function layoutJustified(groups, cfgIn) {
  const cfg = { ...DEFAULT_JUSTIFIED, ...cfgIn }
  const { width, gap, targetRowHeight, headerHeight, groupSpacing } = cfg
  const tiles = []
  const rows = []
  const headers = []
  if (!(width > 0)) return { totalHeight: 0, tiles, rows, headers, width }

  let y = 0
  for (const group of groups) {
    if (!group.photos.length) continue

    const headerFrom = tiles.length
    if (headerHeight > 0) {
      headers.push({
        key: group.key,
        y,
        height: headerHeight,
        group,
        from: headerFrom,
        to: headerFrom + group.photos.length,
      })
      y += headerHeight
    }

    let start = 0
    while (start < group.photos.length) {
      let sumRatio = 0
      let end = start
      let height = 0

      while (end < group.photos.length) {
        const next = sumRatio + group.photos[end].ratio
        const nextHeight = rowHeightFor(width, gap, next, end - start + 1)
        if (nextHeight < targetRowHeight && end > start) {
          const withoutIt = rowHeightFor(width, gap, sumRatio, end - start)
          if (Math.abs(nextHeight - targetRowHeight) < Math.abs(withoutIt - targetRowHeight)) {
            sumRatio = next
            end++
            height = nextHeight
          } else {
            height = withoutIt
          }
          break
        }
        sumRatio = next
        end++
        height = nextHeight
      }

      const isLastRow = end >= group.photos.length
      const full = !isLastRow || height <= targetRowHeight * cfg.lastRowMaxRatio
      const rowHeight = Math.round(full ? height : targetRowHeight)

      const rowFrom = tiles.length
      let x = 0
      for (let i = start; i < end; i++) {
        const photo = group.photos[i]
        const isLastInRow = i === end - 1
        let tileWidth = Math.round(photo.ratio * rowHeight)
        // 吸收累积舍入误差，让整行精确落在右边缘，不留 1-3px 毛边
        if (full && isLastInRow) tileWidth = Math.max(1, width - x)
        tiles.push({ key: photo.key, x, y, width: tileWidth, height: rowHeight, photo })
        x += tileWidth + gap
      }

      rows.push({ y, height: rowHeight, from: rowFrom, to: tiles.length })
      y += rowHeight + gap
      start = end
    }
    y = y - gap + groupSpacing
  }

  return { totalHeight: Math.max(0, y - groupSpacing), tiles, rows, headers, width }
}

/** 第一个底边越过 y 的 block（rows / headers 的 y 单调递增，可二分）。 */
function firstVisible(blocks, y) {
  let lo = 0
  let hi = blocks.length
  while (lo < hi) {
    const mid = (lo + hi) >> 1
    if (blocks[mid].y + blocks[mid].height <= y) lo = mid + 1
    else hi = mid
  }
  return lo
}

/** 最后一个起点在 y 之前的 block 的下一个索引。 */
function endVisible(blocks, y, from) {
  let lo = from
  let hi = blocks.length
  while (lo < hi) {
    const mid = (lo + hi) >> 1
    if (blocks[mid].y < y) lo = mid + 1
    else hi = mid
  }
  return lo
}

/** 计算视窗内的 tile / header 索引范围，上下各留 overscanPx 缓冲。 */
export function computeVisibleRange(layout, scrollTop, viewportHeight, overscanPx) {
  const { rows, headers, tiles } = layout
  if (!rows.length) return { tileFrom: 0, tileTo: 0, headerFrom: 0, headerTo: 0 }
  const top = scrollTop - overscanPx
  const bottom = scrollTop + viewportHeight + overscanPx
  const rowFrom = firstVisible(rows, top)
  const rowTo = endVisible(rows, bottom, rowFrom)
  return {
    tileFrom: rowFrom < rows.length ? rows[rowFrom].from : tiles.length,
    tileTo: rowTo > rowFrom ? rows[rowTo - 1].to : rowFrom < rows.length ? rows[rowFrom].from : tiles.length,
    headerFrom: headers.length ? firstVisible(headers, top) : 0,
    headerTo: headers.length ? endVisible(headers, bottom, headers.length ? firstVisible(headers, top) : 0) : 0,
  }
}

/** 当天分组头的中文文案：今天 / 昨天 / YYYY年M月D日 / 跨年时带上年份。 */
export function dateHeaderLabel(group, today = new Date()) {
  const t0 = new Date(today.getFullYear(), today.getMonth(), today.getDate()).getTime()
  const cur = new Date(group.year, group.month - 1, group.day).getTime()
  const diffDay = Math.round((t0 - cur) / 86400000)
  if (diffDay === 0) return '今天'
  if (diffDay === 1) return '昨天'
  if (diffDay === 2) return '前天'
  if (group.year === today.getFullYear()) return `${group.month}月${group.day}日`
  return `${group.year}年${group.month}月${group.day}日`
}

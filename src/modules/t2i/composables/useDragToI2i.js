import { ref, computed } from 'vue'
import { useRouter } from 'vue-router'
import { I2I_MODES } from '../../i2i/constants/i2iModes.js'
import { setPendingDrop } from '../../shared/dragToI2iIntent.js'

// 长按拖拽 → 投放到「图生图子页签」（单例状态机）
//
// 交互参考 Apple iOS 拖放（HIG Drag and Drop）+ Liquid Glass 视觉语言：
//   1. 长按 ~320ms 后"抬起"（lift）：缩略图脱离网格、放大并投影，原位置留凹槽；
//   2. 抬起瞬间从页头下方"拉出"投放抽屉（morphing 展开 + 单元格错峰入场）；
//   3. 拖拽中跟手倾斜（速度映射倾角），靠近目标时产生磁吸（ghost 向目标中心靠拢）；
//   4. 命中目标高亮放大；松手 → 形变落入目标（morph）→ 跳转并填图；
//   5. 未命中 → 回弹到原位（overshoot 弹簧），不产生任何副作用。
//
// 采用 Pointer Events 统一鼠标/触摸；未抬起即移动超过容差 → 判定为滚动/点击，放行。

let __inst = null

const LONGPRESS_MS = 320   // 长按阈值：iOS 约 0.5s，Web 上 320ms 更跟手
const TOLERANCE_PX = 10    // 抬起前允许的抖动，超过则取消长按（让位给滚动）
const MAGNET = 0.18        // 磁吸强度：ghost 向目标中心靠拢比例
const NEAR_PX = 110        // 未直接覆盖时的"就近吸附"判定半径
const MAX_TILT = 8         // 最大跟手倾角（度）

function now() {
  return (typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now()
}

export function useDragToI2i() {
  if (__inst) return __inst

  const router = useRouter()
  const reduced = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches)

  // ---------------- 响应式状态（拖拽层据此渲染） ----------------
  const active = ref(false)      // 已抬起，正在拖拽
  const settling = ref(false)    // 收尾中（落入 / 回弹）
  const droppedKey = ref('')     // 落入的目标模式 key
  const item = ref(null)         // 被拖的图片 { url, seed, width, height }
  const hoverKey = ref('')       // 当前命中的模式 key
  const px = ref(0); const py = ref(0)   // 指针位置
  const gx = ref(0); const gy = ref(0)   // ghost 位置（含磁吸偏移）
  const tilt = ref(0)            // 跟手倾角
  const dockTop = ref(120)       // 抽屉顶端 = 页头底部 + 间距

  const showDock = computed(() => active.value && !settling.value && !pickingImages.value)
  const modes = I2I_MODES

  // 多图任务：命中目标后需要先弹出选择器让用户挑选
  const pickingImages = ref(false)
  const pendingModeKey = ref('')
  const selectedImageUrls = ref([])

  // ---------------- 非响应式内部状态 ----------------
  const targets = new Map()      // modeKey -> HTMLElement（由投放层注册）
  let pressTimer = null
  let pressing = false
  let pendingItem = null         // 长按待激活的 item（onPointerDown 暂存，lift 时才挂到响应式 item）
  let sx = 0; let sy = 0
  let lastX = 0; let lastT = 0
  let srcRect = null             // 原缩略图 rect（回弹落点）
  let suppressUntil = 0          // 拖拽结束后抑制 click 的时间戳

  function registerTarget(key, el) {
    if (el) targets.set(key, el)
    else targets.delete(key)
  }

  // 抽屉锚定在文生图页头正下方，视觉上"从标题下拉出"
  function measureDockTop() {
    const head = document.querySelector('.t2i.page .page-head')
    if (!head) return
    const r = head.getBoundingClientRect()
    dockTop.value = Math.round(r.bottom + 10)
  }

  function lift(cx, cy) {
    pressing = false
    active.value = true
    settling.value = false
    droppedKey.value = ''
    hoverKey.value = ''
    tilt.value = 0
    px.value = cx; py.value = cy
    gx.value = cx; gy.value = cy
    measureDockTop()
    // 触感反馈（支持的设备）；不支持时静默
    if (navigator.vibrate) { try { navigator.vibrate(12) } catch (e) { /* 忽略 */ } }
  }

  function hitTest(cx, cy) {
    let best = ''
    let bestD = Infinity
    targets.forEach((el, key) => {
      if (!el || !el.isConnected) return
      const r = el.getBoundingClientRect()
      const pad = 8
      if (cx >= r.left - pad && cx <= r.right + pad && cy >= r.top - pad && cy <= r.bottom + pad) {
        best = key; bestD = -1
        return
      }
      if (bestD === -1) return
      const dx = cx - (r.left + r.width / 2)
      const dy = cy - (r.top + r.height / 2)
      const d = Math.sqrt(dx * dx + dy * dy)
      if (d < bestD && d < NEAR_PX) { bestD = d; best = key }
    })
    return best
  }

  function onPointerDown(it, ev) {
    if (active.value) return
    if (ev.button != null && ev.button !== 0) return     // 只响应主键
    const el = ev.currentTarget
    if (!el || !it || !it.url) return
    if (pressTimer) { clearTimeout(pressTimer); pressTimer = null }
    // 关键：这里只暂存 pendingItem，**不**立即挂到 item.value。
    // 旧实现 pointerdown 就 item.value=it，但 click（短按抬起 / 移动超容差 / 滚动）路径
    // 都走不到 lift，于是 item.value 残留 → T2iDragLayer `<div v-if="item">` 永远 true，
    // ghost 元素以 translate(-50%, -50%) 落在屏幕 (-67.84, -67.84) 附近，被 header 遮挡
    // 大部分但露出右下角，看起来就是「左上角一截图片」"F5 后没了，下次点放大又出现"。
    pendingItem = it
    srcRect = el.getBoundingClientRect()
    sx = ev.clientX; sy = ev.clientY
    lastX = ev.clientX; lastT = now()
    pressing = true
    const cx = ev.clientX; const cy = ev.clientY
    pressTimer = setTimeout(() => {
      pressTimer = null
      if (pressing) {
        item.value = pendingItem
        pendingItem = null
        lift(cx, cy)
      } else {
        pendingItem = null
      }
    }, LONGPRESS_MS)
  }

  function onMove(ev) {
    if (pressing) {
      // 未抬起就大幅移动 → 用户在滚动/点击，放弃长按
      if (Math.abs(ev.clientX - sx) > TOLERANCE_PX || Math.abs(ev.clientY - sy) > TOLERANCE_PX) {
        pressing = false
        if (pressTimer) { clearTimeout(pressTimer); pressTimer = null }
      }
      return
    }
    if (!active.value || settling.value) return
    px.value = ev.clientX; py.value = ev.clientY

    // 跟手倾斜：水平速度映射为倾角，指数平滑收敛（Apple 拖拽惯性感）
    const t = now()
    const dt = Math.max(1, t - lastT)
    const vx = (ev.clientX - lastX) / dt
    lastX = ev.clientX; lastT = t
    const want = Math.max(-MAX_TILT, Math.min(MAX_TILT, vx * 6))
    tilt.value = tilt.value + (want - tilt.value) * 0.28

    const hit = hitTest(ev.clientX, ev.clientY)
    hoverKey.value = hit || ''
    if (hit) {
      const el = targets.get(hit)
      if (el) {
        const r = el.getBoundingClientRect()
        const cx = r.left + r.width / 2
        const cy = r.top + r.height / 2
        gx.value = ev.clientX + (cx - ev.clientX) * MAGNET
        gy.value = ev.clientY + (cy - ev.clientY) * MAGNET
        return
      }
    }
    gx.value = ev.clientX; gy.value = ev.clientY
  }

  function reset() {
    active.value = false
    settling.value = false
    pickingImages.value = false
    pendingModeKey.value = ''
    selectedImageUrls.value = []
    droppedKey.value = ''
    hoverKey.value = ''
    item.value = null
    srcRect = null
    tilt.value = 0
  }

  function toggleImage(url) {
    const idx = selectedImageUrls.value.indexOf(url)
    if (idx >= 0) selectedImageUrls.value.splice(idx, 1)
    else selectedImageUrls.value.push(url)
  }

  function confirmPick() {
    const key = pendingModeKey.value
    const it = item.value
    if (!key || !selectedImageUrls.value.length || !it || !it.images) {
      cancelPick()
      return
    }
    const orderMap = new Map(it.images.map((img, i) => [img.url, i]))
    const items = selectedImageUrls.value
      .map((url) => {
        const img = it.images[orderMap.get(url)]
        if (!img || !img.url) return null
        return { url: img.url, seed: img.seed, width: img.width, height: img.height }
      })
      .filter(Boolean)
    if (!items.length) { cancelPick(); return }
    setPendingDrop({ modeKey: key, items })
    router.push('/img2img').catch(() => { /* 重复路由忽略 */ })
    reset()
  }

  function cancelPick() {
    pickingImages.value = false
    pendingModeKey.value = ''
    selectedImageUrls.value = []
    reset()
  }

  function onUp() {
    if (pressTimer) { clearTimeout(pressTimer); pressTimer = null }
    if (pressing) { pressing = false; return }   // 未抬起 → 普通点击/滚动，放行
    if (!active.value || settling.value) return

    // 抑制紧随 pointerup 的那次 click（否则会误触发缩略图「放大预览」）。
    // 窗口从松手起算且只覆盖很短时间——若从抬起(320ms前)起算，投放后跳转到
    // 图生图页仍会残留数百毫秒的点击被吞，手感像卡住。
    suppressUntil = now() + 250
    settling.value = true
    const key = hoverKey.value
    if (key) {
      // 落入：先播形变，再跳转（Apple：先 morph 后转场）
      const it = item.value
      const images = (it && it.images) || []
      if (images.length > 1) {
        // 多图任务：弹出选择器让用户挑选，先不跳转
        droppedKey.value = key
        active.value = false
        settling.value = false
        pendingModeKey.value = key
        pickingImages.value = true
        selectedImageUrls.value = [it.url].filter(Boolean)
        return
      }
      droppedKey.value = key
      setTimeout(() => {
        setPendingDrop({ modeKey: key, items: [it] })
        router.push('/img2img').catch(() => { /* 重复路由忽略 */ })
        reset()
      }, reduced ? 0 : 260)
    } else {
      // 取消：回弹到原缩略图位置
      if (srcRect) {
        gx.value = srcRect.left + srcRect.width / 2
        gy.value = srcRect.top + srcRect.height / 2
      }
      tilt.value = 0
      setTimeout(() => reset(), reduced ? 0 : 400)
    }
  }

  function cancel() {
    if (pickingImages.value) { cancelPick(); return }
    if (!active.value) {
      if (pressTimer) { clearTimeout(pressTimer); pressTimer = null }
      pressing = false
      return
    }
    if (settling.value) return
    settling.value = true
    hoverKey.value = ''
    if (srcRect) {
      gx.value = srcRect.left + srcRect.width / 2
      gy.value = srcRect.top + srcRect.height / 2
    }
    tilt.value = 0
    setTimeout(() => reset(), reduced ? 0 : 320)
  }

  // ---------------- 全局监听（整个会话只注册一次） ----------------
  window.addEventListener('pointermove', onMove, { passive: true })
  window.addEventListener('pointerup', onUp)
  window.addEventListener('pointercancel', cancel)
  window.addEventListener('keydown', (e) => { if (e.key === 'Escape') cancel() })
  // 拖拽刚结束时抑制紧随的 click，否则会误触发缩略图的「放大预览」
  document.addEventListener('click', (e) => {
    if (now() < suppressUntil) {
      e.stopPropagation()
      e.preventDefault()
    }
  }, true)

  __inst = {
    modes,
    active, settling, droppedKey, item, hoverKey,
    px, py, gx, gy, tilt, dockTop,
    showDock, reduced,
    pickingImages, selectedImageUrls,
    registerTarget, onPointerDown, cancel,
    toggleImage, confirmPick, cancelPick,
  }
  return __inst
}

export default useDragToI2i

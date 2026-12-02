// 跨模块「拖拽投放意图」桥接
//
// 需求：文生图 / 在线生图的结果缩略图，长按拖到某个「图生图子页签」上，
//       松手后跳到图生图页面、切到该页签、并把这张图填入源图输入栏。
//       若原始任务包含多张图片，先弹出选择器让用户挑选一张或多张，
//       再一次性带到图生图页面。
//
// 为什么需要桥接（而不是在文生图里直接调 useI2i）：
//   useI2i() 是单例，内部调用了 onMounted / onActivated / onDeactivated 等生命周期
//   钩子。若在文生图（t2i）的组件树里实例化它，这些钩子会挂到 t2i 组件上：
//     · onMounted    → 提前拉取图生图模板/历史（无谓请求）
//     · onDeactivated → 文生图页失活时去停图生图的轮询（越权副作用）
//   因此改为：t2i 侧只登记「意图」并跳路由，由 Img2Img 页面在自己的 setup 上下文内
//   消费该意图（此时 useI2i 已在 i2i 自己的组件树中正常实例化）。
let pending = null

/** 登记一次投放意图（覆盖式：只保留最后一次）
 *  payload.items 为选中的图片数组，至少一张 */
export function setPendingDrop(payload) {
  pending = payload || null
}

/** 消费并清空意图；无意图时返回 null */
export function consumePendingDrop() {
  const p = pending
  pending = null
  return p
}

/** 只读取，不清空（便于调试/测试） */
export function peekPendingDrop() {
  return pending
}

// 注：提示词反推「引用到文生图」的桥接已统一收敛到
//     src/modules/shared/promptToT2iIntent.js（setPendingPromptT2i / consumePendingPromptT2i），
//     由 Txt2Img 页面在自身 setup 上下文消费（与创意工坊「送文生图」共用同一通道）。
//     此处不再重复实现，避免双桥接歧义。

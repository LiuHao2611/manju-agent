// 跨模块「提示词送入文生图」意图桥接
//
// 需求：创意工坊画面卡的「🎨 送文生图」→ 复制正/负面提示词 + 跳转本地文生图页面并自动填入。
// 为什么用桥接（同 dragToI2iIntent 的理由）：
//   useT2i() 是单例且内部挂了 onMounted / onActivated 生命周期钩子；在创意工坊组件树里
//   直接实例化会把文生图的生命周期挂到创意工坊页（无谓请求 + 越权停轮询）。
//   故：创意工坊只登记意图 + router.push('/txt2img')，由文生图页面在自身 setup 上下文消费。
let pending = null

/** 登记一次「送入文生图」意图（覆盖式：只保留最后一次） */
export function setPendingPromptT2i(payload) {
  pending = payload || null
}

/** 消费并清空意图；无意图时返回 null */
export function consumePendingPromptT2i() {
  const p = pending
  pending = null
  return p
}

/** 只读取，不清空（便于调试/测试） */
export function peekPendingPromptT2i() {
  return pending
}

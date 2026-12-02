import { reactive, watch } from 'vue'

// 全局缓存：同一 key 在多个组件间共享同一个 reactive 实例。
// 此前每个组件各自 usePersistedState 会创建独立的 reactive 副本，导致
// 「同一 localStorage key 在父/子组件间不同步」（典型症状：ProjectModelBar
// 顶部选了模型 A，但 ProjectPlanning 的 buildSplitPayload 读到旧快照、实际
// 请求发的是模型 B —— 即「没按顶部选的模型走」）。单例化后任意组件改 state
// 其他组件立即可见，并统一写回 localStorage。
const _store = new Map()

// 创建一个「刷新不丢」的响应式状态：初始化时从 localStorage 读取，
// 之后任意字段变化都自动写回 localStorage（深度监听）。
export function usePersistedState(key, defaults) {
  const cached = _store.get(key)
  if (cached) return cached
  let init = { ...defaults }
  try {
    const raw = localStorage.getItem(key)
    if (raw) init = { ...defaults, ...JSON.parse(raw) }
  } catch (e) { /* 忽略损坏数据 */ }
  const state = reactive(init)
  watch(state, () => {
    try { localStorage.setItem(key, JSON.stringify(state)) } catch (e) { /* 容量/隐私模式忽略 */ }
  }, { deep: true })
  _store.set(key, state)
  return state
}

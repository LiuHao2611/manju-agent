import { usePersistedState } from './usePersist'

// 全局创作模式（2026-09-18 顶部全局模型选择）：online = 在线创作 / local = 本地创作
// - 单例化：任意组件读写同一 reactive 实例并统一写回 localStorage（usePersistedState 已做模块级缓存）
// - 切换 local 后：LLM 走本地 Ollama、生图走本地 ComfyUI；在线选项在顶部隐藏且不被引用
export const createMode = usePersistedState('wn_create_mode', { value: 'online' })

export function useCreateMode() {
  return { mode: createMode } // reactive：createMode.value === 'online' | 'local'
}

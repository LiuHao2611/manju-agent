// 创意工坊·词典浏览最近使用分类（持久化 localStorage）
// 词典浏览「宇宙视图」默认展示最近 3 个分类放大居中，每次加词命中后把对应 group
// 推到队首。Vue3 单例：多组件复用同一份响应式数据。
import { reactive } from 'vue'

const KEY = 'wn_recent_lexicon_groups'
const MAX = 6

function load() {
  try {
    const raw = localStorage.getItem(KEY)
    if (!raw) return []
    const arr = JSON.parse(raw)
    return Array.isArray(arr) ? arr.filter((x) => typeof x === 'string') : []
  } catch {
    return []
  }
}

const state = reactive({ groups: load() })

function persist() {
  try { localStorage.setItem(KEY, JSON.stringify(state.groups)) } catch { /* ignore */ }
}

export function useRecentLexiconGroups() {
  return {
    groups: state.groups,
    /** 标记某 group 被使用（移到队首，去重，截断 MAX）。 */
    touch(group) {
      if (!group) return
      const i = state.groups.indexOf(group)
      if (i >= 0) state.groups.splice(i, 1)
      state.groups.unshift(group)
      if (state.groups.length > MAX) state.groups.length = MAX
      persist()
    },
    /** 取前 N 个；不足 N 时用 fallback 补足。 */
    top(n, fallback = []) {
      const out = state.groups.slice(0, n)
      for (const g of fallback) {
        if (out.length >= n) break
        if (!out.includes(g)) out.push(g)
      }
      return out.slice(0, n)
    },
  }
}
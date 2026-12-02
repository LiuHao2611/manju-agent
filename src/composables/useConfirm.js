// 全局自研确认/告警弹窗（替代浏览器原生 confirm / ElMessageBox）
// 用法：
//   确认：const confirm = useConfirm().open; if (!await confirm({title, message})) return
//   报错：await useConfirm().alertError({ title: '生成失败', message: errText })
//
// 说明：ElMessageBox 在本项目 build 后不渲染（铁律，见 ProjectFragmentEditor.vue /
//       RoleEditorModal.vue / Assets.vue 注释），故统一走本自研弹窗。
//
// alertError 是「必须点确定才消失」的报错弹窗：隐藏取消按钮、禁用点遮罩与 Esc
// 关闭。原因：生图报错（尤其 ComfyUI 400 的 node_errors）通常很长，toast 一闪
// 而过用户来不及看清，更没法复制排查。
import { reactive } from 'vue'

const state = reactive({
  visible: false,
  title: '',
  message: '',
  confirmText: '确定',
  cancelText: '取消',
  danger: false,
  alertOnly: false,
  resolver: null,
  // 输入模式（替代 window.prompt，铁律：禁止浏览器原生弹窗）
  inputMode: false,
  inputValue: '',
  inputPlaceholder: '',
})

function _close(result) {
  if (state.resolver) {
    const r = state.resolver
    state.resolver = null
    // 输入模式：确定返回输入值，取消返回 null（与 window.prompt 语义一致）
    r(state.inputMode ? (result ? state.inputValue : null) : result)
  }
  state.visible = false
  state.inputMode = false
}

// 新的弹窗顶掉旧的时，先结算掉悬空的 resolver，避免 Promise 永久挂起（内存/逻辑泄漏）
function _settlePending() {
  if (state.resolver) {
    const r = state.resolver
    state.resolver = null
    r(false)
  }
}

// 报错文案来自后端 / ComfyUI，可能含 < > & 等字符；弹窗用 v-html 渲染，必须转义：
// ①防注入；②避免报错里的尖括号被当成标签吃掉，导致用户看不全错误内容。
function _escapeHtml(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

export function useConfirm() {
  const open = (opts = {}) => {
    _settlePending()
    state.title = opts.title || '确认'
    state.message = opts.message || ''
    state.confirmText = opts.confirmText || '确定'
    state.cancelText = opts.cancelText || '取消'
    state.danger = !!opts.danger
    state.alertOnly = false
    state.inputMode = false
    state.visible = true
    return new Promise((resolve) => {
      state.resolver = resolve
    })
  }

  /**
   * 输入弹窗（替代 window.prompt，铁律：禁止浏览器原生弹窗）。
   * 用法：const name = await useConfirm().prompt({ title, value, placeholder })
   * 返回：点确定 → 输入的字符串（trim 后）；点取消/遮罩/Esc → null。
   */
  const prompt = (opts = {}) => {
    _settlePending()
    state.title = opts.title || '请输入'
    state.message = opts.message || ''
    state.confirmText = opts.confirmText || '确定'
    state.cancelText = opts.cancelText || '取消'
    state.danger = false
    state.alertOnly = false
    state.inputMode = true
    state.inputValue = opts.value || ''
    state.inputPlaceholder = opts.placeholder || ''
    state.visible = true
    return new Promise((resolve) => {
      state.resolver = resolve
    })
  }

  /**
   * 报错弹窗：仅一个「确定」按钮，必须点击才关闭（点遮罩 / Esc 均无效）。
   * 用于生图 / 导入等失败场景，保证长报错可被看清并复制。
   */
  const alertError = (opts = {}) => {
    _settlePending()
    state.title = opts.title || '操作失败'
    state.message = _escapeHtml(opts.message || '未知错误')
    state.confirmText = opts.confirmText || '确定'
    state.cancelText = ''
    state.danger = false
    state.alertOnly = true
    state.inputMode = false
    state.visible = true
    return new Promise((resolve) => {
      state.resolver = resolve
    })
  }

  /**
   * 成功/提示弹窗（2026-09-10 新增）：与 alertError 同款单按钮，但标题不染红。
   * 用途：保存配方/收藏等需要明确反馈但不是报错的场景。
   * 行为：仅一个「确定」按钮，必须点击才关闭（点遮罩 / Esc 均无效）。
   */
  const alertInfo = (opts = {}) => {
    _settlePending()
    state.title = opts.title || '操作成功'
    state.message = _escapeHtml(opts.message || '')
    state.confirmText = opts.confirmText || '确定'
    state.cancelText = ''
    state.danger = false
    state.alertOnly = false   // 关键：不要 is-alert（否则标题会变红 #ff6b6b）
    state.inputMode = false
    state.visible = true
    return new Promise((resolve) => {
      state.resolver = resolve
    })
  }

  // ok 双重身份：① 无参 = 弹窗「确定」按钮点击处理器（关闭弹窗）；
  //              ② 传 {title,message} = 程序化成功提示 → 转发 alertInfo。
  // 【2026-09-10 修复】历史代码大量写 `confirm.ok({title,message})` 期望弹提示，
  // 但 ok 原本只做 _close()，传参被忽略 → 保存成功却"没提示"（保存配方/收藏等全部静默）。
  const ok = (opts) => {
    if (opts && typeof opts === 'object' && (opts.title || opts.message)) return alertInfo(opts)
    return _close(true)
  }
  const cancel = () => _close(false)
  // 点遮罩：告警模式不允许关闭，必须点确定
  const onMask = () => {
    if (state.alertOnly) return
    _close(false)
  }
  // Esc：同上
  const onEsc = () => {
    if (state.alertOnly) return
    _close(false)
  }
  return { open, prompt, alertError, alertInfo, ok, cancel, onMask, onEsc, state }
}

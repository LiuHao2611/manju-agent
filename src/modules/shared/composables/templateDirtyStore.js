/**
 * 模板脏状态共享 store（跨页面阻断「未保存的绑定」丢失）。
 *
 * 场景：用户在 TemplateManagerModal 给 EmptyLatentImage.width 点了 🔗 → 选了「宽」→
 * detail.workflow.width 变成 "{{width}}" → 前端流程图立刻显示「⟶ 宽 ▾」青色徽标。
 *
 * 但如果用户没点「💾 保存」就关掉弹窗、改去主页面按生成：
 *   - 提交体只发 template_id=tpl_xxx（不包含 detail.workflow）
 *   - 后端从 DB 读模板详情，workflow.width 仍是字面量 1280
 *   - _fill_placeholders 找不到 "{{width}}" → 不替换 → 出图用 1280
 *   - 用户看到「我设的 1024 怎么没生效？」（实际场景 2026-09-02 任务 acc31b39）
 *
 * 设计：模块级 ref + 写 setter（TemplateManagerModal 在 dirty 时调）+ 读 getter（useT2i/useI2i
 * 的 generate 调用前读）。TemplateManagerModal 关闭或保存后必须调 markClean()。
 *
 * 共享给 t2i/i2i 同 store，不分场景——同一时刻只能开一个管理弹窗。
 */
import { ref, computed } from 'vue'

const dirty = ref(false)
const dirtyTemplateId = ref(null)  // 当前 dirty 的模板 id（提示用户定位）
const dirtyTemplateName = ref('')

export function setTemplateDirty(tplId, tplName) {
  dirty.value = true
  dirtyTemplateId.value = tplId || null
  dirtyTemplateName.value = tplName || ''
}

export function markTemplateClean() {
  dirty.value = false
  dirtyTemplateId.value = null
  dirtyTemplateName.value = ''
}

export function useTemplateDirty() {
  return {
    dirty: computed(() => dirty.value),
    templateId: computed(() => dirtyTemplateId.value),
    templateName: computed(() => dirtyTemplateName.value),
    setDirty: setTemplateDirty,
    markClean: markTemplateClean,
  }
}
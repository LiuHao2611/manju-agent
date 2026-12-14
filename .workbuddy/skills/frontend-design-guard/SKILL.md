---
name: frontend-design-guard
description: "This skill MUST be loaded before ANY frontend task on the 万能短剧 platform (manju_agent / wn_app v2 pages) — creating, building, modifying, refactoring, adding components, changing layout/CSS, tuning interaction or visual design, and ANY navigation to a frontend page for review. It enforces a researched design-language standard (2026 Linear/Stripe/Vercel/shadcn + WCAG 2.2): typography scale, 8px spacing grid, semantic color, information density, affordance, empty/loading/error states, and a mandatory browser-screenshot self-check. Also use for: 前端设计, UI, 视觉, 布局, 交互, 样式, CSS, Vue 组件, 页面重构, 美化, 截图验收, 打开页面验收, 前端走查. Related skill manju-dev-guard covers backend/dev discipline; load BOTH for full-stack tasks."
agent_created: true
---

# 前端设计守卫 · 万能短剧 v2 界面

## Purpose

把「美观易懂 + 交互高效」从口号变成**可机器判定的门禁**。任何前端页面在交付前必须通过本 skill 的设计自检，否则视为不合格——即使功能测试全绿。

设计基准来自 2026 年主流实践（调研证据见 `references/research-2026.md`）：
- **Linear / Vercel**：quiet chrome、高信息密度、层级靠字重和间距而非边框、颜色只表达状态
- **Stripe**：表格即界面，数字右对齐、等宽、网格线弱化
- **shadcn/ui + Radix**：CSS 变量做 token、组件源码自有、a11y 内建
- **WCAG 2.2 AA**：正文对比 ≥4.5:1、点击目标 ≥24px、不靠颜色单独传递信息

## When to use（强制触发）

以下任一场景**必须先加载本 skill 再动手**，不得凭记忆：
- 新建 / 修改任何 `.vue` / `.css` / 前端 `.js`（尤其 `src/pages/`、`src/modules/`、`src/styles/ui-v2.css`）
- 调整布局、间距、字号、颜色、图标、按钮、表格、弹窗、空态
- 打开 / 跳转到前端页面做验收、走查、截图（**包括用户说"打开页面我看看"**）
- 新增或改动 `e2e/` 下的前端验收脚本
- 用户提到：设计、美观、UI、交互、布局、样式、可视化、冗余、人性化

全栈任务同时加载 `manju-dev-guard`（后端纪律），两者不互相替代。

## 强制前置（动手前，顺序不可省）

1. **读设计真源**：`src/styles/ui-v2.css`（--u2-* token 唯一真源）与 `docs/design/ui/README.md`。
   新组件只能用现有 token；**禁止新造颜色/字号/圆角数值**，确需新增先改 `ui-v2.css` 并在 commit 说明。
2. **判定页面形态**：本平台是**高密度创作工作台**，不是营销页。默认 sidebar/三栏 + 卡片/表格，
   不要大面积留白、不要装饰性渐变/阴影。
3. **画出信息层级**：动手前用一句话写出「这个页面用户 2 秒内该看到什么」，
   主操作是什么、放哪里（主操作必须在首屏或紧邻内容，禁止藏在页面底部要滚动）。
4. **列出三态**：每个新区块都要有 loading / empty / error 三态文案（沉浸感：用产品词，不出现开发词）。

## 设计硬规则（违反即返工）

### A. 排版与层级
- 字号阶梯固定 5 级，相邻级差 ≥1.25：标题 16/18、区块标题 13、正文 12、辅助 11、标注 10（工作台密度）。
  用 `--u2-f-ui` / `--u2-f-read` / `--u2-f-mono` 三役，禁止第 4 种字体。
- 正文行高 1.5–1.7；中文单行 25–40 字；等宽字体只用于数字/id/代码。
- 每个视图必须有且只有一个「视觉焦点」；并用 `squint test` 验证（眯眼看最先看到的是否是焦点）。

### B. 间距与布局（8px 网格）
- 只用 4/8/12/16/24/32 的倍数：组内 4–8，条目间 12–16，区块间 24，大区 32。
- 内容区高度随内容自适应（`min-height` + `auto`），禁止固定大高度制造空白（本案关系图 210px 空白即反例）。
- 左对齐统一基线；数字右对齐 + 等宽；表格表头 sticky。

### C. 颜色语义
- 中性色（--u2-void/surface/panel/raise/line/ink*）只做容器和文字；
  语义色（primary/amber/rose/run）**只表达状态**，且必须配文字/图标，不靠颜色单独传意。
- 状态色需有图例或标签说明（如关系类型六种色 → 筛选 chip 自带色点+文字）。
- 禁止纯装饰性彩色边框/渐变/发光；60-30-10 法则：中性 60%、辅助 30%、强调 ≤10%。

### D. 交互效率
- 主操作（新建/确认/提交）放首屏或紧邻内容；危险操作二次确认。
- 可点击元素必须有 cursor/hover/focus 三态 affordance，点击目标 ≥24px。
- 状态变化要有即时反馈（loading 禁用+文案、成功/失败的 toast 或内联提示），禁止静默。
- 空态给「下一步做什么」的按钮，不只写「暂无数据」。

### E. 反冗余
- 能用间距分组就不加边框；能用文字说明就不加图例之外的装饰。
- 同一信息不在两处重复展示（如面包屑重复项目名、树统计与中心统计口径不一致必须修）。
- 每加一个元素前问：它帮用户做决定/行动了吗？否 → 删。

## 执行流程（每次前端任务）

1. 完成「强制前置」四项。
2. 实现时逐条对照上面 A–E。
3. **机器自检**：运行 `python scripts/design_audit.py <改动的.vue或目录>`——
   检查硬编码颜色/字号越界/固定大高度/缺 aria/缺空态/点击目标偏小，
   输出 PASS/FAIL；FAIL 必须修到 PASS。
4. **浏览器验收（prove-it）**：用 Playwright 在真浏览器打开改动的页面，
   - 截图存进项目 `e2e/shots/<功能>/`，每张图对应一个断言；
   - 监听 `pageerror` 与 console error，任一报错即失败；
   - 逐项断言「用户可见行为」（数据落库后刷新可见、点击有反馈、状态可流转），
     禁止只断言变量名或内部函数。
5. **视觉自检**：**必须实际用 ViewImage 查看截图**，对照上面 5 个问题逐条检查：
   焦点是否唯一？是否有大片空白？层级是否清楚？颜色是否有含义？是否有冗余？
   发现问题 → 修 → 重新截图 → 再看，直到通过。禁止「截图存了但没看」就交付。
6. 交付按 prove-it 格式写明：做了什么 / 测试命令与通过数 / 截图路径 / commit / 未验证项。

## 反例库（本项目真实踩坑）

见 `references/anti-patterns.md`。每轮交付前扫一遍，防止重犯：
- 固定高度 210px 图谱区 + 空着的半屏相关场次 → 50% 画面空白
- 所有区块同款 1px 边框 + 同字重 → 层级扁平
- 加关系表单在页面底部 → 主操作要滚动才能用
- 六类关系色无图例 → 颜色无含义
- LF 换行写 bat → 双击报"'----' 不是内部或外部命令"（非前端但同类：改完不实跑）

## Resources
- `references/research-2026.md` —— 调研证据：2026 设计系统/GitHub 项目/社区原则与出处
- `references/anti-patterns.md` —— 本项目反例与修正对照
- `scripts/design_audit.py` —— 静态设计门禁（只读扫描，退出码判定）

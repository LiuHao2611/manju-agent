# 2026 前端设计语言 · 深度调研证据

调研日期：2026-12-07。目的：为 `frontend-design-guard` 提供可追溯依据，避免"凭审美拍脑袋"。
本文件只记录**能落成本平台门禁**的结论；来源 URL 一并保留以便复核。

## 1. 主流设计系统 / 产品（2026）

| 来源 | 可落地的结论 | 出处 |
|---|---|---|
| Linear | dark-first、quiet chrome、高密度但靠"非必要不放"实现；一次只展示一层细节；键盘优先 → 本平台三栏工作台保持，去掉装饰性边框 | https://adminlte.io/blog/saas-dashboard-design-examples/ |
| Vercel | 单色体系，层级靠 spacing + type weight；status 色（绿/黄/红）承载全部语义 → 对应"颜色只表达状态" | 同上 |
| Stripe | 表格即主界面；数字右对齐 + tabular figures + 弱化网格线；图表只做摘要 → 本平台事件表/任务表照此 | 同上 |
| shadcn/ui + Radix | CSS 变量 token（`:root` + `.dark`）、源码自有、a11y 内建（键盘/焦点/ARIA）→ 本平台 `--u2-*` 已是这套，必须复用 | https://www.pkgpulse.com/blog/shadcn-vs-park-ui-vs-melt-ui-2026 |
| 2026 组件库格局 | "copy-paste + headless" 成主流；WCAG 2.2 从加分项变硬门槛（欧盟 EAA 2025-06 生效）；Tailwind 与 CSS 变量做主题成为默认 | https://www.renrendaima.com/wap/article/2376.html |
| GitHub UI Kit 排名 2026 | 企业后台/复杂系统用 Ant Design/MUI；Vue 3 用 Element Plus/Naive UI；无样式原语 Radix/Base UI → 本项目 Vue3 + 自建 u2 token，方向一致 | https://university.tenten.co/t/topic/2456 |
| GitHub design-expert skill | 直接给出可执行规格：字号阶梯 5 级、8px 网格、WCAG 对比 4.5:1、行高 1.4–1.7；并明确禁止 Inter/Roboto/Arial 作为"AI slop" → 本项目已有 Inter Tight/IBM Plex Mono，符合要求 | https://github.com/Fusengine/codex-plugins/blob/main/plugins/design-expert/skills/design-web/references/ui-visual-design.md |

## 2. 社区/论坛共识（可视化与交互）

| 来源 | 结论 | 出处 |
|---|---|---|
| Web Design Principles, Shown Not Told | 六条可执行原则：visual hierarchy / whitespace / contrast(≥4.5:1) / alignment / proximity / tap target(≥24px)；"布局不对时按顺序查，第一个失败的就是根因"；"先用间距分组再加边框" | https://we.inc/guides/web-design-principles |
| 视觉层级设计实战 | F 型/Z 型动线；眯眼测试（2 秒记住什么）；若每个区块都大标题+粗框+强阴影，用户更快放弃 | https://pixelcake.com.tw/posts/visual-hierarchy-design |
| 视觉设计原则简明指南 | 60-30-10 配色；正文 14–18px、行高 1.4–1.6；全页字体 ≤3 种；避免只靠颜色传意（色盲） | https://dev.to/_0c004e5fde78250aee362/shi-jue-she-ji-yuan-ze-jian-ming-zhi-nan-4ehn |
| 中文排版层级 | 相邻字号差需 ≥1.25，<1.5 倍只会被当成"排版不齐"；中文单行 25–40 字；三级灰阶；8pt 网格（组内 8–12、条目 16–24、组间 32–48）；留白占比 40–60% | https://www.bjdodo.com/contents/17/2735.html |
| Dashboard 2026 实践 | 侧栏 240–280px；首屏 4–6 个 KPI 上限；表格行高 48–52（舒适）/36–40（密集）；表头 sticky、数字右对齐；每个组件要有 loading/empty/error 三态；"a dashboard is a cockpit, not a report" | https://artofstyleframe.com/blog/dashboard-design-patterns-web-apps/ |

## 3. 收敛出的本平台硬规则

把上面所有来源收敛成 6 条门禁（对应 SKILL.md 的 A–E）：

1. **字号 5 级阶梯**（工作台 10/11/12/13/16-18，级差 ≥1.25），三役字体，禁止第 4 种。
2. **8px 间距网格**，只用 4/8/12/16/24/32；先靠间距分组，再加边框。
3. **颜色 = 语义**：中性色只做容器/文字，语义色只做状态且配文字；60-30-10。
4. **信息密度优先**：工作台不是营销页；固定大高度造成空白是反例；内容自适应高度。
5. **主操作前置 + 三态齐全**：首屏可达；loading/empty/error 都要写产品词。
6. **可访问性底线**：WCAG 2.2 AA（对比 ≥4.5:1、点击目标 ≥24px、不靠颜色单独传意）。

## 4. 反证：本平台实例（为什么要立这套规矩）

对 `e2e/shots/module-01-relation/2026-12-07T09-44-37/01-graph-open.png` 做严厉评审：
- 主区 210px 固定高度 + 空着的"相关场次"半屏 → 约 50% 画面无信息（违反 #4）
- 三栏区块同款 1px 边框 + 同字重 → 视觉层级扁平，2 秒找不到焦点（违反 #1/#3）
- "加一条关系"表单在页面最底部 → 主操作要滚动（违反 #5）
- 六种关系色点无图例说明 → 颜色无含义（违反 #3/#6）
- 左树"6 场"与中心"当前集 2 场"口径不一 → 冗余且误导（违反 #4）

结论：功能全绿 ≠ 设计合格。必须引入强制 skill + 机器门禁 + 视觉自检三道闸门。

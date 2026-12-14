---
name: manju-dev-guard
description: "This skill must be loaded before ANY development, modification, or refactoring task on the 万能短剧 AI 创作平台 (manju_agent / wn_app / manju_agent_desktop / manju_admin series). It enforces the mandatory pre-read of AGENTS.md + PROJECT_MAP.md + the external 开发手册, the business-impact assessment (consume prior-stage output / serve next stage / never break the five-stage pipeline closure), and the hard red lines (FS-01/02/03/04 filesystem, ComfyUI read-only, no auto model calls, ApiError registration, routers.py facade, module_manager single-write). It provides a per-development checklist and verification gates. Trigger phrases: 开发/修改/重构 万能短剧, 改 P1 资产, 动后端/前端, 新增 API 端点, 改 db 列, 跑回归, manju_agent 任务, any task touching ai_local/routers/db/reference_set/Assets/RoleEditor/ReferenceGenPanel."
agent_created: true
---

# 万能短剧 AI 创作平台 · 开发纪律守卫

## Purpose
把分散在 `AGENTS.md`、`PROJECT_MAP.md`、外部《开发手册》与 IMA KB《开发规则》里的最高纪律、业务影响评估、无创性约束、启动/落库/重启陷阱，固化成一套「**动手前必读 + 每次开发清单 + 验证闸门**」。任何违反任一条纪律的交付即判不合格。本 skill 是开发本平台前的强制入口，不是可选项。

## When to use
- 任何涉及本平台「业务逻辑调整 / 修改 / 开发 / 重构 / 新增端点 / 改库表」的任务，**动手前必须加载本 skill**。
- **前端任务额外强制**：遇到 `.vue` / `.css` / 前端 `.js` 的新建或修改、布局/交互/视觉调整，以及打开前端页面验收/走查/截图时，除本 skill 外**必须先加载 `frontend-design-guard`**（`.workbuddy/skills/frontend-design-guard/SKILL.md`），按其中 A–E 规则 + `scripts/design_audit.py` 门禁 + 真浏览器截图视觉自检执行；功能测试全绿不等于设计合格。
- 后端改动：ai_local / routers / db / reference_set / identity_card / common / worker / online_*_gen。
- 前端改动：Assets / RoleEditorModal / ReferenceGenPanel / ProjectModelBar / LlmLogDrawer / Home。
- 收尾：跑回归、**commit + push 到 GitHub 远程**、更新地图、写工作日志。

## 强制前置动作（每次开发必做，顺序不可省）
1. **读三件套（未读不得动手，不得凭记忆代读）**
   - `D:\AI\manju_agent\AGENTS.md` —— §1.1 P1 成功可用线 + §2 最高行为约束 + §3 关键约定。
   - `D:\AI\manju_agent\PROJECT_MAP.md` —— §1.5 成功可用线 + 源码索引 + §6 硬件卸载 + §7 参考图链式。
   - 外部手册 `D:\AI\md\万能短剧AI创作平台开发手册.md`；二者冲突时以《详细设计逻辑说明书》(SPEC-DIR-001) 为准。当手册要求与**现有已落地业务行为**冲突时，以「不破坏现有业务逻辑」为兜底裁决并提示用户确认方向。
2. **确认当前焦点与成功可用线**：当前唯一主线 = **P1 资产初始化成功可用线**（导入→扩写→九域→逐项提取→资产运营→一键参考图链式6段→模型日志全程可视）。任何 P1 改动不得破坏该线闭环。
3. **填写业务影响评估（三问，写入改动说明 / commit message）**
   - ① 本改动能否**消费前阶段业务的产出**？（如逐项提取消费 `detailed_story`、一键参考图消费 资产+身份卡+九域分析）
   - ② 本改动的产出能否**服务下一阶段所需**？（资产卡/参考图是 P2/P3 分镜输入；凡「删除/隐藏/降级产出」类改动须先确认下游无依赖）
   - ③ 是否破坏五阶段流水线任一闭环？（导入→扩写→九域→逐项提取→资产运营→一键参考图→P2 分场→P3 分镜→P4 生成→P5 合成成片）
   - 出现业务断层（无法消费前序 / 产出无法被后续消费）即判不合格。
4. **无创性原则**：新增能力以「**增量 / 旁路 / 可降级**」落地；禁止为对齐手册而回退、改写或破坏已验证通过的现有业务行为。

## 最高纪律（红线，违反=不合格）
完整条目与踩坑示例见 `references/redlines.md`，动手全程对照。三大类：
- **文件系统 FS-01/02/03/04**：禁碰 C 盘任何文件；文件操作仅限 `D:\AI`；临时文件显式放 `.tmp`；**`D:/AI/ComfyUI-aki-v3.2/**` 对 AI 只有只读权限，绝不可增/删/改**（FS-04 最高，违反即不合格）。
- **运行与代码纪律**：**禁止自动调用模型**（用户永久红线，任何模型调用必须用户手动触发）；`routers.py` 仅门面、真源码在 `_vendor/routers_compiled.cpython-313.pyc`、新增端点统一用 `@api.post/@api.get` 在定点覆盖区增量追加；`ApiError("NAME")` 的 `NAME` 必须在 `common.py:ERROR_CODES` 登记，否则静默回落 HTTP 500；`launcher.py` 禁 `os.kill(pid, 0)`（Windows 下等于发 Ctrl+C 杀死后端）；`module_manager` 是模块快照/回退/灰度唯一写入口，AI 对业务模块只读、只产修复包。
- **数据 / 启动陷阱**：真实库是 `server/_work_snapshot.db`（`MANJU_DB_PATH` 决定，非 `data/manju_app.db`）；新增列必须写进 `db.py` 的 `_migrate` alters 列表；改 ai_local/common/routers/db/reference_set/identity_card **后必须重启 7788**（main.py 无 --reload）；前端 `wn_settings` localStorage 优先于后端（last-writer-wins 陷阱，用户报「模型不对/404」先查）；LLM 调用日志侧边栏必须实时+刷新后都完整，禁止「已结束却永久 running」僵尸记录。

## 每次开发清单（gate）
动手前先跑静态预检脚本（只读扫描，不改动任何文件）：
```bash
python scripts/preflight_check.py            # 默认输出 PASS/WARN/FAIL；加 --strict 时遇 FAIL 退出码 1
```
脚本核对：cwd 是否在 `D:\AI`（FS-03）、`MANJU_DB_PATH` 解析与存在性、所有 `ApiError("NAME")` 是否在 `ERROR_CODES` 登记（漏登记→回落500）、`routers.py` 是否误用 `@app.*` 装饰器、`launcher.py` 是否有 `os.kill(pid, 0)`。
另可对照 `references/checklist.md` 逐项打勾。

## 验证闸门（交付前必跑）
- **P1 回归三件套**：`tests/verify_ops_consolidate.mjs`(21条) + `.tmp/verify_role_editor_stage_removed.mjs`(17条) + `tests/verify_skip_extract_to_ops.mjs`。
- **后端改动**：`py_compile` 所有改动文件；定向跑相关 `server/tests/test_*.py`；改 ai_local/routers/db 后**重启 7788 再验**（先 `Stop-Process` 旧 owner，再起，再用 `Get-NetTCPConnection -LocalPort 7788` 校验新进程真接管端口）。
- **前端改动**：`vite build` 或 `bash scripts/build_frontend.sh` 确保构建通过；必要时 Playwright 回归。
- **落库验证**：重启后端（带 `MANJU_DB_PATH`）→ 刷新页面不丢任何阶段产物 → 每步失败有 `alertError` 弹窗而非静默。
- 注意：`test_assets_extract_actions`、`test_nine_domains` 有**预存 pytest 失败**（非本轮引入，见 redlines.md），勿当做本次回归阻断项。

## 收尾
- 更新 `AGENTS.md` / `PROJECT_MAP.md` 对应章节（**先改地图再交付**），刷新「最后更新」日期。
- commit **仅包含本次任务文件**；`git add -A` 会带入大量无关 `.to-delete` 残留，务必用 `git add <具体文件>` 或 `--exclude`。
- **commit 之后必须 push 到项目 GitHub 远程**，否则不算交付。判定：`git status --short -- <本次文件>` 无输出，且 `git ls-remote origin <branch>` 含该 commit（或 PR 已合并）。远程分叉 / 门禁拦截 / 用户要求「只本地」时，必须在交付说明里显式写明并确认，禁止默默跳过。只 rebuild 容器镜像、只留在工作区都不算上传。
- 在 `D:\AI\manju_agent\.workbuddy\memory\YYYY-MM-DD.md` 追加当日工作简要（路径/改动/验证结论）。

## Resources
- `references/redlines.md` —— 红线全集 + 重启/落库/前端陷阱 + 已知预存失败，按需加载。
- `references/checklist.md` —— 每次开发可逐项打勾的清单。
- `scripts/preflight_check.py` —— 静态预检脚本（只读），交付前 gate。

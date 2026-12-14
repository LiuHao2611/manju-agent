# 万能短剧 · 每次开发清单（checklist）

> 配套 `manju-dev-guard` skill。动手前逐项打勾；任一项未过不进入编码。交付前再走一遍「验证闸门」。

## A. 动手前（Pre-flight，强制）
- [ ] **读三件套**：`AGENTS.md`(§1.1/§2/§3) + `PROJECT_MAP.md`(§1.5/源码索引/§6/§7) + 外部 `D:\AI\md\万能短剧AI创作平台开发手册.md`（冲突以「不破坏现有业务」兜底）。未读不动手、不凭记忆代读。
- [ ] **确认焦点**：当前主线 = P1 资产初始化成功可用线；改动不破坏其闭环（导入→扩写→九域→逐项提取→资产运营→一键参考图链式6段→日志可视）。
- [ ] **业务影响评估三问已填并写入 commit**：
  - [ ] ① 能否消费前阶段产出？
  - [ ] ② 产出能否服务下一阶段？（删除/隐藏/降级产出类改动须确认下游无依赖）
  - [ ] ③ 是否破坏五阶段任一闭环？
- [ ] **无创性**：以增量/旁路/可降级落地，不回退/改写/破坏已验证业务行为。
- [ ] **静态预检通过**：`python scripts/preflight_check.py`（或 `--strict`）无 FAIL。

## B. 编码中（While coding）
- [ ] **文件操作**：不碰 C 盘；仅 `D:\AI`；临时文件放 `.tmp`。（FS-01/02/03）
- [ ] **ComfyUI**：绝不增删改 `D:/AI/ComfyUI-aki-v3.2/**`，仅经 HTTP API 调用或只读。（FS-04，最高）
- [ ] **模型调用**：无自动触发；任何模型调用需用户手动触发。（永久红线）
- [ ] **新增端点**：用 `@api.post/@api.get` 在 `routers.py` 定点覆盖区增量追加；未误用 `@app.*`。（4.1）
- [ ] **ApiError**：每个 `ApiError("NAME")` 的 NAME 已在 `common.py:ERROR_CODES` 登记，状态码分类正确。（4.2）
- [ ] **launcher**：进程探测用 `ctypes.OpenProcess`，未用 `os.kill(pid, 0)`。（4.3）
- [ ] **module_manager**：模块快照/回退/灰度只走它；业务模块只读、只产修复包。（4.4）
- [ ] **db 列**：新增列已写进 `db.py` 的 `_migrate` alters 列表。（5.1）
- [ ] **校验分支**：写校验前先想反向用例（条件是否写反）。（4.6）

## C. 重启 / 启动（After change）
- [ ] 改了 ai_local/common/routers/db/reference_set/identity_card 等 → **重启 7788**（先 kill 旧 owner，再起，校验端口真被新进程接管）。（5.2）
- [ ] 重启后端带 `MANJU_DB_PATH=D:\AI\manju_agent\server\_work_snapshot.db`，确认连的是对的库。（5.1）
- [ ] 前端改动 → `vite build` / `scripts/build_frontend.sh` 构建通过；必要时 Playwright 回归。
- [ ] 若用户报「模型不对/404」→ 先查前端 `wn_settings` localStorage 覆盖（5.3）。

## D. 交付前（Verification gates）
- [ ] **P1 回归三件套**全绿：`tests/verify_ops_consolidate.mjs`(21) + `.tmp/verify_role_editor_stage_removed.mjs`(17) + `tests/verify_skip_extract_to_ops.mjs`。
- [ ] **后端** `py_compile` 改动文件 + 定向跑相关 `server/tests/test_*.py`。（注意 §7 预存失败不计入本轮）
- [ ] **落库验证**：重启 → 刷新页面不丢阶段产物 → 失败有 `alertError` 而非静默。
- [ ] **LLM 日志**：侧边栏实时 + 刷新后都完整，无僵尸 running 记录。（4.5）

## E. 收尾（Wrap-up）
- [ ] 更新 `AGENTS.md` / `PROJECT_MAP.md`（先地图后交付），刷新「最后更新」日期。
- [ ] commit 仅本次任务文件；`git add -A` 会带入 `.to-delete` 残留，务必排除。
- [ ] 工作日志追加 `D:\AI\manju_agent\.workbuddy\memory\YYYY-MM-DD.md`。

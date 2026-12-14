# 万能短剧 AI 创作平台 · 红线全集（redlines）

> 本文件是 `manju-dev-guard` skill 的详细参考。SKILL.md 提到「最高纪律」时即指此处。
> 任何一条违反都判该次交付不合格。动手前、动手中、交付前全程对照。

---

## 0. 产品与阶段坐标（先对齐，再动手）
- **产品终极目标（用户 2026-09-18 永久）**：最终交付 = 一部可直接投稿各大视频平台的**成品短剧视频**（成片，非片段/素材）。
- **五阶段流水线**：P1 资产初始化 → P2 分场拆解 → P3 分镜编排 → P4 异步生成 → P5 合成导出。每段产出都是下一段的输入，最终在 P5 合成成片。
- **当前唯一主线（2026-09-18 永久）**：**P1 资产初始化成功可用线**。任何 P1 改动不得破坏其闭环：
  `导入剧本 → 扩写(detailed_story: 角色/场景/道具/分场) → 九域分析(0-10) → 逐项提取资产(角色/场景/道具, 可追问/跳过) → 资产运营(资产卡网格+角色卡编辑) → 一键生成参考图(链式串行6段: 基础设定图→定妆照→四视图均以定妆照为参考 + overview 本地 Pillow 拼16:9) → 全程模型日志侧边栏(LlmLogDrawer)可见`。
- **判定标准**：从「无剧本」走到「≥1 资产卡 + 参考图完成」，每阶段产物落库（story_text→detailed_story→nine_domains→assets→asset_reference_set）；失败有 `alertError` 弹窗而非静默；刷新页面不丢任何阶段产物。

---

## 1. 文件系统红线（FS-01/02/03/04）
| 编号 | 规则 | 后果 |
|---|---|---|
| FS-01 | 禁止操作 **C 盘**任何文件（含回收站） | 不合格 |
| FS-02 | C 盘核心文件须迁 `D:\AI` | 不合格 |
| FS-03 | 文件操作仅限 `D:\AI`；临时文件显式放 `D:\AI\manju_agent\.tmp` | 不合格 |
| FS-04 | `D:/AI/ComfyUI-aki-v3.2/**`（含 `ComfyUI/`、`custom_nodes/`、`models/`、`output/`、`user/`、`venv/` 及已装节点）对 AI **只读**：严禁任何增/删/改；不得运行 ComfyUI Manager 安装节点、`build_format.sh`、`pip install` 进其 venv；不得向 `models/`、`custom_nodes/`、`output/`、`user/` 写入 | 最高纪律，违反=不合格 |

- **允许**：经 HTTP API（`:8188`）调用 ComfyUI、只读读取其工作流/日志/权重清单。排查问题只读日志与目录，**绝不动文件**。

---

## 2. 业务影响评估红线（2026-09-18 用户永久，最高业务纪律）
任何影响业务的改动（新增/修改/删除功能、重构、UI 布局与交互调整、后端端点变更）**动手前必须先评估**，至少回答三点并随改动写入文档/commit：
1. **消费**：能否消费前阶段业务的产出？（如 P1 逐项提取消费扩写剧本 `detailed_story`；一键参考图消费 资产+身份卡+九域分析；P2 分场拆解消费 `detailed_story` 分场与资产）
2. **服务**：产出能否服务下一阶段所需？（资产卡/参考图是 P2/P3 分镜输入；凡「删除/隐藏/降级产出」类改动必须先确认下游无依赖）
3. **闭环**：是否破坏五阶段流水线任一闭环？出现业务断层即判不合格。
- **无创性约束（最高优先级之一）**：任何业务改动都**不得对该平台现有业务逻辑造成任何影响**（含细微功能/流程/数据行为变化）。新增能力须以「增量 / 旁路 / 可降级」方式落地，禁止为对齐手册而回退、改写或破坏已验证通过的现有业务行为。

---

## 3. 禁止自动调用模型（用户永久红线）
- **任何模型调用必须用户手动触发**。`startWizard()` 等入口只建队列、**不得**自动发起 genOneAsset 之类调用。
- 回归测试中可用「点击继续逐项提取 → 0 个 extract-assets/one 请求」来断言该红线未被破坏。

---

## 4. 后端代码纪律
### 4.1 routers.py 是门面（红线）
- 真正源码在 `server/_vendor/routers_compiled.cpython-313.pyc`（同目录有可用 `.py` 则优先）。
- **所有后端改动都以 `@api.post(...)` / `@api.get(...)` 在 `routers.py` 内「定点覆盖区」增量追加**，切勿直接改 `.pyc` 或 `_vendor` 下源码。
- **严禁 `@app.get/@app.post`**：`main.py` 内 `app` 未定义，误用会导致后端 7788 无法启动。

### 4.2 ApiError 错误码登记（红线）
- `ApiError(name, detail)` 的**第一个参数是 name 字符串键，不是数字 code**（见 `server/common.py`，约 `:142`）。
- `__init__` 用 `ERROR_CODES.get(name, (40001, 500, "系统内部错误"))` 查表 —— **name 未登记就静默回落 HTTP 500**，前端无法区分「参数填错」与「服务器炸了」。
- 新增端点时**每一个 `ApiError("XXX")` 的 name 都必须在 `common.py:ERROR_CODES` 登记**，并指定正确状态码（分类：1xxxx 参数 / 2xxxx 业务 / 3xxxx 鉴权 / 4xxxx 系统 / 5xxxx 第三方）。
- 真实案例：`_creative_extras.py` 曾用 16 个未登记 name，全部返回 500；已补登并加白盒回归 `test_creative_extras.py::test_task8_error_names_all_registered_in_error_codes`。

### 4.3 launcher.py 红线
- Windows 下**禁止 `os.kill(pid, 0)`** 探测进程存在性 —— 信号 0 即 `CTRL_C_EVENT`，会向后端发 Ctrl+C 打断/杀死（表现为 import 阶段 `KeyboardInterrupt`）。存在性探测必须用 `ctypes.OpenProcess`。
- 子进程脱离控制台用 `subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP`（`subprocess` 模块；`os` 模块在 3.13 已不含这两个常量）。

### 4.4 module_manager 单一写入口
- `module_manager` 是模块快照/回退/灰度开关的**唯一写入口**；AI 对业务模块**只读**，仅产出修复包（不直接改业务模块）。

### 4.5 LLM 调用日志「完整后台执行」红线（2026-09-18 根治）
- 模型调用日志侧边栏 `LlmLogDrawer.vue` 是唯一能查看后台执行情况的地方，必须**实时 + 刷新后都展示完整 prompts/steps/思考/输出/错误**，不允许「已结束却永久 running」僵尸记录。
- 落库要点：`llm_logs.log_event` 须 广播 + 落库 JSON 数组（`_STEPS_LOCK + _persist_steps`）；`routers._process_ref_task` 的 review 分支（passed=False）须补 `update_llm_log` 收尾（`status='done'` + output）；start_llm_log 须带 prompt 文案。

### 4.6 后端 bug 校验红线（F25）
- 写校验分支前先写一句**反向用例自测**（"如果条件写反了会怎样"）。曾把 `if not name: raise` 写成 `if name: raise`，导致非空 name 全报错、空 name 反而通过。这类 bug 单测覆盖不到，只能靠正向+反向各 1 个 curl 验证。
- **修后端 bug 后必须重启 7788**（main.py 无 --reload），否则新代码不生效。

---

## 5. 数据 / 启动陷阱（极易踩）
### 5.1 真实数据库不是你想的那个
- 后端实际连 **`server/_work_snapshot.db`**，由 `MANJU_DB_PATH` 决定（**不是** `launcher.py` 默认的 `data/manju_app.db`）。重启后端若环境变量不一致会连错库，表现为「项目/历史任务不见了」。
- **重启正确姿势**（2026-09-15 实测）：
  ```powershell
  $env:MANJU_DB_PATH = "D:\AI\manju_agent\server\_work_snapshot.db"
  Stop-Process -Id (Get-NetTCPConnection -LocalPort 7788).OwningProcess -Force
  server/.venv/Scripts/python.exe launcher.py start backend
  # 用 Get-NetTCPConnection -LocalPort 7788 的 OwningProcess 校验新进程真的接管了端口
  # （launcher 打印的 pid 可能是父进程，与实际监听者不同）
  ```
- **新增列**必须写进 `db.py` 的 `_migrate` 的 `alters` 列表（db.py:296+，由 :380 幂等 `ALTER TABLE ... ADD COLUMN`）。只改建表语句对历史库无效。典型故障：`projects` 缺 `ai_model`/`engine` 两列 → PATCH /projects/{id} 直接 500 `no such column`。

### 5.2 改这些文件后必须重启 7788
- `ai_local.py`、`common.py`、`routers.py`、`db.py`、`features/reference_set.py`、`features/identity_card.py`、`online_img_gen.py`、`online_video_gen.py` 等后端模块。
- 重启失败排查：第一次 spawn 后 owner_pid 仍是旧进程（端口占用新进程静默退出）→ 必须先 taskkill 旧 owner 再启动；`restart_backend.py` 已带轮询+owner 探测。

### 5.3 前端 localStorage 陷阱（last-writer-wins）
- 前端 `wn_settings` localStorage **优先于后端**（last-writer-wins 陷阱）。用户报「模型不对 / 404」先查此点，必要时清 localStorage 或让其重新在顶部模型条选择。

### 5.4 参考图链式（2026-09-18，详见 PROJECT_MAP §7）
- 后一段输入 = 前一段产物；四视图一律以**定妆照**为参考，不串联上一张（防误差累积）。
- 图生图段缺参考图 → **抛错中止**，绝不静默退化成文生图（退化 = 重新脑补一张脸）。
- 本地 ComfyUI 需配含 `LoadImage→VAEEncode` 的 I2I 工作流，否则 `init_image` 被丢弃 → 明确拒绝。
- 在线图像配置：`https://ark.cn-beijing.volces.com/api/v3/images/generations`，模型 `doubao-seedream-4-5-251128`；该账号 seedream 系列均为 **ModelNotOpen（未开通）**，需到火山方舟控制台「模型激活」才能真实出图。

---

## 6. 硬件资源卸载（显存 / 内存）
- **卸载通道只有一条**：`ai_local._stop_comfy_execution()` = `POST /interrupt`（中断采样）+ `POST /free`（卸载模型）。
- 前端文生图「暂停」走 `/t2i/tasks/{id}/cancel`（已定点覆盖为「标记 cancelled + `_stop_comfy_execution()`」）。
- 已知环境缺陷：本机 ComfyUI 的 `POST /free` 只要带参数即返回 500（版本未实现 `set_flag`），即「卸载模型」实际不生效，显存回落主要靠 `/interrupt`；`_stop_comfy_execution` 已把该失败打 warning（不再静默吞）。
- 显存基线：ComfyUI 空转约 1.1 GiB；采样/加载模型时可占满 6 GiB。

---

## 7. 已知预存 pytest 失败（非本轮引入，勿当做阻断项）
- `test_assets_extract_actions`：3 条断言旧批量提取 `extractDialog` 模板（第四波 UI 重构已删）。
- `test_nine_domains`：3 条因 `_resolve_llm_model_config` 的「settings 在线完整 → 忽略前端 provider=local」决策走 online 分支，mock `ollama_chat` 不命中。
- 顺手修复过：`_complete_missing_domains` 签名补 `llm_ctx=None`（原九域自动补全路径 `llm_ctx is not defined` 静默失败）。

---

## 8. 视觉 / UI 红线（摘要，改动前先看原文件注释）
- **首页驾驶舱视觉红线（UI-05）**：`src/components/Home.vue` 三条不可破约束（极光底纹 + 玻璃卡片 + hover 微交互；`rc-*` 类名被回归测试依赖勿改；「本地资源消耗」为真实数据，蓝色曲线=电量 kWh，含 GPU/CPU/内存分量 + 「≈ 0.xx 个 5090」等效）。
- **dialog 竖杠红线（UI-02）**：`html { overflow: hidden }`（仅 `body` 不够），防真·滚动条 gutter 灰色竖线；`body.el-dialog-open { padding-right: 0 !important }`。
- **资源消耗红线（RES-01）**：首页「本地资源消耗」是把**本机每个真实任务**的耗时/电量/损耗/成本 与 **一台标准 5090 完整主机**同四项**逐任务对比**，选定档位就比该档位。`gpu_power_limit_w()` 带 60s TTL 缓存（否则每个历史任务 spawn nvidia-smi，190 任务拖死首页）。

---

## 9. 提交纪律
- commit **仅包含本次任务文件**；`git add -A` 会带入大量无关 `.to-delete` 残留与打包产物，务必 `--exclude` 或显式 add。
- 改动后同步刷新 `AGENTS.md` / `PROJECT_MAP.md`（先改地图再交付），刷新「最后更新」日期。
- 工作日志：在 `D:\AI\manju_agent\.workbuddy\memory\YYYY-MM-DD.md` 追加当日简要。

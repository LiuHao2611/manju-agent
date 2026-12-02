# 官方画布「图片生成」全量协议实测抓取（2026-09-26）

> **任务目的**：对齐本地 official_canvas（8765 stub + 8099 SPA）与官方 updream 画布的图片生成链路，
> 重点实锤「生成中 59% 大进度 + 模糊影像」形态的真实载体与全量请求/响应协议。
>
> **消耗记录**：本次官方测试号（项目 362121264335626240，Origin 会员，初始 1000 积分）
> 仅消耗 **1 次**生成调用：橘猫图 · 模型 SeeDream 4.5 · 分辨率 2K · 比例 1:1 · ×1。
> **抓取通道限制**：官方域 bu.js 执行失效（body 背景测试不变、document.title 不变、CDP Session not found、
> network_requests 缓冲不含生成请求）→ 页面内 fetch/XHR 拦截器未生效，**请求/响应体未能从浏览器读取**。
> 以下协议来自：官方源码逐字取证（createTask 全字段 / getTaskStatus 轮询 / UnifiedPreviewModal）+ 官方页面实测
> （确认弹窗全量 + 生成中进度截图序列 + 参数面板）。**下次如需 body/resp 原文，须先起本地代理或浏览器外抓包（Fiddler/mitmproxy）再触发**，禁止未装通道直接消耗额度。

---

## 一、生成中形态实锤（用户 59% 截图同源）

**载体 = 画布图片节点上的大百分比进度**（不是弹窗、不是节点内细进度条）。
连拍序列（`.tmp/official_gen0-7.png`）：

| 截图 | 节点状态 | 进度 |
|---|---|---|
| official_gen0.png | AI 对话「处理中(5步)」：正在理解请求 → 好的马上生成 → 2K 分辨率 → 高质量模式 → 默认 1:1 | — |
| official_gen1.png | 画布节点「生成图片 1」+ **34%** | 34% |
| official_gen2.png | 画布节点「生成图片 1」+ **43%** | 43% |
| official_gen3.png | 画布节点「生成图片 1」+ **48%** | 48% |
| official_gen4.png | **「图片已生成」toast + 橘猫图落画布** | 100% |
| official_gen5-7.png | 完成后稳定态（图片 + 对话任务卡片） | 完成 |

**关键结论**：官方生成中 = 节点「生成图片 N」+ 大百分比数字连续递增（34→43→48→…→100），
**用户截图的 59% 就是这个**（轮询 progress 的某一中间值）。本地 8765 的连续进度补丁（_TASK_START 线性估算）
已使本地生成中节点显示同类连续百分比。

## 二、确认弹窗全量（生成前）

对话发送指令 → AI 扩写提示词 → **确认弹窗**（元素：模型 select / 比例 select / 分辨率 select / 提示词 textbox / 取消·添加草稿节点·确认）：

- **模型列表**（官方新号可见）：image 2.5 flare（需 Pro）、Gimage 2（需 Pro）、Seedream 4.5（默认选中）、Seedream 5.0 Lite、Seedream 5.0 Pro
- **比例列表**：1:1（默认）、4:3、3:4、16:9、9:16、3:2、2:3、21:9
- **分辨率**：2K（默认）、4K
- **AI 扩写提示词**（本次实测）：「一只橘猫坐在木椅上，橘色的毛发柔软蓬松，表情慵懒可爱，木椅纹理清晰自然，背景柔和虚化，自然光线，温馨氛围，高质量摄影风格」
- **按钮**：取消 / 添加草稿节点 / 确认
- 弹窗语义（源码）：「即将生成图片 画布」「提交后预计冻结 N 积分并为您生成，中止对话不会打断内容生成进程」（旧号实测文案）

## 三、任务提交后对话面板参数卡（实测）

确认后对话面板出现任务卡（**「操作未成功，请检查输入或调整方案后重试。」为 AI 对话流自身提示，与图片任务分离**）：

- 「图片生成任务已提交！」
- 模型：SeeDream 4.5（**官方 UI 拼写即 SeeDream**）
- 分辨率：2K
- 比例：1:1
- 「生成正在后台进行中，完成后会直接显示在画布上。」
- 「AI 回复可能存在偏差，请自行核对；若结果不符合预期，您可以尝试编辑历史对话，从对应位置重新开始对话。」

## 四、请求/响应协议（源码逐字 + 实测佐证）

### createTask：`POST /api/ai/generate-image/async`
顶层全字段直调（源码 @1820828，勿用 mode/payload 包装——历史 2f62b97a failed「prompt cannot be empty」教训）：
`prompt`、`model_name`、`project_id`、`width`、`height`、`image_size_mode`、`num_images`、`ratio`、
`reference_images`、`scene`、`multi_angle_mode`、`mask`、`node_id`、`expand_*`、`image_resolution`、
`image_quality`、`transparent_background`、`output_compression`、`layer_decomposition`、`layer_target_count`、
`mj_*`；请求头含 `Idempotency-Key`（createIdempotencyKey("image")）。
本次实测参数值：model_name=seedream-4.5（确认弹窗 select value）、ratio=1:1、image_resolution=2K、num_images=1。

### 任务轮询：`GET /api/ai/task/{id}`
响应 `{status, progress}`——status ∈ pending/processing/running/completed/failed/cancel；
**progress 连续递增 0→100**（实测节点显示 34→43→48→100，中间 59 可达）。
前端轮询回调（源码 @1810847）：`const{status:C,progress:T}`（isCurrentCanvasProject 守卫）。

### 失败响应（旧号实测，40 积分 < 60 冻结）
「积分余额不足，请充值后重试」+ 画布节点 errorOverlay（⚠ + 重新生成 + 关闭），节点名如「橘猫_旧木窗台_黄昏」。

## 五、本地对齐状态（已生效）

1. 8765 连续进度补丁（`_TASK_START` 记录 worker 启动时刻 → GET /api/ai/task 按运行时长线性返回
   `progress=min(90, int(5+elapsed*20))`；完成/失败收尾 pop）——真实链路自测序列
   `running 6→21→36→50→65→80→90→completed`，**59 中间值可达**。
2. 本地确认弹窗/UnifiedPreviewModal/参数卡与官方同款（模型/比例/分辨率/数量/提示词/取消·添加草稿节点·确认）。
3. 模型列表本地化唯一 doubao-seedream-4-0-250828（display_mode=true→max_ref=10，修复「参考图不能超过1张」）。

## 六、下次抓 body/resp 的可行通道（未执行，先记录）

- **首选**：本地 HTTP(S) 代理（mitmproxy/Fiddler）→ 浏览器代理指向本地 → 官方请求全量落盘（含 SSE 流）。
- 备选：bu.network_requests() 的 postData 需先验证（本次缓冲无生成请求，不可靠）。
- 页面内 fetch/XHR 拦截器在官方域失效（bu.js 不执行），不可作为通道。
- 未装通道前，**禁止再消耗额度触发生成**。

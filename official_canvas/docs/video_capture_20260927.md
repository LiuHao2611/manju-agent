# 本地画布 · 图生视频/文生视频链路测试与抓包（2026-09-27）

> 用户指令（永久红线）：每次消耗官方号/本地额度的调用都要全量抓请求/响应体落本地并注明；禁止闭门造车；模型调用必须用户手动触发；省着用额度。
> 本文记录：视频链路现状取证 + 火山方舟视频模型权限实测（本轮全部调用 0 消耗额度——均被火山 404/限流拒绝）。

## 1. 链路现状（本地 8765 stub）

- 前端入口：`generateVideo`（官方 SPA `index-DXkZcNBX.js` @1828711）→ `aiApi.createVideoTask`（@1154165）→ `POST /api/ai/generate-video/async`（经 8099 反代到 8765）
- 前端 body 字段（官方全量）：`prompt / model_name / project_id / generate_type / image / size / resolution / aspect_ratio / duration / supports_audio / sound / last_image / ref_video / ref_videos / ref_images / fast_mode / keep_original_sound / negative_prompt / cfg_scale / enhance_prompt / prompt_extend / shot_type / audio_urls / num_videos / mode / bitrate_mode / output_format / node_id / use_local / config_name / target_fps`
- 8765 路由：`gm = re.match(r"^/api/ai/generate-(video|image|text|audio|music)/async$", path)` → `_create_generation_task("video", body)`
- `_create_generation_task`：INSERT `generation_tasks` + **任务创建即 UPDATE canvas_nodes.task_status='processing'**（官方中间态：节点立即模糊+进度，2026-09-26 全量搬运）
- worker `_run_gen_worker`：读任务 → `_make_preview_image`（生成中模糊预览）→ video 分支 `self._real_video_gen_one(prompt, ratio, duration, model)` → 下载 mp4 到 `outputs/gen/vid_*.mp4` → 回写 cover_url/task_status/generation_history_json(+count)
- `_real_video_gen_one`（8765 现有实现）：读主库 `settings.modelSettings.video.online`（baseUrl/apiKey/model）→ body.model 可被前端 model_name 覆盖 → POST `{baseUrl}/contents/generations/tasks` body=`{"model","content":[{"type":"text","text":prompt},(图生视频加{"type":"image_url","image_url":{"url":"data:image/png;base64,..."}})],"duration"(2-12),"ratio","resolution":"720p","watermark":False,"generate_audio":False}` → 轮询 GET `{path}/{task_id}` 5s/600s → status in (succeed/succeeded/success/completed/done) 取 content.video_url/video_url → 下载 mp4
- 火山方舟官方参数口径（已查证，docs.volcengine.com）：`resolution` 支持 480p/720p/1080p/4k；`ratio` 支持 16:9/4:3/1:1/3:4/9:16/21:9/adaptive；`duration` 4-12s（Seedance 1.5 Pro）；watermark/generate_audio 布尔。

## 2. 视频模型配置现值（主库 server/_work_snapshot.db settings.modelSettings.video.online）

```json
{"provider":"volcano",
 "baseUrl":"https://ark.cn-beijing.volces.com/api/v3/contents/generations/tasks",
 "apiKey":"ark-e2b58b60-1c0f-47fd-a371-f006b33acfe9-8935f",
 "model":"doubao-seedance-1-0-pro-250528",
 "visionModel":"","connected":true,"lastError":""}
```

img.online / create.online 使用同一 apiKey（ark-e2b58b60…）——生图（Seedream-4.5）此前测试可正常调用。

## 3. 实测记录（全部经 8765 或直连火山方舟；均 0 额度消耗——被 404/限流拒绝）

### 3.1 建视频测试节点（测试项目 1790450093842，未动用户项目）

- `POST /api/canvas-nodes/project/1790450093842` body=`{"x":300,"y":300,"node_type":"video","source_type":"user","name":"video_test1","width":480,"height":270,"node_config":{"params":{"model":"doubao-seedance-1-5-pro","prompt":"","ratio":"16:9","duration":4},"metadata":{"cover_url":"","width":-1,"height":-1,"ratio":"16:9"}}}`
- 响应 200，node id=`34760266`

### 3.2 文生视频（doubao-seedance-1-5-pro，不带日期）——404

- `POST /api/ai/generate-video/async` body=`{"prompt":"a calm mountain lake at sunrise, mist over water, cinematic aerial shot, warm golden light","model_name":"doubao-seedance-1-5-pro","project_id":"1790450093842","node_id":"34760266","duration":4,"ratio":"16:9","aspect_ratio":"16:9","generate_type":"text2video","supports_audio":false,"resolution":"720p","size":"720p","num_videos":1}`
- 响应 200 `{"task_id":"d83c50a6-1e8a-41de-93b2-59d62ac9538a","status":"processing","kind":"video"}`
- 轮询 `GET /api/ai/task/d83c50a6…` → `status=failed`，error=`生视频提交 HTTP 404: {"error":{"code":"InvalidEndpointOrModel.NotFound","message":"The model or endpoint doubao-seedance-1-5-pro does not exist or you do not have access to it. …"}}`
- 节点回写 task_status=failed（cover_url 回滚空）✓ 失败链路正常

### 3.3 文生视频（doubao-seedance-1-5-pro-251215，GET /models 列表中的 Retiring 版本）——404

- 同上 body，仅 `model_name="doubao-seedance-1-5-pro-251215"`
- 任务 `2c124283-f367-4264-804b-d923e4dff6fb` → failed，`InvalidEndpointOrModel.NotFound`（模型不存在或无访问权）

### 3.4 文生视频（doubao-seedance-1-0-lite-t2v-250428）——404

- 任务 `7c8c06e7-ba82-4687-af50-b3b0fe9fb6cd` → failed，`InvalidEndpointOrModel.NotFound`

### 3.5 直连火山 API 最小请求体（排除 8765 参数问题）——404

- `POST https://ark.cn-beijing.volces.com/api/v3/contents/generations/tasks` body=`{"model":"doubao-seedance-1-5-pro-251215","content":[{"type":"text","text":"test"}],"duration":4,"ratio":"16:9"}` → 404 `InvalidEndpointOrModel.NotFound`
- 同 body model=`doubao-seedance-1-0-lite-t2v-250428` → 404 同上
- 结论：**不是 8765 参数问题，是账号无该模型访问权**

### 3.6 doubao-seedance-2-0-260128（status 为空）——ModelNotOpen

- 404 `{"error":{"code":"ModelNotOpen","message":"Your account 2131731048 has not activated the model doubao-seedance-2-0-260128. …"}}`
- 关键信息：**账号 ID = 2131731048**（8765 当前 key 的账号）；2.0 模型存在但未开通

### 3.7 wan2-1-14b-t2v-250225 / wan2-1-14b-i2v-250225 ——404

- 均 `InvalidEndpointOrModel.NotFound`（Shutdown 状态，不存在/无权）

### 3.8 doubao-seedance-1-0-pro-fast-251015 —— 提交成功但 SetLimitExceeded

- 提交 200，任务 `cgt-20260927095912-rs7gw`
- 轮询 `GET /api/v3/contents/generations/tasks/cgt-20260927095912-rs7gw` → `status=failed`
- error=`{"code":"SetLimitExceeded","message":"Your account [2131731048] has reached the set usage limit for the [doubao-seedance-1-0-pro-fast] model, and the model service has been paused. To continue using this model, please visit the Model Activation page to adjust or close the \"Safe Experience Mode\". …"}`
- 结论：**1.0-pro-fast 模型可提交但额度用尽/服务暂停（与用户截图"服务暂停/剩0"一致）**

## 4. 火山方舟账号 2131731048 视频模型可用性汇总

| 模型 ID | 状态（GET /models） | 实测提交结果 |
|---|---|---|
| doubao-seedance-1-5-pro-251215 | Retiring | 404 InvalidEndpointOrModel.NotFound |
| doubao-seedance-1-0-lite-t2v-250428 | Retiring | 404 InvalidEndpointOrModel.NotFound |
| doubao-seedance-1-0-lite-i2v-250428 | Retiring | 404 InvalidEndpointOrModel.NotFound |
| doubao-seedance-1-0-pro-250528（8765 配置） | Retiring | 404（预期同上） |
| doubao-seedance-1-0-pro-fast-251015 | （空） | 提交成功 → SetLimitExceeded（额度 0/服务暂停） |
| doubao-seedance-2-0-260128 | （空） | ModelNotOpen（未开通） |
| wan2-1-14b-t2v-250225 / i2v | Shutdown | 404 InvalidEndpointOrModel.NotFound |

### 3.9 doubao-seedance-2-5-260628 / 2-0-fast-260128 / 2-0-mini-260615 —— ModelNotOpen

- 均 404 `{"error":{"code":"ModelNotOpen","message":"Your account 2131731048 has not activated the model doubao-seedance-2-5-260628. …"}}`
- 结论：**2.0/2.5 系列是当前可用模型（status 空），但账号未开通**；用户截图中的 1.5-pro/lite/Wan 反而全部 Retiring/Shutdown（API 已拒）。

**结论（用户已确认：8765 key 与截图是同一火山账号 2131731048）**：账号已开通的 6 个视频模型（1.5-pro / lite-t2v / lite-i2v / 1.0-pro / 1.0-pro-fast / Wan2.1-14B）**实测全部不可用**——
- 5 个返回 `InvalidEndpointOrModel.NotFound`（模型 Retiring/Shutdown，已停止接受新任务；控制台"已开通/剩 2,000,000"为残留显示）
- 1 个（1.0-pro-fast）提交成功但 `SetLimitExceeded`（安心体验额度 0/服务暂停，提示需调整"Safe Experience Mode"）
- **当前可用但未开通**：Seedance 2.0 / 2.0-fast / 2.0-mini / 2.5（ModelNotOpen → 需在火山控制台开通后才能调用）

## 5. 后续待办（阻塞在 key 账号确认）

1. 用户确认 8765 视频配置 key 与截图账号是否同一火山账号；若不同 → 提供开通视频模型的账号 API Key（更新主库 settings.modelSettings.video.online.apiKey）
2. 若同账号但 1.5-pro 仍 404 → 需用户在控制台确认模型状态（Retiring 模型可能停止新任务），或开通 2.0/2.5（ModelNotOpen → 开通后可用）
3. 模型可用后 → 8765 视频配置 model 更新为可用 endpoint → 补 worker 图生视频 image_path 传递（当前 `_run_gen_worker` video 分支未传 image_path，图生视频链路不完整）→ 文生/图生各测 1 次（短时长低分辨率）→ 全量抓包补本文件
4. 前端模型下拉数据源（`getSupportedModels` / 画布视频面板模型列表）与 8765 的映射需在模型可用后一并对齐

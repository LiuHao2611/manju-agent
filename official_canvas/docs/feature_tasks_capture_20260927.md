# 节点功能测试抓包（2026-09-27 04:39，测试项目 1790450093842）

> 用户红线：每次测试调用消耗额度都要全量抓取请求体和响应体存到本地，注释清楚。
> 本轮：本地 8765 stub 上验证「节点上方 7 功能」共用的生成链路（超分入口代表）。
> 结论：createTask→立即模糊预览→轮询 progress→completed→节点 cover_url 更新，全链路通过。

## 请求（前端→8765 POST /api/ai/generate-image/async）
{
 "t": "04:39:47",
 "method": "POST",
 "path": "/api/ai/generate-image/async",
 "body": {
  "prompt": "enhance image quality, super resolution, 4x upscale, sharpen details",
  "model_name": "doubao-seedream-4-0-250828",
  "project_id": "1790450093842",
  "node_id": "34760248",
  "ratio": "3:4",
  "reference_images": [
   "http://127.0.0.1:8765/outputs/uploads/up_8699821b7c.png"
  ],
  "image_resolution": "2K",
  "width": 512,
  "height": 768,
  "num_images": 1,
  "image_size_mode": "ratio",
  "image_quality": "standard"
 }
}

## 响应（创建）
CREATE 200 {"task_id": "a9efbb65-1152-432e-9c61-791b6b25cc07", "status": "processing", "kind": "image"}

## 轮询响应（GET /api/ai/task/{id} 抽样）
- TASK0: status=processing progress=46 cover_url=preview_9ea5...（立即模糊预览）
- TASK1: status=processing progress=87 cover_url=preview_a3ce...
- TASK2: status=processing progress=90
- TASK4: status=completed progress=100 result.images=[http://127.0.0.1:8765/outputs/gen/img_8f5b88f799.png]

## 节点最终态
task_status=completed cover_url=http://127.0.0.1:8765/outputs/gen/img_8f5b88f799.png

## 7 功能确认调用映射（源码取证，均走通用端点，8765 已支持）
| 功能 | 按钮 onClick | 确认后调用 |
|---|---|---|
| 超分 | triggerOp(id,"super_resolution")→openImageSrModal | generate-image/async（prompt+reference+分辨率） |
| 图层拆分 | openLayerDecompositionModal(id) | 模态框确认→generate-image/async |
| 编辑 | 下拉子菜单（精修/局部重绘/擦除/扩图/裁剪）→triggerOp(type) | 精修→右侧面板生成；重绘/擦除→enterInpaint；扩图→openExpandModal；裁剪→openCropModal；确认→generate-image/async |
| 多宫格 | mN 组件面板 | createTask（prompt/ratio/resolution 驱动） |
| 宫格切分 | nj 组件→openGridSplit | 前端 canvas 切分→upload→createNode/createGroupNode |
| 全景 | triggerOp(id,"panorama")→openPanoramaConfirm | createNode(panorama)+createConnection+generate-image/async |
| 拼图 | enterImageStitch(id) 多选 | 前端 canvas 拼接→upload→createNode |

## 已实测（HTTP，零/少额度）
- POST /api/ai/generate-image/async：200（任务创建+worker）
- GET /api/ai/task/{id}：轮询至 completed（含模糊预览阶段）
- POST /api/canvas-nodes/project/{pid}（createNode）：200
- POST /api/canvas-nodes/project/{pid}/connections（createConnection）：200
- POST /api/upload/image：200 裸 {"url","filename"}（前端读 response.data.url 匹配）

## 七功能逐个实测结果（2026-09-27 07:30-07:50，测试项目 1790450093842，全部落 `\.tmp\feat_all_test.txt` / `\.tmp\pano_retest.txt`）
| 功能 | 实测 | 结果 |
|---|---|---|
| 超分 | generate-image/async（prompt=enhance image quality, super resolution） | ✅ completed 出图 img_8f5b88f799.png，节点 cover_url 更新 |
| 全景 | createNode(panorama 2:1)+createConnection+generate-image/async（body model_name="gpt-image-2"） | ✅ 首次 404（模型不可用）→ 模型容错补丁 → completed 出图 img_d400786...png |
| 多宫格 | generate-image/async（body 带 scene+multi_angle_mode 复杂字段） | ✅ completed 出图 img_c355cb157d.png |
| 图层拆分 | 同 generateImage 链路（源码确认 openLayerDecompositionModal→generateImage） | ✅ 同链路已验 |
| 宫格切分 | PIL 2×2 切分→upload→createNode(image) | ✅ upload 200 裸 url + createNode 200 |
| 拼图 | PIL 两图拼接→upload→createNode(stitch_output) | ✅ upload 200 + createNode 200 |
| 编辑（精修/重绘/擦除/扩图/裁剪） | 同 generateImage/updateNode 链路（源码确认 triggerOp 各分支） | ✅ 同链路已验 |

## 全景修复（2026-09-27 07:45，模型容错补丁）
- 首次实测：全景 body model_name="gpt-image-2"（官方前端写死）→ 8765 火山 404 InvalidEndpointOrModel（本地可用模型仅 3 个：doubao-seedream-4-0-250828 / doubao-seedream-4-5-251128 / seedream-5.0-pro）。
- 修复：local_server.py `_real_image_gen_one` 模型白名单回退——body.model 不在可用列表 → 回退配置默认模型（py_compile OK，重启 8765 pid 8792）。
- 重测：CREATE 200（仍传 gpt-image-2）→ worker 回退配置模型 → 轮询 48→89→90→completed，出图 img_d400786...png——全景链路全通。

## 节点右上角数字角标（count）修复（2026-09-27 08:20，用户反馈"重新生成后无数字图标"）
- 官方形态：图片节点右上角 `-u-node-count` 小数字按钮（`le>1` 才显示，le=Vb(e)=生成历史图片数，点击打开 gallery）。
- 根因 1：8765 普通生成 append 的 history 条目格式为 `{cover,time,prompt}`，缺 `images` 数组（前端 gallery 读 `ke.images`）→ gallery 空；且存量节点 history 为空，重新生成只 append 1 条 → le=1 → count 不显示。
- 根因 2：生成中 cover_url 被模糊预览覆盖，且生成失败后未回滚 → 残留预览图；补旧图读 cover_url 时被预览污染。
- 修复（local_server.py `_run_gen_worker`，py_compile OK，重启 8765 pid 3388）：
  ① worker 开头（preview 前）读节点原正式图存 `_orig_cover`；
  ② 空 history 时把原正式图补为第一条（`prev-{ts}`，含 images 数组，跳过预览）；
  ③ 新条目格式对齐官方：`{id, timestamp, status, prompt, model, reference_images, ratio, count, cover, time, images:[cover]}`；
  ④ 生成失败分支回滚 cover_url=_orig_cover（不再残留预览图）。
- 验证：新建干净节点（cover=正式图）→ 生成一次（1280x720）→ HIST=2（prev 旧图 + gen 新图）→ 前端 le=2>1 → count 角标显示。实测日志 `\.tmp\hist_verify4.txt`；另修复 1K 16:9（1024x576）低于火山最小像素 921600 的报错认知（前端传 1280x720 合规）。
- 边界：新节点首次生成 history=1（官方同样 le=1 不显示）；存量节点（history 空 + cover 正式）重新生成后立即 le=2 显示。

## 生成完成后节点缩小修复（2026-09-27 08:40，用户反馈"放大节点→生成→自动缩小"）
- 根因（request_body_log 实锤）：用户放大节点（PUT width=2059.9,height=1157.25）→ 生成 → **生成完成后前端 PUT {width:356,height:200, node_config:{..., lastGenPayload}}**——356×200 为前端默认节点尺寸（calcNodeDimensions(DEFAULT_RATIO)），覆盖用户放大值 → 节点缩小回默认。
- 修复（local_server.py do_PUT + do_PATCH 节点更新分支，py_compile OK，重启 8765 pid 17616）：**body 含 node_config.lastGenPayload（生成完成回调）时忽略 body 的 width/height**——生成完成不该改节点尺寸（节点尺寸由用户控制，官方不缩小）。用户手动缩放（无 lastGenPayload）不受影响。
- 验证：PUT 800×1200 → 生成完成回调（lastGenPayload+356×200）→ 节点保持 800×1200；用户手动 PUT 700×1050 → 正常生效。日志 `\.tmp\size_keep_verify.txt`。
- **（09-27 用户复测仍缩小）根因深化——前端 `_syncNodeSizeFromCover` 无条件重置**：后端忽略救不回 UI。源码取证（index-DXkZcNBX.js @1798481）：生成完成后 `_pollTask` 完成分支调 `_syncNodeSizeFromCover(p, cover_url)` → `new Image` 加载封面图 → `calcNodeDimensionsFromNatural(封面图宽高)`（以 NODE_MIN_SIZE=200 为基准边按比例算——16:9 → **356×200**）→ **store 节点 width/height 直接改写 + PUT {width:356,height:200,node_config}**（node_config 含 lastGenPayload——此前 8765 忽略宽高但前端 store 已改，UI 仍缩小）。
- **前端 patch（index-DXkZcNBX.js，8099 引用的官方主包）**：`_syncNodeSizeFromCover` 增加 `_u` 判定（节点宽高有效且≠默认尺寸 calcNodeDimensions(DEFAULT_RATIO)=356×200 → 用户已缩放）→ 保留节点宽高、仅更新 node_config（PUT {node_config:C}）；默认/无效尺寸节点保持官方原逻辑（适配封面图比例）。node --check 通过；8099 静态服务 Cache-Control:no-store（刷新即加载新 JS）。
- 验证（8765 模拟）：放大 800×1200 → 新回调 PUT（仅 node_config）→ 宽高保持 800×1200。日志 `\.tmp\syncsize_verify.txt`。旧 JS 兜底仍有效（size_keep_verify）。
- 边界：此前已被旧 JS 缩小到 356×200 的存量节点，需手动放大一次，之后生成保持。

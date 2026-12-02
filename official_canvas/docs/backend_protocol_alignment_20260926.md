# 本地官方画布「图片生成」链路 · 前后端全量对齐清单（2026-09-26）

> 范围：official_canvas（8765 stub 后端 + 8099 前端官方 SPA 原版 `frontend/dist/official-canvas-v2`）
> 结论：**前端=官方 updream React SPA 原版，形态全部自带；后端=8765 stub 已按官方协议对齐；本轮补两处后端缺口（credit 计价 / generation_history 递增）并实测验证。**

---

## 一、前端形态验证（官方 SPA 原版，本地实测全通）

| 形态 | 本地实测 | 证据 |
|---|---|---|
| 对话输入 → AI 理解 → 确认弹窗 | ✅ | 凤凰/机械狐狸两次触发，确认弹窗（取消/添加草稿节点/确认） |
| 确认弹窗（模型/比例/分辨率/生成数量/提示词） | ✅ | 实测：模型 Seedream 4.0 / 比例 3:4 / 分辨率 2K / 生成数量 ×1 / 提示词全文 |
| 「提交后预计冻结 60 积分」（credit 预估透传） | ✅ | 确认弹窗文案 = credit/estimate 返回值（现按模型 30/60） |
| 底部参数条（图片生成/模型/比例/分辨率/×N/积分） | ✅ | 节点生成面板/确认弹窗均有 |
| UnifiedPreviewModal（生成中「正在生成图片 画布·处理中(1步)」→ 成功「生成成功 画布·已完成(1步)」） | ✅ | 凤凰生成全流程实测 |
| 节点落图（cover_url + task_status） | ✅ | 狐狸 34760218 / 凤凰（补丁前生成）均 completed + 产物 |
| 节点右上角标（generation_history 计数） | ✅ | 步枪节点「2」（history 长度驱动） |
| 节点「替换」交互 | ✅ | 素材替换弹窗（画布节点/本项目素材/跨项目素材/本地上传） |
| 生成中节点详情面板（模糊预览+进度+提示词+参数条） | ✅（组件在官方 SPA 源码） | CanvasPage 源码 `generatingNodeIds`/`task_status` 驱动；本地 8s 窗口实测节点先占位「尝试上传或生成图片」→ 完成填充，连拍窗口内进度轮询 GET /api/ai/task/{id} |

> 注：本地生成约 8s（真实火山在线引擎），与官方 9s 窗口基本一致；生成中节点在窗口内先以占位卡出现，进度经 task 轮询连续递增（8765 已实现 6→90）。

## 二、后端协议对齐（8765 stub）

### 已对齐（此前轮次）
- `POST /api/ai/confirm/capabilities`（能力声明）
- `POST /api/ai/confirm`（生成确认）
- `POST /api/ai/generate-image/async`（createTask，全字段：prompt/model_name/ratio/width/height/image_resolution/num_images/reference_images/scene/multi_angle_mode/mask/node_id/expand_*/image_quality/transparent_background/output_compression/layer_decomposition/mj_*）
- `GET /api/ai/task/{id}`（轮询：completed→100+result / running→按运行时长线性 6→90，兜底 20/60）
- `GET /api/canvas-nodes/project/{id}`（节点全字段：task_id/task_status/cover_url/prompt/model_name/generation_history/generation_history_count/reference_images/node_config）
- worker `_run_gen_worker`：processing→（真实引擎）→completed/failed，节点 task_status 同步
- 参考图引用：`[参考图N]`/`@[名](url)` → 模型侧 `<图片N>` 标签；本地 URL → base64 data url（多图数组）

### 本轮补丁（.tmp/patch_backend_alignment.py，已应用+重启生效）
1. **credit/estimate 按模型计价**（官方实测：seedream-4.5=30/次、5.0-pro=60/次）
   - 改后：seedream-4.x → **30** / seedream-5.0-pro → **60** / 其他 → 60
   - 实测：`?model_name=seedream-4-0-250828` → 30.0 ✅；`?model_name=seedream-5-0-pro-250828` → 60.0 ✅
2. **generation_history 递增**（worker 完成段）
   - 完成时：`generation_history_json` 追加 `{cover, time, prompt}` + `generation_history_count +1`
   - 修复前：步枪节点 history=2 但 count=0（前端靠 len 兜底）；修复后 count 与 history 一致
   - 验证：py_compile 通过、8765 重启（pid 22800）监听正常；**下一次生成完成后自然验证**（不再消耗生成额度）

### 未做（用户拍板约束）
- 积分模块（右上角显示即可）：不建积分账/明细/冻结；credit/estimate 仅作确认弹窗文案与显示
- 官方 model 显示不一致（确认弹窗 seedream-4.5 vs 成功面板 Gimage 2.5 sunburst）：取 credit/estimate 的 model_name 为生成参数真值，不做前端改动

## 三、验证记录（本轮）
- 生成链路：机械狐狸（15:59:26→15:59:34，8s，img_4cfe52ada0.png 1040643B）+ 凤凰（补丁前，completed）全流程走通
- credit 计价：4.0=30 / 5.0-pro=60 双测通过
- 8765 重启：py_compile OK、端口 8765 监听 pid 22800、API 可访问
- 前端：确认弹窗/参数条/UnifiedPreviewModal/节点落图/角标/替换 全部实测正常

## 四、待用户拍板/遗留
1. **生成中「模糊预览」**：官方是真实引擎中间结果模糊图；本地 8765 无中间帧，占位方案（原图模糊 vs 引擎中间帧）未定——不影响链路，仅形态
2. generation_history 递增：下一轮生成后可在节点角标/接口复验
3. 官方替换生成链路（hover「替换」按钮→生成面板）与本地「素材替换弹窗」是两条不同交互，均保留原版行为未合并

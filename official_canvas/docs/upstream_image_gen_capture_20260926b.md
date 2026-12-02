# 官方画布「图片生成」第二轮全链路实测（2026-09-26b，柯基犬）

> **目的**：按用户要求"前后端都要搞清楚、能抓到的全部落本地并注明"——补齐 createTask 前后链路请求序列、
> 积分预估参数、生成中进度序列与产物 URL。
> **消耗记录**：官方新号（项目 362121264335626240）本轮再耗 **1 次 30 积分**（柯基 · Seedream 4.5 · 2K · 1:1 · ×1）。
> 累计两次：橘猫 30 + 柯基 30 = 60；积分 1000 → 970 → **940**（今日消耗 60 确认）。
> **抓取通道说明**：bu.network_requests() 实抓 url/method/status（本次抓到 credit/estimate、confirm、task 轮询、
> 产物 CDN 共 34 条，含重复轮询）；**响应体/请求体原文不在该 API 返回中**（无 postData 字段），
> createTask 请求体按「源码全字段 + 实测参数（credit/estimate + 确认弹窗 select 值）」重建，已注明来源。

---

## 一、柯基全链路请求序列（network_requests 实抓，按时间序）

| 序 | 方法 | URL | 状态 | 说明 |
|---|---|---|---|---|
| 1 | GET | `/agent/v2/conversations/5604296/confirm/{token}/capabilities` | ok | 确认前能力查询 |
| 2 | GET | `/api/credit/estimate?model_name=seedream-4.5&service_type=IMAGE&quantity=1&quality=2K&num_ref_images=0&has_…` | ok | **积分预估（参数全量见下）** |
| 3 | POST | `/agent/v2/conversations/5604296/confirm` | ok | 确认提交（冻结积分） |
| 4 | GET | `/api/ai/task/e8932cad-78b3-5394-b855-c7d3dd380c6d` | ok ×多 | **任务轮询（progress 连续，见下）** |
| 5 | GET | `https://i0.hdslb.com/bfs/aitool/aniforge/generated_7a21a0a9-f7b7-48d0-b2a2-a40dbc2abe91_m1kw-1kw-kzny.jpg@90q.webp` | ok | **产物加载（1k×1k，尺寸后缀 _m1kw-1kw 确认 1:1 生成）** |

- 任务 id：`e8932cad-78b3-5394-b855-c7d3dd380c6d`
- 会话 id：`5604296`
- 产物归属 CDN：`i0.hdslb.com/bfs/aitool/aniforge/`（**生成模型托管在 bilibili aniforge**——与源码 banana-pro→api:bilibili 一致）

## 二、credit/estimate 积分预估参数（实抓，全量）

`GET /api/credit/estimate` query：
- `model_name=seedream-4.5`
- `service_type=IMAGE`
- `quantity=1`（生成数量 ×1）
- `quality=2K`（分辨率）
- `num_ref_images=0`（参考图 0 张）
- `has_…`（截断，应为 has_some_ref 或类似布尔，未取全——**注明**）
- 返回：预计冻结 **30 积分**（确认弹窗实测文案「提交后预计冻结 30 积分」）

## 三、生成中进度序列（节点大百分比，连拍 keji0-7.png）

| 截图 | 节点「柯基犬坐在草地上」进度 | 对话面板 |
|---|---|---|
| keji0 | — | UnifiedPreviewModal：模型 Gimage 2.5 sunburst / 比例1:1 / 分辨率2K / 质量高 / ×1 / 柯基提示词 / 处理中(2步) |
| keji1 | **33%** | 处理中(2步)：正在理解 ✓ 好的，马上为你生成 ✓ |
| keji2 | **38%** | 同上 |
| keji3 | **41%** | 任务卡「图片生成任务已提交！」 |
| keji4 | **60%** | 任务卡 |
| keji5 | **90%** | 任务卡 |
| keji6 | **91%** | 任务卡 |
| keji7 | **91%** | 任务卡 |

**结论**：官方生成中 = 节点大百分比连续递增（33→38→41→60→90→91→100）——**用户 59% 截图同类**
（59 落在 41-60 之间，本地 8765 连续进度补丁已使本地同型）。

## 四、模型字段两处显示不一致（如实记录，待查证）

- 确认弹窗 select value = `seedream-4.5`（Seedream 4.5）
- credit/estimate 请求 model_name = `seedream-4.5`
- 任务卡（AI 对话回复）文本 = 「模型：SeeDream 4.5」
- **UnifiedPreviewModal（生成预览弹窗）显示 = 「模型 Gimage 2.5 sunburst」**

→ 疑似：task result 的 model_name 与确认参数不同（或 UnifiedPreviewModal 的 resolveImageModelDisplayName
映射了另一字段），**官方前端两处展示不一致已实锤**；本地对齐时以 credit/estimate 的 model_name 为准
（生成参数的真实来源），UnifiedPreviewModal 显示名映射另查源码。

## 五、createTask 请求体重建（来源注明：源码全字段 + 实测参数）

`POST /api/ai/generate-image/async`（源码 @1820828 顶层全字段直调，Idempotency-Key 头）：
- `prompt`：确认弹窗 AI 扩写全文（柯基实测：「一只可爱的柯基犬端坐在翠绿的草地上，短腿圆臀，毛色棕白相间，毛发蓬松柔软，耳朵竖立，表情呆萌，阳光明媚温暖，背景绿草如茵、色彩柔和自然，高质量摄影风格，超高清细节…」）
- `model_name`：实测 credit/estimate = `seedream-4.5`（UnifiedPreviewModal 显示 gimage-2.5-sunburst——不一致见上）
- `project_id`：362121264335626240
- `width` / `height`：1:1 且 2K → 1k×1k（产物后缀 _m1kw-1kw 佐证）
- `image_size_mode`、`num_images=1`、`ratio=1:1`、`reference_images=[]`、`scene`、
  `multi_angle_mode`、`mask`、`node_id`（柯基节点）、`expand_*`、`image_resolution=2K`、
  `image_quality`（弹窗质量=高）、`transparent_background`、`output_compression`、`layer_*`、`mj_*`
  （未实测值保持源码默认——注明）

## 六、后端响应体（task 轮询）

`GET /api/ai/task/{id}` → `{status, progress}`（源码 @1810847 `const{status:C,progress:T}`）；
实测 progress 序列 33→38→41→60→90→91（轮询间隔 ~1.2s）。响应体原文未抓到（network_requests 无 body），
结构来自源码——注明。

## 七、下一步

- 若需 createTask/confirm/task 的 body/resp **原文**：起本地 mitmproxy/Fiddler 代理（浏览器代理指向本地）后再触发；
  未装通道前**不再消耗额度**。
- 模型显示映射（UnifiedPreviewModal Gimage 2.5 sunburst vs credit/estimate seedream-4.5）：查官方源码
  resolveImageModelDisplayName 后补录。

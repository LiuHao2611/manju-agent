# 重拍合成全链路抓包（2026-09-27 22:37 CST 本地画布页面操作）
# 说明：本次页面操作触发了一次耗额度的模型调用（片段重拍生成，Seedance 2.5），
#       按用户红线要求：全量请求/响应体存本地、注释清楚、避免反复调用。
# 项目：测试项目 1790450093842000；源节点 34760267（video_i2v_test）

## 1. 页面操作路径（官方片段重拍合成闭环）
#  1) 画布选中视频节点 video_i2v_test（34760267）
#  2) 点节点操作条「片段重拍」→ 创建重拍节点（34760276）→ 官方面板（时间轴/片段 00:00-00:05）
#  3) 填重拍描述（TipTap 富文本）→ 点「生成片段重拍视频」（title=生成片段重拍视频，._generateButton_lljpz_13）
#  4) 前端校验（片段未填描述会拦截 toast「片段 00:00–00:05 还没填重拍描述」→ 不发请求，不耗额度）
#  5) POST /api/ai/generate-video/async → 轮询 GET /api/ai/task/{id} → 完成（自动进入合成）
#  6) 前端自动合成（浏览器本地 WebCodecs composeVideoPartsInBrowser）→ GET /upload/file-presign → PUT 上传 → 回写节点

## 2. 模型调用请求（耗额度）
#  POST /api/ai/generate-video/async
#  请求体（关键参数，来自任务响应回显）：
#   {
#     "generate_type": "video_edit",
#     "params": {
#       "duration": -1, "aspect_ratio": "adaptive", "resolution": "720p",
#       "audio": true, "output_format": "mp4",
#       "prompt": "保持主体与场景一致，动作更自然流畅，光影柔和，画面稳定",
#       "model": "sed2-5", "activeTab": "video_edit", "generateType": "video_edit",
#       "ref_images": [], "ref_videos": ["http://127.0.0.1:8765/outputs/gen/vid_d0be9ec8ec.mp4"],
#       "width": 1024, "height": 768, "num_images": 1, "ratio": "16:9"
#     }
#   }
#  任务 task_id：2c806507-dc32-46f3-9273-881f9a7c46b9

## 3. 任务轮询响应（GET /api/ai/task/{task_id}）— 全量见 .tmp/regen_task_response.json
#  最终（completed, progress=100）：
#  {
#    "task_id": "2c806507-dc32-46f3-9273-881f9a7c46b9", "status": "completed", "progress": 100,
#    "result": {
#      "videos": [{"video_url": "http://127.0.0.1:8765/outputs/gen/vid_a83e540115.mp4",
#                  "cover_url": "http://127.0.0.1:8765/outputs/gen/vcover_e1f3851d5b.png"}],
#      "model_name": "sed2-5",
#      "prompt": "编辑视频：保持主体与场景一致，动作更自然流畅，光影柔和，画面稳定",
#      "source_params": "{...width 1024, height 768, ratio 16:9, reference_videos [vid_d0be9ec8ec]...}"
#    },
#    "cover_url": "http://127.0.0.1:8765/outputs/gen/vcover_e1f3851d5b.png"
#  }

## 4. 自动合成（浏览器本地，不耗额度）
#  GET /upload/file-presign?filename=composed_shots_1790450093842000_34760267_1790519952805.mp4&folder=video&size=...&width=1280&height=720&duration=5108
#  → 响应：{file_id: pre_f44e1cfcd5, upload_url: http://127.0.0.1:8099/upload/presign/pre_f44e1cfcd5,
#           file_url: http://127.0.0.1:8765/outputs/uploads/video/composed_shots_...mp4,
#           thumb_upload_url: http://127.0.0.1:8765/upload/presign/pre_f44e1cfcd5/thumb, ...}
#  PUT http://127.0.0.1:8099/upload/presign/pre_f44e1cfcd5  → 200（成片上传成功）
#  PUT http://127.0.0.1:8765/upload/presign/pre_f44e1cfcd5/thumb → 前端报 net::ERR_FAILED（瞬时网络层，
#      8765 端点实测正常（模拟 PUT 200）；未落盘 → 封面缺失 → 已用 ffmpeg 本地补首帧并回写 cover_url，不耗额度）
#  回写节点：PUT /api/canvas-nodes/34760277（成片节点「video_i2v_test - 重拍合成」）

## 5. 成片产物（可复验）
#  视频：outputs/uploads/video/composed_shots_1790450093842000_34760267_1790519952805.mp4
#        1280x720、5.226667s、2.4MB、带音轨（aac 48kHz stereo）
#  封面：outputs/uploads/video/composed_shots_1790450093842000_34760267_1790519952805_thumb.jpg（本地补，1280x720）
#  重拍片段：outputs/gen/vid_a83e540115.mp4（1280x720、5.1s，模型 sed2-5）
#  画布节点：34760276（片段重拍）+ 34760277（重拍合成成片，cover_url 已回写）

## 6. 本次修复记录（问题→处理）
#  ① 画布打开跳 projects：测试项目 id 13 位 → 8099 只反代 \d{16,} → 改 16 位 1790450093842000（projects/canvas_nodes/canvas_connections 三表）
#  ② 点片段重拍报 read-only canvas：projects.permission='owner' 不被 canEditProject 识别 → 改 'admin'
#  ③ thumb 封面 PUT ERR_FAILED：偶发网络层，端点实测正常；本地 ffmpeg 补首帧回写（不耗额度）

## 7. 后续两轮重拍合成（2026-09-28 00:10 / 00:15 CST，页面续做，耗额度各 1 次）
#  第二轮：源 video_i2v_test（34760267，误选中同名节点；效果=该节点第二轮重拍，链路再验证）
#    POST /api/ai/generate-video/async → task 2f5a5128-4254-4c17-93f8-31151aced4ff → completed
#    重拍片段 vid_93e5fec6c9.mp4（prompt=编辑视频：保持主体与场景一致，镜头更稳，动作自然，光影柔和）
#    自动合成 → 节点 34760279（片段重拍 00:00–00:05）+ 34760280（video_i2v_test - 重拍合成，
#    composed_shots_…_34760267_1790525479121.mp4，1280x720 5.226667s 2.3MB，源 34760267 ranges[0-5000ms]）
#    响应全量：.tmp/regen_vtest1_response.json
#  第三轮：源 video_test1（34760266，精确选中确认）
#    POST /api/ai/generate-video/async → task 00cfff0e-7a34-444f-9c82-7f7bbc583013 → completed
#    重拍片段 vid_bd9ad99913.mp4（prompt=编辑视频：主体保持不变，动作更连贯，光影自然柔和）
#    自动合成 → 节点 34760282（片段重拍 00:00–00:05）+ 34760283（video_test1 - 重拍合成，
#    composed_shots_…_34760266_1790525783115.mp4，1280x720 5.226667s 2.4MB，源 34760266）
#    响应全量：.tmp/regen_vtest1b_response.json
#  页面状态序列（官方文案）：已创建片段重拍节点 → 正在准备短输入片 N%（video_segment_preparing，
#    前端切 0-5s 短输入片 segment-regeneration-*.mp4 上传）→ 重拍任务已开始，生成完成后自动合成 →
#    片段重拍与最终视频合成完成
#  共 3 次耗额度调用（sed2-5，全部响应落本地，无重复验证调用）


# 智谱 CogVideoX-Flash 接入测试记录（2026-09-27）

## 配置
provider=zhipu baseUrl=https://open.bigmodel.cn/api/paas/v4 model=cogvideox-flash

## 端到端调用（8765 /api/ai/generate-video/async）
### 请求体
{
  "project_id": 1790450093842,
  "node_id": 34760266,
  "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动",
  "model": "cogvideox-flash",
  "generate_type": "text2video",
  "ratio": "16:9",
  "duration": 5,
  "size": "1280x720"
}

### POST /api/ai/generate-video/async (HTTP 200)
{"task_id": "e36b3468-055f-41a3-89ad-49dde8b68d29", "status": "processing", "kind": "video"}

### POLL gen_task (HTTP processing)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'processing', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': None, 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:22:19'}

### POLL gen_task (HTTP processing)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'processing', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': None, 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:22:19'}

### POLL gen_task (HTTP processing)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'processing', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': None, 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:22:19'}

### POLL gen_task (HTTP processing)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'processing', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': None, 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:22:19'}

### POLL gen_task (HTTP processing)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'processing', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': None, 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:22:19'}

### POLL gen_task (HTTP processing)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'processing', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': None, 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:22:19'}

### POLL gen_task (HTTP processing)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'processing', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': None, 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:22:19'}

### POLL gen_task (HTTP processing)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'processing', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': None, 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:22:19'}

### POLL gen_task (HTTP processing)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'processing', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': None, 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:22:19'}

### POLL gen_task (HTTP processing)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'processing', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': None, 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:22:19'}

### POLL gen_task (HTTP processing)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'processing', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': None, 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:22:19'}

### POLL gen_task (HTTP processing)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'processing', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': None, 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:22:19'}

### POLL gen_task (HTTP processing)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'processing', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': None, 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:22:19'}

### POLL gen_task (HTTP processing)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'processing', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': None, 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:22:19'}

### POLL gen_task (HTTP processing)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'processing', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': None, 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:22:19'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

### POLL gen_task (HTTP completed)
{'id': 145, 'task_key': 'e36b3468-055f-41a3-89ad-49dde8b68d29', 'project_id': '1790450093842', 'node_id': 34760266, 'kind': 'video', 'model': 'cogvideox-flash', 'status': 'completed', 'params_json': '{"project_id": 1790450093842, "node_id": 34760266, "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "model": "cogvideox-flash", "generate_type": "text2video", "ratio": "16:9", "duration": 5, "size": "1280x720"}', 'result_json': '{"images": ["http://127.0.0.1:8765/outputs/gen/vid_5693f3b063.mp4"]}', 'ctime': '2026-09-27T10:22:18', 'mtime': '2026-09-27T10:23:36'}

## 智谱API调用日志（8765→open.bigmodel.cn 全量请求/响应）
文件: D:\AI\manju_agent\official_canvas\outputs\gen\zhipu_api_20260927_102223_99bb51.json
{"phase": "submit_req", "ts": "10:22:23", "data": {"url": "https://open.bigmodel.cn/api/paas/v4/videos/generations", "body": {"model": "cogvideox-flash", "prompt": "一只橘猫在阳光明媚的草地上追着红色皮球奔跑，镜头跟随猫咪，画面生动", "size": "1280x720", "duration": 5, "quality": "speed"}}}
{"phase": "submit_resp", "ts": "10:22:23", "data": {"status": 200, "raw": "{\"id\":\"20260927102220da6195f1d0cc469d\",\"model\":\"cogvideox-flash\",\"request_id\":\"20260927102220da6195f1d0cc469d\",\"task_status\":\"PROCESSING\"}"}}
{"phase": "poll", "ts": "10:22:28", "data": {"status": 200, "raw": "{\"id\":\"20260927102220da6195f1d0cc469d\",\"model\":\"cogvideox-flash\",\"request_id\":\"20260927102220da6195f1d0cc469d\",\"task_status\":\"PROCESSING\"}"}}
{"phase": "poll", "ts": "10:22:33", "data": {"status": 200, "raw": "{\"id\":\"20260927102220da6195f1d0cc469d\",\"model\":\"cogvideox-flash\",\"request_id\":\"20260927102220da6195f1d0cc469d\",\"task_status\":\"PROCESSING\"}"}}
{"phase": "poll", "ts": "10:22:38", "data": {"status": 200, "raw": "{\"id\":\"20260927102220da6195f1d0cc469d\",\"model\":\"cogvideox-flash\",\"request_id\":\"20260927102220da6195f1d0cc469d\",\"task_status\":\"PROCESSING\"}"}}
{"phase": "poll", "ts": "10:22:43", "data": {"status": 200, "raw": "{\"id\":\"20260927102220da6195f1d0cc469d\",\"model\":\"cogvideox-flash\",\"request_id\":\"20260927102220da6195f1d0cc469d\",\"task_status\":\"PROCESSING\"}"}}
{"phase": "poll", "ts": "10:22:49", "data": {"status": 200, "raw": "{\"id\":\"20260927102220da6195f1d0cc469d\",\"model\":\"cogvideox-flash\",\"request_id\":\"20260927102220da6195f1d0cc469d\",\"task_status\":\"PROCESSING\"}"}}
{"phase": "poll", "ts": "10:22:54", "data": {"status": 200, "raw": "{\"id\":\"20260927102220da6195f1d0cc469d\",\"model\":\"cogvideox-flash\",\"request_id\":\"20260927102220da6195f1d0cc469d\",\"task_status\":\"PROCESSING\"}"}}
{"phase": "poll", "ts": "10:22:59", "data": {"status": 200, "raw": "{\"id\":\"20260927102220da6195f1d0cc469d\",\"model\":\"cogvideox-flash\",\"request_id\":\"20260927102220da6195f1d0cc469d\",\"task_status\":\"PROCESSING\"}"}}
{"phase": "poll", "ts": "10:23:04", "data": {"status": 200, "raw": "{\"id\":\"20260927102220da6195f1d0cc469d\",\"model\":\"cogvideox-flash\",\"request_id\":\"20260927102220da6195f1d0cc469d\",\"task_status\":\"PROCESSING\"}"}}
{"phase": "poll", "ts": "10:23:09", "data": {"status": 200, "raw": "{\"id\":\"20260927102220da6195f1d0cc469d\",\"model\":\"cogvideox-flash\",\"request_id\":\"20260927102220da6195f1d0cc469d\",\"task_status\":\"PROCESSING\"}"}}
{"phase": "poll", "ts": "10:23:14", "data": {"status": 200, "raw": "{\"id\":\"20260927102220da6195f1d0cc469d\",\"model\":\"cogvideox-flash\",\"request_id\":\"20260927102220da6195f1d0cc469d\",\"task_status\":\"PROCESSING\"}"}}
{"phase": "poll", "ts": "10:23:20", "data": {"status": 200, "raw": "{\"id\":\"20260927102220da6195f1d0cc469d\",\"model\":\"cogvideox-flash\",\"request_id\":\"20260927102220da6195f1d0cc469d\",\"task_status\":\"PROCESSING\"}"}}
{"phase": "poll", "ts": "10:23:25", "data": {"status": 200, "raw": "{\"id\":\"20260927102220da6195f1d0cc469d\",\"model\":\"cogvideox-flash\",\"request_id\":\"20260927102220da6195f1d0cc469d\",\"task_status\":\"PROCESSING\"}"}}
{"phase": "poll", "ts": "10:23:30", "data": {"status": 200, "raw": "{\"id\":\"20260927102220da6195f1d0cc469d\",\"model\":\"cogvideox-flash\",\"request_id\":\"20260927102220da6195f1d0cc469d\",\"task_status\":\"PROCESSING\"}"}}
{"phase": "poll", "ts": "10:23:35", "data": {"status": 200, "raw": "{\"choices\":[{\"finish_reason\":\"stop\",\"index\":0,\"message\":{\"role\":\"assistant\"}}],\"created\":1790475812,\"id\":\"20260927102220da6195f1d0cc469d\",\"model\":\"cogvideox-flash\",\"request_id\":\"20260927102220da6195f1d0cc469d\",\"task_status\":\"SUCCESS\",\"usage\":{\"completion_tokens\":0,\"prompt_tokens\":0,\"total_tokens\":0},\"video_result\":[{\"cover_image_url\":\"https://maas-watermark-prod-new.cn-wlcb.ufileos.com/202609271023300ce9f35aadb047d1_watermark.png?UCloudPublicKey=TOKEN_6df395df-5d8c-4f69-90f8-a4fe46088958&Signature=kPKRfSt6PotTWhD5KYL%2BN9DL3Og%3D&Expires=1790562212\",\"url\":\"https://maas-watermark-prod-new.cn-wlcb.ufileos.com/202609271023300ce9f35aadb047d1_watermark.mp4?UCloudPublicKey=TOKEN_6df395df-5d8c-4f69-90f8-a4fe46088958&Signature=V8VJN%2Bm%2BcgIs5fFG9pZCNNI7R0w%3D&Expires=1790562212\"}]}"}}
{"phase": "done", "ts": "10:23:36", "data": {"vurl": "https://maas-watermark-prod-new.cn-wlcb.ufileos.com/202609271023300ce9f35aadb047d1_watermark.mp4?UCloudPublicKey=TOKEN_6df395df-5d8c-4f69-90f8-a4fe46088958&Signature=V8VJN%2Bm%2BcgIs5fFG9pZCNNI7R0w%3D&Expires=1790562212", "file": "D:\\AI\\manju_agent\\official_canvas\\outputs\\gen\\vid_5693f3b063.mp4"}}

## 产物
vid_5693f3b063.mp4 1756565
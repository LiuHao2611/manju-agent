# workbuddy_ui —— 创意工坊「创作工作台」前端宿主

> 2026-10-18 从 `.tmp/refs/workbuddy_web/` 迁入项目根，成为创意工坊「创作工作台」Tab 的正式页面。
> 原自研 `src/components/creative/Workbench.vue` 已停止引用（文件保留用于回滚，相关静态断言测试仍可跑）。

## 目录

```
workbuddy_ui/
├── server.py      # 静态前端 + API stub 服务（127.0.0.1:8900，WB_LOCAL_PORT 可覆盖）
├── app/           # WorkBuddy Web 构建产物（index.html + assets + expert-marketplace + playbook，约 7.6GB）
├── stub_data/     # 会话/专家/技能/计费等 stub（含 ark_config.json 的 API Key，已 gitignore）
├── logs/          # srv_stdout.log / server_access.log / acp_debug.log
└── README.md
```

## 启动

```powershell
python D:\AI\manju_agent\workbuddy_ui\server.py
```

- 主服务 `web_app.py`（:8099）启动时会自动探测 8900；未监听则后台拉起（日志写入 `logs/srv_stdout.log`），不阻塞启动。
- 前端 `WorkbenchFrame.vue` 打开工作台时先查 `GET /api/workbuddy-ui/status`，未运行则 `POST /api/workbuddy-ui/ensure` 拉起后再挂 iframe。
- 健康检查：`curl http://127.0.0.1:8099/api/workbuddy-ui/status`

## 页面

| 路由 | 说明 |
|---|---|
| `/app` | 工作台首页（新建任务 / 最近会话 / 能力卡片） |
| `/app/experts` | 专家市场 |
| `/app/skills` | 技能市场 |
| `/app/connectors` | 连接器 |
| `/app/projects` | 项目 |
| `/app/discover` | 灵感 |

## 本地补丁（改动静态产物，升级前必须重打）

1. **`app/index.html`**：`<link rel="modulepreload" href="...css">` → `rel="preload" as="style"`。
   原因：Chrome 对 modulepreload 的 CSS 做模块 MIME 校验，报 “Expected a JavaScript-or-Wasm module script… text/css”。
2. **`app/assets/shared-i18n-WAHDte3M.js`**：环境判定函数 `$()` 去掉 `||window.parent!==window`。
   原因：官方前端把「处于 iframe」判定为 IDE/IPC 环境（`vne()==="ide"`），会走 IPC adapter 并报
   `Failed to initialize adapter: IPC mode requires a channel`，页面停在骨架屏。备份：`*.bak_iframe_20261018`。
3. `app/index.html` 内既有的消息去重 / hydrating 兜底脚本保持原样（迁移前已有）。

## 数据口径（本地 stub，不连官方）

- 账号：`AAA建材批发-王`（线上抓取快照）；积分 800。
- 专家 18433 条 / 技能 22542 条，动态分页。
- 写操作（发消息、建任务）返回 200 空对象；聊天回复可选走 `stub_data/ark_config.json` 配置的在线模型。
- `GET /console/user/cloudagent/entitlement` 等按线上个人账号真实行为返回 401/403，属预期噪声。

## 故障排查（2026-10-18 实修）

**症状：新建对话发消息，长时间无回复（页面一直“思考中/等待云端响应”）**

1. 看 `logs/srv_stdout.log`：若出现 `UnboundLocalError: cannot access local variable 'reasoning'` —— 旧版 `_call_ark_inner` 在 `try` 之前未初始化 `reasoning`，网络/HTTP 异常后落库语句崩溃，回复既不落库也不推 SSE（已修：`reply/reasoning` 前置初始化）。
2. 看 `logs/acp_debug.log`：`GET cid=... evs=0` 持续为 0 且无 `prompt` 记录 → 请求没进到 `_call_ark`；有 `prompt` 但无回复 → 看第 3 步。
3. 手动复现模型调用：
   ```powershell
   python -c "import importlib.util as u;s=u.spec_from_file_location('w','workbuddy_ui/server.py');m=u.module_from_spec(s);s.loader.exec_module(m);m._call_ark_inner('probe','hi')"
   ```
   若返回 `HTTP 429 SetLimitExceeded`：`stub_data/ark_config.json` 的 `model` 额度用尽（本次为 `glm-5-3-flash` 被账号级暂停），改用 `deepseek-v4-pro-ga-260813`（同一 Key 实测 HTTP 200）后重启 8900 即可。

**已知边界**：多轮会话的历史 replay 只稳定渲染部分消息（本地镜像既有问题，与实时收发无关）；单轮会话可完整渲染。

## 验收

```bash
node tests/verify_workbench_workbuddy_frame.mjs
```

断言：iframe 指向 `127.0.0.1:8900/app`、铺满内容区、官方首页真实渲染（正文 > 200 字符）、
切 Tab 往返保活、0 未捕获 JS 错误，并输出截图 `.tmp/workbuddy_frame.png`。

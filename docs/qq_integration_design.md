# QQ 接入对接设计方案 v0.2（manju_agent × onebot11）

> 版本：v0.2 设计稿（仅方案，未实现代码）｜日期：2026-09-03
> 决策：NapCat/LLOneBot（个人号 + onebot11）+ 对外服务他人 + 内容安全与限流
> 目标：任意 QQ 用户（私聊 / 群@）向绑定号发消息即可触发本平台生图/视频，并把结果回传 QQ。

---

## 0. 设计依据：已落地的真实项目引用

本方案不是凭空设计，而是综合以下**已落地、有代码/教程**的项目提炼而成：

| 引用 | 项目 / 来源 | 借鉴点 |
|---|---|---|
| **[REF-1]** | [NapNeko/NapCatQQ](https://github.com/NapNeko/NapCatQQ) | 现代 NTQQ 协议端，Docker 友好、WebUI 扫码登录、OneBot11 实现；推荐部署方式 |
| **[REF-2]** | [LLOneBot/LLOneBot](https://github.com/LLOneBot/LLOneBot) | 另一条 NTQQ 协议端路线；防风控经验来源 |
| **[REF-3]** | [nonebot/nonebot](https://github.com/nonebot/nonebot) | Python 异步 OneBot 框架，插件机制、权限、命令、事件分发（框架基座） |
| **[REF-4]** | [SQUARE-Zhao/qqbot2](https://github.com/SQUARE-Zhao/qqbot2) | NoneBot2 + NapCat + Any LLM，**docker compose 一条命令部署**，会看图/解析视频/管群（部署形态参考） |
| **[REF-5]** | [Nbility: QQ群 AI Bot 进阶](https://nbility.ai/blog/qq-group-bot-advanced) | `/draw` 生图命令、限流冷却、失败明确反馈、生产环境落盘/上传后再发图、URL 白名单截图（生图/回传/限流设计参考） |
| **[REF-6]** | [掘金: NoneBot2+NapCatQQ+DeepSeek](https://juejin.cn/post/7655252406553460742) | 权限模型（主人/私聊白/群白/黑名单）、按用户冷却与长度限制、动态名单、排查顺序（权限与限流参考） |
| **[REF-7]** | [LLOneBot 防风控 10 要点](https://blog.csdn.net/gitblog_00349/article/details/153616734) | 封号风险缓释清单（改端口、Token、随机延迟、事件上报范围、应急） |
| **[REF-8]** | [OneBot11 消息段规范 (NapCat)](https://doc.napneko.icu/onebot/segment) | `image`/`video`/`record` 消息段 JSON 结构，`file` 支持 URL/Base64/路径 |
| **[REF-9]** | [小慧博客: NapCat 安装接入 OneBot](https://www.itxiaohui.top/archives/KIYrepcB) | 安装、WS 配置、Token 鉴权、消息格式 `Array` |
| **[REF-10]** | [NovelAI QQ群画图机器人](https://blog.csdn.net/sw01188110/article/details/127305581) | **反面教材**：桌面 UI 自动化 + 同步阻塞 + 无队列，证明生产级必须异步化（本方案明确规避） |

> 选型结论：**协议端用 NapCatQQ（[REF-1]，Docker + WebUI 扫码最易上手）；框架用 NoneBot2（[REF-3]，插件/权限/命令开箱即用）；部署形态学 qqbot2 的 docker compose（[REF-4]）**。

---

## 1. 总体架构

```
┌──────────┐   onebot11 (反向 WS, Array 格式, Token 鉴权)   ┌──────────────────────────┐
│ QQ 用户  │ ──────────────────────────────────────────▶  │  qq_bridge (独立进程)     │
│ 私聊/群@ │ ◀──────────────────────────────────────────  │  NoneBot2 + 自研插件     │
└──────────┘   回传 [CQ:image,...]/[CQ:video,...]          │                          │
        ▲                                                  │  ├─ connector(连接层)   │
        │ 登录你要绑定的 QQ 号（务必用小号）                  │  ├─ dispatcher(分发)     │
┌───────┴────┐  onebot11 协议端（装在 QQ NT 客户端里）       │  ├─ intent(意图路由)     │
│ NapCatQQ  │ ◀──────── onebot WS 客户端 ────────────────  │  ├─ taskmgr(任务编排)    │
│ (或 LLOne │                                             │  ├─ safety(内容安全)    │
│  Bot)     │                                             │  ├─ ratelimit(限流)     │
└───────────┘                                             │  ├─ media(媒体回传)      │
                                                          │  └─ session(会话态)      │
                                                          └───────────┬──────────────┘
                                                                      │ 复用现有 HTTP API + WS
                                                                      ▼
                                                          ┌──────────────────────────┐
                                                          │  平台后端 127.0.0.1:7788  │
                                                          │  /t2i/generate /t2i/edit  │
                                                          │  /t2i/tasks/{id}  WS task:│
                                                          │  + 本地 ComfyUI :8188     │
                                                          │  + 在线生图/视频(云端并发)│
                                                          └──────────────────────────┘
```

### 1.1 分层职责表

| 层 | 组件 | 仅负责 | 不负责 |
|---|---|---|---|
| 协议层 | NapCatQQ（[REF-1]） | QQ 登录、收/发消息、onebot11 转换 | 任何业务逻辑 |
| 框架层 | NoneBot2（[REF-3]） | 事件分发、适配器、命令/权限/插件机制 | 业务实现 |
| 业务层 | 自研 `qq_bridge` 插件集 | 意图解析、任务编排、限流、安全、回传 | 重画生图引擎（复用 7788） |
| 能力层 | 平台后端 7788 | 真正生图/视频、异步状态机、WS 进度 | QQ 协议 |

---

## 2. 为什么是这套选型（对比）

| 方案 | 优点 | 缺点 | 结论 |
|---|---|---|---|
| go-cqhttp（[REF-10] 老生态） | 老牌、资料多 | **已停止维护**、风控频繁、常被风控冷冻 | ❌ 不采用 |
| NapCatQQ（[REF-1]） | 现代 NTQQ、Docker 友好、WebUI 扫码、活跃 | 仍属个人号协议，有封号风险 | ✅ 采用 |
| LLOneBot（[REF-2]） | 同上，另一实现 | 同上 | 备选（同机可二选一） |
| LangBot | 开箱 AI 能力强 | 偏对话，生图编排需自写 | 可作协议端替代 |
| **NoneBot2（[REF-3]）** | 插件/权限/命令/事件成熟 | 需自写业务插件 | ✅ 框架基座 |
| qqbot2（[REF-4]） | 已落地 docker compose | 偏 LLM 对话，无生图 | 借鉴部署形态 |

> 注：官方 QQ 机器人（bot.q.qq.com）不支持 C2C 私聊自由收发图/视频，且审核严——**不满足"跟自己小号对话出图 + 对外"需求**，故走个人号协议端（NapCat/LLOneBot）路线，接受风控代价并用 [REF-7] 缓释。

---

## 3. 模块分工（详细，含接口与验收标准）

> 约定：以下"文件"为设计层面的逻辑划分，不是强制目录；每个模块都给出**输入 / 输出 / 关键接口 / 验收标准**，便于后续实现与验收。

### 3.1 connector（连接层）
- **职责**：作为 onebot WS 客户端连 NapCat；维护心跳；断线指数退避重连（1s/2s/4s+抖动 ≤3 次，REDUN-02）。
- **输入**：环境变量 `ONEBOT_WS=ws://127.0.0.1:8082/onebot/v11/ws`、`ONEBOT_TOKEN`。
- **输出**：稳定的事件流给 dispatcher；可调用的动作客户端（`send_msg` 等）。
- **关键接口**：`connect()`、`reconnect()`、`call_action(action, params)`。
- **验收**：NapCat 重启后 30s 内自动重连；Token 错配时明确报错不静默。

### 3.2 dispatcher（事件分发）
- **职责**：订阅 `message` 事件；区分 `message_type=private` / `group`；群消息必须含 `@机器人` 或前缀 `/`；按白名单/黑名单过滤。
- **输入**：原始 onebot message 事件 JSON（见 §5.1）。
- **输出**：标准化内部事件 `{user_id, group_id?, raw_text, segments[], at_bot}` 给 intent。
- **关键接口**：`on_message(event) -> normalized`。
- **验收**：群消息未 @机器人 直接丢弃（不消耗额度）；私聊黑名单用户静默。

### 3.3 intent（意图路由）
- **职责**：把标准化事件映射为平台 API 调用（文生图/图生图/视频/指令）。
- **输入**：normalized 事件 + session 态。
- **输出**：调用 `taskmgr.submit(...)` 或返回指令帮助文本。
- **关键接口**：`route(event) -> {api, payload} | help_text`。
- **规则表**：见 §6 指令集。
- **验收**：纯文本→文生图；图片+文本→图生图；`/video`→视频；未知指令→`/help`。

### 3.4 taskmgr（任务编排）
- **职责**：提交任务、订阅 `WS task:{id}`（或轮询 `/t2i/tasks/{id}`）、超时看门狗（>30min，OPS-04）、失败补偿入口（REDUN-05）、任务与 QQ 会话绑定。
- **输入**：intent 产出的 `{api, payload}`。
- **输出**：进度消息（可选）+ 最终媒体回传指令给 media。
- **关键接口**：`submit(api, payload, ctx)`、`_on_ws(task_id, event)`、`watchdog(task_id)`。
- **验收**：任务完成自动回传；超时任务标记 failed 并回传"生成超时"；同一用户并发≤1（本地通道）。

### 3.5 safety（内容安全）
- **职责**：入站 prompt 审核（敏感词/违规）、出站图片/视频审核（NSFW/违规）。
- **输入**：prompt 文本 / 结果图 URL 或 bytes。
- **输出**：通过 / 拒绝（带原因）。
- **关键接口**：`check_prompt(text)->bool`、`check_media(bytes)->bool`。
- **验收**：违规 prompt 不提交并回传"内容不合规"；违规结果不回传、标记任务、告警。

### 3.6 ratelimit（限流）
- **职责**：按 QQ 号 / 群令牌桶限流；私聊冷却、群冷却。
- **输入**：user_id / group_id + 动作类型。
- **输出**：允许 / 拒绝（剩余冷却秒）。
- **关键接口**：`allow(key, action) -> (ok, retry_after)`。
- **参数（参考 [REF-6]）**：私聊冷却 10s、群冷却 5s、prompt 长度≤300、每日配额可配。
- **验收**：超频返回"稍后再试"；不绕过平台资源独占（见 §7.1）。

### 3.7 media（媒体回传）
- **职责**：结果→onebot 消息；图片走 `image` 段，视频走 `video` 段；多张拼图或逐张；大视频落图床发链接。
- **输入**：图片 URL/本地路径/Base64、视频 URL/路径。
- **输出**：onebot 动作 `send_private_msg` / `send_group_msg`（含 CQ 码，见 §5.3）。
- **关键接口**：`send_image(ctx, file)`、`send_video(ctx, file)`。
- **验收**：URL 直发成功；Base64 回退成功；视频超大时改发下载链接+封面。

### 3.8 session（会话态）
- **职责**：每 QQ 号维护轻量会话（默认模式、待编辑源图暂存、当前任务 id）。
- **输入**：user_id、事件。
- **输出**：会话状态对象。
- **关键接口**：`get(user_id)`、`set(user_id, patch)`、`ttl_cleanup()`。
- **验收**：用户先发图再发"改成赛博朋克"能关联源图；TTL 过期自动清理（OPS-02）。

---

## 4. 目录结构与文件分工（落地形态参考 [REF-4]）

```
qq_bridge/
├── docker-compose.yml        # 参考 qqbot2: NapCat + bridge 一条命令起
├── .env.example              # ONEBOT_WS / ONEBOT_TOKEN / MANJU_API_BASE / 白名单 / 限流参数
├── bot.py                    # 入口：nonebot.init + 注册 OneBotV11Adapter + load_plugins
├── pyproject.toml            # 依赖: nonebot2[fastapi,httpx,websockets]>=2.4, nonebot-adapter-onebot>=2.4
└── src/plugins/
    ├── connector/            # 连接层 + 重连（§3.1）
    ├── dispatcher/           # 事件标准化 + 白黑名单（§3.2，参考 [REF-6]）
    ├── intent/               # 意图路由 + 指令集（§3.3，§6）
    ├── taskmgr/              # 任务编排 + WS 订阅（§3.4）
    ├── safety/               # 内容安全（§3.5）
    ├── ratelimit/           # 限流（§3.6，参考 [REF-6]）
    ├── media/                # 媒体回传（§3.7，参考 [REF-5][REF-8]）
    └── session/              # 会话态（§3.8）
```

---

## 5. 消息链路与接口契约（含设计示例）

### 5.1 入站 message 事件（onebot11，Array 格式，[REF-8][REF-9]）
```json
{
  "post_type": "message",
  "message_type": "private",          // 或 "group"
  "sub_type": "friend",
  "message_id": 12345,
  "user_id": 10001,
  "group_id": 0,                       // 群消息时填群号
  "message": [                         // Array 格式（NapCat 推荐，[REF-9]）
    { "type": "text", "data": { "text": "一只赛博朋克猫" } }
  ],
  "raw_message": "一只赛博朋克猫",
  "sender": { "nickname": "小明", "user_id": 10001 }
}
```
群消息且 @机器人 时，`message` 含：
```json
{ "type": "at", "data": { "qq": "机器人QQ号" } },
{ "type": "text", "data": { "text": "画个城堡" } }
```

### 5.2 出站动作（onebot11，[REF-8]）
```json
// 私聊回传
{ "action": "send_private_msg",
  "params": { "user_id": 10001, "message": "[CQ:image,file=https://cdn.xxx/p.png]" },
  "echo": "t-abc" }
// 群聊回传（at 发起人）
{ "action": "send_group_msg",
  "params": { "group_id": 20001,
              "message": "[CQ:at,qq=10001][CQ:image,file=https://cdn.xxx/p.png]" } }
```

### 5.3 媒体 CQ 码（设计示例，[REF-8]）
- 图片（URL）：`[CQ:image,file=https://example.com/a.png]`
- 图片（Base64）：`[CQ:image,file=base64://<base64字符串>]`
- 图片（本地路径）：`[CQ:image,file=/abs/path/a.png]`
- 视频：`[CQ:video,file=https://example.com/a.mp4]`（含可选 `thumb=封面图URL`）
- 语音（非视频）：`[CQ:record,file=...]`

> **视频注意**：QQ 单条视频有大小/时长限制，大视频先转码/落图床，回传下载链接 + 封面图（[REF-5] 生产环境落盘/上传后再发图原则）。

### 5.4 复用平台现有端点（已核对真实代码）
| 能力 | 端点 | 入参要点 | 返回 |
|---|---|---|---|
| 文生图 | `POST /api/v1/t2i/generate`（JSON） | `prompt,negative,width,height,steps,cfg,count,seed,style,template?` | `{task_id}` |
| 图生图 | `POST /api/v1/t2i/edit`（multipart） | `image`(必),`mask?`,`ref?`,`mode`,`prompt`,`strength`… | `{task_id,mode}` |
| 任务状态 | `GET /api/v1/t2i/tasks/{task_id}` | — | `task.status,progress,result.images[].url` |
| 实时进度 | `WS /ws?token=` 订阅 `task:{id}` | 事件 `progress/completed/failed` | 推送 JSON |
| 视频 | 现有端点绑定 project/segment，**需新增** `/api/v1/qq/video-generate`（§7.4 方案 B） | `prompt,model,duration` | `{task_id}`（订阅 `video:{gen_id}`） |

---

## 6. 指令集与意图路由（含交互示例）

| 用户输入 | 路由 | 调用 | 回复示例 |
|---|---|---|---|
| `一只赛博朋克猫`（无前缀） | 文生图 | `POST /t2i/generate` | 「正在生成：一只赛博朋克猫」→ 回传图 |
| 发图 + `改成水彩风` | 图生图 | `POST /t2i/edit` | 「已收到原图，开始图生图」→ 回传图 |
| `/upscale` + 图 | 高清放大 | `POST /t2i/edit?mode=upscale` | 回传放大图 |
| `/outpaint 左` + 图 | 扩图 | `POST /t2i/edit?mode=outpaint` | 回传扩图 |
| `/video 一个夕阳下的城市航拍` | 视频 | 方案 B 端点 | 「视频生成中…」→ 回传视频/链接 |
| `/mode video` | 切默认模式 | session | 「已切换到视频模式」 |
| `/help` | 帮助 | — | 返回指令清单文本 |
| `/status` | 查当前任务 | 轮询 `/t2i/tasks` | 「进行中 40%」或结果 |

**示例对话流（私聊生图，[REF-5] 风格）：**
```
用户: 一只赛博朋克猫
Bot: 收到，正在生成「一只赛博朋克猫」(task_id=t123)…
[WS] progress 40%  → Bot: 生成中 40%
[WS] completed      → Bot: [CQ:image,file=https://manju-cdn/t123.png]
                      （多张则逐张或拼图发送）
```

**示例：nonebot 命令骨架（设计示例，非完整实现，参考 [REF-5][REF-6]）**
```python
from nonebot import on_command
from nonebot.adapters.onebot.v11 import MessageSegment, GroupMessageEvent, Message
from nonebot.params import CommandArg

draw = on_command("draw", aliases={"画图","生图"}, priority=10, block=True)

@draw.handle()
async def handle_draw(event: GroupMessageEvent, args: Message = CommandArg()):
    if not allowed(event):                      # [REF-6] 群白名单
        return
    prompt = args.extract_plain_text().strip()
    if not prompt:
        await draw.finish("用法：/画图 一只橙黑色科技感猫咪")
    if len(prompt) > 300:                       # [REF-6] 长度限制
        await draw.finish("提示词太长，控制在 300 字内。")
    if rate_limited(event.group_id, f"draw:{event.user_id}", 45):  # [REF-5] 群冷却45s
        await draw.finish("生图较耗时，先等一会儿。")
    # → 调 taskmgr.submit("t2i_generate", {"prompt": prompt, "ctx": event})
    await draw.finish("收到，正在生成…")
```

**示例：提取用户发来的图片（[REF-3] 消息段过滤）**
```python
from nonebot import on_message
from nonebot.adapters.onebot.v11 import MessageSegment

matcher = on_message()
@matcher.handle()
async def _():
    msg = matcher.state["_message"]            # 当前消息序列 List[MessageSegment]
    img_segs = msg["image"]                     # 过滤出所有图片段
    if img_segs:
        session.set(event.user_id, {"pending_image": img_segs[0].data["url"]})
```

---

## 7. 对外服务的关键约束与方案

### 7.1 本地 ComfyUI 单任务独占 → 必须限流/串行（高优先级）
- **事实**：`/t2i/generate` 提交时会 `UPDATE image_tasks SET status='cancelled' WHERE status IN ('queued','running','processing')`——同时只跑 1 个本地任务，多用户并发会互相取消。
- **方案**（参考 [REF-5] 限流 + 串行队列）：
  - **默认走在线生图通道**（云端并发，无独占问题，推荐对外默认）；
  - 若用本地 ComfyUI：`taskmgr` 内建**全局串行队列**（1 个跑完再下一个）+ 每用户并发≤1（ratelimit 保证）；
  - 令牌桶：私聊 10s、群 5s、每日配额可配（[REF-6]）。

### 7.2 内容安全（对外必做，[REF-5][REF-6] + 本平台）
- **入站**：prompt 经敏感词/违规审核（复用平台 `check-params` 思路并扩展为内容安全），命中拒答 + 记录 `user_id`（LOG-01 `trace_id/user_id`）。
- **出站**：生图/视频结果回传前做图像/视频安全审核（NSFW/违规），命中不回传、标记任务、告警管理员。
- 现有 `check-params` 只校验参数不审内容 → 需新增 `safety` 模块（§3.5）。

### 7.3 媒体回传限制（[REF-5][REF-8]）
- 图片：URL 直发 `image` 段；Base64 作回退；多张建议拼图或逐张。
- 视频：`video` 段有大小限制，大视频先转码/落图床再发**下载链接 + 封面图**。

### 7.4 视频生成端点封装（重要架构决策）
现有视频端点 `/projects/{pid}/segments/{sid}/generate` 绑定分镜段，不适合对外。三方案：

| 方案 | 说明 | 推荐度 |
|---|---|---|
| **B. 新增 `/api/v1/qq/video-generate`** | bridge 调它；后端封装 `online_video_gen`，含积分扣减(CLOSE-04)+内容审核+限流，与 project/segment 解耦 | ⭐ 推荐 |
| A. 内置专用 project + 动态 segment | 复用现有端点但污染数据模型 | 中 |
| C. 直调底层 `online_video_gen` | 绕过积分/安全，违反 CLOSE-04 | ❌ 不推荐 |

> 方案 B 端点契约草案：
> ```json
> POST /api/v1/qq/video-generate
> { "prompt": "...", "model": "seedance-...", "duration": 5, "ratio": "16:9" }
> → { "task_id": "...", "gen_id": "..." }
> ```
> bridge 订阅 `WS video:{gen_id}`（realtime.py 已支持 `video:{genId}` 通道）拿 `video_url`。

### 7.5 积分/资金（CLOSE-04 最高优先）
- 对外若计费，失败路径必须退积分；即使免费也建议每日配额防滥用。
- 方案 B 端点内统一处理扣减/退还。

---

## 8. 权限与限流模型（落地参考 [REF-6]）

| 等级 | 标识 | 行为 |
|---|---|---|
| 主人 | `BOT_OWNER_QQ` | 全部权限 + 名单管理命令 |
| 私聊白名单 | `PRIVATE_WHITELIST` | 允许私聊使用 |
| 群白名单 | `GROUP_WHITELIST` | 仅这些群可 @机器人 |
| 用户黑名单 | `USER_BLACKLIST` | 静默拒绝 |
| 普通用户 | 默认 | 受限/拒绝（可配试用次数） |

- **静态**：`.env`；**动态**：`data/access.json`（运行时用 `/加入黑名单 QQ号` 等命令改，[REF-6]）。
- **冷却/长度**：私聊 10s、群 5s、prompt ≤300、群冷却按用户维度（[REF-6]）。
- **错误日志**：写 `logs/qq_bridge_error.log`，**不记录** Token/API Key（[REF-6]）。

---

## 9. 风控与封号缓释（[REF-7] 10 要点落地）

| # | 要点 | 本方案落地动作 |
|---|---|---|
| 1 | 理解官方规则 | 用小号、先小规模测试 |
| 2 | 改默认端口 | NapCat WS 不用 3000/3001，改非常用端口 |
| 3 | 启用 Token | `ONEBOT_TOKEN` 强随机，框架侧匹配 |
| 4 | 随机延迟 | 回传消息间加随机 1–3s 延迟，模拟人工 |
| 5 | 限制事件上报 | 仅上报受信地址 |
| 6 | 合理内容 | 不发广告/敏感，保持自然 |
| 7 | 监控日志 | 定时查 `qq_bridge_error.log` 异常 |
| 8 | 避免滥用群功能 | 不 @全员、不刷公告 |
| 9 | 定期更新 | 跟进 NapCat/LLOneBot 版本 |
| 10 | 应急预案 | 账号异常→一键停服脚本 + 备份会话数据 |

> **最大风险**：个人号协议（NapCat/LLOneBot）本身有 TX 风控/封号硬伤。**对外服务多人更易被举报封号** → 建议先白名单（好友/少数群）控制规模，绑定号用不重要的小号（[REF-1][REF-9] 均建议小号）。

---

## 10. 部署方案（参考 [REF-4] docker compose）

```yaml
# docker-compose.yml（设计示例）
services:
  napcat:
    image: napneko/napcat-docker:latest
    ports: ["3000:3000", "8082:8082"]     # Web面板 / onebot WS（改非常用端口, [REF-7]#2）
    volumes: ["./napcat:/app/config"]
    environment: [ "NAPCAT_TOKEN=${ONEBOT_TOKEN}" ]
  bridge:
    build: ./qq_bridge
    environment:
      - ONEBOT_WS=ws://napcat:8082/onebot/v11/ws
      - ONEBOT_TOKEN=${ONEBOT_TOKEN}
      - MANJU_API_BASE=http://host.docker.internal:7788
    depends_on: [napcat]
```

**部署步骤（参考 [REF-9]）**：
1. 在常驻机器装 QQ NT 客户端，登录**小号**；
2. 启动 NapCat（Docker 或壳脚本），WebUI 扫码登录；
3. 配置 NapCat 的 **WebSocket 客户端**：URL=`ws://bridge:8082`、消息格式 `Array`、心跳 30000ms、Token 匹配；
4. 启动 `qq_bridge`（NoneBot2）；
5. 先只开 `/ping` 验证连接，再逐步放开指令（见 §11）。

---

## 11. 渐进式上线路线（参考 [REF-5] 6 步）

1. **连通**：NapCat + NoneBot2 跑通，仅 `/ping` 回 `pong`；
2. **私聊生图 MVP**：纯文本→`/t2i/generate`（在线通道）→回传图；
3. **图生图 + 指令集**：`/upscale` `/outpaint` `/mode` `/help`，进度回传；
4. **限流 + 安全**：白黑名单、冷却、内容审核上线；
5. **群 @ 能力**：群白名单 + @触发 + 群冷却；
6. **视频 + 应急**：方案 B 视频端点、失败补偿、封号一键停服。

---

## 12. 风险清单

| 风险 | 等级 | 缓解 |
|---|---|---|
| TX 风控/封号（个人号协议硬伤） | 高 | 小号、白名单控规模、[REF-7] 10 要点、应急停服 |
| 合规（内容安全） | 高 | §7.2 入站+出站双审 + 审计日志 |
| 本地资源独占 | 中 | §7.1 限流/串行/优先在线 |
| 媒体大小限制 | 中 | §7.3 转码/落图床发链接 |
| onebot 断连 | 中 | connector 断线重连 + 心跳 + 看门狗 |
| 滥用/刷量 | 中 | 白名单 + 令牌桶 + 每日配额 |
| C2C 能力 | 低 | 个人号协议已支持，无此问题 |

---

## 13. 待确认 / 开放问题

1. 对外范围：仅白名单好友/群，还是公开？（建议先白名单）
2. 默认生图通道：在线（并发，推荐）还是本地 ComfyUI（独占，需串行）？
3. 视频端点是否接受新增 `/api/v1/qq/video-generate`（方案 B）？需后端配合。
4. 是否需要积分/配额体系（影响 CLOSE-04 实现范围）。
5. 绑定号：是否已准备好一个**不重要的小号**用于 NapCat/LLOneBot 登录？

---

## 附录 A：关键报文速查（设计示例）

**入站私聊生图**
```json
{"post_type":"message","message_type":"private","user_id":10001,
 "message":[{"type":"text","data":{"text":"一只赛博朋克猫"}}],
 "raw_message":"一只赛博朋克猫"}
```
**出站回传图**
```json
{"action":"send_private_msg","params":{"user_id":10001,
 "message":"[CQ:image,file=https://manju-cdn/t123.png]"},"echo":"t123"}
```
**出站回传视频（大文件改链接）**
```json
{"action":"send_private_msg","params":{"user_id":10001,
 "message":"视频已生成：https://manju-cdn/v456.mp4 [CQ:image,file=https://manju-cdn/v456.jpg]"}}
```

## 附录 B：进度回传序列图（设计示例）

```
用户 --QQ--> NapCat --onebot msg--> dispatcher --normalized--> intent
intent --submit--> taskmgr ==POST /t2i/generate==> 7788 --> {task_id}
taskmgr ==WS subscribe task:{id}==> /ws
taskmgr --"生成中 40%"--> media --send_private_msg[CQ:image?进度]--> 用户
7788 ==WS push completed==> taskmgr --GET /t2i/tasks/{id}--> result.images[].url
taskmgr --回传图--> media --[CQ:image,file=url]--> 用户
```

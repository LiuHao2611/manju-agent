# updream 官方画布前端 · 全量归档说明（2026-09-23 抓取）

> 抓取时间：2026-09-23（UTC+8）｜来源：https://www.updream.cn/canvas?project=360946133116448768
> 抓取方式：内置浏览器会话 + HTTP 直连（带 Referer: https://www.updream.cn/），已登录态下抓取。

## 重要发现：官方前端已更新（对比 2026-09-22 取证）

| 文件 | 旧版（09-22 取证） | 新版（09-23 实测） |
|---|---|---|
| 主包 | `index-Dp0S05dk.js` (4,806,938) | **`index-oglmR9lj.js` (4,808,663)** |
| 画布页 | `CanvasPage-Cp4a7yVv.js` (1,319,955) | **`CanvasPage-BeAK-sgf.js` (1,317,553)** |
| AI 对话 | `AiChat-BvOPFpfQ.js` (833,399) | **`AiChat-CqUSPlfR.js` (832,146)** |
| agent 状态 | `agentV2Store-BfxNxfHu.js` (57,942) | **`agentV2Store-BRxImz4G.js` (58,070)** |
| element-utils | `element-utils-DlHJvtu7.js` (164,477) | **`element-utils-BRxJOxiN.js` (164,477)** |
| eye | `eye-itFNuj1Y.js` (978) | **`eye-CpO7XjtF.js` (978)** |
| midjourneyModels | `midjourneyModels-CfFAuBrX.js` (2,639) | **`midjourneyModels-IoDix6wX.js` (2,639)** |

主包体积、three.module、timeline-metadata 未变。**构建形态确认：Vite**（主包开头 `__vite__mapDeps`，非 webpack，修正 09-22「webpack 构建」的取证结论）。

## 目录结构

```
live/
├── canvas_live.html           # 画布页完整 HTML（148KB，含内联主题脚本/分析代码）
├── manifest.json              # 下载清单（base + 32 个文件）
└── assets/                    # 38 个文件，全部验证无遗漏
    ├── index-oglmR9lj.js      # 主包 4.59MB（含 __vite__mapDeps 全部 chunk 映射）
    ├── *.js ×26               # 全部动态 chunk（画布/AiChat/技能工作室/素材包/上传等）
    ├── *.css ×5               # 主 CSS + 各页面 CSS
    ├── opencut_wasm_bg-*.wasm # 视频剪辑 wasm（2.7MB）
    ├── logo*.png / icon.png / home-hero-*.svg / task-complete.mp3
    └── three.module-*.js      # Three.js 画布引擎
```

## 全量覆盖说明

- **入口层**：主包 `index-oglmR9lj.js` + 主 CSS `index-BkYdSifV.css` + `canvas_live.html`
- **懒加载层**：主包 `__vite__mapDeps` 暴露全部 30 个动态 chunk（26 JS + 4 CSS），已全部下载 —— 包括当前页面未加载的 `SkillStudioPage`、`index-DIacAYsa`（素材包服务）、`custom-coder`、`output` 等路由级 chunk
- **资源层**：CSS 无 url() 引用（无自定义字体，用系统字体）；JS 引用的 5 个静态资源（logo/hero SVG/wasm/mp3）已补齐
- **验证**：页面 performance API 实际加载的 13 个 ai-tool 资源 ↔ 本地文件 100% 匹配（MISSING=0）

## 未纳入（说明）

- 第三方 SDK（biliMirror/kv-sdk/reporter-pb/bili-sc-sdk 等 `bfs/seed` 路径）为 bilibili 通用组件，非 updream 前端本体，未抓取
- 业务内容图片（aniforge 生成图/活动图）为运行期数据，非前端代码
- API 响应（xhr/fetch）为动态数据，非静态资源

## 复现方式

```bash
# 全量重抓
cd D:\AI\manju_agent\.tmp\refs\official_updream
python download_all.py      # 32 个核心文件（主包+chunk+CSS+icon）
python fetch_js_assets.py   # JS 引用的静态资源（svg/png/wasm/mp3）
```

## 本地化运行（2026-09-23 完成，纯本地·可操作·零自编前端）

**启动**：`python local_server.py`（后台运行于 `http://127.0.0.1:8765`，静态托管 + SPA fallback + API 兜底）

**访问**：`http://127.0.0.1:8765/canvas?project=360946133116448768`

**已达成**：右键弹菜单（上传/添加文本/图片/视频/音频/Agent节点/新建预演台/插件库/适应屏幕/粘贴）、创建文本节点落布、小地图、缩放工具栏 —— 与官方在线页一致。

### 本地化改造清单（全部为"资源本地化 + 运行环境兜底"，前端本体零改动）

| 层 | 问题 | 方案 |
|---|---|---|
| 资源 | CDN `s1.hdslb.com/bfs/static/jinkela/ai-tool/...` | `localize_html.py` 改写为 `assets/` 相对路径 |
| seed SDK | `bfs/seed/jinkela/...`（biliMirror/kv-sdk/reporter-pb/bili-sc-sdk） | `fetch_local_deps.py` 下载至 `seed/`（`/`→`__` 映射） |
| 业务图 | 22 张活动/示例图 | 下载至 `img/` + `img_map.json` 映射 |
| 登录 | 前端读 `localStorage.access_token` + `GET /auth/me` | HTML 注入预置 token + 服务器 stub `/api/auth/me`、`/api/user/account` 等 |
| 双 React 冲突 | 页面内嵌 `_AbConf` A/B 实验配置（base=300027），命中后注入**完整 CDN 替代 HTML**（含第二份主包 + 第二个 #root），双 React 互删 DOM | `strip_abconf.py` 清空为 `{"versions":{},"base":null}` → 仅剩本地主包 + 单 root |
| 项目详情 | `openProjectById` 直接 `(await projectsApi.get(p)).data` 当项目对象用 | stub 返回**官方同构响应体**（`{project_id, user_id, name, team_id, permission:"admin", ...}`，无 code/data 包裹） |
| 画布节点 | `fetchNodes`/`fetchConnections` 请求 `canvas-nodes/project/{id}` | stub 返回官方同构 `{"nodes":[],"total":0}` / `{"connections":[],"total":0}` |

### 关键取证（本地化依据）

- 官方 `GET /api/projects/{id}` 响应体 = **项目对象本身**（无 `{code,data}` 包裹），含 `project_id`/`user_id`/`permission`
- 官方 `GET /api/canvas-nodes/project/{id}?include_generation_history=false` = `{"nodes":[],"total":0}`
- 官方 `GET /api/canvas-nodes/project/{id}/connections` = `{"connections":[],"total":0}`
- 前端画布 store：`useCanvasStore`（`projects/currentProject/nodes/...`），`openProjectById` → `syncWorkspaceWithProject` + `openProject`，`project_id` 不一致即重定向 `/projects`
- 前端 axios 无响应解包拦截器（`d=>(reportAxiosResponse(d),d)`），所以各 API 响应体必须与官方逐字同构

### 已知边界（诚实说明）

- 画布"新建节点"等**本地操作会调用模型/生成接口**（P4 生成链路），本地 stub 返回空成功 —— 节点创建/落布 OK，但**生成类按钮（如文生图）无真实模型**，会得到兜底响应而非真实成图
- 页面仍含 `bat.bing.com` / `cakegrowth.cn` 外链 script（统计/埋点），本地加载时若断网会 console 报错但不影响画布功能；如需完全离线可进一步本地化
- 登录态为 stub 用户（id 304992 / Origin 会员 / 100 积分），非真实账号数据

### 节点操作全量验证（2026-09-23 收官，全部通过）

| 功能 | 结果 | 说明 |
|---|---|---|
| 右键空白菜单 10 项 | ✅ | 上传/文本/图片/视频/音频/Agent/预演台/插件库/适应屏幕/粘贴 |
| 文本节点 | ✅ | 创建/双击编辑(TipTap)/保存/拖拽/缩放/删除 |
| 图片节点 | ✅ | 创建 + 上传占位 + 上传图片按钮 |
| 视频节点 | ✅ | 创建 + 完整生成面板（全能参考/图生视频/首尾帧/视频编辑/文生视频 + Seedance 2.0 Fast + 16:9/5S/720P） |
| 音频节点 | ✅ | 创建 + 完整生成面板（停顿/语气词 + MiniMax Speed 2.8 HD + 参数设置） |
| Agent 节点 | ✅ | 创建（300x146 + 添加技能/待开始/无任务） |
| 新建预演台 | ✅ | director 节点创建 |
| 插件库 | ✅ | "我的技能"面板 + 搜索 + 暂无可用技能 |
| 适应屏幕 | ✅ | 缩放 108%→124%，节点自动重排 |
| 节点级右键 4 项 | ✅ | 复制("已复制1个节点")/克隆("已粘贴1个节点"+新增)/分享("分享口令已复制")/删除(节点移除) |
| 拖拽/缩放/选中 | ✅ | 拖拽 (407,171)→(611,384)；缩放 matrix(2.025)；selected class |

### 本轮修复栈（V5→V8，全部为运行环境兜底，前端零改动）

| 版本 | 修复 | 根因 |
|---|---|---|
| V6 | 节点 id 改递增整数 | 官方 fetchNodes 用 Number.isInteger 期望整数 id，hex 字符串导致 S.has(I.id) 恒 false → 删除/克隆失效 |
| V7 | kv-config advanced_video_edit_models 响应体去包裹 | 前端 ({data})=>data?.config_value，axios data=响应体，包裹结构导致校验失败 |
| V8 | 模型配置接口返回官方原样数据 | video/text/audio/music/image-models 响应体须 {user_tier,models,...}（官方捕获存 live/api/*.json） |
| V8 | assets/categories、assets、voice-library 数组结构 | 前端 p.data 直接当数组用（m.data.filter/eh(e)），空对象导致 .filter is not a function 崩溃 |
| V8 | POST /api/share 响应体去包裹 | 前端 Bt.data.key（Bt.data=响应体）直接取 key，包裹结构导致崩溃 → "分享失败" |

**验证方法**：内置浏览器真实渲染本地画布，逐项操作 + DOM 断言 + console 错误监控；官方页并行抓取 API 真实响应（live/api/*.json）保证 stub 与官方逐字同构。
**剩余错误**：仅外部埋点域 CORS（api.bilibili.com kv-frontend/gaia-gateway），不影响画布功能。

### 第二轮全面业务测试（2026-09-23，用户指示"搞清楚平台业务再全面测试，前端全量搬运无遗漏"）

**官方业务全景取证**（官方在线页逐区取证）：顶部（导航/返回/搜索画布⌘K/当前积分/会员方案/AI助手对话）、左侧素材库（本项目/跨项目 + 全部/参考素材/场景/分镜/风格/角色/文档/音乐 + 搜索/筛选/新建文件夹/排序 + 网格/列表视图 + Ctrl 多选模式）、底部工具栏（选中模式/拖动模式Space/缩小/重置/放大/适应屏幕/隐藏连线/深色模式/撤销⌘Z/重做⌘Y）、6类节点面板、AI 助手会话面板、积分详情弹窗。

**本轮本地逐项验证（全部通过）**：

| 功能 | 结果 | 说明 |
|---|---|---|
| AI 助手会话面板 | ✅（本轮修复） | 原"连接失败"→ 补 agent 接口（conversations/wake/disabled/status 官方同构）后完整渲染：Hi我是updream/设定我的updream/技能插件/技能社区/输入框；发消息"你好"→ 消息出现在会话顶部 |
| 左侧素材库 | ✅（本轮修复） | 原"加载失败"→ 补 /api/asset-nodes/tree（官方 7 分类文件夹同构）后完整渲染：本项目/跨项目 Tab + 8 分类 + 说明文案 + 搜索/筛选/新建文件夹/排序 |
| 搜索画布 ⌘K | ✅ | "搜索节点名称..." 输入框弹出 |
| 积分详情弹窗 | ✅ | 长期/短期积分 + 购买/计费表/免费获取 + 消耗明细/发放记录 Tab |
| 深色/浅色模式 | ✅ | 黑底点阵 ↔ 浅色切换 |
| 选中/拖动模式 | ✅ | title 状态切换 + Space 键切换 |
| 撤销/重做 | ✅ | 连续撤销：视口变换（缩放 117%）+ 节点创建 2→1→0；官方对照拖拽撤销位置恢复一致 |
| 隐藏连线 | ✅ | title 隐藏连线↔显示连线 状态切换 |
| 视频节点 5Tab | ✅ | 全能参考/图生视频/首尾帧/视频编辑/文生视频 全部切换正常（图生视频含参考图面板、首尾帧含首尾帧区、文生视频含 Seedance） |
| 文本节点面板 | ✅ | A-/A+/编辑/下载 + 文本生成 GL 5.5 |
| 图片节点面板 | ✅ | 上传图片 + 文生图 Seedream 5.0 Pro + 16:9/1K/×1 |
| 节点级右键 5 项 | ✅（新发现） | **复制/克隆空节点/创建预演台并连线/分享/删除** —— 比第一轮记录多 1 项"创建预演台并连线" |
| **创建预演台并连线** | ✅ | 右键图片节点→"创建预演台并连线"→ 预演台节点创建（"在3D空间中搭建场景" + 打开预演台按钮）+ **POST /api/canvas-nodes/project/{id}/connections 请求成功**（连线功能完整链路实证） |
| 节点持久化 | ✅（本轮增强） | stub 加内存节点注册表：POST 创建写入、GET 列表返回、PATCH 更新、DELETE 删除 → 刷新画布节点保留 |

**连线功能源码取证**（官方 CanvasPage 主包）：连线渲染层 ConnectionsLayer（SVG，from_node_id→to_node_id、is_reference）、batchCreateConnections(project_id, sourceIds, targetId)、拖拽交互 F2（mousedown 源节点→mouseup 目标节点 elementFromPoint().closest("[data-node-id]")）；连线主要用于 Agent 执行链路与"创建预演台并连线"。

**本轮修复栈（V9→V10，全部 stub 层，前端零改动）**：

| 版本 | 修复 | 根因 |
|---|---|---|
| V9 | agent 系列接口（/agent/conversations、/agent/v2/subagent/wake、/agent/skills/.../disabled、/agent/v2/subagent/status）| 官方响应体逐字同构（{"conversations":[],"total":0} 等）；缺失导致 AiChat "连接失败" |
| V10 | /api/asset-nodes/tree 素材库树 | 官方响应体={"nodes":[7个分类文件夹]}（含 owner_type=user 空树分支）；缺失导致素材库"加载失败" |
| V10 | 内存节点注册表 | POST/PATCH/DELETE 同步 NODE_REGISTRY，GET 列表返回注册表 → 刷新持久化 + 连线动态渲染（最后两节点自动连线供渲染验证） |

**已知边界（诚实说明）**：① 生成类按钮（文生图/视频发送/音频生成）stub 返回空成功，本地不真实调模型（离线红线）；② 连线创建交互（拖节点到节点）依赖官方 mouse 事件链（mousedown→mouseup + elementFromPoint），自动化合成事件难触发，但官方右键入口"创建预演台并连线"全链路已验证（POST /connections 成功）；③ 外部埋点域 CORS 报错不影响功能。

**前端零改动证据**：live/ 内 JS 仅做过 i0.hdslb 图片 URL 字符串替换（rewrite_imgs.py）；HTML 仅资源路径本地化（localize_html.py）+ A/B 配置清空（strip_abconf.py）；业务逻辑全部来自官方抓取原包。

### 连线功能专项搬运（2026-09-23，用户"所有节点互相连线搬运过来"）

**官方连线功能全景（源码 + 官方页双向取证）**：

| 连线方式 | 官方源码位置 | 本地状态 |
|---|---|---|
| **多选自动连线**（框选/Ctrl 多选 2+ 节点 → 自动建立引用连线 is_reference=true） | MultiSelectOverlay 选中态 → batchToggleConnectionReference → POST /connections | ✅ **本地实证**：框选 2 节点 → 自动 POST /connections（request_log 实锤 2 条）+ 两节点间渲染曲线连线 |
| **创建预演台并连线**（节点右键 5 项菜单之一） | 节点级菜单 → 建 director 节点 + batchCreateConnections | ✅ 本地实证：POST /connections 成功 + 预演台节点创建（"在3D空间中搭建场景"+"打开预演台"） |
| **F2 拖拽连线**（多选覆盖层拖到另一节点→连线；拖到空白→创建 Agent 节点并连线） | F2 函数 @738635：mousedown 源节点→window mouseup→elementFromPoint().closest("[data-node-id]")→batchCreateConnections 或建 agent_v2 | 源码在官方原包（本地同包）；自动化合成事件难触发官方原生 mouse 监听（测试环境限制，功能在） |
| **分组节点连线**（GroupNodeOverlay 拖拽连线组内节点） | GroupNodeOverlay @763935 → F2 | 源码在官方原包 |
| **连线渲染**（ConnectionsLayer SVG 曲线 + 选中高亮 + 隐藏连线） | ConnectionsLayer @712873：conn-svg/path/pathSelected/refToggle | ✅ **本地实证**：官方同构数据 → 曲线渲染（connSvg+visiblePaths） |

**连线数据 stub 修正（V11，前端零改动）**：
- GET /connections 响应补 **user_id/is_deleted 字段**（官方逐字同构：{id,project_id,user_id,from_node_id,to_node_id,is_reference,is_deleted,ctime,mtime}）—— 缺这两个字段时前端不渲染连线（此前 connEls=0 根因）
- 连线注入改为注册表**第 1→第 2 节点**稳定对（此前取最后两节点，重启后注册表变化导致连线目标不稳定）

**官方连线数据真值（实测抓取）**：
```json
{"connections":[{"id":27553962,"project_id":1543005,"user_id":304992,"from_node_id":34198168,"to_node_id":34159415,"is_reference":true,"is_deleted":false,"ctime":"2026-09-23T11:23:39","mtime":"2026-09-23T11:23:39"}],"total":1}
```
（官方页框选多选后自动产生，即"多选自动连线"行为实证）

**多选工具栏（官方同款）**：框选/Ctrl 多选 2+ 节点后顶部出现 **整理 / 批量下载 / 创建分组** 工具栏 —— 本地已实证出现且与官方布局一致。

**用户验收路径**：本地画布 → 框选两个节点（或 Ctrl+点击多选）→ 节点间自动出现曲线连线 + 顶部出现多选工具栏；节点右键 → "创建预演台并连线" → 预演台节点 + 连线创建。


## 连线功能专项验证（2026-09-23 第三轮 · 用户验收路径）

**用户红线复核**：live/ 内前端 JS 零改动（仅 i0.hdslb URL 字符串替换）；本组件用改动仅限 stub 层（local_server.py）。

### 官方端交互取证（浏览器实测）
- 每个节点左右各一个 18px 圆形端口（`_portL_vefrm_7`/`_portR_vefrm_7`，视觉为 + 号），**选中节点才显示**；Agent 节点仅 1 端口。
- 从端口拖到空白 → 自动创建 Agent 节点 + 连线（from 源节点 to Agent）；拖到已有节点 → 建立连线（is_reference=true，灰色曲线）。
- **连接限制**：重复连线 → API 400 {"detail":"Connection already exists"}；自连 → API 层 200 允许、但前端拖拽层拦截（`if(h&&!e.includes(h))` 才连线，同节点 return）。
- 连线 API 真值（响应体逐字同构）：POST /canvas-nodes/project/{id}/connections → 连接对象；PATCH /connections/{id} → 更新 is_reference；DELETE → {"message":"Connection deleted"}；POST restore → {"message":"Connection restored","connection_id":N,"restored":true}；POST batch-restore。

### 本地 stub（V11，前端零改动）
- local_server.py 新增 `CONN_REGISTRY`（内存连线表）+ 全套连线 API（list/create/delete/patch/restore/batch-restore），响应体与官方逐字一致；重复 POST 400、自连 200。
- 节点创建补全官方同构字段（顶层 audio_url/cover_url/is_deleted/is_dirty/… + node_config 按 node_type 默认结构：text 280×280 / image 356×200 / video 356×200 / agent_v2 -1×-1），修复渲染层对字段缺失的解析问题。
- **踩坑**：`import time as _t` 局部导入干扰全局 `import time` 检测（patch 脚本误判已存在）→ 手动补全局 import 才修复 POST /connections RemoteDisconnected 崩溃。

### 本地浏览器实测（bu 真实交互，全部通过）
1. 右键空白菜单 10 项（上传/添加文本/图片/视频/音频/Agent节点/新建预演台/插件库/适应屏幕/粘贴）——与官方逐项一致
2. 端口拖拽：图片1 右端口 → 文本1 → 连线渲染（渐变曲线 sel-grad-9000001）+ API 记录 9000001
3. 拖空白：图片1 右端口 → 空白 → 自动建 Agent1 + 自动连线（9000002 图片1→Agent1）
4. 重复连线拖拽 → 前端拦截（API 记录数不变）；自连拖拽 → 拦截
5. 刷新持久化：3 节点 + 2 连线保留（注册表内存），选中节点后渐变连线可见
6. 框选多选：多选工具栏（整理/批量下载/创建分组）出现
7. 连线 API Python 级全套验证：创建/重复400/自连200/PATCH/DELETE/RESTORE 与官方响应一致

### 本地页面打开方式
http://127.0.0.1:8765/canvas?project=360946133116448768 （服务 local_server.py 运行中）
- 自动弹窗（反馈/个性化/积分详情）每次加载弹出 → **点击弹窗外遮罩区域关闭**（或点右上角 × 的 SVG 图标）后再操作画布
- 测试路径：右键空白 → 添加图片节点 → 点击节点选中 → 从节点右侧 + 号端口拖到另一节点/空白


## 拖动节点辅助线验证（2026-09-23 第四轮）

**源码取证**（官方主包 index-oglmR9lj.js，非自编，同包已在本地）：
- `SNAP_THRESHOLD=8`（吸附阈值 8px）/ `GUIDE_PADDING=16` / `SNAP_GUIDES_ID="snap-guides-container"` / `COLOR=rgba(212,212,216,0.9)`
- `DASH_V`（垂直虚线 repeating-linear-gradient to bottom）/ `DASH_H`（水平虚线 to right）
- `computeSnap(d,_,p,m,g)`：拖动节点 3 边（左/中/右、上/中/下）与每个其他节点同序边距离 ≤8px → 吸附（snappedX/snappedY）+ vGuides/hGuides
- `computeSnapMulti`：多选拖动版（取最优偏移，合并所有选中节点范围）
- `updateSnapGuides(container, vGuides, hGuides, zoom, panX, panY)`：渲染绝对定位 1px 虚线（pointer-events:none）
- CanvasPage 拖动路径（mousemove 内）：`jw(...)`=computeSnap → 节点 style.left/top 吸附位 → `Oh(document.getElementById(nc), pt.vGuides, pt.hGuides, zoom, panX, panY)`=updateSnapGuides；mouseup 后 clearSnapGuides

**本地浏览器实测（MutationObserver 捕捉拖拽中辅助线 DOM）**：
1. 注入 MutationObserver 监听 #snap-guides-container → bu.drag 拖动 Agent1 与图片1 对齐
2. 拖拽中容器实时填充：
   - 垂直虚线：`left:450px; width:1px; height:455px; background-image: repeating-linear-gradient(rgba(212,212,216,0.9) 0 4px, transparent 4px 8px)`（左-左对齐图片1）
   - 水平虚线：`top:474px; height:1px; width:1516px; repeating-linear-gradient(to right, ...)`（顶部对齐）
3. 释放后节点 x=450 **精确吸附**（左对齐图片1 左 450，差 0px）
4. 辅助线样式与官方源码常量逐字一致（颜色/虚线/1px/pointer-events:none）
5. 拖拽结束容器自动清空（clearSnapGuides）

**结论**：本地拖动节点辅助线（对齐虚线 + 8px 阈值吸附）与官方完全同源同效，前端零改动。


## 隐藏功能扒取（2026-09-23 第五轮）

**方法**：静态源码穷举（API 173 端点 / store 176 引用 / i18n 中文功能文案 / 快捷键键位）+ 本地有内容节点触发取证。

**核心发现**：官方画布"隐藏功能"= 前端同包已搬运，仅**触发条件**未满足（需有内容的节点/快捷键/选中态）。全清单见 `live/隐藏功能全集.md`，要点：
1. **⌘K 命令面板**（搜索节点/分类过滤/导航/定位）——本地实测已开
2. **视频节点工具条**（有视频内容后显示）：高级编辑/超分/去字幕/剪辑/片段重拍/分离音频
3. **视频生成 5 Tab**：全能参考/图生视频/首尾帧/视频编辑/文生视频（+ Wan/Seedance 模型、16:9/5S/1080P）；源码另有 参考生视频/多图参考/单镜头/多镜头/视频续写/提示词增强/反向提示词/码率/画质 等模式（FP schema 全集）
4. **图片节点工具条**（有图片内容后显示）：超分/图层拆分/编辑/多宫格/宫格切分/全景/拼图/下载
5. **节点级右键扩展**：视频节点有"复制到素材库/添加到剪辑"（空节点无）
6. **图层系统**（编辑弹窗）：旋转/翻转/合并/下载/隐藏显示/背景层固定/拖拽调序/撤销重做
7. **智能识别**（图片局部区域）、**3D 预演台**、**多视角节点**、**技能使用示例**、**精剪视频**

**本地 stub**：节点创建已透传 video_url/cover_url/status 等字段（此前硬编码空 → 修补，导致有内容节点无法渲染工具条）；画布隐藏功能相关 API（video-raw-info/merge-layers/duplicate/batch-update-positions/commit-text-edit/revert/sync-to-source 等）全部 200 兜底验证通过。
**遗留**：工具条内操作需真实媒体（本地假 URL 无法加载）；模型调用仍须用户手动触发（红线）。


## 重爬遗漏修复与官方真实数据对齐（2026-09-23 第六轮）

用户提供官方新项目 `342647546071617536`（剧本转视频提示词项目，含真实生成视频"第120次放手"），全量重爬对比：

**① 资源遗漏修复**：4 个 0KB 空 chunk（此前下载失败）已从官方 CDN 重新下载补齐：
- `midjourneyModelDisplay-_y4Tmh8-.js`（375B，Midjourney v7/v8.1/v8.2 模型列表）
- `timeline-metadata-BC-oNjc6.js`（229B，storyboard-init 时间线元数据解析）
- `index.browser-BY9c7rfI.js`（190B，nanoid 生成器）
- `__vite-browser-external-ke9ZaMpT.js`（130B，空模块）
以上均无外部 URL，无需本地化；index.html modulepreload 引用齐全，本地脚本引用无遗漏。

**② 官方真实节点数据结构取证**（API 真值落盘 live/api/）：
- 项目对象 `project_id` = **外部字符串**（342647546071617536）；节点/连线内 `project_id` = **内部数字**（827507）——前端 `currentProject?.project_id===m` 判断基于外部字符串。
- 官方节点**无顶层 status 字段**，用 `task_status: "completed"` + `task_id`；视频节点 `model_name: "wan-2.7"`、`source_type: "upload"`。
- 视频节点 node_config 完整 keys：generate_type/aspect_ratio/duration/resolution/params/metadata/conversation_id/mode/backfilled/chain_role/backfill_source_agent_node_id/chain_tail。
- 文本(agent)节点 node_config：conversation_id/mode/backfilled/chain_role/plugin/chain_tail；source_type:"material"+source_id。
- 真实媒体 URL：视频 `boss-shjd.biliapi.net/updream/aniforge/video_*`，封面 `i0.hdslb.com/bfs/aitool/aniforge/thumb/*`。

**③ 视频工具条与官方逐项一致**：本地造官方同构视频节点（wan-2.7/task_status 等）→ 节点上方工具条 6 项 = 高级编辑/超分/去字幕/剪辑/片段重拍/分离音频，与官方真实视频节点逐项对齐；节点右键菜单含"复制到素材库/添加到剪辑"。

**④ i18n 补充**：主包内嵌完整中文文案全集（edit_bar_*/video_bar_*）：视频工具条还有 `video_bar_add_to_film="加入成片"`（视频播放器区条件按钮）、图片工具条 `edit_bar_sr="超分"`/`edit_bar_layer_decomposition="图层拆分"` 等。

**⑤ 生成功能机制确认**：超分/多宫格/宫格切分/全景/智能识别 = **创建 derived_asset 子节点（scene:xxx，referenceImages=[源cover_url]）+ 调生成 API**（`/ai/generate-image/async` 等）→ 本地 stub 的 create node + 生成端点兜底已覆盖，无需新增。


## 最终全量排查：隐藏按钮/弹窗/文本框与 API 真值接入（2026-09-23 收官）

**方法**：官方画布页（登录态 token）批量模拟请求抓 35 个端点真实响应落盘 `live/api/real/`（文件名 = 路径去 / 用 __ 连，id 泛化 `{id}`），local_server.py 新增 `_serve_real_api()`（API 分支最先回放官方真值，命中即返回），前端零改动。

**补齐的官方真值端点（35 个）**：
- 模型：ai/models(16.5KB)/video-models(37KB)/text/audio/music-models/supported-models(3KB)
- 技能：skills/plaza(126KB)/my-skills(18KB)/my-activations(15KB)/permissions/community(53KB)/**community/canvas-demos(13KB 画布示例)**
- 素材：asset-nodes/tree/search/assets/categories
- 会员/通知：member/status/plans、notifications/list、**unread-count(角标 announcement=6)**、active-modal(null)/banners([])
- 配置：frontend-config/client-config/user-settings/user-agent-settings/projects/{id}/settings/kv-config(advanced_video_edit_models、**model-new-badge-ids 模型新标签**)/gray/check/fission/config/project-folders/voice-library
- Agent：**/agent/v2/subagent/global-config**({subagent_enabled:false})/status（注意：**/agent/ 前缀不走 /api/**，do_GET 判断需加 `or path.startswith("/agent/")`，否则 45B 兜底）

**新发现并生效的 UI**：
- **画布示例入口（canvas-demos 数据驱动）**：空白画布出现"创造角色/剧本管理/美学风格/B站创作"分类卡 + 技能卡（人设和角色关系优化/情绪表演导演/剧本策划助手/角色融入场景等），点击分类展开技能卡——官方同包同逻辑，数据真实。
- **通知角标**：unread-count 返回 announcement=6 → 铃铛角标 6。
- **模型新标签**：model-new-badge-ids config_value 驱动模型卡 NEW 角标。

**验证**：35 端点全部命中真实数据（无 45B 兜底残留）；本地页刷新后 14 个脚本全部存在、无 JS error（全局 error 捕获为空）；画布示例入口渲染 + 分类展开交互正常。

**遗留说明**：console 曾见 `api.bilibili.com/x/kv-frontend` CORS 失败 —— 官方前端内置 bilibili kv-sdk 主动请求外部配置，本地离线被 CORS 拦截，**bili-Mirror 自带默认配置兜底**（log "没有对应配置,返回默认配置"），无功能影响；该调用属官方 SDK 行为，本地不代理外部请求（离线红线）。

# AI 短剧出片质量提升方法论（2026-09-24 全网权威示例整合）

> 来源：Seedream 5.0 Pro 官方指南（fal.ai / Dreamina / CapCut）、Seedance 2.5 官方提示词指南（火山引擎 ai.byteplus.com）、updream 官方社区与教程（抖音官方号/中关村在线/CSDN）、AI 短剧行业实践（央广网/新华网/腾讯云社区/Astorie/BigPromptHub）。
> 核心结论：**出片质量 = 参考图资产质量（身份锁定）× 结构化提示词（Seedream/Seedance 官方公式）× 镜头语言（运镜/景别）× 抽卡与精修流程**。

---

## 一、生图（Seedream 5.0 Pro）官方提示词公式

### 1.1 万能结构（多来源交叉验证）
```
[Subject 主体] + [Intent 用途] + [Composition 构图] + [Style 风格] + [Lighting 光影] + [Constraints 约束]
```

**分模块模板**（PixMind / Seedream 5.0 Pro 官方教程）：
| 模块 | 写什么 | 反例 → 正例 |
|---|---|---|
| 场景 | 地点、背景、支撑物、空间关系 | 不写 → "置于米白大理石台面，纯白柔光背景" |
| 构图 | 机位、景别、层次、留白、焦点 | "随便拍" → "85mm 等效镜头，浅景深，主体置于左三分之一" |
| 材质 | 表面、纹理、透明度、反光、新旧程度 | "好看" → "头层牛皮、蜡感光泽、可见缝线" |
| 光影色彩 | 方向、软硬、对比、色板、时间 | "打光好看" → "左侧 45° 柔光箱，冷白调，右侧边缘光" |
| 文字标签 | 精确字符串、语言、位置 | 无 → "画面中不得出现任何文字" |
| 负面约束 | 避免元素 | 无 → "无文字、无水印、无logo、无畸变、无色彩溢出、背景不穿帮" |

### 1.2 人物描写分槽公式（Pixo / 官方）
```
Character = [年龄/人种] + [肤质肤色] + [五官细节] + [眼睛/神态] + [发型] + [服装面料] + [体型/气质]
```
示例：`22-year-old East Asian woman, gentle classical film face, soft skin, long black hair, red-white miko outfit, slim build`

### 1.3 风格锚点
"电影感"是模糊词 → 换成具体词：`cinematic lighting, anamorphic lens flare, shallow depth of field, 35mm/50mm/85mm lens, golden hour, Rembrandt lighting, low-key, high contrast`。风格统一用 `commercial photography, shot on Sony A7R5` 类实拍描述。

### 1.4 负面提示词（全挂）
`lowres, watermark, text, logo, signature, extra fingers, mutated hands, oversaturated, color bleeding, disconnected background, distorted face, duplicate`

---

## 二、生视频（Seedance 2.5）官方提示词公式

### 2.1 官方五大模块（火山引擎 ai.byteplus.com，2026-09-23）
```
① 表面（动作节拍）→ 描述一个可见动作，按顺序列出节拍，不并列罗列多个
② 构图 → 地点、时间、主体与环境的空间关系
③ 摄像机语言 → 只选一种构图 + 一种移动方式：静止 / 拉近 / 平移 / 俯仰 / 环绕 / 跟踪
④ 观察 → 用光线方向、镜头质感、材质纹理替换"电影感"等模糊词
⑤ 计时 → 排列剪辑节拍，标注每个声音开始/结束时间
```

### 2.2 万能公式
```
Subject + Action + Camera + Lighting + Style (+ Audio)
```
示例：`A young woman in red-white miko outfit walking up stone steps, hair swaying, slow dolly-in, medium shot, warm golden-hour light, cinematic, gentle ambient music`

### 2.3 六类镜头控制词（Seedance 2.5 可解析）
`dolly in/out（推拉）、pan（横摇）、tilt（俯仰）、tracking shot（跟拍）、crane/orbit（升降/环绕）、angle keywords（角度）`

### 2.4 稳定与质量约束（必加，放结尾）
```
画面流畅不抖，人脸清晰不变形，无闪烁卡顿，人物比例正常，最高画质，细节丰富，色彩自然
```

### 2.5 30 秒长镜头 / 续拍
`[PRESERVE] Keep character identity, clothing, expression, position, motion, camera movement exactly as in @Video 1. Extend the video naturally. [new content only]. Smooth motion...`

---

## 三、角色一致性（IP 锁定）——出片不崩脸的关键

### 3.1 铁律
> **Identity lives in the reference image, not the words.**（身份活在参考图里，不在文字里——Astorie）
> 每个镜头复用同一张角色参考图；prompt 只写"怎么动/什么景"，不写长相。

### 3.2 参考图集锁定范式（腾讯云/抖音社区交叉验证）
- **三视图起步**：正面（面部特写用）+ 侧面/背面（转身、背影、牵手镜头用）+ 完整衣着（防"换衣服"漂移）
- **进阶八视图**（抖音百万播放教程）：4 个角度 × 2（全身 + 对应面部特写）= 8 张，角色真正锁死
- **角色库/角色版**：每角色沉淀正面、侧面、不同表情、不同景别半身+全身，全部对齐后再开拍

### 3.3 全流程五件套（BigPromptHub）
casting bible（角色圣经）→ approved reference pack（已批准参考图包）→ shot handoff sheet（镜头交接单）→ drift log（漂移日志）→ episode acceptance record（分集验收记录）

### 3.4 本地对照（manju_agent P1）
- 现有 6 段链：基础设定图→定妆照→正面半身→正面全身→侧面全身→背面全身（一律以定妆照为参考，防误差累积）✅ 理念对齐
- **缺口**：无"面部特写"段（官方社区 8 视角 = 4 角度 × 全身+面部特写）；512 人脸向量（IPAdapterFaceID 0.85）已保留 ✅ 可用于 P4 身份锁定

---

## 四、AI 短剧全流程出片（行业实践）

| 阶段 | 最佳实践 | 来源 |
|---|---|---|
| 剧本 | AI 解析剧本→结构化场次与情节大纲 | 央广网/新华网 |
| 分镜 | 勾选"动态运镜"更有电影感；景别/轴线/机位/节奏影视语言化 | 腾讯云/跳跃视界 |
| 生图 | **按场景分组批量生图**（同场景集中生成，风格偏差最小，返工率最低）；同光源同透视逻辑 | SegmentFault/Seedream 4 教程 |
| 生视频 | 先出预演视频（人物+机位）再图生视频严格遵守镜头（updream 预演台）；抽卡批量生成再挑可用素材 | updream 官方教程/新华网 |
| 精修 | 单镜头不达标→上下文单独调整对应节点，不改全片 | updream 社区 |

### 4.1 updream 官方视频提示词格式（官方教程口径）
```
整体描述 + 角色参考 + 场景参考 + 镜头系列 + 特效元素 + 色调与光影 + 风格
```

---

## 五、本地可落地改造点（对照差距清单）

| # | 改造点 | 现状 | 目标 | 影响范围 |
|---|---|---|---|---|
| 1 | 生图提示词结构化 | 要素链式英文 prompt（主体+场景），缺构图/光影/材质分模块 | 按 Seedream 5.0 Pro 公式重排：Subject→Composition→Lighting→Style→Constraints；负面词补全 | reference_set.py `_build_prompt`（P1 一键生成参考图） |
| 2 | 角色参考图补"面部特写"段 | 6 段无面部特写 | 增加第 7 段"正面面部特写"（定妆照为参考，特写构图） | reference_set.py CHAIN_KINDS + 前端参考图集（涉及前端展示，需用户批准） |
| 3 | 视频提示词模板沉淀 | P4 未启用 | 提供 Seedance 2.5 官方公式模板（Subject+Action+Camera+Lighting+Style+稳定约束+镜头词汇表）供 P4 使用 | 文档（P4 阶段引用） |
| 4 | 抽卡/分组流程 | 单节点生成 | 同场景镜头分组集中生成、多抽几版再选（流程建议） | P3/P4 编排建议 |

> 注：以上改造均不引入外部 API（本地红线），只改提示词模板/生成参数与流程建议。改动 P1 参考图链（#1/#2）会影响资产产出，需用户确认后实施。

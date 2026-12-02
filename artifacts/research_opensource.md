# 13 槽位角色拼装器 · 开源项目与免费素材调研报告

> 调研日期：2026-09-29
> 拼装器规格：512×640 舞台，13 槽位（头/发/头饰/身体/上衣/下装/鞋/左臂/右臂/左腿/右腿/配饰/面部），分层贴图 + 可动纸偶（paper puppet）模式。
> 原则：许可证与槽位/分层均从页面原文读到；打不开的链接单独标注；宁可少而准。

---

## 一、逐项目查证（编号清单）

### 1. Universal LPC Spritesheet Character Generator / LPC 体系
【结论】免费在线像素角色生成器，输出整图 spritesheet（预渲染动画帧），**不是可独立拖动的分层纸偶零件**——它把身体各部位在服务端合成一张走帧 PNG，无法拆成 13 个可动层。可作像素风美术参考/配色/走帧素材，不能直接当 13 槽零件拼装器。
【来源】https://liberatedpixelcup.github.io/Universal-LPC-Spritesheet-Character-Generator/ （GitHub Pages 在线生成器，免登录）；镜像 https://lrusso.github.io/Universal-LPC-Spritesheet-Character-Generator/
【许可证】**OGA-BY 3.0 / CC-BY-SA 3.0 / GPL 3.0**（页面 Credits 逐行标注 "Licenses: OGA-BY 3.0, CC-BY-SA 3.0, GPL 3.0"；镜像页顶部写明 "All art is dual licensed: GPL3 and CC-BY-SA3"）。**必须署名作者**（页面红字 "You must credit the authors"）。
【分层/槽位】当前生成器 UI 实际分组（页面原文 "Available Items"）：**Body Type（Male/Female/Teen/Child/Muscular/Pregnant）、Body、Head、Hair、Headwear、Arms、Torso、Legs、Feet、Tools、Weapons**。输出：Spritesheet (PNG)、Credits TXT/CSV、ZIP（按 animation / 按 item / 按 animation+item / 按 frame 拆分）、JSON 剪贴板导入导出。
【可用性】**可用**（免费、在线、免登录）；输出为 baked spritesheet，非分层 PSD。
【证据】页面 "Download" 区列出 Spritesheet (PNG)/ZIP: Split by animation/ZIP: Split by item/Export JSON；"Available Items" 列出 11 个分组；Credits 区列出三件许可证。
【置信度】已查证（在线生成器页原文）。
【备注】raw README（https://raw.githubusercontent.com/sanderfrenken/Universal-LPC-Spritesheet-Character-Generator/master/README.md）**抓取失败**（link fetch error），但在线生成器页信息更直接，已替代。

### 2. DragonBones（白鹭/腾讯 2D 骨骼动画）
【结论】开源 2D 骨骼动画系统，运行时（含 Web JS）活跃维护，**桌面编辑器已停更**，现由沧月团队改名 Loongbones 继续（云端 AI 工具）。其"avatar 系统"机制（任意图片挂到 armature 槽位、运行时一行代码换图）与本拼装器 13 槽位思路高度同构，是最值得参考的技术栈。
【来源】GitHub 组织 https://github.com/DragonBones ；官网 http://dragonbones.github.io ；中文站 https://www.dragonbones.cn/doc/
【许可证】运行时仓库标注 **MIT**（GitHub org 列表中 DragonBonesJS / CSharp / CPP / AS / DesignPanel / Tools 均标 MIT）。
【分层/槽位】armature（骨架）+ 多个 slot（插槽，每槽挂一张纹理贴图/纹理集子图）+ 骨骼关键帧；官网原文 "Any image belongs to an armature can be changed by one line of code at runtime"、"Use several image pieces to compose various animations"——即槽位换图式拼装。
【可用性】**运行时可用（开源 MIT）**；**编辑器停更**（DesignPanel ActionScript 仓库最后更新 2021-04，Tools HTML 仓库 2022-06；DragonBonesJS 运行时 2026-01 仍有提交）；继任者 Loongbones（loongbones.com）为云端工具。
【证据】GitHub org 页列出 16 仓库及 MIT 标签与最后更新时间；Spine 官方论坛帖（esotericsoftware.com）确认 "dragonbones…open-source…no longer maintained…renamed to loongbones"。
【置信度】已查证（GitHub org 页）+ 一方说法（论坛停更描述）。

### 3. Live2D Cubism 免费版
【结论】免费版参数化网格变形（非贴图切换），半身上半身 VTuber 向，**不是整身 13 槽零件拼装**；口型是参数驱动（PARAM_MOUTH_OPEN_Y 0→1 张嘴、PARAM_MOUTH_FORM -1→1 笑/怒），靠 blend shape 网格变形而非换嘴贴图。
【来源】功能对比 https://www.live2d.com/en/cubism/comparison/ ；标准参数表 https://docs.live2d.com/en/cubism-editor-manual/standard-parameter-list/
【许可证】免费版可商用，但仅限"一般用户 / 年销售额 <1000 万日元的小微企业"；超出限制无法保存。
【分层/槽位】PSD 图层 → 每图层自动生成一个 ArtMesh；parts = 图层文件夹。**免费版硬限制（对比页原文）**：纹理文件每模型 **最多 1 张（≤2048px）**、ArtMesh **最多 100**、Motion 参数 **最多 30（含 blend shape 参数）**、Blend Shape 参数 **最多 3**、Deformer **最多 50**、parts（文件夹）**最多 30**、Warp 变形器分割 **最多 9×9**、导出图序列/GIF/视频 **最大 1280×720**。
【可用性】**免费版可用**（有上述数量上限）；专业版收费。
【证据】对比页逐行列出 FREE 列数值；参数表原文 "Mouth Open/Close ParamMouthOpenY 0→1 Open mouth when +"、"Mouth Deformation ParamMouthForm -1→1"。
【置信度】已查证（官方对比页 + 参数手册）。

### 4. Synfig Studio
【结论】开源矢量+位图 2D 动画软件，内置完整骨骼系统做 cutout/纸偶动画，**活跃维护**；但是桌面端（Windows/Linux/macOS），非 Web 可嵌入库，只能作纸偶绑定流程参考，不能直接拼进前端。
【来源】https://www.synfig.org/ ；骨骼教程 https://synfig.readthedocs.io/en/stable/quick_start/bones_cutout.html
【许可证】**GPL v3**（官网原文 "free and open-source software licensed under GNU GPL v3"）。
【分层/槽位】Skeleton Layer + bones，位图图片分层（upperArm/lowerArm/hand 各成一组 layer）后绑骨；官网原文 "Full-featured bone system allows to create cutout animation using bitmap images or control your vector artwork"。
【可用性】**可用**（免费开源、活跃：1.5.5 于 2026-03 发布）；桌面软件，无 Web 运行时。
【证据】官网 Features→Bones 原文；下载新闻列表显示 1.5.5（2026-03-22）、1.5.4（2026-01-18）。
【置信度】已查证（官网）。

### 5. 其他开源纸偶/剪纸动画项目（挑 2 个最相关）

#### 5a. ChibiRigKit（浏览器单图→2D 可动角色）
【结论】浏览器内把单张 PNG 拆成可动零件（脸/眼/口/发/体），支持眨眼/视线/口型/头部旋转/头发衣服物理、摄像头人脸追踪、麦克风口型对嘴、导出 HTML+ZIP。是**与本拼装器同为 Web 端纸偶**的最直接参考架构。
【来源】https://github.com/milkc0de/ChibiRigKit ；在线 playground https://milkc0de.github.io/ChibiRigKit/
【许可证】**源码 Apache-2.0**（早期 release 仍按 MIT）；**角色美术/截图/logo 等媒体不被 Apache 覆盖**（须另看 MEDIA_NOTICE）；第三方 MediaPipe 另算。
【分层/槽位】从单图自动拆 rig 零件（顔/目/口/髪/体），运行时零件化渲染；口型支持麦克风驱动。
【可用性】**可用**（开源、活跃 beta，2026-09 发布；自动 rig 需 Codex CLI，运行/导出不需要）。
【证据】README 原文 "PNGなどの1枚絵からリグ作成…まばたき、視線、口パク、ヨー/ピッチ/ロール…完成品をHTML + ZIPとして書き出し"；License 段 Apache-2.0。
【置信度】已查证（README 原文）。

#### 5b. Godot 引擎内置 Cutout Animation（技术参考，非素材）
【结论】Godot 4.x 官方 cutout animation 文档：把角色拆成若干图片片、各片绕枢轴小步移动旋转形成纸偶动效，是"分层贴图+可动"范式的教科书实现；引擎本身免费 MIT。
【来源】https://docs.godotengine.org/en/4.4/tutorials/animation/cutout_animation.html
【许可证】Godot 引擎 MIT；文档示例代码 MIT。
【分层/槽位】角色由多个 piece（纸片）组成，各自绕 pivot 旋转/位移。
【可用性】可用（参考实现）；非本 Web 项目可直接调用的库。
【证据】文档原文 "Characters' bodies are usually made out of several pieces…moves and rotates the parts in small increments"。
【置信度】已查证（官方文档）。

> 备注：搜索中另出现 Keyframes（KDE 剪纸动画编辑器）、Celluloid、Kiriki 等桌面动画软件，均为独立创作软件、非 Web 零件拼装库，与本拼装器形态差距大，未逐一深查。

### 6. 免费卡通角色分层素材

#### 6a. Kenney "Modular Characters"（CC0，最直接可用）
【结论】扁平矢量风模块化角色零件包，425 个独立文件，**就是分层零件**（躯干/上衣色块、发型、头/脸、手臂、腿），可直接对位拼装。
【来源】https://kenney.nl/assets/modular-characters ；OpenGameArt 镜像 https://opengameart.org/content/modular-character-pack
【许可证】**CC0 1.0（公共领域，免署名、可商用）**（页面原文 "License Creative Commons CC0"）。
【分层/槽位】预览图可见独立零件分块：多色 torso/上衣、各类发型（hair pieces）、头部/脸型/肤色、手臂与腿——按文件拆分，非整图。
【可用性】**可用**（免费下载、免登录）；扁平矢量几何风、非写实。
【证据】页面 "Files 425× / Category 2D / License CC0"；预览拼图显示上衣/头发/脸/四肢各自成组。
【置信度】已查证（Kenney 官方资产页）。
【补充】Kenney "Shape Characters"（https://kenney-assets.itch.io/shape-characters ，CC0）含独立面部特征与手，"over 100 sprites, spritesheets and separate sprites"，面部槽可直接用。

#### 6b. OpenGameArt「Anime-style female base sprite」+ 配件包（分层动漫女性基础）
【结论】像素风（顶视 RPG 32×32 向）女性动漫基础身，**头/发/脸/甲由独立包分离提供**，是少数明确"分层女性基础角色"。
【来源】https://opengameart.org/content/anime-style-female-base-sprite ；配件：http://opengameart.org/content/hair-male-and-female-anime-base-sprites 、http://opengameart.org/content/faces-female-anime-base-sprites 、http://opengameart.org/content/armor-male-and-female-anime-base-sprites
【许可证】**CC-BY 3.0 / CC-BY-SA 3.0 / GPL 3.0 / GPL 2.0**（页面 License(s) 四选），须署名 Mandi Paugh / OpenGameArt 委托作品。
【分层/槽位】base 身体 + 独立 Hair 包 + Faces 包 + Armor 包（页面原文 "Accessories (hair, armor, faces) are here"）。
【可用性】**可用**（免费下载）；像素风、顶视小尺寸、需署名。
【证据】页面 "License(s): CC-BY 3.0, CC-BY-SA 3.0, GPL 3.0, GPL 2.0" 及三个配件链接。
【置信度】已查证（OGA 资产页原文）。

### 7. 熊猫头（panda meme）PNG 开源合集
【结论】ChineseBQB 是 GitHub 上最大的中文表情包合集仓库，含「015 Golden_Curator_Panda 金馆长熊猫 241 张」；**但仓库本身只做收集聚合，图片无开放许可证**（大量为名人/明星脸 meme，受版权保护），仅适合视觉参考，**不可作为可再分发/可商用资产直接打包进产品**。
【来源】https://github.com/zhaoolee/ChineseBQB （Gitee 镜像 https://gitee.com/ar324/ChineseBQB ；在线预览 https://zhaoolee.github.io/ChineseBQB/ ）
【许可证】**仓库代码可开源，但收录图片无统一开源许可**（页面无 LICENSE 声明图片 CC0；系网友投稿的 meme 合集，含姚明/金馆长/花泽香菜/名人明星脸，版权归原作者）。
【分层/槽位】非分层零件——是一张张完整表情 PNG（2807 张），015 熊猫类 241 张整图。
【可用性】**仅参考**（可在线浏览/git 下载）；图片不可自由商用/再分发。
【证据】仓库目录列出 "015Golden_Curator_Panda金馆长熊猫🐼BQB(已收录241张)"、"共收录2807张表情包"。
【置信度】已查证（Gitee 镜像 README 原文）。
【备注】其余搜索命中（包图网/千库/千图/熊猫办公/爱给网等）均为需登录/付费商用图库，**未采用**（按红线不碰）。

---

## 二、可直接用于 13 槽拼装器的素材源 · 推荐表

| 名称 | URL | 许可证 | 分层结构 | 与本项目 13 槽映射 |
|---|---|---|---|---|
| Kenney Modular Characters | https://kenney.nl/assets/modular-characters | CC0（免署名可商用） | 425 个独立 PNG：上衣/torso、发型、头/脸、手臂、腿分文件 | 上衣→Torso 槽；发→Hair；头/脸→Head/Face；臂→左右臂；腿→左右腿/鞋；**最直接可用** |
| Kenney Shape Characters | https://kenney-assets.itch.io/shape-characters | CC0 | 独立面部特征 + 手，100+ sprites | 面部→Face 槽；手→手臂末端 |
| OGA Anime female base + 配件包 | https://opengameart.org/content/anime-style-female-base-sprite | CC-BY 3.0 / CC-BY-SA 3.0 / GPL（须署名） | 基础身 + 独立 Hair/Faces/Armor 三包 | 身体→Body；发→Hair；脸→Face；甲→上衣/配饰 |
| DragonBones 运行时（技术栈） | https://github.com/DragonBones | MIT | armature + slot（每槽一张贴图）+ 骨骼关键帧 | 13 槽 = 13 个 slot，运行时换图即换装——**拼装器内核可借鉴** |
| ChibiRigKit（技术栈） | https://github.com/milkc0de/ChibiRigKit | Apache-2.0（美术另算） | 浏览器内零件化 rig（脸/眼/口/发/体）+ 口型 | 前端纸偶运行时/口型对嘴参考；Face 槽参数化 |
| LPC 生成器（参考/美术） | https://liberatedpixelcup.github.io/Universal-LPC-Spritesheet-Character-Generator/ | OGA-BY 3.0 / CC-BY-SA 3.0 / GPL 3.0（须署名） | UI 槽：Body/Head/Hair/Headwear/Arms/Torso/Legs/Feet/Tools/Weapons；输出整图 spritesheet | 槽位命名/配色参考；**不能拆成可动层** |

**不建议直接作为资产的**：Live2D FREE（半身上半身向、参数化网格而非槽零件、1 张纹理上限）；Synfig（桌面软件无 Web 运行时）；ChineseBQB 熊猫头（meme 图片无开放许可，仅参考）。

---

## 三、打不开 / 需注意的链接
- https://raw.githubusercontent.com/sanderfrenken/Universal-LPC-Spritesheet-Character-Generator/master/README.md —— 抓取失败（link fetch error）；已用在线生成器页替代取证。
- itch.io / qudonghua / bugu188 按红线未访问。
- 包图网/千库/千图/熊猫办公/爱给网等中文图库需登录付费，未纳入。

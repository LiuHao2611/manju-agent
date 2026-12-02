# 资产卡片 / 资产页 前后台盘点（重做前调研）

> 范围：`/projects/:id/assets` → `src/components/Assets.vue`（120KB，三栏布局：左=剧本提取 / 中=资产网格 / 右=参考图生成）
> 目标：先把「有用 / 无用(死控件) / 误导 / 混乱点」整理出来，作为完全重做的依据。
> 现状判定基于源码逐行核对，**未跑 UI**，UI 实际观感以你截图为准。

---

## 一、资产卡片本体（`.asset-card`，网格中每个资产）

卡片结构（`Assets.vue:1698-1737`）：缩略图 + 覆盖操作层 + 信息区（名称+提示词+标签）。

| 元素 | 位置 | 分类 | 说明 |
|---|---|---|---|
| 缩略图（点击预览） | 1699-1700 | ✅ 有用 | 点击放大预览，全局复用 |
| 角色卡「网格图标」按钮 | 1702-1705 | ❌ **死控件** | `@mousedown.stop` 无 `@click`，title 写"角色卡不可直接拖入提示词（请拖拽阶段卡引用）"。既不可点也无任何逻辑，纯装饰 |
| 角色卡「编辑」按钮 | 1706-1708 | ✅ 有用 | `openRoleEditor(a)` 打开 RoleEditorModal |
| 角色卡「预览」按钮 | 1709-1711 | ✅ 有用 | 同缩略图点击 |
| 非角色卡「预览」按钮 | 1715 | ✅ 有用 | |
| 非角色卡「复用至本集」 | 1716 | ✅ 有用（仅全集） | `reuse(a)`，深拷贝回本集 |
| 非角色卡「删除」 | 1717 | ✅ 有用（仅本集） | `del(i)`，带引用检查 |
| 徽标「特征已提取」 | 1719 | ⚠️ **误导** | `hasFeature = role && cover_url 非占位`。只要有图就显示"特征已提取"，但真实 512 维向量是另一套（/face-vectors）。**上传任何图都会亮，名不副实** |
| 徽标「全集」 | 1720 | ✅ 有用 | `isGlobal` |
| 徽标「角色定位」 | 1721 | ✅ 有用 | roleType 着色 |
| 徽标「提示词缺失」 | 1723 | ✅ 有用（红线） | prompt 空时红标，强制补全 |
| 「阶段/姿势」开关 | 1724-1726 | ✅ 有用（角色专属） | 展开角色多阶段面板 |
| 名称输入框（inline） | 1730 | 🔶 混乱 | `v-model` + `@change=save`，全局下 disabled。每张卡一个输入框，网格里视觉很重；改完即时存（无防抖），易误触 |
| 提示词文本框（inline textarea） | 1732 | 🔶 混乱 | 绑 `a.prompt`，但 `save()` 把它当 `description` 存（**命名错位**：界面叫"提示词"，库里是 description）。textarea 撑高破坏网格对齐 |
| 标签行（前 3 个，只读） | 1733-1735 | 🔶 鸡肋 | 仅展示前 3 个 tag，**卡片上无法增删标签**（只能在上传弹窗/角色编辑里改） |

**卡片级关键问题**
- 角色卡 `:draggable="a.type !== 'role'"` 为 false（1703、1736 注释说"按 R1 请拖拽阶段卡引用"），即**角色卡根本不能拖**，而那个"网格图标"又伪装成拖拽手柄 → 双重误导。
- 非角色卡设了 `dragstart` 写 `dataTransfer('application/x-manju-asset', …)`（1699），但**本组件无接收方**，需确认分镜编辑器(`ProjectFragmentEditor`)是否消费；若未消费则该拖拽是**悬空无效功能**。

---

## 二、资产页工具栏 & 面板功能

### 顶部（1260-1275）
| 功能 | 分类 | 说明 |
|---|---|---|
| 标题 + 副标题 | ✅ | |
| `ProjectModelBar`（模型选择） | 🔶 重复 | stage="create"，与左侧"本地模型回退"select 是**两个模型入口**，易混 |
| 「本集 / 全集」切换 tab | ✅ 有用 | |
| 「角色/场景/道具」tab | ✅ 有用 | |

### 左侧：从剧本提取资产（1280-1547）
| 功能 | 分类 | 说明 |
|---|---|---|
| 剧本来源 radio（项目/粘贴） | ✅ 有用 | 核心 P1 流程 |
| 粘贴文本框 + 拖文件(.txt/.md/.srt/.docx) | ✅ 有用 | |
| 「本地模型回退」select | 🔶 重复/小众 | 与顶部 ProjectModelBar 重复；仅当在线模型未配才回退 |
| 运行日志面板 | ✅ 有用 | |
| 剧本扩写按钮 | ✅ 有用 | `onExpandStory` |
| 开始提取 / 停止 | ✅ 有用 | |
| 候选复核（勾选/改名/role_type/描述/身份卡） | ✅ 有用 | 三步流程 |
| 提取草稿恢复/丢弃 banner | ✅ 有用 | |
| 详细剧本折叠面板 | ✅ 有用 | 扩写产物展示 |

### 中间工具栏（1616-1648）
| 功能 | 分类 | 说明 |
|---|---|---|
| 搜索框 | ✅ 有用 | |
| 标签栏 tag-bar | 🔶 几乎无用 | `v-if uniqueTags.length`；提取资产不带 tag、参考图生成也不填 tag → **标签几乎永远为空，栏位不显示** |
| ＋上传素材 / ＋上传到全集 | ✅ 有用 | 打开带元数据的上传弹窗 |
| 🌐 从全集导入 | ✅ 有用 | |
| 📥 导入历史角色卡 | ✅ 有用（角色tab） | 跨项目深拷贝 |
| 🧠 从历史记忆导入 | ✅ 有用 | 记忆库复用 |
| 🎬 从剧本生成角色 | ✅ 有用 | 批量触发六步管线(generate-card-v2) |
| 🗄 清空档案资产 | ✅ 有用（危险） | 解绑入全集，不删行 |

### 中间：拖拽上传区 / 提示条（1650-1685）
| 功能 | 分类 | 说明 |
|---|---|---|
| 空状态 drop-zone | ✅ 有用 | |
| 非空时 drop-hint-bar | ✅ 有用 | 同上悬空拖拽问题 |

### 右侧：参考图生成面板（1771-1777）
| 功能 | 分类 | 说明 |
|---|---|---|
| `ReferenceGenPanel` | ✅ 有用 | 批量/单资产生成参考图集，P1 关键 |

### 弹窗（1780-1937）
| 弹窗 | 分类 | 说明 |
|---|---|---|
| 上传元数据弹窗（批量类型/角色定位/描述/标签） | ✅ 有用 | |
| 从全集导入弹窗 | ✅ 有用 | |
| 导入历史角色卡弹窗 | ✅ 有用 | |
| 从历史记忆导入弹窗 | ✅ 有用 | |
| 阶段表单 / 姿势表单 | ✅ 有用（角色） | |
| 角色编辑弹窗 RoleEditorModal | ✅ 有用 | |

---

## 三、后端接口对照（`server/routers.py`）

前端实际调用（api.js 导入）：`listAssets / listProjectAssets / uploadImage / uploadGlobalAsset / uploadProjectAsset / importRole / importScene / importProp / listImportableRoles / updateAsset / deleteAsset / listStagesWithPoses / addStage / delStage / addPose / delPose / extractAssetsFromStory / batchCreateProjectAssets / archiveClearProjectAssets / getLocalModels / getOllamaStatus / testModelConnection / generateCharacterCardV2 / recommendMemory / importMemory / commitStory / getStoryVersion / expandStory / getDetailedStory / matchAssets / assetRefCheck`

| 后端端点 | 前端是否用 | 分类 |
|---|---|---|
| POST `extract-assets` | ✅ | 核心 |
| POST `assets/batch` | ✅ | |
| POST `assets/archive-clear` | ✅ | |
| GET `assets/{id}/face-vectors` | ⚠️ 仅 RoleEditorModal 用，**资产卡没用**（卡片用 cover_url 冒充） | 孤岛 |
| GET/POST `stages/{id}/face-vector[/extract]` | ✅(RoleEditorModal) | |
| POST `assets/{id}/generate-card`（**v1**） | ✅(RoleEditorModal) | v1 仍被角色编辑用 |
| POST `assets/{id}/generate-card-v2` | ✅ | 批量生成 |
| GET/PATCH `identity-card` | ✅(RoleEditorModal) | |
| POST `reference-set/generate`、GET `reference-set`、POST `…/regenerate` | ✅(ReferenceGenPanel) | |
| POST `assets/import`、GET `assets/importable-roles` | ✅ | |
| GET `assets/reference-set/queue`、DELETE `…/queue/{id}` | ✅(ReferenceGenPanel) | |
| GET `reference/workflows`、`/reference/workflow`、`/reference/workflow/preview` | ✅(ReferenceGenPanel 选工作流) | |
| GET `assets/{id}/ref-check` | ✅ | 删除前引用检查 |
| POST `projects/{id}/match-assets` | ✅(ProjectPlanning) | 非本页但资产相关 |

> 结论：后端资产接口**基本都被消费**，没有纯孤儿端点。问题集中在**前端资产卡**：徽标逻辑错、inline 编辑混乱、死按钮、两套模型入口。

---

## 四、"混乱"根因小结（重做要解决的）

1. **卡片信息密度过高**：每张卡塞了 2 个可编辑表单 + 4 类徽标 + 覆盖操作层 + 阶段开关 → 网格视觉很挤，且 textarea 撑高破坏对齐。
2. **死控件**：角色卡"网格图标"按钮无任何逻辑；角色卡又不能拖（`draggable=false`），文案还说"请拖拽阶段卡引用" → 自相矛盾。
3. **误导徽标**："特征已提取"只看有没有图，不等于真的提取了特征向量。
4. **命名错位**：卡片 textarea 标"提示词"，存库却是 `description`；且无独立"提示词/一致性句"字段在卡片上编辑（生成参考图真正需要的 `prompt` 来自 identity_card，卡片上这条容易和 description 混淆）。
5. **重复入口**：顶部 `ProjectModelBar` + 左侧"本地模型回退"双模型选择。
6. **悬空功能**：非角色卡拖拽设了 dataTransfer 但本页无接收方（依赖分镜编辑器消费，需核实）。
7. **标签体系形同虚设**：提取/参考图都不写 tag，标签栏几乎永远不出现，且卡片上不能改 tag。

---

## 五、重做建议方向（待你拍板，未动手）

- **卡片简化为"展示卡"**：缩略图 + 名称 + 状态徽标（提示词缺失/全集/角色定位/真实特征向量）+ hover 操作（预览/编辑/删除/复用）。把"名称/提示词"编辑移入**详情抽屉/角色编辑弹窗**，不在网格里 inline 编辑，解决撑高与误触。
- **删死控件**：去掉角色卡网格图标按钮；角色卡若需拖拽，要么实现要么明确移除文案。
- **修徽标**："特征已提取"改为真实查 `face-vectors` 状态，或改名"已有定妆照"。
- **统一模型入口**：只留一处（建议顶部 ProjectModelBar），删左侧"本地模型回退"select（或下沉到高级设置）。
- **标签可用化**：卡片上支持查看全部 tag + 快捷增删；否则直接隐藏标签栏。
- 以上为调研结论，等你确认"重做范围"后再出方案+落地。

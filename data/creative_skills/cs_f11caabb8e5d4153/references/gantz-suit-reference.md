# 无缝液态胶衣锚点（着装唯一真源）

本文件是胶衣提示词的"着装唯一真源"。**所有提示词必须整体复制锚点句，一字不改，不允许替换、缩写或加入破坏无缝感的词。**

## 锚点句（Anchor Sentence）

**英文锚点（每条提示词必须整体包含）**

```text
wearing a one-piece seamless deepest true black liquid latex membrane, symbiote-like second skin, absolutely no zippers, no seams, no stitching, no panels, no buckles, no straps, no visible lines of any kind, pure uninterrupted jet-black surface, ultra-thin fluid rubber film, intense mirror-like glossy black finish, wet-black mirror coating, high-reflection black surface, liquid black silk texture, deep black with soft mist light reflections, flowing over the body as a single continuous layer, clinging tightly to the skin, perfectly conforming to every body curve
```

**中文锚点（中文对照段使用）**

```text
身穿一体式无缝最纯正黑色液态乳胶膜，共生体般的第二层皮肤，绝对没有拉链、接缝、缝线、面板、搭扣、绑带，没有任何可见线条，纯粹连续的漆黑色表面，超薄流体橡胶膜，强烈的镜面光泽黑质感，湿黑镜面涂层，高反射黑色表面，液态黑丝缎纹理，深黑表面浮着柔和雾光反射，如单一连续层流过全身，紧贴肌肤，完美贴合每一处身体曲线
```

## 为什么不要"科技线条/面板"（旧版教训）

旧锚点中的 silver metallic tech lines / panel accents 会让 Z-Image-Turbo 把胶衣画成：
- 装甲板（hard armor, metal plating, bulky armor, shoulder plates）
- 拼接战斗服（stitching, seams, zippers, panels）
- 皮衣（leather）

这三点恰好是负向提示词里必须重点排除的。**胶衣的一切质感来自"无缝 + 镜面黑 + 流体贴合"，不来自任何结构装饰。**

## 双节点规范（Collar Nodes）★ 全身上下唯一的装饰

**英文节点句（必须整体包含）**

```text
exactly two tiny embedded circular blue glowing energy decorations, symmetric left and right, fixed on the very top edge of the high collar, directly under the jawline, extremely close to the chin and neck, small subtle embedded nodes, deep teal-blue with a faint cyan core, restrained low brightness, soft tiny halo, blue glow barely spreading onto the black collar, no other energy nodes anywhere on the body
```

**中文节点句**

```text
高领顶端边缘恰好两枚微小内嵌的圆形蓝色发光能量装饰，左右对称，正好位于下颌线正下方、紧贴下巴与脖颈，尺寸极小，是低调内嵌式节点，深青蓝色带一点淡青色核心，亮度克制，有极小的柔和光晕，蓝光仅微微晕染到黑色衣领上，身体其他任何位置都没有发光节点
```

**位置要点**：在领口**最顶端边缘**、下颌线正下方、紧贴下巴与脖颈——不是胸前、不是肩上、不是腰上、不是手臂上。
**数量要点**：恰好两枚、左右对称。多一枚、大一号、亮一度都算失败。

## 黑色分级（Black Quality）★ 黑度保真是质感的底线

**可用（保持镜面深黑）**：deepest true black, pure jet-black, deep black, intense black, mirror black

**禁用（会出成哑光/脏黑）**：gray black, charcoal black, muted black, faded black, dull black, matte black, flat black, brownish black, desaturated black, low shine, satin finish, semi-gloss

原则：黑必须"黑到发亮"，是镜面反光的黑，不是吸光的哑黑。

## 材质渲染词（胶衣质感三件套，至少取二）

| 类别 | 英文词 |
|---|---|
| 镜面光泽 | intense mirror-like glossy black finish, wet-black mirror coating |
| 高反射 | high-reflection black surface, soft mist light reflections |
| 流体贴合 | ultra-thin fluid rubber film, liquid black silk texture, symbiote-like second skin, flowing as a single continuous layer, clinging tightly, perfectly conforming to body curves |

## 光线技巧（胶衣必须的光线设计）

- **暖雾光（默认，浴室 vlog）**：warm misty soft bathroom ambient lighting —— 雾感让黑胶衣表面浮起柔和反光，不油不脏。
- **霓虹反光**：neon light reflections on the latex surface —— 赛博感变体，胶衣映出环境色块。
- **轮廓光**：dramatic rim light —— 勾出全身曲线，强化第二层皮肤贴合感。
- **镜头质感**：realistic live-action photograph, cinematic lighting, shallow depth of field。
- **避免**：单独使用纯 diffuse overcast 漫射光（会吃掉镜面反光，胶衣变哑光黑布）。

## 常见混淆与规避

| 错误 | 规避手段 |
|---|---|
| 画成皮衣（leather） | 负向固定加 leather texture |
| 画成哑光黑布（matte fabric） | 负向固定加 matte fabric + 正向强调 mirror-like glossy |
| 画成装甲/肩甲 | 负向加 hard armor, metal plating, bulky armor, shoulder plates |
| 画成拼接战斗服 | 正向锚点已含 no seams/zippers/panels，负向再加 stitching, seams, zippers |
| 节点画多/画错位 | 正向节点句整体保留，负向加节点全组（见 negative-prompt-library.md） |
| 黑度发灰发暗 | 正向只用镜面深黑词，负向加 black quality 全组 |

## 变体许可

锚点句之后可以追加（不破坏无缝感的前提下）：
- 材质微调：extra glossy under warm light, faint reflections of the room on the latex
- 环境光映照：reflecting the soft bathroom light, mirroring the neon glow of the street
- 结构细节**禁止**追加：任何 panel / line / strap / buckle / zipper / tech pattern

## 补充参考

造型基底来自《杀戮都市》GANTZ 电影版（2011/2013）与《GANTZ:O》（2016）的角色战衣：黑色全身紧身胶衣 + 高领 + 领口科技灯点。本 Skill 按用户实测优化为"无缝液态膜 + 双节点"。

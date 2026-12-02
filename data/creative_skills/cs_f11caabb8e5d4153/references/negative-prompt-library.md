# 分层负向词库（Default Negative Prompt Library）

负向提示词的优先级与正向同等。**默认负向 = 以下全部组按顺序拼接**，再按本次属性追加针对性排除。

## 组装规则

1. 默认输出时，把 7 个分组按顺序拼接为一个逗号分隔的长串。
2. 若本次提示词有特殊属性（换场景、换发型、换姿势等），按文末"追加规则"补充对应排除词。
3. 拼接后整体放进负向提示词段落，直接可粘贴。

## 组 1：镜头与画面（Camera & Format）

```text
tripod shot, third person shot, studio portrait, perfectly level frame, extreme wide angle, fisheye distortion, stretched face
```

作用：锁死"手机前置自拍、微微倾斜、生活记录"的镜头语言，防止出成三脚架摆拍、棚拍证件照、广角畸变。

## 组 2：人体与画质（Anatomy & Quality）

```text
deformed hands, extra fingers, missing fingers, ugly, over-smooth plastic skin, distorted limbs, deformed body proportion, bad anatomy
```

作用：防手部崩坏、塑料假人肤质、肢体变形。

## 组 3：胶衣材质防混淆（Suit Material）

```text
hard armor, metal plating, bulky armor, shoulder plates, stitching, seams, zippers, buttons, buckles, straps, panels, baggy clothes, loose fit, wrinkled fabric, leather texture, matte fabric
```

作用：防胶衣画成装甲、拼接战斗服、皮衣、哑光布、宽松衣物。这是胶衣质感的核心防线。

## 组 4：发光节点防错位（Energy Nodes）

```text
bright neon blue nodes, fake led lights, saturated blue nodes, energy nodes on chest, energy nodes on shoulder, energy nodes on arm, energy nodes on waist, energy nodes on hand, more than two glowing nodes, glowing nodes placed low on collar, large glowing nodes, big circular lights, oversized energy points, nodes on upper chest, nodes below collar, nodes far from jawline, nodes far from chin, nodes far from neck, wide blue discs, prominent blue lights
```

作用：全身上下只能有领口顶端两枚微小节点——多一枚、错一位、大一号、亮一度全部排除。

## 组 5：黑色品质（Black Quality）

```text
gray black, charcoal black, muted black, faded black, dull black, matte black, flat black, brownish black, desaturated black, low shine, satin finish, semi-gloss
```

作用：黑必须黑到发亮，禁止发灰、发暗、哑光、丝绒哑光等降级黑。

## 组 6：头发光效（Hair Glow）

```text
hair glowing by itself, luminous hair strands emitting light, neon glowing hair
```

作用：发尾只能"折射光产生自然光泽"，绝不能"自身发光"。

## 组 7：风格与内容（Style & Content）

```text
text, watermark, anime, illustration, cartoon, 3d render, cgi, heavy vulgar makeup, exaggerated sexy expression, porn, nsfw
```

作用：锁死写实照片风；防文字水印；防二次元/插画/3D 渲染；防浓妆艳抹、夸张性化表情与露骨内容。

## 完整默认负向（直接复制使用）

```text
tripod shot, third person shot, studio portrait, perfectly level frame, extreme wide angle, fisheye distortion, stretched face, deformed hands, extra fingers, missing fingers, ugly, over-smooth plastic skin, distorted limbs, deformed body proportion, bad anatomy, hard armor, metal plating, bulky armor, shoulder plates, stitching, seams, zippers, buttons, buckles, straps, panels, baggy clothes, loose fit, wrinkled fabric, leather texture, matte fabric, bright neon blue nodes, fake led lights, saturated blue nodes, energy nodes on chest, energy nodes on shoulder, energy nodes on arm, energy nodes on waist, energy nodes on hand, more than two glowing nodes, glowing nodes placed low on collar, large glowing nodes, big circular lights, oversized energy points, nodes on upper chest, nodes below collar, nodes far from jawline, nodes far from chin, nodes far from neck, wide blue discs, prominent blue lights, gray black, charcoal black, muted black, faded black, dull black, matte black, flat black, brownish black, desaturated black, low shine, satin finish, semi-gloss, hair glowing by itself, luminous hair strands emitting light, neon glowing hair, text, watermark, anime, illustration, cartoon, 3d render, cgi, heavy vulgar makeup, exaggerated sexy expression, porn, nsfw
```

## 按属性追加规则

| 变更 | 追加排除词 |
|---|---|
| 换发色（如银白/红发） | hair glowing by itself, neon glowing hair（保留组 6，必要时追加 wrong hair color） |
| 换发型（如高马尾/短发） | hair accessories mismatch, wrong hair accessory |
| 换场景（如卧室/街道） | stage-like backdrop, studio backdrop, artificial set（如需保持生活感） |
| 换姿势（如坐姿/蹲姿） | stiff pose, unnatural pose, mannequin pose |
| 换风格（如概念艺术，用户明确要求时） | 保留组 1 的 studio portrait / tripod shot 等防摆拍词，删去风格矛盾项后其余照常 |
| 用户要"更赛博"变体 | 仅正向加 neon light reflections，负向保留全部节点组（防节点失控） |
| 任何情况 | 组 3 材质组、组 4 节点组、组 5 黑色品质组**永不删除** |

## 使用注意

- 负向词长度与正向接近是正常的，这是该题材出图质量的关键。
- 不要在负向词里写正向想要的词（如 glossy、wet-look）。
- 若模型把胶衣画成皮衣（leather），优先检查：正向锚点是否被改、负向是否漏了 leather texture / matte fabric。

---
name: zimage-turbo-megastructure
description: 为 Z-Image-Turbo（通义开源 6B 文生图模型）编写"巨构 / 巨型题材"生图提示词——用「尺度锚点法」把建筑、怪兽、自然奇观、巨型机械等宏大主体转写成带尺寸标尺的结构化提示词，让画面稳定呈现压倒性体量感与渺小对比。当用户要生成巨城、天空之城、太空电梯、通天塔、泰坦、哥斯拉、克苏鲁、机械神、世界树、超级风暴、巨浪、行星裂谷、星际战舰等"一眼望不到头、压迫感、渺小感"题材时使用。输出英文主提示词（中文原生支持）+ 中文对照 + 负向提示词。
---

# Z-Image-Turbo 巨构题材提示词 Skill

## 这个 Skill 解决什么

"巨构"题材最大的坑：主体词写得再响，模型也常把它画成一栋普通大楼、一只普通蜥蜴。问题不在形容词不够大，而是**画面里没有可判读的尺寸参照**，模型无法建立尺度关系。

本 Skill 的核心方法叫 **「尺度锚点法」**：在每个巨构提示词里强制植入一个"日常熟悉物"作为尺寸标尺（人、车、小镇、云层……），让巨构的相对大小被模型"算"出来，体量感自然成立。Z-Image-Turbo 是通义开源 6B 模型，8 步蒸馏、S3-DiT 架构、原生中英双语，对光线描述响应极敏感，且能直接生成清晰汉字。

## 何时用它

- 用户要 Z-Image-Turbo 出"巨构 / 宏大 / 震撼 / 渺小感 / 压迫感"题材
- 题材落在：
  - 建筑：巨城 / 天空之城 / 太空电梯 / 通天塔 / 巨坝 / 环形世界 / 巨墙 / 遗迹
  - 怪物：泰坦 / 哥斯拉级 / 克苏鲁 / 机械巨神 / 深渊巨兽 / 巨蛇 / 飞天巨兽
  - 自然：世界树 / 超级风暴 / 巨浪 / 行星裂谷 / 超级火山 / 巨冰川 / 巨兽植物
  - 巨物：星际战舰 / 巨型机甲 / 巨飞艇 / 沙海巨舰
- 用户说"要大、要震撼、要一眼望不到头"

## 尺度锚点法（四问结构）

组装前先回答四个问题，每个提示词必须覆盖后三项：

1. **是什么** —— 主体 + 1~2 个材质 / 形态细节（别超 50 词，8 步模型吃不下散文）
2. **有多大** —— 用一个"尺度锚点"定标：tiny human、ant-sized car、small town at its foot、clouds at its waist
3. **从哪看** —— 仰视 / 低机位 + 镜头 / 透视放大体量：low-angle looking up、extreme wide、forced perspective
4. **什么光** —— 光线是 Z-Image-Turbo 响应最敏感的变量，必写：golden hour、rim light、god rays、neon glow、moonlight

## 提示词三明治写法

```
[氛围钩子] + [主体 + 尺度锚点] + [风格 + 光线 + 机位] + [质量尾]
```

- 氛围钩子（可选）：oppressive silence、apocalyptic grandeur、serene majesty
- 主体 + 锚点（必）：a titanic kaiju, mountain-sized, dwarfing the coastal city below, tiny helicopters circling its head
- 风格 + 光 + 机位（必）：cyberpunk, golden-hour rim light with god rays, low-angle wide shot
- 质量尾（必）：ultra-detailed, 8k, masterpiece, sharp focus

## 输出格式

**英文提示词（推荐）**

```text
[纯英文]
```

**中文对照**

```text
[等价中文]
```

**负向提示词**

```text
low quality, jpeg artifacts, blurry, watermark, bad anatomy, deformed, distorted perspective
```

信息不足时：光线 / 机位用合理默认并标出可调项；题材 / 尺度 / 风格这类会改变成品方向的歧义，先确认一次。

## 巨构四铁律（每条提示词都遵守）

1. **必有锚点**：没有 tiny human / small town 这类标尺，巨构不成立。
2. **必仰视**：low-angle + extreme wide 是体量感的发动机。
3. **必写光**：先定光再定主体，光比主体更能改气质。
4. **短而准**：8 步蒸馏，关键词 + 短句，拒绝长篇散文。

## 参考资源

- `references/scale-vocabulary.md` —— 尺度锚点词库（形容词 / 锚点物 / 透视 / 大气 / 分级）
- `references/category-libraries.md` —— 建筑 / 怪物 / 自然 / 巨物 四类主体词 + 风格 + 光线
- `references/prompt-formula.md` —— 三明治写法逐模块拆解
- `references/examples.md` —— 输入 → 输出完整示例（6 类不同场景）
- `references/quick-presets.md` —— 即贴即用预设提示词（12 组，直接复制出图）

# 三明治写法拆解

Z-Image-Turbo 官方基础公式：

```text
(主体) + (风格) + (环境) + (构图) + (文字)
```

巨构题材在中间硬塞两层最关键的东西——「尺度锚点」和「光线」，扩展为四段三明治：

```text
[氛围钩子] + [主体 + 尺度锚点] + [风格 + 光线 + 机位] + [质量尾]
```

## 模块 A：氛围钩子（可选）

一句话定调，放在最前引导整体气质：

- oppressive grandeur, apocalyptic silence, serene majesty, awe-inspiring vastness, lonely majesty

例：`A scene of oppressive grandeur — a colossal ...`

## 模块 B：主体 + 尺度锚点（必，灵魂）

- **主体**：可命名、可想象。`a colossal floating city` / `a titanic kaiju` / `a gargantuan world tree`
- **锚点**：紧跟一个日常物定标。`tiny human figures at its base`、`a small town at its foot`、`clouds at its waist`
- 1~2 个形态细节即可，不超 50 词——8 步蒸馏模型吃不下冗长描述。

## 模块 C：风格 + 光线 + 机位（必）

- **风格**：cyberpunk / concept art / ink wash / UE5 render
- **光线（最敏感）**：golden-hour rim light, volumetric god rays, neon glow, moonlight through fog
- **机位**：low-angle looking up, extreme wide, forced perspective, ultra-wide 14mm

## 模块 D：质量尾（必）

`ultra-detailed, 8k, masterpiece, sharp focus, high dynamic range`

避免与负向提示词重复堆砌。

## Z-Image-Turbo 专属提示

1. **英文优先**：官方建议英文更精准；中文原生支持，可中英任选或对照。
2. **光线最敏感**：迭代时先调光线词，比改主体更快见效。
3. **8 步蒸馏**：精准关键词 + 短句，勿长篇散文。
4. **汉字嵌入**：少数能直接生成清晰汉字的开源模型，需要画面文字时用引号包裹，如 `with the Chinese characters "云顶天城" glowing on the gate`。
5. **负向提示词**：`low quality, jpeg artifacts, blurry, watermark, bad anatomy, deformed, distorted perspective` 可稳定画面纯净度。

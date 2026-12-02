# 官方前端基线快照 · 使用说明

> 目的：官方 updream 画布前端若后续**改动或新增功能**，能快速对比并提取差异。
> 建立日期：2026-09-23（基线 V1 = 官方当前版本，文件名即官方哈希指纹）

## 目录结构

```
official_canvas/snapshot/
├── official_v1/               # V1 基线文件（官方原包，未本地化）
│   ├── index.html             # 官方动态壳（登录/挑战后加载 SPA，非完整页面）
│   ├── assets/*               # 官方全部 js/css/wasm/图片（38+1 个，哈希文件名）
│   └── seed/*                 # 官方 SDK 原包（kv-sdk / reporter-pb / sc-sdk / b-mirror）
├── official_v1_manifest.json  # V1 基线清单（rel + sha256 + size + 抓取时间）
├── local_manifest.json        # 本地 official_canvas/ 当前状态清单（可随时重建）
├── compare_manifest.py        # 对比工具（正式版，等价 .tmp/snap_diff.py）
└── README.md                  # 本说明
```

## 用法

```powershell
# ① 官方前端更新后，把新版官方资源抓到一个目录（如 .tmp\official_new\）
#    （抓法：浏览器会话 performance 资源清单 + s1.hdslb.com 下载，参考历史抓取脚本）

# ② 对比新版 vs V1 基线 → 输出 新增/删除/变更 清单
python official_canvas\snapshot\compare_manifest.py compare .tmp\official_new

# ③ 看某个文件的内容差异摘要（前几处替换块）
python official_canvas\snapshot\compare_manifest.py diff <基线文件> <新版文件>

# ④ 核对本地是否只差 URL 本地化（确认没有夹带意外改动）
python official_canvas\snapshot\compare_manifest.py localdiff

# ⑤ 重建本地清单（本地文件变更后）
python official_canvas\snapshot\compare_manifest.py local
```

## 判定标准

| 对比项 | 期望结果 |
|---|---|
| 基线 vs 新版官方 | 新增/删除/变更 = 官方本轮改动（提取搬运对象） |
| 基线 vs 本地 | 新增 = 本地 stub/api 真值/README；变更 = 仅 URL 本地化文件；删除 = 0 |
| 相同文件 | 纯静态（icon/logo/wasm/mp3/svg 等） |

## 注意

- **文件名为版本指纹**：官方构建产物带哈希名（如 `index-oglmR9lj.js`），改名即改版。
- **index.html 是动态壳**：官方线上返回反爬壳，真实 SPA 页需从登录浏览器会话抓取；对比时以 assets/seed 文件为准。
- 基线 V1 抓取时间：2026-09-23，共 43 文件 13.81 MB。

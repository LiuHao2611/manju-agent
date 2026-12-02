# 万能短剧 AI 创作平台 · 一键迁移部署包

本压缩包可在**任意 Windows 10/11 电脑**上直接运行，无需本机（D 盘 / C 盘特定用户）环境。
所有路径都从压缩包所在目录自动推导，不依赖任何写死盘符或用户名。

---

## 一、目录结构（解压后）

```
 manju_agent_bundle/            ← 你解压出来的根目录（可放到任意位置）
 ├─ manju_agent/                ← 应用本体（源码 + 已构建前端 frontend/dist）
 ├─ manju_service.bat           ← 双击启动（推荐）
 ├─ manju_service.ps1           ← 启动器脚本（被 bat 调用）
 └─ README.md                   ← 本说明
```

> 本包**不**包含 Python 虚拟环境（`.venv`）与 `node_modules`，因为它们都写死了本机路径、
> 无法跨机器复制。首次启动时会**自动**在目标机创建 `.venv` 并安装依赖。

---

## 二、前置要求（仅首次需要）

1. **Windows 10 / 11**（x64）。
2. **Python 3.11+**，且已加入 `PATH`（命令行输入 `python --version` 可见版本）。
   下载：https://www.python.org/downloads/  （安装时勾选 “Add to PATH”）
3. **联网**（仅首次自动安装后端依赖时需要；之后离线也能跑）。
4. 可选：
   - **ComfyUI**（出图 / 视频生成）：独立部署在 `ComfyUI-aki-v3.2/ComfyUI`（与 `manju_agent` 同级），
     或用环境变量 `MANJU_COMFY_ROOT` 指向你的 ComfyUI 目录。缺省仅告警，不阻断启动。
   - **Ollama**（剧本/分镜 LLM）：`ollama serve` 起在 11434。缺省仅告警，不阻断启动。

---

## 三、启动（两步）

1. 把整个 `manju_agent_bundle` 文件夹放到目标机任意位置（如 `E:\apps\` 或 `D:\`）。
2. **双击 `manju_service.bat`** → 选 `1) Quick Start`。

首次运行会看到：
```
[manju] no project venv found; auto-creating one (first run only)...
[manju] creating venv with: python
[manju] installing dependencies from ...\requirements.txt (needs internet, one-time)...
[manju] venv ready.
[manju] backend healthy (7788 /api/v1/health=active)
[manju] frontend healthy (8099 HTTP 200)
[manju] START OK
```
- 后端：http://127.0.0.1:7788
- 前端：http://127.0.0.1:8099  ← **用浏览器打开这个**

之后重启电脑只需再双击 `manju_service.bat` → `1`，几秒即可（venv 已存在，跳过安装）。

---

## 四、其他常用操作

`manju_service.bat` 交互菜单：
- `1` 启动  `2` 停止  `3` 重启  `4` 状态（含 ComfyUI 权重预检）  `Q` 退出

非交互（任务计划 / 命令行）：
```bat
manju_service.bat start
manju_service.bat stop
manju_service.bat restart
manju_service.bat status
```

指定自定义 Python（若 `python` 不在 PATH）：
```bat
set MANJU_PYTHON=C:\path\to\python.exe
manju_service.bat start
```

---

## 五、故障排查

| 现象 | 原因 / 处理 |
|---|---|
| `ERROR: no Python interpreter found` | 没装 Python 或未加入 PATH；装 3.11+ 后重跑。 |
| `pip install failed` | 首次安装依赖需联网；检查代理 / 网络后重跑（会自动重试建 venv）。 |
| `frontend build missing` | 理论上不会（包已带 `frontend/dist`）；若被误删，需在**有 Node.js + Git Bash** 的机器执行 `bash scripts/build_frontend.sh` 重新构建。 |
| ComfyUI / Ollama 显示 DOWN | 可选组件未装或未启动，**不影响前后端基本运行**；装好并启动后即可出图/生成剧本。 |
| 端口被占用（7788 / 8099） | 先 `manju_service.bat stop`，或改 `manju_service.ps1` 顶部 `$BackendPort` / `$FrontendPort`。 |

---

## 六、关于可移植性（给运维/开发者）

- `manju_service.ps1` 中所有路径均由 `$PSScriptRoot`（脚本自身目录）推导，
  `ProjectRoot = <脚本目录>/manju_agent`，`LogDir = <脚本目录>/logs`，无 `C:/Users/...` 或 `D:/AI` 硬编码。
- 后端 `main.py` 使用 `uvicorn` 的 `ws="wsproto"`（悬浮球实时通道的硬依赖），
  `requirements.txt` 中已显式钉入 `wsproto>=12.0`，随 venv 自动安装。
- 数据库默认使用 `<manju_agent>/data/manju_app.db`（跨机器可移植，随应用目录走），
  可用 `MANJU_DB_PATH` 环境变量覆盖；历史旧库 `server/_work_snapshot.db` 的独有数据
  已通过 `scripts/db_merge_migrate.py` 合并进新库（详见 `AGENTS.md` F22）。
- 本包**不含**任何模型权重（ComfyUI 的 SD 底模 / IP-Adapter / CLIP-Vision 等），
  需自行在目标机 ComfyUI 中放置，否则出图会在悬浮球给出诚实报错。

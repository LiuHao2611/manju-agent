// 一键全量 Python 测试（验证路由唯一入口 · 2026-08-20 新增）
//
// 背景：项目存在两套 pytest 套件，各自依赖不同的工作目录（cwd）：
//   ① tests/unit       —— 必须在仓库根目录运行（pytest.ini testpaths 指向它）
//   ② server/tests     —— 必须在 server/ 目录运行（conftest 注入 server 为 sys.path，
//                          且部分用例依赖 server 为 cwd 的相对路径/DB 状态）
// 两套件不能合并到同一 pytest 会话（跨 cwd 状态依赖会造成级联失败），
// 因此本脚本按正确 cwd 分别运行并汇总退出码。
//
// 用法：
//   node scripts/run_py_tests.mjs          # 跑全部两套件
//   node scripts/run_py_tests.mjs unit     # 仅 tests/unit
//   node scripts/run_py_tests.mjs server   # 仅 server/tests
//   npm run test:py                        # package.json 入口（等价于跑全部）
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const SERVER = path.join(ROOT, "server");
const PY = path.join(SERVER, ".venv", "Scripts", "python.exe");

if (!existsSync(PY)) {
  console.error("[run_py_tests] 未找到后端虚拟环境:", PY);
  console.error("[run_py_tests] 请先创建 server/.venv 并安装依赖。");
  process.exit(2);
}

const SUITES = {
  unit: { label: "tests/unit（根目录 cwd）", cwd: ROOT, target: "tests/unit" },
  server: { label: "server/tests（server cwd）", cwd: SERVER, target: "tests/" },
};

const which = (process.argv[2] || "").toLowerCase();
const names = which === "" ? ["unit", "server"] : [which];
for (const n of names) {
  if (!SUITES[n]) {
    console.error(`[run_py_tests] 未知套件 "${process.argv[2]}"，可选：unit | server`);
    process.exit(2);
  }
}

let failed = false;
for (const n of names) {
  const s = SUITES[n];
  console.log(`\n===== [${n}] ${s.label} =====`);
  const r = spawnSync(PY, ["-m", "pytest", s.target, "-q"], {
    cwd: s.cwd,
    stdio: "inherit",
    env: { ...process.env, PYTHONIOENCODING: "utf-8" },
  });
  if (r.status !== 0) failed = true;
  console.log(`===== [${n}] ${r.status === 0 ? "PASS" : "FAIL"} =====`);
}

process.exit(failed ? 1 : 0);

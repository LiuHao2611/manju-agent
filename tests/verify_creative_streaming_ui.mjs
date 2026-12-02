// Playwright 冒烟：创作工作台·模型下拉「⭐ 最近使用」组 + 流式传输开关。
// 验证（F2 + F4 前端冒烟，无需真实 LLM key）：
//   1. 预设 localStorage.wn_creative_recent_models 后进入 /creative，下拉含「⭐ 最近使用」分组与最近模型选项。
//   2. 「创作设置」区存在「流式传输」开关 + 文字「边生成边显示 / 生成完再显示」。
//   3. 思考流容器 .think-list 存在（结构骨架）。
//   4. 切到浅色主题再截图，验证 theme 适配不破样式。
// 【不验证】真实 LLM 流式（需在线 key + 真实 SSE 推送），由
//   server/tests/test_creative_stream.py（mock SSE）保证后端解析与 record_update 推送。
// 机器判定：断言 + 退出码 0 = STREAM_UI_OK。

import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "_verify_out");
fs.mkdirSync(OUT, { recursive: true });

const BASE = process.env.MANJU_BASE || "http://127.0.0.1:8099";
const RECENT = ["deepseek-r1-250120", "doubao-pro-32k"];

function seedScript(models) {
  return `(() => {
    try {
      localStorage.setItem('wn_creative_recent_models', ${JSON.stringify(JSON.stringify(models))});
      localStorage.setItem('wn_creative_chat_model', ${JSON.stringify(models[0])});
    } catch (e) {}
  })()`;
}

const assert = (cond, msg) => { if (!cond) throw new Error("ASSERT_FAIL: " + msg); };

async function main() {
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
  await ctx.addInitScript({ content: seedScript(RECENT) });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => console.error("[pageerror]", e.message));

  await page.goto(BASE + "/creative", { waitUntil: "networkidle", timeout: 20000 });
  await page.waitForSelector(".workbench, .creative, .el-tabs", { timeout: 10000 });
  await page.waitForTimeout(600);
  await page.screenshot({ path: path.join(OUT, "workbench_initial.png"), fullPage: true });

  // 1) 「流式传输」开关（.wb-setup 已移除，开关迁入「⚙️ 创作设置」弹窗 .creative-setup-dialog）
  await page.locator('.chat-toolbar button:has-text("创作设置")').first().click();
  const setup = page.locator(".creative-setup-dialog");
  await setup.waitFor({ state: "visible", timeout: 10000 });
  assert(await setup.count() >= 1, "creative-setup-dialog 容器缺失");
  const switchText = page.locator(".creative-setup-dialog .su-switch-text").first();
  assert(await switchText.count() >= 1, "流式传输开关缺失");
  const switchLabel = (await switchText.innerText()) || "";
  assert(switchLabel.includes("边生成边显示") || switchLabel.includes("生成完再显示"),
    "流式传输开关文字异常：" + switchLabel);

  // 关闭创作设置弹窗（.wb-mask 遮罩会拦截后续对顶部 .su-model 下拉的点击）
  await page.locator('.wb-mask').click({ position: { x: 5, y: 5 } });
  await page.waitForTimeout(200);

  // 2) 模型下拉存在「⭐ 最近使用」组
  const modelSelect = page.locator(".su-model");
  assert(await modelSelect.count() >= 1, "模型下拉 .su-model 缺失");
  await modelSelect.click();
  await page.waitForTimeout(400);
  // el-select 面板挂 body，类 .creative-model-popper 或 .el-select-dropdown
  let popper = page.locator(".creative-model-popper").first();
  if (await popper.count() === 0) popper = page.locator(".el-select-dropdown").first();
  const popText = ((await popper.count()) ? await popper.innerText() : "") || "";
  assert(popText.includes("最近使用"), "下拉缺少「⭐ 最近使用」分组: " + popText);
  for (const m of RECENT) {
    assert(popText.includes(m), "最近模型 " + m + " 未出现在下拉");
  }
  await page.screenshot({ path: path.join(OUT, "workbench_dropdown.png"), fullPage: true });

  // 3) 思考流容器存在
  const thinkList = page.locator(".think-list");
  assert(await thinkList.count() >= 1, "思考流容器 .think-list 缺失");

  // 4) 切到浅色主题再截图
  await page.evaluate(() => {
    document.documentElement.classList.remove("dark");
    document.documentElement.classList.add("light");
  });
  await page.waitForTimeout(300);
  await page.screenshot({ path: path.join(OUT, "workbench_light.png"), fullPage: true });

  await browser.close();
  console.log("STREAM_UI_OK");
}

main().then(
  () => process.exit(0),
  (e) => { console.error("STREAM_UI_FAIL:", e?.message || e); process.exit(1); },
);

// e2e/walkthrough.mjs —— 以真人视角把 01→06 走一遍，每步截图
// 与 blackbox.mjs 的区别：不做逐项断言覆盖，只走用户会走的那条路，证明「整条链路能用」。
import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";

const BASE = "http://127.0.0.1:8099";
const PID = process.env.PID || "3c3fe994-6b17-434f-b7e2-1a49000ad123";
const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
const dir = path.resolve("e2e/shots", `walk-${stamp}`);
fs.mkdirSync(dir, { recursive: true });

const steps = [];
let n = 0;
const log = (label, detail = "") => {
  steps.push({ step: steps.length + 1, label, detail });
  console.log(`${String(steps.length).padStart(2, "0")}. ${label}${detail ? " — " + detail : ""}`);
};

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const errs = [];
page.on("pageerror", (e) => errs.push(String(e).slice(0, 160)));
page.on("console", (m) => {
  if (m.type() === "error" && !/Failed to load resource/.test(m.text())) errs.push(m.text().slice(0, 160));
});
page.on("dialog", (d) => d.accept());

const shot = async (name) => {
  n += 1;
  await page.screenshot({ path: path.join(dir, `${String(n).padStart(2, "0")}-${name}.png`) });
};

// ---------- 0. 入口
await page.goto(`${BASE}/v2`, { waitUntil: "domcontentloaded" });
await page.waitForSelector(".v2p__card", { timeout: 25000 });
await page.waitForTimeout(1200);
await page.locator(".v2p__search").fill("验收");
await page.waitForTimeout(800);
const cards = await page.locator(".v2p__card").count();
log("打开项目列表并搜索「验收」", `${cards} 张卡`);
await shot("v2-list");

// 从卡片点「写剧本」进 01（走真实入口，不直接输 URL）
await page.locator(".v2p__acts a", { hasText: "写剧本" }).first().click();
await page.waitForSelector(".u2-paper", { timeout: 25000 });
await page.waitForTimeout(1500);
const s1 = await page.evaluate(() => ({
  title: document.querySelector(".scp__title")?.textContent?.trim(),
  scenes: document.querySelectorAll(".scp__scene").length,
  lines: document.querySelectorAll(".u2-line__say").length,
  chars: document.querySelectorAll(".sct__char").length,
}));
log("01 剧本：从入口进入", `${s1.title} / ${s1.scenes} 场 / ${s1.lines} 句`);
await shot("01-script");

// 写一句新台词（用户最常见动作）
await page.getByRole("button", { name: /加一句台词/ }).first().click();
const box = page.locator("textarea.scp__edit, input.scp__edit").first();
await box.waitFor({ timeout: 8000 });
await box.fill("这半块玉，你从哪来的？");
await box.press("Enter");
await page.waitForTimeout(1500);
const lines2 = await page.locator(".u2-line__say").count();
log("01 剧本：加一句台词", `${s1.lines} → ${lines2} 句`);
await shot("01-line-added");

// ---------- 02 资产
await page.locator(".asw__phase a, .swb__phase a", { hasText: "02 资产" }).first().click().catch(async () => {
  await page.goto(`${BASE}/projects/${PID}/assets-v2`, { waitUntil: "domcontentloaded" });
});
await page.waitForSelector(".asw", { timeout: 25000 });
await page.waitForTimeout(1500);
const a1 = await page.evaluate(() => ({
  cards: document.querySelectorAll(".asw__card").length,
  ratio: document.querySelector(".asw__ratio")?.textContent?.trim(),
  looks: document.querySelectorAll(".asw__look").length,
  consistent: document.querySelector(".asw__fold")?.textContent?.replace(/\s+/g, " ").trim(),
}));
log("02 资产：角色卡", `${a1.cards} 张 / 参考 ${a1.ratio} / ${a1.looks} 套造型`);
await shot("02-assets-role");

// 看场景布局
await page.locator(".asw__row", { hasText: "场景" }).first().click();
// 切类型后会重新拉列表并选中首张卡，等布局编辑器真的出现再读
await page.waitForFunction(() => !!document.querySelector(".sld .spc__grid"), { timeout: 15000 }).catch(() => {});
await page.waitForTimeout(600);
const a2 = await page.evaluate(() => ({
  marks: document.querySelectorAll(".spc__mark").length,
  spots: document.querySelectorAll(".spc__spot").length,
}));
log("02 资产：场景布局", `${a2.marks} 个标记 / ${a2.spots} 个机位`);
await shot("02-assets-scene");

// ---------- 03 分镜
await page.goto(`${BASE}/projects/${PID}/storyboard`, { waitUntil: "domcontentloaded" });
await page.waitForSelector(".sbw", { timeout: 25000 });
// 宫格是异步渲染的，等格子出现（或空态出现）再读
await page.waitForFunction(
  () => document.querySelector(".sbg__cell") || document.querySelector(".sbg__empty") || document.querySelector(".u2-table tbody tr"),
  { timeout: 20000 }).catch(() => {});
await page.waitForTimeout(800);
const b1 = await page.evaluate(() => ({
  cells: document.querySelectorAll(".sbg__cell").length,
  precheck: document.querySelector(".pcb")?.textContent?.replace(/\s+/g, " ").trim().slice(0, 40),
}));
log("03 分镜：宫格视图", `${b1.cells} 镜`);
await shot("03-board-grid");

// 点一镜改景别
await page.locator(".sbg__cell").nth(2).click();
await page.waitForTimeout(700);
await page.locator(".sbi__chips .u2-chip", { hasText: "近景" }).first().click();
await page.waitForFunction(() => (document.querySelectorAll(".sbg__mv")[2]?.textContent || "").includes("近景"),
  { timeout: 12000 }).catch(() => {});
log("03 分镜：改第 3 镜景别为近景");
await shot("03-board-edited");

// 导演台看机位
await page.locator(".u2-seg__btn", { hasText: "导演台" }).first().click();
await page.waitForTimeout(1500);
const b2 = await page.evaluate(() => {
  const cam = document.querySelector(".sbs__cam");
  return { cams: document.querySelectorAll(".sbs__cam").length, title: cam?.title || "", left: cam?.style.left || "" };
});
log("03 分镜：导演台机位", `${b2.cams} 个机位，${b2.title || "无来源标注"}`);
await shot("03-board-stage");

// ---------- 04 生成
await page.goto(`${BASE}/projects/${PID}/generation`, { waitUntil: "domcontentloaded" });
await page.waitForSelector(".gnw", { timeout: 25000 });
await page.waitForTimeout(1500);
const g1 = await page.evaluate(() => ({
  tasks: document.querySelectorAll(".gnw__task").length,
  done: [...document.querySelectorAll(".gnw__stat")].find((e) => e.textContent.includes("已完成"))?.textContent?.trim(),
}));
log("04 生成：队列", `${g1.tasks} 条任务，${g1.done || "无完成记录"}`);
await shot("04-gen-queue");

// 打开确认面板 → 取消（验证红线）
await page.getByRole("button", { name: "从分镜提交" }).first().click();
await page.waitForSelector(".gcm__box", { timeout: 15000 });
await page.waitForTimeout(900);
const g2 = await page.evaluate(() => ({
  sections: document.querySelectorAll(".gcm__sec").length,
  notice: document.querySelector(".gcm__head .u2-tag")?.textContent?.trim(),
}));
await shot("04-gen-confirm");
const beforeCancel = await page.locator(".gnw__task").count();
await page.getByRole("button", { name: "再想想" }).click();
await page.waitForTimeout(1000);
const afterCancel = await page.locator(".gnw__task").count();
log("04 生成：确认面板", `${g2.sections} 区块；「${g2.notice}」；取消后任务数 ${beforeCancel}→${afterCancel}`);

// ---------- 05 声音
await page.goto(`${BASE}/projects/${PID}/audio`, { waitUntil: "domcontentloaded" });
await page.waitForSelector(".aw", { timeout: 25000 });
// 配音列表是异步拉的，等第一行出现（或空态出现）再读
await page.waitForFunction(
  () => document.querySelector(".aw__line") || document.querySelector(".aw__empty"),
  { timeout: 20000 }).catch(() => {});
await page.waitForTimeout(600);
const v1 = await page.evaluate(() => ({
  lines: document.querySelectorAll(".aw__line").length,
  voices: document.querySelectorAll(".aw__vcard").length,
  redline: document.querySelector(".aw__redline")?.textContent?.trim(),
}));
log("05 声音：配音表", `${v1.lines} 句 / 音色库 ${v1.voices} 个`);
await shot("05-audio");

// 点一句看音轨
await page.locator(".aw__line").first().click();
await page.waitForTimeout(800);
const v2 = await page.evaluate(() => ({
  tracks: document.querySelectorAll(".aw__track-row").length,
  adopted: document.querySelectorAll(".aw__track-row.is-adopted").length,
  state: document.querySelector(".aw__insp-hd .u2-status")?.textContent?.trim(),
}));
log("05 声音：单句音轨", `${v2.tracks} 条，采用 ${v2.adopted} 条，状态「${v2.state}」`);
await shot("05-audio-detail");

// ---------- 06 后期
await page.goto(`${BASE}/projects/${PID}/timeline`, { waitUntil: "domcontentloaded" });
await page.waitForSelector(".tlt", { timeout: 30000 });
await page.waitForTimeout(2000);
const t1 = await page.evaluate(() => ({
  tracks: document.querySelectorAll(".tlt__track").length,
  v1: document.querySelectorAll(".tlt__clip.is-v").length,
  checks: document.querySelectorAll(".exp__ci").length,
}));
log("06 后期：时间线", `${t1.tracks} 轨 / V1 ${t1.v1} 段 / 导前检查 ${t1.checks} 项`);
await shot("06-timeline");

// 切剪映精剪 → 导出
await page.locator(".exp__chips .u2-chip", { hasText: "剪映精剪" }).click();
await page.waitForTimeout(600);
const canExport = await page.evaluate(() => !document.querySelector(".exp__foot .u2-btn")?.disabled);
log("06 后期：切「剪映精剪」目的", canExport ? "可导出" : "被拦");
await shot("06-export-ready");

if (canExport) {
  await page.locator(".exp__foot .u2-btn").click();
  await page.waitForSelector(".exp__job", { timeout: 15000 });
  await page.waitForFunction(() => {
    const el = document.querySelector(".exp__ok");
    return el && el.textContent.includes("产物");
  }, { timeout: 120000 }).catch(() => {});
  const t2 = await page.evaluate(() => ({
    ok: document.querySelector(".exp__ok")?.textContent?.trim() || "",
    warn: document.querySelector(".exp__warn")?.textContent?.trim() || "",
  }));
  log("06 后期：真实导出", t2.ok.replace(/\s+/g, " ").slice(0, 60));
  log("06 后期：占位标注", t2.warn.slice(0, 40));
  await shot("06-export-done");
}

// ---------- 结论
const out = {
  time: new Date().toISOString(),
  projectId: PID,
  steps,
  consoleErrors: [...new Set(errs)],
  shots: dir,
};
fs.writeFileSync(path.join(dir, "walkthrough.json"), JSON.stringify(out, null, 2), "utf-8");
await browser.close();

console.log("\n控制台错误:", out.consoleErrors.length);
out.consoleErrors.slice(0, 6).forEach((e) => console.log("  " + e));
console.log("截图目录:", dir);
process.exit(out.consoleErrors.length ? 2 : 0);

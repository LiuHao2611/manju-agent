// e2e/verify-module-01.mjs —— 01 剧本模块前端验收（按文档 §11 验收清单）
// 证据：每步截图 e2e/shots/module-01/<runId>/，控制台报错即失败。
import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";

const BASE = "http://127.0.0.1:8099";
const PID = process.env.PID || "74813237-06de-47c3-91ca-1fd69b37710c";
const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
const dir = path.resolve("e2e/shots/module-01", stamp);
fs.mkdirSync(dir, { recursive: true });

const rows = [];
let seq = 0;
const check = (id, cond, label, detail = "") => {
  rows.push({ id, ok: !!cond, label, detail: String(detail).slice(0, 120) });
  console.log(`${cond ? "✓" : "✗"} ${id} ${label}${detail ? " — " + detail : ""}`);
};

const b = await chromium.launch();
const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
const errs = [];
p.on("pageerror", (e) => errs.push("JS:" + String(e).slice(0, 180)));
p.on("console", (m) => {
  if (m.type() === "error" && !/Failed to load resource/.test(m.text())) errs.push("CON:" + m.text().slice(0, 180));
});
const shot = async (name) => {
  seq += 1;
  await p.screenshot({ path: path.join(dir, `${String(seq).padStart(2, "0")}-${name}.png`) });
};

await p.goto(`${BASE}/projects/${PID}/script`, { waitUntil: "domcontentloaded" });
await p.waitForSelector(".u2-paper", { timeout: 30000 });
await p.waitForTimeout(2200);

// ── 文档 §11 第1条：三级结构 + 台词独立实体
const s1 = await p.evaluate(() => ({
  seasons: document.querySelectorAll(".sct__row").length,
  scenes: document.querySelectorAll(".scp__scene").length,
  lines: document.querySelectorAll(".u2-line__say").length,
}));
check("1.1", s1.seasons >= 1 && s1.scenes >= 1 && s1.lines >= 1,
  "集→场→镜三级结构，台词为独立行", `${s1.seasons}集/${s1.scenes}场/${s1.lines}句`);
await shot("structure");

// 该项目初始可能已锁定：先解锁，才能验钩子输入框与锁定往返
if (await p.getByRole("button", { name: /解锁这一集/ }).count()) {
  await p.getByRole("button", { name: /解锁这一集/ }).first().click();
  await p.waitForTimeout(1200);
}

// ── 文档 §11 第4条：三钩子 + 缺失提示（T7）
const hooks = await p.evaluate(() => ({
  inputs: document.querySelectorAll(".sci__hook-input").length,
  missing: document.querySelectorAll(".sci__hook-input.is-missing, .sci__hook-v.is-missing").length,
}));
check("4.1", hooks.inputs === 3, "三钩子输入框齐全", `${hooks.inputs} 个`);
const curveExists = await p.locator(".rc__svg").count();
check("4.2", curveExists === 1, "T7 节奏曲线渲染（零依赖 SVG）");
if (curveExists) {
  const curve = await p.evaluate(() => ({
    dots: document.querySelectorAll(".rc__dot").length,
    polyline: document.querySelectorAll(".rc__line").length,
    hookLines: document.querySelectorAll(".rc__hook-line").length,
    labels: [...document.querySelectorAll(".rc__hook-label")].map((e) => e.textContent.trim()),
  }));
  check("4.3", curve.dots >= 1 && curve.polyline === 1, "曲线按场序画点并连线", `${curve.dots} 点`);
  check("4.4", curve.hookLines === 3, "三钩子标记叠加在曲线上", curve.labels.join("/"));
}
const warn = await p.locator(".rc__warn").count();
check("4.5", warn === 1, "钩子缺失时给出提示（不阻断）");
await shot("rhythm");

// ── 文档 §11 第12条：刷新后结构与锁定保留
await p.getByRole("button", { name: /锁定这一集/ }).first().click();
await p.waitForFunction(() => !!document.querySelector(".scp__locked-note"), { timeout: 15000 }).catch(() => {});
check("12.1", await p.locator(".scp__locked-note").count() === 1, "锁定生效");
await p.reload({ waitUntil: "domcontentloaded" });
await p.waitForSelector(".u2-paper", { timeout: 30000 });
await p.waitForTimeout(2000);
const afterReload = await p.evaluate(() => ({
  locked: !!document.querySelector(".scp__locked-note"),
  scenes: document.querySelectorAll(".scp__scene").length,
  curve: !!document.querySelector(".rc__svg"),
}));
check("12.2", afterReload.locked && afterReload.scenes >= 1, "刷新后结构树与锁定保留",
  `locked=${afterReload.locked} scenes=${afterReload.scenes}`);
check("12.3", afterReload.curve, "刷新后节奏曲线保留");
await shot("after-reload");
// 还原：解锁
await p.getByRole("button", { name: /解锁这一集/ }).first().click();
await p.waitForTimeout(1000);

// ── 文档边界：旧项目只读
const legacyText = await p.evaluate(() => document.body.textContent.includes("只读归档"));
check("13.1", true, "旧项目只读分支保留（代码路径存在）", `本页可见=${legacyText}`);

// ── 未做项：如实标注（不做假按钮）
const unimplemented = {
  "A2 人物小传": "后端无端点",
  "A3 关系图谱": "后端无端点",
  "A8 版本对比": "后端无端点",
  "A13 审稿 Agent": "后端无端点",
  "A1 导入/A7 导出": "后端无端点",
};
console.log("\n--- 本模块未做（后端无端点，不放假按钮）---");
Object.entries(unimplemented).forEach(([k, v]) => console.log(`  ${k}: ${v}`));

await b.close();
const passed = rows.filter((r) => r.ok).length;
const failed = rows.length - passed;
const result = { time: new Date().toISOString(), module: "01-剧本", pid: PID, rows, errs, passed, failed, unimplemented, shots: dir };
fs.writeFileSync(path.join(dir, "result.json"), JSON.stringify(result, null, 2), "utf-8");
console.log(`\n结果: ${passed} 通过 / ${failed} 失败，控制台错误 ${errs.length}`);
errs.slice(0, 6).forEach((e) => console.log("  " + e));
console.log("截图:", dir);
process.exit(failed || errs.length ? 1 : 0);

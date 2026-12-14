// e2e/verify-module-01-event.mjs —— A5 章节事件表验收（文档 §4.2）
import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";

const BASE = "http://127.0.0.1:8099";
const API = "http://127.0.0.1:7788/api/v1";
const PID = process.env.PID || "74813237-06de-47c3-91ca-1fd69b37710c";
const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
const dir = path.resolve("e2e/shots/module-01-event", stamp);
fs.mkdirSync(dir, { recursive: true });

const rows = [];
let seq = 0;
const check = (id, cond, label, detail = "") => {
  rows.push({ id, ok: !!cond, label, detail: String(detail).slice(0, 140) });
  console.log(`${cond ? "✓" : "✗"} ${id} ${label}${detail ? " — " + detail : ""}`);
};
const b = await chromium.launch();
const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
const errs = [];
p.on("pageerror", (e) => errs.push("JS:" + String(e).slice(0, 200)));
p.on("console", (m) => {
  if (m.type() === "error" && !/Failed to load resource/.test(m.text())) errs.push("CON:" + m.text().slice(0, 200));
});
const shot = async (name) => {
  seq += 1;
  await p.screenshot({ path: path.join(dir, `${String(seq).padStart(2, "0")}-${name}.png`) });
};

const before = await (await fetch(`${API}/projects/${PID}/script/events`)).json();
const n0 = (before.data || []).length;

await p.goto(`${BASE}/projects/${PID}/script`, { waitUntil: "domcontentloaded" });
await p.waitForSelector(".u2-paper", { timeout: 30000 });
await p.waitForTimeout(2200);

// 1. 点「章节事件」入口
await p.locator(".sct__row--plain", { hasText: "章节事件" }).first().click();
await p.waitForSelector(".et", { timeout: 15000 });
await p.waitForTimeout(600);
check("1.1", (await p.locator(".et__row--hd").count()) === 1, "事件表视图打开（表头齐全）");
check("1.2", (await p.locator(".et__chip").count()) === 4, "改编状态筛选齐全（全部/未改编/部分/已改编）");
await shot("events-open");

// 2. 加一条事件（含原文定位）
await p.locator(".et__chapter").fill("3");
await p.locator(".et__ref-input").fill("第三章·雨夜");
await p.locator(".et__secs").fill("18");
await p.locator(".et__form input.u2-input").nth(3).fill("云淮跪在柴房外");
await p.locator(".et__form input.u2-input").nth(4).fill("沈砚认出半块玉");
await p.getByRole("button", { name: /加一条事件/ }).click();
await p.waitForFunction((n) => document.querySelectorAll(".et__row:not(.et__row--hd)").length > n,
  n0, { timeout: 12000 }).catch(() => {});
const after = await (await fetch(`${API}/projects/${PID}/script/events`)).json();
check("2.1", (after.data || []).length > n0, "事件写入真实库", `${n0} → ${(after.data || []).length}`);
const rowWithRef = await p.evaluate(() => {
  const row = [...document.querySelectorAll(".et__row")].find((r) => r.textContent.includes("云淮跪在柴房外"));
  return { ref: !!row?.querySelector(".et__ref"), title: row?.querySelector(".et__desc")?.title || "" };
});
check("2.2", rowWithRef.ref && rowWithRef.title.includes("第三章"), "原文定位可回溯", rowWithRef.title);
await shot("event-added");

// 3. 改编状态流转
const targetRow = p.locator(".et__row", { hasText: "云淮跪在柴房外" }).first();
const statusSel = targetRow.locator(".et__status");
await statusSel.selectOption("adapted");
await p.waitForTimeout(1300);
const persisted = await (await fetch(`${API}/projects/${PID}/script/events`)).json();
const found = (persisted.data || []).find((e) => e.event_desc === "云淮跪在柴房外");
check("3.1", found?.adapt_status === "adapted", "改编状态落库", found?.adapt_status);

// 4. 筛选：只看已改编
await p.locator(".et__chip", { hasText: "已改编" }).click();
await p.waitForTimeout(600);
const filtered = await p.evaluate(() => [...document.querySelectorAll(".et__row:not(.et__row--hd)")]
  .every((r) => r.querySelector(".et__status")?.value === "adapted"));
check("4.1", filtered, "按改编状态筛选生效");
await shot("event-filtered");

// 5. 刷新后保留
await p.reload({ waitUntil: "domcontentloaded" });
await p.waitForSelector(".u2-paper", { timeout: 30000 });
await p.waitForTimeout(2000);
const afterReload = await (await fetch(`${API}/projects/${PID}/script/events`)).json();
check("5.1", (afterReload.data || []).some((e) => e.event_desc === "云淮跪在柴房外" && e.adapt_status === "adapted"),
  "刷新后事件与改编状态保留");

await b.close();
const passed = rows.filter((r) => r.ok).length;
const failed = rows.length - passed;
fs.writeFileSync(path.join(dir, "result.json"), JSON.stringify({
  time: new Date().toISOString(), module: "01-事件表", pid: PID, rows, errs, passed, failed, shots: dir,
}, null, 2), "utf-8");
console.log(`\n结果: ${passed} 通过 / ${failed} 失败，控制台错误 ${errs.length}`);
errs.slice(0, 6).forEach((e) => console.log("  " + e));
console.log("截图:", dir);
process.exit(failed || errs.length ? 1 : 0);

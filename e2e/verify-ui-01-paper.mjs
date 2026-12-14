// e2e/verify-ui-01-paper.mjs —— 01 剧本工作台 UI 重构验收（按 docs/design/ui/README.md §5）
import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";

const BASE = "http://127.0.0.1:8099";
const PID = process.env.PID || "74813237-06de-47c3-91ca-1fd69b37710c";
const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
const dir = path.resolve("e2e/shots/ui-01-paper", stamp);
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

await p.goto(`${BASE}/projects/${PID}/script`, { waitUntil: "domcontentloaded" });
await p.waitForSelector(".u2-paper", { timeout: 30000 });
await p.waitForTimeout(2000);

// UI 文档 §5：唯一亮点=纸面（米白+宋体）
const paper = await p.evaluate(() => {
  const el = document.querySelector(".u2-paper");
  const cs = getComputedStyle(el);
  return { bg: cs.backgroundColor, font: cs.fontFamily };
});
check("1.1", paper.bg === "rgb(244, 237, 224)", "纸面米白底", paper.bg);
check("1.2", /Serif|宋|Song|STSong/i.test(paper.font), "纸面宋体字族", paper.font.slice(0, 40));
await shot("paper");

// 场次标尺（UI 文档 §5）
const ruler = await p.evaluate(() => ({
  exists: !!document.querySelector(".scp__ruler"),
  ticks: document.querySelectorAll(".scp__ruler-tick").length,
  size: (() => { const e = document.querySelector(".scp__ruler-tick"); if (!e) return 0; const r = e.getBoundingClientRect(); return Math.min(r.width, r.height); })(),
}));
check("2.1", ruler.exists && ruler.ticks >= 1, "场次标尺渲染", `${ruler.ticks} 个刻度`);
check("2.2", ruler.size >= 24, "刻度点击目标 ≥24px", `${ruler.size}px`);
await shot("ruler");

// 三钩子：三条全显 + 缺失用琥珀写在正文（不弹窗）
const hooks = await p.evaluate(() => {
  const els = [...document.querySelectorAll(".scp__hook")];
  return {
    n: els.length,
    labels: els.map((e) => e.querySelector(".scp__hook-k")?.textContent?.trim()),
    missing: els.filter((e) => e.classList.contains("is-missing")).length,
    amber: els.filter((e) => e.classList.contains("is-missing"))
      .map((e) => getComputedStyle(e).borderLeftColor),
  };
});
check("3.1", hooks.n === 3, "三钩子全部显示在纸面正文", hooks.labels.join("/"));
check("3.2", hooks.missing === 0 || hooks.amber.every((c) => c.includes("200, 146, 62")),
  "缺失钩子用琥珀色写在正文（不弹窗）", `${hooks.missing} 条缺失`);

// 台词灰注：音色·情绪·语速
const cues = await p.evaluate(() => [...document.querySelectorAll(".u2-line__cue")].map((e) => e.textContent.trim()));
check("4.1", cues.length >= 1 && cues.some((c) => c.includes("s")), "台词行右侧灰注常显", cues.slice(0, 2).join(" | "));
await shot("cues");

// 状态色带：UiStatus 左边缘 3px（UI 文档 §4）
const status = await p.evaluate(() => {
  const el = document.querySelector(".swb__head .u2-status, .u2-status");
  if (!el) return null;
  const cs = getComputedStyle(el, "::before");
  return { w: cs.width, bg: cs.backgroundColor };
});
check("5.1", status && parseFloat(status.w) >= 3, "状态用左边缘 3px 色带", status ? `${status.w} ${status.bg}` : "无");

// 点标尺切到场视图（交互闭环）
if (ruler.ticks >= 1) {
  await p.locator(".scp__ruler-tick").first().click();
  await p.waitForSelector(".se", { timeout: 12000 });
  check("6.1", (await p.locator(".se").count()) === 1, "点标尺跳到对应场");
  await shot("ruler-to-scene");
}

await b.close();
const passed = rows.filter((r) => r.ok).length;
const failed = rows.length - passed;
fs.writeFileSync(path.join(dir, "result.json"), JSON.stringify({
  time: new Date().toISOString(), spec: "docs/design/ui/README.md §4-§6", pid: PID,
  rows, errs, passed, failed, shots: dir,
}, null, 2), "utf-8");
console.log(`\n结果: ${passed} 通过 / ${failed} 失败，控制台错误 ${errs.length}`);
errs.slice(0, 6).forEach((e) => console.log("  " + e));
console.log("截图:", dir);
process.exit(failed || errs.length ? 1 : 0);

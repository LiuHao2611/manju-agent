// e2e/verify-module-01-bio.mjs —— A2 人物小传验收（文档 §11 第5条）
import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";

const BASE = "http://127.0.0.1:8099";
const API = "http://127.0.0.1:7788/api/v1";
const PID = process.env.PID || "74813237-06de-47c3-91ca-1fd69b37710c";
const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
const dir = path.resolve("e2e/shots/module-01-bio", stamp);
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
await p.waitForTimeout(2200);

// 1. 点左树人物 → 切到小传视图
const charRow = p.locator(".sct__row--plain").first();
const hasChar = await charRow.count();
check("1.0", hasChar >= 1, "项目有剧本角色");
if (hasChar) {
  const name = (await charRow.textContent())?.trim();
  await charRow.click();
  await p.waitForSelector(".bp", { timeout: 15000 });
  await p.waitForTimeout(600);
  check("1.1", (await p.locator(".bp__tabs .bp__tab.is-on").count()) === 1, "点人物进入小传视图", name);
  await shot("bio-open");

  // 2. 九个字段齐全
  const fields = await p.locator(".bp__field").count();
  check("2.1", fields === 9, "小传九字段齐全（文档 A2）", `${fields} 项`);
  check("2.2", (await p.locator(".bp__arc-node").count()) === 3, "弧光三段（起点/转折/终点）");

  // 3. 编辑落库
  const first = p.locator(".bp__field input, .bp__field textarea").first();
  await first.fill("雨夜归来的落魄剑客");
  await first.blur();
  await p.waitForTimeout(1500);
  check("3.1", (await p.locator(".bp__field input, .bp__field textarea").first().inputValue()) === "雨夜归来的落魄剑客",
    "小传行内编辑生效");

  // 4. 确认 / 锁定 / 解锁
  await p.getByRole("button", { name: "确认小传" }).click();
  await p.waitForTimeout(1200);
  check("4.1", (await p.locator(".bp__head .u2-status")?.textContent() || "").includes("已确认"), "小传可确认");

  await p.getByRole("button", { name: "锁定小传" }).click();
  await p.waitForTimeout(1300);
  const locked = await p.evaluate(() => ({
    label: document.querySelector(".bp__head .u2-status")?.textContent?.trim(),
    disabled: [...document.querySelectorAll(".bp__field input, .bp__field textarea")].every((e) => e.disabled),
  }));
  check("4.2", (locked.label || "").includes("已锁定"), "小传可锁定");
  check("4.3", locked.disabled, "锁定后字段不可编辑");
  await shot("bio-locked");

  // 5. 刷新后锁定态保留
  await p.reload({ waitUntil: "domcontentloaded" });
  await p.waitForSelector(".u2-paper", { timeout: 30000 });
  await p.waitForTimeout(2200);
  const data = await (await fetch(`${API}/projects/${PID}/script/bios`)).json();
  const row = (data.data || []).find((x) => x.positioning === "雨夜归来的落魄剑客");
  check("5.1", !!row && row.status === "locked", "刷新后小传内容与锁定态落库保留", row?.status || "无");

  // 6. 解锁后可改
  if (await p.locator(".sct__row--plain").first().count()) {
    await p.locator(".sct__row--plain").first().click();
    await p.waitForSelector(".bp", { timeout: 15000 });
    await p.getByRole("button", { name: "解锁小传" }).click();
    await p.waitForTimeout(1200);
    const f2 = p.locator(".bp__field input, .bp__field textarea").first();
    await f2.fill("改名后的定位");
    await f2.blur();
    await p.waitForTimeout(1300);
    check("6.1", (await f2.inputValue()) === "改名后的定位", "解锁后可编辑");
  }
  await shot("bio-unlocked");
}

await b.close();
const passed = rows.filter((r) => r.ok).length;
const failed = rows.length - passed;
fs.writeFileSync(path.join(dir, "result.json"), JSON.stringify({
  time: new Date().toISOString(), module: "01-人物小传", pid: PID, rows, errs, passed, failed, shots: dir,
}, null, 2), "utf-8");
console.log(`\n结果: ${passed} 通过 / ${failed} 失败，控制台错误 ${errs.length}`);
errs.slice(0, 6).forEach((e) => console.log("  " + e));
console.log("截图:", dir);
process.exit(failed || errs.length ? 1 : 0);

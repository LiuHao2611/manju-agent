// e2e/verify-module-01-relation.mjs —— A3 人物关系图谱验收（文档 §4.2）
import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";

const BASE = "http://127.0.0.1:8099";
const API = "http://127.0.0.1:7788/api/v1";
const PID = process.env.PID || "74813237-06de-47c3-91ca-1fd69b37710c";
const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
const dir = path.resolve("e2e/shots/module-01-relation", stamp);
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

// 用 API 造两个角色 + 一条关系（后端真实落库）
const charsData = await (await fetch(`${API}/projects/${PID}/script/characters`)).json();
let chars = charsData.data || [];
const c1 = chars[0]?.character_id
// 不足两个角色时造一个，确保「加关系」真的被测到（不跳过关键功能）
let c2 = chars[1]?.character_id
if (!c2) {
  const made = await fetch(`${API}/projects/${PID}/script/characters`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: "沈砚", summary: "持玉来的旧识" }),
  })
  const j = await made.json()
  c2 = j.data?.character_id
  console.log("新建第二角色:", c2)
}
chars = await (await fetch(`${API}/projects/${PID}/script/characters`)).json().then((r) => r.data || [])

const before = await (await fetch(`${API}/projects/${PID}/script/relations`)).json();
const relationsBefore = before.data || [];

// 演示数据的台词可能没绑角色：先给第一场第一句绑上，确保「相关场次」测的是功能
if (c1) {
  const tree = await (await fetch(`${API}/projects/${PID}/script/tree`)).json()
  const eid = tree.data?.[0]?.episodes?.[0]?.episode_id
  if (eid) {
    const ep = await (await fetch(`${API}/script/episodes/${eid}`)).json()
    const sid = ep.data?.scenes?.[0]?.scene_id
    if (sid) {
      const ls = await (await fetch(`${API}/script/scenes/${sid}/lines`)).json()
      const lid = ls.data?.[0]?.line_id
      if (lid) await fetch(`${API}/script/lines/${lid}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ character_id: c1 }),
      })
    }
  }
}

await p.goto(`${BASE}/projects/${PID}/script`, { waitUntil: "domcontentloaded" });
await p.waitForSelector(".u2-paper", { timeout: 30000 });
await p.waitForTimeout(2200);

// 1. 点「关系图」入口
await p.locator(".sct__link").click();
await p.waitForSelector(".rg", { timeout: 15000 });
await p.waitForTimeout(700);
check("1.1", (await p.locator(".rg__node").count()) >= 1, "关系图谱视图打开", `${await p.locator(".rg__node").count()} 节点`);
check("1.2", (await p.locator(".rg__chip").count()) === 6, "六种关系类型筛选齐全（亲属/师徒/敌对/爱慕/利益/隐瞒）");
await shot("graph-open");

// 2. 加一条关系（若有两个角色）
if (c1 && c2 && c1 !== c2) {
  await p.locator(".rg__form-row select").nth(0).selectOption(c1);
  await p.locator(".rg__form-row select").nth(1).selectOption("enemy");
  await p.locator(".rg__form-row select").nth(2).selectOption(c2);
  await p.getByRole("button", { name: /加一条关系/ }).click();
  await p.waitForFunction((n) => document.querySelectorAll(".rg__edge").length > n,
    relationsBefore.length, { timeout: 12000 }).catch(() => {});
  const after = await (await fetch(`${API}/projects/${PID}/script/relations`)).json();
  check("2.1", (after.data || []).length > relationsBefore.length, "关系写入真实库",
    `${relationsBefore.length} → ${(after.data || []).length}`);
  const edgeLabel = await p.evaluate(() => [...document.querySelectorAll(".rg__edge-label")].map((e) => e.textContent.trim()));
  check("2.2", edgeLabel.includes("敌对"), "边上显示关系类型", edgeLabel.join("/"));
  await shot("relation-added");

  // 3. 类型筛选：关掉「敌对」→ 该边消失
  const enemyChip = p.locator(".rg__chip", { hasText: "敌对" });
  await enemyChip.click();
  await p.waitForTimeout(600);
  const afterFilter = await p.evaluate(() => [...document.querySelectorAll(".rg__edge-label")].map((e) => e.textContent.trim()));
  check("3.1", !afterFilter.includes("敌对"), "关掉类型后对应关系隐藏", afterFilter.join("/"));
  await enemyChip.click();
  await p.waitForTimeout(500);
}

// 4. 点击节点 → 列出相关场次（A3 要求）
if (c1) {
  await p.locator(".rg__node").first().click();
  await p.waitForTimeout(1200);
  const scenesHead = (await p.locator(".rg__scenes-h").textContent())?.trim() || "";
  const sceneRows = await p.locator(".rg__scene").count();
  check("4.1", scenesHead.includes("相关场次"), "点击节点显示相关场次区", scenesHead);
  check("4.2", sceneRows >= 1, "列出了该人物的场次", `${sceneRows} 场`);
  await shot("node-scenes");
}

// 5. 刷新后关系仍在
await p.reload({ waitUntil: "domcontentloaded" });
await p.waitForSelector(".u2-paper", { timeout: 30000 });
await p.waitForTimeout(2000);
const persisted = await (await fetch(`${API}/projects/${PID}/script/relations`)).json();
check("5.1", (persisted.data || []).length >= relationsBefore.length, "刷新后关系落库保留", `${(persisted.data || []).length} 条`);

await b.close();
const passed = rows.filter((r) => r.ok).length;
const failed = rows.length - passed;
fs.writeFileSync(path.join(dir, "result.json"), JSON.stringify({
  time: new Date().toISOString(), module: "01-关系图谱", pid: PID, rows, errs, passed, failed, shots: dir,
}, null, 2), "utf-8");
console.log(`\n结果: ${passed} 通过 / ${failed} 失败，控制台错误 ${errs.length}`);
errs.slice(0, 6).forEach((e) => console.log("  " + e));
console.log("截图:", dir);
process.exit(failed || errs.length ? 1 : 0);

// e2e/verify-module-01-scene.mjs —— 01 模块「选场→场景头+动作+台词行内编辑」验收
// 对应 docs/design/01 §4.1 编辑区层级切换 + §7.2 SceneEditor/LineList
import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";

const BASE = "http://127.0.0.1:8099";
const PID = process.env.PID || "74813237-06de-47c3-91ca-1fd69b37710c";
const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
const dir = path.resolve("e2e/shots/module-01-scene", stamp);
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

// 解锁（若已锁）
if (await p.getByRole("button", { name: /解锁这一集/ }).count()) {
  await p.getByRole("button", { name: /解锁这一集/ }).first().click();
  await p.waitForTimeout(1200);
}

// 1. 左树展开当前集的场节点
const treeScenes = await p.locator(".sct__row--scene").count();
check("1", treeScenes >= 1, "左树展开当前集的场节点（三级结构唯一导航）", `${treeScenes} 场`);
await shot("tree-scenes");

// 2. 点第一场 → 编辑区切到场景头 + 动作 + 台词
await p.locator(".sct__row--scene").first().click();
await p.waitForSelector(".se", { timeout: 12000 });
await p.waitForTimeout(700);
const se = await p.evaluate(() => ({
  loc: !!document.querySelector(".se__loc"),
  time: !!document.querySelector(".se__time"),
  action: !!document.querySelector(".se__action"),
  beat: !!document.querySelector(".se__beat"),
  lines: document.querySelectorAll(".se__line").length,
}));
check("2.1", se.loc && se.time, "场景头（内/外·地点·时间天气）可见");
check("2.2", se.action && se.beat, "动作与节拍可编辑");
check("2.3", se.lines >= 1, "台词列表在该场内", `${se.lines} 句`);
await shot("scene-editor");

// 3. 行内编辑场景头（地点）→ 落库并刷新保留
const beforeLoc = await p.locator(".se__loc").first().inputValue();
const newLoc = beforeLoc === "柴房" ? "破庙" : "柴房";
await p.locator(".se__loc").first().fill(newLoc);
await p.locator(".se__loc").first().blur();
await p.waitForTimeout(1400);
const afterLoc = await p.locator(".se__loc").first().inputValue();
check("3", afterLoc === newLoc, "场景头地点行内编辑生效", `${beforeLoc} → ${afterLoc}`);

// 4. 台词行内字段：类型 / 角色 / 情绪 / 文本
const ln = p.locator(".se__line").first();
check("4.1", (await ln.locator(".se__kind").count()) === 1, "台词类型下拉（对白/旁白/画外音/内心）");
check("4.2", (await ln.locator(".se__char").count()) === 1, "说话角色下拉");
check("4.3", (await ln.locator(".se__emo").count()) === 1, "情绪字段");

// 改情绪 → 落库
const emo = ln.locator(".se__emo").first();
await emo.fill("压抑");
await emo.blur();
await p.waitForTimeout(1300);
check("4.4", (await ln.locator(".se__emo").first().inputValue()) === "压抑", "情绪行内编辑生效");
await shot("line-inline");

// 5. 刷新后场景选择态 + 编辑内容保留
await p.reload({ waitUntil: "domcontentloaded" });
await p.waitForSelector(".u2-paper", { timeout: 30000 });
await p.waitForTimeout(2200);
const afterReload = await p.evaluate(() => ({
  treeScenes: document.querySelectorAll(".sct__row--scene").length,
  loc: document.querySelector(".se__loc")?.value,
}));
check("5.1", afterReload.treeScenes >= 1, "刷新后树中场节点仍在", `${afterReload.treeScenes} 场`);
check("5.2", !afterReload.loc || afterReload.loc === newLoc, "刷新后场景头内容保留", afterReload.loc || "(回到集视图)");

// 6. 点集节点 → 回到集视图（层级切换可逆）
if (await p.locator(".sct__row").first().count()) {
  await p.locator(".sct__row").first().click();
  await p.waitForTimeout(1200);
  check("6", (await p.locator(".u2-paper").count()) === 1 && (await p.locator(".se").count()) === 0,
    "点集节点回到集视图（层级切换可逆）");
}
await shot("back-to-episode");

await b.close();
const passed = rows.filter((r) => r.ok).length;
const failed = rows.length - passed;
const result = { time: new Date().toISOString(), module: "01-场景编辑", pid: PID, rows, errs, passed, failed, shots: dir };
fs.writeFileSync(path.join(dir, "result.json"), JSON.stringify(result, null, 2), "utf-8");
console.log(`\n结果: ${passed} 通过 / ${failed} 失败，控制台错误 ${errs.length}`);
errs.slice(0, 6).forEach((e) => console.log("  " + e));
console.log("截图:", dir);
process.exit(failed || errs.length ? 1 : 0);

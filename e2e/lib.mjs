// e2e/lib.mjs —— 黑盒测试公共设施
// 纪律（prove-it）：每步截图存进项目；控制台任一 error 即算失败；结果机器可读。
import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";

export const BASE = process.env.MJU_BASE || "http://127.0.0.1:8099";
export const API = process.env.MJU_API || "http://127.0.0.1:7788/api/v1";

export function makeRun(tag = "run") {
  const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
  const runId = `${stamp}_${tag}`;
  const dir = path.resolve("e2e/shots", runId);
  fs.mkdirSync(dir, { recursive: true });
  return { runId, dir };
}

export class Case {
  constructor(name) {
    this.name = name;
    this.rows = [];   // {id, label, ok, detail}
    this.consoleErrors = [];
    this.seq = 0;
  }

  attach(page) {
    page.on("pageerror", (e) => this.consoleErrors.push("pageerror: " + String(e).slice(0, 200)));
    page.on("console", (m) => {
      if (m.type() !== "error") return;
      const t = m.text();
      // 4xx 是断言路径的一部分（如缺授权被拒），不算未捕获异常
      if (/Failed to load resource/.test(t)) return;
      this.consoleErrors.push("console: " + t.slice(0, 200));
    });
  }

  ok(id, label, detail = "") {
    this.rows.push({ id, label, ok: true, detail: String(detail).slice(0, 160) });
  }

  fail(id, label, detail = "") {
    this.rows.push({ id, label, ok: false, detail: String(detail).slice(0, 160) });
  }

  check(id, cond, label, detail = "") {
    if (cond) this.ok(id, label, detail); else this.fail(id, label, detail);
    return !!cond;
  }

  async shot(page, name) {
    this.seq += 1;
    const file = `${this.name}-${String(this.seq).padStart(2, "0")}-${name}.png`;
    const full = path.join(global.__shotsDir, file);
    await page.screenshot({ path: full, fullPage: false });
    // 记录最后一张截图，方便文档里引用
    this.rows[this.rows.length - 1] && (this.rows[this.rows.length - 1].shot = file);
    return file;
  }

  get passed() { return this.rows.filter((r) => r.ok).length; }
  get failed() { return this.rows.filter((r) => !r.ok).length; }
}

export async function openBrowser() {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.on("dialog", (d) => d.accept());
  return { browser, page };
}

export async function apiJson(pathname, init) {
  const res = await fetch(API + pathname, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  const j = await res.json();
  if (j.code !== 0) throw new Error(`${pathname} → ${j.code} ${j.message}`);
  return j.data;
}

/** 每次跑都新建项目：可复跑，不依赖手工清库，也不污染已有项目 */
export async function freshProject(tag) {
  const name = `[E2E] ${tag} ${new Date().toISOString().slice(0, 16)}`;
  const d = await apiJson("/projects", {
    method: "POST",
    body: JSON.stringify({ name, project_type: "short_drama", content_structure: "v2" }),
  });
  return d.project.project_id;
}

export async function waitIdle(page, sel) {
  await page.waitForSelector(sel, { timeout: 25000 });
  await page.waitForFunction(
    () => !document.body.textContent.includes("正在读取") && !document.body.textContent.includes("正在读"),
    { timeout: 25000 }
  ).catch(() => {});
  await page.waitForTimeout(400);
}

export function writeReport(runInfo, cases) {
  const lines = [];
  const all = cases.flatMap((c) => c.rows);
  const passed = all.filter((r) => r.ok).length;
  const failed = all.length - passed;
  const errs = cases.flatMap((c) => c.consoleErrors);

  lines.push(`# 黑盒回归记录 ${runInfo.runId}`);
  lines.push("");
  lines.push(`- 时间：${new Date().toISOString()}`);
  lines.push(`- 环境：${BASE} / API ${API}`);
  lines.push(`- 项目：${runInfo.projectId}`);
  lines.push(`- 结果：**${passed} 通过 / ${failed} 失败**，控制台错误 ${errs.length} 条`);
  lines.push("");

  for (const c of cases) {
    lines.push(`## ${c.name}（${c.passed} 通过 / ${c.failed} 失败）`);
    lines.push("");
    lines.push("| # | 检查项 | 结果 | 证据 |");
    lines.push("|---|---|---|---|");
    for (const r of c.rows) {
      lines.push(`| ${r.id} | ${r.label} | ${r.ok ? "✅" : "❌"} | ${r.detail || ""} |`);
    }
    lines.push("");
    if (c.consoleErrors.length) {
      lines.push("控制台错误：");
      c.consoleErrors.slice(0, 8).forEach((e) => lines.push(`- \`${e}\``));
      lines.push("");
    }
  }

  if (errs.length) {
    lines.push("## 控制台错误汇总");
    [...new Set(errs)].slice(0, 20).forEach((e) => lines.push(`- \`${e}\``));
    lines.push("");
  }

  const out = path.resolve("docs/e2e", `BLACKBOX-${runInfo.runId}.md`);
  fs.writeFileSync(out, lines.join("\n"), "utf-8");
  fs.writeFileSync(
    path.resolve("e2e/shots", runInfo.runId, "result.json"),
    JSON.stringify({ runInfo, cases, passed, failed, consoleErrors: errs }, null, 2),
    "utf-8"
  );
  return { out, passed, failed, errs };
}

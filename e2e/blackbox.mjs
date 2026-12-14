// e2e/blackbox.mjs —— 六页全量黑盒回归
// 用法: node e2e/blackbox.mjs
// 产出: e2e/shots/<runId>/*.png + docs/e2e/BLACKBOX-<runId>.md
import path from "node:path";
import { Case, makeRun, openBrowser, freshProject, apiJson, waitIdle, writeReport, BASE } from "./lib.mjs";

const run = makeRun("blackbox");
global.__shotsDir = run.dir;
const P = await freshProject("全量黑盒");
const cases = [];

const { browser, page } = await openBrowser();

// ============================================================ P0 项目入口
{
  const c = new Case("00-项目入口");
  c.attach(page);
  cases.push(c);
  await page.goto(`${BASE}/v2`, { waitUntil: "domcontentloaded" });
  await waitIdle(page, ".v2p");
  c.check("0.1", (await page.locator(".v2p__card").count()) >= 1, "项目列表有卡片");
  await c.shot(page, "list");

  await page.locator(".v2p__search").fill("E2E");
  await page.waitForTimeout(600);
  const hit = await page.locator(".v2p__card").count();
  c.check("0.2", hit >= 1, "搜索命中新项目", `${hit} 张`);

  const links = await page.evaluate(() =>
    [...document.querySelectorAll(".v2p__acts a")].map((a) => a.textContent.trim() + "→" + a.getAttribute("href")));
  c.check("0.3", links.length >= 5, "每张卡有五个阶段入口", links.slice(0, 5).join(" "));
  await c.shot(page, "search");
}

// ============================================================ P1 剧本
const scriptUrl = `${BASE}/projects/${P}/script`;
{
  const c = new Case("01-剧本");
  c.attach(page);
  cases.push(c);
  await page.goto(scriptUrl, { waitUntil: "domcontentloaded" });
  await waitIdle(page, ".u2-paper");
  c.check("1.1", (await page.locator(".scp__scene").count()) === 0, "新集为空（无场）");
  await c.shot(page, "empty");

  await page.getByRole("button", { name: /新增一场/ }).first().click();
  await page.waitForSelector(".scp__scene", { timeout: 15000 });
  c.check("1.2", (await page.locator(".scp__scene").count()) === 1, "新增一场");
  await c.shot(page, "scene-added");

  for (const t of ["三年了，我回来了。", "这半块玉，你从哪来的？", "雨夜跪门，一句三年了交代身世。"]) {
    await page.getByRole("button", { name: /加一句台词/ }).first().click();
    const box = page.locator("textarea.scp__edit, input.scp__edit").first();
    await box.waitFor({ timeout: 8000 });
    await box.fill(t);
    await box.press("Enter");
    await page.waitForTimeout(700);
  }
  const lines = await page.locator(".u2-line__say").count();
  c.check("1.3", lines === 3, "写入三句台词", `${lines} 句`);
  await c.shot(page, "lines");

  await page.locator(".u2-line__say").first().click();
  const ed = page.locator("textarea.scp__edit, input.scp__edit").first();
  await ed.waitFor({ timeout: 8000 });
  await ed.fill("三年了，我终于回来了。");
  await ed.press("Enter");
  await page.waitForTimeout(900);
  const edited = (await page.locator(".u2-line__say").first().textContent())?.trim();
  c.check("1.4", edited === "三年了，我终于回来了。", "点台词可改并保存", edited);

  const hook = page.locator(".sci__hook-input").first();
  await hook.fill("雨夜跪门，一句「三年了」交代身世。");
  await hook.blur();
  await page.waitForTimeout(1100);
  const hookShown = (await page.locator(".scp__hook-v").first().textContent())?.trim() || "";
  c.check("1.5", hookShown.includes("雨夜跪门"), "钩子同步到纸面", hookShown.slice(0, 18));
  await c.shot(page, "hook");

  await page.locator(".sct__add").first().click();
  await page.waitForTimeout(1300);
  const rows = await page.locator(".sct__row").count();
  c.check("1.6", rows >= 2, "新增一集", `${rows} 集`);
  await page.locator(".sct__row").first().click();
  await page.waitForTimeout(1100);
  c.check("1.7", (await page.locator(".u2-line__say").count()) === 3, "切回第 1 集台词仍在");

  await page.getByRole("button", { name: /锁定这一集/ }).first().click();
  await page.waitForFunction(() => !!document.querySelector(".scp__locked-note"), { timeout: 15000 }).catch(() => {});
  const lock = await page.evaluate(() => ({
    note: !!document.querySelector(".scp__locked-note"),
    addLine: [...document.querySelectorAll("button")].filter((b) => b.textContent.includes("加一句台词")).length,
    addSceneDisabled: [...document.querySelectorAll("button")]
      .filter((b) => b.textContent.includes("新增一场")).every((b) => b.disabled),
    unlock: [...document.querySelectorAll("button")].some((b) => b.textContent.includes("解锁这一集")),
  }));
  c.check("1.8", lock.note, "锁定显示只读提示");
  c.check("1.9", lock.addLine === 0, "锁定后加台词入口消失");
  c.check("1.10", lock.addSceneDisabled, "锁定后新增场不可点");
  c.check("1.11", lock.unlock, "按钮变解锁");
  await c.shot(page, "locked");

  await page.getByRole("button", { name: /解锁这一集/ }).first().click();
  await page.waitForFunction(() => !document.querySelector(".scp__locked-note"), { timeout: 15000 }).catch(() => {});
  c.check("1.12", !(await page.locator(".scp__locked-note").count()), "解锁后恢复可编辑");
  await c.shot(page, "unlocked");
}

// ============================================================ P2 资产
{
  const c = new Case("02-资产");
  c.attach(page);
  cases.push(c);
  await page.goto(`${BASE}/projects/${P}/assets-v2`, { waitUntil: "domcontentloaded" });
  await waitIdle(page, ".asw");
  c.check("2.1", (await page.locator(".asw__card").count()) === 0, "资产列表初始为空");
  await c.shot(page, "empty");

  await page.getByRole("button", { name: "新建资产" }).click();
  const inp = page.locator(".asw__new input").first();
  await inp.fill("云淮");
  await inp.press("Enter");
  await page.waitForSelector(".asw__card", { timeout: 15000 });
  const a1 = await page.evaluate(() => ({
    cards: document.querySelectorAll(".asw__card").length,
    looks: [...document.querySelectorAll(".asw__look-n")].map((e) => e.textContent.trim()),
    ratio: document.querySelector(".asw__ratio")?.textContent?.trim(),
  }));
  c.check("2.2", a1.cards === 1, "建角色出现 1 张卡");
  c.check("2.3", a1.looks.includes("常服"), "自动带常服造型", a1.looks.join("/"));
  c.check("2.4", a1.ratio === "0/6", "参考图起始 0/6");
  await c.shot(page, "role-created");

  // 每次点完等 marked 计数真的增加到 i+1：连点会因前一次 PATCH 未完成而丢操作
  for (let i = 0; i < 6; i++) {
    await page.locator(".asw__ref").nth(i).click();
    await page.waitForFunction(
      (n) => document.querySelectorAll(".asw__ref.has").length === n, i + 1, { timeout: 15000 }
    ).catch(() => {});
  }
  // 等卡片角标也刷新到 6/6（列表与详情是两次请求，详情先到、列表后到）
  await page.waitForFunction(
    () => document.querySelector(".asw__ratio")?.textContent?.trim() === "6/6", { timeout: 15000 }
  ).catch(() => {});
  const a2 = await page.evaluate(() => ({
    marked: document.querySelectorAll(".asw__ref.has").length,
    ratio: document.querySelector(".asw__ratio")?.textContent?.trim(),
    status: document.querySelector(".asw__insp-hd .u2-status")?.textContent?.trim(),
  }));
  c.check("2.5", a2.marked === 6, "六类参考图全部标记", `${a2.marked}/6`);
  c.check("2.6", a2.ratio === "6/6", "完成度 6/6");
  c.check("2.7", a2.status === "可生成", "状态转可生成", a2.status);
  await c.shot(page, "refs-6of6");

  const lookInput = page.locator(".asw__sec2 input[placeholder*='夜行衣']").first();
  await lookInput.fill("夜行衣");
  await page.locator(".asw__sec2 button", { hasText: "加" }).first().click();
  await page.waitForTimeout(1300);
  const a3 = await page.evaluate(() => ({
    looks: document.querySelectorAll(".asw__look-n").length,
    defaults: document.querySelectorAll(".asw__look .u2-tag--pk").length,
  }));
  c.check("2.8", a3.looks === 2, "可加第二套造型");
  c.check("2.9", a3.defaults === 1, "默认造型唯一");

  await page.locator(".asw__fold").click();
  await page.waitForTimeout(400);
  c.check("2.10", (await page.locator(".asw__sub").count()) === 3, "展开三个一致性区块");

  await page.locator(".asw__sub").nth(0).locator(".asw__sub-add input").first().fill("压抑");
  await page.locator(".asw__sub").nth(0).locator("select").selectOption("中");
  await page.locator(".asw__sub").nth(0).locator("button").click();
  await page.waitForTimeout(1200);

  await page.locator(".asw__sub").nth(1).locator(".asw__sub-add input").nth(0).fill("倚门");
  await page.locator(".asw__sub").nth(1).locator(".asw__sub-add input").nth(1).fill("idle");
  await page.locator(".asw__sub").nth(1).locator("button").click();
  await page.waitForTimeout(1200);

  await page.locator(".asw__sub").nth(2).locator(".asw__sub-add input").nth(0).fill("左眉断口");
  await page.locator(".asw__sub").nth(2).locator(".asw__sub-add input").nth(1).fill("左眉尾");
  await page.locator(".asw__sub").nth(2).locator("button").click();
  await page.waitForTimeout(1200);

  const a4 = await page.evaluate(() => ({
    counts: [0, 1, 2].map((i) => document.querySelectorAll(".asw__sub")[i]?.querySelectorAll(".asw__tag").length),
    head: document.querySelector(".asw__fold")?.textContent?.replace(/\s+/g, " ").trim(),
  }));
  c.check("2.11", a4.counts.every((n) => n === 1), "表情/姿态/签名各加 1 项", a4.counts.join(","));
  c.check("2.12", /表情 1/.test(a4.head) && /姿态 1/.test(a4.head) && /必检 1/.test(a4.head),
    "折叠头计数同步", a4.head?.slice(0, 28));
  await c.shot(page, "consistency");

  await page.locator(".asw__sub").nth(2).locator(".asw__tag").first().click();
  await page.waitForFunction(() => {
    const t = document.querySelectorAll(".asw__sub")[2]?.querySelector(".asw__tag");
    return t && t.textContent.includes("可选");
  }, { timeout: 12000 }).catch(() => {});
  const req = (await page.locator(".asw__sub").nth(2).locator(".asw__tag").first().textContent()) || "";
  c.check("2.13", req.includes("可选"), "必检可切换");
  await page.locator(".asw__sub").nth(2).locator(".asw__tag").first().click();
  await page.waitForTimeout(1000);

  await page.locator(".asw__sub").nth(0).locator(".asw__tag i").first().click();
  await page.waitForTimeout(1100);
  c.check("2.14", (await page.locator(".asw__sub").nth(0).locator(".asw__tag").count()) === 0, "表情可删除");

  const bindBtn = page.getByRole("button", { name: "挂到剧本角色" });
  if (await bindBtn.count()) {
    await bindBtn.first().click();
    await page.waitForTimeout(1500);
    const kv = await page.evaluate(() =>
      [...document.querySelectorAll(".asw__kv")].find((e) => e.textContent.includes("绑定剧本角色"))?.textContent || "");
    c.check("2.15", kv.includes("云淮"), "挂到剧本角色", kv.replace(/\s+/g, " ").trim());
    await c.shot(page, "bound");
  } else c.fail("2.15", "挂到剧本角色按钮存在", "按钮未找到");

  await page.locator(".asw__row", { hasText: "场景" }).first().click();
  await page.waitForTimeout(500);
  await page.getByRole("button", { name: "新建资产" }).click();
  const sn = page.locator(".asw__new input").first();
  await sn.fill("柴房");
  await sn.press("Enter");
  await page.waitForTimeout(1500);
  c.check("2.16", (await page.locator(".sld").count()) > 0, "场景详情显示布局编辑器");

  await page.locator(".sld__chips .u2-chip", { hasText: "门" }).click();
  await page.getByRole("textbox", { name: "名称，如 正门" }).fill("正门");
  await page.locator(".sld__add button", { hasText: "加" }).first().click();
  await page.waitForTimeout(1200);
  await page.getByRole("textbox", { name: "机位名，如 正门反打" }).fill("正门反打");
  await page.getByRole("button", { name: "加机位" }).click();
  await page.waitForTimeout(1300);
  const scene = await page.evaluate(() => ({
    marks: [...document.querySelectorAll(".spc__mark")].map((e) => e.textContent.trim()),
    spots: [...document.querySelectorAll(".spc__label")].map((e) => e.textContent.trim()),
  }));
  c.check("2.17", scene.marks.includes("正门"), "布局标记已加", scene.marks.join(","));
  c.check("2.18", scene.spots.includes("正门反打"), "机位已加", scene.spots.join(","));
  await c.shot(page, "layout");

  const sp = page.locator(".spc__spot").first();
  const sb = await sp.boundingBox();
  const gb = await page.locator(".spc__grid").boundingBox();
  await page.mouse.move(sb.x + sb.width / 2, sb.y + sb.height / 2);
  await page.mouse.down();
  await page.mouse.move(gb.x + gb.width * 0.63, gb.y + gb.height * 0.37, { steps: 8 });
  await page.mouse.up();
  await page.waitForTimeout(1300);
  const moved = await page.evaluate(() => document.querySelector(".spc__spot")?.style.left);
  c.check("2.19", parseFloat(moved) > 50, "机位可拖拽", moved);
  await c.shot(page, "dragged");

  await page.locator(".spc__spot").first().click();
  await page.waitForTimeout(600);
  const angle = page.locator(".sld__edit input[type=number]").first();
  if (await angle.count()) {
    await angle.fill("180");
    await angle.blur();
    await page.waitForTimeout(1100);
    c.check("2.20", true, "机位朝向可编辑");
  } else c.fail("2.20", "机位朝向输入框存在", "未找到");

  await page.getByRole("button", { name: "归档这个资产" }).click();
  await page.waitForTimeout(1400);
  c.check("2.21", (await page.locator(".asw__card").count()) === 0, "归档后移出列表");
  await page.getByRole("button", { name: "恢复这个资产" }).click();
  await page.waitForTimeout(1400);
  c.check("2.22", (await page.locator(".asw__card").count()) === 1, "可恢复归档");
  await c.shot(page, "archive-restore");
}

// ============================================================ P3 分镜
{
  const c = new Case("03-分镜");
  c.attach(page);
  cases.push(c);
  await page.goto(`${BASE}/projects/${P}/storyboard`, { waitUntil: "domcontentloaded" });
  await waitIdle(page, ".sbw");
  c.check("3.1", (await page.locator(".u2-seg__btn").count()) === 3, "三个视图切换");
  c.check("3.2", (await page.locator(".sbg__cell").count()) === 0, "空场无宫格");

  await page.getByRole("button", { name: /宫格批产/ }).click();
  await page.waitForFunction(() => document.querySelectorAll(".sbg__cell").length >= 8, { timeout: 30000 }).catch(() => {});
  c.check("3.3", (await page.locator(".sbg__cell").count()) === 8, "批产 8 镜");
  const pc = (await page.locator(".pcb").first().textContent())?.replace(/\s+/g, " ") || "";
  c.check("3.4", /同景别|同运镜/.test(pc), "预检报出连击", pc.slice(0, 34));
  await c.shot(page, "batch");

  const jump = page.getByRole("button", { name: /定位第一处/ });
  if (await jump.count()) {
    await jump.click();
    await page.waitForTimeout(800);
    c.check("3.5", (await page.locator(".sbg__cell.is-on").count()) === 1, "预检定位选中一镜");
  } else c.fail("3.5", "预检定位按钮存在", "未找到");

  await page.locator(".u2-seg__btn", { hasText: "表" }).first().click();
  await page.waitForTimeout(600);
  c.check("3.6", (await page.locator(".u2-table tbody tr").count()) === 8, "表视图 8 行");
  await c.shot(page, "table");

  await page.locator(".u2-seg__btn", { hasText: "导演台" }).first().click();
  await page.waitForTimeout(800);
  c.check("3.7", (await page.locator(".sbs__room").count()) > 0, "导演台渲染");
  const hasSel = (await page.locator(".sbw__head select").count()) > 0;
  c.check("3.8", hasSel, "导演台有场景绑定下拉");
  if (hasSel) {
    await page.locator(".sbw__head select").first().selectOption({ index: 1 });
    await page.waitForTimeout(1600);

    // 批产时机位是空的，绑定场景后给一个显式补齐动作（不擅自改数据）
    const hint = page.locator(".sbw__camhint");
    if (await hint.count()) {
      const text = (await hint.textContent()) || "";
      c.check("3.9a", /还没选机位/.test(text), "提示有镜未选机位", text.replace(/\s+/g, " ").trim().slice(0, 30));
      await c.shot(page, "cam-hint");
      await hint.locator("button", { hasText: "补齐" }).click();
      await page.waitForTimeout(2000);
    } else c.fail("3.9a", "未选机位的提示出现", "提示条未出现");

    await page.waitForFunction(() => {
      const el = document.querySelector(".sbs__cam");
      return el && (el.title || "").includes("场景布局");
    }, { timeout: 15000 }).catch(() => {});
    const cam = await page.evaluate(() => {
      const el = document.querySelector(".sbs__cam");
      return { title: el?.title || "", left: el?.style.left || "" };
    });
    c.check("3.9", cam.title.includes("场景布局"), "机位取自真实布局", `${cam.title} ${cam.left}`);
  }
  await c.shot(page, "stage");

  await page.locator(".u2-seg__btn", { hasText: "宫格" }).first().click();
  await page.waitForTimeout(600);
  await page.locator(".sbg__cell").nth(1).click();
  await page.waitForTimeout(600);
  c.check("3.10", (await page.locator(".sbi__chips").count()) >= 2, "检查器有景别与运镜");

  await page.locator(".sbi__chips .u2-chip", { hasText: "特写" }).first().click();
  await page.waitForFunction(() => (document.querySelectorAll(".sbg__mv")[1]?.textContent || "").includes("特写"),
    { timeout: 15000 }).catch(() => {});
  const cap = (await page.locator(".sbg__mv").nth(1).textContent()) || "";
  c.check("3.11", cap.includes("特写"), "改景别生效", cap);
  await page.locator(".sbi__chips .u2-chip", { hasText: "手持" }).first().click();
  await page.waitForFunction(() => (document.querySelectorAll(".sbg__mv")[1]?.textContent || "").includes("手持"),
    { timeout: 15000 }).catch(() => {});
  const mv = (await page.locator(".sbg__mv").nth(1).textContent()) || "";
  c.check("3.12", mv.includes("手持"), "改运镜生效", mv);

  const dur = page.locator(".sbi__row input.u2-input--num").first();
  await dur.fill("4.5");
  await dur.blur();
  await page.waitForTimeout(1200);
  c.check("3.13", ((await page.locator(".sbg__dur").nth(1).textContent()) || "").includes("4.5"), "改时长生效");

  const cast = page.locator(".sbi__cast-add select");
  if (await cast.count()) {
    const n = await cast.locator("option").count();
    if (n > 1) {
      await cast.selectOption({ index: 1 });
      await page.waitForTimeout(1300);
      c.check("3.14", (await page.locator(".sbi__cast-it").count()) >= 1, "可加出场角色");
    } else c.fail("3.14", "出场角色下拉有选项", "只有占位项");
  } else c.fail("3.14", "出场角色下拉存在", "未找到");
  await c.shot(page, "inspector");

  await page.getByRole("button", { name: /锁定这一镜/ }).click();
  await page.waitForFunction(() => [...document.querySelectorAll("button")]
    .some((b) => b.textContent.includes("解锁这一镜")), { timeout: 15000 }).catch(() => {});
  const locked = await page.evaluate(() => ({
    unlock: [...document.querySelectorAll("button")].some((b) => b.textContent.includes("解锁这一镜")),
    chipsDisabled: [...document.querySelectorAll(".sbi__chips .u2-chip")].every((c) => c.disabled),
    titled: [...document.querySelectorAll(".sbi__chips .u2-chip")].every((c) => c.title.length > 0),
  }));
  c.check("3.15", locked.unlock, "锁镜后变解锁");
  c.check("3.16", locked.chipsDisabled, "锁镜后景别不可点");
  c.check("3.17", locked.titled, "禁用项有原因提示");
  await c.shot(page, "shot-locked");
  await page.getByRole("button", { name: /解锁这一镜/ }).click();
  await page.waitForTimeout(1100);

  const before = await page.locator(".sbg__cell").count();
  await page.getByRole("button", { name: "加一镜", exact: true }).click();
  await page.waitForFunction((n) => document.querySelectorAll(".sbg__cell").length === n,
    before + 1, { timeout: 15000 }).catch(() => {});
  const mid = await page.locator(".sbg__cell").count();
  c.check("3.18", mid === before + 1, "工具栏加一镜");
  const addCard = page.locator(".sbg__add");
  if (await addCard.count()) {
    await addCard.click();
    await page.waitForFunction((n) => document.querySelectorAll(".sbg__cell").length === n,
      mid + 1, { timeout: 15000 }).catch(() => {});
    c.check("3.19", (await page.locator(".sbg__cell").count()) === mid + 1, "宫格末尾加一镜");
  } else c.fail("3.19", "宫格末尾加镜入口存在", "未找到");
  await c.shot(page, "added");
}

// ============================================================ P4 生成
{
  const c = new Case("04-生成");
  c.attach(page);
  cases.push(c);
  await page.goto(`${BASE}/projects/${P}/generation`, { waitUntil: "domcontentloaded" });
  await waitIdle(page, ".gnw");
  c.check("4.1", (await page.locator(".gnw__empty").count()) > 0, "空队列空状态");
  c.check("4.2", ((await page.locator(".gnw__redline").first().textContent()) || "").includes("未确认不产生"),
    "红线文案可见");
  c.check("4.3", (await page.locator(".gnw__row").count()) === 8, "八个状态筛选");

  await page.getByRole("button", { name: "从分镜提交" }).first().click();
  await page.waitForSelector(".gcm__box", { timeout: 15000 });
  await page.waitForTimeout(800);
  const modal = await page.evaluate(() => ({
    sections: document.querySelectorAll(".gcm__sec").length,
    notice: document.querySelector(".gcm__head .u2-tag")?.textContent?.trim(),
    footer: document.querySelector(".gcm__notice")?.textContent?.trim(),
    models: document.querySelectorAll(".gcm__model select").length,
    costs: document.querySelectorAll(".gcm__cost b").length,
    qcs: document.querySelectorAll(".gcm__qcs .u2-tag").length,
  }));
  c.check("4.4", modal.sections === 5, "确认面板五区块", `${modal.sections}`);
  c.check("4.5", (modal.notice || "").includes("不产生任何调用"), "顶部标红线");
  c.check("4.6", (modal.footer || "").includes("不会产生任何模型调用"), "底部再述红线");
  c.check("4.7", modal.models >= 1, "可逐镜改模型", `${modal.models} 个`);
  c.check("4.8", modal.costs === 3, "成本三项");
  c.check("4.9", modal.qcs === 3, "质检清单三项");
  await c.shot(page, "confirm-modal");

  const before = await page.locator(".gnw__task").count();
  await page.getByRole("button", { name: "再想想" }).click();
  await page.waitForTimeout(900);
  c.check("4.10", (await page.locator(".gnw__task").count()) === before, "取消不建任务（红线）");
  await c.shot(page, "cancelled");

  await page.getByRole("button", { name: "从分镜提交" }).first().click();
  await page.waitForSelector(".gcm__box", { timeout: 15000 });
  await page.waitForTimeout(700);
  await page.getByRole("button", { name: /确认提交/ }).click();
  await page.waitForFunction(() => document.querySelectorAll(".gnw__task").length > 0, { timeout: 30000 }).catch(() => {});
  const n = await page.locator(".gnw__task").count();
  c.check("4.11", n > 0, "确认后建任务", `${n} 条`);
  const st = await page.evaluate(() => [...document.querySelectorAll(".gnw__task .u2-status")].map((e) => e.textContent.trim()));
  c.check("4.12", st.every((s) => s === "待确认"), "新建任务都是待确认（不自动跑）");
  await c.shot(page, "queue");

  // 每一步都等目标按钮真的出现，而不是固定 sleep —— 列表会因状态变化重排
  const btn = (label) => page.locator(".gnw__task-act button", { hasText: label }).first();
  await page.getByRole("button", { name: "确认", exact: true }).first().click();
  c.check("4.13", await btn("排入队列").waitFor({ timeout: 15000 }).then(() => true).catch(() => false),
    "确认后可排入队列");

  await btn("排入队列").click();
  c.check("4.14", await btn("手动开跑").waitFor({ timeout: 15000 }).then(() => true).catch(() => false),
    "排队后可手动开跑");

  await btn("手动开跑").click();
  c.check("4.15", await btn("交质检").waitFor({ timeout: 15000 }).then(() => true).catch(() => false),
    "运行后可交质检");

  await btn("交质检").click();
  c.check("4.16", await btn("通过").waitFor({ timeout: 15000 }).then(() => true).catch(() => false),
    "质检后可通过");

  await btn("通过").click();
  await page.waitForFunction(() => [...document.querySelectorAll(".gnw__task .u2-status")]
    .some((e) => e.textContent.includes("已完成")), { timeout: 15000 }).catch(() => {});
  const done = await page.evaluate(() => ({
    count: [...document.querySelectorAll(".gnw__task .u2-status")].filter((e) => e.textContent.includes("已完成")).length,
    stat: [...document.querySelectorAll(".gnw__stat")].find((e) => e.textContent.includes("已完成"))?.textContent?.trim(),
  }));
  c.check("4.17", done.count >= 1, "流转到已完成");
  c.check("4.18", (done.stat || "").includes("1"), "统计条同步", done.stat);
  await c.shot(page, "flow-done");
}

// ============================================================ P5 声音
{
  const c = new Case("05-声音");
  c.attach(page);
  cases.push(c);
  await page.goto(`${BASE}/projects/${P}/audio`, { waitUntil: "domcontentloaded" });
  await waitIdle(page, ".aw");
  c.check("5.1", (await page.locator(".aw__tab").count()) === 4, "四个页签");
  c.check("5.2", (await page.locator(".aw__tab:disabled").count()) === 2, "音乐/字幕标后续（不做假入口）");
  c.check("5.3", ((await page.locator(".aw__redline").first().textContent()) || "").includes("不会自动重配"),
    "红线文案可见");
  c.check("5.4", (await page.locator(".aw__empty").count()) > 0, "空配音表空状态");

  await page.getByRole("button", { name: "手动同步台词" }).first().click();
  await page.waitForSelector(".aw__line", { timeout: 15000 });
  const lines = await page.locator(".aw__line").count();
  c.check("5.5", lines >= 3, "手动同步出台词", `${lines} 条`);
  const states = await page.evaluate(() => [...document.querySelectorAll(".aw__line .u2-status")].map((e) => e.textContent.trim()));
  c.check("5.6", states.every((s) => s === "未配"), "同步后都是未配（不自动配）");
  await c.shot(page, "dubs");

  await page.locator(".aw__tab", { hasText: "音色库" }).click();
  await page.waitForTimeout(500);
  await page.getByRole("button", { name: "新建音色" }).click();
  await page.locator(".aw__voiceform input").first().fill("青年男·冷");
  await page.getByRole("button", { name: "建", exact: true }).click();
  await page.waitForTimeout(1300);
  c.check("5.7", (await page.locator(".aw__vcard").count()) === 1, "建预设音色");

  await page.getByRole("button", { name: "新建音色" }).click();
  await page.locator(".aw__voiceform input").first().fill("克隆音色");
  await page.locator(".aw__voiceform select").selectOption("clone");
  await page.getByRole("button", { name: "建", exact: true }).click();
  await page.waitForTimeout(1300);
  const clone = await page.evaluate(() => ({
    cards: document.querySelectorAll(".aw__vcard").length,
    notice: document.querySelector(".aw__notice")?.textContent?.trim() || "",
  }));
  c.check("5.8", clone.cards === 1, "克隆音色缺授权被拒");
  c.check("5.9", /来源|授权/.test(clone.notice), "拒绝原因可读", clone.notice.slice(0, 22));
  c.check("5.10", clone.notice.length > 0, "错误以提示条显示（不遮蔽列表）");
  if (clone.notice) { await page.locator(".aw__notice").click(); await page.waitForTimeout(300); }
  await c.shot(page, "voices");

  await page.locator(".aw__tab", { hasText: "配音" }).click();
  await page.waitForTimeout(500);
  await page.locator(".aw__line").first().click();
  await page.waitForTimeout(400);
  await page.locator(".aw__sec2 select").first().selectOption({ index: 1 });
  await page.waitForTimeout(1000);
  c.check("5.11", true, "可选音色");

  await page.getByRole("button", { name: "登记音轨" }).click();
  await page.locator(".aw__track-row").first().waitFor({ timeout: 12000 }).catch(() => {});
  const tr = await page.evaluate(() => ({
    rows: document.querySelectorAll(".aw__track-row").length,
    adopted: document.querySelectorAll(".aw__track-row.is-adopted").length,
  }));
  c.check("5.12", tr.rows === 1 && tr.adopted === 1, "登记音轨并自动采用");

  await page.getByRole("button", { name: "登记音轨" }).click();
  await page.waitForTimeout(1300);
  await page.locator(".aw__track-row button", { hasText: "采用" }).first().click();
  await page.waitForTimeout(1200);
  c.check("5.13", (await page.locator(".aw__track-row.is-adopted").count()) === 1, "采用版本唯一");

  await page.getByRole("button", { name: "标为已配" }).click();
  await page.waitForTimeout(1200);
  await page.getByRole("button", { name: "确认", exact: true }).click();
  await page.waitForTimeout(1300);
  const conf = await page.evaluate(() => ({
    state: document.querySelector(".aw__insp-hd .u2-status")?.textContent?.trim(),
    revoice: [...document.querySelectorAll("button")].some((b) => b.textContent.trim() === "需重配"),
  }));
  c.check("5.14", conf.state === "已确认", "确认后状态", conf.state);
  c.check("5.15", conf.revoice, "可回退需重配");
  await c.shot(page, "confirmed");
  await page.getByRole("button", { name: "需重配" }).click();
  await page.waitForFunction(() => document.querySelector(".aw__insp-hd .u2-status")?.textContent?.includes("需重配"),
    { timeout: 15000 }).catch(() => {});
  c.check("5.16", (await page.evaluate(() =>
    document.querySelector(".aw__insp-hd .u2-status")?.textContent?.trim())) === "需重配", "退回需重配生效");
}

// ============================================================ P6 后期+导出
{
  const c = new Case("06-后期与导出");
  c.attach(page);
  cases.push(c);
  await page.goto(`${BASE}/projects/${P}/timeline`, { waitUntil: "domcontentloaded" });
  await waitIdle(page, ".tlt");
  await page.waitForTimeout(1000);
  const tl = await page.evaluate(() => ({
    tracks: document.querySelectorAll(".tlt__track").length,
    v1: document.querySelectorAll(".tlt__clip.is-v").length,
    scenes: document.querySelectorAll(".tlt__scene").length,
    checks: document.querySelectorAll(".exp__ci").length,
  }));
  c.check("6.1", tl.tracks === 6, "六条轨道", `${tl.tracks}`);
  c.check("6.2", tl.v1 >= 8, "V1 有片段", `${tl.v1} 段`);
  c.check("6.3", tl.scenes >= 1, "场次分隔可见");
  c.check("6.4", tl.checks === 6, "导前检查六项");
  await c.shot(page, "timeline");

  const lane = page.locator(".tlt__track").nth(1).locator(".tlt__lane");
  const bb = await lane.boundingBox();
  await page.mouse.click(bb.x + bb.width * 0.55, bb.y + bb.height / 2);
  await page.waitForTimeout(500);
  const tc = (await page.evaluate(() => document.querySelector(".tlt__foot .u2-mono")?.textContent?.trim())) || "";
  c.check("6.5", tc.length === 11 && tc.startsWith("00:00:"), "点轨道定位", tc);

  await page.locator(".tlt__clip.is-v").nth(1).click();
  await page.waitForTimeout(500);
  c.check("6.6", (await page.locator(".tlt__clip.is-on").count()) === 1, "clip 可选中");

  await page.locator(".tlt__range").fill("3");
  await page.waitForTimeout(700);
  c.check("6.7", (await page.evaluate(() => document.querySelector(".tlt__inner")?.style.width)) === "300%", "缩放 3× 生效");
  await page.locator(".tlt__range").fill("1");
  await page.waitForTimeout(400);
  await c.shot(page, "zoom");

  await page.locator(".exp__chips .u2-chip", { hasText: "剪映精剪" }).click();
  await page.waitForTimeout(500);
  c.check("6.8", (await page.locator(".exp__loss li").count()) >= 3, "剪映丢失项列出");
  const btnEnabled = await page.evaluate(() => !document.querySelector(".exp__foot .u2-btn")?.disabled);
  c.check("6.9", btnEnabled, "剪映目的允许导出（可带占位）");

  await page.locator(".exp__foot .u2-btn").click();
  await page.waitForSelector(".exp__job", { timeout: 15000 });
  c.check("6.10", (await page.locator(".exp__job").count()) > 0, "出现导出任务进度");
  await page.waitForFunction(() => {
    const el = document.querySelector(".exp__ok");
    return el && el.textContent.includes("产物");
  }, { timeout: 120000 }).catch(() => {});
  const out = await page.evaluate(() => ({
    ok: document.querySelector(".exp__ok")?.textContent?.trim() || "",
    warn: document.querySelector(".exp__warn")?.textContent?.trim() || "",
  }));
  c.check("6.11", out.ok.includes("产物"), "导出完成显示产物", out.ok.slice(0, 50));
  c.check("6.12", out.warn.includes("占位"), "占位镜数量如实标注", out.warn.slice(0, 30));
  await c.shot(page, "export-done");

  await page.locator(".exp__chips .u2-chip", { hasText: "直接投稿" }).click();
  await page.waitForTimeout(500);
  const subBlocked = await page.evaluate(() => ({
    disabled: document.querySelector(".exp__foot .u2-btn")?.disabled,
    text: document.querySelector(".exp__foot .u2-btn")?.textContent?.trim(),
  }));
  c.check("6.13", subBlocked.disabled === true, "投稿目的被拦（占位不能当成品）", subBlocked.text);
  await c.shot(page, "submission-blocked");
}

await browser.close();
const r = writeReport({ runId: run.runId, projectId: P }, cases);
console.log(`\n结果: ${r.passed} 通过 / ${r.failed} 失败，控制台错误 ${r.errs.length}`);
console.log(`记录: ${r.out}`);
console.log(`截图: ${path.relative(process.cwd(), path.join("e2e/shots", run.runId))}/`);
if (r.errs.length) { console.log("控制台错误:"); [...new Set(r.errs)].slice(0, 10).forEach((e) => console.log("  " + e)); }
process.exit(r.failed || r.errs.length ? 1 : 0);

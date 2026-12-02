const { chromium } = require("D:/AI/manju_agent/node_modules/playwright");
const REASON_MARKER = "【推理标记Z99】";
const ANSWER_MARKER = "【正文标记Z99】";
function parseSSE(body) {
  const evs = [];
  for (const block of body.split("\n\n")) {
    if (!block.includes("data:")) continue;
    const line = block.split("\n").find((l) => l.startsWith("data:"));
    if (!line) continue;
    try {
      const j = JSON.parse(line.slice(5).trim());
      const u = j?.params?.update;
      if (u && (u.sessionUpdate === "agent_message_chunk" || u.sessionUpdate === "agent_thought_chunk"))
        evs.push({ kind: u.sessionUpdate, text: u.content?.text || "" });
    } catch (_) {}
  }
  return evs;
}
(async () => {
  const out = { bug3: {}, bug2: {}, bug1: {}, errors: [], recon: {}, send: {}, steps: [] };
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage();
  page.on("console", (m) => { if (m.type() === "error") out.errors.push("CONSOLE: " + m.text().slice(0, 160)); });
  page.on("pageerror", (e) => out.errors.push("PAGEERR: " + e.message.slice(0, 160)));
  const sseBodies = [];
  const pending = [];
  page.on("response", (resp) => {
    const url = resp.url();
    if (url.includes("/_acp/") && resp.request().method() === "GET") {
      pending.push(resp.text().then((t) => { if (t.includes("agent_message_chunk") || t.includes("agent_thought_chunk")) sseBodies.push(t); }).catch(() => {}));
    }
  });
  await page.goto("http://127.0.0.1:8900/", { waitUntil: "domcontentloaded", timeout: 30000 });
  await page.waitForTimeout(6000);
  const preText = await page.evaluate(() => document.body.textContent || "");
  out.bug3 = { hasLowercaseLiteral: preText.includes("new conversation"), hasCapitalPlaceholder: preText.includes("New Conversation"), sample: preText.slice(0, 300) };

  // try to enter a conversation: click "新建任务"
  try {
    const btn = page.locator("button", { hasText: /新建任务|新对话|New Conversation/i }).first();
    if (await btn.isVisible().catch(() => false)) { await btn.click(); out.steps.push("clicked new-task button"); }
  } catch (e) { out.steps.push("new-task click err: " + e.message.slice(0, 80)); }
  await page.waitForTimeout(5000);

  const controls = await page.evaluate(() => {
    const r = { inputs: [], buttons: [] };
    document.querySelectorAll("textarea,input,div[contenteditable=true]").forEach((el) => {
      const rect = el.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0)
        r.inputs.push({ tag: el.tagName, id: el.id, cls: (el.className || "").toString().slice(0, 50), ph: el.placeholder || "", aria: el.getAttribute("aria-label") || "" });
    });
    document.querySelectorAll("button").forEach((el) => {
      const rect = el.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0)
        r.buttons.push({ cls: (el.className || "").toString().slice(0, 50), aria: el.getAttribute("aria-label") || "", txt: (el.innerText || "").slice(0, 16) });
    });
    return r;
  });
  out.recon = controls;

  let sent = false;
  const inputSel = ["textarea", 'input[type="text"]', "input:not([type])", 'div[contenteditable="true"]'];
  let inputEl = null, matched = "";
  for (const s of inputSel) {
    const els = await page.locator(s).all();
    for (const e of els) { if (await e.isVisible().catch(() => false)) { inputEl = e; matched = s; break; } }
    if (inputEl) break;
  }
  out.send.matchedInput = matched;
  if (inputEl) {
    await inputEl.click().catch(() => {});
    await inputEl.type("你好，请为我写一段关于春天的小散文。", { delay: 8 });
    const sendBtn = page.locator('button[aria-label*="发送" i], button[aria-label*="send" i], button[type="submit"]').first();
    if (await sendBtn.isVisible().catch(() => false)) { await sendBtn.click(); sent = true; out.send.clicked = "button"; }
    if (!sent) { await inputEl.press("Enter"); sent = true; out.send.clicked = "Enter"; }
    if (!sent) { const t = page.locator("button", { hasText: /发送|send/i }).first(); if (await t.isVisible().catch(() => false)) { await t.click(); sent = true; out.send.clicked = "btn-text"; } }
  }
  out.send.sent = sent;

  const lenSeries = [], reasonCounts = [];
  for (let i = 0; i < 45; i++) {
    const snap = await page.evaluate((rm) => { const t = document.body.textContent || ""; return { len: t.length, reason: (t.split(rm).length - 1) }; }, REASON_MARKER);
    lenSeries.push(snap.len); reasonCounts.push(snap.reason);
    await page.waitForTimeout(200);
  }
  out.bug2.domLenSeries = lenSeries;
  out.bug2.distinctLenValues = [...new Set(lenSeries)].length;
  out.bug2.finalLen = lenSeries[lenSeries.length - 1];
  out.bug1.reasonMarkerCountsSeries = reasonCounts;
  out.bug1.maxReasonMarkerCount = Math.max(...reasonCounts);

  await Promise.all(pending);
  let msgChunks = [], thoughtChunks = [];
  for (const b of sseBodies) { const evs = parseSSE(b); for (const e of evs) (e.kind === "agent_thought_chunk" ? thoughtChunks : msgChunks).push(e.text); }
  out.bug2.sseMsgChunkCount = msgChunks.length;
  out.bug2.sseThoughtChunkCount = thoughtChunks.length;
  out.bug2.sseMsgChunkSizes = [...new Set(msgChunks.map((t) => t.length))].sort();
  out.bug2.sseReconstructedMsg = msgChunks.join("").includes(ANSWER_MARKER);
  out.bug2.sseReconstructedThought = thoughtChunks.join("").includes(REASON_MARKER);
  const finalText = await page.evaluate(() => document.body.textContent || "");
  out.bug2.finalHasAnswerMarker = finalText.includes(ANSWER_MARKER);
  out.bug1.finalReasonMarkerCount = (finalText.split(REASON_MARKER).length - 1);
  try { await page.screenshot({ path: "D:/AI/manju_agent/workbuddy_ui/tests/ui_v4.png", fullPage: false }); out.steps.push("screenshot saved"); } catch (e) { out.steps.push("screenshot err: " + e.message.slice(0, 60)); }
  await browser.close();
  const fs = require("fs");
  fs.writeFileSync("D:/AI/manju_agent/workbuddy_ui/tests/ui_v4_result.json", JSON.stringify(out, null, 2));
  console.log(JSON.stringify(out, null, 2));
})().catch((e) => { console.error("FATAL", e); process.exit(1); });

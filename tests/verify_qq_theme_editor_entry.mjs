/**
 * 验收：QQ 机器人管理页（8099 /qq-bridge）顶部「🎨 主题编辑器」入口
 *
 * 背景：自定义主题编辑器是 bridge（8080）自己挂的独立页面 /pic/theme-editor，
 * 此前管理页完全没有入口，用户只能靠记端口才找得到。本用例锁定该入口存在、
 * 指向正确、点击后目标页确实可用（防止"按钮有了但点了 404"这种假交付）。
 *
 * 运行：node tests/verify_qq_theme_editor_entry.mjs
 * 前置：8099 前端已 npm run build；bridge（8080）在跑（否则第 4/5 条断言失败）。
 */
import { chromium } from 'playwright';
import assert from 'node:assert/strict';

const PAGE_URL = 'http://127.0.0.1:8099/qq-bridge';
const BRIDGE = 'http://127.0.0.1:8080';
const EDITOR_URL = BRIDGE + '/pic/theme-editor';
const EXE = process.env.PW_CHROME || undefined;

let browser;
const errors = [];
try {
  browser = await chromium.launch({
    ...(EXE ? { executablePath: EXE } : {}),
    headless: true,
    args: ['--no-sandbox', '--disable-gpu'],
  });
  const ctx = await browser.newContext({ viewport: { width: 1600, height: 950 } });
  const page = await ctx.newPage();
  page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message));

  await page.goto(PAGE_URL, { waitUntil: 'domcontentloaded', timeout: 30000 });
  await page.waitForSelector('.qq-bar', { timeout: 20000 });
  await page.waitForTimeout(1500); // 等 /api/qq/status 与 /api/pic/themes 回包

  // 1) 入口按钮存在且可见
  const btn = page.locator('.qq-bar button:has-text("主题编辑器")');
  assert.equal(await btn.count(), 1, '顶部应恰好有 1 个「主题编辑器」按钮');
  assert.ok(await btn.isVisible(), '「主题编辑器」按钮应可见');

  // 2) 悬浮说明点明用途与当前生效主题（无自定义主题时提示内置）
  const title = (await btn.getAttribute('title')) || '';
  assert.ok(title.includes('自绘图片主题编辑器'), 'title 应说明用途，实际：' + title);
  assert.ok(title.includes('neon') || title.includes('当前自定义主题'),
    'title 应体现当前主题态（内置 neon/light 或自定义主题名），实际：' + title);

  // 3) 点击后新开页，且目标正是 bridge 的编辑器地址
  const [popup] = await Promise.all([
    ctx.waitForEvent('page', { timeout: 15000 }),
    btn.click(),
  ]);
  await popup.waitForLoadState('domcontentloaded', { timeout: 15000 }).catch(() => {});
  const popped = popup.url();
  assert.ok(
    popped.replace(/\/$/, '') === EDITOR_URL,
    `应打开 ${EDITOR_URL}，实际：${popped}`,
  );

  // 4) 目标页不是 404/错误页（编辑器是 bridge 直接吐的 HTML，含主题编辑相关关键字）
  const body = (await popup.content()) || '';
  assert.ok(body.length > 2000, '编辑器页面内容过短，疑似错误页，len=' + body.length);
  assert.ok(
    /theme|主题|palette|color/i.test(body),
    '编辑器页面内容未包含主题/配色相关关键字，疑似 404',
  );
  await popup.close();

  // 5) 编辑器依赖的主题接口可用（列表 + 激活态 + 内置预设）
  const r = await page.request.get(BRIDGE + '/api/pic/themes');
  assert.equal(r.status(), 200, '/api/pic/themes 应 200，实际 ' + r.status());
  const j = await r.json();
  assert.equal(j.ok, true, '/api/pic/themes ok 应为 true');
  assert.ok(Array.isArray(j.themes), 'themes 应为数组');
  assert.ok(Array.isArray(j.presets) && j.presets.length >= 2, 'presets 至少含 neon/light');
  assert.ok(typeof j.active === 'string', 'active 应为字符串（无自定义主题时为 ""）');

  assert.equal(errors.length, 0, '页面不应有 JS 错误：' + errors.join(' | '));

  console.log('QQ_THEME_EDITOR_ENTRY_OK');
  console.log(`  按钮 title : ${title}`);
  console.log(`  打开地址   : ${popped}`);
  console.log(`  自定义主题 : ${j.themes.map((t) => t.name).join(', ') || '（无）'}`);
  console.log(`  当前激活   : ${j.active || '（内置）'}`);
} catch (e) {
  console.error('QQ_THEME_EDITOR_ENTRY_FAIL:', e.message);
  if (errors.length) console.error('JS errors:', errors.join(' | '));
  process.exitCode = 1;
} finally {
  if (browser) await browser.close().catch(() => {});
}

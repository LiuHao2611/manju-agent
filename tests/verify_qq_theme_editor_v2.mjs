/**
 * 验收：QQ 主题编辑器 v2（2026-09-07 重构）
 *
 * 上一版的问题：17 个色块平铺、只能调颜色、删除用原生 confirm。
 * 本用例锁定重构后的关键能力：分组控件 / 形状参数真实影响出图 / 四模板预览 /
 * 从图片取色 / 撤销重做 / 自研确认弹窗（不出现原生 confirm）/ 保存并应用。
 *
 * 运行：node tests/verify_qq_theme_editor_v2.mjs
 * 前置：bridge 8080 已启动（.\start_bridge.ps1）
 */
import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import zlib from 'node:zlib';

const BASE = 'http://127.0.0.1:8080';
const PAGE = BASE + '/pic/theme-editor';
const TEST_THEME = 'e2e_layout_theme';
const EXE = process.env.PW_CHROME || undefined;

/* ---- 最小 PNG 编码器（纯色图，给「从图片取色」上传用，避免引入图形库）---- */
const CRC_TABLE = (() => {
  const t = new Int32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    t[n] = c;
  }
  return t;
})();
function crc32(buf) {
  let c = -1;
  for (let i = 0; i < buf.length; i++) c = CRC_TABLE[(c ^ buf[i]) & 0xff] ^ (c >>> 8);
  return (c ^ -1) >>> 0;
}
function chunk(type, data) {
  const len = Buffer.alloc(4); len.writeUInt32BE(data.length);
  const td = Buffer.concat([Buffer.from(type, 'ascii'), data]);
  const crc = Buffer.alloc(4); crc.writeUInt32BE(crc32(td));
  return Buffer.concat([len, td, crc]);
}
function makePng(w, h, [r, g, b]) {
  const raw = Buffer.alloc((w * 3 + 1) * h);
  let o = 0;
  for (let y = 0; y < h; y++) { raw[o++] = 0; for (let x = 0; x < w; x++) { raw[o++] = r; raw[o++] = g; raw[o++] = b; } }
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 2;
  return Buffer.concat([
    Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]),
    chunk('IHDR', ihdr), chunk('IDAT', zlib.deflateSync(raw)), chunk('IEND', Buffer.alloc(0)),
  ]);
}

let browser;
const errors = [];
try {
  browser = await chromium.launch({
    ...(EXE ? { executablePath: EXE } : {}),
    headless: true, args: ['--no-sandbox', '--disable-gpu'],
  });
  const ctx = await browser.newContext({ viewport: { width: 1600, height: 950 } });
  const page = await ctx.newPage();
  page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message));
  page.on('console', (m) => { if (m.type() === 'error') errors.push('CONSOLE: ' + m.text()); });
  // 原生弹窗一旦出现即判失败（项目铁律：禁用 window.confirm/alert/prompt）
  let nativeDialog = '';
  page.on('dialog', async (d) => { nativeDialog = d.type() + ': ' + d.message(); await d.dismiss(); });

  await page.goto(PAGE, { waitUntil: 'domcontentloaded', timeout: 30000 });
  await page.waitForSelector('.preset-card', { timeout: 20000 });
  await page.waitForTimeout(1200);

  /* 1) 结构：预设墙 / 模板 tabs / 分组 / 形状参数 */
  const presets = await page.locator('.preset-card').count();
  assert.equal(presets, 2, '应有两个内置预设（neon / light），实际 ' + presets);

  const tabs = await page.locator('#pvTabs button').allInnerTexts();
  assert.equal(tabs.length, 4, '应有四个预览模板页签，实际 ' + tabs.join('/'));

  const groupTitles = await page.locator('.grp > header > span:first-child').allInnerTexts();
  assert.ok(groupTitles.includes('主色'), '颜色应按分组渲染（需含「主色」），实际：' + groupTitles.join('/'));

  const layRows = await page.locator('.lrow').count();
  assert.equal(layRows, 16, '形状/排版参数应为 16 项（含 5 个装饰字段 + 4 个图片资源字段），实际 ' + layRows);
  const gradSeg = await page.locator('.lrow[data-k="grad_dir"] .seg button').count();
  assert.equal(gradSeg, 3, '渐变方向应有 3 个选项，实际 ' + gradSeg);
  // 装饰字段应已暴露（背景图案枚举 + 双线描边布尔开关）
  assert.ok(await page.locator('.lrow[data-k="bg_pattern"] .seg button').count() >= 2, '背景图案应暴露为枚举控件');
  assert.ok(await page.locator('.lrow[data-k="double_border"] button.mini').count() === 1, '双线描边应暴露为布尔开关');

  /* 2) 预览指纹工具（对 PNG 字节做哈希，判断图是否真的变了） */
  const fp = () => page.evaluate(async () => {
    const img = document.getElementById('preview');
    const r = await fetch(img.src);
    const buf = new Uint8Array(await r.arrayBuffer());
    let h = 0;
    for (let i = 0; i < buf.length; i++) h = (h * 31 + buf[i]) >>> 0;
    return h;
  });

  /* 3) 形状参数真的改变出图：拖圆角 */
  const before = await fp();
  await page.$eval('.lrow[data-k="radius"] input[type=range]', (el) => {
    el.value = 40; el.dispatchEvent(new Event('input', { bubbles: true }));
  });
  await page.waitForTimeout(1000);
  const afterRadius = await fp();
  assert.notEqual(afterRadius, before, '改「卡片圆角」后预览图应变化（参数没接到渲染层）');

  /* 3.5) 装饰层真的改变出图：双线描边开关 + 背景图案 */
  const beforeDeco = await fp();
  await page.locator('.lrow[data-k="double_border"] button.mini').click();
  await page.waitForTimeout(900);
  const afterDouble = await fp();
  assert.notEqual(afterDouble, beforeDeco, '开启「双线描边」后预览图应变化（装饰未接入渲染层）');

  const bgBtns = page.locator('.lrow[data-k="bg_pattern"] .seg button');
  const bgCount = await bgBtns.count();
  assert.ok(bgCount >= 2, '背景图案应有多个选项，实际 ' + bgCount);
  await bgBtns.nth(1).click();   // 第二个选项（非 none，如点阵）
  await page.waitForTimeout(900);
  const afterPattern = await fp();
  assert.notEqual(afterPattern, afterDouble, '切换「背景图案」后预览图应变化（装饰未接入渲染层）');

  /* 4) 切模板 → 预览图变化 */
  await page.locator('#pvTabs button', { hasText: '菜单' }).click();
  await page.waitForTimeout(1000);
  const afterTpl = await fp();
  assert.notEqual(afterTpl, afterRadius, '切换预览模板后图片应变化');

  /* 5) 改色 + 撤销 */
  const accentSel = 'input.clr[data-key="accent"]';
  const accentBefore = await page.inputValue(accentSel);
  await page.$eval(accentSel, (el) => {
    el.value = '#FF0000'; el.dispatchEvent(new Event('input', { bubbles: true }));
  });
  await page.waitForTimeout(700);
  assert.equal(await page.inputValue(accentSel), '#FF0000', '色值输入应即时生效');
  assert.ok(!(await page.locator('#undoBtn').isDisabled()), '改动后「撤销」应可用');
  await page.locator('#undoBtn').click();
  await page.waitForTimeout(500);
  assert.equal(await page.inputValue(accentSel), accentBefore, '撤销应恢复原色值，实际 ' + (await page.inputValue(accentSel)));

  /* 6) 从图片取色 + 智能填充 */
  await page.setInputFiles('#fileImg', {
    name: 'swatch.png', mimeType: 'image/png', buffer: makePng(48, 48, [0x2f, 0x6f, 0xed]),
  });
  await page.waitForSelector('#picked i', { timeout: 15000 });
  const picked = await page.locator('#picked i').count();
  assert.ok(picked >= 1, '应提取出主色色板，实际 ' + picked);
  assert.ok(await page.locator('#smartBtn').isVisible(), '取色后应出现「智能填充」按钮');
  const beforeFill = await page.inputValue(accentSel);
  await page.locator('#smartBtn').click();
  await page.waitForTimeout(900);
  assert.notEqual(await page.inputValue(accentSel), beforeFill, '智能填充应改写主色');

  /* 7) 保存 → 激活 */
  await page.fill('#name', TEST_THEME);
  await page.locator('#saveBtn').click();
  await page.waitForTimeout(900);
  const toastText = await page.locator('#toast').innerText();
  assert.ok(toastText.includes('已保存'), '保存后应有成功提示，实际：' + toastText);

  await page.locator('#applyBtn').click();
  await page.waitForTimeout(900);
  const chip = await page.locator('#activeChip').innerText();
  assert.ok(chip.includes(TEST_THEME), '应用后顶部应显示已激活主题，实际：' + chip);

  /* 8) 删除走自研确认（不是原生 confirm） */
  assert.equal(nativeDialog, '', '不应出现浏览器原生弹窗，实际：' + nativeDialog);
  await page.locator('#deleteBtn').click();
  await page.waitForTimeout(400);
  assert.ok(await page.locator('#mask.show').isVisible(), '删除应先弹自研确认框');
  await page.locator('#mCancel').click();
  await page.waitForTimeout(400);
  const stillThere = await page.evaluate(async (n) => {
    const r = await fetch('/api/pic/themes/' + n);
    return r.status;
  }, TEST_THEME);
  assert.equal(stillThere, 200, '取消删除后主题应仍然存在');

  assert.equal(errors.length, 0, '页面不应有 JS 错误：' + errors.join(' | '));

  console.log('QQ_THEME_EDITOR_V2_OK');
  console.log(`  分组     : ${groupTitles.join(' / ')}`);
  console.log(`  模板页签 : ${tabs.join(' / ')}`);
  console.log(`  形状参数 : ${layRows} 项（圆角改动已被渲染层接收）`);
  console.log(`  取色     : 提取 ${picked} 个主色，智能填充生效`);
  console.log(`  激活主题 : ${chip}`);
} catch (e) {
  console.error('QQ_THEME_EDITOR_V2_FAIL:', e.message);
  if (errors.length) console.error('JS errors:', errors.join(' | '));
  process.exitCode = 1;
} finally {
  try {
    await fetch(BASE + '/api/pic/themes/' + TEST_THEME, { method: 'DELETE' });
    await fetch(BASE + '/api/pic/themes/deactivate', { method: 'POST' });
  } catch { /* 清理失败不掩盖主结果 */ }
  if (browser) await browser.close().catch(() => {});
}

/**
 * 验收：QQ 主题编辑器「非纯色填充」改造
 *
 * 1. 预览模板 tab 显示中文（攻略卡 / 硬件卡），不再出现英文 guide / hw
 * 2. 控件区出现「背景填充」分组，含「卡片底填充」三种类型（纯色/渐变/图片），且分组名不与颜色组重复
 * 3. 选「渐变」→ 渐变类型/渐变角度 出现；选「纯色」→ 消失（无关字段不干扰）
 * 4. 选「图片」→ 图片上传入口 + 适配/不透明度/裁切 出现
 * 5. 上传图片后取景框出现，拖动取景框 → 裁切 X 变化 → 预览图变化
 * 6. 不透明度拉到 0 → 预览图变化（降质量生效）
 *
 * 运行：cd D:\AI\manju_agent && node tests/verify_theme_fill_editor.mjs
 * 退出码 0=通过，1=失败（机器判定）。
 */
import { chromium } from 'playwright';
import fs from 'fs';
import path from 'path';

const URL = 'http://127.0.0.1:8080/pic/theme-editor';
const FIXTURE = path.join(process.env.TEMP || '.', 'manju_card_fixture.png');

const checks = [];
function ok(name, cond, extra = '') {
  checks.push({ name, pass: !!cond, extra });
  console.log(`${cond ? 'PASS' : 'FAIL'}  ${name}${extra ? '  — ' + extra : ''}`);
}

const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
const page = await ctx.newPage();
const errors = [];
page.on('pageerror', e => errors.push(String(e)));
page.on('console', m => { if (m.type() === 'error') errors.push('console: ' + m.text()); });

const shot = async () => await page.locator('#pvStage img, #pvImg, #preview').first().screenshot();
const fillRow = () => page.locator('.lrow[data-k="card_fill_type"]');
const pickType = async (label) => {
  await fillRow().locator('.seg button', { hasText: label }).click();
  await page.waitForTimeout(700);
};
const vis = async k => await page.locator(`.lrow[data-k="${k}"]`).count();

try {
  await page.goto(URL, { waitUntil: 'networkidle', timeout: 60000 });
  await page.waitForSelector('#pvTabs button', { timeout: 30000 });

  // ---- 1. 模板 tab 中文 ----
  const tabTexts = await page.$$eval('#pvTabs button', els => els.map(e => e.textContent.trim()));
  ok('预览 tab 全部有中文', tabTexts.every(t => /[一-龥]/.test(t)), tabTexts.join(' / '));
  ok('tab 不再出现英文 guide/hw',
    !tabTexts.includes('guide') && !tabTexts.includes('hw'), tabTexts.join(' / '));
  ok('tab 含「攻略卡」「硬件卡」',
    tabTexts.includes('攻略卡') && tabTexts.includes('硬件卡'));

  // ---- 2. 分组不重名 + 卡片底填充 ----
  const grpTitles = await page.$$eval('.grp > header > span:first-child',
    els => els.map(e => e.textContent.trim()));
  const dup = grpTitles.filter((t, i) => grpTitles.indexOf(t) !== i);
  ok('控件分组标题无重复（背景 vs 背景填充）', dup.length === 0,
    dup.length ? '重复：' + dup.join(',') : grpTitles.join(' / '));
  ok('存在「背景填充」分组', grpTitles.includes('背景填充'), grpTitles.join(' / '));
  ok('存在「卡片底填充」控件', await fillRow().count() === 1);
  const opts = await fillRow().locator('.seg button').allTextContents();
  ok('填充类型含 纯色/渐变/图片',
    ['纯色', '渐变', '图片'].every(o => opts.includes(o)), opts.join(','));

  // ---- 3/4. 类型联动显隐 ----
  await pickType('纯色');
  ok('纯色时隐藏「渐变角度」', await vis('card_gradient_angle') === 0);
  ok('纯色时隐藏「图片适配」', await vis('card_image_fit') === 0);
  ok('纯色时仍显示图片上传入口', await vis('card_image') === 1);

  await pickType('渐变');
  ok('切渐变后出现「渐变类型」', await vis('card_gradient_kind') === 1);
  ok('切渐变后出现「渐变角度」', await vis('card_gradient_angle') === 1);
  ok('切渐变后隐藏「图片适配」', await vis('card_image_fit') === 0);

  await pickType('图片');
  ok('切图片后出现「图片适配」', await vis('card_image_fit') === 1);
  ok('切图片后出现「图片不透明度」', await vis('card_image_opacity') === 1);
  ok('切图片后出现「裁切 X」', await vis('card_image_crop_x') === 1);
  ok('切图片后隐藏「渐变角度」', await vis('card_gradient_angle') === 0);

  // ---- 5. 上传图片 → 取景框 → 拖动改裁切 ----
  ok('fixture 存在（先跑 _gen_fixture）', fs.existsSync(FIXTURE), FIXTURE);
  if (fs.existsSync(FIXTURE)) {
    await page.setInputFiles('.lrow[data-k="card_image"] input[type=file]', FIXTURE);
    await page.waitForTimeout(2500);
    ok('上传后取景框出现', await page.locator('.lrow[data-k="card_image"] .crop-box').count() === 1);

    const val = k => page.locator(`.lrow[data-k="card_image_${k}"] .val`).textContent();
    const box = page.locator('.lrow[data-k="card_image"] .crop-box');

    // 先拖右下角把手缩小裁切框。
    // 注意：默认裁切框 = 100%（整图），此时平移范围是 100-100=0，拖不动是**正确**的——
    // 必须先缩小才有的移（这也是提示文案写「先缩小再拖动」的原因）。
    const w0 = await val('crop_w');
    let bb = await box.boundingBox();
    if (bb) {
      const hx = bb.x + bb.width - 7, hy = bb.y + bb.height - 7;
      await page.mouse.move(hx, hy);
      await page.mouse.down();
      await page.mouse.move(hx - Math.round(bb.width * 0.45), hy - Math.round(bb.height * 0.3), { steps: 8 });
      await page.mouse.up();
      await page.waitForTimeout(700);
    }
    const w1 = await val('crop_w');
    ok('拖把手缩小裁切宽', w0 !== w1, `${w0} → ${w1}`);

    // 缩小后再拖动取景框 → crop_x 应变化
    const x0 = await val('crop_x');
    bb = await box.boundingBox();
    if (bb) {
      await page.mouse.move(bb.x + bb.width / 2, bb.y + bb.height / 2);
      await page.mouse.down();
      await page.mouse.move(bb.x + bb.width / 2 + 24, bb.y + bb.height / 2 + 8, { steps: 6 });
      await page.mouse.up();
      await page.waitForTimeout(700);
    }
    const x1 = await val('crop_x');
    ok('缩小后拖动取景框改变裁切 X', x0 !== x1, `${x0} → ${x1}`);

    // 不透明度拉到 0 → 预览应该变（图片消失，露出底色）
    const imgOn = await shot();
    const opRow = page.locator('.lrow[data-k="card_image_opacity"]');
    await opRow.locator('input[type=range]').fill('0');
    await page.waitForTimeout(1600);
    const imgOff = await shot();
    ok('不透明度 0 后预览变化', !imgOn.equals(imgOff),
      `on=${imgOn.length}B off=${imgOff.length}B`);
    await opRow.locator('input[type=range]').fill('100');
    await page.waitForTimeout(1200);
  }

  // ---- 预览随填充类型变化 ----
  await pickType('纯色');
  const solidShot = await shot();
  await pickType('渐变');
  const gradShot = await shot();
  ok('切渐变后预览图变化（非纯色生效）', !solidShot.equals(gradShot),
    `solid=${solidShot.length}B grad=${gradShot.length}B`);

  // ---- 6. 无 JS 报错 ----
  ok('页面无 JS 报错', errors.length === 0, errors.slice(0, 3).join(' | '));

  await page.screenshot({ path: '../qq_bridge/tests/_shot_theme_fill.png' });
} catch (e) {
  ok('脚本执行未抛异常', false, String(e).slice(0, 300));
} finally {
  await browser.close();
}

const failed = checks.filter(c => !c.pass);
console.log(`\n${checks.length - failed.length}/${checks.length} 通过`);
if (failed.length) {
  console.log('FAILED: ' + failed.map(f => f.name).join(', '));
  process.exit(1);
}
console.log('THEME_FILL_EDITOR_OK');

/**
 * 验收：文字样式（docs/文字样式功能设计.md §7.2）
 * 1. 「文字样式」分组出现，4 角色行 × B/I/U/S/描边+描边色
 * 2. 标题加粗 → 按钮状态切换 + 预览变化
 * 3. 描边 + 描边色 → 预览变化
 * 4. 字体下拉可选 → 选中后预览变化
 * 5. 保存 → 重载 → 样式字段往返不丢
 * 6. 撤销可回退
 * 运行：cd D:\AI\manju_agent && node tests/verify_text_style.mjs
 *
 * 健壮性：开头取消激活 + 删残留测试主题，避免上轮运行留下的激活主题
 * （含样式）被加载导致 toggle 方向反、所有断言假失败。
 */
import { chromium } from 'playwright';

const URL = 'http://127.0.0.1:8080/pic/theme-editor';
const checks = [];
const ok = (name, cond, extra = '') => {
  checks.push({ name, pass: !!cond });
  console.log(`${cond ? 'PASS' : 'FAIL'}  ${name}${extra ? '  — ' + extra : ''}`);
};

const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
const pg = await ctx.newPage();
const errs = [];
pg.on('pageerror', e => errs.push(String(e)));

const previewShot = () => pg.locator('#preview').screenshot();
const titleBtn = (k) => pg.locator('.srow').first().locator(`.st-btn[title="${k}"]`);

try {
  await pg.goto(URL, { waitUntil: 'networkidle', timeout: 60000 });
  await pg.waitForSelector('#pvTabs button', { timeout: 30000 });
  await pg.waitForTimeout(1500);

  // 清理历史残留：取消激活 + 删测试主题，避免加载到含样式的激活主题
  await pg.evaluate(() => fetch('/api/pic/themes/deactivate', { method: 'POST' }));
  await pg.evaluate(() => fetch('/api/pic/themes/tscheck', { method: 'DELETE' }));
  await pg.reload({ waitUntil: 'networkidle' });
  await pg.waitForTimeout(1500);

  // 1) 分组与控件
  const grpTitles = await pg.$$eval('.grp > header > span:first-child', els => els.map(e => e.textContent.trim()));
  ok('「文字样式」分组出现', grpTitles.includes('文字样式'), grpTitles.join('/'));
  ok('4 角色 × 5 按钮 = 20 个', (await pg.$$eval('.srow .st-btn', els => els.length)) === 20);
  ok('4 个描边色输入框', (await pg.$$eval('.srow .clr', els => els.length)) === 4);
  ok('字体下拉存在', (await pg.locator('.font-sel').count()) === 1);
  ok('字体下拉有候选项', (await pg.locator('.font-sel option').count()) > 5);

  // 2) 加粗（基于 S.layout 真值断言，不依赖初始 class 字符串——
  //    styleRow 按钮的 class 仅由 onclick 的 toggle 维护，程序化 setLayout 不刷新视觉，
  //    但点击时 toggle 读 S.layout 当前值，故 class 始终 == S.layout 布尔，重载后同步）
  const v0 = await pg.evaluate(() => S.layout.title_bold);
  await titleBtn('加粗').click();
  await pg.waitForTimeout(1600);
  const v1 = await pg.evaluate(() => S.layout.title_bold);
  const klass = await titleBtn('加粗').getAttribute('class');
  ok('加粗切换 S.layout 状态', v0 !== v1, `${v0} → ${v1}`);
  ok('按钮视觉跟随 S.layout', klass.includes('on') === !!v1);
  const sPre = await previewShot();
  await titleBtn('加粗').click();          // 关回去
  await pg.waitForTimeout(1500);
  const sPost = await previewShot();
  ok('加粗预览变化', !sPre.equals(sPost));

  // 3) 描边 + 描边色（先确保描边开，再改色）
  await pg.evaluate(() => setLayout('title_stroke', true));
  await pg.waitForTimeout(1400);
  const s2 = await previewShot();
  await pg.evaluate(() => setLayoutColor('title_stroke_color', '#FFFFFF'));
  await pg.waitForTimeout(1400);
  const s3 = await previewShot();
  ok('描边色改白生效', !s2.equals(s3));

  // 4) 字体切换
  const fam = await pg.evaluate(() => {
    const sel = document.querySelector('.font-sel');
    const opts = [...sel.options].map(o => o.value).filter(Boolean);
    return opts.length ? opts[opts.length - 1] : '';
  });
  ok('有可选字体族', !!fam, fam);
  if (fam) {
    const s4 = await previewShot();
    await pg.selectOption('.font-sel', fam);
    await pg.waitForTimeout(1800);
    const s5 = await previewShot();
    ok('换字体生效', !s4.equals(s5));
  }

  // 5) 保存 → 重载往返（显式设确定值）
  await pg.evaluate(() => {
    setLayout('title_bold', true);
    setLayout('title_stroke', true);
    setLayoutColor('title_stroke_color', '#FFFFFF');
  });
  const famSaved = await pg.evaluate(() => {
    const sel = document.querySelector('.font-sel');
    const opts = [...sel.options].map(o => o.value).filter(Boolean);
    return opts.length ? opts[opts.length - 1] : '';
  });
  if (famSaved) { await pg.selectOption('.font-sel', famSaved); await pg.waitForTimeout(400); }
  const name = 'tscheck_' + Date.now();
  await pg.fill('#name', name);
  await pg.click('#saveBtn');
  await pg.waitForTimeout(900);
  await pg.reload({ waitUntil: 'networkidle' });
  await pg.waitForTimeout(1500);
  const st = await pg.evaluate(() => ({
    bold: S.layout.title_bold, stroke: S.layout.title_stroke,
    sc: S.layout.title_stroke_color, fam: S.layout.font_family,
  }));
  ok('样式字段保存/加载往返不丢',
    st.bold === true && st.stroke === true && st.sc === '#FFFFFF' && st.fam === famSaved,
    JSON.stringify(st) + ' expect fam=' + famSaved);
  await pg.evaluate(n => fetch('/api/pic/themes/' + encodeURIComponent(n), { method: 'DELETE' }), name);
  await pg.evaluate(() => fetch('/api/pic/themes/deactivate', { method: 'POST' }));

  // 6) 撤销（重载后 bold=true → 点一次变 false → Ctrl+Z 回 true）
  const beforeU = await pg.evaluate(() => S.layout.title_bold);
  await titleBtn('加粗').click();
  await pg.waitForTimeout(700);
  await pg.keyboard.press('Control+z');
  await pg.waitForTimeout(500);
  const afterU = await pg.evaluate(() => S.layout.title_bold);
  ok('撤销回退样式改动', afterU === true, `before=${beforeU} after=${afterU}`);

  ok('全程无 JS 报错', errs.length === 0, errs.slice(0, 2).join(' | '));
  await pg.screenshot({ path: '../qq_bridge/tests/_shot_text_style.png' });
} catch (e) {
  ok('脚本未抛异常', false, String(e).slice(0, 300));
} finally {
  await browser.close();
}

const failed = checks.filter(c => !c.pass);
console.log(`\n${checks.length - failed.length}/${checks.length} 通过`);
if (failed.length) { console.log('FAILED: ' + failed.map(f => f.n).join(', ')); process.exit(1); }
console.log('TEXT_STYLE_OK');

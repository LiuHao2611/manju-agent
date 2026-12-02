/** 新会话真实发送路径：首页 → 输入 → Enter，抓 /_acp 全量网络 + console。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const fs = require('fs');
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1440, height: 920 } })).newPage();
  const rows = []; const logs = [];
  const t0 = Date.now(); const ts = () => ((Date.now() - t0) / 1000).toFixed(1) + 's';
  p.on('console', m => logs.push(ts() + ' ' + m.type() + ': ' + m.text().slice(0, 400)));
  p.on('pageerror', e => logs.push(ts() + ' PAGEERROR: ' + String(e).slice(0, 400)));
  p.on('request', r => { if (r.url().includes('/_acp/')) rows.push(`${ts()} REQ ${r.method()} ${(r.postData() || '').slice(0, 220)}`); });
  p.on('response', async r => {
    const u = r.url();
    if (u.includes('/_acp/') && r.request().method() === 'POST') {
      let body = ''; try { body = (await r.text()).slice(0, 260); } catch (e) { body = '<x>'; }
      rows.push(`${ts()} RES POST status=${r.status()} ct=${r.headers()['content-type']} body=${body}`);
    } else if (u.includes('/_acp/')) {
      rows.push(`${ts()} RES GET status=${r.status()} ct=${r.headers()['content-type']}`);
    }
  });
  p.on('requestfailed', r => { if (r.url().includes('/_acp/')) rows.push(`${ts()} FAIL ${r.method()} ${(r.failure() || {}).errorText}`); });

  await p.goto('http://127.0.0.1:8900/', { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(6000);
  const ed = await p.$('[contenteditable="true"]');
  if (!ed) { console.log('NO COMPOSER'); await b.close(); return; }
  await ed.click();
  const text = '用大约120字解释瑞利散射，为什么天空是蓝色的。' + Date.now().toString(36);
  await p.keyboard.type(text, { delay: 6 });
  await p.waitForTimeout(300);
  await p.keyboard.press('Enter');
  console.log('已按 Enter 发送');
  await p.waitForTimeout(40000);

  const out = ['=== /_acp 网络 ===', ...rows, '', '=== console(关键) ===',
    ...logs.filter(l => /error|warn|blocked|history-not-ready|createNewSession|Session config|session\/prompt|initialize|Adapter|ConversationStarter/i.test(l)).slice(0, 50)];
  fs.writeFileSync('ui_init2.txt', out.join('\n'), 'utf8');
  console.log(out.join('\n').slice(0, 9000));
  await b.close();
})();

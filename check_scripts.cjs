const fs = require('fs');
const path = require('path');
const dir = 'd:\\AI\\manju_agent\\src\\modules\\t2i\\components';
for (const f of fs.readdirSync(dir).filter(x => x.endsWith('.vue'))) {
  const t = fs.readFileSync(path.join(dir, f), 'utf8');
  const m = t.match(/<script setup>([\s\S]*?)<\/script>/);
  console.log('---', f, '---');
  console.log(m ? m[1].trim() : 'no script');
}

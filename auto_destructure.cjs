const fs = require('fs');
const path = require('path');

const useT2iPath = 'd:\\AI\\manju_agent\\src\\modules\\t2i\\composables\\useT2i.js';
const compDir = 'd:\\AI\\manju_agent\\src\\modules\\t2i\\components';

// 提取 useT2i 变量名
const useText = fs.readFileSync(useT2iPath, 'utf8');
const start = useText.lastIndexOf('__t2iInstance = {');
const end = useText.lastIndexOf('return __t2iInstance');
const block = useText.slice(start, end);
const lines = block.split(/\r?\n/);
const t2iVars = new Set();
for (const line of lines) {
  const t = line.trim();
  if (!t || t.startsWith('//')) continue;
  const m = t.match(/^([a-zA-Z_$][a-zA-Z0-9_$]*),?$/);
  if (m) t2iVars.add(m[1]);
}

function extractTopLevelIds(expr) {
  const ids = new Set();
  const noStrings = expr.replace(/'[^']*'|"[^"]*"/g, '');
  const tokens = noStrings.match(/[a-zA-Z_$][a-zA-Z0-9_$]*/g) || [];
  for (const id of tokens) {
    if (t2iVars.has(id)) ids.add(id);
  }
  return ids;
}

for (const file of fs.readdirSync(compDir).filter(f => f.endsWith('.vue'))) {
  const filePath = path.join(compDir, file);
  const text = fs.readFileSync(filePath, 'utf8');
  const templateMatch = text.match(/<template>([\s\S]*?)<\/template>/);
  if (!templateMatch) continue;
  const template = templateMatch[1];

  const vars = new Set();

  for (const m of template.matchAll(/v-model(?:\.\w+)?="([^"]+)"/g)) {
    for (const id of extractTopLevelIds(m[1])) vars.add(id);
  }
  for (const m of template.matchAll(/:[a-zA-Z0-9-]+="([^"]+)"/g)) {
    for (const id of extractTopLevelIds(m[1])) vars.add(id);
  }
  for (const m of template.matchAll(/@[a-zA-Z0-9-]+="([^"]+)"/g)) {
    const expr = m[1];
    const statements = expr.split(';');
    for (const stmt of statements) {
      for (const id of extractTopLevelIds(stmt.trim())) vars.add(id);
    }
  }
  for (const m of template.matchAll(/\{\{([^}]+)\}\}/g)) {
    for (const id of extractTopLevelIds(m[1])) vars.add(id);
  }
  for (const m of template.matchAll(/v-(?:if|show|else-if)="([^"]+)"/g)) {
    for (const id of extractTopLevelIds(m[1])) vars.add(id);
  }
  for (const m of template.matchAll(/v-for="[^"]+\s+in\s+([^"]+)"/g)) {
    for (const id of extractTopLevelIds(m[1])) vars.add(id);
  }

  const varList = [...vars].sort();
  const destructure = varList.length ? `const { ${varList.join(', ')} } = t2i` : '';
  const newScript = `<script setup>\nimport { useT2i } from '../composables/useT2i.js'\nconst t2i = useT2i()\n${destructure}\n</script>`;

  const newText = text.replace(/<script setup>[\s\S]*?<\/script>/, newScript);
  fs.writeFileSync(filePath, newText, 'utf8');
  console.log(file, 'vars:', varList.length);
}

console.log('done');

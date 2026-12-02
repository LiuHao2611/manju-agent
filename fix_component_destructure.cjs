const fs = require('fs');
const path = require('path');

const compDir = 'd:\\AI\\manju_agent\\src\\modules\\t2i\\components';
const files = fs.readdirSync(compDir).filter(f => f.endsWith('.vue'));

for (const file of files) {
  const filePath = path.join(compDir, file);
  const text = fs.readFileSync(filePath, 'utf8');
  const templateMatch = text.match(/<template>([\s\S]*?)<\/template>/);
  if (!templateMatch) continue;
  const template = templateMatch[1];

  // 提取可能的变量名：t2i.xxx, v-model="xxx", :xxx="xxx", @click="xxx(...)"
  const identifiers = new Set();
  // t2i.xxx
  const t2iMatches = template.matchAll(/t2i\.([a-zA-Z_$][a-zA-Z0-9_$]*)/g);
  for (const m of t2iMatches) identifiers.add(m[1]);
  // v-model="xxx"
  const vModelMatches = template.matchAll(/v-model(?:\.\w+)?="([a-zA-Z_$][a-zA-Z0-9_$]*)/g);
  for (const m of vModelMatches) identifiers.add(m[1]);
  // :prop="xxx" 或 @event="xxx"
  const bindMatches = template.matchAll(/(?:\:|@)[a-zA-Z-]+="([a-zA-Z_$][a-zA-Z0-9_$]*)/g);
  for (const m of bindMatches) identifiers.add(m[1]);
  // {{ xxx }}
  const exprMatches = template.matchAll(/\{\{([^}]+)\}\}/g);
  for (const m of exprMatches) {
    const expr = m[1];
    const ids = expr.match(/[a-zA-Z_$][a-zA-Z0-9_$]*/g) || [];
    for (const id of ids) identifiers.add(id);
  }
  // @event="xxx(...)"
  const eventMatches = template.matchAll(/@\w+="([a-zA-Z_$][a-zA-Z0-9_$]*)\(/g);
  for (const m of eventMatches) identifiers.add(m[1]);

  // 过滤掉 JS 关键字和字面量
  const keywords = new Set(['true', 'false', 'null', 'undefined', 'if', 'else', 'for', 'in', 'of', 'return', 'function', 'const', 'let', 'var']);
  const vars = [...identifiers].filter(id => !keywords.has(id) && !/^\d/.test(id));

  // 生成解构
  const destructure = vars.length ? `const { ${vars.join(', ')} } = t2i` : '';
  const newScript = `<script setup>\nimport { useT2i } from '../composables/useT2i.js'\nconst t2i = useT2i()\n${destructure}\n</script>`;

  const newText = text.replace(/<script setup>[\s\S]*?<\/script>/, newScript);
  fs.writeFileSync(filePath, newText, 'utf8');
  console.log(file, 'vars:', vars.length);
}

console.log('done');

const fs = require('fs');
const path = 'd:\\AI\\manju_agent\\src\\modules\\t2i\\composables\\useT2i.js';
let text = fs.readFileSync(path, 'utf8');

// 找到所有 import 语句（在函数内部的缩进 import）
const lines = text.split(/\r?\n/);
const imports = [];
const otherLines = [];
let inImports = false;
let importEnd = false;

for (const line of lines) {
  if (line.startsWith('  import ') || line.startsWith('  import\t')) {
    imports.push(line.trimStart());
    inImports = true;
  } else if (inImports && (line.trim() === '' || line.startsWith('  import '))) {
    if (line.startsWith('  import ')) {
      imports.push(line.trimStart());
    } else {
      otherLines.push(line);
    }
  } else {
    inImports = false;
    otherLines.push(line);
  }
}

// 重新组合：imports + 其他
const newText = imports.join('\n') + '\n' + otherLines.join('\n');
fs.writeFileSync(path, newText, 'utf8');
console.log('imports moved to top');

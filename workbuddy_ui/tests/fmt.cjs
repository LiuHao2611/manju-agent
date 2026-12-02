const fs = require('fs');
let s = fs.readFileSync('tests/_transport.txt', 'utf8');
s = s.replace(/;(?=[a-zA-z_$(])/g, ';\n');
s = s.replace(/\{/g, '{\n');
s = s.replace(/\}/g, '}\n');
fs.writeFileSync('tests/_transport_pretty.txt', s);
console.log('ok');

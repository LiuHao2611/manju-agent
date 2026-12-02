const fs = require('fs');
const path = require('path');

const srcPath = 'd:\\AI\\manju_agent\\src\\components\\Txt2Img.vue.bak';
const outDir = 'd:\\AI\\manju_agent\\src\\modules\\t2i\\.extract';

const text = fs.readFileSync(srcPath, 'utf8');
const styleStart = text.indexOf('<style scoped>');
const styleEnd = text.lastIndexOf('</style>');

if (styleStart !== -1 && styleEnd !== -1) {
  const content = text.slice(styleStart + '<style scoped>'.length, styleEnd).trim();
  fs.writeFileSync(path.join(outDir, 'style.css'), content, 'utf8');
  console.log('style.css written, lines:', content.split(/\r?\n/).length);
} else {
  console.log('style not found');
}

const fs = require('fs');
const path = require('path');

const srcPath = 'd:\\AI\\manju_agent\\src\\components\\Txt2Img.vue';
const outDir = 'd:\\AI\\manju_agent\\src\\modules\\t2i\\.extract';

const text = fs.readFileSync(srcPath, 'utf8');

const templateStart = text.indexOf('<template>');
const templateEnd = text.lastIndexOf('</template>');
const styleStart = text.indexOf('<style scoped>');
const styleEnd = text.lastIndexOf('</style>');
const scriptStart = text.indexOf('<script setup>');
const scriptEnd = text.lastIndexOf('</script>');

fs.mkdirSync(outDir, { recursive: true });

if (templateStart !== -1 && templateEnd !== -1) {
  const content = text.slice(templateStart + '<template>'.length, templateEnd).trim();
  fs.writeFileSync(path.join(outDir, 'template.html'), content, 'utf8');
  console.log('template.html written, lines:', content.split(/\r?\n/).length);
}
if (styleStart !== -1 && styleEnd !== -1) {
  const content = text.slice(styleStart + '<style scoped>'.length, styleEnd).trim();
  fs.writeFileSync(path.join(outDir, 'style.css'), content, 'utf8');
  console.log('style.css written, lines:', content.split(/\r?\n/).length);
}
if (scriptStart !== -1 && scriptEnd !== -1) {
  const content = text.slice(scriptStart + '<script setup>'.length, scriptEnd).trim();
  fs.writeFileSync(path.join(outDir, 'script.js'), content, 'utf8');
  console.log('script.js written, lines:', content.split(/\r?\n/).length);
}

console.log('done');

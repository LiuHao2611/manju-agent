
import { parse, compileScript, compileTemplate } from '@vue/compiler-sfc'
import fs from 'fs'
const file = 'D:/AI/manju_agent/src/components/QQTaskCenter.vue'
const src = fs.readFileSync(file, 'utf-8')
const { descriptor, errors } = parse(src, { filename: file })
if (errors.length) { console.log('PARSE ERRORS:'); errors.forEach(e => console.log('  ' + e.message)); process.exit(1) }
try {
  const script = compileScript(descriptor, { id: 'qqtc', inlineTemplate: false })
  const tpl = compileTemplate({
    source: descriptor.template.content,
    filename: file,
    id: 'qqtc',
    compilerOptions: { bindingMetadata: script.bindings },
  })
  const terr = tpl.errors || []
  if (terr.length) { console.log('TEMPLATE ERRORS:'); terr.forEach(e => console.log('  ' + (e.message||e))); process.exit(1) }
  console.log('SFC_OK  (script + template compiled clean)')
} catch (e) {
  console.log('COMPILE THROW:', e.message); process.exit(1)
}

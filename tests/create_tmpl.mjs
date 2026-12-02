// 创建两个「导入的」自定义 ComfyUI 工作流模板（mode=custom），用于验收 i2i 模板下拉排序/记忆。
// 仅用于测试，验收后由 verify 脚本清理（DELETE）。
import { writeFileSync } from 'fs'

const BASE = 'http://127.0.0.1:8099'
const wf = {
  '1': { class_type: 'LoadImage', inputs: { image: '', crop: 'disabled' } },
  '2': { class_type: 'SaveImage', inputs: { images: ['1', 0] } },
}
const tmpls = [
  { name: 'Alpha模板', category: '测试' },
  { name: 'Zeta模板', category: '测试' },
]
const created = []
for (const t of tmpls) {
  const body = { ...t, mode: 'custom', workflow: wf }
  const r = await fetch(BASE + '/api/v1/t2i/templates', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  const j = await r.json()
  const id = j?.data?.template?.id || j?.template?.id
  created.push({ name: t.name, id })
  console.log('CREATE', t.name, '->', id, JSON.stringify(j).slice(0, 120))
}
writeFileSync('tests/_tmpl_created.json', JSON.stringify(created, null, 2))
console.log('CREATED_DONE', JSON.stringify(created))

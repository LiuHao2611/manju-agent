// 验证：创意工坊「技能包（.zip / .skill）导入」解析器（src/modules/creative/skillImport.js）
// 覆盖真实失败场景（用户报「技能包内未找到 SKILL.md 文件」）的修复：
//   ① 标准：任意层级 SKILL.md（含文件夹包裹的包）→ 成功
//   ② 非标准命名回退：包内只有 instructions.md / skill.json → 仍能解析
//   ③ Windows 反斜杠分隔符（folder\SKILL.md）→ 成功
//   ④ 真无入口文件（只有 notes.txt）→ 报错且列出包内实际文件（不再黑盒）
//   ⑤ 回归：单文件 .md 与 .skill 扩展名
// 断言全部机器判定；非零退出码代表失败。
import { File } from 'node:buffer'
import JSZip from 'jszip'
import { parseSkillFile } from '../src/modules/creative/skillImport.js'

function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }

const FM = (name, desc) => `---
name: ${name}
description: ${desc}
scopes: image
---
技能指令正文：按用户需求执行。
`

async function zipBytes(files) {
  const z = new JSZip()
  for (const [p, c] of Object.entries(files)) z.file(p, c)
  return await z.generateAsync({ type: 'uint8array' })
}

// 构造「条目名含反斜杠」的真实 zip：先用 / 生成，再对文件名做等长字节替换。
async function backslashZipBytes(name, content) {
  const bytes = await zipBytes({ [name]: content })
  const enc = new TextEncoder()
  const from = enc.encode(name)
  const to = enc.encode(name.replace(/\//g, '\\'))
  assert(from.length === to.length, '反斜杠替换必须等长')
  const out = bytes.slice()
  for (let i = 0; i + from.length <= out.length; i++) {
    let hit = true
    for (let j = 0; j < from.length; j++) if (out[i + j] !== from[j]) { hit = false; break }
    if (hit) { out.set(to, i); i += from.length - 1 }
  }
  const probe = await JSZip.loadAsync(out)
  const hadBackslash = Object.keys(probe.files).some((k) => k.includes('\\'))
  return { bytes: out, hadBackslash }
}

async function main() {
  // ① 标准：文件夹包裹的 SKILL.md
  {
    const b = await zipBytes({ 'my-skill/SKILL.md': FM('zip-nested-skill', '嵌套标准包') })
    const d = await parseSkillFile(new File([b], 'my-skill.zip'))
    assert(d.name === 'zip-nested-skill', '嵌套 SKILL.md 应解析出 name，实际：' + d.name)
    assert(d.systemExtra.includes('技能指令正文'), '应解析出指令正文')
    assert(d.scopes.includes('image'), 'scopes 应解析为 image')
  }

  // ② 非标准命名：instructions.md（无 SKILL.md）
  {
    const b = await zipBytes({ 'docs/instructions.md': FM('zip-renamed-skill', '异名 md 回退') })
    const d = await parseSkillFile(new File([b], 'renamed.zip'))
    assert(d.name === 'zip-renamed-skill', 'instructions.md 应作为回退入口，实际：' + d.name)
  }

  // ②b 只有 skill.json 清单
  {
    const b = await zipBytes({
      'skill.json': JSON.stringify({ name: 'zip-json-skill', description: 'JSON 清单', instructions: '执行。' }),
    })
    const d = await parseSkillFile(new File([b], 'jsononly.zip'))
    assert(d.name === 'zip-json-skill', 'skill.json 应作为回退入口，实际：' + d.name)
  }

  // ③ Windows 反斜杠分隔符
  {
    const { bytes, hadBackslash } = await backslashZipBytes('folder/SKILL.md', FM('zip-backslash-skill', '反斜杠'))
    const d = await parseSkillFile(new File([bytes], 'backslash.zip'))
    assert(d.name === 'zip-backslash-skill', '反斜杠分隔符应被归一化，实际：' + d.name)
    console.log('  （反斜杠条目真实存在：' + hadBackslash + '）')
  }

  // ④ 真无入口文件：报错并列出实际内容
  {
    const b = await zipBytes({ 'notes.txt': 'just notes', 'data/x.bin': 'x' })
    let err = null
    try { await parseSkillFile(new File([b], 'noentry.zip')) } catch (e) { err = e }
    assert(err, '无 SKILL.md 的包应抛错')
    assert(/未找到 SKILL\.md/.test(err.message), '错误应含「未找到 SKILL.md」，实际：' + err.message)
    assert(err.message.includes('notes.txt'), '错误应列出包内实际文件 notes.txt，实际：' + err.message)
  }

  // ④b 损坏的 zip 应给出「压缩包解析失败」而非黑盒
  {
    let err = null
    try { await parseSkillFile(new File([new Uint8Array([1, 2, 3, 4])], 'broken.zip')) } catch (e) { err = e }
    assert(err && /压缩包解析失败/.test(err.message), '损坏 zip 应提示解析失败，实际：' + (err && err.message))
  }

  // ⑤ 回归：单文件 .md / .skill 扩展名
  {
    const d = await parseSkillFile(new File([FM('zip-plain-md', '单文件')], 'plain.md'))
    assert(d.name === 'zip-plain-md', '单文件 .md 应正常解析，实际：' + d.name)
  }
  {
    const b = await zipBytes({ 'SKILL.md': FM('zip-dot-skill', '.skill 包') })
    const d = await parseSkillFile(new File([b], 'pkg.skill'))
    assert(d.name === 'zip-dot-skill', '.skill 扩展名应按 zip 解析，实际：' + d.name)
  }

  console.log('SKILL_ZIP_IMPORT_OK')
}

main().catch((e) => {
  console.error('SKILL_ZIP_IMPORT_FAIL:', e.message)
  process.exitCode = 1
})

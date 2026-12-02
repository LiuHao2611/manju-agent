// scripts/build_lexicon.mjs
// 把《创意工坊·基础词库 v2》Markdown 解析为前端可直接 import 的结构化词库。
// 用法：node scripts/build_lexicon.mjs
// 词库更新后重跑本脚本即可，无需手改前端数据文件。
import fs from 'fs'
import path from 'path'

const SRC = 'D:/AI/md/创意工坊_基础词库v2.md'
const OUT = 'src/data/creativeLexicon.js'

const md = fs.readFileSync(SRC, 'utf8')
const lines = md.split(/\r?\n/)

const groups = []
let curGroup = null
let curSub = null

// 一级域：## 一、画风（Style）—— 150+  或  ## 〇、画质基础词（放提示词开头，决定精度）
// 要求编号前缀，以排除附录（## 附：Danbooru... / ## 词库统计）等非词库章节
const RE_GROUP = /^##\s+[〇一二三四五六七八九十百]+、(.+?)(?:（[^）]*）)?\s*(?:——.*)?$/
// 二级子分类：### 写实·摄影系
const RE_SUB = /^###\s+(.+)$/

function pushGroup(name) {
  curGroup = { group: name, subs: [] }
  groups.push(curGroup)
  curSub = null
}

function pushSub(name) {
  if (!curGroup) pushGroup('未分类')
  curSub = { sub: name, items: [] }
  curGroup.subs.push(curSub)
}

function curItems() {
  if (!curGroup) pushGroup('未分类')
  if (!curSub) pushSub('')
  return curSub.items
}

function parseEntry(raw) {
  const [zhRaw, enRaw = ''] = raw.split('|')
  if (!zhRaw || !enRaw) return null

  let en = enRaw.trim()
  let zh = zhRaw.trim()

  // ⭐ 高频标记
  const hot = /⭐/.test(en) || /⭐/.test(zh)
  en = en.replace(/⭐/g, '')
  zh = zh.replace(/⭐/g, '')

  // 〔负面〕/〔负面轻〕/〔按需〕 负向标记
  const neg = /〔[^〕]*负面[^〕]*〕/.test(en) || /〔[^〕]*负面[^〕]*〕/.test(zh)
  en = en.replace(/〔[^〕]*〕/g, '')
  zh = zh.replace(/〔[^〕]*〕/g, '')

  // 英文后的中文备注，如 （真实感）→ 作为 note 保留
  let note = ''
  const m = en.match(/（([^）]*)）/)
  if (m) {
    note = m[1]
    en = en.replace(/（[^）]*）/g, '')
  }

  en = en.trim()
  zh = zh.trim()
  if (!zh || !en) return null
  return { zh, en, hot, neg, note: note || undefined }
}

for (const line of lines) {
  const t = line.trim()
  if (!t) continue
  if (t.startsWith('#')) {
    const gm = t.match(RE_GROUP)
    if (gm) {
      pushGroup(gm[1].trim())
      continue
    }
    const sm = t.match(RE_SUB)
    if (sm) {
      pushSub(sm[1].trim())
      continue
    }
    continue // 文档标题 (# ...) 与附录分隔
  }
  if (t.startsWith('|') || t.startsWith('>') || t.startsWith('---')) continue

  // 词条行：按 / 切分，但英文里可能含 /（如 7/10 body、3:7 side part）
  // 策略：先按 / 切，凡不含 | 的片段视为上一条被误切，合并回去。
  const parts = t.split('/')
  const entries = []
  for (const p of parts) {
    const s = p.trim()
    if (!s) continue
    if (s.includes('|')) entries.push(s)
    else if (entries.length) entries[entries.length - 1] += '/' + s
  }
  for (const e of entries) {
    const it = parseEntry(e)
    if (it) curItems().push(it)
  }
}

const total = groups.reduce((n, g) => n + g.subs.reduce((m, s) => m + s.items.length, 0), 0)

const header = `// src/data/creativeLexicon.js
// 自动生成，请勿手改。由 scripts/build_lexicon.mjs 从《创意工坊·基础词库 v2》解析而来。
// 词库更新后重跑：node scripts/build_lexicon.mjs
// 结构：[{ group, subs: [{ sub, items: [{ zh, en, hot, neg, note }] }] }]
// 共 ${groups.length} 个域 / ${total} 条词条

`

const body = 'export const LEXICON = ' + JSON.stringify(groups, null, 2) + '\n\nexport default LEXICON\n'

fs.mkdirSync(path.dirname(OUT), { recursive: true })
fs.writeFileSync(OUT, header + body, 'utf8')

console.log(`解析完成：${groups.length} 个域 / ${total} 条词条 -> ${OUT}`)
for (const g of groups) {
  const n = g.subs.reduce((m, s) => m + s.items.length, 0)
  console.log(`  ${g.group.padEnd(12)} ${String(n).padStart(4)} 词  (${g.subs.length} 个子分类)`)
}

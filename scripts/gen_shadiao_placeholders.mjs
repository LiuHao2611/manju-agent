// 沙雕动画模块 · 占位素材 SVG 生成器（单一来源：src/data/shadiaoAssets.js）
// 生成到 frontend/public/shadiao-assets/<分类>/sd_<id>.svg，供素材卡缩略图渲染。
// V0.2 清洗入库时以真实 CC0 素材替换；本脚本可复跑（幂等覆盖）。
import { mkdirSync, writeFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { SHADIAO_ASSETS, SHADIAO_CATEGORIES, SHADIAO_CAT_COLORS } from '../src/data/shadiaoAssets.js'

const __dirname = dirname(fileURLToPath(import.meta.url))
const outRoot = join(__dirname, '..', 'frontend', 'public', 'shadiao-assets')

const CAT_ICON = {}
SHADIAO_CATEGORIES.forEach((c) => { CAT_ICON[c.key] = c.icon })

function esc(s) {
  return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
}

function svgFor(asset) {
  const w = asset.width || 512
  const h = asset.height || 512
  const color = SHADIAO_CAT_COLORS[asset.category] || '#9aa5b5'
  const icon = CAT_ICON[asset.category] || '🧃'
  const name = asset.name.length > 14 ? asset.name.slice(0, 14) + '…' : asset.name
  const fs = Math.min(96, Math.max(34, w / 8))
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">
  <rect width="100%" height="100%" fill="${color}" opacity="0.22"/>
  <rect width="96%" height="96%" x="2%" y="2%" rx="18" fill="none" stroke="${color}" stroke-width="5" opacity="0.8"/>
  <text x="50%" y="42%" font-size="${fs}" text-anchor="middle" dominant-baseline="middle">${icon}</text>
  <text x="50%" y="64%" font-size="${Math.max(14, Math.round(w / 30))}" text-anchor="middle" fill="#ffffff" font-family="'PingFang SC','Microsoft YaHei',sans-serif" font-weight="600">${esc(name)}</text>
  <text x="50%" y="${h * 0.8}" font-size="${Math.max(11, Math.round(w / 42))}" text-anchor="middle" fill="rgba(255,255,255,0.75)" font-family="Consolas,monospace">${esc(asset.id)} · ${esc(asset.license)}</text>
  <text x="50%" y="${h * 0.9}" font-size="${Math.max(10, Math.round(w / 48))}" text-anchor="middle" fill="rgba(255,255,255,0.55)">V0.1 占位素材 · 待替换</text>
</svg>
`
}

let n = 0
for (const asset of SHADIAO_ASSETS) {
  if (!asset.file || !asset.file.endsWith('.svg')) continue
  const out = join(outRoot, asset.file)
  mkdirSync(dirname(out), { recursive: true })
  writeFileSync(out, svgFor(asset), 'utf8')
  n++
}
console.log(`generated ${n} placeholder svg -> ${outRoot}`)

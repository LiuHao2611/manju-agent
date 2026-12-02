// 构建后同步 public → dist
// vite emptyOutDir:false 时不会把 public 新增目录复制到 dist（parts_qb 等素材目录会 404），此脚本兜底全量覆盖
import { cpSync } from 'node:fs'

const from = 'frontend/public'
const to = 'frontend/dist'
cpSync(from, to, { recursive: true, force: true })
console.log('[sync-public]', from, '->', to, 'OK')

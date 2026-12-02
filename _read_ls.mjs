// 临时诊断：读前端 localStorage wn_settings 的 modelSettings.create，判断前端实际配置。
import { chromium } from 'playwright'

const EXE = 'D:/AI/.pw-browsers/chromium-1234/chrome-win64/chrome.exe'
const BASE = 'http://127.0.0.1:8099/'

const browser = await chromium.launch({ executablePath: EXE, headless: true, args: ['--no-sandbox', '--disable-gpu'] })
try {
  const page = await browser.newPage()
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 20000 })
  await page.waitForTimeout(1500)
  const raw = await page.evaluate(() => localStorage.getItem('wn_settings'))
  console.log('=== RAW wn_settings (len=' + (raw ? raw.length : 0) + ') ===')
  if (!raw) {
    console.log('(empty / null)')
  } else {
    try {
      const s = JSON.parse(raw)
      console.log('top-level keys:', Object.keys(s))
      console.log('modelSettings:', JSON.stringify(s.modelSettings, null, 2))
    } catch (e) {
      console.log('raw:', raw.slice(0, 2000))
    }
  }
} finally {
  await browser.close()
}

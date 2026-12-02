import asyncio
from playwright.async_api import async_playwright

BASE = 'http://127.0.0.1:8099'

async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_context(ignore_http_cache=True).new_page()
        errs = []
        pg.on('pageerror', lambda e: errs.append(str(e)))
        pg.on('console', lambda m: errs.append('CONSOLE:'+m.text) if m.type == 'error' else None)

        # 1) 创意工坊主页
        await pg.goto(BASE + '/creative', wait_until='networkidle')
        await pg.wait_for_timeout(1500)
        await pg.screenshot(path='docs/evidence/creative_main.png', full_page=False)
        title = await pg.title()
        print('TITLE=', title)
        # 统计可见 tab / 关键区块
        for sel in ['.wb-top', '.wb-left', '.wb-center', '.wb-right', '.wb-tabs', '.lib-groups']:
            n = await pg.locator(sel).count()
            print('sel', sel, 'count=', n)

        # 2) 打开一个会话看工作台
        libs = pg.locator('.wb-top .wb-btn', has_text='会话库')
        if await libs.count():
            await libs.first.click()
            await pg.wait_for_timeout(800)
            items = pg.locator('.lib-item')
            if await items.count():
                await items.first.click()
                await pg.wait_for_timeout(1500)
                await pg.screenshot(path='docs/evidence/creative_workbench.png', full_page=False)
                # 找成品区 / 思考流
                for sel in ['.think-list', '.wb-output', '.wb-canvas', '.rt-head']:
                    print('wb sel', sel, 'count=', await pg.locator(sel).count())

        print('PAGE_ERRORS=', len(errs))
        for e in errs[:20]:
            print('  ', e[:200])
        await b.close()

asyncio.run(main())

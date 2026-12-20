#!/usr/bin/env python3
"""網頁冒煙測試：中／英 × 桌機／手機，逐條路線打開，記錄 JS 錯誤並存截圖。

需要：pip install playwright && python -m playwright install chromium
用法：python test_page.py index.html [輸出資料夾]
"""
import asyncio, json, pathlib, re, sys
from playwright.async_api import async_playwright

html = pathlib.Path(sys.argv[1]).resolve()
out = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else 'test_shots'); out.mkdir(exist_ok=True)
data = json.loads(re.search(r'id="network-data" type="application/json">(.*?)</script>', html.read_text('utf-8'), re.S).group(1))
url = html.as_uri()


async def main():
    bad = 0
    async with async_playwright() as p:
        b = await p.chromium.launch()
        for w, h, dev in [(1280, 900, 'desktop'), (390, 844, 'mobile')]:
            for lang in ['zh', 'en']:
                ctx = await b.new_context(viewport={'width': w, 'height': h}, is_mobile=dev == 'mobile', has_touch=dev == 'mobile')
                pg = await ctx.new_page(); errs = []
                pg.on('pageerror', lambda e: errs.append(str(e)))
                await pg.goto(url)
                async def want_lang():                         # file:// 不保留 localStorage，用語言按鈕切換
                    if (await pg.evaluate("document.documentElement.lang")).startswith('zh') != (lang == 'zh'):
                        await pg.click('#lang')
                for view in ['route', 'stations', 'history'] + [l['id'] for l in data['lines']]:
                    await pg.goto(f'{url}#{view}'); await want_lang(); await pg.wait_for_timeout(150)
                    if view in ('route', 'stations', 'history') or view == data['lines'][0]['id']:
                        await pg.screenshot(path=str(out / f'{dev}_{lang}_{view}.png'), full_page=True)
                if data.get('history', {}).get('stages'):          # 動畫：播放一下、跳到中間一期
                    await pg.goto(f'{url}#history'); await want_lang(); await pg.click('#hPlay'); await pg.wait_for_timeout(1500)
                    await pg.evaluate("(()=>{const r=document.getElementById('hRange');r.value=Math.ceil(r.max/2);r.dispatchEvent(new Event('input'))})()")
                    await pg.wait_for_timeout(200); await pg.screenshot(path=str(out / f'{dev}_{lang}_history_mid.png'), full_page=True)
                await pg.goto(f'{url}#pids'); await want_lang(); await pg.wait_for_timeout(200)   # PIDS：每條線、兩種風格各走幾步
                for lid in [l['id'] for l in data['lines']]:
                    await pg.select_option('#pLine', lid)
                    for st in ('led', 'lcd'):
                        await pg.click(f'#pStyle button[data-v="{st}"]')
                        for _ in range(3):
                            if await pg.is_enabled('#pFwd'): await pg.click('#pFwd')
                await pg.select_option('#pLine', data['lines'][0]['id']); await pg.click('#pStyle button[data-v="led"]')
                await pg.screenshot(path=str(out / f'{dev}_{lang}_pids.png'), full_page=True)
                await pg.goto(f'{url}#route'); await want_lang(); await pg.click('#from'); await pg.click('#shTabs button[data-k=m]')
                await pg.wait_for_timeout(300); await pg.screenshot(path=str(out / f'{dev}_{lang}_map.png'))
                print(f'{dev:7} {lang}: {"OK" if not errs else errs}'); bad += len(errs)
                await ctx.close()
        await b.close()
    print(f'截圖在 {out}/'); sys.exit(1 if bad else 0)

asyncio.run(main())

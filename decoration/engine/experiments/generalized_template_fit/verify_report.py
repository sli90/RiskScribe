"""Headless browser QA of the local report; no API calls or web service."""
import asyncio
import argparse
import json
from pathlib import Path
from playwright.async_api import async_playwright

REPORT=Path(__file__).resolve().parents[2]/'outputs/generic_fit_20261123'


async def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,default=REPORT)
    args=parser.parse_args(); report=args.report.resolve()
    output=report/'qa'; output.mkdir(exist_ok=True)
    async with async_playwright() as p:
        browser=await p.chromium.launch()
        page=await browser.new_page(viewport=dict(width=1440,height=1000))
        errors=[]; page.on('pageerror',lambda e:errors.append(str(e)))
        await page.goto((report/'index.html').as_uri(),wait_until='load')
        for item in await page.locator('img').all(): await item.scroll_into_view_if_needed()
        await page.wait_for_function('Array.from(document.images).every(i=>i.complete && i.naturalWidth>0)')
        await page.evaluate('scrollTo(0,0)')
        images=await page.locator('img').count()
        await page.screenshot(path=str(output/'desktop.png'),full_page=True)
        await page.set_viewport_size(dict(width=390,height=844))
        await page.screenshot(path=str(output/'mobile.png'),full_page=True)
        overflow=await page.evaluate('document.documentElement.scrollWidth > innerWidth+1')
        assert not errors,errors
        assert not overflow,'Report overflows mobile width'
        audit=dict(status='passed',image_count=images,all_images_loaded=True,mobile_horizontal_overflow=False,
            page_errors=errors,remote_calls=0)
        (output/'browser_checks.json').write_text(json.dumps(audit,indent=2),encoding='utf-8')
        print(json.dumps(audit))
        await browser.close()


if __name__=='__main__': asyncio.run(main())

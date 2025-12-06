from playwright.sync_api import sync_playwright

source = 'https://www.ajio.com/jack-jones-casual-shirt'

try:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_default_navigation_timeout(20000)
        page.goto(source)
        # wait briefly
        page.wait_for_timeout(3000)
        # capture diagnostics
        try:
            page.screenshot(path='playwright_capture.png', full_page=True)
        except Exception as e:
            print('screenshot error', e)
        try:
            html = page.content()
            open('playwright_capture.html','w', encoding='utf-8').write(html)
        except Exception as e:
            print('html save error', e)
        og = page.query_selector('meta[property="og:image"]')
        if og:
            print('og-image:', og.get_attribute('content'))
        imgs = page.query_selector_all('img')
        print('image count on page:', len(imgs))
        for i,im in enumerate(imgs[:10]):
            src = im.get_attribute('src') or im.get_attribute('data-src')
            print(i, src)
        browser.close()
except Exception as e:
    print('playwright error:', repr(e))

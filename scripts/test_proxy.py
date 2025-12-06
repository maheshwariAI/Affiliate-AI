import httpx

DEALS_URL = 'http://127.0.0.1:8000/api/deals'

with httpx.Client(timeout=10.0) as client:
    r = client.get(DEALS_URL)
    print('deals status', r.status_code)
    if r.status_code != 200:
        print(r.text)
    else:
        deals = r.json()
        if not deals:
            print('no deals')
        else:
            first = deals[0]
            img = first.get('image_url')
            print('first image', img)
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
                'Accept': 'image/*',
                'Referer': 'https://www.flipkart.com/',
                'Origin': 'https://www.flipkart.com'
            }
            try:
                r2 = client.get(img, headers=headers, follow_redirects=True)
                print('direct fetch', r2.status_code, r2.headers.get('content-type'))
            except Exception as e:
                print('direct fetch error', e)

            # test via proxy
            import urllib.parse
            proxy_url = f"http://127.0.0.1:8000/api/image-proxy?url={urllib.parse.quote(img, safe='') }"
            try:
                rp = client.get(proxy_url, headers={'User-Agent':'test-agent'}, stream=True)
                print('proxy fetch', rp.status_code, rp.headers.get('content-type'))
            except Exception as e:
                print('proxy fetch error', e)

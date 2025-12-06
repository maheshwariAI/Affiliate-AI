import httpx

url = "https://assets.ajio.com/medias/sys_master/root/20230621/Yq5h/649282ebeebac147fcf4b5e5/-473Wx593H-medias-navy-casual-shirts-1170078641-navy-MODEL.jpg"

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    "Referer": "https://www.ajio.com/",
}

with httpx.Client(follow_redirects=True, timeout=15.0) as client:
    try:
        r = client.get(url, headers=headers)
        print('status:', r.status_code)
        print('content-type:', r.headers.get('content-type'))
        print('len:', len(r.content) if r.status_code==200 else 'n/a')
    except Exception as e:
        print('error:', e)

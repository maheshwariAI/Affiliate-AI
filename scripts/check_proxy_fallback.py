import httpx
from bs4 import BeautifulSoup
from urllib.parse import urljoin

asset = "https://assets.ajio.com/medias/sys_master/root/20230621/Yq5h/649282ebeebac147fcf4b5e5/-473Wx593H-medias-navy-casual-shirts-1170078641-navy-MODEL.jpg"
source = "https://www.ajio.com/jack-jones-casual-shirt"

headers = {'User-Agent':'Mozilla/5.0'}

with httpx.Client(follow_redirects=True, timeout=15.0) as c:
    # first try asset
    r = c.get(asset, headers=headers)
    print('asset status', r.status_code, 'ctype', r.headers.get('content-type'))
    if r.status_code != 200:
        # fetch source
        s = c.get(source, headers=headers)
        print('source status', s.status_code)
        if s.status_code == 200 and 'text/html' in s.headers.get('content-type',''):
            soup = BeautifulSoup(s.text, 'html.parser')
            og = soup.find('meta', property='og:image') or soup.find('meta', attrs={'name':'image'})
            if og and og.get('content'):
                candidate = og.get('content')
                if candidate.startswith('//'):
                    candidate = 'https:' + candidate
                if not candidate.startswith('http'):
                    candidate = urljoin(source, candidate)
                print('found og-image candidate:', candidate)
                rr = c.get(candidate, headers=headers)
                print('candidate fetch:', rr.status_code, rr.headers.get('content-type'))
            else:
                print('no og:image on source')
    else:
        print('asset fetched ok')

import httpx, urllib.parse
url='https://assets.ajio.com/medias/sys_master/root/20230621/Yq5h/649282ebeebac147fcf4b5e5/-473Wx593H-medias-beige-trousers-1170078641-beige-MODEL.jpg'
headers={'User-Agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36','Accept':'image/*','Referer':'https://www.ajio.com','Origin':'https://www.ajio.com'}
print('Direct fetch to Ajio:')
try:
    r=httpx.get(url,headers=headers,follow_redirects=True,timeout=15.0)
    print(' status', r.status_code)
    print(' content-type', r.headers.get('content-type'))
    print(' content-length', r.headers.get('content-length'))
    print(' first bytes', (r.content[:32] if r.status_code==200 else b''))
except Exception as e:
    print(' direct fetch error', e)

print('\nFetch via proxy:')
proxy_url='http://127.0.0.1:8000/api/image-proxy?url='+urllib.parse.quote(url,safe='')
try:
    rp=httpx.get(proxy_url,timeout=30)
    print(' proxy status', rp.status_code)
    print(' proxy content-type', rp.headers.get('content-type'))
    print(' proxy body snippet len', len(rp.content) if rp.content else 0)
    print(' proxy body snippet head bytes', rp.content[:64] if rp.content else b'')
except Exception as e:
    print(' proxy fetch error', e)

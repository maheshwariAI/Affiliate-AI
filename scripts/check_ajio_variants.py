import re
import httpx

orig = "https://assets.ajio.com/medias/sys_master/root/20230621/Yq5h/649282ebeebac147fcf4b5e5/-473Wx593H-medias-navy-casual-shirts-1170078641-navy-MODEL.jpg"


def generate_variants(u: str):
    variants = []
    if u.startswith('//'):
        variants.append('https:' + u)
    if '?' in u:
        variants.append(u.split('?', 1)[0])
    # Ajio medias variants
    if '/medias/' in u:
        parts = u.split('/medias/')
        if len(parts) == 2:
            fname = parts[1]
            fname2 = re.sub(r'^-?\d+Wx\d+H-?', '', fname)
            variants.append(parts[0] + '/medias/' + fname2)
            variants.append(parts[0] + '/medias/' + fname.replace('medias-', ''))
            variants.append(parts[0] + '/medias/' + fname.split('-', 1)[-1])
    if u.startswith('http://'):
        variants.append('https://' + u[len('http://'):])
    if u.startswith('https://'):
        variants.append('http://' + u[len('https://'):])
    v = re.sub(r'-\d+Wx\d+H-', '-', u)
    if v != u:
        variants.append(v)
    v2 = re.sub(r'-\d+Wx\d+H', '', u)
    if v2 != u:
        variants.append(v2)
    variants = [x.replace('--', '-') for x in variants if x]
    # unique
    out = []
    seen = set()
    for x in variants:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out

variants = generate_variants(orig)
print('Generated variants:')
for v in variants:
    print(' -', v)

headers = {
    'User-Agent': 'Mozilla/5.0',
    'Accept': 'image/*',
    'Referer': 'https://www.ajio.com/'
}

with httpx.Client(follow_redirects=True, timeout=15.0) as client:
    for v in variants:
        try:
            r = client.get(v, headers=headers)
            print(v, '->', r.status_code, r.headers.get('content-type'))
        except Exception as e:
            print(v, '-> error', e)

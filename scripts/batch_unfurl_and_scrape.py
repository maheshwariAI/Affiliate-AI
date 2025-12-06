import requests
from bs4 import BeautifulSoup
import re
import urllib.parse

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8"
}

def parse_price_from_text(text: str):
    if not text:
        return None
    m = re.search(r'₹\s*([0-9,]+(\.[0-9]+)?)', text)
    if not m:
        m = re.search(r'([0-9,]+)\s*INR', text, re.IGNORECASE)
    if m:
        try:
            num = m.group(1).replace(',', '')
            return float(num)
        except Exception:
            return None
    m = re.search(r'([0-9]{3,}(?:,[0-9]{2,})*)', text)
    if m:
        try:
            return float(m.group(1).replace(',', ''))
        except Exception:
            return None
    return None

def scrape_page_for_image_and_price(url: str):
    try:
        resp = requests.get(url, headers=headers, timeout=10)
    except Exception as e:
        return None, None, f"fetch error: {e}"

    if resp.status_code != 200:
        return None, None, f"status {resp.status_code}"

    html = resp.text
    soup = BeautifulSoup(html, 'html.parser')
    og = soup.find('meta', property='og:image')
    if og and og.get('content'):
        image = og.get('content')
    else:
        imgs = soup.find_all('img')
        image = None
        best = ''
        for im in imgs:
            src = im.get('src') or im.get('data-src') or ''
            if not src:
                continue
            score = 0
            if 'product' in src or 'images' in src or 'assets' in src:
                score += 2
            if len(src) > len(best):
                best = src
            if score > 0:
                image = src
        if not image:
            image = best or None

    text_blob = soup.get_text(separator=' ', strip=True)
    price = parse_price_from_text(text_blob)
    return image, price, None

def unfurl_url(url: str):
    try:
        r = requests.get(url, headers=headers, allow_redirects=True, timeout=15)
        return r.url, r.status_code
    except Exception as e:
        return None, f"error: {e}"

def main():
    shortlinks = [
        'https://fkrt.cc/hUhLLiU',
        'https://fkrt.cc/h6kEszt',
        'https://fkrt.cc/hkTpOgD',
        'https://fkrt.cc/hxP0XGK',
        'https://myntr.it/N9Gf319',
        'https://myntr.it/oxeVUMy',
        'https://myntr.it/0pPDWAp',
        'https://bit.ly/4pPcQ3t'
    ]

    for s in shortlinks:
        print('---')
        print('shortlink:', s)
        final, info = unfurl_url(s)
        print('final:', final, 'info:', info)
        if not final:
            continue
        image, price, err = scrape_page_for_image_and_price(final)
        print('image:', image)
        print('price:', price)
        if err:
            print('err:', err)

if __name__ == '__main__':
    main()

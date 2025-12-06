from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, StreamingResponse
from pydantic import BaseModel, HttpUrl
from typing import Optional, List, Dict
from datetime import datetime, timedelta
import uuid
import random
import string
import httpx
import requests
from bs4 import BeautifulSoup
import re
import os
import hashlib
import asyncio
import json
from pathlib import Path

# Optional Playwright import (best-effort, used when JS rendering required)
try:
    from playwright.sync_api import sync_playwright
    HAVE_PLAYWRIGHT = True
except Exception:
    HAVE_PLAYWRIGHT = False

app = FastAPI(title="IndiaDeals.in API")

# Simple on-disk cache for proxied images
CACHE_DIR = Path(os.path.join(os.getcwd(), 'image_cache'))
CACHE_META = CACHE_DIR / 'meta.json'
_retry_queue = asyncio.Queue()

def cache_key_for_url(url: str) -> str:
    h = hashlib.sha1(url.encode('utf-8')).hexdigest()
    return h

def cache_path_for_key(key: str) -> Path:
    return CACHE_DIR / (key + '.bin')

def cache_meta_path_for_key(key: str) -> Path:
    return CACHE_DIR / (key + '.json')

def cache_put(url: str, content: bytes, content_type: str):
    try:
        key = cache_key_for_url(url)
        p = cache_path_for_key(key)
        p.write_bytes(content)
        meta = {'url': url, 'content_type': content_type, 'timestamp': datetime.now().isoformat()}
        cache_meta_path_for_key(key).write_text(json.dumps(meta))
        return p
    except Exception as e:
        print('[cache_put] error', e)
        return None

def cache_get(url: str):
    try:
        key = cache_key_for_url(url)
        p = cache_path_for_key(key)
        if p.exists():
            meta_p = cache_meta_path_for_key(key)
            meta = {}
            if meta_p.exists():
                try:
                    meta = json.loads(meta_p.read_text())
                except Exception:
                    meta = {}
            return {'path': str(p), 'meta': meta}
    except Exception as e:
        print('[cache_get] error', e)
    return None

async def image_retry_worker():
    """Background worker that retries failed image fetches enqueued into _retry_queue."""
    print('[retry_worker] starting')
    while True:
        try:
            item = await _retry_queue.get()
            if not item:
                await asyncio.sleep(1)
                continue
            url = item.get('url')
            source = item.get('source')
            attempts = item.get('attempts', 0)
            print(f'[retry_worker] retrying {url} attempt {attempts+1}')
            try:
                with httpx.Client(follow_redirects=True, timeout=15.0) as c:
                    r = c.get(url, headers={'User-Agent':'Mozilla/5.0'})
                    if r.status_code == 200 and r.headers.get('content-type','').startswith('image'):
                        cache_put(url, r.content, r.headers.get('content-type','image/jpeg'))
                        print('[retry_worker] cached', url)
                        continue
            except Exception as e:
                print('[retry_worker] fetch error', e)

            # If still failing and we have a source and Playwright, try rendering
            if source and HAVE_PLAYWRIGHT:
                try:
                    from playwright.sync_api import sync_playwright
                    with sync_playwright() as p:
                        browser = p.chromium.launch(headless=True)
                        context = browser.new_context(user_agent='Mozilla/5.0')
                        page = context.new_page()
                        captured = None
                        def on_response(resp):
                            nonlocal captured
                            ct = resp.headers.get('content-type','')
                            if ct.startswith('image'):
                                try:
                                    b = resp.body()
                                    if b and len(b) > 512:
                                        captured = (b, ct)
                                except Exception:
                                    pass
                        page.on('response', on_response)
                        try:
                            page.goto(source, wait_until='networkidle', timeout=15000)
                            page.wait_for_timeout(1000)
                        except Exception:
                            pass
                        if captured:
                            cache_put(url, captured[0], captured[1])
                            print('[retry_worker] playwright cached for', url)
                        try:
                            context.close()
                            browser.close()
                        except Exception:
                            pass
                except Exception as e:
                    print('[retry_worker] playwright error', e)

            # if not resolved, and attempts < 3, re-enqueue with backoff
            attempts = attempts + 1
            if attempts < 3:
                await asyncio.sleep(2 ** attempts)
                await _retry_queue.put({'url': url, 'source': source, 'attempts': attempts})
            _retry_queue.task_done()
        except Exception as e:
            print('[retry_worker] loop error', e)
            await asyncio.sleep(1)

# CORS for Angular frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:4200"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ============ MODELS ============
class Product(BaseModel):
    id: str
    title: str
    site: str
    url: str
    current_price: float
    image_url: str
    category: str
    avg_price_30d: float
    drop_percent: float
    tracked_since: str
    rating: float
    reviews_count: int
    pros: list[str]
    cons: list[str]

class TrackProductRequest(BaseModel):
    url: str
    site: str

class ShortLinkRequest(BaseModel):
    target_url: str

class ShortLinkResponse(BaseModel):
    code: str
    short_url: str
    target_url: str

class PriceHistory(BaseModel):
    date: str
    price: float

# ============ IN-MEMORY STORAGE ============
products_db: Dict[str, Product] = {}
price_history_db: Dict[str, List[PriceHistory]] = {}
short_links_db: Dict[str, str] = {}

# ============ MOCK DATA - REAL INDIAN PRODUCTS ============
def generate_mock_products():
    """Generate dynamic deals with randomized prices and offers"""
    
    # Product pool with pros/cons
    product_pool = [
        # AMAZON
        {
            "title": "Sony WH-1000XM5 Wireless Noise Cancelling Headphones",
            "site": "amazon",
            "url": "https://www.amazon.in/dp/B0B8J6VW5K",
            "base_price": 29999.0,
            "image_url": "https://m.media-amazon.com/images/I/61vFO3741SL._SL1500_.jpg",
            "category": "Electronics",
            "rating": 4.6,
            "reviews": 25430,
            "pros": ["Industry-leading ANC", "30hr battery life", "Premium build quality", "Multipoint connectivity"],
            "cons": ["Expensive", "No IP rating", "Limited EQ customization"]
        },
        {
            "title": "Apple iPhone 16 (128 GB) - Black",
            "site": "amazon",
            "url": "https://www.amazon.in/dp/B0DGHK3N7Q",
            "base_price": 79900.0,
            "image_url": "https://m.media-amazon.com/images/I/71v2jVh6nIL._SL1500_.jpg",
            "category": "Electronics",
            "rating": 4.7,
            "reviews": 18234,
            "pros": ["A18 Bionic chip", "Dynamic Island", "Excellent cameras", "Long software support"],
            "cons": ["60Hz display", "No charger included", "Lightning port still"]
        },
        {
            "title": "boAt Airdopes 141 Bluetooth TWS Earbuds",
            "site": "amazon",
            "url": "https://www.amazon.in/dp/B08R9YWVFC",
            "base_price": 1499.0,
            "image_url": "https://m.media-amazon.com/images/I/61K+qojXG7L._SL1500_.jpg",
            "category": "Electronics",
            "rating": 4.2,
            "reviews": 89456,
            "pros": ["Affordable price", "Good battery life", "IPX4 water resistant", "Bass-heavy sound"],
            "cons": ["Average call quality", "Plastic build", "No ANC"]
        },
        {
            "title": "Fire-Boltt Ninja Call Pro Plus Smartwatch",
            "site": "amazon",
            "url": "https://www.amazon.in/dp/B0C7X8Y9Z1",
            "base_price": 2999.0,
            "image_url": "https://m.media-amazon.com/images/I/61ZuL8JblsL._SL1500_.jpg",
            "category": "Wearables",
            "rating": 4.0,
            "reviews": 12456,
            "pros": ["Large display", "Bluetooth calling", "Multiple sports modes", "Good battery"],
            "cons": ["Basic features", "Inaccurate tracking", "Cheap build quality"]
        },
        # FLIPKART
        {
            "title": "Samsung Galaxy S24 5G (Marble Gray, 256 GB)",
            "site": "flipkart",
            "url": "https://www.flipkart.com/samsung-galaxy-s24-5g",
            "base_price": 79999.0,
            "image_url": "https://rukminim2.flixcart.com/image/416/416/xif0q/mobile/d/h/q/galaxy-s24-5g-sm-s921bztcins-samsung-original-imagxgbwfcgkzyxb.jpeg",
            "category": "Mobiles",
            "rating": 4.5,
            "reviews": 8934,
            "pros": ["Compact design", "Excellent display", "7 years updates", "Fast charging"],
            "cons": ["Small battery", "Gets warm", "Expensive in India"]
        },
        {
            "title": "Mi 108 cm (43 inch) Ultra HD (4K) LED Smart Android TV",
            "site": "flipkart",
            "url": "https://www.flipkart.com/mi-tv-43-inch-4k",
            "base_price": 29999.0,
            "image_url": "https://rukminim2.flixcart.com/image/416/416/xif0q/television/g/d/s/-original-imahfz4z5rvspjpt.jpeg",
            "category": "Electronics",
            "rating": 4.3,
            "reviews": 45678,
            "pros": ["4K resolution", "Android TV", "Good picture quality", "Affordable"],
            "cons": ["Average sound", "Bloatware", "Remote quality poor"]
        },
        {
            "title": "HP 15s AMD Ryzen 5 Thin and Light Laptop",
            "site": "flipkart",
            "url": "https://www.flipkart.com/hp-15s-ryzen-5-laptop",
            "base_price": 49990.0,
            "image_url": "https://rukminim2.flixcart.com/image/416/416/xif0q/computer/w/6/2/-original-imahfcfgavjvepuz.jpeg",
            "category": "Computers",
            "rating": 4.4,
            "reviews": 23456,
            "pros": ["Ryzen 5 5500U", "16GB RAM", "Lightweight", "Good battery life"],
            "cons": ["No backlit keyboard", "Average display", "Plastic build"]
        },
        {
            "title": "OnePlus Nord CE 3 Lite 5G (Pastel Lime, 8GB RAM)",
            "site": "flipkart",
            "url": "https://www.flipkart.com/oneplus-nord-ce3-lite",
            "base_price": 19999.0,
            "image_url": "https://rukminim2.flixcart.com/image/416/416/xif0q/mobile/p/z/h/nord-ce-3-lite-5g-cph2467-oneplus-original-imagrgvzfzhyqyzr.jpeg",
            "category": "Mobiles",
            "rating": 4.3,
            "reviews": 15678,
            "pros": ["108MP camera", "67W fast charging", "5000mAh battery", "Clean OxygenOS"],
            "cons": ["LCD display", "Average processor", "No stereo speakers"]
        },
        # MYNTRA
        {
            "title": "Nike Air Max 270 React Running Shoes",
            "site": "myntra",
            "url": "https://www.myntra.com/sports-shoes/nike/air-max-270",
            "base_price": 12995.0,
            "image_url": "https://assets.myntassets.com/h_720,q_90,w_540/v1/assets/images/13321892/2021/1/27/d4c1c0ec-7a4a-4f7e-b8a8-9c5b5d5e5d5e1611728542324-Nike-Men-Sports-Shoes-1611728541057-1.jpg",
            "category": "Footwear",
            "rating": 4.5,
            "reviews": 3456,
            "pros": ["Max Air cushioning", "Stylish design", "Comfortable fit", "Durable outsole"],
            "cons": ["Expensive", "Heavy for running", "Limited color options"]
        },
        {
            "title": "Adidas Originals Stan Smith Sneakers",
            "site": "myntra",
            "url": "https://www.myntra.com/casual-shoes/adidas/stan-smith",
            "base_price": 7999.0,
            "image_url": "https://assets.myntassets.com/h_720,q_90,w_540/v1/assets/images/10481797/2019/9/3/f1b5e5e5-7a4a-4f7e-b8a8-9c5b5d5e5d5e1567511511111-Adidas-Originals-Men-Casual-Shoes-1567511509789-1.jpg",
            "category": "Footwear",
            "rating": 4.6,
            "reviews": 5678,
            "pros": ["Iconic design", "Genuine leather", "All-day comfort", "Versatile styling"],
            "cons": ["Runs narrow", "White gets dirty", "Stiff initially"]
        },
        {
            "title": "Puma Unisex-Adult Running Shoes",
            "site": "myntra",
            "url": "https://www.myntra.com/sports-shoes/puma/running-shoes",
            "base_price": 3999.0,
            "image_url": "https://assets.myntassets.com/h_720,q_90,w_540/v1/assets/images/11184308/2020/1/10/f1b5e5e5-7a4a-4f7e-b8a8-9c5b5d5e5d5e1578646511111-Puma-Unisex-Sports-Shoes-1578646509789-1.jpg",
            "category": "Footwear",
            "rating": 4.1,
            "reviews": 8234,
            "pros": ["Budget-friendly", "Lightweight", "Good grip", "Breathable mesh"],
            "cons": ["Average cushioning", "Not for long runs", "Sizing issues"]
        },
        {
            "title": "H&M Men Slim Fit Cotton Shirt",
            "site": "myntra",
            "url": "https://www.myntra.com/shirts/hm/slim-fit-shirt",
            "base_price": 1999.0,
            "image_url": "https://assets.myntassets.com/h_720,q_90,w_540/v1/assets/images/productimage/2021/3/27/d4c1c0ec-7a4a-4f7e-b8a8-9c5b5d5e5d5e1616828542324-HM-Men-Shirts-1616828541057-1.jpg",
            "category": "Fashion",
            "rating": 4.2,
            "reviews": 6789,
            "pros": ["Soft fabric", "Modern fit", "Easy care", "Good stitching"],
            "cons": ["Wrinkles easily", "Slim fit only", "Limited sizes"]
        },
        # AJIO
        {
            "title": "Levi's Men 511 Slim Fit Jeans",
            "site": "ajio",
            "url": "https://www.ajio.com/levis-511-slim-fit-jeans",
            "base_price": 3999.0,
            "image_url": "https://assets.ajio.com/medias/sys_master/root/20230621/Yq5h/649282ebeebac147fcf4b5e5/-473Wx593H-medias-blue-denims-1170078641-blue-MODEL.jpg",
            "category": "Fashion",
            "rating": 4.4,
            "reviews": 12345,
            "pros": ["Authentic Levi's", "Perfect slim fit", "Durable denim", "Classic style"],
            "cons": ["Pricey", "Stiff initially", "Limited stretch"]
        },
        {
            "title": "Jack & Jones Men Slim Fit Casual Shirt",
            "site": "ajio",
            "url": "https://www.ajio.com/jack-jones-casual-shirt",
            "base_price": 1799.0,
            "image_url": "https://assets.ajio.com/medias/sys_master/root/20230621/Yq5h/649282ebeebac147fcf4b5e5/-473Wx593H-medias-navy-casual-shirts-1170078641-navy-MODEL.jpg",
            "category": "Fashion",
            "rating": 4.3,
            "reviews": 5678,
            "pros": ["Good fabric quality", "Fits well", "Multiple colors", "Easy to maintain"],
            "cons": ["Expensive for brand", "Wrinkles quickly", "Shrinks slightly"]
        },
        {
            "title": "US Polo Assn. Men Polo T-Shirt",
            "site": "ajio",
            "url": "https://www.ajio.com/us-polo-tshirt",
            "base_price": 1499.0,
            "image_url": "https://assets.ajio.com/medias/sys_master/root/20230621/Yq5h/649282ebeebac147fcf4b5e5/-473Wx593H-medias-white-tshirts-1170078641-white-MODEL.jpg",
            "category": "Fashion",
            "rating": 4.2,
            "reviews": 8901,
            "pros": ["Brand value", "Soft cotton", "Good fit", "Durable"],
            "cons": ["Overpriced", "Basic design", "Color fades"]
        },
        {
            "title": "Flying Machine Men Tapered Fit Chinos",
            "site": "ajio",
            "url": "https://www.ajio.com/flying-machine-chinos",
            "base_price": 2299.0,
            "image_url": "https://assets.ajio.com/medias/sys_master/root/20230621/Yq5h/649282ebeebac147fcf4b5e5/-473Wx593H-medias-beige-trousers-1170078641-beige-MODEL.jpg",
            "category": "Fashion",
            "rating": 4.1,
            "reviews": 4567,
            "pros": ["Comfortable stretch", "Smart casual look", "Good stitching", "Multiple pockets"],
            "cons": ["Average fabric", "Limited colors", "Not formal enough"]
        }
    ]
    
    # Randomly select 12-16 products for variety
    selected_products = random.sample(product_pool, min(len(product_pool), random.randint(12, 16)))

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8"
    }

    def parse_price_from_text(text: str) -> Optional[float]:
        if not text:
            return None
        # look for rupee symbol or numbers like 12,345
        m = re.search(r'₹\s*([0-9,]+(\.[0-9]+)?)', text)
        if not m:
            m = re.search(r'([0-9,]+)\s*INR', text, re.IGNORECASE)
        if m:
            try:
                num = m.group(1).replace(',', '')
                return float(num)
            except Exception:
                return None
        # fallback: find any number
        m = re.search(r'([0-9]{3,}(?:,[0-9]{2,})*)', text)
        if m:
            try:
                return float(m.group(1).replace(',', ''))
            except Exception:
                return None
        return None

    def scrape_page_for_image_and_price(url: str):
        """Best-effort scraper: returns (image_url, price) or (None, None)"""
        try:
            # Try simple requests first
            resp = requests.get(url, headers=headers, timeout=8)
        except Exception:
            resp = None

        html = None
        if resp is not None and resp.status_code == 200 and 'text/html' in resp.headers.get('content-type', ''):
            html = resp.text
        elif HAVE_PLAYWRIGHT:
            # fallback to Playwright if available (for JS-heavy pages)
            try:
                with sync_playwright() as p:
                    browser = p.chromium.launch(headless=True)
                    page = browser.new_page()
                    page.goto(url, timeout=15000)
                    html = page.content()
                    browser.close()
            except Exception:
                html = None

        if not html:
            return (None, None)

        soup = BeautifulSoup(html, 'html.parser')

        # Try og:image
        og = soup.find('meta', property='og:image')
        if og and og.get('content'):
            image = og.get('content')
        else:
            # find likely product image: choose img with largest src length or containing keywords
            imgs = soup.find_all('img')
            image = None
            best = ''
            for im in imgs:
                src = im.get('src') or im.get('data-src') or ''
                if not src:
                    continue
                # prefer images containing 'product', 'images' etc.
                score = 0
                if 'product' in src or 'images' in src or 'assets' in src:
                    score += 2
                if len(src) > len(best):
                    best = src
                if score > 0:
                    image = src
            if not image:
                image = best or None

        # Price heuristics per site
        price = None
        text_blob = soup.get_text(separator=' ', strip=True)
        # site-specific selectors
        if 'amazon.' in url:
            # amazon price ids
            price_el = soup.find(id='priceblock_ourprice') or soup.find(id='priceblock_dealprice') or soup.find('span', class_='a-offscreen')
            if price_el:
                price = parse_price_from_text(price_el.get_text())
        elif 'flipkart' in url:
            price_el = soup.find('div', class_=re.compile(r'_30jeq3')) or soup.find('div', class_=re.compile(r'\b_price\b'))
            if price_el:
                price = parse_price_from_text(price_el.get_text())
        elif 'myntra' in url or 'ajio' in url:
            price_el = soup.find('span', class_=re.compile(r'price|final-price|pdp-price|pdpprice'))
            if price_el:
                price = parse_price_from_text(price_el.get_text())

        # fallback to searching text blob
        if price is None:
            price = parse_price_from_text(text_blob)

        return (image, price)

    for item in selected_products:
        product_id = str(uuid.uuid4())
        # Attempt to scrape the product page for live image and price
        scraped_image = None
        scraped_price = None
        try:
            scraped_image, scraped_price = scrape_page_for_image_and_price(item['url'])
        except Exception:
            scraped_image, scraped_price = (None, None)

        # Generate dynamic random discount (10-35%)
        drop_percent = random.uniform(10, 35)
        avg_price_30d = item["base_price"]
        # If we scraped a price, prefer that as current_price; otherwise apply mock discount
        if scraped_price and scraped_price > 0:
            current_price = scraped_price
            # recompute drop percent based on avg
            try:
                drop_percent = max(0.0, (avg_price_30d - current_price) / avg_price_30d * 100)
            except Exception:
                pass
        else:
            current_price = avg_price_30d * (1 - drop_percent / 100)
        
        # Randomize ratings slightly
        rating = item["rating"] + random.uniform(-0.2, 0.2)
        rating = max(3.5, min(5.0, rating))  # Keep between 3.5-5.0
        
        # Randomize review count slightly
        reviews = int(item["reviews"] * random.uniform(0.8, 1.2))
        
        product = Product(
            id=product_id,
            title=item["title"],
            site=item["site"],
            url=item["url"],
            current_price=round(current_price, 2),
            image_url=(scraped_image or item["image_url"]),
            category=item["category"],
            avg_price_30d=round(avg_price_30d, 2),
            drop_percent=round(drop_percent, 2),
            tracked_since=datetime.now().isoformat(),
            rating=round(rating, 1),
            reviews_count=reviews,
            pros=item["pros"],
            cons=item["cons"]
        )
        products_db[product_id] = product
        
        # Generate 30 days of price history
        history = []
        base_date = datetime.now() - timedelta(days=30)
        for i in range(30):
            date = base_date + timedelta(days=i)
            # Simulate price fluctuation
            if i < 20:
                price = avg_price_30d + random.uniform(-500, 500)
            else:
                # Recent drop
                price = current_price + random.uniform(-200, 200)
            history.append(PriceHistory(
                date=date.strftime("%Y-%m-%d"),
                price=round(price, 2)
            ))
        price_history_db[product_id] = history

# Do NOT auto-generate products on startup to avoid blocking/crash during scraping.
@app.on_event("startup")
async def startup_event():
    print("✅ API started - use /api/generate-deals to populate products (manual trigger)")
    # ensure image cache dir exists
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    # start background retry worker
    try:
        asyncio.create_task(image_retry_worker())
    except Exception as e:
        print('[startup] Could not start retry worker:', e)


@app.post('/api/generate-deals')
def generate_deals_endpoint():
    """Manual endpoint to (re)generate deals using scraping logic.
    This is run on-demand to avoid startup failures when scraping dependencies are not available.
    """
    try:
        products_db.clear()
        price_history_db.clear()
        generate_mock_products()
        return {"message": "Deals generated", "total": len(products_db)}
    except Exception as e:
        return {"error": str(e)}

# ============ ENDPOINTS ============

@app.get("/")
def root():
    return {
        "message": "IndiaDeals.in API",
        "products": len(products_db),
        "sites": ["amazon", "flipkart", "myntra", "ajio"]
    }

@app.post("/api/products/track", response_model=Product)
def track_product(request: TrackProductRequest):
    """Track a new product by URL"""
    # In real app, scrape the URL. Here we create mock product
    product_id = str(uuid.uuid4())
    
    # Try to fetch og:image or meta image from the provided URL (best-effort)
    image_candidate = "https://via.placeholder.com/400"
    try:
        with httpx.Client(follow_redirects=True, timeout=8.0) as client:
            resp = client.get(request.url)
            if resp.status_code == 200 and 'text/html' in resp.headers.get('content-type', ''):
                text = resp.text
                # Look for og:image
                import re
                m = re.search(r'<meta\s+property="og:image"\s+content="([^"]+)"', text, re.IGNORECASE)
                if not m:
                    m = re.search(r'<meta\s+name="image"\s+content="([^"]+)"', text, re.IGNORECASE)
                if m:
                    candidate = m.group(1)
                    if candidate.startswith('http'):
                        image_candidate = candidate
    except Exception:
        pass

    # Mock data for new product (using the discovered image candidate)
    product = Product(
        id=product_id,
        title=f"New Product from {request.site.title()}",
        site=request.site.lower(),
        url=request.url,
        current_price=9999.0,
        image_url=image_candidate,
        category="General",
        avg_price_30d=11999.0,
        drop_percent=16.67,
        tracked_since=datetime.now().isoformat(),
        rating=4.2,
        reviews_count=120,
        pros=["Good value","Easy to use","Lightweight","Decent battery"],
        cons=["Noisy","Average camera","Limited color options"]
    )
    
    products_db[product_id] = product
    
    # Create initial price history
    history = []
    base_date = datetime.now() - timedelta(days=30)
    for i in range(30):
        date = base_date + timedelta(days=i)
        price = 11999.0 if i < 25 else 9999.0
        history.append(PriceHistory(
            date=date.strftime("%Y-%m-%d"),
            price=price
        ))
    price_history_db[product_id] = history
    
    return product

@app.get("/api/deals", response_model=List[Product])
def get_deals(
    site: Optional[str] = Query(None, description="Filter by site: amazon, flipkart, myntra, ajio"),
    min_drop: Optional[float] = Query(10.0, description="Minimum drop percentage"),
    category: Optional[str] = Query(None, description="Filter by category")
):
    """Get all deals with filters"""
    deals = list(products_db.values())
    
    # Filter by site
    if site and site.lower() != "all":
        deals = [p for p in deals if p.site.lower() == site.lower()]
    
    # Filter by minimum drop
    if min_drop:
        deals = [p for p in deals if p.drop_percent >= min_drop]
    
    # Filter by category
    if category and category.lower() != "all":
        deals = [p for p in deals if p.category.lower() == category.lower()]
    
    # Sort by drop percentage (highest first)
    deals.sort(key=lambda x: x.drop_percent, reverse=True)
    
    return deals

@app.get("/api/products/{product_id}", response_model=Product)
def get_product(product_id: str):
    """Get single product details"""
    if product_id not in products_db:
        raise HTTPException(status_code=404, detail="Product not found")
    return products_db[product_id]

@app.get("/api/products/{product_id}/history", response_model=List[PriceHistory])
def get_price_history(product_id: str):
    """Get price history for a product"""
    if product_id not in products_db:
        raise HTTPException(status_code=404, detail="Product not found")
    
    return price_history_db.get(product_id, [])

@app.post("/api/short-links", response_model=ShortLinkResponse)
def create_short_link(request: ShortLinkRequest):
    """Create a short link for product URL"""
    # Generate unique 6-character code
    code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))
    
    # Ensure uniqueness
    while code in short_links_db:
        code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))
    
    short_links_db[code] = request.target_url
    
    return ShortLinkResponse(
        code=code,
        short_url=f"http://localhost:8000/s/{code}",
        target_url=request.target_url
    )

@app.get("/s/{code}")
def redirect_short_link(code: str):
    """Redirect short link to target URL"""
    if code not in short_links_db:
        raise HTTPException(status_code=404, detail="Short link not found")
    
    target_url = short_links_db[code]
    return RedirectResponse(url=target_url)

@app.get("/api/image-proxy")
async def get_image_proxy(url: str, source: Optional[str] = None):
    """Proxy image requests to bypass CORS issues.

    This implementation streams the remote image in chunks, sets a
    browser-like User-Agent, validates the content-type, and returns
    clearer HTTP errors. It also follows redirects.
    """
    # Basic validation
    if not url or not (url.startswith("http://") or url.startswith("https://")):
        raise HTTPException(status_code=400, detail="Invalid image URL")

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9"
    }
    headers["Accept-Encoding"] = "gzip, deflate, br"
    headers["Connection"] = "keep-alive"

    # Add domain-specific Referer/Origin to bypass simple hotlink protections
    try:
        from urllib.parse import urlparse
        hostname = urlparse(url).netloc.lower()
        if 'flipkart' in hostname:
            headers['Referer'] = 'https://www.flipkart.com/'
            headers['Origin'] = 'https://www.flipkart.com'
        elif 'amazon' in hostname or 'amazonaws' in hostname:
            headers['Referer'] = 'https://www.amazon.in/'
            headers['Origin'] = 'https://www.amazon.in'
        elif 'myntra' in hostname:
            headers['Referer'] = 'https://www.myntra.com/'
            headers['Origin'] = 'https://www.myntra.com'
        elif 'ajio' in hostname:
            headers['Referer'] = 'https://www.ajio.com/'
            headers['Origin'] = 'https://www.ajio.com'
            headers['Sec-Fetch-Site'] = 'cross-site'
            headers['Sec-Fetch-Mode'] = 'no-cors'
            headers['Sec-Fetch-Dest'] = 'image'
    except Exception:
        pass

    # If cached locally, return cached file immediately
    try:
        cached = cache_get(url)
        if cached:
            p = cached['path']
            ct = cached['meta'].get('content_type', 'image/jpeg')
            print(f"[image-proxy] Returning cached image for {url} from {p}")
            return StreamingResponse(open(p, 'rb'), media_type=ct, headers={"Cache-Control":"public, max-age=86400"})
    except Exception as e:
        print('[image-proxy] cache check error', e)

    # Try fetching the image with a short retry loop and detailed logging
    last_err = None
    resp = None
    async with httpx.AsyncClient(follow_redirects=True, timeout=15.0) as client:
        for attempt in range(2):
            try:
                print(f"[image-proxy] Fetching (attempt {attempt+1}) -> {url}")
                resp = await client.get(url, headers=headers)
            except Exception as e:
                last_err = e
                print(f"[image-proxy] Request error on attempt {attempt+1}: {repr(e)}")
                resp = None
                # small backoff before retry
                if attempt == 0:
                    await client.aclose()
                    continue
                else:
                    break

            if resp is not None:
                print(f"[image-proxy] Received status {resp.status_code} for {url}")
                break

    # If no response was obtained
    if resp is None:
        detail = f"Error fetching image: {str(last_err)}"
        print(f"[image-proxy] {detail}")
        # enqueue background retry if not cached
        try:
            await _retry_queue.put({'url': url, 'source': source, 'attempts': 0})
        except Exception:
            pass
        raise HTTPException(status_code=502, detail=detail)

    # Map upstream errors to clearer messages and try safe URL variants for hosts that embed size tokens
    if resp.status_code != 200:
        print(f"[image-proxy] Upstream returned {resp.status_code} for {url} - headers: {dict(resp.headers)}")

        # Try a few safe variants before failing (common pattern: Ajio/other CDNs embed size tokens)
        def generate_variants(u: str):
            variants = []
            # protocol-less -> https
            if u.startswith('//'):
                variants.append('https:' + u)
            # strip query
            if '?' in u:
                variants.append(u.split('?', 1)[0])
            # remove size tokens like -473Wx593H- or -473Wx593H-
            import re
            # Ajio sometimes serves images under /medias/ + filename variations; try stripping the 'medias-' prefix
            if '/medias/' in u:
                parts = u.split('/medias/')
                if len(parts) == 2:
                    fname = parts[1]
                    # try without leading size token components
                    fname2 = re.sub(r'^-?\d+Wx\d+H-?', '', fname)
                    variants.append(parts[0] + '/medias/' + fname2)
                    # try replacing 'medias-' occurrences
                    variants.append(parts[0] + '/medias/' + fname.replace('medias-', ''))
                    # try original filename only under same host
                    variants.append(parts[0] + '/medias/' + fname.split('-', 1)[-1])
            # try switching http/https
            if u.startswith('http://'):
                variants.append('https://' + u[len('http://'):])
            if u.startswith('https://'):
                variants.append('http://' + u[len('https://'):])
            v = re.sub(r'-\d+Wx\d+H-', '-', u)
            if v != u:
                variants.append(v)
            # sometimes the size token is appended before filename without trailing dash
            v2 = re.sub(r'-\d+Wx\d+H', '', u)
            if v2 != u:
                variants.append(v2)
            # remove double dashes
            variants = [x.replace('--', '-') for x in variants if x]
            # ensure uniqueness
            seen = set(); out=[]
            for x in variants:
                if x not in seen:
                    seen.add(x); out.append(x)
            return out

        tried = []
        for variant in generate_variants(url):
            try:
                print(f"[image-proxy] Trying variant: {variant}")
                r2 = await client.get(variant, headers=headers)
            except Exception as e:
                print(f"[image-proxy] Variant fetch error for {variant}: {e}")
                continue
            if r2.status_code == 200 and r2.headers.get('content-type','').startswith('image'):
                print(f"[image-proxy] Variant succeeded: {variant}")
                # stream r2
                async def stream_variant():
                    try:
                        async for chunk in r2.aiter_bytes(chunk_size=8192):
                            yield chunk
                    finally:
                        await r2.aclose()
                return StreamingResponse(stream_variant(), media_type=r2.headers.get('content-type','image/jpeg'), headers={"Cache-Control":"public, max-age=3600"})
            tried.append((variant, getattr(r2, 'status_code', 'err')))

        # no variant worked; map upstream statuses
        if resp.status_code in (403, 401):
            raise HTTPException(status_code=resp.status_code, detail="Access denied to image source")
        if resp.status_code >= 500:
            raise HTTPException(status_code=502, detail="Upstream server error fetching image")
        # final failure - try scraping the provided `source` (product page) for an alternate image
        print(f"[image-proxy] Tried variants: {tried}")
        if source:
            try:
                print(f"[image-proxy] Attempting fallback scrape of source page: {source}")
                with httpx.Client(follow_redirects=True, timeout=10.0) as c:
                    r = c.get(source, headers={'User-Agent': headers.get('User-Agent')})
                    if r.status_code == 200 and 'text/html' in r.headers.get('content-type',''):
                        from bs4 import BeautifulSoup
                        soup = BeautifulSoup(r.text, 'html.parser')
                        og = soup.find('meta', property='og:image') or soup.find('meta', attrs={'name':'image'})
                        candidate = None
                        if og and og.get('content'):
                            candidate = og.get('content')
                        else:
                            # If no og:image, attempt to find the largest image on the page
                            imgs = soup.find_all('img')
                            best = None
                            best_len = 0
                            for im in imgs:
                                src = im.get('src') or im.get('data-src') or ''
                                if not src:
                                    continue
                                if src.startswith('http') or src.startswith('//') or src.startswith('/'):
                                    l = len(src)
                                    if l > best_len:
                                        best_len = l
                                        best = src
                            if best:
                                candidate = best

                        if candidate:
                            # normalize protocol-less urls
                            if candidate.startswith('//'):
                                candidate = 'https:' + candidate
                            if not candidate.startswith('http'):
                                # try build absolute from source
                                from urllib.parse import urljoin
                                candidate = urljoin(source, candidate)
                            print(f"[image-proxy] Found alternate image from source: {candidate}")
                            try:
                                rr = c.get(candidate, headers=headers)
                                if rr.status_code == 200 and rr.headers.get('content-type','').startswith('image'):
                                    print(f"[image-proxy] Fetched alternate image from source: {candidate}")
                                    # cache and return
                                    try:
                                        cache_put(url, rr.content, rr.headers.get('content-type','image/jpeg'))
                                    except Exception:
                                        pass
                                    return StreamingResponse(rr.iter_bytes(), media_type=rr.headers.get('content-type','image/jpeg'), headers={"Cache-Control":"public, max-age=3600"})
                            except Exception as e:
                                print(f"[image-proxy] Error fetching alternate image: {e}")
            except Exception as e:
                print(f"[image-proxy] Error scraping source page: {e}")

            # If bs4 scraping failed and Playwright is available, try rendering the page
            if HAVE_PLAYWRIGHT:
                try:
                    print(f"[image-proxy] Playwright fallback enabled. Rendering source: {source}")
                    with sync_playwright() as p:
                        # Try to reduce automation fingerprinting
                        launch_args = [
                            '--disable-blink-features=AutomationControlled',
                            '--no-sandbox',
                            '--disable-dev-shm-usage'
                        ]
                        browser = p.chromium.launch(headless=True, args=launch_args)
                        ua = headers.get('User-Agent') or 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'
                        context = browser.new_context(
                            user_agent=ua,
                            locale='en-IN',
                            viewport={'width': 1280, 'height': 800},
                            bypass_csp=True,
                            java_script_enabled=True
                        )
                        # set extra headers including referer
                        context.set_extra_http_headers({'Referer': source, 'Accept-Language': headers.get('Accept-Language', 'en-US')})
                        page = context.new_page()
                        # small stealth script to hide webdriver and common properties
                        stealth_script = """
                        Object.defineProperty(navigator, 'webdriver', {get: () => false});
                        Object.defineProperty(navigator, 'languages', {get: () => ['en-US', 'en']});
                        Object.defineProperty(navigator, 'plugins', {get: () => [1, 2, 3, 4, 5]});
                        window.chrome = { runtime: {} };
                        """
                        try:
                            page.add_init_script(stealth_script)
                        except Exception:
                            pass

                        # Navigate with network idle wait
                        try:
                            page.goto(source, wait_until='networkidle', timeout=20000)
                        except Exception:
                            # fallback to normal goto
                            page.goto(source, timeout=20000)

                        # wait for potential dynamic content
                        page.wait_for_timeout(1500)

                        # prefer og:image
                        og = page.query_selector('meta[property="og:image"]')
                        candidate = None
                        if og:
                            candidate = og.get_attribute('content')
                        if not candidate:
                            imgs = page.query_selector_all('img')
                            best = None
                            best_len = 0
                            for im in imgs:
                                try:
                                    src = im.get_attribute('src') or im.get_attribute('data-src') or ''
                                except Exception:
                                    src = ''
                                if not src:
                                    continue
                                if src.startswith('//'):
                                    src = 'https:' + src
                                if not src.startswith('http'):
                                    from urllib.parse import urljoin
                                    src = urljoin(source, src)
                                if len(src) > best_len:
                                    best_len = len(src)
                                    best = src
                            candidate = best

                        if candidate:
                            print(f"[image-proxy] Playwright found candidate: {candidate}")
                            # fetch candidate via httpx
                            with httpx.Client(follow_redirects=True, timeout=15.0) as c:
                                try:
                                    rr = c.get(candidate, headers=headers)
                                    if rr.status_code == 200 and rr.headers.get('content-type', '').startswith('image'):
                                        print(f"[image-proxy] Playwright-fetched image OK: {candidate}")
                                        try:
                                            cache_put(url, rr.content, rr.headers.get('content-type','image/jpeg'))
                                        except Exception:
                                            pass
                                        return StreamingResponse(rr.iter_bytes(), media_type=rr.headers.get('content-type', 'image/jpeg'), headers={"Cache-Control": "public, max-age=3600"})
                                except Exception as e:
                                    print(f"[image-proxy] Error fetching Playwright candidate: {e}")
                        try:
                            context.close()
                        except Exception:
                            pass
                        try:
                            browser.close()
                        except Exception:
                            pass
                except Exception as e:
                    print(f"[image-proxy] Playwright fallback error: {e}")

        # final failure
        raise HTTPException(status_code=404, detail="Image not found; try providing the product page URL as `source` query param for fallback")

    # Validate content type
    content_type = resp.headers.get("content-type", "")
    if not content_type.startswith("image"):
        print(f"[image-proxy] Invalid content-type {content_type} for {url}")
        raise HTTPException(status_code=415, detail=f"Invalid content-type: {content_type}")

    # Stream the response content in chunks
    async def stream_generator():
        try:
            async for chunk in resp.aiter_bytes(chunk_size=8192):
                yield chunk
        finally:
            await resp.aclose()

    print(f"[image-proxy] Streaming image {url} as {content_type}")
    return StreamingResponse(stream_generator(), media_type=content_type, headers={"Cache-Control": "public, max-age=3600"})

@app.get("/api/categories")
def get_categories():
    """Get all unique categories"""
    categories = list(set(p.category for p in products_db.values()))
    return {"categories": sorted(categories)}

@app.get("/api/stats")
def get_stats():
    """Get platform statistics"""
    sites_count = {}
    for product in products_db.values():
        sites_count[product.site] = sites_count.get(product.site, 0) + 1
    
    return {
        "total_products": len(products_db),
        "sites": sites_count,
        "avg_drop": round(sum(p.drop_percent for p in products_db.values()) / len(products_db), 2) if products_db else 0
    }

@app.post("/api/refresh-deals")
def refresh_deals():
    """Manually refresh deals with new prices and products"""
    products_db.clear()
    price_history_db.clear()
    generate_mock_products()
    return {
        "message": "Deals refreshed successfully",
        "total_products": len(products_db),
        "timestamp": datetime.now().isoformat()
    }


@app.get('/api/image-cache')
def list_image_cache():
    """List cached image keys and metadata (for debugging)."""
    out = []
    try:
        if CACHE_DIR.exists():
            for p in CACHE_DIR.glob('*.json'):
                try:
                    m = json.loads(p.read_text())
                    out.append(m)
                except Exception:
                    pass
    except Exception as e:
        print('[image-cache] list error', e)
    return {'cache': out}


@app.post('/api/image-cache/retry')
async def enqueue_retry(url: str, source: Optional[str] = None):
    try:
        await _retry_queue.put({'url': url, 'source': source, 'attempts': 0})
        return {'queued': True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)

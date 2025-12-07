from flask import Flask, request, jsonify
from flask_caching import Cache
from flask_cors import CORS
import redis as redis_lib
import os
from dotenv import load_dotenv
import requests
import time

app = Flask(__name__)
CORS(app)

# Cache config: prefer Redis if REDIS_URL is set, otherwise use SimpleCache
redis_url = os.environ.get('REDIS_URL')
if redis_url:
    cache = Cache(config={
        'CACHE_TYPE': 'RedisCache',
        'CACHE_REDIS_URL': redis_url,
        'CACHE_DEFAULT_TIMEOUT': 60 * 60 * 4
    })
else:
    cache = Cache(config={
        'CACHE_TYPE': 'SimpleCache',
        'CACHE_DEFAULT_TIMEOUT': 60 * 60 * 4
    })
cache.init_app(app)

# Load .env when present for local development (do not commit .env)
load_dotenv()
DATAYUGE_API_KEY = os.environ.get('DATAYUGE_API_KEY', '')
AFFILIATE_TAG = os.environ.get('AFFILIATE_TAG', 'paisapick-21')

# Per-merchant affiliate mapping. Add other merchants later.
AFFILIATE_MAP = {
    'amazon': {
        'domains': ['amazon.in', 'amazon.com', 'www.amazon.in', 'www.amazon.com'],
        'param': 'tag',
        'value': AFFILIATE_TAG
    }
}

DATAYUGE_BASE = os.environ.get('DATAYUGE_BASE', 'https://api.datayuge.com/price-comparison')  # override via env


def inject_affiliate(url: str) -> str:
    if not url:
        return url
    lower = url.lower()
    # Amazon handling
    for dom in AFFILIATE_MAP['amazon']['domains']:
        if dom in lower:
            param = AFFILIATE_MAP['amazon']['param']
            val = AFFILIATE_MAP['amazon']['value']
            if f"{param}=" in lower:
                return url
            sep = '&' if '?' in url else '?'
            return f"{url}{sep}{param}={val}"
    # Generic fallback: return unchanged
    return url


@app.route('/api/offers')
def offers():
    q = request.args.get('q') or request.args.get('query') or ''
    limit = int(request.args.get('limit', '10'))
    cache_key = f"offers:{q}:{limit}"
    cached = cache.get(cache_key)
    if cached:
        return jsonify(cached)

    # If API key is not set, return an empty but valid response so frontend
    # doesn't attempt outbound calls or error handling. When you provide an API
    # key the proxy will make live requests.
    if not DATAYUGE_API_KEY:
        result = {'source': 'datayuge', 'query': q, 'results': [], 'warning': 'DataYuge API key not configured'}
        return jsonify(result)

    # Build DataYuge request (basic example; adapt to their actual API)
    params = {
        'api_key': DATAYUGE_API_KEY,
        'query': q,
        'limit': limit
    }

    try:
        r = requests.get(DATAYUGE_BASE, params=params, timeout=10)
        r.raise_for_status()
        payload = r.json()
    except Exception as e:
        return jsonify({'error': 'failed to fetch from datayuge', 'details': str(e)}), 502

    # Normalize response into a simple offers list
    offers = []
    for item in payload.get('results', [])[:limit]:
        # Example fields; map as available in actual DataYuge response
        product_id = item.get('id') or item.get('asin')
        title = item.get('title') or item.get('name')
        image = item.get('image') or item.get('image_url')
        offers_list = []
        for offer in item.get('offers', [])[:5]:
            merchant_url = inject_affiliate(offer.get('url') or offer.get('merchant_url'))
            offers_list.append({
                'merchant': offer.get('merchant') or offer.get('store'),
                'price': offer.get('price'),
                'list_price': offer.get('list_price'),
                'currency': offer.get('currency') or 'INR',
                'url': merchant_url,
                'availability': offer.get('availability')
            })

        best = None
        if offers_list:
            # pick lowest price as best
            best = min(offers_list, key=lambda x: (x.get('price') or 999999))

        offers.append({
            'id': product_id,
            'title': title,
            'image': image,
            'offers': offers_list,
            'bestOffer': best,
            'fetchedAt': int(time.time())
        })

    result = {'source': 'datayuge', 'query': q, 'results': offers}
    cache.set(cache_key, result)
    return jsonify(result)


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=8000, debug=True)

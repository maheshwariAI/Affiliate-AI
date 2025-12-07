DataYuge Proxy
=================

Simple Flask proxy to query DataYuge Price Comparison API, normalize results, inject affiliate tags and cache responses.

Environment
-----------
- `DATAYUGE_API_KEY` - your DataYuge API key (required)
- `AFFILIATE_TAG` - affiliate tag to inject for Amazon links (default: `paisapick-21`)
 - `AFFILIATE_TAG` - affiliate tag to inject for Amazon links (default: `paisapick-21`)

Affiliate mapping
-----------------
The proxy uses a simple per-merchant mapping (`AFFILIATE_MAP`) inside `datayuge_proxy.py`. By default it contains an entry for Amazon which uses `AFFILIATE_TAG`. To add other merchants (Flipkart, Myntra, Ajio) update `AFFILIATE_MAP` with their domains and parameter format.

Install
-------
Use the project's Python environment. From `backend/`:

```
pip install -r requirements.txt
```

Run (development)
-----------------

```
# Windows (cmd)
set DATAYUGE_API_KEY=your_key_here
set AFFILIATE_TAG=paisapick-21
python datayuge_proxy.py
```

If DataYuge exposes a specific base endpoint, set it before running (example):

```
set DATAYUGE_BASE=https://api.datayuge.com/v1/price-comparison
set DATAYUGE_API_KEY=your_key_here
set AFFILIATE_TAG=paisapick-21
python datayuge_proxy.py
```

Notes
-----
- This proxy uses SimpleCache (memory-backed); consider switching to Redis for production.
- Adjust `DATAYUGE_BASE` in `datayuge_proxy.py` if DataYuge's endpoint differs.
- The proxy appends affiliate tags only for Amazon URLs in a naive way; expand as required for other retailers.
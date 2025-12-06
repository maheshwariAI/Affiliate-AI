Playwright setup (one-time)

This project uses Playwright as a fallback to render JS-heavy pages and extract images when simple requests+bs4 scraping fails.

Windows (PowerShell / cmd):

1. Install Python deps (in your virtualenv):

   pip install -r requirements.txt

2. Install Playwright browsers:

   python -m playwright install

Note: If you see permissions or network errors, run the same command in an elevated shell.

Linux / macOS:

1. pip install -r requirements.txt
2. python -m playwright install

After installing browsers, restart the backend server. The `/api/image-proxy` endpoint will try Playwright as a last-resort fallback when a `source` product page is provided and simple scraping fails.

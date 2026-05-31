import json
import time
import threading
from flask import Flask, jsonify, send_from_directory
from playwright.sync_api import sync_playwright

app = Flask(__name__, static_folder='public')

QNX_URL = 'https://qnx.software/en/developers/get-started/board-support-packages'
CACHE_TTL = 10 * 60  # 10 minutes

_cache = None
_cache_time = None
_lock = threading.Lock()

# MPAM support rules based on ARM core architecture
# MPAM is an ARMv8.4+ optional feature, broadly adopted in ARMv9.
# Confirmed supported: A78/A78AE/A78C, A710/A715/A720/A720AE, X-series, A520/A525, Neoverse
# Uncertain: A76 (ARMv8.2, MPAM optional — depends on SoC implementation)
# Not supported: A53, A55, A57, A72, A73, all x86

MPAM_YES = ['A78AE', 'A78C', 'A78', 'A720AE', 'A720', 'A715', 'A710',
            'X925', 'X4', 'X3', 'X2', 'X1', 'A525', 'A520', 'NEOVERSE']
MPAM_UNCERTAIN = ['A76']
MPAM_NO = ['A53', 'A55', 'A57', 'A72', 'A73', 'A35', 'A32']

def get_mpam_status(architecture, processor_info):
    if architecture.lower() == 'x86':
        return 'no', 'x86 — MPAM is an ARM-only feature'

    p = processor_info.upper()

    for core in MPAM_YES:
        if core in p:
            return 'yes', f'Contains {core} (ARMv8.2+/ARMv9 — MPAM supported)'

    for core in MPAM_UNCERTAIN:
        if core in p:
            return 'uncertain', f'Contains {core} (ARMv8.2 — MPAM optional, implementation-specific)'

    for core in MPAM_NO:
        if core in p:
            return 'no', f'Contains {core} (pre-ARMv8.4 — no MPAM)'

    return 'unknown', f'Processor info: "{processor_info}" — could not determine'


def scrape_qnx():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(QNX_URL, wait_until='networkidle', timeout=60000)
        page.wait_for_selector('table tbody tr', timeout=30000)

        rows = page.evaluate("""() => {
            const table = document.querySelector('table');
            const headers = Array.from(table.querySelectorAll('th')).map(th => th.innerText.trim());
            const rows = Array.from(table.querySelectorAll('tbody tr'));
            return rows.map(r => {
                const cells = Array.from(r.querySelectorAll('td'));
                const obj = {};
                headers.forEach((h, i) => { obj[h] = cells[i]?.innerText.trim() || ''; });
                return obj;
            });
        }""")

        browser.close()

    result = []
    for r in rows:
        if r.get('QNX SDP Version') != 'QNX SDP 8.0':
            continue
        arch = r.get('Architecture', '')
        cores = r.get('Processors Information: Cores', '')
        mpam_status, mpam_reason = get_mpam_status(arch, cores)
        result.append({
            'boardName': r.get('Board Name', ''),
            'boardVendor': r.get('Board Vendor', ''),
            'siliconVendor': r.get('Silicon Vendor', ''),
            'architecture': arch,
            'cores': cores,
            'bspName': r.get('QNX Software Center BSP Name', ''),
            'mpam': mpam_status,
            'mpamReason': mpam_reason,
        })

    return result


def get_cached_data(force=False):
    global _cache, _cache_time
    with _lock:
        if force or _cache is None or (time.time() - (_cache_time or 0)) > CACHE_TTL:
            _cache = scrape_qnx()
            _cache_time = time.time()
        return _cache, _cache_time


@app.route('/')
def index():
    return send_from_directory('public', 'index.html')

@app.route('/api/boards')
def boards():
    try:
        data, cached_at = get_cached_data()
        return jsonify({'ok': True, 'data': data,
                        'cachedAt': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(cached_at))})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500

@app.route('/api/refresh')
def refresh():
    try:
        data, cached_at = get_cached_data(force=True)
        return jsonify({'ok': True, 'data': data,
                        'cachedAt': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(cached_at))})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500


if __name__ == '__main__':
    import os
    base = os.path.dirname(os.path.abspath(__file__))
    cert = os.path.join(base, 'cert.pem')
    key  = os.path.join(base, 'key.pem')

    # In Railway (and other cloud platforms), SSL is terminated at the edge proxy.
    # Locally, use HTTPS if cert/key are present.
    ssl_ctx = (cert, key) if os.path.exists(cert) and os.path.exists(key) else None
    scheme  = 'https' if ssl_ctx else 'http'

    # Railway injects PORT; fall back to 3443 for local dev
    port = int(os.environ.get('PORT', 3443))

    # Bind to all interfaces in production (Railway needs 0.0.0.0), localhost only otherwise
    host = '0.0.0.0' if not ssl_ctx else '127.0.0.1'

    print(f'QNX MPAM Checker running at {scheme}://{host}:{port}')
    app.run(host=host, port=port, debug=False, ssl_context=ssl_ctx)

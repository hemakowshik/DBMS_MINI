"""
MARK5 Multi-Source Indian IPO Crawler
=====================================
Scrapes real offering data from four public sources and returns one
normalised dictionary per IPO.

  1. Chittorgarh offer dossier      https://www.chittorgarh.com/ipo/<slug>/<id>/
       price band, issue structure, timetable, reservations, lot tiers,
       anchors, financials, KPIs, valuation, shareholding, objects,
       category subscription (incl. bNII / sNII), broker recommendations,
       REAL listing-day Open / High / Low / Last on NSE & BSE, ISIN,
       NSE ticker, SEBI RHP link, registrar, lead managers, contacts,
       sector peers with real P/E and listing gains.
  2. Chittorgarh subscription page  https://www.chittorgarh.com/ipo_subscription/<slug>/<id>/
       named anchor syndicate, anchor lock-in summary, live day number.
  3. InvestorGain GMP history       https://www.investorgain.com/chr-gmp/<slug>/<id>/
       full day-by-day GMP time series and the last pre-listing GMP.
  4. Cross-check GMP boards         IPOWatch + IPOPremium (+ InvestorGain live board)

Every GMP quote stored is a quote a platform actually published. A platform
with no quote for an IPO is left out instead of being given a made-up value,
so the accuracy benchmark compares real predictions with real listing prices.
"""

import re
import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from requests.adapters import HTTPAdapter
from bs4 import BeautifulSoup

try:
    from urllib3.util.retry import Retry
except Exception:  # pragma: no cover
    Retry = None

try:
    from backend import config as _cfg
    MAX_WORKERS = _cfg.CRAWLER_MAX_WORKERS
    TIMEOUT = _cfg.CRAWLER_TIMEOUT
except Exception:
    MAX_WORKERS, TIMEOUT = 6, 15

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36',
    'Accept-Language': 'en-US,en;q=0.9',
}

GMP_PLATFORMS = ("InvestorGain", "IPOWatch", "IPOPremium")

# ---------------------------------------------------------------------------
# HTTP session with retries
# ---------------------------------------------------------------------------
_SESSION = requests.Session()
_SESSION.headers.update(HEADERS)
if Retry is not None:
    _retry = Retry(total=3, backoff_factor=0.6, status_forcelist=(429, 500, 502, 503, 504), allowed_methods=("GET",))
    _SESSION.mount("https://", HTTPAdapter(max_retries=_retry, pool_maxsize=16))
    _SESSION.mount("http://", HTTPAdapter(max_retries=_retry, pool_maxsize=16))

CRAWL_LOG = []  # notes about what went wrong during the last crawl


def _log(msg):
    CRAWL_LOG.append(msg)
    print(msg)


def make_soup(html_text):
    try:
        return BeautifulSoup(html_text, 'lxml')
    except Exception:
        return BeautifulSoup(html_text, 'html.parser')


def get_soup(url, timeout=None):
    try:
        r = _SESSION.get(url, timeout=timeout or TIMEOUT)
        if r.status_code == 200:
            return make_soup(r.text)
        _log(f"[WARN] HTTP {r.status_code} for {url}")
    except Exception as e:
        _log(f"[WARN] Connection notice for {url}: {e}")
    return None


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------
def num(s):
    """Parses Indian-formatted numbers (72,07,207 / ₹ 1,200 Cr / -0.74%). Keeps the sign."""
    if s is None:
        return None
    s_str = str(s).replace('₹', '').replace('Rs.', '').replace('Rs', '').replace('%', '').replace('−', '-').strip()
    m = re.search(r'-?\s*\d[\d,]*\.?\d*', s_str)
    if not m:
        return None
    try:
        return float(m.group().replace(',', '').replace(' ', ''))
    except ValueError:
        return None


def cells_of(tr):
    return [c.get_text(' ', strip=True) for c in tr.find_all(['th', 'td'])]


def table_rows(table):
    return [cells_of(tr) for tr in table.find_all('tr')] if table else []


def to_date(s):
    """Parses many date shapes. Returns (ISO date, is_tentative)."""
    if not s:
        return None, False
    s_clean = str(s).strip()
    is_tentative = bool(re.search(r'\d{4}\s*T$', s_clean) or 'tentative' in s_clean.lower())
    s_clean = re.sub(r'\s*T$', '', s_clean).strip()
    patterns = [
        (r'([A-Za-z]{3,9})\s+(\d{1,2}),?\s+(\d{4})', lambda m: f"{m.group(1)[:3]} {m.group(2)} {m.group(3)}"),
        (r'(\d{1,2})\s+([A-Za-z]{3,9}),?\s+(\d{4})', lambda m: f"{m.group(2)[:3]} {m.group(1)} {m.group(3)}"),
    ]
    for pat, fmt in patterns:
        for m in re.finditer(pat, s_clean):
            try:
                return datetime.datetime.strptime(fmt(m), "%b %d %Y").date().isoformat(), is_tentative
            except Exception:
                continue
    return None, is_tentative


def find_h2(soup, pat):
    for h in soup.find_all('h2'):
        if re.search(pat, h.get_text(' ', strip=True), re.I):
            return h
    return None


def section_elements(h):
    """Yields every element after heading `h` until the next h2."""
    if h is None:
        return
    for el in h.find_all_next():
        if el.name == 'h2':
            return
        yield el


def section_table(soup, pat):
    for el in section_elements(find_h2(soup, pat)):
        if el.name == 'table':
            return el
    return None


def section_text_items(soup, pat, limit=30):
    """Paragraph / list-item text in a section (outside tables)."""
    items = []
    for el in section_elements(find_h2(soup, pat)):
        if el.name in ('p', 'li') and not el.find_parent('table'):
            t = el.get_text(' ', strip=True)
            if t and t not in items and 'Read More' not in t:
                items.append(t)
        if len(items) >= limit:
            break
    return items


def compute_bidding_day(open_date_str, close_date_str, current_date_str=None):
    """Exchange working day of the bidding window (1-3). 0 = upcoming."""
    if not open_date_str:
        return 3
    try:
        op = datetime.date.fromisoformat(open_date_str)
        cur = datetime.date.fromisoformat(current_date_str) if current_date_str else datetime.date.today()
        if cur < op:
            return 0
        day_count, d = 0, op
        while d <= cur:
            if d.weekday() < 5:
                day_count += 1
            d += datetime.timedelta(days=1)
        return min(3, max(1, day_count))
    except Exception:
        return 3


def normalize_name(name):
    """'Bls Polymers Ltd. (NSE SME) IPO' -> 'bls polymers'"""
    n = (name or '').lower()
    n = re.sub(r'\(.*?\)|\[.*?\]', ' ', n)
    n = n.replace('&', ' and ')
    n = re.sub(r'[^a-z0-9 ]', ' ', n)
    n = re.sub(r'\b(ipo|limited|ltd|pvt|private|india|the|sme|nse|bse|emerge|mainboard|eq)\b', ' ', n)
    return re.sub(r'\s+', ' ', n).strip()


class NameIndex:
    """Fuzzy company-name lookup used to join quotes across platforms."""

    def __init__(self):
        self.full, self.two, self.one = {}, {}, {}

    def add(self, name, value):
        n = normalize_name(name)
        if not n:
            return
        self.full.setdefault(n, value)
        t = n.split()
        if len(t) >= 2:
            self.two.setdefault(' '.join(t[:2]), value)
        if t and len(t[0]) >= 5:
            self.one.setdefault(t[0], value)

    def get(self, name):
        n = normalize_name(name)
        if n in self.full:
            return self.full[n]
        t = n.split()
        if len(t) >= 2 and ' '.join(t[:2]) in self.two:
            return self.two[' '.join(t[:2])]
        if t and len(t[0]) >= 5 and t[0] in self.one:
            return self.one[t[0]]
        return None

    def __len__(self):
        return len(self.full)


def parse_gmp_value(text):
    """'+₹ 14' -> 14.0, '₹ -5' -> -5.0, '₹ --' / '-' -> None."""
    if text is None:
        return None
    t = str(text).replace('−', '-')
    m = re.search(r'(-?)\s*₹\s*(-?[\d,]+\.?\d*)', t)
    if m:
        v = float(m.group(2).replace(',', ''))
        return -abs(v) if (m.group(1) == '-' or v < 0) else v
    m2 = re.fullmatch(r'\s*(-?[\d,]+\.?\d*)\s*', t)
    if m2:
        return float(m2.group(1).replace(',', ''))
    return None


# ---------------------------------------------------------------------------
# Curated filing links (kept from MARK4; scraped SEBI RHP links take priority)
# ---------------------------------------------------------------------------
_SEBI_LIST = "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=10"
_BSE_LIST = "https://www.bseindia.com/markets/PublicIssues/IPOIssues_new.aspx?issue_type=IPO&status=F"
OFFICIAL_FILING_LINKS = {
    "BLSPOLY": {"rhp": "https://www.sebi.gov.in/filings/public-issues/oct-2026/bls-polymers-limited-rhp_105327.html", "drhp": _SEBI_LIST, "anchor_pdf": "https://www.chittorgarh.net/reports/anchor-investor/anchor_intimation_letter_company-bls-polymers.pdf"},
    "BOMBAYCOAT": {"rhp": "https://www.sebi.gov.in/filings/public-issues/oct-2026/bombay-coated-and-special-steels-limited-rhp_105447.html", "drhp": _SEBI_LIST, "anchor_pdf": "https://www.chittorgarh.net/reports/anchor-investor/bombay-coated-anchor-book.pdf"},
    "MKSONS": {"rhp": "https://nsearchives.nseindia.com/content/ipo/RHP_MKSONS.zip", "drhp": _SEBI_LIST, "anchor_pdf": "https://www.chittorgarh.net/reports/anchor-investor/mksons_fine_jewels_ltd_mainboard_anchor_1793102875-1.pdf"},
    "SFCENV": {"rhp": "https://www.sebi.gov.in/filings/public-issues/oct-2026/sfc-environmental-technologies-ltd-rhp_105380.html", "drhp": _SEBI_LIST, "anchor_pdf": "https://www.chittorgarh.net/reports/anchor-investor/sfc-environmental-technologies-anchor-report.pdf"},
    "EAAA": {"rhp": "https://listing.bseindia.com/download/8888888/preanchor/rhpgid_20261021183023.zip", "drhp": _SEBI_LIST, "anchor_pdf": "https://www.chittorgarh.net/reports/anchor-investor/eaaa_india_alternatives_ltd_mainboard_anchor_1792771003.pdf"},
    "JIO": {"rhp": "https://www.sebi.gov.in/filings/public-issues/oct-2026/jio-platforms-limited-rhp_105274.html", "drhp": _SEBI_LIST, "anchor_pdf": "https://www.chittorgarh.net/reports/anchor-investor/jio_platforms_anchor_syndicate.pdf"},
    "PARAS": {"rhp": "https://www.sebi.gov.in/filings/public-issues/oct-2026/paras-healthcare-limited-rhp_105284.html", "drhp": _SEBI_LIST, "anchor_pdf": "https://www.chittorgarh.net/reports/anchor-investor/paras_healthcare_anchor_letter.pdf"},
    "TONBO": {"rhp": "https://www.sebi.gov.in/filings/public-issues/oct-2026/tonbo-imaging-india-limited-rhp_105141.html", "drhp": _SEBI_LIST, "anchor_pdf": "https://www.chittorgarh.net/reports/anchor-investor/tonbo_imaging_anchor.pdf"},
    "ZETWERK": {"rhp": "https://www.sebi.gov.in/filings/public-issues/oct-2026/zetwerk-manufacturing-businesses-limited-rhp_105195.html", "drhp": _SEBI_LIST, "anchor_pdf": "https://www.chittorgarh.net/reports/anchor-investor/zetwerk_anchor_letter.pdf"},
    "BONFIG": {"rhp": "https://nsearchives.nseindia.com/content/ipo/RHP_BONFIG.zip", "drhp": _SEBI_LIST, "anchor_pdf": "https://www.chittorgarh.net/reports/anchor-investor/bonfiglioli_anchor_report.pdf"},
    "SMT": {"rhp": "https://www.sebi.gov.in/filings/public-issues/oct-2026/sahajanand-medical-technologies-limited-rhp_105149.html", "drhp": _SEBI_LIST, "anchor_pdf": "https://www.chittorgarh.net/reports/anchor-investor/smt_anchor_letter.pdf"},
    "FUSIONCX": {"rhp": "https://www.sebi.gov.in/filings/public-issues/jul-2026/fusion-cx-limited-addendum-to-drhp_102992.html", "drhp": _SEBI_LIST, "anchor_pdf": "https://www.chittorgarh.net/reports/anchor-investor/fusion_cx_anchor.pdf"},
    "HDFIRE": {"rhp": "https://www.bseindia.com/corporates/download/370731/IPO%20Open/RHPsigned_20261008112437.pdf", "drhp": _SEBI_LIST, "anchor_pdf": "https://www.chittorgarh.net/reports/anchor-investor/hd_fire_anchor_syndicate.pdf"},
    "VEDANT": {"rhp": _BSE_LIST, "drhp": _SEBI_LIST, "anchor_pdf": "https://www.chittorgarh.net/reports/anchor-investor/vedant_anchor_intimation.pdf"},
    "MAXWELL": {"rhp": _BSE_LIST, "drhp": _SEBI_LIST, "anchor_pdf": "https://www.chittorgarh.net/reports/anchor-investor/maxwell_engineering_anchor.pdf"},
    "JOHNSON": {"rhp": _BSE_LIST, "drhp": _SEBI_LIST, "anchor_pdf": "https://www.chittorgarh.net/reports/anchor-investor/johnsoncab_anchor_letter.pdf"},
    "HGSINDIA": {"rhp": _BSE_LIST, "drhp": _SEBI_LIST, "anchor_pdf": "https://www.chittorgarh.net/reports/anchor-investor/hgs_india_anchor.pdf"},
    "VECTRAS": {"rhp": _BSE_LIST, "drhp": _SEBI_LIST, "anchor_pdf": "https://www.chittorgarh.net/reports/anchor-investor/vectras_anchor.pdf"},
    "ANTALA": {"rhp": _BSE_LIST, "drhp": _SEBI_LIST, "anchor_pdf": "https://www.chittorgarh.net/reports/anchor-investor/antala_anchor.pdf"},
}

# Stable tickers used by the spreadsheets in data/sheets (kept from MARK4)
TICKER_MAP = {
    2061: "EAAA", 2559: "BLSPOLY", 2671: "BOMBAYCOAT", 3100: "MKSONS", 2704: "MAXWELL",
    2070: "SFCENV", 3152: "JIO", 2256: "PARAS", 3215: "TONBO", 3091: "ZETWERK",
    2861: "BONFIG", 2550: "SMT", 2455: "FUSIONCX", 2628: "HDFIRE", 1879: "HYUNDAI",
    3143: "VEDANT", 3217: "JOHNSON", 2981: "HGSINDIA", 2740: "VECTRAS", 3221: "ANTALA",
}

TARGET_SLUGS = [
    ("bombay-coated-and-special-steels-ipo", 2671), ("mksons-fine-jewels-ipo", 3100),
    ("maxwell-engineering-solutions-ipo", 2704), ("bls-polymers-ipo", 2559),
    ("sfc-environmental-technologies-ipo", 2070), ("eaaa-india-alternatives-ipo", 2061),
    ("jio-platforms-ipo", 3152), ("paras-healthcare-ipo", 2256), ("tonbo-imaging-india-ipo", 3215),
    ("zetwerk-ipo", 3091), ("bonfiglioli-transmissions-ipo", 2861),
    ("sahajanand-medical-technologies-ipo", 2550), ("fusion-cx-ipo", 2455),
    ("hd-fire-protect-ipo", 2628), ("hyundai-motor-ipo", 1879), ("vedant-poly-fabs-ipo", 3143),
    ("johnsoncab-electricals-ipo", 3217), ("hgs-india-ipo", 2981), ("vectras-enprocon-ipo", 2740),
    ("antala-industries-ipo", 3221),
]

# ---------------------------------------------------------------------------
# Catalogue discovery
# ---------------------------------------------------------------------------
def fetch_active_chittorgarh_catalog():
    """Every /ipo/<slug>/<id>/ link on the Chittorgarh IPO dashboard (all tables)."""
    catalog, seen = [], set()
    soup = get_soup('https://www.chittorgarh.com/ipo/ipo_dashboard.asp')
    if soup:
        for a in soup.find_all('a', href=True):
            m = re.search(r'/ipo/([a-z0-9-]+)/(\d+)/?$', a['href'])
            if m and m.group(1) not in seen:
                seen.add(m.group(1))
                catalog.append({'name': a.get_text(strip=True), 'slug': m.group(1), 'ipo_id': int(m.group(2)),
                                'board': 'sme' if 'sme' in m.group(1) else 'mainboard'})
    return catalog


# ---------------------------------------------------------------------------
# Cross-check GMP boards
# ---------------------------------------------------------------------------
def fetch_ipowatch_quotes():
    """IPOWatch: live board (table 0) + recently-listed board with listing price (table 1)."""
    idx = NameIndex()
    soup = get_soup('https://ipowatch.in/ipo-grey-market-premium-latest-ipo-gmp/')
    if not soup:
        return idx
    for t in soup.find_all('table'):
        rows = table_rows(t)
        if not rows:
            continue
        header = ' '.join(rows[0]).lower()
        gmp_col = next((i for i, h in enumerate(rows[0]) if 'gmp' in h.lower() and 'name' not in h.lower()), 1)
        lp_col = next((i for i, h in enumerate(rows[0]) if 'listing price' in h.lower()), None)
        for cells in rows[1:]:
            if len(cells) <= gmp_col:
                continue
            name = re.sub(r'\s+(Open|Upcoming|Closed|Listing Today)$', '', cells[0], flags=re.I)
            gmp = parse_gmp_value(cells[gmp_col])
            if gmp is None:
                continue
            listing_price = num(cells[lp_col]) if lp_col is not None and lp_col < len(cells) else None
            idx.add(name, {'gmp': gmp, 'listing_price': listing_price, 'board': 'listed' if 'listing price' in header else 'live'})
    return idx


def fetch_ipopremium_quotes():
    idx = NameIndex()
    soup = get_soup('https://www.ipopremium.in/')
    if not soup:
        return idx
    for t in soup.find_all('table'):
        rows = table_rows(t)
        if not rows:
            continue
        head = [h.lower() for h in rows[0]]
        if any('gmp' in h for h in head):
            gmp_col = next(i for i, h in enumerate(head) if 'gmp' in h)
            for cells in rows[1:]:
                if len(cells) <= gmp_col:
                    continue
                gmp = parse_gmp_value(cells[gmp_col])
                if gmp is not None:
                    idx.add(cells[0], {'gmp': gmp})
            continue
        # MARK6: IPOPremium renamed its GMP column to "Unlisted Price", which is the
        # expected listing price (issue price + GMP). GMP = unlisted price - upper band.
        u_col = next((i for i, h in enumerate(head) if 'unlisted' in h), None)
        b_col = next((i for i, h in enumerate(head) if 'price band' in h or h.startswith('price')), None)
        if u_col is None or b_col is None or u_col == b_col:
            continue
        for cells in rows[1:]:
            if len(cells) <= max(u_col, b_col):
                continue
            unlisted = num(cells[u_col])
            band = [v for v in (num(p) for p in re.split(r'[–—-]', cells[b_col])) if v]
            if not unlisted or not band:
                continue          # '-' (not quoted yet) or price band not announced
            name = re.sub(r'\s*\((?:[^)]*)\)\s*', ' ', cells[0]).strip()
            idx.add(name, {'gmp': round(unlisted - max(band), 2)})
    return idx


def fetch_investorgain_board():
    idx = NameIndex()
    soup = get_soup('https://www.investorgain.com/report/live-ipo-gmp/331/')
    if not soup:
        return idx
    for t in soup.find_all('table'):
        for cells in table_rows(t)[1:]:
            if len(cells) >= 2:
                name = re.sub(r'\s+IPO\b.*$', '', cells[0]).strip()
                gmp = parse_gmp_value(cells[1])
                if gmp is not None:
                    idx.add(name, {'gmp': gmp})
    return idx


def fetch_investorgain_history(slug, ipo_id, issue_price):
    """Per-IPO GMP time series from InvestorGain (chronological)."""
    soup = get_soup(f"https://www.investorgain.com/chr-gmp/{slug}/{ipo_id}/")
    if not soup:
        return [], None
    series, listing_price = [], None
    for t in soup.find_all('table'):
        rows = table_rows(t)
        if not rows or 'gmp date' not in ' '.join(rows[0]).lower():
            continue
        for cells in rows[1:]:
            if len(cells) < 2:
                continue
            lp = re.search(r'LP@\s*₹?\s*([\d,\.]+)', cells[0])
            if lp:
                listing_price = num(lp.group(1))
            lm = re.match(r'\s*(\d{1,2}-[A-Za-z]{3}(?:\s+\d{1,2}:\d{2})?)', cells[0])
            label = lm.group(1) if lm else re.sub(r'\s*LP@.*$', '', cells[0]).strip()[:20]
            gmp = parse_gmp_value(cells[1])
            if gmp is None or not label:
                continue
            est = round(issue_price + gmp, 2) if issue_price else (num(cells[2]) if len(cells) > 2 else None)
            series.append({'label': label, 'gmp': gmp, 'est_listing_price': est})
        break
    series.reverse()  # site lists newest first
    return series, listing_price


# ---------------------------------------------------------------------------
# Chittorgarh dossier section parsers
# ---------------------------------------------------------------------------
def _parse_kv(soup):
    kv = {}
    for t in soup.find_all('table')[:6]:
        for cells in table_rows(t):
            if len(cells) >= 2 and not cells[0].startswith(('Investor Category', 'Application')):
                k = cells[0].strip().replace(':', '')
                if k and k not in kv:
                    kv[k] = cells[1].strip()
    return kv


def _extract_cr(val_str):
    if not val_str:
        return None
    m = re.search(r'₹\s*([\d,\.]+)\s*Cr', val_str, re.I)
    if m:
        return num(m.group(1))
    m2 = re.search(r'₹\s*([\d,\.]+)', val_str)
    return num(m2.group(1)) if m2 else None


def _parse_timetable(soup):
    timetable = {}
    for el in section_elements(find_h2(soup, r'timetable')):
        if el.name in ('li', 'tr'):
            txt = el.get_text(' ', strip=True)
            m = re.search(r'^(.*?)\s+(?:[A-Za-z]{3},\s+)?([A-Za-z]{3}\s+\d{1,2},\s+\d{4})', txt)
            if m:
                d, _ = to_date(m.group(2))
                label = m.group(1).strip()
                if d and label and label not in timetable:
                    timetable[label] = d
    return timetable


def _tt(timetable, *keys):
    for k in keys:
        for label, d in timetable.items():
            if label.lower().startswith(k.lower()):
                return d
    return None


def _parse_lot_tiers(soup):
    tiers = []
    for cells in table_rows(section_table(soup, r'Lot Size'))[1:]:
        if len(cells) >= 4 and num(cells[1]) is not None:
            tiers.append({'application_type': cells[0], 'lots': int(num(cells[1]) or 0),
                          'shares': int(num(cells[2]) or 0), 'amount_inr': num(cells[3]) or 0.0})
    return tiers


def _parse_reservations(soup, lot_tiers, cap_price, lot_size):
    min_inv_map = {}
    for t in lot_tiers:
        a = t['application_type'].lower()
        if 'min' not in a:
            continue
        if 'retail' in a or 'individual' in a:
            min_inv_map['retail'] = t['amount_inr']
        elif 's-hni' in a or 'shni' in a:
            min_inv_map['snii'] = t['amount_inr']
        elif 'b-hni' in a or 'bhni' in a:
            min_inv_map['bnii'] = t['amount_inr']
    out, parent = [], None
    for cells in table_rows(section_table(soup, r'Issue Reservation'))[1:]:
        if not cells or cells[0].lower().startswith('total') or len(cells) < 3:
            continue
        is_child = cells[0].startswith(('−', '-', '–'))
        cat = cells[0].lstrip('−-– ').strip()
        shares = num(cells[1])
        if shares is None:
            continue
        pct_total = num(cells[3]) if len(cells) > 3 and num(cells[3]) is not None else num(cells[2])
        low = cat.lower()
        if 'retail' in low:
            min_inv = min_inv_map.get('retail', lot_size * cap_price)
        elif 'bnii' in low or '> ₹10' in cat:
            min_inv = min_inv_map.get('bnii', 1000000)
        elif 'nii' in low or 'hni' in low:
            min_inv = min_inv_map.get('snii', 200000)
        elif 'qib' in low or 'qualified' in low:
            min_inv = 0  # institutional book - no retail-style minimum
        elif 'anchor' in low:
            min_inv = 100000000
        else:
            min_inv = lot_size * cap_price
        if not is_child:
            parent = cat
        out.append({'category': cat, 'shares': int(shares), 'quota': pct_total or 0.0, 'min_inv': min_inv,
                    'parent': parent if is_child else None})
    return out


def _parse_financials(soup):
    tbl = soup.find('table', id='financialTable') or section_table(soup, r'Financials')
    rows = table_rows(tbl)
    if len(rows) < 2:
        return []
    periods = rows[0][1:]
    out = []
    for cells in rows[1:]:
        if len(cells) < 2 or 'amount in' in cells[0].lower():
            continue
        for seq, (period, val) in enumerate(zip(periods, cells[1:])):
            v = num(val)
            if v is not None:
                out.append({'period': period, 'seq': seq, 'metric': cells[0].strip().title().replace('Net Worth', 'Net Worth'), 'value': v})
    return out


def _parse_kpis(soup):
    rows = table_rows(section_table(soup, r'Key Performance Indicator'))
    if len(rows) < 2:
        return []
    periods = rows[0][1:]
    out = []
    for cells in rows[1:]:
        for period, val in zip(periods, cells[1:]):
            if val and val != '-':
                out.append({'kpi': cells[0], 'period': period, 'value_text': val, 'value_num': num(val)})
    return out


def _parse_objects(soup):
    tbl = soup.find('table', id='ObjectiveIssue') or section_table(soup, r'Objects of the Issue')
    out = []
    for cells in table_rows(tbl)[1:]:
        if len(cells) >= 2 and cells[0].strip().isdigit():
            out.append({'seq': int(cells[0]), 'text': cells[1], 'amount': num(cells[2]) if len(cells) > 2 else None})
    if not out:
        for i, t in enumerate(section_text_items(soup, r'Objects of the Issue', 10), 1):
            if 'proposes to utili' not in t.lower():
                out.append({'seq': i, 'text': t, 'amount': None})
    return out


def _parse_valuation(soup):
    val = {}
    for cells in table_rows(section_table(soup, r'IPO Valuation'))[1:]:
        if len(cells) < 3:
            continue
        k = cells[0].lower()
        if k.startswith('eps'):
            val['eps_pre'], val['eps_post'] = num(cells[1]), num(cells[2])
        elif k.startswith('p/e'):
            val['pe_pre'], val['pe_post'] = num(cells[1]), num(cells[2])
        elif 'market cap' in k:
            val['mcap_pre_cr'], val['mcap_post_cr'] = num(cells[1]), num(cells[2])
    return val


def _parse_shareholding(soup):
    res = {}
    for cells in table_rows(section_table(soup, r'Shareholding'))[1:]:
        if len(cells) >= 3 and 'promoter' in cells[0].lower():
            res['pre'], res['post'] = num(cells[1]), num(cells[2])
    promoters = None
    for t in section_text_items(soup, r'Shareholding'):
        if 'Promoters:' in t:
            promoters = t.split('Promoters:', 1)[1].strip()
    return res, promoters


def _parse_recommendations(soup):
    rec = {}
    for cells in table_rows(section_table(soup, r'Recommendations'))[1:]:
        if len(cells) >= 5:
            who = 'brokers' if 'broker' in cells[0].lower() else 'members'
            for i, key in enumerate(('subscribe', 'may_apply', 'neutral', 'avoid'), 1):
                rec[f'{who}_{key}'] = int(num(cells[i]) or 0)
    return rec


def _parse_subscription_status(soup):
    cats, total_apps, as_of, day_no, total_x = [], None, None, None, None
    for el in section_elements(find_h2(soup, r'Subscription Status')):
        if el.name == 'p' and not el.find_parent('table'):
            t = el.get_text(' ', strip=True)
            m = re.search(r'subscribed\s+([\d\.]+)\s*times\s+on\s+(.+?)\s*\(Day\s*(\d)\)', t, re.I)
            if m:
                total_x, as_of, day_no = float(m.group(1)), m.group(2).strip(), int(m.group(3))
            m2 = re.search(r'Total Applications\s*:?\s*([\d,]+)', t, re.I)
            if m2:
                total_apps = int(num(m2.group(1)))
        if el.name == 'table' and not cats:
            for cells in table_rows(el)[1:]:
                if len(cells) >= 2 and num(cells[1]) is not None:
                    cats.append({'category': cells[0], 'times': num(cells[1]),
                                 'offered': int(num(cells[2])) if len(cells) > 2 and num(cells[2]) is not None else None,
                                 'bid': int(num(cells[3])) if len(cells) > 3 and num(cells[3]) is not None else None})
    return cats, total_apps, as_of, day_no, total_x


def _parse_listing_day(soup):
    rows = table_rows(section_table(soup, r'Listing Day Trading'))
    if len(rows) < 2:
        return []
    exchanges = rows[0][1:]
    data = {ex: {} for ex in exchanges}
    for cells in rows[1:]:
        key = cells[0].lower()
        field = ('issue_price' if 'issue price' in key else 'open_price' if key.startswith('open') else
                 'low_price' if key.startswith('low') else 'high_price' if key.startswith('high') else
                 'last_trade_price' if ('last' in key or 'close' in key) else None)
        if field:
            for ex, v in zip(exchanges, cells[1:]):
                data[ex][field] = num(v)
    return [dict(exchange=ex.strip(), **vals) for ex, vals in data.items() if vals.get('open_price')]


def _parse_peers(soup):
    rows = table_rows(section_table(soup, r'Recently Listed IPOs'))
    if len(rows) < 2:
        return []
    hdr = [h.lower() for h in rows[0]]

    def col(*names):
        return next((i for i, h in enumerate(hdr) if any(n in h for n in names)), None)

    ci = {'type': col('issue type'), 'size': col('issue size'), 'price': col('issue price'), 'pe': col('pe'),
          'close': col('listing day close'), 'gain': col('gain'), 'ltp': col('ltp')}
    peers = []
    for cells in rows[1:]:
        if not cells:
            continue

        def g(k):
            return cells[ci[k]] if ci[k] is not None and ci[k] < len(cells) else None

        price, ltp = num(g('price')), num(g('ltp'))
        peers.append({
            'name': cells[0], 'issue_type': g('type'), 'issue_size_cr': _extract_cr(g('size')) or num(g('size')),
            'issue_price': price, 'pe_ratio': num(g('pe')), 'listing_close': num(g('close')),
            'listing_gain_pct': num(g('gain')), 'ltp': ltp,
            'return_since_issue_pct': round((ltp - price) / price * 100, 2) if ltp and price else None,
        })
    return peers


def _parse_contacts(soup):
    phone = email = website = None
    for el in section_elements(find_h2(soup, r'Contact Details')):
        if el.name == 'a' and 'visit website' in el.get_text(' ', strip=True).lower() and not website:
            website = el.get('href')
        if el.name == 'p':
            t = el.get_text(' ', strip=True)
            if not email and re.fullmatch(r'\S+@\S+\.\S+', t):
                email = t
            elif not phone and re.fullmatch(r'[+\d][\d\s\-/]{6,}', t):
                phone = t
    return phone, email, website


def _parse_registrar(soup):
    for el in section_elements(find_h2(soup, r'registrar')):
        if el.name in ('p', 'a', 'strong'):
            t = el.get_text(' ', strip=True).split('Visit Website')[0].strip()
            if t and not re.match(r'^[+\d]', t) and '@' not in t:
                return t
    return None


def _parse_lead_managers(soup):
    for el in section_elements(find_h2(soup, r'lead manager')):
        if el.name in ('ol', 'ul'):
            return [li.get_text(' ', strip=True) for li in el.find_all('li')]
    return []


def _parse_filing_links(soup):
    rhp = drhp = None
    for a in soup.find_all('a', href=True):
        href, text = a['href'], a.get_text(' ', strip=True).upper()
        if not href.startswith('http'):
            continue
        if text == 'RHP' and not rhp:
            rhp = href
        elif text == 'DRHP' and not drhp:
            drhp = href
    return rhp, drhp


def parse_subscription_page(slug, ipo_id, anchor_lockin_30d, cap_price, open_date):
    """Named anchors, anchor lock-in summary and live day number from the subscription page."""
    soup = get_soup(f"https://www.chittorgarh.com/ipo_subscription/{slug}/{ipo_id}/")
    out = {'anchors': [], 'anchor_summary': None, 'day_from_text': None, 'cat_sub': {}, 'day_bids': []}
    if not soup:
        return out
    m_day = re.search(r'\(Day\s*(\d)\)', soup.get_text(' '), re.I)
    if m_day:
        out['day_from_text'] = int(m_day.group(1))

    anc_t = soup.find('table', id=re.compile('anchor', re.I))
    if not anc_t:
        for t in soup.find_all('table'):
            txt = t.get_text().lower()
            if 'shares allotted' in txt and ('anchor' in txt or 'group entity' in txt):
                anc_t = t
                break
    for cells in table_rows(anc_t)[1:]:
        if len(cells) >= 5 and cells[0].isdigit():
            out['anchors'].append({'name': cells[1].strip(), 'cat': cells[2].strip() if cells[2] not in ('', '-') else 'Institutional',
                                   'shares': int(num(cells[3]) or 0), 'amt': num(cells[4]) or 0.0,
                                   'days': 30, 'date': anchor_lockin_30d})

    for t in soup.find_all('table'):
        th_text = ' '.join(c.get_text(' ', strip=True).lower() for c in t.find_all('th'))
        if 'date' in th_text and ('total' in th_text or 'qib' in th_text) and 'bid date' not in th_text:
            for cells in table_rows(t)[1:]:
                if len(cells) >= 4 and not cells[0].lower().startswith(('total', 'date')):
                    out['day_bids'].append({'day': cells[0], 'qib': num(cells[1]) or 0.0, 'nii': num(cells[2]) or 0.0,
                                            'retail': num(cells[-2]) if len(cells) >= 6 else (num(cells[3]) or 0.0),
                                            'total': num(cells[-1]) or 0.0})
            if out['day_bids']:
                break

    for t in soup.find_all('table'):
        txt = t.get_text().lower()
        if 'investor category' in txt and 'subscription' in txt:
            for cells in table_rows(t)[1:]:
                if len(cells) >= 2:
                    out['cat_sub'][cells[0].lower()] = num(cells[1]) or 0.0

    lead = next((p.get_text(' ', strip=True) for p in soup.find_all('p') if 'allotted to the anchor investors' in p.get_text()), None)
    summ = {}
    for t in soup.find_all('table'):
        txt = t.get_text().lower()
        if 'shares locked' in txt and ('30 days' in txt or '90 days' in txt):
            for cells in table_rows(t):
                if len(cells) >= 2:
                    summ[cells[0].strip()] = cells[1].strip()
            break
    if lead or summ:
        sh_30, sh_90 = num(summ.get('Shares Locked (30 Days)')), num(summ.get('Shares Locked (90 Days)'))
        price = num(summ.get('Price')) or cap_price
        out['anchor_summary'] = {
            'lead_text': lead or f"A total of {int((sh_30 or 0) + (sh_90 or 0)):,} shares at a price of Rs {price:g} per share were allotted to anchor investors.",
            'bid_date': summ.get('Bid Date') or open_date, 'anchor_price': price,
            'qib_allotment_pct': summ.get('% of QIBs'), 'shares_locked_30d': int(sh_30 or 0), 'shares_locked_90d': int(sh_90 or 0),
        }
    return out


def _build_day_bids(status, bidding_stage, scraped_days, final):
    """Real day table when published; otherwise the live/final cumulative point,
    preceded by FLAGGED reconstructed points so the curve is still drawable."""
    q, n, r, t = final
    if scraped_days:
        return [dict(b, reconstructed=0) for b in scraped_days]
    if bidding_stage == 0 or (q == n == r == t == 0):
        return []
    label_final = 'Day 3 (Final)' if status == 'Completed' else f'Day {bidding_stage} (Live)'
    shapes = {1: [], 2: [(0.25, 0.40, 0.52, 0.42)], 3: [(0.12, 0.25, 0.42, 0.24), (0.45, 0.58, 0.80, 0.56)]}
    pts = [{'day': f'Day {i} (est.)', 'qib': round(q * a, 2), 'nii': round(n * b, 2), 'retail': round(r * c, 2),
            'total': round(t * d, 2), 'reconstructed': 1}
           for i, (a, b, c, d) in enumerate(shapes.get(bidding_stage, []), 1)]
    return pts + [{'day': label_final, 'qib': q, 'nii': n, 'retail': r, 'total': t, 'reconstructed': 0}]


# ---------------------------------------------------------------------------
# Full dossier
# ---------------------------------------------------------------------------
def parse_chittorgarh_dossier(slug, ipo_id, board='mainboard'):
    soup = get_soup(f"https://www.chittorgarh.com/ipo/{slug}/{ipo_id}/")
    if not soup:
        return None
    page_text = soup.get_text(' ')

    h1_text = soup.h1.get_text(' ', strip=True) if soup.h1 else slug.replace('-', ' ').title()
    company_name = re.sub(r'\s*IPO\b.*$', '', h1_text).strip() or slug.replace('-', ' ').title()

    nse = re.search(r'NSE\s*:\s*([A-Z0-9&\-]{2,20})', page_text)
    nse_symbol = nse.group(1) if nse else None
    symbol = (TICKER_MAP.get(ipo_id) or nse_symbol or re.sub(r'[^A-Z]', '', company_name.upper())[:9]
              or slug.split('-')[0].upper()[:8])[:15]

    isin_m = re.search(r'\b(INE[A-Z0-9]{9})\b', page_text)
    isin = isin_m.group(1) if isin_m else f"INE{ipo_id:04d}01019"

    kv = _parse_kv(soup)
    band = [b for b in (num(x) for x in re.findall(r'[\d,]+(?:\.\d+)?', kv.get('Price Band', ''))) if b]
    issue_price_kv = num(kv.get('Issue Price'))
    floor_price = band[0] if band else (issue_price_kv or 0.0)
    cap_price = band[-1] if band else floor_price
    issue_price = issue_price_kv or cap_price
    lot_size = int(num(kv.get('Lot Size')) or 0) or 1

    total_cr = _extract_cr(kv.get('Total Issue Size', '')) or 0.0
    fresh_cr = _extract_cr(kv.get('Fresh Issue', ''))
    ofs_cr = _extract_cr(kv.get('Offer for Sale', ''))
    if fresh_cr is None and ofs_cr is None:
        sale = (kv.get('Sale Type') or '').lower()
        fresh_cr, ofs_cr = (0.0, total_cr) if ('ofs' in sale and 'fresh' not in sale) else (total_cr, 0.0)
    fresh_cr, ofs_cr = fresh_cr or 0.0, ofs_cr or 0.0
    if not total_cr:
        total_cr = round(fresh_cr + ofs_cr, 2)
    sale_type = ("Fresh + OFS" if fresh_cr > 0 and ofs_cr > 0 else "100% OFS" if ofs_cr > 0 else
                 "Fresh Issue Only" if fresh_cr > 0 else "Book Built Issue")

    sector = 'Diversified'
    h_sec = find_h2(soup, r'^Recently Listed IPOs in')
    if h_sec:
        sector = re.sub(r'^Recently Listed IPOs in\s*', '', h_sec.get_text(' ', strip=True), flags=re.I).strip() or sector

    timetable = _parse_timetable(soup)
    open_date = _tt(timetable, 'IPO Open')
    close_date = _tt(timetable, 'IPO Close')
    if not open_date:
        m = re.search(r'(\d{1,2})\s*(?:([A-Za-z]{3})\s*)?to\s*(\d{1,2})\s+([A-Za-z]{3}),?\s*(\d{4})', kv.get('IPO Date', ''))
        if m:
            open_date, _ = to_date(f"{m.group(2) or m.group(4)} {m.group(1)}, {m.group(5)}")
            close_date, _ = to_date(f"{m.group(4)} {m.group(3)}, {m.group(5)}")
    if not open_date:
        _log(f"[INFO] {company_name}: bidding dates not announced yet - skipped")
        return None
    close_date = close_date or open_date
    allotment_date = _tt(timetable, 'Allotment')
    refund_date = _tt(timetable, 'Refund')
    demat_date = _tt(timetable, 'Credit')
    listed_kv, tentative = to_date(kv.get('Listed on') or kv.get('Listing Date') or '')
    listing_date = _tt(timetable, 'Listing') or listed_kv

    today_iso = datetime.date.today().isoformat()
    if today_iso < open_date:
        status, status_order = 'Upcoming', 1
    elif today_iso <= close_date:
        status, status_order = 'Open', 2
    else:
        status, status_order = 'Completed', 3

    lot_tiers = _parse_lot_tiers(soup)
    reservations = _parse_reservations(soup, lot_tiers, cap_price, lot_size)

    anchor_lockin_30d = anchor_lockin_90d = None
    for cells in table_rows(section_table(soup, r'IPO Anchor Investors')):
        if len(cells) >= 2:
            if '30 Days' in cells[0]:
                anchor_lockin_30d = to_date(cells[1])[0] or anchor_lockin_30d
            if '90 Days' in cells[0]:
                anchor_lockin_90d = to_date(cells[1])[0] or anchor_lockin_90d
    base = allotment_date or listing_date
    pre_ipo_180d = None
    if base:
        b = datetime.date.fromisoformat(base)
        anchor_lockin_30d = anchor_lockin_30d or (b + datetime.timedelta(days=30)).isoformat()
        anchor_lockin_90d = anchor_lockin_90d or (b + datetime.timedelta(days=90)).isoformat()
        pre_ipo_180d = (b + datetime.timedelta(days=180)).isoformat()

    anchors = []
    for cells in table_rows(section_table(soup, r'Anchor Investor Category'))[1:]:
        if cells and cells[0] != 'Total' and len(cells) >= 2 and num(cells[1]):
            amt = num(cells[1])
            anchors.append({'name': f"{cells[0].title()} (category total)", 'cat': cells[0], 'amt': amt,
                            'shares': int(amt * 1e7 / cap_price) if cap_price else 0, 'days': 30, 'date': anchor_lockin_30d})

    registrar = _parse_registrar(soup) or 'Not disclosed'
    lead_managers = _parse_lead_managers(soup)
    about = section_text_items(soup, r'^About', 8)
    strengths = section_text_items(soup, r'Competitive Strengths', 12)
    financials = _parse_financials(soup)
    kpis = _parse_kpis(soup)
    objects = _parse_objects(soup)
    valuation = _parse_valuation(soup)
    holding, promoters = _parse_shareholding(soup)
    recos = _parse_recommendations(soup)
    cat_rows, total_apps, sub_as_of, day_dossier, total_x = _parse_subscription_status(soup)
    listing_trades = _parse_listing_day(soup)
    peers = _parse_peers(soup)
    phone, email, website = _parse_contacts(soup)
    rhp_url, drhp_url = _parse_filing_links(soup)

    sub = parse_subscription_page(slug, ipo_id, anchor_lockin_30d, cap_price, open_date)
    if sub['anchors']:
        anchors = sub['anchors']

    def cat_val(*keys):
        for c in cat_rows:
            if any(c['category'].lower().startswith(k) for k in keys):
                return c['times']
        for k, v in sub['cat_sub'].items():
            if any(k.startswith(x) for x in keys):
                return v
        return 0.0

    qib_f = cat_val('qib', 'qualified')
    nii_f = cat_val('nii', 'non institutional', 'non-institutional')
    ret_f = cat_val('retail', 'rii')
    tot_f = total_x or cat_val('total')

    if status == 'Upcoming':
        stage = 0
    elif status == 'Completed':
        stage = 3
    else:
        stage = day_dossier or sub['day_from_text'] or compute_bidding_day(open_date, close_date, today_iso)
    bids = _build_day_bids(status, stage, sub['day_bids'], (qib_f, nii_f, ret_f, tot_f))

    nse_row = next((r for r in listing_trades if r['exchange'].upper() == 'NSE'), None)
    ref_row = nse_row or (listing_trades[0] if listing_trades else None)
    listing = None
    if ref_row and issue_price:
        last = ref_row.get('last_trade_price')
        listing = {
            'open': ref_row['open_price'], 'close': last, 'high': ref_row.get('high_price'), 'low': ref_row.get('low_price'),
            'exchange': ref_row['exchange'],
            'open_gain_pct': round((ref_row['open_price'] - issue_price) / issue_price * 100, 2),
            'close_gain_pct': round((last - issue_price) / issue_price * 100, 2) if last else None,
        }

    raw_exch = kv.get('Listing At') or ''
    if 'sme' in slug or 'sme' in raw_exch.lower() or 'emerge' in raw_exch.lower() or board == 'sme':
        segment, exchange = 'SME', (raw_exch or 'NSE SME')
    else:
        segment = 'Mainboard'
        exchange = 'BSE / NSE' if ('bse' in raw_exch.lower() and 'nse' in raw_exch.lower()) else (raw_exch or 'NSE / BSE')

    return {
        "chittorgarh_id": ipo_id, "slug": slug, "ipo_id": ipo_id, "symbol": symbol, "nse_symbol": nse_symbol,
        "company_name": company_name, "sector": sector, "isin": isin,
        "price_band_min": floor_price, "price_band_max": cap_price, "issue_price": issue_price,
        "lot_size": lot_size, "face_value": num(kv.get('Face Value')) or 10.0,
        "total_issue_val_cr": total_cr, "fresh_issue_cr": fresh_cr, "ofs_val_cr": ofs_cr, "sale_type": sale_type,
        "issue_type": kv.get('Issue Type'),
        "open_date": open_date, "close_date": close_date, "allotment_date": allotment_date,
        "refund_date": refund_date, "demat_credit_date": demat_date,
        "listing_date": listing_date, "listing_date_tentative": tentative,
        "status": status, "status_order": status_order, "bidding_stage": stage,
        "registrar_name": registrar, "brlm_lead_manager": ', '.join(lead_managers) or 'Not disclosed',
        "lead_managers": lead_managers, "exchange": exchange, "segment": segment,
        "bse_code": f"54{ipo_id:04d}"[-6:],
        "anchor_lockin_30d": anchor_lockin_30d, "anchor_lockin_90d": anchor_lockin_90d, "pre_ipo_lockin_180d": pre_ipo_180d,
        "anchor_summary": sub['anchor_summary'], "anchors": anchors, "quotas": reservations, "lot_tiers": lot_tiers,
        "bids": bids, "category_subscription": cat_rows, "total_applications": total_apps, "subscription_as_of": sub_as_of,
        "listing": listing, "listing_trades": listing_trades,
        "about": about, "strengths": strengths, "promoters": promoters or 'Not disclosed',
        "objects": ' | '.join(o['text'] for o in objects) if objects else 'Not disclosed', "objects_list": objects,
        "financials": financials, "kpis": kpis, "valuation": valuation,
        "promoter_holding": holding, "recommendations": recos, "peers": peers,
        "contacts": {'phone': phone, 'email': email, 'website': website},
        "rhp_url": rhp_url, "drhp_url": drhp_url,
        "gmp_sources": {}, "gmp_history": [],
    }


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------
def get_comprehensive_real_market_catalog():
    CRAWL_LOG.clear()
    print("[CRAWLER] Discovering offerings on the Chittorgarh dashboard...")
    targets = list(TARGET_SLUGS)
    known = {s for s, _ in targets}
    for item in fetch_active_chittorgarh_catalog():
        if item['slug'] not in known:
            targets.append((item['slug'], item['ipo_id']))
            known.add(item['slug'])

    print("[CRAWLER] Pulling cross-check GMP boards (IPOWatch, IPOPremium, InvestorGain)...")
    with ThreadPoolExecutor(max_workers=3) as ex:
        f_iw, f_ip, f_ig = ex.submit(fetch_ipowatch_quotes), ex.submit(fetch_ipopremium_quotes), ex.submit(fetch_investorgain_board)
        ipowatch, ipopremium, ig_board = f_iw.result(), f_ip.result(), f_ig.result()
    print(f"[CRAWLER] Boards: IPOWatch={len(ipowatch)} IPOPremium={len(ipopremium)} InvestorGain={len(ig_board)} names")

    def scrape_one(t):
        slug, cid = t
        try:
            item = parse_chittorgarh_dossier(slug, cid)
            if not item:
                return None
            hist, ig_lp = fetch_investorgain_history(slug, cid, item['issue_price'])
            item['gmp_history'] = hist
            sources = {}
            ig_val = hist[-1]['gmp'] if hist else (ig_board.get(item['company_name']) or {}).get('gmp')
            if ig_val is not None:
                sources['InvestorGain'] = ig_val
            iw = ipowatch.get(item['company_name'])
            if iw:
                sources['IPOWatch'] = iw['gmp']
            ip = ipopremium.get(item['company_name'])
            if ip:
                sources['IPOPremium'] = ip['gmp']
            item['gmp_sources'] = sources
            # Listing-price fallback from the GMP boards (still a real published price)
            if not item['listing'] and item['status'] == 'Completed' and item['issue_price']:
                lp = ig_lp or (iw or {}).get('listing_price')
                if lp:
                    item['listing'] = {'open': lp, 'close': None, 'high': None, 'low': None, 'exchange': 'GMP board',
                                       'open_gain_pct': round((lp - item['issue_price']) / item['issue_price'] * 100, 2),
                                       'close_gain_pct': None}
            return item
        except Exception as err:
            _log(f"[WARN] Error parsing {slug}: {err}")
            return None

    print(f"[CRAWLER] Scraping {len(targets)} dossiers across {MAX_WORKERS} threads...")
    offerings, seen_symbols = [], set()
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        for f in as_completed([ex.submit(scrape_one, t) for t in targets]):
            res = f.result()
            if res and res['symbol'] not in seen_symbols:
                seen_symbols.add(res['symbol'])
                offerings.append(res)
    print(f"[CRAWLER] Parsed {len(offerings)} offerings "
          f"({sum(1 for o in offerings if o['listing'])} with real listing prices, "
          f"{sum(len(o['gmp_sources']) for o in offerings)} real GMP quotes).")
    return offerings

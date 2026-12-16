"""
ИСТОЧНИКИ — прямое чтение сайтов каталога (16.12.2026, решение владельца: один сборщик — Trend Radar Bot).
Порядок для каждого сайта: своя RSS/Atom → карта новостей (news sitemap) → страница новостей → поиск Bing по ОДНОМУ сайту (в ответе прямая ссылка)
→ Google News по ОДНОМУ сайту, ссылка раскрывается до самой статьи. Ссылка в выгрузке всегда ведёт на сайт издания.
Ничего не обходим: закрыто или требует проверку — путь считается нерабочим, берётся следующий.
"""
import html as _html, json, re, time, threading
from datetime import datetime, timezone, timedelta
from urllib.parse import urlparse, urljoin, parse_qs, quote, unquote
import feedparser, requests

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
_tl = threading.local()
_host_lock, _host_next = threading.Lock(), {}
HOST_GAP = {"news.google.com": 1.5, "www.bing.com": 0.7}
MAX_BYTES = 6_000_000


def _sess():
    if not hasattr(_tl, "s"):
        _tl.s = requests.Session(); _tl.s.headers.update({"User-Agent": UA, "Accept-Language": "en;q=0.9,*;q=0.5"})
    return _tl.s


def _gap(url):
    h = urlparse(url).netloc.lower(); g = HOST_GAP.get(h, 0.15)
    with _host_lock:
        t = max(time.time(), _host_next.get(h, 0)); _host_next[h] = t + g
    d = t - time.time()
    if d > 0: time.sleep(d)


def get(url, timeout=12, total=25, accept="*/*", data=None, headers=None):
    """→ (код или текст ошибки, байты, итоговый адрес). Общий предел времени — чтобы один медленный сайт не держал весь запуск."""
    _gap(url); t0 = time.time()
    try:
        hd = {"Accept": accept, **(headers or {})}
        r = (_sess().post(url, data=data, timeout=(8, timeout), headers=hd) if data is not None else _sess().get(url, timeout=(8, timeout), stream=True, headers=hd))
        buf = b""
        for ch in r.iter_content(65536):
            buf += ch
            if len(buf) > MAX_BYTES: break
            if time.time() - t0 > total: r.close(); return "медленно", b"", url
        r.close()
        return r.status_code, buf, r.url
    except requests.exceptions.Timeout: return "таймаут", b"", url
    except requests.exceptions.SSLError: return "сертификат", b"", url
    except Exception as e: return "нет связи: " + type(e).__name__, b"", url


def host(u):
    h = urlparse(u or "").netloc.lower().split(":")[0]
    return h[4:] if h.startswith("www.") else h


def on_site(u, d):
    h = host(u); d = d.split("/")[0]; d = d[4:] if d.startswith("www.") else d
    return h == d or h.endswith("." + d)


def text(b):
    m = re.search(rb'charset=["\']?([\w-]+)', b[:3000], re.I)
    for enc in ([m.group(1).decode("ascii", "ignore")] if m else []) + ["utf-8"]:
        try: return b.decode(enc)
        except Exception: pass
    return b.decode("utf-8", "replace")


def strip(s): return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


MON = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
MONX = {"januar": 1, "janvier": 1, "gennaio": 1, "enero": 1, "februar": 2, "février": 2, "febbraio": 2, "febrero": 2, "märz": 3, "mars": 3, "marzo": 3, "april": 4, "avril": 4, "aprile": 4, "abril": 4,
        "mai": 5, "maggio": 5, "mayo": 5, "mei": 5, "juni": 6, "juin": 6, "giugno": 6, "junio": 6, "juli": 7, "juillet": 7, "luglio": 7, "julio": 7, "august": 8, "août": 8, "agosto": 8, "augustus": 8,
        "september": 9, "septembre": 9, "settembre": 9, "septiembre": 9, "oktober": 10, "octobre": 10, "ottobre": 10, "octubre": 10, "november": 11, "novembre": 11, "noviembre": 11,
        "dezember": 12, "décembre": 12, "dicembre": 12, "diciembre": 12, "december": 12, "desember": 12, "grudnia": 12, "listopada": 11, "prosince": 12, "dezembro": 12, "joulukuuta": 12}


def _mon(w):
    w = w.lower().strip("."); return MONX.get(w) or MON.get(w[:3])


def iso(s):
    """Дата-время из метаданных → datetime UTC; второе значение — есть ли в ней время."""
    s = (s or "").strip()
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)(?:[T ](\d\d):(\d\d)(?::(\d\d))?(?:\.\d+)?\s*(Z|[+-]\d\d:?\d\d)?)?", s)
    if not m: return None, False
    try:
        y, mo, d = int(m[1]), int(m[2]), int(m[3])
        if m[4] is None: return datetime(y, mo, d, tzinfo=timezone.utc), False
        tz = m[7]; off = 0
        if tz and tz != "Z": off = (1 if tz[0] == "+" else -1) * (int(tz[1:3]) * 60 + int(tz[-2:]))
        return datetime(y, mo, d, int(m[4]), int(m[5]), int(m[6] or 0), tzinfo=timezone.utc) - timedelta(minutes=off), True
    except ValueError: return None, False


def any_date(s):
    """Дата словами или цифрами рядом с заголовком (только день)."""
    for rx, f in ((r"(20\d\d)[-/.](\d{1,2})[-/.](\d{1,2})", lambda m: (int(m[1]), int(m[2]), int(m[3]))),
                  (r"\b(\d{1,2})[./](\d{1,2})[./](20\d\d)", lambda m: (int(m[3]), int(m[2]), int(m[1])) if int(m[2]) <= 12 else (int(m[3]), int(m[1]), int(m[2]))),
                  (r"\b(\d{1,2})(?:st|nd|rd|th|\.)?\s+(?:de\s+)?([A-Za-zÀ-ÿ]{3,12})\.?,?\s+(?:de\s+)?(20\d\d)", lambda m: (int(m[3]), _mon(m[2]), int(m[1]))),
                  (r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(20\d\d)", lambda m: (int(m[3]), _mon(m[1]), int(m[2])))):
        for m in re.finditer(rx, s or ""):
            try:
                y, mo, d = f(m)
                if mo: return datetime(y, mo, d, tzinfo=timezone.utc)
            except Exception: pass
    return None


def _row(title, link, dt, has_time=True, summary=""):
    return {"title": strip(title), "link": (link or "").strip(), "dt": dt, "time": has_time, "summary": strip(summary)[:500]}


def read_rss(b, base=""):
    f = feedparser.parse(b); out = []
    for e in f.entries[:150]:
        p = e.get("published_parsed") or e.get("updated_parsed"); dt, ht = None, True
        if p:
            try: dt = datetime(*p[:6], tzinfo=timezone.utc)
            except Exception: dt = None
        raw = e.get("published") or e.get("updated") or e.get("dc_date") or ""
        if dt is None: dt, ht = iso(raw)
        if dt is None and raw: dt, ht = any_date(raw), False
        if dt is not None and dt.hour == dt.minute == dt.second == 0: ht = False
        l = e.get("link") or (e.get("id") if str(e.get("id", "")).startswith("http") else "")
        if l and e.get("title"): out.append(_row(e["title"], urljoin(base, l), dt, ht, e.get("summary", "")))
    return out


def read_sitemap(b, depth=0, base=""):
    t = text(b); out = []
    if "<sitemapindex" in t[:3000] and depth < 2:
        kids = [(_html.unescape(m[1].strip()), (re.search(r"<lastmod>\s*([^<]+)", m[0]) or [None, ""])[1]) for m in re.finditer(r"<sitemap>.*?<loc>\s*(?:<!\[CDATA\[)?([^<\]]+).*?</sitemap>", t, re.S)]
        news = [k for k in kids if re.search(r"news|article|latest|today", k[0], re.I)] or kids
        news.sort(key=lambda k: k[1], reverse=True)
        for u, _ in news[:2]:
            c, bb, _u = get(u)
            if c == 200: out += read_sitemap(bb, depth + 1)
        return out
    for m in re.finditer(r"<url>(.*?)</url>", t, re.S):
        x = m[1]; loc = re.search(r"<loc>\s*(?:<!\[CDATA\[)?([^<\]]+)", x); ti = re.search(r"<news:title>\s*(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?\s*</news:title>", x, re.S); d = re.search(r"<news:publication_date>\s*([^<]+)", x)
        if loc and ti and d:
            dt, ht = iso(d[1]); out.append(_row(ti[1], _html.unescape(loc[1].strip()), dt, ht))
    out.sort(key=lambda r: r["dt"] or datetime(1970, 1, 1, tzinfo=timezone.utc), reverse=True)
    return out[:150]


SKIP_HREF = re.compile(r"(javascript:|mailto:|tel:|#|/tag/|/tags/|/author|/category/|/login|/contact|/about|/privacy|/cookie|facebook\.|twitter\.|youtube\.|instagram\.|linkedin\.|\.(?:pdf|jpg|png|zip|docx?|xlsx?)$)", re.I)


def page_links(b, base, d):
    """Ссылки-новости со страницы: заголовок, адрес, дата рядом или в адресе."""
    t = re.sub(r"<(script|style|noscript)\b.*?</\1>", " ", text(b), flags=re.S | re.I); out, seen = [], set(); A = list(re.finditer(r"<a\b([^>]*)>(.*?)</a>", t, re.S | re.I))
    for i, m in enumerate(A):
        h = re.search(r'href\s*=\s*["\']?([^"\'\s>]+)', m[1], re.I)
        if not h or SKIP_HREF.search(h[1]): continue
        u = urljoin(base, _html.unescape(h[1])).split("#")[0]; ti = strip(m[2])
        if not on_site(u, d) or len(urlparse(u).path) < 8: continue
        if len(ti) < 25:
            a = re.search(r'(?:title|aria-label)\s*=\s*"([^"]{25,})"', m[1]); ti = strip(a[1]) if a else ti
        if len(ti) < 25 or len(ti) > 300 or u in seen: continue
        seen.add(u); dt = None; ht = False
        mu = re.search(r"/(20\d\d)[/-]?(\d\d)[/-]?(\d\d)(?:[/_-]|\d*)", u)
        if mu:
            try: dt = datetime(int(mu[1]), int(mu[2]), int(mu[3]), tzinfo=timezone.utc)
            except ValueError: dt = None
        if dt is None:
            lo = A[i - 1].end() if i else 0; hi = A[i + 1].start() if i + 1 < len(A) else len(t)
            near = t[max(lo, m.start() - 500):m.start()] + " | " + m[0] + " | " + t[m.end():min(hi, m.end() + 500)]
            z = re.search(r'datetime\s*=\s*"([^"]+)"', near)
            if z: dt, ht = iso(z[1])
            if dt is None: dt = any_date(strip(near))
        out.append(_row(ti, u, dt, ht))
    return out[:80]


META = (r'(?:property|name|itemprop)\s*=\s*["\'](?:article:published_time|og:published_time|datePublished|date|pubdate|publishdate|dcterms\.(?:created|date|issued)|DC\.date(?:\.issued)?|parsely-pub-date)["\'][^>]*content\s*=\s*["\']([^"\']+)',
        r'content\s*=\s*["\']([^"\']+)["\'][^>]*(?:property|name|itemprop)\s*=\s*["\'](?:article:published_time|datePublished|date|dcterms\.(?:created|date|issued))["\']',
        r'"datePublished"\s*:\s*"([^"]+)"', r'<time[^>]*datetime\s*=\s*["\']([^"\']+)')


def article_date(u):
    c, b, _ = get(u, timeout=10, total=15)
    if c != 200: return None, False
    t = text(b)
    for rx in META:
        for m in re.finditer(rx, t[:400000], re.I):
            dt, ht = iso(m[1])
            if dt is None: dt, ht = any_date(m[1]), False
            if dt: return dt, ht
    h1 = re.search(r"<h1\b", t, re.I)
    return (any_date(strip(t[max(0, h1.start() - 1500):h1.start() + 3000])), False) if h1 else (None, False)


def read_page(b, base, d, known=None, limit=6, now=None):
    """Страница новостей. Дату, которой нет рядом с заголовком, читаем с самой статьи — только у новых ссылок и не больше limit за раз."""
    rows = page_links(b, base, d); left = limit
    for r in rows:
        if r["dt"] is None and left > 0 and (known is None or r["link"] not in known):
            left -= 1; r["dt"], r["time"] = article_date(r["link"]); r["asked"] = True
    return rows


def bing_url(d, q=""):
    return "https://www.bing.com/news/search?q=" + quote(("site:" + d + " " + q).strip()) + "&format=rss&setlang=en&qft=" + quote('interval="7"+sortbydate="1"')


def read_bing(b, d):
    out = []
    for r in read_rss(b):
        q = parse_qs(urlparse(r["link"]).query); u = (q.get("url") or [r["link"]])[0]
        if on_site(u, d): r["link"] = u; out.append(r)
    return out


def gnews_url(d, hours=24): return f"https://news.google.com/rss/search?q=site:{d}+when:{hours}h&hl=en-US&gl=US&ceid=US:en"


def gnews_real(link):
    """Ссылка Google News → адрес статьи на сайте издания; не вышло — None (строка ждёт следующего запуска, в выгрузку с адресом Google не идёт)."""
    m = re.search(r"/articles/([^?/]+)", link)
    if not m: return None
    c, b, u = get(f"https://news.google.com/rss/articles/{m[1]}", timeout=10)
    if c != 200: return None
    if "news.google.com" not in u and "google.com/sorry" not in u and "consent.google" not in u: return u
    t = text(b); sg, ts = re.search(r'data-n-a-sg="([^"]+)"', t), re.search(r'data-n-a-ts="([^"]+)"', t)
    if not sg or not ts: return None
    inner = json.dumps(["garturlreq", [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1, None, None, None, None, None, 0, 1], "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0], m[1], int(ts[1]), sg[1]])
    c, b, _ = get("https://news.google.com/_/DotsSplashUi/data/batchexecute", data={"f.req": json.dumps([[["Fbv4je", inner, None, "generic"]]])}, headers={"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"})
    if c != 200: return None
    z = re.search(r'garturlres\\",\\"(https?:.*?)\\"', b.decode("utf-8", "replace"))
    if not z: return None
    try: return json.loads('"' + z[1].replace('\\\\', '\\') + '"')
    except Exception: return unquote(z[1])


def read(src, known=None, limit=6):
    """Читает один путь {m: rss|sitemap|page|bing|gnews, u: адрес, d: сайт} → (статус, строки)."""
    m, u, d = src["m"], src.get("u"), src["d"]
    if m == "bing": u = bing_url(d)
    if m == "gnews": u = gnews_url(d)
    c, b, fin = get(u, accept="application/rss+xml,application/atom+xml,application/xml,text/xml;q=0.9,text/html;q=0.8,*/*;q=0.5")
    if c != 200: return (str(c), [])
    try:
        rows = read_rss(b, fin) if m in ("rss", "gnews") else read_sitemap(b) if m == "sitemap" else read_bing(b, d) if m == "bing" else read_page(b, fin, d, known, limit)
    except Exception as e: return ("разбор: " + type(e).__name__, [])
    return ("OK" if rows else "пусто", rows)

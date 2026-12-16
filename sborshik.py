"""
СБОРЩИК КАТАЛОГА (16.12.2026, решение владельца): Trend Radar Bot — единственный сборщик новостей NEWSCHAIN.
Читает КАЖДЫЙ сайт katalog.json: сначала прямой путь (RSS, карта новостей, страница новостей), поиск по одному сайту — только если прямого пути нет
или он сейчас не отвечает. Ссылка в выгрузке всегда на сайт издания. Что не прочиталось — видно в zdorovye.json, а не «пусто».
"""
import json, re, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta
from pathlib import Path
import istochniki as I

DIR = Path(__file__).resolve().parent
KATALOG, STRANY, STATE, HEALTH = DIR / "katalog.json", DIR / "strany.json", "sostoyanie.json", "zdorovye.json"
REGIONS = ["США", "АЗИЯ", "СНГ", "БВ", "ЕВРОПА", "МИР", "РЫНКИ"]        # пять брифингов владельца + общие «Мир» и «Рынки»
WORKERS, TIME_LIMIT = 32, 330      # секунд на весь каталог: запуск каждые 15 минут, у задания предел 12 минут
REAL_PER_RUN = 60                  # сколько ссылок Google News раскрыть за запуск
SITE_LIMIT = {"federalregister.gov": 12, "govinfo.gov": 8, "sec.gov": 12, "congress.gov": 20, "bls.gov": 10, "gov.il": 25, "gov.kz": 25, "gov.uz": 25, "canada.ca": 30}   # реестры публикуют сотни технических бумаг в день
SITE_MIN = 3                       # у каждого сайта каталога, давшего новости, — свои места, даже если заголовок бот оценить не может
SEATS = {"US": 600, "INT": 300, "MKT": 300, "EU": 300}; SEATS_DEFAULT = 250; SEATS_PLAIN = 30   # места СТРАНЫ (не региона): важные и «прочие»
FILE_LIMIT = 9_000_000

_S = json.loads(STRANY.read_text(encoding="utf-8")); COUNTRY = _S["countries"]; REGION_TITLE = _S["regions"]
def _rx(L, f):
    ok = []
    for p in L:
        try: re.compile(p); ok.append(p)
        except re.error: pass
    return re.compile("|".join(ok), f) if ok else None
_RX = {k: (_rx(c["ci"], re.I), _rx(c["cs"], 0)) for k, c in COUNTRY.items()}


def countries_in(t):
    """Страны, названные в заголовке, по порядку появления."""
    out = []
    for k, (a, b) in _RX.items():
        at = min([m.start() for m in (a and a.search(t), b and b.search(t)) if m] or [-1])
        if at >= 0: out.append((at, k))
    return [k for _, k in sorted(out)]


def place(title, site_country):
    """Страна и регион новости: своя страна сайта, если она названа или не названа никакая; иначе — страна, о которой новость."""
    cc = [c for c in countries_in(title) if c not in ("INT", "MKT", "AFR")]
    if site_country in ("MK", "RS", "BG", "ME", "BA", "MN") and re.search("[а-яђјљњћџѓќѕ]{4}", title.lower()): cc = []   # кириллица, но не русский: русские корни стран здесь обманывают («Венециската» — не Вена)
    c = site_country if site_country in cc or not cc else cc[0]
    if site_country == "MKT": c = "MKT"                                  # рынки — отдельный общий раздел
    return c, COUNTRY.get(c, {}).get("region", "МИР"), cc


NOISE_URL = re.compile(r"/(?:sports?|deportes?|futbol|football|soccer|cricket|fu(?:ss|ß)ball|voetbal|calcio|tennis|nba|nfl|rugby|golf|olympics?|lifestyle|life-style|style|fashion|mode|beauty|celebrit\w*|people|entertainment|showbiz|gossip|leute|stars?|tv|television|film|movies?|music|musique|musik|games?|gaming|travel|reise|viajes?|voyage|food|recipes?|rezepte|cuisine|horoscop\w*|weather|wetter|meteo|podcasts?|videos?|photos?|gallery|galeries?|quiz|crossword|puzzles?|shopping|deals|coupons?|obituar\w*|auto|motoring|pets?|wellness|advertorial|sponsored|anzeige|adv|jobs?|careers?)(?:/|$)", re.I)
NOISE_HOST = re.compile(r"^(sport|sports|lifestyle|video|podcasts?|shop|travel|tv)\.", re.I)
NOISE_T = re.compile(r"\b(horoscope|horoskop|bundesliga|premier league|champions league|la liga|serie a|world cup qualif|lottery|lotto|recipe|rezept|recette|netflix|box office|red carpet|zodiac|wordle|live score|live blog: match|eurovision|playoffs?|touchdown|quarterback|grand slam|transfer window|fußball|voetbal|fútbol|mercato|celebrity|horoscopo)\b|футбол|хоккей|теннис|гороскоп|лотере|рецепт|сериал|шоу-бизнес", re.I)
MENU = re.compile(r"^(home|about|contact|press releases?|news|latest news|archive|subscribe|log ?in|sign ?in|register|newsletter|privacy|cookie|search|page \d+|skip to|read more|view all|more news|watch live|live tv|logowanie|untitled|highlights?|statistics|publications?|events?|media|menu)\b.{0,25}$", re.I)
POLIT_URL = re.compile(r"/(politi\w*|world|monde|welt|ausland|international\w*|mundo|mondo|esteri|economy|economi\w*|econom[ií]a|wirtschaft|economie|business|national|nation|news/world|europe|europa|europarl|defen[cs]e|diplomac\w*|buitenland|swiat|svet|svijet|udenrigs|utrikes|verden|maailma|geopolit\w*|government|government-policy|conflict\w*|war|security|press\w*)(?:/|-|$)", re.I)


def newsy(title, link, d, method):
    """Это новость, а не пункт меню, спорт или реклама."""
    t = title.strip()
    if MENU.match(t) or NOISE_T.search(t): return False
    p = I.urlparse(link); path = I.unquote(p.path)
    if NOISE_URL.search(path) or NOISE_HOST.match(p.netloc): return False
    cjk = len(re.findall(r"[฀-๿က-႟ក-៿぀-ヿ㐀-鿿가-힯]", t))
    if cjk < 8 and len(re.findall(r"\w{2,}", t)) < 4: return False
    if method in ("page", "gnews"):
        if method == "gnews": return not re.match(r"^\s*-", title)
        seg = path.rstrip("/").split("/")[-1]
        return bool(re.search(r"\d{4,}", path + "?" + p.query)) or len(re.findall(r"[-_]", seg)) >= 3 or len(seg) >= 25 or (len(seg) >= 6 and bool(re.search(r"/(articles?|briefings?|stor(y|ies)|news|press[-\w]*|releases?|statements?|speeches)/[^/]+$", path.rstrip("/"), re.I) and re.search(r"\d", seg)))
    return True


# Политика, власть, экономика, безопасность — на языках каталога: иностранный заголовок не считается неважным только потому, что он не английский
POLIT_T = re.compile(r"首相|大統領|総理|外相|防衛|政府|国会|選挙|制裁|関税|会談|軍|ミサイル|原油|日銀|経済|总统|總統|总理|外交|国防|國防|关税|關稅|经济|經濟|立法院|行政院|兩岸|两岸|军|軍|정부|대통령|외교|국방|미사일|국회|관세|경제|회담|الرئيس|رئيس|وزير|وزارة|الحكومة|البرلمان|الجيش|النفط|قمة|محادثات|هجوم|رئیس|وزیر|دولت|مجلس|ประธานาธิบดี|นายก|รัฐบาล|"
                     r"\b(regierung|minister\w*|kanzler\w*|bundestag|bundesregierung|haushalt|wahl\w*|zölle|sanktion\w*|krieg\w*|angriff\w*|gouvernement|ministre|président\w*|parlement|élection\w*|guerre|budget|grève|justice|gobierno|ministr\w+|presidente|parlamento|elecciones|guerra|aranceles|congreso|governo|premier|senato|camera|manovra|elezioni|rząd\w*|prezydent\w*|sejm\w*|wojn\w+|wybor\w+|kabinet|regering\w*|verkiezing\w*|oorlog|kamer|begroting|regjering\w*|statsminister\w*|riksdag\w*|folketing\w*|hallitu\w+|ministeri\w*|vláda|vládní|prezident\w*|sněmovn\w+|kormány\w*|miniszter\w*|guvern\w*|președinte\w*|vlada|vlade|premijer\w*|predsjedni\w+|predsedni\w+|κυβέρνηση|πρωθυπουργ\w+|υπουργ\w+|βουλή|hükümet\w*|cumhurbaşkan\w*|bakan\w*|chính phủ|thủ tướng|chủ tịch|quốc hội|pemerintah|presiden|menteri|kerajaan|menteri)\b|"
                     r"президент|министр|міністр|прем[’']?[єье]р|правительств|уряд|парламент|верховн|санкци|війн|войн|оборон|бюджет|вибор|выбор|влада|власт|министерств|предсједн|председник|претседател|собрани|правителство|экономик|економік", re.I)


def load(f, d):
    try: return json.loads(Path(f).read_text(encoding="utf-8"))
    except Exception: return d


def one(s, st, slot, nowu):
    """Один сайт → (строки, отчёт). Прямые пути читаются все; поиск — только если ни один прямой не ответил."""
    d = s["d"]; hosts = [d] + s.get("h", []); rep = {"tried": []}; rows = []; seen = st["pages"].get(d, {})
    sick = st["sick"].get(d, 0)
    direct = s.get("p", [])
    if sick >= 4 and slot % 4: direct = []                               # четыре отказа подряд: прямой путь пробуем раз в час, а не каждый запуск
    good = False
    for p in direct:
        code, rr = I.read({"m": p["m"], "u": p["u"], "d": d.split("/")[0]}, seen, 5)
        if p["m"] == "page" and not rr and len(hosts) > 1: code, rr = I.read({"m": "page", "u": p["u"], "d": hosts[1]}, seen, 5)
        rep["tried"].append([p["m"], code, len(rr)]); good = good or code in ("OK", "пусто") and bool(rr)
        for r in rr:
            r["m"] = p["m"]
            if p["m"] == "page":                                          # дату страницы запоминаем: второй раз статью ради даты не открываем
                z = seen.get(r["link"])
                r["new"] = z is None and len(seen) >= 5
                if r["dt"] is None and z: r["dt"], r["time"] = (datetime.fromisoformat(z[0]) if z[0] else None), bool(z[1])
                if r["dt"] is not None or r.get("asked"): st["new_pages"].append((d, r["link"], r["dt"].isoformat() if r["dt"] else "", int(bool(r["time"]))))
        for r in rr:                                                     # сайт пишет своё местное время без пояса (Сеул 17:05 читалось как 17:05 по Гринвичу — «завтра»): считаем временем, когда бот увидел
            if r["dt"] is not None and timedelta(minutes=10) < r["dt"] - nowu <= timedelta(hours=14): r["dt"], r["time"] = nowu, False
        rows += rr
    if direct: rep["sick"] = 0 if good else sick + 1
    # страница ответила, но на ней только меню и старые бумаги (NATO): за 10 дней ни одной свежей даты — спрашиваем ещё и поиск по этому сайту
    if good and all(p["m"] == "page" for p in direct):
        known = [r["dt"] for r in rows if r["dt"] is not None] + [datetime.fromisoformat(z[0]) for z in seen.values() if z[0]]
        if len(seen) >= 5 and not any(timedelta(days=-10) <= x - nowu <= timedelta(days=1) for x in known): rep["stale"] = 1; good = False
    main = s["k"] in ("agency", "official") and not direct                # агентство или ведомство без прямого пути: оба поиска и каждый запуск
    if not good:
        for m in (("gnews", "bing") if s["k"] == "agency" else ("bing", "gnews")):
            if m not in s.get("z", ["bing", "gnews"]) and not rep.get("stale") and not direct and not (main and s["k"] == "agency"): continue
            if m == "gnews" and s["d"] not in ("reuters.com", "apnews.com", "afp.com", "war.gov", "state.gov", "kcna.kp") and (slot + len(d)) % 2: rep["tried"].append([m, "очередь следующего запуска", 0]); continue   # щадим Google: каждый такой сайт раз в полчаса
            code, rr = I.read({"m": m, "d": d}); rep["tried"].append([m, code, len(rr)])
            for r in rr: r["m"] = m
            rows += rr
            if rr and not (main and s["k"] == "agency"): break
        if not direct and not s.get("z") and slot % 8 == len(d) % 8:       # путь не найден: раз в два часа ещё одна проба поиском
            code, rr = I.read({"m": "bing", "d": d}); rep["tried"].append(["bing", code, len(rr)]); rows += [{**r, "m": "bing"} for r in rr]
    out, links = [], set()
    for r in rows:
        l = r["link"]
        if l in links or not r["title"]: continue
        if r["m"] not in ("gnews",) and not any(I.on_site(l, h) for h in hosts) and "feedburner" not in l and r["m"] != "rss": continue
        if r["m"] == "gnews": r["title"] = re.sub(r"\s+[-–—]\s+[^-–—]{2,60}$", "", r["title"])
        links.add(l)
        if not newsy(r["title"], l, d, r["m"]): continue
        out.append(r)
    rep["rows"] = len(out); rep["dated"] = sum(1 for r in out if r["dt"])
    return out, rep


def collect(now=None, catalog=None, state_file=STATE, limit=TIME_LIMIT):
    """Весь каталог → список строк {title, link, dt, time, summary, site}. Не падает из-за одного сайта."""
    nowu = now or datetime.now(timezone.utc); t0 = time.time(); cat = catalog or json.loads(KATALOG.read_text(encoding="utf-8"))["sites"]
    raw = load(state_file, {}); st = {"pages": raw.get("pages", {}), "sick": raw.get("sick", {}), "real": raw.get("real", {}), "wait": raw.get("wait", {}), "new_pages": []}
    slot = int(nowu.timestamp() // 900); rows, rep = [], {}
    ex = ThreadPoolExecutor(WORKERS); F = {ex.submit(one, s, st, slot, nowu): s for s in cat}
    try:
        for f in as_completed(F, timeout=limit):
            s = F[f]
            try: rr, rp = f.result()
            except Exception as e: rr, rp = [], {"tried": [["сбой", type(e).__name__, 0]], "rows": 0, "dated": 0}
            rep[s["d"]] = rp; rows += [{**r, "site": s} for r in rr]
    except Exception: pass                                                # предел времени: что успели — в дело, остальные названы в отчёте
    for f, s in F.items():
        if s["d"] not in rep: rep[s["d"]] = {"tried": [["время", "не успел за запуск", 0]], "rows": 0, "dated": 0}; f.cancel()
    ex.shutdown(wait=False, cancel_futures=True)
    for d, r in rep.items():
        if "sick" in r: st["sick"][d] = r.pop("sick")
    keep = (nowu - timedelta(days=4)).timestamp(); ts = int(nowu.timestamp())
    for d, l, iso, ht in st["new_pages"]: st["pages"].setdefault(d, {})[l] = [iso, ht, ts]
    st["pages"] = {d: z for d, z in ((d, {l: v for l, v in P.items() if v[2] >= keep}) for d, P in st["pages"].items()) if z}
    st["real"] = {k: v for k, v in st["real"].items() if v[1] >= keep}
    del st["new_pages"]; print(f"  ✓ Каталог: {len(cat)} сайтов, строк {len(rows)}, {round(time.time() - t0)} с")
    return rows, rep, st


def real_links(rows, st, n=REAL_PER_RUN, limit=120):
    """Ссылки Google News раскрываются до статьи. Не раскрылась — строка ждёт следующего запуска и в выгрузку не идёт."""
    t0 = time.time(); ts = int(time.time()); out, todo = [], []
    for r in rows:
        if "news.google.com" not in r["link"]: out.append(r); continue
        z = st["real"].get(r["link"])
        if z and z[0]: r["link"] = z[0]; out.append(r)
        elif not z or z[2] < 3: todo.append(r)
    n_site = {}; todo.sort(key=lambda r: -(r["dt"].timestamp() if r["dt"] else 0))
    for r in todo: d = r["site"]["d"]; n_site[d] = n_site.get(d, 0) + 1; r["_k"] = n_site[d]
    todo = [r for r in todo if r["_k"] <= SITE_LIMIT.get(r["site"]["d"], 100)]
    todo.sort(key=lambda r: (r["_k"], 0 if r["site"]["k"] == "agency" else 1 if r["site"]["t"] == "ofic" else 2))   # по кругу: у каждого сайта самая свежая, потом вторая… — реестр со ста бумагами не вытесняет Reuters
    done = bad = 0
    for r in todo[:n]:
        if time.time() - t0 > limit or (bad >= 8 and not done): break      # Google не отвечает — не бьёмся в ту же стену
        g = r["link"]; u = I.gnews_real(g); z = st["real"].get(g, [None, ts, 0])
        if u and any(I.on_site(u, h) for h in [r["site"]["d"]] + r["site"].get("h", [])): st["real"][g] = [u, ts, z[2]]; r["link"] = u; out.append(r); done += 1
        else: st["real"][g] = [None, ts, z[2] + 1]; bad += 1
    print(f"  ✓ Ссылки Google: раскрыто {done}, не вышло {bad}, ждут следующего запуска {max(0, len(todo) - n)}")
    return out, {"opened": done, "failed": bad, "waiting": max(0, len(todo) - done)}


def weight(a, has_kw):
    """Важность строки для мест страны: 0 — «прочее»."""
    w = 0
    if a["type"] in ("ofic", "gos"): w += 3
    if has_kw: w += 2
    if len(a.get("_cc", [])) >= 2 or (a.get("_cc") and a["_cc"][0] != a["site_country"]): w += 2
    if not has_kw and POLIT_T.search(a["title"]): w += 2
    if POLIT_URL.search(I.urlparse(a["link"]).path): w += 1
    return w


def seats(items):
    """МЕСТА У КАЖДОЙ СТРАНЫ вместо потолка на регион: одна страна не может занять места другой. Отрезанное названо числом, а не молчит."""
    by, cut, out = {}, {}, []
    for a in items: by.setdefault(a.get("country") or "INT", []).append(a)
    for c, L in by.items():
        L.sort(key=lambda a: (a.get("vazh", 0) > 0, a["type"] == "ofic", a.get("confirmed", False), a.get("vazh", 0), a["published"]), reverse=True)
        n = {}; first, imp, rest = [], [], []
        for a in L:
            s = a.get("site") or ""; n[s] = n.get(s, 0) + 1
            if n[s] > SITE_LIMIT.get(s, 10 ** 6): continue
            (first if n[s] <= SITE_MIN else imp if a.get("vazh", 0) > 0 else rest).append(a)
        k = first + imp[:max(0, SEATS.get(c, SEATS_DEFAULT) - len(first))]; k += rest[:max(0, SEATS_PLAIN - len(k))]
        for i, a in enumerate(k): a["mesto"] = i + 1
        if len(L) > len(k): cut[c] = len(L) - len(k)
        out += k
    return out, cut


def fit(items, size):
    """Если файл дня стал слишком большим для чтения, места убавляются у самых больших стран, поровну; малые не трогаются."""
    cut = {}
    while size(items) > FILE_LIMIT:
        n = {}
        for a in items: n[a["country"]] = n.get(a["country"], 0) + 1
        c = max(n, key=n.get); lim = int(n[c] * 0.85); items = [a for a in items if a["country"] != c or a["mesto"] <= lim]; cut[c] = cut.get(c, 0) + n[c] - lim
        if lim < 40: break
    return items, cut


def health(cat, rep, items, nowtz, today=None):
    """По каждому сайту: прочитан ли сегодня и сколько новостей этого дня дал (до отбора по местам). Накопительно за день."""
    h = load(HEALTH, {}); day = nowtz.strftime("%Y-%m-%d")
    if h.get("date") != day: h = {"date": day, "sites": {}}
    out = {}
    for a in items: out[a.get("site")] = out.get(a.get("site"), 0) + 1
    for s in cat:
        d = s["d"]; z = h["sites"].setdefault(d, {"c": s["c"], "runs": 0, "read": 0}); r = rep.get(d)
        if r:
            z["runs"] += 1; z["read"] += 1 if r.get("rows") else 0; z["last"] = r["tried"]
        seen = set(z.get("ids", [])) | set((today or {}).get(d, [])); z["ids"] = sorted(seen)[:150]; z["news"] = max(z.get("news", 0), len(seen)); z["out"] = out.get(d, 0)   # news — новостей дня на сайте, out — отдельными строками в выгрузке (остальные стоят подтверждением у другой новости или в «прочем»)
    h["updated"] = nowtz.isoformat(timespec="minutes")
    Path(HEALTH).write_text(json.dumps(h, ensure_ascii=False, separators=(",", ":")).replace('"},"', '"},\n"').replace('},"', '},\n"'), encoding="utf-8")
    return h


def save_state(st, f=STATE):
    Path(f).write_text(json.dumps({k: st[k] for k in ("pages", "sick", "real")}, ensure_ascii=False, separators=(",", ":")).replace('},"', '},\n"').replace('],"', '],\n"'), encoding="utf-8")


def table(h, regions_of=None):
    """Таблица владельцу: регион → страна → сайтов в каталоге / прочитано / дали новости сегодня."""
    by = {}
    for d, z in h["sites"].items():
        c = z["c"]; reg = COUNTRY.get(c, {}).get("region", "МИР"); t = by.setdefault(reg, {}).setdefault(c, [0, 0, 0]); t[0] += 1; t[1] += 1 if z["read"] else 0; t[2] += 1 if z.get("news") else 0
    return {r: {COUNTRY.get(c, {}).get("title", c): v for c, v in sorted(by[r].items(), key=lambda kv: -kv[1][0])} for r in REGIONS if r in by}

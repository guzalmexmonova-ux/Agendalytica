"""
ПРОБА ЗАМЕНЫ GOOGLE NEWS (24.12.2026). Отдельно от бота: parser.py, sborshik.py, каталог и файлы дня этот скрипт НЕ меняет.
  python proba/proba.py adresa    — какие прямые адреса отвечают с GitHub, разрешены robots.txt и свежие
  python proba/proba.py ryadom    — прочитать прошедшие адреса и сравнить с тем, что бот сегодня взял через Google
К Google и Bing не обращается. Закрыто, 403 или запрет robots.txt — адрес не годится, обхода нет.
Представляется честно (AgendalyticaBot), а не браузером. Свежесть — только по дате издания.
"""
import gzip, json, re, sys, time, unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlparse
DIR = Path(__file__).resolve().parent; sys.path.insert(0, str(DIR.parent))
import istochniki as I

I.UA = "AgendalyticaBot/1.0 (news reader; respects robots.txt)"; AGENT = "agendalyticabot"
class Gap(dict):
    def get(self, k, d=None): return super().get(k, 1.0)                # не чаще раза в секунду на один сайт
I.HOST_GAP = Gap(I.HOST_GAP)
_any = I.any_date
I.any_date = lambda t: _any(re.sub(r"(\d{1,2})/([A-Za-z]{3,9})/(20\d\d)", r"\1 \2 \3", t or ""))     # «24/December/2026» у wafa.ps
NE_NOVOSTI = re.compile(r"exchange-rates|comments/feed", re.I)          # лента отвечает, но это курсы валют или комментарии
NE_PROVERYAEM = {"reuters.com", "apnews.com", "afp.com", "www3.nhk.or.jp", "luxtimes.lu"}
NOW = datetime.now(timezone.utc); TZ = timezone(timedelta(hours=5)); MAX_DELAY = 60
R_FILE, S_FILE, P_FILE = DIR / "adresa_otchet.json", DIR / "ryadom.json", DIR / "adresa.json"
_rob = {}


def robots_parse(txt):
    """Все группы нашего имени (или, если их нет, все группы *) → правила и пауза."""
    groups, names, rules, delay, last_rule = [], [], [], 0, True
    for line in txt.splitlines():
        line = line.split("#")[0].strip()
        if ":" not in line: continue
        k, v = (x.strip() for x in line.split(":", 1)); k = k.lower()
        if k == "user-agent":
            if last_rule: names, rules, meta = [], [], {"delay": 0}; groups.append((names, rules, meta)); last_rule = False
            names.append(v.lower())
        elif groups and k in ("allow", "disallow"):
            last_rule = True
            if v: rules.append((k == "allow", v))
        elif groups and k == "crawl-delay":
            last_rule = True
            try: groups[-1][2]["delay"] = float(v)
            except ValueError: pass
        elif groups and k != "sitemap": last_rule = True
    mine = [g for g in groups if any(n != "*" and n and n in AGENT for n in g[0])] or [g for g in groups if "*" in g[0]]
    return [r for g in mine for r in g[1]], max([g[2]["delay"] for g in mine] or [0]), re.findall(r"(?im)^\s*sitemap\s*:\s*(\S+)", txt)


def allowed(rules, path):
    """Самое длинное правило важнее; при равной длине побеждает запрет (строже стандарта)."""
    best = (-1, True)
    for ok, p in rules:
        rx = "".join(".*" if c == "*" else re.escape(c) for c in p.rstrip("$")) + ("$" if p.endswith("$") else "")
        if re.match(rx, path) and (len(p) > best[0] or len(p) == best[0] and not ok): best = (len(p), ok)
    return best[1]


def robots(url):
    u = urlparse(url); base = f"{u.scheme}://{u.netloc}"
    if base not in _rob:
        c, b, _ = I.get(base + "/robots.txt", timeout=10, total=15)
        if c == 200 and b"<html" not in b[:600].lower(): rules, delay, sm = robots_parse(I.text(b)); _rob[base] = ("есть", rules, delay, sm)
        elif c == 200 or isinstance(c, int) and 400 <= c < 500 and c not in (401, 403, 429): _rob[base] = ("нет файла", [], 0, [])
        else: _rob[base] = (f"не прочитан ({c})", None, 0, [])           # не дали прочитать правила — считаем запретом
        if _rob[base][2]: I.HOST_GAP[u.netloc.lower()] = min(max(1.0, _rob[base][2]), MAX_DELAY)
    st, rules, delay, sm = _rob[base]; path = (u.path or "/") + ("?" + u.query if u.query else "")
    return (False, st, delay, sm) if rules is None else (allowed(rules, path), st, delay, sm)


def polite_dates(rows, n=6):
    """У страниц без дат открываем до n статей (только разрешённых) и берём дату издания оттуда."""
    for r in rows:
        if n <= 0: break
        if r["dt"] is None and robots(r["link"])[0]: n -= 1; r["dt"], r["time"] = I.article_date(r["link"])
    return rows


def try_one(m, u, d):
    ok, rob, delay, _ = robots(u); z = {"m": m, "u": u, "robots": rob, "razresheno": ok}
    if not ok: return {**z, "otvet": "запрет robots.txt" if rob == "есть" else "правила сайта " + rob}, []
    if m == "sitemap" and delay: return {**z, "otvet": "карта пропущена: сайт просит паузу"}, []
    c, b, fin = I.get(u, accept="application/rss+xml,application/atom+xml,application/xml,text/xml;q=0.9,text/html;q=0.8,*/*;q=0.5")
    z["otvet"] = str(c)
    if c != 200: return z, []
    try:
        if m == "rss": rows = I.read_rss(b, fin)
        elif m == "sitemap": rows = I.read_sitemap(b)
        else: rows = polite_dates(I.page_links(b, fin, urlparse(fin).netloc.removeprefix("www.")), 3 if delay > 5 else 6)
    except Exception as e: return {**z, "otvet": "разбор: " + type(e).__name__}, []
    ages = [(NOW - r["dt"]).total_seconds() / 3600 for r in rows if r["dt"]]; ages = [a for a in ages if a > -15]
    z.update(strok=len(rows), s_datoy=len(ages), za_sutki=sum(a <= 24 for a in ages), za_3_dnya=sum(a <= 72 for a in ages), samaya_svezhaya_ch=round(max(0, min(ages)), 1) if ages else None)
    if b is not None and m == "page": z["_html"] = b
    return z, rows


def godnost(z): return bool(z.get("razresheno")) and z.get("za_3_dnya", 0) > 0 and not NE_NOVOSTI.search(z["u"])


def site(d, known):
    """Известные адреса; не подошли — RSS, объявленный самим сайтом, карта новостей из robots.txt, три обычных адреса ленты."""
    res, seen = [], set(); home = "https://" + ("" if d.count(".") > 1 else "www.") + d + "/"
    def go(m, u):
        if u in seen or len(seen) >= 9: return False
        seen.add(u); z, _ = try_one(m, u, d); z.pop("_html", None); res.append(z); return godnost(z)
    if any([go(m, u) for m, u in known]): return res
    ok, *_rest = robots(home); sm = _rest[2] if len(_rest) > 2 else []
    if ok:
        c, b, fin = I.get(home)
        if c == 200:
            t = I.text(b)
            for tag in re.findall(r"<link\b[^>]*>", t[:300000], re.I):
                if re.search(r"application/(rss|atom)\+xml", tag, re.I) and "comment" not in tag.lower():
                    h = re.search(r'href\s*=\s*["\']([^"\']+)', tag, re.I)
                    if h and go("rss", urljoin(fin, h[1].replace("&amp;", "&"))): return res
        else: res.append({"m": "главная", "u": home, "robots": "", "razresheno": True, "otvet": str(c)})
    for u in [s for s in sm if re.search("news", s, re.I)][:2]:
        if go("sitemap", u): return res
    if ok and c == 200:
        for p in ("feed/", "rss.xml", "rss"):
            if go("rss", home + p): return res
        if not known: go("page", home)
    return res


def pool(fn, items, limit):
    out = {}; ex = ThreadPoolExecutor(24); F = {ex.submit(fn, *a): a[0] for a in items}
    try:
        for f in as_completed(F, timeout=limit):
            try: out[F[f]] = f.result()
            except Exception as e: out[F[f]] = e
    except Exception: pass
    ex.shutdown(wait=False, cancel_futures=True); return out


def gdelt(minutes):
    """Готовый список статей GDELT за последние минуты: какие сайты каталога в нём есть."""
    base = "http://data.gdeltproject.org/gdeltv3/gal/"; ok, st, *_ = robots(base + "feed.rss")
    if not ok: return {"otvet": "robots: " + st}, []
    I.HOST_GAP["data.gdeltproject.org"] = 0.3; rows, files, codes = [], 0, {}
    t = NOW.replace(second=0, microsecond=0) - timedelta(minutes=5)
    for i in range(minutes):
        c, b, _ = I.get(base + (t - timedelta(minutes=i)).strftime("%Y%m%d%H%M00") + ".gal.json.gz", timeout=10, total=20); codes[str(c)] = codes.get(str(c), 0) + 1
        if c != 200: continue
        files += 1
        try: rows += [json.loads(l) for l in gzip.decompress(b).decode("utf-8", "replace").splitlines() if l.strip()]
        except Exception as e: codes["разбор " + type(e).__name__] = 1
    return {"otvet": codes, "faylov": files, "statey": len(rows), "minut": minutes}, rows


def catalog(): return json.loads((DIR.parent / "katalog.json").read_text(encoding="utf-8"))["sites"]


def adresa():
    known = json.loads(P_FILE.read_text(encoding="utf-8")); g = json.loads((DIR / "google_stroki_17-23.json").read_text(encoding="utf-8"))
    cat = {s["d"]: s for s in catalog()}; items = []
    for d in g:
        if d in NE_PROVERYAEM: continue
        k = [list(x) for x in known.get(d, [])] + [[p["m"], p["u"]] for p in cat.get(d, {}).get("p", [])]
        items.append((d, k))
    R = pool(site, items, 540); out = {}
    for d, _ in items:
        r = R.get(d); r = [{"otvet": "не успел"}] if r is None else [{"otvet": "сбой " + type(r).__name__}] if isinstance(r, Exception) else r
        good = [z for z in r if godnost(z)]; best = max(good, key=lambda z: (z["za_sutki"], z["za_3_dnya"]), default=None)
        out[d] = {"google_v_den": round(g[d] / 7, 1), "strana": cat.get(d, {}).get("c"), "goden": best, "probovali": r}
    info, rows = gdelt(45); ds = {s["d"].split("/")[0] for s in cat.values()}; hit = {}
    for a in rows:
        h = I.host(a.get("url", "")); parts = h.split("."); m = next((".".join(parts[i:]) for i in range(len(parts)) if ".".join(parts[i:]) in ds), None)
        if m: hit[m] = hit.get(m, 0) + 1
    info["saytov_kataloga"] = len(hit); info["iz_nih_googlovskih"] = {d: n for d, n in hit.items() if d in g}; info["nashih_statey"] = sum(hit.values())
    ok = [d for d in out if out[d]["goden"]]; s = lambda L: round(sum(out[d]["google_v_den"] for d in L), 1)
    itog = {"saytov": len(out), "godnyh": len(ok), "strok_google_u_godnyh": s(ok), "strok_google_vsego": s(out), "gdelt": info}
    R_FILE.write_text(json.dumps({"vremya": NOW.isoformat(timespec="minutes"), "itog": itog, "sayty": out}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(itog, ensure_ascii=False, indent=1))


def norm(u): p = urlparse(u); return (p.netloc.lower().removeprefix("www.") + p.path.rstrip("/")).lower()
def words(t): return {w for w in re.findall(r"\w{3,}", unicodedata.normalize("NFKD", (t or "").lower()))}


def staryo(D, G, n=20):
    """Настоящая дата строк от Google: открываем до n статей за проход там, где robots.txt разрешает, и смотрим дату издания."""
    z = D.setdefault("daty_google", {}); per = {}
    todo = []
    for a in G:
        if norm(a["link"]) in z or a["site"] in NE_PROVERYAEM or per.get(a["site"], 0) >= 2: continue
        per[a["site"]] = per.get(a["site"], 0) + 1; todo.append(a)
    def one(l, link): return I.article_date(link)[0] if robots(link)[0] else None
    R = pool(one, [(norm(a["link"]), a["link"]) for a in todo[:n * 3]], 90)
    for a in todo[:n * 3]:
        r = R.get(norm(a["link"])); z[norm(a["link"])] = r.strftime("%Y-%m-%d") if isinstance(r, datetime) else ""
    known = [v for v in z.values() if v]; lim = (NOW - timedelta(days=3)).strftime("%Y-%m-%d")
    D["staryo"] = {"data_naydena": len(known), "starshe_3_dney": sum(v < lim for v in known), "bez_daty": len(z) - len(known)}


def ryadom():
    """Один проход: прочитать годные адреса, добавить новые строки за сегодня и сравнить с файлом дня бота."""
    A = json.loads(R_FILE.read_text(encoding="utf-8"))["sayty"]; good = [(d, z["goden"]["m"], z["goden"]["u"]) for d, z in A.items() if z["goden"]]
    st = json.loads(S_FILE.read_text(encoding="utf-8")) if S_FILE.exists() else {"dni": {}}
    R = pool(lambda d, m, u: try_one(m, u, d), good, 300); today = NOW.astimezone(TZ).strftime("%Y-%m-%d"); D = st["dni"].setdefault(today, {"prohodov": 0, "novye": {}, "otkazy": {}})
    D["prohodov"] += 1; D.setdefault("vremya", []).append(NOW.astimezone(TZ).strftime("%H:%M"))   # по этому списку видно пропущенные часы
    for d, m, u in good:
        r = R.get(d)
        if not isinstance(r, tuple) or r[0]["otvet"] != "200": D["otkazy"][d] = D["otkazy"].get(d, 0) + 1; continue
        for x in r[1]:
            if x["dt"] and x["dt"].astimezone(TZ).strftime("%Y-%m-%d") == today and x["dt"] <= NOW + timedelta(minutes=10):
                D["novye"].setdefault(d, {})[norm(x["link"])] = x["title"][:160]
    day = json.loads((DIR.parent / "daily_newschain.json").read_text(encoding="utf-8"))
    if day.get("date") == today:
        reg = {}; G = [a for a in day["items"] if a["feed"] == "каталог/gnews"]
        for a in G:
            t = reg.setdefault(a["region"], [0, 0]); t[0] += 1; N = D["novye"].get(a["site"], {}); w = words(a["title"])
            if norm(a["link"]) in N or any(w and len(w & words(b)) / len(w) >= 0.7 for b in N.values()): t[1] += 1
        staryo(D, G)
        D["google_segodnya"] = len(G); D["po_regionam"] = {r: {"google": v[0], "nashli_napryamuyu": v[1]} for r, v in reg.items()}
    known = {norm(a["link"]) for a in day.get("items", [])} if day.get("date") == today else set()
    D["net_u_bota"] = sum(1 for v in D["novye"].values() for l in v if l not in known)
    info, rows = gdelt(60); gs = set(A); seen = D.setdefault("gdelt_google_sayty", {}); D.setdefault("gdelt_prohody", []).append([info.get("faylov"), info.get("statey")])
    for a in rows:
        parts = I.host(a.get("url", "")).split("."); m = next((".".join(parts[i:]) for i in range(len(parts)) if ".".join(parts[i:]) in gs), None)
        if m and norm(a["url"]) not in seen.setdefault(m, []) and len(seen[m]) < 400: seen[m].append(norm(a["url"]))
    D["novyh_strok"] = sum(len(v) for v in D["novye"].values()); D["obnovleno"] = NOW.isoformat(timespec="minutes")
    S_FILE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in D.items() if k not in ("vremya", "novye", "daty_google", "gdelt_google_sayty")}, ensure_ascii=False, indent=1))


def pora(minut=50):
    """Печатает 1, если с прошлого прохода прошло не меньше minut минут и срок пробы не вышел."""
    last = None
    if S_FILE.exists():
        L = [d.get("obnovleno") for d in json.loads(S_FILE.read_text(encoding="utf-8"))["dni"].values() if d.get("obnovleno")]; last = max(L, default=None)
    ok = NOW < datetime(2026, 12, 27, 19, 15, tzinfo=timezone.utc) and (last is None or NOW - datetime.fromisoformat(last) >= timedelta(minutes=minut))
    print("idti=1" if ok else "idti=")


if __name__ == "__main__":
    {"adresa": adresa, "ryadom": ryadom, "pora": pora}[sys.argv[1]](); sys.stdout.flush()
    import os; os._exit(0)                                               # зависшие чтения медленных сайтов не держат задание

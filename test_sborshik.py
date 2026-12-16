"""Проверка сборщика без интернета: python -m unittest test_sborshik   (16.12.2026)"""
import json, unittest
from datetime import datetime, timedelta, timezone
import istochniki as I, sborshik as S
NOW = datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc)
KAT = json.load(open("katalog.json", encoding="utf-8"))["sites"]
site = lambda d: next(s for s in KAT if s["d"] == d)
st = lambda pages=None: {"pages": pages or {}, "sick": {}, "new_pages": []}

class T(unittest.TestCase):
    def setUp(self): self.old = I.read; self.asked = []
    def tearDown(self): I.read = self.old
    def fake(self, ans):
        def read(src, *a, **k): self.asked.append(src["m"]); return ans.get(src["m"], ("пусто", []))
        I.read = read
    def row(self, link, title, dt=NOW, time=True): return {"link": link, "title": title, "dt": dt, "time": time, "summary": ""}
    def test_katalog(self):
        self.assertEqual(len({s["d"] for s in KAT}), len(KAT)); self.assertFalse([s["d"] for s in KAT for p in s.get("p", []) if "news.google" in p["u"]])
        for d in ("nato.int", "vrt.be", "rtbf.be", "spiegel.de", "lemonde.fr", "kcna.kp", "ec.europa.eu", "reuters.com", "apnews.com", "war.gov"): site(d)
    def test_region(self):
        for t, home, want in (("Parliament approves budget", "ME", "ЕВРОПА"), ("Cabinet meets", "PK", "АЗИЯ"), ("Cabinet meets", "KZ", "СНГ"), ("Cabinet meets", "YE", "БВ"), ("Senate passes bill", "US", "США")): self.assertEqual(S.place(t, home)[1], want, t)
        self.assertEqual(S.place("Japan's prime minister meets Tokyo governor", "SY")[1], "АЗИЯ")
    def test_pryamoy_put_bez_google(self):
        self.fake({"rss": ("OK", [self.row("https://www.spiegel.de/politik/a-12345.html", "Bundestag beschließt den neuen Haushalt heute")]), "page": ("OK", [])})
        out, rep = S.one(site("spiegel.de"), st(), 0, NOW); self.assertEqual(len(out), 1); self.assertNotIn("gnews", self.asked)
    def test_staroe_menu_vklyuchaet_poisk(self):
        pages = {"nato.int": {f"https://www.nato.int/en/what-we-do/{i}": ["2025-11-12T00:00:00+00:00", 0, 1] for i in range(8)}}
        self.fake({"page": ("OK", [self.row("https://www.nato.int/en/what-we-do/1", "Collective defence and Article Five explained", None, False)]), "bing": ("OK", [self.row("https://www.nato.int/en/news/2026/12/16/secretary-general-visits", "Secretary General visits the troops in Estonia")])})
        out, rep = S.one(site("nato.int"), st(pages), 0, NOW); self.assertEqual(rep.get("stale"), 1); self.assertTrue([r for r in out if "/news/" in r["link"]]); self.assertEqual(rep["sick"], 0)
    def test_mestnoe_vremya_ne_zavtra(self):
        self.fake({"page": ("OK", [self.row("https://www.korea.kr/news/policyNewsView.do?newsId=148978036", "정부 내년 경제정책방향 발표 국방 예산 확대", NOW + timedelta(hours=8))])})
        out, _ = S.one(site("korea.kr"), st(), 0, NOW); self.assertEqual((out[0]["dt"], out[0]["time"]), (NOW, False))
    def test_adres_stati(self):
        self.assertTrue(S.newsy("Cabinet approves new defence budget", "https://www.ynetnews.com/article/s1upaikzml", "ynetnews.com", "page"))
        self.assertFalse(S.newsy("Opinion and letters to editor", "https://kuwaittimes.com/opinion", "kuwaittimes.com", "page"))
if __name__ == "__main__": unittest.main()

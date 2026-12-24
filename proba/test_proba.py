import sys, unittest; from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent)); import proba as P
class T(unittest.TestCase):
    def ok(self, txt, path): return P.allowed(P.robots_parse(txt)[0], path)
    def test_zapret(self): self.assertFalse(self.ok("User-agent: *\nDisallow: /", "/en"))
    def test_konflikt_zapret_vazhnee(self): self.assertFalse(self.ok("User-agent: *\nContent-Signal: search=yes\nAllow: /\n\nUser-agent: GPTBot\nDisallow: /\n\nUser-agent: *\nDisallow: /", "/en"))
    def test_chuzhoy_bot(self): self.assertTrue(self.ok("User-agent: GPTBot\nDisallow: /\n\nUser-agent: *\nDisallow: /admin", "/en"))
    def test_dlinnoe(self): self.assertTrue(self.ok("User-agent: *\nDisallow: /\nAllow: /news", "/news/1")); self.assertFalse(self.ok("User-agent: *\nDisallow: /*.pdf$", "/a/b.pdf"))
    def test_pusto(self): self.assertTrue(self.ok("User-agent: *\nDisallow:", "/x")); self.assertTrue(self.ok("", "/x"))
    def test_gruppa(self): self.assertFalse(self.ok("User-agent: Bingbot\nUser-agent: *\nDisallow: /rss", "/rss/all"))
    def test_pauza(self): self.assertEqual(P.robots_parse("User-agent: *\nCrawl-delay: 60\nDisallow: /bin\nSitemap: https://a.b/news.xml")[1:], (60.0, ["https://a.b/news.xml"]))
    def test_isklyucheny(self): self.assertFalse(P.NE_PROVERYAEM & set(__import__("json").loads(P.P_FILE.read_text(encoding="utf-8"))))
    def test_data_wafa(self): self.assertEqual(P.I.any_date("24/December/2026 11:07 AM").day, 24)
    def test_kursy(self): self.assertFalse(P.godnost({"razresheno": True, "za_3_dnya": 5, "u": "https://a.b/rss-cb-exchange-rates.xml"}))
if __name__ == "__main__": unittest.main()

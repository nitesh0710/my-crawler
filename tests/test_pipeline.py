"""End-to-end smoke tests on fictional data. Offline: websites are served by demo_server.py.

Run from the project folder:  .venv\\Scripts\\python.exe -m unittest discover -s tests -v
Nothing here sends email or messages; message tests only check the generated draft files.
"""
import csv, hashlib, os, shutil, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import demo_server  # noqa: E402

PY = sys.executable
FIX = os.path.join(ROOT, "tests", "fixtures")


def run(args, env=None, cwd=None):
    return subprocess.run([PY, *args], cwd=cwd or ROOT, env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=300)


def read(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def has_playwright():
    try:
        import playwright  # noqa: F401
        return True
    except ImportError:
        return False


class PipelineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server, proxy = demo_server.start()
        cls.env = dict(os.environ, HTTP_PROXY=proxy, HTTPS_PROXY=proxy, NO_PROXY="127.0.0.1,localhost",
                       CRAWLER_COUNTRY="IN", PYTHONIOENCODING="utf-8", SENDER_NAME="Test Sender", BRAND_NAME="Test Brand")
        cls.tmp = tempfile.mkdtemp(prefix="my crawler test ")      # space in the path on purpose
        cls.src = os.path.join(cls.tmp, "my companies.csv")
        shutil.copy(os.path.join(ROOT, "examples", "companies.csv"), cls.src)
        with open(cls.src, "a", encoding="utf-8") as f:            # a site that refuses connections
            f.write("\nRefused Connection Ltd,http://127.0.0.1:9/,9000000008,Surat,Wire\n")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def pipeline(self, name):
        out = os.path.join(self.tmp, name)
        merged, master = os.path.join(out, "merged.csv"), os.path.join(out, name)
        steps = [["merge.py", merged, self.src],
                 ["enrich.py", merged, master, "--no-mx", "--browser", "off", "--timeout", "5"],
                 ["clean.py", master + ".csv", "--no-mx"],
                 ["make_packs.py", master + ".csv", "--out", os.path.join(out, "packs"), "--name", name]]
        logs = []
        for s in steps:
            r = run(s, self.env)
            logs.append(r.stdout + r.stderr)
            self.assertEqual(r.returncode, 0, f"{s[0]} failed:\n{r.stdout}\n{r.stderr}")
        return out, master, logs

    def test_csv_workflow_end_to_end(self):
        before = sha(self.src)
        out, master, logs = self.pipeline("Run1")
        self.assertIn("1 duplicates skipped", logs[0])
        self.assertEqual(sha(self.src), before, "source CSV must not be modified")
        rows = {r["Company"]: r for r in read(master + ".csv")}
        self.assertEqual(len(rows), 8)
        self.assertNotIn("Acme Fans (duplicate listing)", rows)

        acme = rows["Acme Fans Pvt Ltd"]
        self.assertEqual(acme["Email"], "sales@acme-fans.example")        # only present in a mailto link
        self.assertEqual(acme["Contact_Page"], "http://acme-fans.example/contact.html")
        self.assertEqual(acme["Extra_Phones"], "+919000000011")
        self.assertEqual(acme["GSTIN"], "27ABCDE1234F1Z5")
        self.assertEqual(acme["Products"], "Ceiling Fans; Exhaust Fans; Industrial Fans")
        self.assertEqual(acme["LinkedIn"], "https://www.linkedin.com/company/acme-fans-example")
        self.assertEqual(acme["Facebook"], "")                             # share link ignored
        self.assertEqual(acme["Email_Valid"], "unchecked")
        self.assertEqual(acme["Website_Status"], "ok")

        bharat = rows["Bharat Motors"]
        self.assertEqual(bharat["Email"], "info@bharat-motors.example")    # placeholder user@domain.com dropped
        self.assertEqual(bharat["Employees"], "51 to 100 People")
        self.assertEqual(bharat["Extra_Phones"], "")                       # same as listed phone
        self.assertEqual(bharat["Instagram"], "https://www.instagram.com/bharatmotors.example/")

        self.assertEqual(rows["Offline Pumps Co"]["Website_Status"], "HTTP 502")
        self.assertFalse(rows["Refused Connection Ltd"]["Website_Status"].startswith("ok"))
        self.assertEqual(rows["Private Castings"]["Website_Status"], "blocked by robots.txt")
        self.assertEqual(rows["Private Castings"]["Email"], "")
        self.assertEqual(rows["Directory Listing Only"]["Website_Status"], "not crawled (directory)")
        self.assertEqual(rows["No Website Traders"]["Website_Status"], "not crawled (none)")
        self.assertEqual(rows["Script Coolers"]["Website_Status"], "ok (JavaScript page, browser off)")

        # the Excel copy matches the cleaned CSV (designer email removed in both)
        from openpyxl import load_workbook
        ws = load_workbook(master + ".xlsx")["Leads"]
        head = [c.value for c in ws[1]]
        xl = {r[head.index("Company")]: r[head.index("Email")] for r in ws.iter_rows(min_row=2, values_only=True)}
        self.assertEqual(xl["Acme Fans Pvt Ltd"], "sales@acme-fans.example")
        packs = sorted(os.listdir(os.path.join(out, "packs")))
        self.assertIn("Run1_All.xlsx", packs)
        self.assertIn("Run1_Sample_West.xlsx", packs)
        all_ws = load_workbook(os.path.join(out, "packs", "Run1_All.xlsx"))["Leads"]
        self.assertEqual(all_ws.max_row - 1, 8)

        # rerun: same input gives the same CSV, no appended rows
        first = sha(master + ".csv")
        self.pipeline("Run1")
        self.assertEqual(sha(master + ".csv"), first)
        self.assertEqual(len(read(master + ".csv")), 8)

    def test_message_drafts_only(self):
        out, master, _ = self.pipeline("Msg")
        dnc = os.path.join(self.tmp, "do not contact.csv")
        with open(dnc, "w", encoding="utf-8") as f:
            f.write("Phone_or_Email\n+91 90000 00002\n")
        r = run(["make_messages.py", master + ".csv", "--count", "3", "--out", os.path.join(out, "messages"),
                 "--do-not-contact", dnc, "--tracker", os.path.join(self.tmp, "none.csv"),
                 "--settings", os.path.join(self.tmp, "missing.json")], self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("nothing sent", r.stdout)
        drafts = read(os.path.join(out, "messages", "messages_1-3.csv"))
        self.assertEqual(len(drafts), 3)
        self.assertTrue(all("Test Sender" in d["Message"] and "Test Brand" in d["Message"] for d in drafts))
        self.assertNotIn("+919000000002", [d["Phone"] for d in drafts])
        self.assertTrue(all(d["WhatsApp_Link"].startswith("https://wa.me/91") for d in drafts))

    def test_clear_errors(self):
        r = run(["enrich.py", os.path.join(self.tmp, "nope.csv"), os.path.join(self.tmp, "x")], self.env)
        self.assertEqual(r.returncode, 2); self.assertIn("not found", r.stderr)
        bad = os.path.join(self.tmp, "bad.csv")
        with open(bad, "w", encoding="utf-8") as f:
            f.write("Name Only\nAcme\n")
        r = run(["enrich.py", bad, os.path.join(self.tmp, "y")], self.env)
        self.assertEqual(r.returncode, 2); self.assertIn("needs columns Company and Website", r.stderr)
        r = run(["enrich.py", self.src, self.src[:-4]], self.env)
        self.assertEqual(r.returncode, 2); self.assertIn("overwrite the input", r.stderr)
        r = run(["merge.py", os.path.join(self.tmp, "m.csv"), bad], self.env)
        self.assertEqual(r.returncode, 2)

    def test_bom_and_bare_domain_input(self):
        p = os.path.join(self.tmp, "bom.csv")
        with open(p, "w", encoding="utf-8-sig") as f:      # BOM + lower-case headers + no scheme
            f.write("company,url\nBharat Motors,bharat-motors.example\n")
        r = run(["enrich.py", p, os.path.join(self.tmp, "bom_out"), "--no-mx", "--timeout", "5"], self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        row = read(os.path.join(self.tmp, "bom_out.csv"))[0]
        self.assertEqual(row["Email"], "info@bharat-motors.example")    # https refused -> http fallback

    def test_convert_gosom_fixture(self):
        out = os.path.join(self.tmp, "maps_leads.csv")
        r = run(["convert_gosom.py", "leads", os.path.join(FIX, "gosom_results.csv"), out], self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = read(out)
        self.assertEqual([x["Company"] for x in rows], ["Acme Fans Pvt Ltd", "Bharat Motors"])  # dup + no-phone dropped
        self.assertEqual(rows[0]["Phone"], "+919000000001")
        self.assertEqual(rows[0]["City"], "Pune")              # from complete_address JSON
        self.assertEqual(rows[0]["Category"], "4.7")           # rating normalised
        self.assertEqual(rows[0]["Query"], "Fan manufacturer") # UUID input_id -> Maps category
        self.assertEqual(rows[1]["City"], "Chennai")           # from address text
        b = os.path.join(self.tmp, "buyers.csv")
        r = run(["convert_gosom.py", "buyers", os.path.join(FIX, "gosom_results.csv"), b], self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(read(b)[0]["Email"], "sales@acme-fans.example")
        m = os.path.join(self.tmp, "maps_merged.csv")             # adapter output feeds merge.py
        self.assertEqual(run(["merge.py", m, out], self.env).returncode, 0)
        self.assertEqual(read(m)[0]["Category"], "4.7")
        empty = os.path.join(self.tmp, "empty_maps.csv")
        with open(os.path.join(FIX, "gosom_results.csv"), encoding="utf-8") as f, open(empty, "w", encoding="utf-8") as g:
            g.write(f.readline())
        r = run(["convert_gosom.py", "leads", empty, os.path.join(self.tmp, "e.csv")], self.env)
        self.assertEqual(r.returncode, 4); self.assertIn("no usable listings", r.stderr)
        blank = os.path.join(self.tmp, "blank_maps.csv")             # what the scraper writes when it finds nothing
        open(blank, "w").close()
        r = run(["convert_gosom.py", "leads", blank, os.path.join(self.tmp, "b.csv")], self.env)
        self.assertEqual(r.returncode, 4); self.assertIn("no usable listings", r.stderr)

    @unittest.skipUnless(has_playwright(), "browser fallback not installed (requirements-browser.txt)")
    def test_browser_fallback(self):
        p = os.path.join(self.tmp, "js.csv")
        with open(p, "w", encoding="utf-8") as f:
            f.write("Company,Website\nScript Coolers,http://script-coolers.example/\n")
        r = run(["enrich.py", p, os.path.join(self.tmp, "js_out"), "--no-mx", "--browser", "auto"], self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        row = read(os.path.join(self.tmp, "js_out.csv"))[0]
        self.assertEqual(row["Website_Status"], "ok (browser)")
        self.assertEqual(row["Email"], "hello@script-coolers.example")
        self.assertEqual(row["Products"], "Air Coolers")


@unittest.skipUnless(sys.platform == "win32", "PowerShell runner tests are Windows-only")
class RunnerTest(unittest.TestCase):
    def ps(self, *args):
        return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                               os.path.join(ROOT, "run_pipeline.ps1"), *args],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="runner out ")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_demo_mode(self):
        r = self.ps("-Demo", "-Messages", "-Browser", "off", "-OutDir", self.tmp)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        run_dir = os.path.join(self.tmp, "Demo")
        rows = {x["Company"]: x for x in read(os.path.join(run_dir, "Demo.csv"))}
        self.assertEqual(rows["Acme Fans Pvt Ltd"]["Email"], "sales@acme-fans.example")
        self.assertTrue(os.path.isfile(os.path.join(run_dir, "packs", "Demo_All.xlsx")))
        self.assertTrue(os.path.isfile(os.path.join(run_dir, "messages", "messages_1-7.csv")))

    def test_maps_mode_without_scraper(self):
        r = self.ps("-Mode", "maps", "-ScraperExe", os.path.join(self.tmp, "no such dir", "scraper.exe"), "-OutDir", self.tmp)
        self.assertEqual(r.returncode, 2)
        self.assertIn("github.com/gosom/google-maps-scraper/releases", r.stdout)

    def test_default_maps_search(self):
        # Simulate the documented scraper CLI locally. No live discovery or enrichment requests.
        from pathlib import Path
        tmp = Path(self.tmp)
        raw = tmp / "fixture.csv"
        raw.write_text('title,phone,website,address,complete_address\nOhio Pumps,202-555-0142,,,\n')
        scraper = tmp / "fake scraper.cmd"
        scraper.write_text('@echo off\ncopy /Y "%~2" "%~dp0query.txt" >nul\n'
                           'copy /Y "%~dp0fixture.csv" "%~4" >nul\nexit /b %ERRORLEVEL%\n')
        result = self.ps("-Search", "pump suppliers in Ohio", "-ScraperExe", str(scraper),
                         "-NoMx", "-OutDir", self.tmp)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((tmp / "query.txt").read_text().strip(), "pump suppliers in Ohio, United States")
        rows = read(tmp / "Leads" / "Leads.csv")
        self.assertEqual((rows[0]["Country"], rows[0]["Phone"]), ("US", "+12025550142"))

    def test_missing_input_fails(self):
        r = self.ps("-InputCsv", os.path.join(self.tmp, "missing file.csv"), "-OutDir", self.tmp)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("input CSV not found", r.stdout)

    def test_python_failure_propagates(self):
        bad = os.path.join(self.tmp, "bad input.csv")
        with open(bad, "w", encoding="utf-8") as f:
            f.write("Name Only\nAcme\n")
        r = self.ps("-InputCsv", bad, "-OutDir", self.tmp)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()

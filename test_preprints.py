import base64
import contextlib
import io
import inspect_paper
import datetime as dt
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch, Mock

import delivery as d
import papers as p

KEY = "2501.00001"
URL = "https://chat.example.org/hooks/example"
START = dt.date(2025, 1, 1)


def record():
    return dict(preprint_date="2025-01-02", control_number=42,
                titles=[dict(title="Journal"), dict(title="N$^3$LO", source="arXiv")],
                abstracts=[dict(value=r"Test $\alpha$ and @channel")],
                authors=[dict(full_name="García, Zoë", affiliations=[dict(value="Lab A")]),
                         dict(full_name="Other, A.")],
                report_numbers=[dict(value="ABC-TH-2025-001")],
                arxiv_eprints=[dict(value=KEY+"v2", categories=["hep-th", "math.MP", "math-ph"])])


class Search(unittest.TestCase):
    def setUp(self):
        self.c = dict(p.config(), report_prefixes=["ABC-TH"], affiliations=["Lab A"],
                      primary_categories=[], include_abstract=True, check_first_page=True)
        self.m = record()
        mock = patch.object(p, "first_page", return_value="")
        self.page = mock.start()
        self.addCleanup(mock.stop)

    def find(self, mode="either", seen=()):
        self.c["match"] = mode
        with patch.object(p, "records", return_value=[self.m, self.m]):
            return p.find(self.c, START, seen)

    def test_all_modes(self):
        for report in (False, True):
            for aff in (False, True):
                self.c.update(report_prefixes=["ABC-TH" if report else "XYZ"],
                              affiliations=["Lab A" if aff else "Lab B"])
                for mode, expected in dict(report=report, affiliation=aff, either=report or aff,
                                           both=report and aff).items():
                    self.assertEqual(bool(self.find(mode)), expected, (mode, report, aff))

    def test_format(self):
        text = self.find()[KEY]
        for x in (r"$\mathrm{N}^3\mathrm{LO}$", "**Zoë García**", "A. Other", "hep-th · Cross-listed in math-ph",
                  "arxiv.org/pdf/"+KEY, "arxiv.org/abs/"+KEY, "literature/42", r"$\alpha$"):
            self.assertIn(x, text)
        for x in ("@channel", "**A. Other", "Journal"):
            self.assertNotIn(x, text)
        self.assertEqual(text.count("math-ph"), 1)
        self.page.assert_not_called()

    def test_math(self):
        self.assertEqual(p.math(r"\(x_i\) and $ y $"), "$x_i$ and $y$")
        self.assertEqual(p.math(r"$\tan\beta$"), r"$\tan\beta$")
        self.assertEqual(p.math("unmatched $x"), "unmatched $x")

    def test_categories(self):
        self.c["primary_categories"] = ["math-ph"]
        self.assertFalse(self.find())
        self.c["primary_categories"] = ["hep-th"]
        self.assertTrue(self.find())
        self.m["arxiv_eprints"][0]["categories"] = []
        self.assertFalse(self.find())

    def test_affiliation(self):
        for value, expected in [("LAB-A, Zürich", True), ("Other, Lab A", True),
                                ("Lab ABC", False), ("a@lab-a.org", False), ("Lab B", False)]:
            self.assertEqual(p.affiliated(dict(raw_affiliations=[dict(value=value)]), ["Lab A"]), expected)

    def test_no_acknowledgement_match(self):
        self.m["authors"] = []
        self.m["abstracts"] = [dict(value="Thanks to Lab A")]
        self.assertFalse(self.find("affiliation"))
        self.page.assert_not_called()

    def test_header(self):
        self.m["report_numbers"] = []
        self.page.return_value = "Report No. ABC–TH–2025–08\nAbstract"
        self.assertIn("ABC-TH-2025-08", self.find("report")[KEY])
        self.page.return_value = "See ABC-TH-2025-08\nAbstract\nABC-TH-2025-09"
        self.assertFalse(self.find("report"))
        self.c["check_first_page"] = False
        self.page.return_value = "ABC-TH-2025-08"
        self.assertFalse(self.find("report"))

    def test_prefix(self):
        self.assertEqual(p.reports("NOTABC-TH-12, ABC-THX-3, XYZ/24/01", ["ABC-TH", "XYZ"]), ["XYZ/24/01"])

    def test_date_seen_and_versions(self):
        self.assertEqual(list(self.find()), [KEY])
        self.assertFalse(self.find(seen=[KEY]))
        self.m["preprint_date"] = "2024-12-31"
        self.assertFalse(self.find())

    def test_invalid_id(self):
        self.m["arxiv_eprints"][0]["value"] = "../oops"
        self.assertFalse(self.find())

    def test_no_abstract(self):
        self.c["include_abstract"] = False
        self.assertNotIn("＠channel", self.find()[KEY])

    def test_config(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"config"
            for change in [dict(match="typo"), dict(max_posts=True), dict(lookback_days=0),
                           dict(match="report", report_prefixes=[]), dict(typo=True)]:
                path.write_text(json.dumps(dict(self.c, **change)))
                with self.assertRaises(ValueError):
                    p.config(path)

    @patch("papers.time.sleep")
    def test_pagination_and_retry(self, sleep):
        page = dict(hits=dict(hits=[dict(metadata=self.m)]))
        with patch.object(p, "fetch", side_effect=[TimeoutError(), json.dumps(dict(page, links=dict(next="x"))),
                                                  json.dumps(page)]) as fetch:
            self.c["match"] = "either"
            self.assertEqual(len(list(p.records(self.c, START))), 2)
            self.assertIn("page=2", fetch.call_args.args[0])
            self.assertIn("authors.raw_affiliations", fetch.call_args.args[0])

    def test_known_example(self):
        data = json.dumps(dict(hits=dict(hits=[dict(metadata=self.m)])))
        self.c["match"] = "affiliation"
        with patch.object(p, "fetch", return_value=data), contextlib.redirect_stdout(io.StringIO()) as out:
            inspect_paper.inspect(KEY, self.c)
            self.assertIn("Accepted by the local rules", out.getvalue())
            self.assertIn("* García, Zoë Lab A", out.getvalue())
            self.c["affiliations"] = ["Elsewhere"]
            inspect_paper.inspect(KEY, self.c)
            self.assertIn("Excluded", out.getvalue())

    def test_year_filter_only_affects_discovery(self):
        self.c.update(match="report", year_in_pdf_search=True)
        start = dt.date(dt.date.today().year, 1, 1)
        self.assertIn(f'fulltext "ABC-TH-{start.year-1}"', p.query(self.c, start))
        self.assertIn("r ABC-TH-*", p.query(self.c, start))
        self.c["year_in_pdf_search"] = False
        self.assertIn('fulltext "ABC-TH"', p.query(self.c, start))

    def test_bad_pdf(self):
        with self.assertRaises(ValueError):
            p.extract(b"html")

    @unittest.skipUnless(shutil.which("pdftotext"), "Poppler required")
    def test_real_pdf(self):
        # Generate a tiny two-page document. Only the first report may survive.
        objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>"]
        for n in (5, 6):
            objs.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] "
                        "/Resources << /Font << /F 7 0 R >> >> /Contents %d 0 R >>" % n)
        for n in (1, 2):
            stream = f"BT /F 12 Tf 20 100 Td (ABC-TH-2025-{n}) Tj ET\n"
            objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}endstream")
        objs.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
        pdf, offsets = "%PDF-1.4\n", []
        for n, obj in enumerate(objs, 1):
            offsets.append(len(pdf))
            pdf += f"{n} 0 obj\n{obj}\nendobj\n"
        end = len(pdf)
        pdf += "xref\n0 8\n0000000000 65535 f \n"
        pdf += "".join(f"{o:010} 00000 n \n" for o in offsets)
        pdf += f"trailer\n<< /Size 8 /Root 1 0 R >>\nstartxref\n{end}\n%%EOF\n"
        self.assertEqual(p.reports(p.extract(pdf.encode()), ["ABC-TH"], True), ["ABC-TH-2025-1"])


class Delivery(unittest.TestCase):
    def setUp(self):
        quiet = contextlib.redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        self.log = Mock(entries={})
        self.batch = {KEY: "paper"}
        mock = patch.object(d, "request", return_value=(200, b"ok"))
        self.request = mock.start()
        self.addCleanup(mock.stop)

    def test_preview(self):
        d.run(self.batch, self.log)
        self.log.save.assert_not_called()
        self.request.assert_not_called()

    def test_success(self):
        d.run(self.batch, self.log, True, URL)
        self.assertEqual([c.args for c in self.log.save.call_args_list], [(KEY,"pending"), (KEY,"posted")])
        self.request.assert_called_once_with(URL, "POST", {"text":"paper"})

    def test_duplicate_and_skip(self):
        for status in ("posted", "skip"):
            self.log.entries[KEY] = status
            d.run(self.batch, self.log, True, URL)
        self.request.assert_not_called()

    def test_pending_blocks(self):
        self.log.entries["2501.00002"] = "pending"
        with self.assertRaises(RuntimeError):
            d.run(self.batch, self.log, True, URL)
        self.request.assert_not_called()

    def test_ambiguous(self):
        self.request.return_value = (200, b"login page")
        with self.assertRaises(RuntimeError):
            d.run(self.batch, self.log, True, URL)
        self.log.save.assert_called_once_with(KEY, "pending")

    def test_reservation_failure(self):
        self.log.save.side_effect = RuntimeError()
        with self.assertRaises(RuntimeError):
            d.run(self.batch, self.log, True, URL)
        self.request.assert_not_called()

    def test_limit(self):
        with self.assertRaises(RuntimeError):
            d.run(dict(self.batch, **{"2501.00002":"two"}), self.log, True, URL, 1)
        self.request.assert_not_called()

    def test_bad_hook(self):
        for url in ("", "http://chat.example/hooks/foo", "https://chat.example/other"):
            with self.assertRaises(ValueError):
                d.run(self.batch, self.log, True, url)
        self.log.save.assert_not_called()

    @patch.dict(os.environ, GITHUB_REPOSITORY="org/fork", DEFAULT_BRANCH="main", GH_TOKEN="fake")
    def test_ledger_round_trip(self):
        data = {"org/original": {KEY:"posted"}}
        file = dict(content=base64.b64encode(json.dumps(data).encode()).decode(), sha="one")
        self.request.side_effect = [(200,json.dumps(file)), (200,'{"content":{"sha":"two"}}')]
        log = d.Ledger()
        self.assertEqual(log.entries, {})
        log.save(KEY, "pending")
        payload = self.request.call_args.args[2]
        self.assertEqual(payload["sha"], "one")
        self.assertEqual(log.sha, "two")
        self.assertEqual(json.loads(base64.b64decode(payload["content"]))["org/fork"][KEY], "pending")


class TrafficTests(unittest.TestCase):
    def test_negative_result_revision_and_retry(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch, Mock
        import papers as app
        key = '2612.11888'
        def stamp(day):
            return app.ET.fromstring('<r><header><datestamp>'+day+'</datestamp></header></r>')
        fetch = Mock(side_effect=['no number', '', 'revised'])
        with tempfile.TemporaryDirectory() as d, patch.object(app, 'cache_dir', Path(d)), patch.object(app, 'count_request'), patch.object(app, 'oai', side_effect=[stamp('1'), stamp('1'), stamp('2'), stamp('2')]):
            def expire():
                name = key + '.json'
                app.remember(name, dict(app.cached(name), day='old'))
            self.assertEqual(app.page_cache(key, fetch), 'no number')
            self.assertEqual(app.page_cache(key, fetch), 'no number')
            expire()
            self.assertEqual(app.page_cache(key, fetch), 'no number')
            expire()
            self.assertEqual(app.page_cache(key, fetch), '')
            self.assertEqual(app.page_cache(key, fetch), 'revised')
            self.assertEqual(fetch.call_count, 3)

    def test_spacing(self):
        import papers as app
        from unittest.mock import patch
        with patch.object(app, 'last_request', 100), patch.object(app.time, 'monotonic', return_value=102), patch.object(app.time, 'sleep') as wait:
            app.count_request('test')
            self.assertGreaterEqual(wait.call_args[0][0], 13)


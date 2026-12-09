"""Read-only integration check using ordinary public INSPIRE records."""
import datetime as dt
from itertools import islice
import time

import contextlib
import io

import inspect_paper
import papers


def check():
    start = dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=45)
    for mode in ("report", "affiliation"):
        settings = dict(papers.config(), match=mode, report_prefixes=["CERN-TH"],
                        affiliations=["CERN"], check_first_page=False)
        hits = list(islice(papers.records(settings, start), 50))
        if mode == "report":
            ok = any(papers.reports(r["value"], ["CERN-TH"]) for m in hits
                     for r in m.get("report_numbers") or [])
        else:
            ok = any(papers.affiliated(a, ["CERN"]) for m in hits for a in m.get("authors") or [])
        if not ok:
            raise RuntimeError(f"No recognizable {mode} in recent reference sample")
        settings.update(primary_categories=[], include_abstract=False)
        matches = papers.find(settings, start, rows=hits)
        if not matches:
            raise RuntimeError(f"No messages produced for {mode}")
        key = next(iter(matches))
        print(f"Verified {mode} search against INSPIRE, including {key}")
        if mode == "report":
            time.sleep(2)
            with contextlib.redirect_stdout(io.StringIO()):
                accepted = inspect_paper.inspect(key, settings)
            if not accepted:
                raise RuntimeError("Known-paper lookup disagrees with the search")
            print("Verified the setup assistant's single-paper lookup")
        time.sleep(2)


if __name__ == "__main__":
    check()

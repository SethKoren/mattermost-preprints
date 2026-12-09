"""Read-only integration check using ordinary public INSPIRE records."""
import datetime as dt
from itertools import islice
import time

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
        print(f"Verified {mode} search against INSPIRE")
        time.sleep(2)


if __name__ == "__main__":
    check()

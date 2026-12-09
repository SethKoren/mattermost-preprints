"""Explain one arXiv example using the same rules as the bot. Never posts."""
import argparse
import datetime as dt
import json
import urllib.parse

import papers as p


def inspect(key, c):
    match = p.ID.fullmatch(key)
    if not match:
        raise ValueError("Supply a modern arXiv ID, for example 2501.01234")
    key = match[1]
    params = dict(q="arxiv:" + key, fields=p.FIELDS, size=10)
    data = json.loads(p.fetch("https://inspirehep.net/api/literature?" +
                              urllib.parse.urlencode(params), 48000000))
    rows = [h["metadata"] for h in data["hits"]["hits"]]
    if not rows:
        print("No INSPIRE record yet. The bot cannot discover this paper until it is indexed.")
        return
    for m in rows:
        print("Title:", p.preferred(m.get("titles"), "title"))
        print("Preprint date:", m.get("preprint_date") or m.get("earliest_date"))
        print("Categories (primary first):", m.get("arxiv_eprints"))
        print("Indexed report numbers:", [x.get("value") for x in m.get("report_numbers") or []])
        print("Author affiliations (* matches a configured alias):")
        for person in m.get("authors") or []:
            names = [a.get("value", "") for field in ("affiliations", "raw_affiliations")
                     for a in person.get(field) or []]
            print("*" if p.affiliated(person, c["affiliations"]) else "-",
                  person.get("full_name"), " / ".join(names) or "(missing)")
    matches = p.find(c, dt.date.min, rows=rows)
    if key in matches:
        print("\nAccepted by the local rules. Example message:\n")
        print(matches[key])
    else:
        print("\nExcluded or missing evidence. Check the mode, primary category, date, title, "
              "affiliation spellings and report format above.")
    print("\nThis direct lookup bypasses ordinary discovery, the date window and posting history. "
          "Also run a normal preview to check discovery.")
    return key in matches


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arxiv_id")
    inspect(parser.parse_args().arxiv_id, p.config())

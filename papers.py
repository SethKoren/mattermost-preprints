"""Find recent INSPIRE papers. This module never sends a message."""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import unicodedata
import urllib.parse
import urllib.request

FIELDS = ("control_number,titles,authors.full_name,authors.affiliations,"
          "authors.raw_affiliations,abstracts,preprint_date,earliest_date,"
          "report_numbers,arxiv_eprints")
ID = re.compile(r"(\d{4}\.\d{4,5})(?:v\d+)?", re.ASCII)
MODES = {"report", "affiliation", "either", "both"}


def config(path="group.json"):
    c = json.loads(Path(path).read_text(encoding="utf8"))
    keys = {"report_prefixes", "affiliations", "primary_categories", "match",
            "lookback_days", "max_posts", "check_first_page", "include_abstract"}
    if set(c) - {"year_in_pdf_search"} != keys or c["match"] not in MODES:
        raise ValueError("Check group.json keys and match mode")
    for k in ("report_prefixes", "affiliations", "primary_categories"):
        if not isinstance(c[k], list) or any(not isinstance(v, str) or not v.strip()
                or '"' in v or '\\' in v or not v.isprintable() for v in c[k]):
            raise ValueError(k)
    for prefix in c["report_prefixes"]:
        if not re.fullmatch(r"[A-Za-z0-9]+(?:[-./ ][A-Za-z0-9]+)*", prefix):
            raise ValueError("Use a literal prefix without a trailing separator")
    for k, mode in (("report_prefixes", "affiliation"), ("affiliations", "report")):
        if c["match"] != mode and not c[k]:
            raise ValueError("Missing " + k)
    for k, limit in (("lookback_days", 60), ("max_posts", 25)):
        if type(c[k]) is not int or not 1 <= c[k] <= limit:
            raise ValueError(k)
    for k in ("check_first_page", "include_abstract"):
        if type(c[k]) is not bool:
            raise ValueError(k)
    if type(c.get("year_in_pdf_search", False)) is not bool:
        raise ValueError("year_in_pdf_search")
    return c


def normalize(s):
    return re.sub("[‐‑‒–—−]", "-", unicodedata.normalize("NFKC", s).replace("\xad", ""))


def words(s):
    return " ".join(re.findall(r"[^_\W]+", normalize(s).casefold()))


def affiliated(person, aliases):
    for field in ("affiliations", "raw_affiliations"):
        for item in person.get(field) or []:
            value = re.sub(r"\S+@\S+|https?://\S+", " ", item.get("value", ""))
            address = " " + words(value) + " "
            if any(words(a) and " " + words(a) + " " in address for a in aliases):
                return True
    return False


def report_pattern(prefix):
    root = r"[-/ \t]+".join(map(re.escape, re.split("[-/ ]", prefix)))
    return re.compile(r"(?<![\w-])" + root +
                      r"[-/ \t]+\d+[A-Za-z]?(?:[-./]\d+[A-Za-z]?)*(?![\w/-])", re.I)


def reports(text, prefixes, page=False):
    found = set()
    lines = normalize(text).splitlines()
    for n, line in enumerate(lines):
        if page and re.match(r"\s*(references|bibliography)\b", line, re.I):
            break
        if page and re.match(r"\s*(abstract|introduction|acknowledgements)\b", line, re.I):
            break
        if page and n >= 45:
            break
        for part in re.split(r"\s{4,}|[,;|]", line):
            if page:
                part = re.sub(r"^\s*(?:report|preprint)(?:\s+(?:number|no\.?))?\s*[:=]?\s*",
                              "", part, flags=re.I).strip(" ():.")
            for prefix in prefixes:
                pattern = report_pattern(prefix)
                for m in pattern.finditer(part):
                    if not page or m.span() == (0, len(part)):
                        found.add(" ".join(m.group().split()))
    return sorted(found)


def query(c, start):
    terms = []
    if c["match"] != "affiliation":
        for prefix in c["report_prefixes"]:
            terms.append("r " + prefix + "-*" if re.fullmatch(r"[A-Za-z0-9.-]+", prefix)
                         else 'r "' + prefix + '"')
            if c["check_first_page"]:
                # A bare prefix can occur in hundreds of bibliographies. Groups
                # with year-based codes can narrow this expensive discovery step.
                if c.get("year_in_pdf_search"):
                    year = dt.datetime.now(dt.timezone.utc).year
                    terms.extend(f'fulltext "{prefix}-{y}"' for y in range(start.year - 1, year + 2))
                else:
                    terms.append('fulltext "' + prefix + '"')
    if c["match"] != "report":
        for name in c["affiliations"]:
            terms.extend(['aff "' + name + '"', 'authors.raw_affiliations.value:"' + name + '"'])
    return ("(" + " or ".join(terms) + ") and "
            f"(preprint_date:>={start} or earliest_date:>={start})")


def fetch(url, limit):
    req = urllib.request.Request(url, headers={"User-Agent": "MattermostPreprints/1.0"})
    with urllib.request.urlopen(req, timeout=45) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Response too large")
    return data


def records(c, start):
    page = 1
    while True:
        params = dict(q=query(c, start), fields=FIELDS, size=50, page=page, sort="mostrecent")
        url = "https://inspirehep.net/api/literature?" + urllib.parse.urlencode(params)
        for attempt in range(3):
            try:
                data = json.loads(fetch(url, 48000000))
                break
            except (OSError, ValueError):
                if attempt == 2:
                    raise
                time.sleep(4 * (attempt + 1))
        hits = data["hits"]["hits"]
        yield from (h["metadata"] for h in hits)
        if not data.get("links", {}).get("next"):
            return
        if not hits:
            raise ValueError("Empty intermediate INSPIRE page")
        page += 1
        time.sleep(1)


def extract(pdf):
    if b"%PDF-" not in pdf[:1024]:
        raise ValueError("Expected PDF")
    with tempfile.TemporaryDirectory() as tmp:
        result = subprocess.run(["pdftotext", "-layout", "-f", "1", "-l", "1",
                                 "-enc", "UTF-8", "-", "-"], input=pdf, cwd=tmp,
                                env={"HOME": tmp, "PATH": os.environ["PATH"]},
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=20, check=True)
    text = result.stdout.decode("utf8", "replace")
    if not text.strip():
        raise ValueError("No readable text")
    return text


import atexit
import xml.etree.ElementTree as ET
from collections import Counter

traffic = Counter()
cache_dir = Path('.arxiv-cache')
last_request = None


def count_request(kind):
    global last_request
    if last_request is not None:
        time.sleep(max(0, 15.1 - (time.monotonic() - last_request)))
    last_request = time.monotonic()
    traffic[kind] += 1


@atexit.register
def totals():
    print('arXiv requests:', sum(traffic[k] for k in ('metadata', 'abstract', 'pdf')),
          {k: traffic[k] for k in ('metadata', 'abstract', 'pdf', 'cache_hits')})


def cached(name):
    try:
        obj = json.loads((cache_dir / name).read_text())
        return obj if isinstance(obj, dict) else {}
    except (OSError, ValueError):
        return {}


def remember(name, data):
    cache_dir.mkdir(exist_ok=True)
    dest = cache_dir / name
    tmp = dest.with_suffix('.tmp')
    tmp.write_text(json.dumps(data))
    tmp.replace(dest)


def oai(**params):
    count_request('metadata')
    url = 'https://oaipmh.arxiv.org/oai?' + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={'User-Agent': 'MattermostPreprints/2.0'})
    with urllib.request.urlopen(req, timeout=60) as response:
        root = ET.fromstring(response.read(32000000))
    error = root.find('{*}error')
    if error is not None and error.get('code') != 'noRecordsMatch':
        raise ValueError('OAI error ' + str(error.get('code')))
    return root


def page_cache(key, download):
    if not re.fullmatch(r'\d{4}\.\d{4,5}', key):
        raise ValueError('Invalid paper ID')
    name = key + '.json'
    old = cached(name)
    today = dt.datetime.now(dt.timezone.utc).date().isoformat()
    if old.get('day') == today and old.get('text'):
        traffic['cache_hits'] += 1
        return old['text']
    try:
        root = oai(verb='GetRecord', metadataPrefix='arXiv', identifier='oai:arXiv.org:' + key)
        stamp = root.findtext('.//{*}header/{*}datestamp')
    except (OSError, ValueError, ET.ParseError):
        stamp = None
    if stamp and stamp == old.get('stamp') and old.get('text'):
        text = old['text']
        traffic['cache_hits'] += 1
    else:
        count_request('pdf')
        text = download(key)
    if text and text.strip():
        remember(name, dict(day=today, stamp=stamp, text=text))
    return text


def first_page(key):
    return page_cache(key, download_page)


def download_page(key):
    try:
        return extract(fetch("https://arxiv.org/pdf/" + key, 40000000))
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"Warning: cannot read {key} ({type(exc).__name__}). Will retry on later searches.")
        return ""


def clean(s):
    return " ".join(s.split()).replace("@", "＠").replace("![", "! [")


def preferred(items, field):
    ordered = sorted(items or [], key=lambda i: i.get("source", "").lower() != "arxiv")
    return next((clean(i[field]) for i in ordered if i.get(field)), "")


def math(s):
    # Keep adjacent letters inside the delimiters, e.g. N$^3$LO.
    s = re.sub(r"\\\((.+?)\\\)", lambda m: "$" + m[1] + "$", s)
    parts = re.split(r"(?<!\\)\$", s)
    if len(parts) % 2 == 0 or "$$" in s:
        return s
    for i in range(1, len(parts), 2):
        left = re.search(r"[A-Za-z0-9]+$", parts[i-1])
        right = re.match(r"[A-Za-z0-9]+", parts[i+1])
        expr = parts[i].strip()
        if left:
            expr = r"\mathrm{" + left[0] + "}" + expr
            parts[i-1] = parts[i-1][:left.start()]
        if right:
            expr += r"\mathrm{" + right[0] + "}"
            parts[i+1] = parts[i+1][right.end():]
        parts[i] = expr
    return "$".join(parts)


def format_post(m, key, cats, numbers, flags, abstract):
    title = math(preferred(m.get("titles"), "title"))
    if not title:
        return None
    label = " — " + ", ".join(numbers) if numbers else ""
    heading = "**" + title + "**" + label
    if cats:
        heading += "  \n" + " · Cross-listed in ".join(filter(None, [cats[0], ", ".join(cats[1:])]))
    authors = []
    for person, bold in zip(m.get("authors") or [], flags):
        family, sep, given = clean(person.get("full_name", "")).partition(", ")
        name = given + " " + family if sep else family
        if name:
            authors.append("**" + name + "**" if bold else name)
    if len(authors) > 35:
        authors = authors[:35] + ["et al."]
    record = str(m.get("control_number", ""))
    target = "literature/" + record if record.isascii() and record.isdigit() else "literature?q=arxiv%3A" + key
    links = (f"[arXiv:{key}](https://arxiv.org/abs/{key}) · [PDF](https://arxiv.org/pdf/{key})"
             f" · [INSPIRE](https://inspirehep.net/{target})")
    summary = math(preferred(m.get("abstracts"), "value")) if abstract else ""
    if len(summary) > 6000:
        summary = "Long abstract available on arXiv."
    return "\n\n".join(filter(None, [heading, ", ".join(authors), links, summary]))


def find(c, start, seen=(), *, rows=None):
    result = {}
    mode = c["match"]
    for m in (records(c, start) if rows is None else rows):
        date = m.get("preprint_date") or m.get("earliest_date", "")
        if not re.fullmatch(r"\d{4}-\d\d-\d\d", date) or dt.date.fromisoformat(date) < start:
            continue
        flags = [affiliated(p, c["affiliations"]) for p in m.get("authors") or []]
        if mode in ("affiliation", "both") and not any(flags):
            continue
        indexed = reports("\n".join(x.get("value", "") for x in m.get("report_numbers") or []),
                          c["report_prefixes"])
        for e in m.get("arxiv_eprints") or []:
            match = ID.fullmatch(e.get("value", ""))
            if not match or match[1] in seen or match[1] in result:
                continue
            key = match[1]
            cats = list(dict.fromkeys("math-ph" if x == "math.MP" else clean(x)
                                      for x in e.get("categories") or []))
            if c["primary_categories"] and (not cats or cats[0] not in c["primary_categories"]):
                continue
            numbers = indexed
            if not numbers and mode != "affiliation" and not (mode == "either" and any(flags)):
                if c["check_first_page"]:
                    numbers = reports(first_page(key), c["report_prefixes"], page=True)
                if not numbers:
                    continue
            text = format_post(m, key, cats, numbers, flags, c["include_abstract"])
            if text:
                result[key] = text
    return dict(sorted(result.items()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output")
    parser.add_argument("--since", type=dt.date.fromisoformat)
    args = parser.parse_args()
    settings = config()
    if settings["check_first_page"] and settings["match"] != "affiliation" and not shutil.which("pdftotext"):
        parser.error("Install Poppler or disable check_first_page")
    today = dt.datetime.now(dt.timezone.utc).date()
    start = max(args.since or dt.date.min, today - dt.timedelta(days=settings["lookback_days"] - 1))
    print("Searching since", start, query(settings, start))
    matches = find(settings, start)
    print(len(matches), "matching papers")
    if args.output:
        Path(args.output).write_text(json.dumps(matches))
    else:
        for message in matches.values():
            print("\n" + message)

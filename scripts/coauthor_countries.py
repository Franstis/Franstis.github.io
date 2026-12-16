#!/usr/bin/env python3
"""Count the countries my co-authors work in, for the map on Research → Networks.

Reads the papers in _data/publications.json (written by update_publications.py)
and finds where each co-author was on each paper:
  1. OpenAlex (openalex.org), by the paper's DOI, or its arXiv DOI when it has
     no journal DOI or OpenAlex does not know that one. OpenAlex gives each
     author the countries of their institutions on that paper.
  2. For papers OpenAlex does not have: Crossref's affiliations for the DOI,
     each matched to an institution, and so a country, by ROR (ror.org).
Papers with neither (most conference proceedings) are left out; the build log
lists them. No keys are needed.

Writes _data/coauthor_countries.json:
  countries  for each country: ISO code, name, number of co-authors there, the
             number of papers I wrote with them, their names, and a shade
             (1-4) for the map
Each co-author counts once, where they were on our most recent paper together
(the latest one that gives their country): in both countries if they had
affiliations in two then. Co-authors are told apart by ORCID, or by initial and surname without one. I am
left out by ORCID, or by surname for authors without one.

If OpenAlex cannot be reached, the existing data file is left untouched.

Usage:
  python3 scripts/coauthor_countries.py
"""
import datetime
import json
import pathlib
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

import hidden_people  # same folder: co-authors left out of the Networks page

ROOT = pathlib.Path(__file__).resolve().parent.parent
PUBS_FILE = ROOT / "_data" / "publications.json"
WORLD_FILE = ROOT / "_data" / "world.json"
OUT_FILE = ROOT / "_data" / "coauthor_countries.json"

MY_ORCID = "0000-0003-1189-2617"
MY_SURNAME = "pistis"
# Co-authors shown with another name than the one OpenAlex or Crossref gives
# (full name as they give it -> name shown on the map)
SHOWN_AS = {
    "Junais Madathodika": "Junais",  # goes by his given name only
}
WORKS_URL = "https://api.openalex.org/works"
COUNTRY_URL = "https://api.openalex.org/countries/{}"
CROSSREF_URL = "https://api.crossref.org/works/{}"
ROR_URL = "https://api.ror.org/v2/organizations"
USER_AGENT = "publication-list/1.0 (+https://franstis.github.io)"
BATCH = 50
# Lowest number of co-authors for each shade on the map
SHADES = [1, 3, 10, 30]
ORCID = re.compile(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]")
NETWORK_ERRORS = (urllib.error.URLError, TimeoutError, ValueError, KeyError)


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def fetch_works(dois):
    """OpenAlex works for these DOIs, by lower-case DOI."""
    found = {}
    for i in range(0, len(dois), BATCH):
        params = urllib.parse.urlencode({
            "filter": "doi:" + "|".join(dois[i:i + BATCH]), "per-page": BATCH,
            "select": "id,doi,publication_date,authorships",
        })
        for w in get(f"{WORKS_URL}?{params}")["results"]:
            if w.get("doi"):
                found[w["doi"].lower().removeprefix("https://doi.org/")] = w
    return found


def plain(text):
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def person(orcid, given, family):
    """Who an author is: their ORCID, or their first initial and surname."""
    m = ORCID.search(orcid or "")
    if m:
        return m.group()
    return f"{plain(given)[:1]} {plain(family)}".strip()


def from_openalex(w):
    """(key, name, countries) for each author of an OpenAlex work."""
    for a in w["authorships"]:
        author = a.get("author") or {}
        name = author.get("display_name") or a.get("raw_author_name") or "?"
        given, _, family = name.rpartition(" ")
        yield person(author.get("orcid"), given, family), name, a.get("countries") or []


ror_cache = {}


def ror_country(affiliation):
    """The country of the institution ROR matches to this affiliation, if it is sure."""
    if affiliation not in ror_cache:
        url = f"{ROR_URL}?{urllib.parse.urlencode({'affiliation': affiliation})}"
        chosen = [i for i in get(url).get("items", []) if i.get("chosen")]
        ror_cache[affiliation] = (chosen[0]["organization"]["locations"][0]["geonames_details"]["country_code"]
                                  if chosen else None)
    return ror_cache[affiliation]


def from_crossref(doi):
    """(key, name, countries) for each author of a paper, from Crossref and ROR."""
    for a in get(CROSSREF_URL.format(urllib.parse.quote(doi)))["message"].get("author", []):
        given, family = a.get("given", ""), a.get("family", "")
        countries = {ror_country(x["name"]) for x in a.get("affiliation", []) if x.get("name")}
        yield person(a.get("ORCID"), given, family), f"{given} {family}".strip(), sorted(c for c in countries if c)


def crossref_date(doi):
    """The paper's publication date as YYYY-MM-DD (missing parts as 01)."""
    m = get(CROSSREF_URL.format(urllib.parse.quote(doi)))["message"]
    for key in ("published", "published-print", "published-online", "issued"):
        parts = (m.get(key) or {}).get("date-parts", [[None]])[0]
        if parts and parts[0]:
            return "-".join(f"{v:02d}" for v in (parts + [1, 1])[:3])
    return ""


def main():
    if not PUBS_FILE.exists():
        sys.exit(f"No {PUBS_FILE.name}: run update_publications.py first")
    papers = [p for g in json.load(open(PUBS_FILE, encoding="utf-8"))["groups"] for p in g["items"]]
    world = json.load(open(WORLD_FILE, encoding="utf-8"))
    names = {c["id"]: c["name"] for c in world["countries"] + world["dots"]}

    def arxiv_doi(p):
        return f"10.48550/arxiv.{p['arxiv'].lower()}" if p.get("arxiv") else None

    try:
        works = fetch_works([p["doi"].lower() for p in papers if p.get("doi")])
        found = {i: works[p["doi"].lower()] for i, p in enumerate(papers)
                 if p.get("doi") and p["doi"].lower() in works}
        retry = {i: arxiv_doi(p) for i, p in enumerate(papers) if i not in found and arxiv_doi(p)}
        if retry:
            more = fetch_works(list(retry.values()))
            found.update({i: more[d] for i, d in retry.items() if d in more})
    except NETWORK_ERRORS as e:
        print(f"OpenAlex could not be read ({e}); {OUT_FILE.name} left as it is")
        return

    # Each paper once (its journal and arXiv versions are one work), with its authors
    authors_of, source = {}, {"OpenAlex": 0, "Crossref and ROR": 0}
    for i, w in found.items():
        if w["id"] not in authors_of:
            authors_of[w["id"]] = (w.get("publication_date") or "", list(from_openalex(w)))
            source["OpenAlex"] += 1
    missing = []
    for i, p in enumerate(papers):
        if i in found:
            continue
        if p.get("doi"):
            try:
                authors_of[p["doi"].lower()] = (crossref_date(p["doi"]), list(from_crossref(p["doi"])))
                source["Crossref and ROR"] += 1
                continue
            except NETWORK_ERRORS as e:
                print(f"  Crossref or ROR could not be read for {p['doi']} ({e})")
        missing.append(p.get("title", "?"))

    people = {}  # co-author -> name (the longest spelling seen)
    works = {}   # co-author -> the papers we wrote together
    where = {}   # co-author -> (date of the latest paper that gives their country, countries then)
    for work, (date, authors) in authors_of.items():
        for key, name, countries in authors:
            if key == MY_ORCID or (not ORCID.fullmatch(key) and key.endswith(" " + MY_SURNAME)):
                continue
            if hidden_people.is_hidden(name):
                continue
            if len(name) > len(people.get(key, "")):
                people[key] = name
            works.setdefault(key, set()).add(work)
            if not countries:
                continue
            last = where.get(key)
            if last is None or date > last[0]:
                where[key] = (date, set(countries))
            elif date == last[0]:  # two papers on the same day: both count
                last[1].update(countries)

    by_country = {}  # country -> {"people": set, "papers": set}
    for key, (_, countries) in where.items():
        for cc in countries:
            c = by_country.setdefault(cc, {"people": set(), "papers": set()})
            c["people"].add(key)
            c["papers"] |= works[key]
    placed = set().union(*(c["people"] for c in by_country.values())) if by_country else set()

    countries = []
    for cc, c in by_country.items():
        if cc not in names:
            try:
                names[cc] = get(COUNTRY_URL.format(cc))["display_name"]
            except NETWORK_ERRORS:
                names[cc] = cc
        n = len(c["people"])
        countries.append({
            "id": cc, "name": names[cc], "coauthors": n, "papers": len(c["papers"]),
            "shade": sum(n >= s for s in SHADES),
            "names": sorted({SHOWN_AS.get(people[k], people[k]) for k in c["people"]}, key=lambda s: plain(s.split()[-1])),
        })
    countries.sort(key=lambda c: (-c["coauthors"], c["name"]))

    data = {
        "updated": datetime.date.today().isoformat(),
        "papers": len(authors_of), "papers_total": len(papers),
        "coauthors": len(people), "unplaced": len(set(people) - placed),
        "shades": SHADES, "countries": countries,
    }
    OUT_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUT_FILE.name}: {len(countries)} countries, {len(people)} co-authors "
          f"({data['unplaced']} with no country), {len(authors_of)} of {len(papers)} papers "
          f"({', '.join(f'{n} from {s}' for s, n in source.items())})")
    for t in missing:
        print(f"  left out, not found on OpenAlex or Crossref: {t[:80]}")


if __name__ == "__main__":
    main()

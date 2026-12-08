#!/usr/bin/env python3
"""Find my released codes and data, and list the new ones in the LaTeX CV.

Looks in two places:
  Zenodo  every record with my ORCID among its creators: software becomes a
          "Code release", a dataset a "Data release" (posters, talks and other
          uploads are left out). A record that points to one of my papers (as
          Zenodo's "related identifiers": its DOI or arXiv ID) is linked to it.
  SciX    the data products SciX lists for each paper (_data/publications.json,
          from update_publications.py): a CDS catalogue becomes a "Data
          release", named after the paper's journal reference (J/A+A/683/A203).

and writes the ones the CV does not mention yet to releases.tex, next to
main.tex, as \\cventry lines for its "Research Data & Software" section
(main.tex reads it with \\InputIfFileExists{releases.tex}{}{}).

A release counts as mentioned when main.tex names it anywhere, comments
included: its Zenodo record (any version) or its CDS catalogue. So:
  - to reword an entry, move it into main.tex and edit it there: it then
    leaves releases.tex;
  - to leave a release out, put its link in a comment in main.tex,
    e.g. "% not mine: https://zenodo.org/records/12345".

releases.tex is rewritten from scratch each time. If Zenodo cannot be read, or
the paper list does not come from SciX (no token), it is left as it is.

Usage:
  python3 scripts/find_releases.py _cv/main.tex
"""
import datetime
import json
import pathlib
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
PUBS_FILE = ROOT / "_data" / "publications.json"

MY_ORCID = "0000-0003-1189-2617"
ZENODO_URL = "https://zenodo.org/api/records"
PAGE = 25  # the most Zenodo returns at once without a token
CDS_URL = "https://cdsarc.cds.unistra.fr/viz-bin/cat/{}"
USER_AGENT = "publication-list/1.0 (+https://franstis.github.io)"
KINDS = {"software": "Code release", "dataset": "Data release"}
# Journal abbreviations as CDS writes them in catalogue names
CDS_JOURNALS = {"A&A": "A+A", "MNRAS": "MNRAS", "ApJ": "ApJ", "ApJS": "ApJS", "ApJL": "ApJ",
                "AJ": "AJ", "PASP": "PASP"}
NETWORK_ERRORS = (urllib.error.URLError, TimeoutError, ValueError, KeyError)


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def latex(text):
    """Text made safe for LaTeX."""
    special = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
               "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\^{}"}
    return "".join(special.get(ch, ch) for ch in re.sub(r"\s+", " ", text).strip())


def paper_label(p):
    """'Pistis et al.\\ 2025', as the CV names papers (the site links it to SciX)."""
    surname = p["authors"][0]["name"].split()[0] if p.get("authors") else "?"
    return f"{surname} et al.\\ {p['year']}" if p.get("year") else None


def zenodo_records():
    """My Zenodo records, one per concept (the latest version), with all their version ids."""
    concepts, page = {}, 1
    while True:
        params = urllib.parse.urlencode({"q": f'creators.orcid:"{MY_ORCID}"', "all_versions": "true",
                                         "size": PAGE, "page": page, "sort": "newest"})
        hits = get(f"{ZENODO_URL}?{params}")["hits"]
        for h in hits["hits"]:
            c = concepts.setdefault(str(h.get("conceptrecid") or h["id"]), {"ids": set(), "latest": None})
            c["ids"].add(str(h["id"]))
            if c["latest"] is None or h["metadata"].get("publication_date", "") > \
                    c["latest"]["metadata"].get("publication_date", ""):
                c["latest"] = h
        if page * PAGE >= hits["total"]:
            return concepts
        page += 1


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main_tex = pathlib.Path(sys.argv[1])
    out_file = main_tex.with_name("releases.tex")
    if not main_tex.exists():
        print(f"{main_tex} not found; nothing to do")
        return
    cv = main_tex.read_text(encoding="utf-8")
    pubs = json.load(open(PUBS_FILE, encoding="utf-8"))
    if pubs.get("source") not in ("ads", "scix"):  # "ads": update_publications.py's label for SciX
        print(f"The paper list does not come from SciX (no token?); {out_file.name} left as it is")
        return
    papers = [p for g in pubs["groups"] for p in g["items"]]
    by_id = {}
    for p in papers:
        if p.get("doi"):
            by_id[p["doi"].lower()] = p
        if p.get("arxiv"):
            by_id[f"arxiv:{p['arxiv'].lower()}"] = p
            by_id[f"10.48550/arxiv.{p['arxiv'].lower()}"] = p

    try:
        concepts = zenodo_records()
    except NETWORK_ERRORS as e:
        print(f"Zenodo could not be read ({e}); {out_file.name} left as it is")
        return

    found = []  # (kind, date, title, url, link text, paper)
    for concept, c in concepts.items():
        h = c["latest"]
        m = h["metadata"]
        kind = KINDS.get((m.get("resource_type") or {}).get("type"))
        if not kind:
            continue
        ids = c["ids"] | {concept}
        if any(re.search(rf"zenodo\S*?\b{i}\b", cv) for i in ids):
            continue
        paper = None
        for r in m.get("related_identifiers") or []:
            key = r.get("identifier", "").lower().removeprefix("https://doi.org/").removeprefix("arxiv:")
            paper = by_id.get(key) or by_id.get(f"arxiv:{key}")
            if paper:
                break
        found.append((kind, m.get("publication_date", ""), m["title"], f"https://zenodo.org/records/{h['id']}",
                      "Zenodo", paper))

    for p in papers:
        if not any(d.split(":")[0].upper() == "CDS" for d in p.get("data") or []):
            continue
        journal, ref = CDS_JOURNALS.get(p.get("venue")), p.get("ref") or ""
        vol_page = [x.strip() for x in ref.split(",")]
        if not journal or len(vol_page) != 2 or not all(vol_page):
            print(f"  SciX lists a CDS catalogue for \"{p['title'][:60]}\", but its name cannot be "
                  f"worked out from \"{p.get('venue')} {ref}\": add it by hand")
            continue
        name = f"J/{journal}/{vol_page[0]}/{vol_page[1]}"
        if name in cv:
            continue
        found.append(("Data release", str(p.get("year") or ""), f"Catalogue: {p['title']}", CDS_URL.format(name),
                      f"CDS: {name}", p))

    # Codes first, then data, newest first within each
    found.sort(key=lambda r: r[1], reverse=True)
    found.sort(key=lambda r: r[0] != "Code release")
    lines = [
        "% Released codes and data found automatically (scripts/find_releases.py in the",
        "% website repository): my Zenodo records and the CDS catalogues SciX lists for",
        "% my papers, when main.tex does not mention them yet. Rewritten by every build:",
        "% to reword an entry, move it into main.tex; to leave one out, put its link",
        "% in a comment in main.tex.",
        "",
    ]
    for kind, date, title, url, where, paper in found:
        linked = f" (linked to {paper_label(paper)})" if paper and paper_label(paper) else ""
        lines += [f"\\cventry{{{kind}}}{{%",
                  f"    \\textbf{{{latex(title)}}} --",
                  f"    \\href{{{url}}}{{{latex(where)}}}{linked}}}",
                  ""]
    text = "\n".join(lines)
    old = out_file.read_text(encoding="utf-8") if out_file.exists() else None
    if text != old:
        out_file.write_text(text, encoding="utf-8")
    print(f"{out_file.name}: {len(found)} releases not in main.tex"
          + "".join(f"\n  {k}: {t[:70]} ({u})" for k, _, t, u, _, _ in found)
          + ("" if text != old else " (unchanged)"))


if __name__ == "__main__":
    main()

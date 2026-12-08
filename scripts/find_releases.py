#!/usr/bin/env python3
"""Find my released codes and data, and list the new ones in the LaTeX CV.

Looks in three places:
  Zenodo  every record with my ORCID among its creators: software becomes a
          "Code release", a dataset a "Data release" (posters, talks and other
          uploads are left out). A record that points to one of my papers (as
          Zenodo's "related identifiers": its DOI or arXiv ID) is linked to it.
  SciX    the data products SciX lists for each paper (_data/publications.json,
          from update_publications.py): a CDS catalogue becomes a "Data
          release", named after the paper's journal reference (J/A+A/683/A203).
  arXiv   the "Data availability" section of each paper's arXiv HTML version
          (papers from about December 2023 on): a GitHub repository there joins
          the paper's code entry ("Zenodo, GitHub"), or becomes a code entry of
          its own; Zenodo records and CDS catalogues there are added as above,
          even when the Zenodo record does not carry my ORCID.

and writes the ones the CV does not mention yet to releases.tex, next to
main.tex, as \\cventry lines for its "Research Data & Software" section
(main.tex reads it with \\InputIfFileExists{releases.tex}{}{}).

A release counts as mentioned when main.tex names it anywhere, comments
included: its Zenodo record (any version), its GitHub repository or its CDS
catalogue. So:
  - to reword an entry, move it into main.tex and edit it there: it then
    leaves releases.tex;
  - to leave a release out, put its link in a comment in main.tex,
    e.g. "% not mine: https://github.com/someone/tool".

releases.tex is rewritten from scratch each time. If Zenodo cannot be read, or
the paper list does not come from SciX (no token), it is left as it is.
GITHUB_TOKEN, when set, is used to read GitHub repository descriptions.

Usage:
  python3 scripts/find_releases.py _cv/main.tex
"""
import html
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
PUBS_FILE = ROOT / "_data" / "publications.json"

MY_ORCID = "0000-0003-1189-2617"
ZENODO_URL = "https://zenodo.org/api/records"
PAGE = 25  # the most Zenodo returns at once without a token
CDS_URL = "https://cdsarc.cds.unistra.fr/viz-bin/cat/{}"
ARXIV_HTML = "https://arxiv.org/html/{}"
DATA_AVAILABILITY = re.compile(r"data\s+(?:and\s+(?:code|software)\s+)?availability", re.I)
GITHUB = re.compile(r"github\.com/([\w.-]+/[\w.-]+)", re.I)
ZENODO = re.compile(r"zenodo\.(?:org/(?:records?|doi/10\.5281/zenodo\.)/?|)(\d+)", re.I)
CDS = re.compile(r"(J/[A-Za-z+&]+/\d+/[\w./]+)")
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


def data_availability(arxiv_id):
    """The links in the "Data availability" section of a paper's arXiv HTML version
    (arXiv has one for papers from about December 2023 on); [] without one."""
    try:
        req = urllib.request.Request(ARXIV_HTML.format(arxiv_id), headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=60) as resp:
            page = resp.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError):
        return []
    finally:
        time.sleep(3)  # arXiv asks for one request every 3 seconds
    heads = [(m.start(), re.sub(r"<[^>]+>", "", m.group(2)))
             for m in re.finditer(r"<h([1-6])[^>]*>(.*?)</h\1>", page, re.S)]
    links = []
    for i, (pos, title) in enumerate(heads):
        if DATA_AVAILABILITY.search(title):
            section = page[pos:heads[i + 1][0] if i + 1 < len(heads) else pos + 20000]
            text = html.unescape(re.sub(r"<[^>]+>", " ", section))
            for url in re.findall(r'href="(https?://[^"]+)"', section) + re.findall(r"https?://[^\s<>\"]+", text):
                url = url.rstrip(").,;]")
                if url not in links:
                    links.append(url)
    return links


def github_title(repo):
    """A short name for a GitHub repository: its description up to the first colon, or its name."""
    headers = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
    try:
        req = urllib.request.Request(f"https://api.github.com/repos/{repo}", headers=headers)
        with urllib.request.urlopen(req, timeout=60) as resp:
            about = (json.load(resp).get("description") or "").split(":")[0].strip()
    except NETWORK_ERRORS:
        about = ""
    return about if 0 < len(about) <= 90 else repo.split("/")[1]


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

    def in_cv(*patterns):
        return any(re.search(p, cv, re.I) for p in patterns)

    def zenodo_in_cv(ids):
        return in_cv(*(rf"zenodo\S*?\b{i}\b" for i in ids))

    # Each release: kind, date, title, links [(url, label)], paper
    releases, by_concept = [], {}

    def add_zenodo(concept, c, paper=None):
        h, m = c["latest"], c["latest"]["metadata"]
        kind = KINDS.get((m.get("resource_type") or {}).get("type"))
        if not kind or zenodo_in_cv(c["ids"] | {concept}):
            return
        if not paper:
            for r in m.get("related_identifiers") or []:
                key = r.get("identifier", "").lower().removeprefix("https://doi.org/").removeprefix("arxiv:")
                paper = by_id.get(key) or by_id.get(f"arxiv:{key}")
                if paper:
                    break
        r = {"kind": kind, "date": m.get("publication_date", ""), "title": m["title"],
             "links": [(f"https://zenodo.org/records/{h['id']}", "Zenodo")], "paper": paper}
        releases.append(r)
        by_concept[concept] = r

    for concept, c in concepts.items():
        add_zenodo(concept, c)

    # CDS catalogues SciX lists for the papers
    def add_cds(name, paper):
        if name in cv or any(name in u for r in releases for u, _ in r["links"]):
            return
        releases.append({"kind": "Data release", "date": str(paper.get("year") or ""),
                         "title": f"Catalogue: {paper['title']}", "links": [(CDS_URL.format(name), f"CDS: {name}")],
                         "paper": paper})

    for p in papers:
        if not any(d.split(":")[0].upper() == "CDS" for d in p.get("data") or []):
            continue
        journal, ref = CDS_JOURNALS.get(p.get("venue")), p.get("ref") or ""
        vol_page = [x.strip() for x in ref.split(",")]
        if not journal or len(vol_page) != 2 or not all(vol_page):
            print(f"  SciX lists a CDS catalogue for \"{p['title'][:60]}\", but its name cannot be "
                  f"worked out from \"{p.get('venue')} {ref}\": add it by hand")
            continue
        add_cds(f"J/{journal}/{vol_page[0]}/{vol_page[1]}", p)

    # The links in each paper's data availability section
    known_ids = {i: concept for concept, c in concepts.items() for i in c["ids"] | {concept}}
    for p in papers:
        if not p.get("arxiv"):
            continue
        github = []
        for url in data_availability(p["arxiv"]):
            if m := GITHUB.search(url):
                repo = m.group(1).removesuffix(".git")
                if repo not in github and not in_cv(rf"github\.com/{re.escape(repo)}\b"):
                    github.append(repo)
            elif m := ZENODO.search(url):
                rid = m.group(1)
                concept = known_ids.get(rid)
                if concept:  # one of mine: link it to this paper if nothing else did
                    if concept in by_concept and not by_concept[concept]["paper"]:
                        by_concept[concept]["paper"] = p
                    continue
                try:
                    rec = get(f"{ZENODO_URL}/{rid}")
                except NETWORK_ERRORS as e:
                    print(f"  Zenodo record {rid} (data availability of {p['arxiv']}) could not be read ({e})")
                    continue
                concept = str(rec.get("conceptrecid") or rec["id"])
                for i in (rid, str(rec["id"]), concept):
                    known_ids[i] = concept
                add_zenodo(concept, {"ids": {rid, str(rec["id"])}, "latest": rec}, p)
            elif m := CDS.search(url):
                add_cds(m.group(1).rstrip("/"), p)
        # A GitHub repository joins the paper's code entry, or gets one of its own
        for repo in github:
            link = (f"https://github.com/{repo}", "GitHub")
            code = next((r for r in releases if r["paper"] is p and r["kind"] == "Code release"), None)
            if code:
                code["links"].append(link)
            else:
                releases.append({"kind": "Code release", "date": str(p.get("year") or ""),
                                 "title": github_title(repo), "links": [link], "paper": p})

    # Codes first, then data, newest first within each
    releases.sort(key=lambda r: r["date"], reverse=True)
    releases.sort(key=lambda r: r["kind"] != "Code release")
    lines = [
        "% Released codes and data found automatically (scripts/find_releases.py in the",
        "% website repository): my Zenodo records, the CDS catalogues SciX lists for my",
        "% papers, and the GitHub, Zenodo and CDS links in their data availability",
        "% sections, when main.tex does not mention them yet. Rewritten by every build:",
        "% to reword an entry, move it into main.tex; to leave one out, put its link",
        "% in a comment in main.tex.",
        "",
    ]
    for r in releases:
        paper = r["paper"]
        linked = f" (linked to {paper_label(paper)})" if paper and paper_label(paper) else ""
        links = ", ".join(f"\\href{{{url}}}{{{latex(label)}}}" for url, label in r["links"])
        lines += [f"\\cventry{{{r['kind']}}}{{%",
                  f"    \\textbf{{{latex(r['title'])}}} --",
                  f"    {links}{linked}}}",
                  ""]
    text = "\n".join(lines)
    old = out_file.read_text(encoding="utf-8") if out_file.exists() else None
    if text != old:
        out_file.write_text(text, encoding="utf-8")
    print(f"{out_file.name}: {len(releases)} releases not in main.tex"
          + "".join(f"\n  {r['kind']}: {r['title'][:60]} ({', '.join(u for u, _ in r['links'])})" for r in releases)
          + ("" if text != old else " (unchanged)"))


if __name__ == "__main__":
    main()

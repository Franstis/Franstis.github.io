#!/usr/bin/env python3
"""Draw the world map behind "Where my co-authors are" (Research → Networks).

Turns Natural Earth's 1:110m countries (public domain, naturalearthdata.com)
into SVG paths in the Equal Earth projection and writes _data/world.json:
  view       the SVG viewBox
  countries  one entry per country: ISO 3166-1 alpha-2 code, name, path
  dots       countries too small to draw at this scale (Malta, Singapore, ...):
             code, name and the point where a dot marks them
Antarctica is left out. The map only needs redoing if the borders should change:

  curl -LO https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_110m_admin_0_countries.geojson
  curl -LO https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_110m_admin_0_tiny_countries.geojson
  python3 scripts/make_world.py ne_110m_admin_0_countries.geojson ne_110m_admin_0_tiny_countries.geojson
"""
import json
import math
import pathlib
import sys

OUT_FILE = pathlib.Path(__file__).resolve().parent.parent / "_data" / "world.json"
WIDTH = 1000          # SVG units across the whole map
MIN_STEP = 0.6        # points closer than this (SVG units) to the last one are dropped

# Equal Earth projection (Šavrič, Patterson & Jenny 2018)
A1, A2, A3, A4 = 1.340264, -0.081106, 0.000893, 0.003796
M = math.sqrt(3) / 2
X_MAX = math.pi / (M * A1)  # x at longitude 180° on the equator


def project(lon, lat):
    lam, phi = math.radians(lon), math.radians(lat)
    t = math.asin(M * math.sin(phi))
    t2, t6 = t * t, t ** 6
    x = lam * math.cos(t) / (M * (A1 + 3 * A2 * t2 + t6 * (7 * A3 + 9 * A4 * t2)))
    y = t * (A1 + A2 * t2 + t6 * (A3 + A4 * t2))
    return x, y


def code(p):
    """The ISO alpha-2 code (Natural Earth's ISO_A2 is -99 for France and Norway)."""
    for key in ("ISO_A2_EH", "ISO_A2"):
        if p.get(key) and p[key] != "-99":
            return p[key]
    return p["ADM0_A3"]


def name(p):
    # NAME is short but abbreviated for some ("Bosnia and Herz."): then the long one
    return p["NAME_LONG"] if "." in p["NAME"] else p["NAME"]


def main(countries_file, tiny_file):
    scale = WIDTH / (2 * X_MAX)
    shapes = []
    for f in json.load(open(countries_file, encoding="utf-8"))["features"]:
        p, g = f["properties"], f["geometry"]
        if p["ADM0_A3"] == "ATA":
            continue
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        rings = [[project(lon, lat) for lon, lat in ring] for poly in polys for ring in poly]
        shapes.append((code(p), name(p), rings))
    ys = [y for _, _, rings in shapes for ring in rings for _, y in ring]
    top, bottom = max(ys), min(ys)
    height = round((top - bottom) * scale + 2)

    def xy(x, y):
        return round(x * scale + WIDTH / 2, 1), round((top - y) * scale + 1, 1)

    def fmt(v):
        return f"{v:.1f}".rstrip("0").rstrip(".")

    out = []
    for iso, label, rings in shapes:
        d = []
        for ring in rings:
            pts = [xy(x, y) for x, y in ring]
            kept = [pts[0]]
            for pt in pts[1:-1]:
                if math.dist(pt, kept[-1]) >= MIN_STEP:
                    kept.append(pt)
            if len(kept) < 3:
                continue
            d.append("M" + " ".join(f"{fmt(x)},{fmt(y)}" for x, y in kept) + "Z")
        out.append({"id": iso, "name": label, "d": "".join(d)})
    out.sort(key=lambda c: c["name"])
    drawn = {c["id"] for c in out}

    dots = []
    for f in json.load(open(tiny_file, encoding="utf-8"))["features"]:
        p = f["properties"]
        iso = code(p)
        if iso in drawn or len(iso) != 2:
            continue
        x, y = xy(*project(*f["geometry"]["coordinates"]))
        dots.append({"id": iso, "name": name(p), "x": x, "y": y})
        drawn.add(iso)
    dots.sort(key=lambda c: c["name"])

    OUT_FILE.write_text(json.dumps({"view": f"0 0 {WIDTH} {height}", "countries": out, "dots": dots},
                                   ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"Wrote {OUT_FILE.name}: {len(out)} countries, {len(dots)} dots, "
          f"{OUT_FILE.stat().st_size // 1024} KB")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])

"""Starter product set for a country: the products most scanned IN THAT COUNTRY, from a cleaned product file
(after build_compact.py + postclean.py), small enough to bundle in the app (<1 MB) so search has the everyday
brands before the country's full pack has downloaded (docs/world/04-plan.md).

python3 -I scripts/off_au/starter.py <cleaned products.json> <out starter_xx.json> [count=2000] \
    [--popularity pop.parquet --country au]

Ranking. `sc` (unique_scans_n) counts scans from every country, so on its own it puts French and Moroccan
products first in the US and New Zealand lists. Open Food Facts' popularity_tags rank products per country and
year ("top-1000-us-scans-2025"); with --popularity (a parquet of `code, pop` where pop is the list of those tags,
see README) a product's score is its best tier each year, recent years weighted more. Products the country's
tags don't rank come after, by `sc`. OFF uses "gb" for the UK. Without --popularity: by `sc` only.

Same keys as au_products.json. Open Food Facts data, ODbL: publish it with the other product files
(ontrack-food-data).
"""
import json, re, sys

args = sys.argv[1:]
opts = {}
for flag in ("--popularity", "--country"):
    if flag in args:
        i = args.index(flag)
        opts[flag] = args[i + 1]
        del args[i:i + 2]
src, out = args[0], args[1]
n = int(args[2]) if len(args) > 2 else 2000

TIER = {"top-10": 9, "top-50": 8, "top-100": 7, "top-500": 6, "top-1000": 5, "top-5000": 4, "top-10000": 3,
        "top-50000": 2, "top-100000": 1, "top-country": 0.5}
YEAR = {2026: 1.0, 2025: 0.9, 2024: 0.8, 2023: 0.6, 2022: 0.4, 2021: 0.35, 2020: 0.3, 2019: 0.25}

score = {}
if "--popularity" in opts:
    import duckdb
    cc = {"uk": "gb"}.get(opts["--country"], opts["--country"])
    tag = re.compile(rf"^(top-[a-z0-9]+)-{cc}-scans-(\d{{4}})$")
    for code, pop in duckdb.connect().execute(
            f"SELECT code, pop FROM read_parquet('{opts['--popularity']}') WHERE len(pop) > 0").fetchall():
        best = {}
        for t in pop:
            m = tag.match(t)
            if m and m.group(1) in TIER:
                y = int(m.group(2))
                best[y] = max(best.get(y, 0), TIER[m.group(1)])
        if best:
            score[code] = sum(p * YEAR.get(y, 0.2) for y, p in best.items())

rows = json.load(open(src))
ranked = [e for e in rows if score.get(e["id"], 0) > 0 or e.get("sc", 0) > 0]
ranked.sort(key=lambda e: (-score.get(e["id"], 0), -e.get("sc", 0)))
picked = ranked[:n]
data = json.dumps(picked, ensure_ascii=False, separators=(",", ":")).encode()
if len(data) >= 1_000_000:
    sys.exit(f"{out}: {len(data):,} bytes, over the 1 MB budget; use a smaller count")
open(out, "wb").write(data)
local = sum(1 for e in picked if score.get(e["id"], 0) > 0)
print(f"{out}: {len(picked)} products (of {len(rows):,}; {local} ranked by the country's own scans), {len(data):,} bytes")

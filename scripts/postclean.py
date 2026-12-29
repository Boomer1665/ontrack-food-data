"""Second cleaning pass over the compact au_products.json (idempotent).

Run after build_compact.py:  python3 -I scripts/off_au/postclean.py OnTrack/Resources/au_products.json

1. Drops physically impossible rows (>920 kcal/100 g, macros > 105 g/100 g, energy far from macros
   when there's no alcohol to explain it).
2. Repairs rows whose "per 100" values are really per serving: the same brand + name listed elsewhere
   with energy ≈ this row × 100 / serving size.
3. Repairs plain milks listed per 250 mL glass, and soft/sports/energy drinks listed per can
   (no soft drink has >20 g carbs per 100 mL).
"""
import json, re, sys, statistics, unicodedata

NUTRIENTS = ["kj", "p", "f", "c", "su", "fi", "sf", "na"]
ALCOHOL = re.compile(r"\b(beer|ale|lager|ipa|stout|cider|wine|vodka|gin|rum|ron|rhum|whisk(e)?y|bourbon|tequila|liqueur|"
                     r"champagne|prosecco|spritz|seltzer|sake|soju|vermouth|brandy|cognac|chardonnay|shiraz|merlot|"
                     r"sauvignon|pinot|riesling|rosé|rose|cuv[eé]e|bacardi|jack|jim beam|baileys|kahlua|alcoholic|"
                     r"j[aä]germeister|drambuie|amour|schnapps|amaretto|limoncello|ouzo|sambuca|aperol|campari|"
                     r"\d+(\.\d+)?\s*%)", re.I)
PLAIN_MILK = re.compile(r"^(?:(?:full cream|lite|light|skim|skinny|low fat|reduced fat|fresh|whole|hilo|lactose free|"
                        r"a2|organic|farmhouse|permeate free|unhomogenised|extra light|trim)\s*)*milk$", re.I)

DRINK = re.compile(r"\b(soft drink|soda|cola|coke|pepsi|lemonade|ginger beer|sports? drink|electrolyte|gatorade|powerade|"
                   r"iced tea|energy drink|red bull|monster|sparkling|mineral water|kombucha|tonic|solo|fanta|sprite|"
                   r"creaming soda|mountain dew|schweppes|bundaberg)\b", re.I)
NOT_DRINK = re.compile(r"cordial|syrup|concentrate|powder|mix|tablet|chips|biscuit|cracker|lolly|lollies|gumm|jelly|"
                       r"ice cream|chocolate|cake|scone|bread|crisps|sweets|\bbar\b|rum|vodka|whisk|bourbon|\bgin\b|%", re.I)


def norm(s):
    """Word-set key, accents folded; Unicode-safe (ASCII-only folding made every Japanese or Greek name the
    same empty key, grouping unrelated products)."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).casefold()
    return " ".join(sorted(set(re.findall(r"[^\W_]+", s)) - {"the", "and", "with", "s"}))


def kcal(x):
    return x["kj"] / 4.184


def macro_kcal(x):
    return 4 * x.get("p", 0) + 4 * x.get("c", 0) + 9 * x.get("f", 0) + 2 * x.get("fi", 0)


def scale(x, k):
    for n in NUTRIENTS:
        if n in x and x[n] is not None:
            x[n] = round(x[n] * k, 1) if n != "kj" else round(x[n] * k)


def main(path):
    rows = json.load(open(path))
    keep, dropped, fixed = [], [], []
    for x in rows:
        e, m = kcal(x), macro_kcal(x)
        grams = x.get("p", 0) + x.get("c", 0) + x.get("f", 0)
        boozy = ALCOHOL.search(x["n"] + " " + (x.get("b") or ""))
        if e > 920 or grams > 105:
            dropped.append((x["n"], x.get("b"), round(e), round(m), "impossible")); continue
        if m > 30 and e > 1.6 * m + 40 and not boozy:
            dropped.append((x["n"], x.get("b"), round(e), round(m), "energy>>macros")); continue
        if m > 40 and e < 0.5 * m - 20:
            dropped.append((x["n"], x.get("b"), round(e), round(m), "energy<<macros")); continue
        keep.append(x)

    groups = {}
    for x in keep:
        groups.setdefault((norm(x.get("b")), norm(x["n"]), x.get("u")), []).append(x)
    for g in groups.values():
        if len(g) < 2:
            continue
        for x in g:
            sq = x.get("sq") or 0
            if not (sq >= 200 or 0 < sq <= 50):   # ratio ≥2: not confusable with flavour variants
                continue
            ratio = sq / 100
            others = [o["kj"] for o in g if o is not x and o["kj"] > 0]
            if not others or x["kj"] <= 0:
                continue
            ref = statistics.median(others)
            if abs(x["kj"] / ref - ratio) / ratio < 0.10:
                fixed.append((x["n"], x.get("b"), x["kj"], round(x["kj"] / ratio), "per-serving"))
                scale(x, 1 / ratio)

    for x in keep:
        sq = x.get("sq") or 0
        if PLAIN_MILK.match(x["n"].strip()) and x["kj"] > 380 and sq >= 200:
            fixed.append((x["n"], x.get("b"), x["kj"], round(x["kj"] * 100 / sq), "milk per glass"))
            scale(x, 100 / sq)

        text = x["n"] + " " + (x.get("b") or "")
        if DRINK.search(text) and not NOT_DRINK.search(text) and x.get("c", 0) > 20 and sq >= 200:
            fixed.append((x["n"], x.get("b"), x["kj"], round(x["kj"] * 100 / sq), "drink per can"))
            scale(x, 100 / sq)

    json.dump(keep, open(path, "w"), ensure_ascii=False, separators=(",", ":"))
    print(f"kept {len(keep)} of {len(rows)}; dropped {len(dropped)}; repaired {len(fixed)}")
    for d in dropped: print("DROP", d)
    for f in fixed: print("FIX ", f)


if __name__ == "__main__":
    main(sys.argv[1])

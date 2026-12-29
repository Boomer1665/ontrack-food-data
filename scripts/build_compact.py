"""OnTrack: build OnTrack/Resources/au_products.json (Open Food Facts, ODbL) from the AU parquet subset.
Step 2: analyse the Australian OFF subset, apply cleaning rules, write a compact app dataset.

Usage: python -I build_compact.py <au_raw.parquet> <outdir> [uk_products] [--langs en,fr] [--exclude pet_codes.parquet]
Writes: <outdir>/au_products.json.gz (cleaned, compact, AFCD-like keys), <outdir>/stats.json,
        <outdir>/au_products.json (uncompressed, for size measurements), <outdir>/rejects_sample.json

--langs: the country's own languages, most used first (default en). The product's name in one of them is used;
         when that isn't English and an English name exists, it is kept as "ne" (English alias for search).
         Names in another script (Japanese, Greek…) are only kept when a local language uses that script.
--exclude: a parquet/text file of barcodes to drop (pet food found by OFF categories, see README).
Pet food is also dropped by name/brand words, so the build works without the file.
"""
import duckdb, sys, json, re, gzip, lzma, collections, unicodedata, os

args = sys.argv[1:]
opts = {}
for flag in ("--langs", "--exclude"):
    if flag in args:
        i = args.index(flag)
        opts[flag] = args[i + 1]
        del args[i:i + 2]
src, outdir = args[0], args[1]
base = args[2] if len(args) > 2 else "au_products"   # uk_products for the UK subset
LOCAL = [l.strip() for l in opts.get("--langs", "en").split(",") if l.strip()]
NON_LATIN_LANGS = {"ja", "zh", "ko", "ru", "uk", "bg", "sr", "el", "ar", "fa", "he", "th", "hi", "ka", "hy", "mk", "be"}
KEEP_NON_LATIN = any(l in NON_LATIN_LANGS for l in LOCAL)
os.makedirs(outdir, exist_ok=True)
con = duckdb.connect()
rows = con.execute(f"SELECT * FROM read_parquet('{src}')").fetchall()
cols = [d[0] for d in con.description]
rows = [dict(zip(cols, r)) for r in rows]
EXCLUDE = set()
if "--exclude" in opts:
    ex = opts["--exclude"]
    if ex.endswith(".parquet"):
        EXCLUDE = {r[0] for r in con.execute(f"SELECT code FROM read_parquet('{ex}')").fetchall()}
    else:
        EXCLUDE = {l.strip() for l in open(ex) if l.strip()}
# Pet food by words, for when OFF's categories are missing (whole words; brands that only make pet food)
PET = re.compile(r"(?<!hot )(?<!hot-)(?<!corn )\b(dog|dogs|cat|cats|puppy|puppies|kitten|kittens|pet|pets|canine|feline)\s*"
                 r"(food|foods|treats?|biscuits?|kibble|chews?|dinner|pouch|jerky|dental)\b"
                 r"|\bfor (adult |senior |small |large )?(dogs|cats|puppies|kittens)\b"
                 r"|\b(chaton|chiot|hund|hunde|katze|katzen)\b"
                 r"|\b(whiskas|pedigree|friskies|fancy feast|sheba|iams|royal canin|hill'?s science|purina|dentastix|"
                 r"schmackos|meow mix|blue buffalo|greenies|supercoat|beneful|alpo|milk-bone|winalot|bakers complete|"
                 r"natures menu|wainwright'?s|canagan|james wellbeloved|forthglade|applaws|lily'?s kitchen|ziwi peak)\b", re.I)

S = collections.Counter()          # headline counters
brand_counts = collections.Counter()
lang_counts = collections.Counter()
reject_reasons = collections.Counter()
reject_samples = collections.defaultdict(list)

NUT = {"energy-kj": "kj", "energy-kcal": "kcal", "energy": "energy", "proteins": "p", "fat": "f",
       "carbohydrates": "c", "sugars": "su", "fiber": "fi", "saturated-fat": "sf", "sodium": "na", "salt": "salt",
       "alcohol": "al"}

NON_LATIN = re.compile(r"[\u0370-\u03ff\u0400-\u04ff\u0590-\u06ff\u0e00-\u0e7f\u1100-\u11ff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")

def pick_name(pn, lang):
    """product_name is a list of {lang,text}. Prefer the country's own languages (LOCAL, in order; the
    product's main name counts as its own language), then English, then the main name, then any.
    Returns (name, its language, English name or None). With LOCAL = [en] this is the old order: en, main, lang."""
    if not pn:
        return None, None, None
    by = {}
    for e in pn:
        t = (e.get("text") or "").strip()
        if t:
            by.setdefault(e.get("lang"), t)
    if "main" in by and lang and lang not in by:
        by[lang] = by["main"]
    order = []
    for l in LOCAL:
        if l == lang:
            order.append(l)
    order += [l for l in LOCAL if l not in order] + ["en", "main", lang]
    for k in order:
        if k and k in by:
            kl = lang if k == "main" else k
            en = by.get("en")
            return by[k], kl, (en if en and kl != "en" and en.casefold() != by[k].casefold() else None)
    if by:
        k, t = next(iter(by.items()))
        return t, k, None
    return None, None, None


def ukey(s):
    """Unicode-safe comparison key: accents folded, case folded, punctuation and spaces removed
    (the old ASCII-only key turned every Japanese or Greek name into the same empty string)."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[\W_]+", "", s.casefold())

def tidy(s):
    s = re.sub(r"\s+", " ", s).strip()
    return s

def first_brand(b):
    if not b:
        return ""
    return tidy(b.split(",")[0])

def bnorm(b):
    b = unicodedata.normalize("NFKD", b.replace("\u2019", "'"))
    b = "".join(ch for ch in b if not unicodedata.combining(ch)).casefold()
    b = re.sub(r"'s\b", "s", b)
    return re.sub(r"[^\w&]+|_", " ", b).strip()

dev_hist = collections.Counter()
repaired = collections.Counter()

def r1(x):
    return None if x is None else round(float(x), 1)

def is_liquid(q, unit):
    s = f"{q or ''} {unit or ''}".lower()
    return bool(re.search(r"\d\s*(ml|l|litre|liter|cl)\b", s)) or (unit or "").lower() in ("ml", "l", "cl")

out = []
seen_keys = {}
for r in rows:
    S["au_total"] += 1
    if r["obsolete"]:
        S["obsolete"] += 1
    name, nlang, en_name = pick_name(r["product_name"], r["lang"])
    brand = first_brand(r["brands"])
    lang_counts[r["lang"] or "?"] += 1
    nut = {}
    for e in r["nutriments"] or []:
        k = NUT.get(e.get("name"))
        if k and e.get("100g") is not None:
            nut[k] = float(e["100g"])
    kj = nut.get("kj")
    if kj is None and nut.get("energy") is not None:
        kj = nut["energy"]  # OFF 'energy' is always kJ (derived from kJ, else kcal x 4.184)
    if kj is None and nut.get("kcal") is not None:
        kj = nut["kcal"] * 4.184
    p, f, c = nut.get("p"), nut.get("f"), nut.get("c")
    na = nut.get("na")
    if na is None and nut.get("salt") is not None:
        na = nut["salt"] / 2.5
    has_name = bool(name)
    has_brand = bool(brand)
    has_core = None not in (kj, p, f, c)
    S["with_name"] += has_name
    S["with_brand"] += has_brand
    S["with_energy"] += kj is not None
    S["with_core_nutrition"] += has_core
    S["with_core_and_name"] += has_core and has_name
    S["with_core_name_brand"] += has_core and has_name and has_brand
    for k in ("su", "fi", "sf"):
        S[f"with_{k}"] += nut.get(k) is not None
    S["with_sodium"] += na is not None
    S["with_serving"] += bool(r["serving_quantity"]) or bool(r["serving_size"])
    S["with_quantity"] += bool(r["quantity"])
    if has_core and has_name and brand:
        brand_counts[bnorm(brand)] += 1

    # ---- cleaning rules ----
    reasons = []
    if r["obsolete"]:
        reasons.append("obsolete")
    if r["code"] in EXCLUDE or PET.search(f"{name or ''} | {r['brands'] or ''} | {en_name or ''}"):
        reasons.append("pet_food")
    if not has_name:
        reasons.append("no_name")
    if not has_core:
        reasons.append("missing_core_nutrition")
    flags = []
    if has_core:
        vals = [v for v in (p, f, c, nut.get("su"), nut.get("fi"), nut.get("sf")) if v is not None]
        if any(v < 0 for v in vals + [kj]) or any(v > 100 for v in vals) or p + f + c > 105:
            reasons.append("impossible_values")
        if kj > 3800:
            reasons.append("energy_over_3800kJ")
        su, sf = nut.get("su"), nut.get("sf")
        if (su is not None and su > c + 0.5) or (sf is not None and sf > f + 0.5):
            flags.append("sub_gt_parent")  # sugars > carbs / satfat > fat
        fi = nut.get("fi") or 0
        al = nut.get("al") or 0
        calc_kj = 17 * p + 37 * f + 17 * c + 8 * fi + 29 * al
        calc_kcal = calc_kj / 4.184
        S["energy_checked"] += 1
        if max(kj, calc_kj) >= 100:  # skip near-zero foods (water, diet drinks)
            dev = abs(kj - calc_kj) / max(calc_kj, 1)
            dev_hist["<=10%" if dev <= .1 else "10-20%" if dev <= .2 else "20-35%" if dev <= .35 else "35-60%" if dev <= .6 else ">60%"] += 1
            if dev > 0.20 and abs(kj - calc_kj) > 80:
                # kcal typed into the kJ field? -> repair (x4.184) when macros confirm it
                if calc_kcal > 0 and abs(kj - calc_kcal) / calc_kcal <= 0.15:
                    reject_reasons["(repaired) kcal_entered_as_kj"] += 1
                    kj = kj * 4.184
                elif abs(kj / 4.184 - calc_kj) / max(calc_kj, 1) <= 0.15 and kj > calc_kj:
                    reject_reasons["(repaired) kj_value_typed_in_kcal_field"] += 1
                    kj = kj / 4.184
                else:
                    reasons.append("energy_macro_mismatch_gt20")
        elif kj == 0 and calc_kj > 200:
            reasons.append("zero_energy_with_macros")
    if has_name:
        if not KEEP_NON_LATIN and NON_LATIN.search(name) and not re.search(r"[a-zA-Z]{3,}", name):
            flags.append("non_latin_name")
            reasons.append("non_english_name")
        elif nlang not in ("en", None) and r["lang"] not in ("en",):
            flags.append("name_lang_" + str(nlang))
        if len(name) < (1 if KEEP_NON_LATIN and NON_LATIN.search(name) else 3) or re.fullmatch(r"[\d\W_]+", name) \
                or name.strip() == (r["code"] or "").strip():
            reasons.append("junk_name")
    for rr in reasons:
        reject_reasons[rr] += 1
        if len(reject_samples[rr]) < 8:
            reject_samples[rr].append({"code": r["code"], "name": name, "brand": brand, "kj": r1(kj), "p": r1(p), "f": r1(f), "c": r1(c)})
    for fl in flags:
        S["flag_" + (fl if not fl.startswith("name_lang_") else "name_not_english_tagged")] += 1
    if reasons:
        continue

    name = tidy(name)
    segs = [x.strip() for x in name.split(" - ")]  # "X - Brand - Brand - Brand" spam
    if len(segs) > 2:
        seen = []
        for x in segs:
            if x.lower() not in [y.lower() for y in seen]:
                seen.append(x)
        name = " - ".join(seen)
    name = name[:90]
    e = {"id": r["code"], "n": name}
    if en_name:
        e["ne"] = tidy(en_name)[:90]
    if brand:
        e["b"] = brand
    e["u"] = "ml" if is_liquid(r["quantity"], r["product_quantity_unit"]) else "g"
    e.update({"kj": round(kj), "p": r1(p), "f": r1(f), "c": r1(c)})
    for k, v in (("su", nut.get("su")), ("fi", nut.get("fi")), ("sf", nut.get("sf"))):
        if v is not None:
            e[k] = r1(v)
    if na is not None:
        e["na"] = round(na * 1000)  # mg, like afcd.json
    try:
        sq = float(r["serving_quantity"]) if r["serving_quantity"] else None
    except ValueError:
        sq = None
    if sq and 0 < sq < 2000:
        e["sq"] = round(sq, 1)
    if r["serving_size"]:
        e["s"] = tidy(r["serving_size"])[:40]
    if r["quantity"]:
        e["q"] = tidy(r["quantity"])[:30]
    pop = r["unique_scans_n"] or 0
    if pop:
        e["sc"] = int(pop)
    # duplicate detection: same brand+name+quantity (normalised) -> keep most scanned / most recent
    key = (bnorm(brand), ukey(name), re.sub(r"\s", "", (r["quantity"] or "").casefold()))
    S["clean_before_dedupe"] += 1
    if key in seen_keys:
        S["dup_brand_name_qty"] += 1
        j = seen_keys[key]
        old = out[j]
        if (e.get("sc", 0), r["last_modified_t"] or 0) > (old.get("sc", 0), old.get("_t", 0)):
            e["_t"] = r["last_modified_t"] or 0
            out[j] = e
        continue
    e["_t"] = r["last_modified_t"] or 0
    seen_keys[key] = len(out)
    out.append(e)

# same brand + name listed several times (sizes, re-entries): drop rows whose energy is >15% from
# the group's median when the group has >= 3 rows (catches per-serve values entered as per 100 g)
groups = collections.defaultdict(list)
for i, e in enumerate(out):
    groups[(bnorm(e.get("b", "")), ukey(e["n"]))].append(i)
drop = set()
for ids in groups.values():
    if len(ids) >= 3:
        kjs = sorted(out[i]["kj"] for i in ids)
        med = kjs[len(kjs) // 2]
        for i in ids:
            if med > 0 and abs(out[i]["kj"] - med) / med > 0.15:
                drop.add(i)
S["group_median_outliers_dropped"] = len(drop)
out = [e for i, e in enumerate(out) if i not in drop]
for e in out:
    e.pop("_t", None)
    e.pop("q", None)        # pack size isn't used by the app
out.sort(key=lambda e: -e.get("sc", 0))
S["clean_final"] = len(out)

# exact-duplicate nutrition among same brand+name but different quantity (e.g. multipack sizes)
bn = collections.Counter((bnorm(e.get("b", "")), ukey(e["n"])) for e in out)
S["same_brand_name_diff_qty_extra_rows"] = sum(v - 1 for v in bn.values() if v > 1)

raw = json.dumps(out, ensure_ascii=False, separators=(",", ":")).encode()
open(os.path.join(outdir, f"{base}.json"), "wb").write(raw)
gz = gzip.compress(raw, 9)
open(os.path.join(outdir, f"{base}.json.gz"), "wb").write(gz)
sizes = {"json_raw": len(raw), "gzip9": len(gz), "xz9e": len(lzma.compress(raw, preset=9 | lzma.PRESET_EXTREME))}

stats = {"energy_deviation_hist": dict(dev_hist), "counts": dict(S), "reject_reasons": dict(reject_reasons.most_common()), "sizes": sizes,
         "top_brands": brand_counts.most_common(60), "product_lang": lang_counts.most_common(15)}
json.dump(stats, open(os.path.join(outdir, "stats.json"), "w"), indent=1, ensure_ascii=False)
json.dump(reject_samples, open(os.path.join(outdir, "rejects_sample.json"), "w"), indent=1, ensure_ascii=False)
print(json.dumps({k: stats[k] for k in ("energy_deviation_hist", "counts", "reject_reasons", "sizes")}, indent=1))

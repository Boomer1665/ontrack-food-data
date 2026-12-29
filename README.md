# OnTrack food data: packaged products

Cleaned subsets of [Open Food Facts](https://world.openfoodfacts.org): about 62,000 products tagged as sold in Australia and about 137,000 tagged as sold in the United Kingdom, each with energy, protein, fat and carbohydrate per 100 g or 100 mL. They're the packaged-product databases bundled in the OnTrack iOS app (one per region).

Also included: starter sets for the United States, Canada, New Zealand, Ireland, Australia and the UK, the 2,000 most popular products in each country, ranked by Open Food Facts' per-country popularity.

## Files

- `data/au_products.json`: Australian products, one JSON array, one object per product.
- `data/uk_products.json`: UK products, same format.
- `data/starter_<cc>.json` (`us`, `ca`, `nz`, `ie`, `au`, `uk`): starter sets, same format.
- `scripts/`: the scripts that build it from the Open Food Facts database export.

### Fields

| Key | Meaning |
|---|---|
| `id` | Barcode |
| `n`, `b` | Product name, brand |
| `u` | Unit: `g` or `ml` (values are per 100 of it) |
| `kj` | Energy (kJ) |
| `p`, `f`, `c` | Protein, fat, carbohydrate (g) |
| `su`, `fi`, `sf` | Sugars, fibre, saturated fat (g), when known |
| `na` | Sodium (mg), when known |
| `sq`, `s` | Serving quantity and label, when known |
| `sc` | Popularity score used for ranking |
| `ne` | English name, when `n` is in another local language (for example Canadian French) |

## Rebuild

Needs about 8 GB free and Python with `duckdb`.

```sh
# 1. Download https://huggingface.co/datasets/openfoodfacts/product-database/resolve/main/food.parquet
python -I scripts/extract_au.py food.parquet au_raw.parquet      # Australian subset (DuckDB)
python -I scripts/build_compact.py au_raw.parquet out/           # cleaning, de-duplication, compact JSON
python3 -I scripts/postclean.py out/au_products.json             # per-serving and kJ repairs

# UK: the same steps with the country tag and output name
python -I scripts/extract_au.py food.parquet uk_raw.parquet en:united-kingdom
python -I scripts/build_compact.py uk_raw.parquet out/ uk_products
python3 -I scripts/postclean.py out/uk_products.json

# Other countries: the country tag, an output name, and the country's languages (local name first, English kept as `ne`)
python -I scripts/extract_au.py food.parquet ca_raw.parquet en:canada
python -I scripts/build_compact.py ca_raw.parquet out/ ca_products --langs en,fr
python3 -I scripts/postclean.py out/ca_products.json

# Starter set: the most popular products in that country, from Open Food Facts' popularity_tags
# pop.parquet: SELECT code, list_filter(popularity_tags, lambda x: regexp_matches(x, '-(au|gb|us|ca|nz|ie)-')) AS pop
#              FROM read_parquet('food.parquet')
python3 -I scripts/starter.py out/ca_products.json starter_ca.json 2000 --popularity pop.parquet --country ca
```

Cleaning drops products without core nutrition or a usable name, impossible values, and energy that disagrees with the macros by more than 20% (it repairs kcal/kJ mix-ups). It drops pet food, and removes duplicates (names and brands compared with accents and case folded) and energy outliers more than 15% from the median of the same brand and name.

## Licence

This database is a derivative of Open Food Facts and is made available under the [Open Database License (ODbL) v1.0](https://opendatacommons.org/licenses/odbl/1-0/). Individual contents are under the [Database Contents License](https://opendatacommons.org/licenses/dbcl/1-0/).

Source: © Open Food Facts contributors, https://world.openfoodfacts.org.

The scripts in `scripts/` are released under the MIT licence.

Nutrition values come from the community and from product labels. They may contain errors and aren't medical or dietary advice.

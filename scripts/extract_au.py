"""Step 1: filter the Open Food Facts Parquet export (Hugging Face openfoodfacts/product-database,
food.parquet) down to products whose countries_tags contain a country (default en:australia).
Usage: python -I extract_au.py <food.parquet> <au_raw.parquet> [en:united-kingdom]
Works on a local file or directly on the https:// URL (DuckDB httpfs, slower)."""
import duckdb, sys, time
src, out = sys.argv[1], sys.argv[2]
country = sys.argv[3] if len(sys.argv) > 3 else "en:australia"
con = duckdb.connect()
if src.startswith("http"):
    con.execute("INSTALL httpfs; LOAD httpfs;")
t = time.time()
con.execute(f"""COPY (
 SELECT code, product_name, generic_name, brands, brands_tags, lang, quantity, product_quantity, product_quantity_unit,
        serving_size, serving_quantity, nutrition_data_per, nutriments, countries_tags, main_countries_tags, stores_tags,
        categories_tags, states_tags, data_quality_errors_tags, completeness, popularity_key, unique_scans_n, scans_n,
        last_modified_t, created_t, obsolete, no_nutrition_data, nutriscore_grade
 FROM read_parquet('{src}')
 WHERE list_contains(countries_tags, '{country}')
) TO '{out}' (FORMAT parquet, COMPRESSION zstd)""")
n_all = con.execute(f"SELECT count(*) FROM read_parquet('{src}')").fetchone()[0]
n_au = con.execute(f"SELECT count(*) FROM read_parquet('{out}')").fetchone()[0]
print(f"all products {n_all}, {country} {n_au}, {time.time()-t:.0f}s")

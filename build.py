#!/usr/bin/env python3
"""Build and validate the NYC warehouse from an independently retrieved snapshot."""
import argparse
from collections import Counter
import csv
from datetime import datetime
from itertools import groupby
from pathlib import Path
import re
import sqlite3
from statistics import median
import tempfile
from contextlib import closing

from sources import SOURCES, csv_rows, sha256_file, snapshot, write_json

ROOT = Path(__file__).resolve().parent
MISSING = "Not recorded"
BOROUGHS = {1, 2, 3, 4, 5}
BATCH_SIZE = 5000
INSERTS = {
    "sales": """INSERT INTO fact_property_sale
              (source_row_id, borough_id, sale_date, sale_price, building_category)
              VALUES (?, ?, ?, ?, ?)""",
    "trees": """INSERT INTO fact_street_tree
              (tree_id, borough_id, observed_on, status, health, species)
              VALUES (?, ?, ?, ?, ?, ?)""",
}
FACTS = {"sales": "fact_property_sale", "trees": "fact_street_tree"}


class RejectedRow(ValueError):
    """A single record failed a documented normalization rule."""


def integer(value, reason):
    text = value.strip()
    if not re.fullmatch(r"[+-]?[0-9]{1,19}(?:\.0+)?", text):
        raise RejectedRow(reason)
    number = int(text.split(".")[0])
    if not -(2 ** 63) <= number < 2 ** 63:
        raise RejectedRow(reason)
    return number


def borough(value):
    code = integer(value, "invalid_borough")
    if code not in BOROUGHS:
        raise RejectedRow("invalid_borough")
    return code


def iso_day(value, reason):
    text = value.strip()
    if not re.match(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[T ]|$)", text):
        raise RejectedRow(reason)
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat()
    except ValueError as error:
        raise RejectedRow(reason) from error


def clean_text(value):
    return " ".join(value.split())


def category(value, allowed, reason):
    text = clean_text(value).casefold()
    if not text:
        return MISSING
    if text not in allowed:
        raise RejectedRow(reason)
    return text.capitalize()


def normalize_sale(row):
    key = row["source_row_id"].strip()
    if not key:
        raise RejectedRow("missing_source_row_id")
    borough_id = borough(row["borough"])
    sale_date = iso_day(row["sale_date"], "invalid_sale_date")
    if not "2019-01-01" <= sale_date < "2024-01-01":
        raise RejectedRow("sale_date_outside_window")
    amount = integer(row["sale_price"], "invalid_sale_price")
    if amount <= 0:
        raise RejectedRow("nonpositive_sale_price")
    return key, borough_id, sale_date, amount, clean_text(row["building_class_category"]) or MISSING


def normalize_tree(row):
    key = integer(row["tree_id"], "invalid_tree_id")
    if key <= 0:
        raise RejectedRow("invalid_tree_id")
    borough_id = borough(row["borocode"])
    observed_on = iso_day(row["created_at"], "invalid_observation_date") if row["created_at"].strip() else None
    status = category(row["status"], {"alive", "dead", "stump"}, "invalid_tree_status")
    health = category(row["health"], {"good", "fair", "poor"}, "invalid_health")
    species = clean_text(row["spc_common"]).casefold() or MISSING
    return key, borough_id, observed_on, status, health, species


def load_fact(db, name, path, expected_rows):
    normalize = {"sales": normalize_sale, "trees": normalize_tree}[name]
    accepted_keys = set()
    rejected = Counter()
    missing = Counter()
    rows = 0
    inserts, rejects = [], []
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        for rows, row in enumerate(csv_rows(stream, SOURCES[name]["fields"]), 1):
            try:
                values = normalize(row)
                key = values[0]
                if key in accepted_keys:
                    raise RejectedRow("duplicate_source_row_id" if name == "sales" else "duplicate_tree_id")
            except RejectedRow as exc:
                reason = str(exc)
                rejected[reason] += 1
                rejects.append((name, rows, reason))
            else:
                accepted_keys.add(key)
                inserts.append(values)
                if name == "sales":
                    missing["building_category"] += int(values[4] == MISSING)
                else:
                    missing["observed_on"] += int(values[2] is None)
                    for idx, field in enumerate(("status", "health", "species"), 3):
                        missing[field] += int(values[idx] == MISSING)
            if rows % BATCH_SIZE == 0:
                db.executemany(INSERTS[name], inserts)
                db.executemany("INSERT INTO rejected_record VALUES (?, ?, ?)", rejects)
                inserts.clear()
                rejects.clear()
    db.executemany(INSERTS[name], inserts)
    db.executemany("INSERT INTO rejected_record VALUES (?, ?, ?)", rejects)
    if rows != expected_rows or rows != len(accepted_keys) + sum(rejected.values()):
        raise ValueError(f"{name}: row-count reconciliation failed")
    return {
        "source": rows,
        "accepted": len(accepted_keys),
        "rejected": sum(rejected.values()),
        "rejected_by_reason": dict(rejected),
        "accepted_missing_by_field": dict(missing),
    }


def check_warehouse(db, counts):
    failed = []
    comparisons = (
        ("sales", "SELECT COUNT(*) FROM fact_property_sale"),
        ("sales", "SELECT COALESCE(SUM(transaction_count), 0) FROM v_property_transactions_by_borough_year"),
        ("sales", "SELECT COALESCE(SUM(transaction_count), 0) FROM v_median_sale_price_by_borough_year"),
        ("sales", "SELECT COALESCE(SUM(transaction_count), 0) FROM v_property_sales_by_building_category"),
        ("sales", "SELECT SUM(property_transactions) FROM v_borough_comparison"),
        ("trees", "SELECT COUNT(*) FROM fact_street_tree"),
        ("trees", "SELECT COALESCE(SUM(census_records), 0) FROM v_street_tree_counts_by_borough"),
        ("trees", "SELECT COALESCE(SUM(census_records), 0) FROM v_tree_species_distribution"),
        ("trees", "SELECT COALESCE(SUM(census_records), 0) FROM v_tree_health_distribution"),
        ("trees", "SELECT SUM(tree_census_records) FROM v_borough_comparison"),
    )
    for name, sql in comparisons:
        if db.execute(sql).fetchone()[0] != counts[name]["accepted"]:
            failed.append(sql)
    for name in FACTS:
        if db.execute("SELECT COUNT(*) FROM rejected_record WHERE dataset = ?", (name,)).fetchone()[0] != counts[name]["rejected"]:
            failed.append(f"{name} rejects")
    if db.execute("SELECT COUNT(*), COUNT(DISTINCT borough_id) FROM v_borough_comparison").fetchone() != (5, 5):
        failed.append("borough comparison grain")
    if db.execute("PRAGMA foreign_keys").fetchone() != (1,) or db.execute("PRAGMA foreign_key_check").fetchone():
        failed.append("foreign keys")
    if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        failed.append("SQLite quick_check")
    median_groups = verify_medians(db)
    if median_groups is None:
        failed.append("independent median reconciliation")
    if failed:
        raise ValueError("Warehouse validation failed: " + ", ".join(failed))
    return {
        "aggregate_reconciliation": "passed",
        "borough_comparison_grain": "5 distinct boroughs",
        "foreign_key_check": "passed",
        "quick_check": "ok",
        "independent_median_groups": median_groups,
    }


def verify_medians(db):
    actual = {
        (borough_id, year): (count, value)
        for borough_id, year, count, value in db.execute("""
            SELECT borough_id, sale_year, transaction_count, median_sale_price_usd
            FROM v_median_sale_price_by_borough_year
        """)
    }
    ordered = db.execute("""
        SELECT borough_id, sale_year, sale_price
        FROM fact_property_sale ORDER BY borough_id, sale_year, sale_price
    """)
    expected = {}
    for key, group in groupby(ordered, key=lambda sale: sale[:2]):
        prices = [sale[2] for sale in group]
        expected[key] = (len(prices), median(prices))
    return len(expected) if expected == actual else None


def build(work_dir, folder, manifest):
    # Publish only after ingest and validation complete. The database replacement
    # is atomic and the report includes its checksum for cross-file verification.
    with tempfile.TemporaryDirectory(dir=work_dir, prefix=".build-") as tmp:
        staging = Path(tmp)
        database = staging / "warehouse.sqlite"
        with closing(sqlite3.connect(database)) as db:
            db.executescript((ROOT / "sql/schema.sql").read_text(encoding="utf-8"))
            db.executescript((ROOT / "sql/analytics.sql").read_text(encoding="utf-8"))
            with db:
                counts = {
                    name: load_fact(db, name, folder / f"{name}.csv", manifest["sources"][name]["source_rows"])
                    for name in FACTS
                }
                checks = check_warehouse(db, counts)
            results = db.execute("SELECT * FROM v_borough_comparison ORDER BY borough_id")
            with (staging / "borough_comparison.csv").open("w", encoding="utf-8", newline="") as f:
                writer = csv.writer(f, lineterminator="\n")
                writer.writerow([d[0] for d in results.description])
                writer.writerows(results)
        report = {
            "row_counts": counts,
            "checks": checks,
            "source_sha256": {name: v["sha256"] for name, v in manifest["sources"].items()},
            "warehouse_sha256": sha256_file(database),
            "sqlite_version": sqlite3.sqlite_version,
        }
        write_json(staging / "validation.json", report)
        for name in ("warehouse.sqlite", "borough_comparison.csv", "validation.json"):
            (staging / name).replace(work_dir / name)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, default=ROOT / ".work",
                        help="Local cache and outputs; choose an empty directory for fresh downloads")
    args = parser.parse_args()
    if sqlite3.sqlite_version_info < (3, 37, 0):
        parser.error("SQLite 3.37+ is required for STRICT tables")
    args.work_dir.mkdir(parents=True, exist_ok=True)
    folder, manifest = snapshot(args.work_dir)
    report = build(args.work_dir, folder, manifest)
    for name, counts in report["row_counts"].items():
        print(f"{name}: source {counts['source']:,} / accepted {counts['accepted']:,} / rejected {counts['rejected']:,}")
    print(f"Validated warehouse: {args.work_dir / 'warehouse.sqlite'}")


if __name__ == "__main__":
    main()

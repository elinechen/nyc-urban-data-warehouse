from pathlib import Path
from shutil import copyfile
from contextlib import closing
import io
import sqlite3
import tempfile
import unittest

from build import build
from sources import SOURCES, csv_rows, sha256_file, verify_snapshot, write_json

FIXTURES = Path(__file__).parent / "fixtures"


class WarehouseTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.folder = self.work / "sources"
        self.folder.mkdir()
        records = {}
        for name, count in (("sales", 16), ("trees", 11)):
            path = self.folder / f"{name}.csv"
            copyfile(FIXTURES / path.name, path)
            source = SOURCES[name]
            records[name] = {
                "dataset_id": source["dataset_id"],
                "query": {"$select": source["select"], "$order": ":id", "$where": source["where"]},
                "source_rows": count,
                "sha256": sha256_file(path),
            }
        write_json(self.folder / "manifest.json", {"sources": records})
        self.manifest = verify_snapshot(self.folder)
        self.report = build(self.work, self.folder, self.manifest)
        self.db = sqlite3.connect(self.work / "warehouse.sqlite")
        self.addCleanup(self.db.close)
        self.db.execute("PRAGMA foreign_keys = ON")

    def test_primary_keys_and_duplicate_policy(self):
        self.assertEqual(self.db.execute("SELECT sale_price FROM fact_property_sale WHERE source_row_id='fixture-01'").fetchone(), (100000,))
        self.assertEqual(self.db.execute("SELECT species FROM fact_street_tree WHERE tree_id=1").fetchone(), ("red maple",))
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO fact_street_tree SELECT * FROM fact_street_tree WHERE tree_id=1")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO fact_street_tree VALUES (NULL,1,2015,NULL,'Alive','Good','test')")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("""INSERT INTO fact_property_sale(source_row_id,borough_id,sale_date,sale_price,building_category)
                VALUES ('fixture-01',1,'2020-01-01',10,'test')""")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM fact_property_sale WHERE borough_id=3").fetchone(), (2,))

    def test_foreign_keys_borough_mapping_and_date_constraint(self):
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(self.db.execute("SELECT borough_name FROM dim_borough WHERE borough_id=5").fetchone(), ("Staten Island",))
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO fact_street_tree VALUES (999,9,2015,NULL,'Alive','Good','test')")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("""INSERT INTO fact_property_sale(source_row_id,borough_id,sale_date,sale_price,building_category)
                VALUES ('new',1,'2020-02-30',10,'test')""")

    def test_rejections_and_missing_values(self):
        sales, trees = (self.report["row_counts"][source] for source in ("sales", "trees"))
        self.assertEqual((sales["source"], sales["accepted"], sales["rejected"]), (16, 8, 8))
        self.assertEqual(sales["rejected_by_reason"], {
            "duplicate_source_row_id": 1, "invalid_borough": 1, "invalid_sale_date": 1,
            "sale_date_outside_window": 1, "nonpositive_sale_price": 2,
            "invalid_sale_price": 1, "missing_source_row_id": 1,
        })
        self.assertEqual((trees["source"], trees["accepted"], trees["rejected"]), (11, 5, 6))
        self.assertEqual(trees["rejected_by_reason"], {
            "duplicate_tree_id": 1, "invalid_tree_id": 1, "invalid_borough": 1,
            "invalid_observation_date": 1, "invalid_tree_status": 1, "invalid_health": 1,
        })
        self.assertEqual(sales["accepted_missing_by_field"]["building_category"], 1)
        self.assertEqual(trees["accepted_missing_by_field"]["health"], 2)
        self.assertEqual(trees["accepted_missing_by_field"]["observed_on"], 1)
        self.assertEqual(self.db.execute("SELECT reason FROM rejected_record WHERE dataset='trees' AND source_record_number=6").fetchone(), ("duplicate_tree_id",))

    def test_median_odd_even_and_separate_years(self):
        query = """SELECT borough_id,sale_year,transaction_count,median_sale_price_usd
                   FROM v_median_sale_price_by_borough_year ORDER BY borough_id,sale_year"""
        self.assertEqual(self.db.execute(query).fetchall(), [
            (1, 2019, 2, 200000.5), (1, 2020, 1, 125000.0),
            (2, 2023, 3, 50000.0), (3, 2020, 2, 45000.0),
        ])

    def test_aggregates_no_fanout_and_preserve_empty_boroughs(self):
        query = """SELECT borough_id,property_transactions,tree_census_records
                   FROM v_borough_comparison ORDER BY borough_id"""
        self.assertEqual(self.db.execute(query).fetchall(), [
            (1, 3, 2), (2, 3, 1), (3, 2, 1), (4, 0, 0), (5, 0, 1),
        ])
        self.assertEqual(self.db.execute("SELECT SUM(transaction_count) FROM v_property_sales_by_building_category").fetchone(), (8,))
        for view in ("v_tree_species_distribution", "v_tree_health_distribution", "v_street_tree_counts_by_borough"):
            self.assertEqual(self.db.execute(f"SELECT SUM(census_records) FROM {view}").fetchone(), (5,))

    def test_repeatable_rebuild(self):
        second = build(self.work, self.folder, self.manifest)
        self.assertEqual(self.report, second)
        with closing(sqlite3.connect(self.work / "warehouse.sqlite")) as fresh:
            self.assertEqual(fresh.execute("SELECT COUNT(*) FROM fact_property_sale").fetchone(), (8,))

    def test_bad_schema_preserves_existing_database(self):
        old_hash = sha256_file(self.work / "warehouse.sqlite")
        (self.folder / "sales.csv").write_text("wrong,header\na,b\n")
        with self.assertRaisesRegex(ValueError, "Expected header"):
            build(self.work, self.folder, self.manifest)
        self.assertEqual(sha256_file(self.work / "warehouse.sqlite"), old_hash)

    def test_rejects_bad_field_count_and_tampered_snapshot(self):
        with self.assertRaisesRegex(ValueError, "Wrong field count"):
            list(csv_rows(io.StringIO("a,b\n1\n"), ("a", "b")))
        (self.folder / "trees.csv").write_text("tampered")
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            verify_snapshot(self.folder)

    def test_source_count_drift_blocks_build(self):
        self.manifest["sources"]["sales"]["source_rows"] += 1
        with self.assertRaisesRegex(ValueError, "row-count reconciliation failed"):
            build(self.work, self.folder, self.manifest)


if __name__ == "__main__":
    unittest.main()

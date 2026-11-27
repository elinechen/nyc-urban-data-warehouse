"""Download and verify projected CSV snapshots from NYC Open Data."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import csv
import hashlib
import io
import json
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

BASE = "https://data.cityofnewyork.us"
TERMS = "https://www.nyc.gov/opendata/get-started/FAQs"
SOURCES = {
    "sales": {
        "dataset_id": "w2pb-icbu",
        "landing_page": BASE + "/City-Government/NYC-Citywide-Annualized-Calendar-Sales-Update/w2pb-icbu",
        "fields": ("source_row_id", "borough", "sale_date", "sale_price", "building_class_category"),
        "select": ":id as source_row_id,borough,sale_date,sale_price,building_class_category",
        "where": "sale_date >= '2019-01-01T00:00:00' AND sale_date < '2024-01-01T00:00:00'",
    },
    "trees": {
        "dataset_id": "uvpi-gqnh",
        "landing_page": BASE + "/Environment/2015-Street-Tree-Census-Tree-Data/uvpi-gqnh",
        "fields": ("tree_id", "borocode", "created_at", "status", "health", "spc_common"),
        "select": "tree_id,borocode,created_at,status,health,spc_common",
        "where": None,
    },
}
PAGE_SIZE = 50000


def request(url):
    for attempt in range(4):
        try:
            with urlopen(url, timeout=60) as response:
                return response.read()
        except (URLError, TimeoutError) as error:
            if attempt == 3 or (isinstance(error, HTTPError) and error.code not in (429, 500, 502, 503, 504)):
                raise
            time.sleep(2 ** attempt)


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as data:
        for chunk in iter(lambda: data.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def csv_rows(stream, fields):
    reader = csv.DictReader(stream, strict=True)
    if reader.fieldnames != list(fields):
        raise ValueError(f"Expected header {list(fields)}, got {reader.fieldnames}")
    for row_number, row in enumerate(reader, 1):
        if None in row or any(value is None for value in row.values()):
            raise ValueError(f"Wrong field count at record {row_number}")
        yield row


def api_url(source, extension, **query):
    if source["where"]:
        query["$where"] = source["where"]
    return f"{BASE}/resource/{source['dataset_id']}.{extension}?" + urlencode(query)


def utc_timestamp(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds") if epoch is not None else None


def source_version(dataset_id):
    meta = json.loads(request(f"{BASE}/api/views/{dataset_id}.json"))
    return {
        "name": meta["name"],
        "publisher": meta.get("attribution"),
        "rows_updated_at": meta["rowsUpdatedAt"],
        "view_last_modified_at": meta.get("viewLastModified"),
        "rows_updated_at_utc": utc_timestamp(meta["rowsUpdatedAt"]),
        "view_last_modified_at_utc": utc_timestamp(meta.get("viewLastModified")),
    }


def download_source(folder, name, source):
    dataset_id = source["dataset_id"]
    version = source_version(dataset_id)
    count_url = api_url(source, "json", **{"$select": "count(*) AS row_count"})
    expected = int(json.loads(request(count_url))[0]["row_count"])
    path = folder / f"{name}.csv"
    query = {"$select": source["select"], "$order": ":id"}
    rows = 0
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=source["fields"], lineterminator="\n")
        writer.writeheader()
        while rows < expected:
            url = api_url(source, "csv", **query, **{"$limit": PAGE_SIZE, "$offset": rows})
            batch = io.StringIO(request(url).decode("utf-8-sig"), newline="")
            page_count = 0
            for row in csv_rows(batch, source["fields"]):
                writer.writerow(row)
                page_count += 1
            if page_count == 0 or page_count > PAGE_SIZE:
                raise ValueError(f"{name}: unexpected page size {page_count} at offset {rows}")
            rows += page_count
            print(f"{name}: retrieved {rows:,}/{expected:,} rows", flush=True)
    if rows != expected or source_version(dataset_id) != version:
        raise ValueError(f"{dataset_id} changed during download; retry from a new snapshot")
    return {
        **version,
        "dataset_id": dataset_id,
        "landing_page": source["landing_page"],
        "query": {**query, "$where": source["where"]},
        "endpoint": f"{BASE}/resource/{dataset_id}.csv",
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_rows": rows,
        "sha256": sha256_file(path),
    }


def snapshot(work_dir):
    folder = work_dir / "sources"
    if not folder.exists():
        with tempfile.TemporaryDirectory(dir=work_dir, prefix=".download-") as tmp:
            pending = Path(tmp) / "sources"
            pending.mkdir()
            with ThreadPoolExecutor(max_workers=len(SOURCES)) as pool:
                jobs = {key: pool.submit(download_source, pending, key, source) for key, source in SOURCES.items()}
                manifest = {"usage_terms": TERMS, "sources": {key: job.result() for key, job in jobs.items()}}
            write_json(pending / "manifest.json", manifest)
            pending.rename(folder)
    return folder, verify_snapshot(folder)


def verify_snapshot(folder):
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    for name, source in SOURCES.items():
        record = manifest["sources"][name]
        if record["dataset_id"] != source["dataset_id"] or record["query"] != {
            "$select": source["select"], "$order": ":id", "$where": source["where"],
        }:
            raise ValueError(f"{name}: unexpected dataset or projection")
        if sha256_file(folder / f"{name}.csv") != record["sha256"]:
            raise ValueError(f"{name}: cached source checksum mismatch")
    return manifest

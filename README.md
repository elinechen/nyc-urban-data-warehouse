# NYC Urban Data Warehouse

A Python and SQLite warehouse for **2019–2023 recorded property sales** and the **2015 NYC Street Tree Census**. It builds separate facts with a shared borough dimension, records every rejected source row, and reconciles the analytical views against the facts.

![Illustrated comparison of property transactions and street-tree census records across the five NYC boroughs](assets/nyc-editorial-cover.png)

## Technical Architecture

![Two NYC Open Data sources flow through Python ETL into separate SQLite fact tables with a shared borough dimension and validated SQL outputs](assets/architecture-overview.png)

See the [visual asset documentation](docs/visual_assets.md) and [generation script](scripts/generate_visuals.py) for regeneration instructions.

## Build and test

Use Python 3.9+ with SQLite 3.37+ (the SQLite library bundled with your Python). No third-party Python packages or API keys are required.

```bash
python3 build.py
python3 -m unittest discover -s tests -v
```

The build command downloads the required columns from the two official NYC Open Data APIs, checks the CSV schemas, creates the warehouse, validates it, and writes the reports. It uses the verified cache under `.work/sources/` on subsequent runs. The SQLite file, generated reports and cache under `.work/` are local and excluded from Git.

```bash
sqlite3 -readonly -header -column .work/warehouse.sqlite \
  "SELECT * FROM v_borough_comparison ORDER BY borough_id;"
```

Use a new work directory, for example `python3 build.py --work-dir .work/fresh`, to retrieve another snapshot. A live publisher revision can change checksums or results. The included [source manifest](docs/source_manifest.json) records the exact inputs used for the checked-in validation and sample output. The pipeline does not depend on the archived CMU database. Use one process per work directory.

## Actual build results

| Dataset | Source | Accepted | Rejected |
| --- | ---: | ---: | ---: |
| Property sales, 2019–2023 | 420,423 | 293,082 | 127,341 |
| Street tree census, 2015 vintage | 683,788 | 683,788 | 0 |

All 127,341 sales rejections in this snapshot had nonpositive consideration. All seven analytical views reconciled to the accepted facts. The SQL medians matched independently calculated Python medians for all 25 borough-year groups. SQLite reported no foreign-key violations and returned `ok` from `quick_check`. Two builds from the same cached extracts produced identical database and report checksums on SQLite 3.43.2.

See the [machine-readable validation](docs/validation.json), [five-row borough output](docs/sample_borough_comparison.csv), and [ERD, architecture, and data contract](docs/data_model.md).

## Data sources and use

The extracts come from NYC Department of Finance's Annualized Calendar Sales Update (`w2pb-icbu`) and NYC Parks' 2015 Street Tree Census (`uvpi-gqnh`). Projected extracts include only the fields needed for this analysis. The manifest documents source URLs, selection filters, UTC retrieval times, portal revision timestamps, and SHA-256 hashes. Hashes apply to the normalized API CSV exports saved by this pipeline. NYC Open Data describes its datasets as available for public use without use restrictions. Preserve source attribution and check applicable terms if extending the project to another dataset.

[NYC property sales](https://data.cityofnewyork.us/City-Government/NYC-Citywide-Annualized-Calendar-Sales-Update/w2pb-icbu) · [NYC street tree census](https://data.cityofnewyork.us/Environment/2015-Street-Tree-Census-Tree-Data/uvpi-gqnh) · [NYC Open Data use FAQ](https://www.nyc.gov/opendata/get-started/FAQs)

## Interpretation

Published property metrics use **positive whole-dollar recorded sale rows** in the stated window. This is an inclusion rule for the warehouse. It does not certify arms-length transactions or market value. Distinct publisher rows can represent separate transactions even when the projected analytical fields match. The tree figure counts **census records**, including records classified as dead or stumps. The 2015 label is the census vintage. Accepted observations in this extract date from May 19, 2015 to October 5, 2016. The borough comparison places separate historical summaries side by side. It does not compare conditions in the same time period, measure current inventory, or estimate a relationship between tree counts and sale prices.

## Project Background & Development

This portfolio project grew from a CMU Modern Data Management team lab. My documented contribution was refining the Tableau Prep street-tree cleaning workflow after a teammate's draft, checking the deliverable format, and submitting the work. The original database design, property workflow, and SQL were team work. This portfolio implementation was rebuilt with AI assistance from public source data and new Python and SQL. The academic deliverables stay in the private archive. Tax valuation and assessment are deferred.

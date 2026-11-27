# Data model and load contract

## Architecture

```mermaid
flowchart LR
    A["NYC Finance annualized sales<br/>2019–2023"] --> C["Projected CSV snapshots<br/>Version, count, SHA-256"]
    B["NYC Parks street tree census<br/>2015 vintage"] --> C
    C --> D["Python normalization<br/>Borough and duplicate checks"]
    D --> E["Property sale fact"]
    D --> F["Street tree fact"]
    D --> R["Rejected record log"]
    G["Borough dimension"] --> E
    G --> F
    E --> H["Sales counts and medians"]
    F --> I["Census counts and distributions"]
    H --> J["Join separate borough totals<br/>One row per borough"]
    I --> J
```

## Physical schema

```mermaid
erDiagram
    DIM_BOROUGH ||--o{ FACT_PROPERTY_SALE : classifies
    DIM_BOROUGH ||--o{ FACT_STREET_TREE : classifies
    DIM_BOROUGH {
        integer borough_id PK
        text borough_name UK
    }
    FACT_PROPERTY_SALE {
        text source_row_id PK
        integer borough_id FK
        text sale_date
        integer sale_year "generated from sale_date"
        integer sale_price "positive USD"
        text building_category
    }
    FACT_STREET_TREE {
        integer tree_id PK
        integer borough_id FK
        integer census_year "2015 census vintage"
        text observed_on "nullable"
        text status
        text health
        text species
    }
    REJECTED_RECORD {
        text dataset PK
        integer source_record_number PK
        text reason
    }
```

| Table | Grain and keys | Constraints and indexing |
| --- | --- | --- |
| `dim_borough` | One row per official borough code | Integer PK limited to 1–5, unique name. 1 Manhattan, 2 Bronx, 3 Brooklyn, 4 Queens, 5 Staten Island. |
| `fact_property_sale` | One accepted source sale row | Publisher Socrata row ID is a snapshot-scoped text PK. Borough FK, ISO date in 2019–2023, positive integer USD, nonempty category. Indexes on borough/year/price and building category. |
| `fact_street_tree` | One accepted census record per `tree_id` | Positive integer PK, borough FK, fixed vintage 2015, optional ISO observation date, restricted status and health values. Indexes on borough and species/health. |
| `rejected_record` | One failed input record per dataset and snapshot CSV record position | Composite PK on dataset and 1-based data-record number, nonempty reason. Raw row values stay out of this table. |

The build sets `PRAGMA foreign_keys = ON` for its SQLite connection and checks `PRAGMA foreign_key_check`. SQLite applies enforcement per connection. Set the same pragma before any writes from a separate client. The DDL is in [schema.sql](../sql/schema.sql).

## Inclusion and rejection rules

- Both extracts use official borough codes. Trim whitespace and parse exact integers. Accept ISO calendar dates or timestamps and store their dates as `YYYY-MM-DD`. A blank observation date is retained as SQL `NULL` for trees.
- Sales must have a source ID, borough code 1–5, valid sale date on or after January 1, 2019 and before January 1, 2024, and positive whole-dollar consideration. Missing building category is `Not recorded`; no sale-price or building-type imputation is applied. The API query limits the source count to the date window. It cannot account for upstream rows lacking a usable date. The loader also rejects invalid or out-of-window dates in a supplied cache.
- Trees must have a positive `tree_id` and valid borough code. Accept `Alive`, `Dead`, and `Stump` for status and `Good`, `Fair`, and `Poor` for health, after case and whitespace normalization. Unrecognized nonblank values or malformed nonblank dates are rejected. Missing status, health, or species is `Not recorded`. Normalize species to lowercase and collapse repeated whitespace.
- Validate a row before checking its key. For a repeated accepted source sale ID or tree ID, retain the first valid occurrence in the snapshot order and reject the later record. Identical-looking sale rows with different publisher IDs are kept. The available projection cannot reliably distinguish repeat transfers from separate records with matching values.
- Record one rejection reason per input record using the first failing rule. Report source, accepted, rejected, and accepted missing-value counts. An incorrect header, malformed CSV record, changed source version during extraction, row total mismatch, or invalid cached checksum fails the build rather than publishing a partial warehouse. CSV record positions exclude the header and count logical CSV records.

## Analytical views

| View | Output grain |
| --- | --- |
| `v_property_transactions_by_borough_year` | Borough × sale year; positive-price transaction rows |
| `v_median_sale_price_by_borough_year` | Borough × sale year; median from the central one or two ordered observations |
| `v_property_sales_by_building_category` | Building category across the full sales window |
| `v_street_tree_counts_by_borough` | Borough × 2015 census vintage |
| `v_tree_species_distribution` | Normalized common species label, including missing |
| `v_tree_health_distribution` | Recorded health category, including missing |
| `v_borough_comparison` | One row per borough, retaining boroughs with no accepted observations |

The comparison combines borough-level aggregates from [analytics.sql](../sql/analytics.sql). It does not join the two facts at row level, or equate property identifiers with street tree identifiers. Period labels travel with the measures because the observations come from different time windows.

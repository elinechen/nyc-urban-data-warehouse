PRAGMA foreign_keys = ON;

CREATE TABLE dim_borough (
    borough_id INTEGER PRIMARY KEY CHECK (borough_id BETWEEN 1 AND 5),
    borough_name TEXT NOT NULL UNIQUE
) STRICT;

INSERT INTO dim_borough VALUES
    (1, 'Manhattan'), (2, 'Bronx'), (3, 'Brooklyn'), (4, 'Queens'), (5, 'Staten Island');

CREATE TABLE fact_property_sale (
    source_row_id TEXT PRIMARY KEY NOT NULL CHECK (length(trim(source_row_id)) > 0),
    borough_id INTEGER NOT NULL REFERENCES dim_borough(borough_id),
    sale_date TEXT NOT NULL CHECK (
        sale_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
        AND date(sale_date, '+0 days') IS sale_date
        AND sale_date >= '2019-01-01' AND sale_date < '2024-01-01'
    ),
    sale_year INTEGER GENERATED ALWAYS AS (CAST(substr(sale_date, 1, 4) AS INTEGER)) STORED,
    sale_price INTEGER NOT NULL CHECK (sale_price > 0),
    building_category TEXT NOT NULL CHECK (length(trim(building_category)) > 0)
) STRICT;

CREATE INDEX ix_property_borough_year_price
    ON fact_property_sale (borough_id, sale_year, sale_price);
CREATE INDEX ix_property_category ON fact_property_sale (building_category);

CREATE TABLE fact_street_tree (
    tree_id INTEGER PRIMARY KEY CHECK (tree_id > 0),
    borough_id INTEGER NOT NULL REFERENCES dim_borough(borough_id),
    census_year INTEGER NOT NULL DEFAULT 2015 CHECK (census_year = 2015),
    observed_on TEXT CHECK (observed_on IS NULL OR (
        observed_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
        AND date(observed_on, '+0 days') IS observed_on
    )),
    status TEXT NOT NULL CHECK (status IN ('Alive', 'Dead', 'Stump', 'Not recorded')),
    health TEXT NOT NULL CHECK (health IN ('Good', 'Fair', 'Poor', 'Not recorded')),
    species TEXT NOT NULL CHECK (length(trim(species)) > 0)
) STRICT, WITHOUT ROWID;

CREATE INDEX ix_tree_borough ON fact_street_tree (borough_id);
CREATE INDEX ix_tree_species_health ON fact_street_tree (species, health);

CREATE TABLE rejected_record (
    dataset TEXT NOT NULL CHECK (dataset IN ('sales', 'trees')),
    source_record_number INTEGER NOT NULL CHECK (source_record_number > 0),
    reason TEXT NOT NULL CHECK (length(trim(reason)) > 0),
    PRIMARY KEY (dataset, source_record_number)
) STRICT;

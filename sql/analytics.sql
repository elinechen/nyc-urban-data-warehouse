-- Counts refer to accepted, positive-price recorded sale rows, 2019–2023.
CREATE VIEW v_property_transactions_by_borough_year AS
SELECT b.borough_id, b.borough_name, s.sale_year, COUNT(*) AS transaction_count
FROM fact_property_sale AS s
JOIN dim_borough AS b USING (borough_id)
GROUP BY b.borough_id, b.borough_name, s.sale_year;

-- Select the center row for odd counts or the two center rows for even counts.
CREATE VIEW v_median_sale_price_by_borough_year AS
WITH ordered_sales AS (
    SELECT borough_id, sale_year, sale_price,
           ROW_NUMBER() OVER (
               PARTITION BY borough_id, sale_year ORDER BY sale_price, source_row_id
           ) AS price_rank,
           COUNT(*) OVER (PARTITION BY borough_id, sale_year) AS transaction_count
    FROM fact_property_sale
)
SELECT b.borough_id, b.borough_name, s.sale_year, s.transaction_count,
       AVG(s.sale_price) AS median_sale_price_usd
FROM ordered_sales AS s
JOIN dim_borough AS b USING (borough_id)
WHERE s.price_rank IN ((s.transaction_count + 1) / 2, (s.transaction_count + 2) / 2)
GROUP BY b.borough_id, b.borough_name, s.sale_year, s.transaction_count;

CREATE VIEW v_property_sales_by_building_category AS
SELECT building_category, COUNT(*) AS transaction_count
FROM fact_property_sale
GROUP BY building_category;

-- The 2015 census vintage includes published observations from the census
-- collection period. Stumps and dead trees remain census records.
CREATE VIEW v_street_tree_counts_by_borough AS
SELECT b.borough_id, b.borough_name, t.census_year, COUNT(*) AS census_records
FROM fact_street_tree AS t
JOIN dim_borough AS b USING (borough_id)
GROUP BY b.borough_id, b.borough_name, t.census_year;

CREATE VIEW v_tree_species_distribution AS
SELECT species, COUNT(*) AS census_records
FROM fact_street_tree
GROUP BY species;

CREATE VIEW v_tree_health_distribution AS
SELECT health, COUNT(*) AS census_records
FROM fact_street_tree
GROUP BY health;

-- Each aggregate supplies at most one row per borough. Keep the distinct
-- observation periods visible and never join individual sale and census rows.
CREATE VIEW v_borough_comparison AS
WITH sales_by_borough AS (
    SELECT borough_id, COUNT(*) AS sale_count
    FROM fact_property_sale
    GROUP BY borough_id
),
trees_by_borough AS (
    SELECT borough_id, COUNT(*) AS census_count
    FROM fact_street_tree
    GROUP BY borough_id
)
SELECT b.borough_id, b.borough_name,
       '2019–2023' AS sale_period, COALESCE(s.sale_count, 0) AS property_transactions,
       2015 AS tree_census_vintage, COALESCE(t.census_count, 0) AS tree_census_records
FROM dim_borough AS b
LEFT JOIN sales_by_borough AS s USING (borough_id)
LEFT JOIN trees_by_borough AS t USING (borough_id);

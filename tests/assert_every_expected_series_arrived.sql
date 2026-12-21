-- Every food and every type of shop we expect must be in its CSO table, under the name we expect, and nothing else. Without
-- this, one could go missing or two could be mixed up, and the answers would still look sensible. A new one fails too, so
-- that somebody looks at it before it's ranked.
with arrived as (
    select distinct cso_table_id, coicop_code as series_code, coicop_label as series_label
    from {{ ref('stg_cso__cpi_food_monthly') }}
    union all
    select distinct cso_table_id, nace_sector_code, nace_sector_label
    from {{ ref('stg_cso__rsi_base2021_monthly') }}
    union all
    select distinct cso_table_id, nace_sector_code, nace_sector_label
    from {{ ref('stg_cso__rsi_base2015_monthly') }}
)

select
    cso_table_id,
    series_code,
    e.series_label as expected_name,
    a.series_label as name_found
from {{ ref('cso_series_expected') }} e
full outer join arrived a using (cso_table_id, series_code)
where a.series_label is distinct from e.series_label

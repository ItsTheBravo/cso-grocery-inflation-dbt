-- The finished price table must hold exactly the figures in CPM24, for every item and month from January 2019.
-- A normal run only redoes the latest four months, so this fails if the CSO has corrected an older one. If that happens,
-- rebuild the table: python scripts/build_all.py --mode live --full-refresh
select
    coalesce(f.coicop_code, s.coicop_code) as coicop_code,
    coalesce(f.month_date, s.month_date) as month_date,
    f.cpi_index_dec2023_base as in_the_finished_table,
    s.cpi_index_dec2023_base as in_the_cso_table
from {{ ref('fct_food_inflation_monthly') }} f
full outer join (
    select coicop_code, month_date, cpi_index_dec2023_base
    from {{ ref('stg_cso__cpi_food_monthly') }}
    where month_date >= date '2019-01-01' and cpi_index_dec2023_base is not null
) s using (coicop_code, month_date)
where f.cpi_index_dec2023_base is distinct from s.cpi_index_dec2023_base

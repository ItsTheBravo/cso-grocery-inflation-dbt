-- The CSO works out retail volume by taking CPI-based prices out of sales value. So for food shops, value divided by
-- volume should follow food prices in CPM24. If value and volume were swapped, it would be at least 20% out from 2023 on.
select
    nace_sector_code,
    month_code,
    implied_retail_deflator_2021base,
    food_cpi_rebased_avg2021
from {{ ref('mart_grocery_price_vs_volume') }}
where nace_sector_code in ('4711', 'X1340', 'X1360')
  and coalesce(abs(implied_retail_deflator_2021base / food_cpi_rebased_avg2021 - 1.0), 999) > 0.06

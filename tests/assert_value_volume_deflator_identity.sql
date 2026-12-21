-- The implied price index must equal value divided by volume, and the yearly gap must equal value growth less volume growth.
select
    rsi_sector_month_key,
    value_index_sa_2021base,
    volume_index_sa_2021base,
    implied_retail_deflator_2021base,
    yoy_inflation_wedge_pts
from {{ ref('mart_grocery_price_vs_volume') }}
where volume_index_sa_2021base <= 0
   or abs(implied_retail_deflator_2021base - round(value_index_sa_2021base * 100.0 / volume_index_sa_2021base, 4)) > 1e-4
   or (
       value_yoy_sa_pct is not null
       and volume_yoy_sa_pct is not null
       and abs(yoy_inflation_wedge_pts - round(value_yoy_sa_pct - volume_yoy_sa_pct, 2)) > 1e-6
   )

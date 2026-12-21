-- The yearly change worked out from each retail index must match the one the CSO publishes in RSM08, for value and for
-- volume. The CSO rounds to one decimal place, which can explain a gap of up to about 0.2 points and no more.
-- A missing figure also fails, so the check can't pass by having nothing to compare.
select
    nace_sector_code,
    month_code,
    published_value_yoy_sa_pct,
    computed_value_yoy_sa_pct,
    published_volume_yoy_sa_pct,
    computed_volume_yoy_sa_pct
from {{ ref('mart_grocery_price_vs_volume') }}
where has_same_base_yoy
  and (
      coalesce(abs(published_value_yoy_sa_pct - computed_value_yoy_sa_pct), 999) > 0.2
      or coalesce(abs(published_volume_yoy_sa_pct - computed_volume_yoy_sa_pct), 999) > 0.2
  )

-- The yearly change worked out from each price index must match the one the CSO publishes in CPM24 within 0.25 points.
-- The CSO rounds its indices to one decimal place, so small gaps are expected. A yearly change the CSO left blank fails too.
select
    coicop_code,
    month_code,
    published_yoy_pct,
    computed_yoy_pct,
    abs(published_yoy_pct - computed_yoy_pct) as abs_diff_pts
from {{ ref('fct_food_inflation_monthly') }}
where computed_yoy_pct is not null
  and coalesce(abs(published_yoy_pct - computed_yoy_pct), 999) > 0.25

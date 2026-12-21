-- CPM24 sets every price index to 100 in December 2023. If the dates slipped by a month, that month would hold something
-- else. Non-animal milk is left out, because the CSO only began it in January 2024.
select
    coicop_code,
    month_date,
    cpi_index_dec2023_base
from {{ ref('stg_cso__cpi_food_monthly') }}
where month_date = date '2023-12-01'
  and coicop_code <> 'CP01144'
  and cpi_index_dec2023_base is distinct from 100

-- The prices set against retail sales must be the CSO's food index (CP01 in CPM24), not all items or a single food.
select
    p.nace_sector_code,
    p.month_code,
    p.food_cpi_dec2023_base,
    s.cpi_index_dec2023_base as published_food_index
from {{ ref('mart_grocery_price_vs_volume') }} p
left join {{ ref('stg_cso__cpi_food_monthly') }} s
    on s.month_date = p.month_date and s.coicop_code = 'CP01'
where p.food_cpi_dec2023_base is distinct from s.cpi_index_dec2023_base

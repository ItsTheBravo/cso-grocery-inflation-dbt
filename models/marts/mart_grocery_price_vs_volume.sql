with rsi as (
    select *
    from {{ ref('int_cso__retail_sales_unified') }}
),

food_cpi as (
    select
        month_date,
        cpi_index_dec2023_base as food_cpi_dec2023_base,
        cpi_rebased_jan2019 as food_cpi_rebased_jan2019,
        cpi_rebased_avg2021 as food_cpi_rebased_avg2021,
        computed_yoy_pct as food_cpi_yoy_pct
    from {{ ref('fct_food_inflation_monthly') }}
    where coicop_code = 'CP01'
),

all_items_cpi as (
    select
        month_date,
        cpi_rebased_avg2021 as all_items_cpi_rebased_avg2021,
        computed_yoy_pct as all_items_cpi_yoy_pct
    from {{ ref('fct_food_inflation_monthly') }}
    where coicop_code = 'CP00'
)

select
    r.rsi_sector_month_key,
    r.month_code,
    r.month_date,
    r.nace_sector_code,
    r.nace_sector_label,
    r.index_basis,
    r.has_same_base_yoy,
    r.value_index_sa_2021base,
    r.volume_index_sa_2021base,
    r.value_index_unadj_2021base,
    r.volume_index_unadj_2021base,
    r.implied_retail_deflator_2021base,
    r.value_minus_volume_pts_2021base,
    r.published_value_yoy_sa_pct,
    r.published_volume_yoy_sa_pct,
    r.computed_value_yoy_sa_pct,
    r.computed_volume_yoy_sa_pct,
    r.value_yoy_sa_pct,
    r.volume_yoy_sa_pct,
    round(r.value_yoy_sa_pct - r.volume_yoy_sa_pct, 2) as yoy_inflation_wedge_pts,
    f.food_cpi_dec2023_base,
    f.food_cpi_rebased_jan2019,
    f.food_cpi_rebased_avg2021,
    f.food_cpi_yoy_pct,
    a.all_items_cpi_rebased_avg2021,
    a.all_items_cpi_yoy_pct
from rsi r
inner join food_cpi f using (month_date)
inner join all_items_cpi a using (month_date)
order by r.nace_sector_code, r.month_date

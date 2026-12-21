{{
    config(
        materialized='incremental',
        unique_key='cpi_series_month_key',
        incremental_strategy='delete+insert',
        on_schema_change='sync_all_columns',
        pre_hook=[
            "{% if is_incremental() %}delete from {{ this }} where month_date >= (select coalesce(max(month_date) - interval '3 months', date '2019-01-01') from {{ this }}) and cpi_series_month_key not in (select cpi_series_month_key from {{ ref('int_cso__cpi_rebased') }} where cpi_index_dec2023_base is not null){% endif %}"
        ]
    )
}}

with cpi as (
    select *
    from {{ ref('int_cso__cpi_rebased') }}
    where cpi_index_dec2023_base is not null
    {% if is_incremental() %}
      and month_date >= (
          select coalesce(max(month_date) - interval '3 months', date '2019-01-01')
          from {{ this }}
      )
    {% endif %}
),

all_items_benchmark as (
    select
        month_date,
        cpi_rebased_jan2019 as headline_all_items_rebased_jan2019,
        computed_yoy_pct as headline_all_items_yoy_pct
    from {{ ref('int_cso__cpi_rebased') }}
    where coicop_code = 'CP00'
)

select
    c.cpi_series_month_key,
    c.month_code,
    c.month_date,
    c.coicop_code,
    c.coicop_label,
    c.hierarchy_level,
    c.basket_group,
    c.is_leaf_food_item,
    c.first_populated_month,
    c.has_full_2019_history,
    c.cpi_index_dec2023_base,
    c.cpi_rebased_jan2019,
    c.cpi_rebased_avg2021,
    case
        when c.cpi_rebased_jan2019 is not null
        then round(c.cpi_rebased_jan2019 - 100.0, 2)
    end as cum_inflation_since_jan2019_pct,
    b.headline_all_items_rebased_jan2019,
    case
        when c.cpi_rebased_jan2019 is not null and b.headline_all_items_rebased_jan2019 is not null
        then round((c.cpi_rebased_jan2019 - 100.0) - (b.headline_all_items_rebased_jan2019 - 100.0), 2)
    end as excess_cum_pts_vs_all_items,
    c.published_mom_pct,
    c.published_yoy_pct,
    c.computed_mom_pct,
    c.computed_yoy_pct,
    case
        when c.computed_yoy_pct is not null and b.headline_all_items_yoy_pct is not null
        then round(c.computed_yoy_pct - b.headline_all_items_yoy_pct, 2)
    end as yoy_spread_vs_all_items_pts,
    current_timestamp as _dbt_updated_at_utc
from cpi c
left join all_items_benchmark b using (month_date)

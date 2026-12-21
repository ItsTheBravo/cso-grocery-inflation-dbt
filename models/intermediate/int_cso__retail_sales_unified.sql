with older_series_2018_to_2020 as (
    select
        rsi_sector_month_key,
        month_code,
        month_date,
        nace_sector_code,
        nace_sector_label,
        'CHAIN_LINKED_RSM05_2015_BASE' as index_basis,
        value_index_unadj_2021base,
        volume_index_unadj_2021base,
        value_index_sa_2021base,
        volume_index_sa_2021base,
        cast(null as double) as published_value_yoy_sa_pct,
        cast(null as double) as published_volume_yoy_sa_pct,
        _ingested_at_utc
    from {{ ref('int_cso__retail_older_series_rescaled') }}
    where month_date < date '2021-01-01'
),

current_series_from_2021 as (
    select
        rsi_sector_month_key,
        month_code,
        month_date,
        nace_sector_code,
        nace_sector_label,
        'NATIVE_RSM08_2021_BASE' as index_basis,
        value_index_unadj as value_index_unadj_2021base,
        volume_index_unadj as volume_index_unadj_2021base,
        value_index_sa as value_index_sa_2021base,
        volume_index_sa as volume_index_sa_2021base,
        value_yoy_sa_pct as published_value_yoy_sa_pct,
        volume_yoy_sa_pct as published_volume_yoy_sa_pct,
        _ingested_at_utc
    from {{ ref('snp_cso__retail_sales_revisions') }}
    where dbt_valid_to is null
),

unioned as (
    select * from older_series_2018_to_2020
    union all
    select * from current_series_from_2021
),

with_lags as (
    select
        u.*,
        lag(u.value_index_sa_2021base, 12) over (partition by u.nace_sector_code order by u.month_date) as prev_yr_val_sa,
        lag(u.volume_index_sa_2021base, 12) over (partition by u.nace_sector_code order by u.month_date) as prev_yr_vol_sa,
        lag(u.index_basis, 12) over (partition by u.nace_sector_code order by u.month_date) as prev_yr_basis
    from unioned u
),

-- No yearly change is worked out from one series to the other, so 2021 has none
with_yearly_change as (
    select
        *,
        case
            when index_basis = prev_yr_basis
            then round((value_index_sa_2021base / nullif(prev_yr_val_sa, 0.0) - 1.0) * 100.0, 2)
        end as computed_value_yoy_sa_pct,
        case
            when index_basis = prev_yr_basis
            then round((volume_index_sa_2021base / nullif(prev_yr_vol_sa, 0.0) - 1.0) * 100.0, 2)
        end as computed_volume_yoy_sa_pct
    from with_lags
)

select
    rsi_sector_month_key,
    month_code,
    month_date,
    nace_sector_code,
    nace_sector_label,
    index_basis,
    (index_basis = 'NATIVE_RSM08_2021_BASE' and prev_yr_basis = 'NATIVE_RSM08_2021_BASE') as has_same_base_yoy,
    value_index_unadj_2021base,
    volume_index_unadj_2021base,
    value_index_sa_2021base,
    volume_index_sa_2021base,
    round(value_index_sa_2021base * 100.0 / nullif(volume_index_sa_2021base, 0.0), 4) as implied_retail_deflator_2021base,
    round(value_index_sa_2021base - volume_index_sa_2021base, 4) as value_minus_volume_pts_2021base,
    published_value_yoy_sa_pct,
    published_volume_yoy_sa_pct,
    computed_value_yoy_sa_pct,
    computed_volume_yoy_sa_pct,
    coalesce(published_value_yoy_sa_pct, computed_value_yoy_sa_pct) as value_yoy_sa_pct,
    coalesce(published_volume_yoy_sa_pct, computed_volume_yoy_sa_pct) as volume_yoy_sa_pct,
    _ingested_at_utc
from with_yearly_change
where month_date >= date '2019-01-01'

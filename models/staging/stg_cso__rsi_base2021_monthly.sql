with raw as (
    select * from {{ source('raw_cso', 'raw_cso_rsi_2021_base') }}
),

typed as (
    select
        trim(series_code) || '|' || trim(month_code) as rsi_sector_month_key,
        trim(cso_table_id) as cso_table_id,
        try_cast(trim(cso_published_updated_utc) as timestamp) as cso_published_updated_utc,
        trim(month_code) as month_code,
        {{ parse_cso_month_date('month_code') }} as month_date,
        trim(series_code) as nace_sector_code,
        trim(series_label) as nace_sector_label,
        try_cast(nullif(trim("RSM08C01"), '') as double) as value_index_unadj,
        try_cast(nullif(trim("RSM08C02"), '') as double) as volume_index_unadj,
        try_cast(nullif(trim("RSM08C03"), '') as double) as value_index_sa,
        try_cast(nullif(trim("RSM08C04"), '') as double) as volume_index_sa,
        try_cast(nullif(trim("RSM08C05"), '') as double) as volume_mom_sa_pct,
        try_cast(nullif(trim("RSM08C06"), '') as double) as volume_yoy_sa_pct,
        try_cast(nullif(trim("RSM08C07"), '') as double) as value_mom_sa_pct,
        try_cast(nullif(trim("RSM08C08"), '') as double) as value_yoy_sa_pct,
        _ingested_at_utc
    from raw
)

select *
from typed
where month_date >= date '2021-01-01'
